"""Integration tests for fundamentals_store — in-memory SQLite via monkeypatching."""
from __future__ import annotations

from datetime import date, datetime, timezone, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import Base
from app.models.fundamentals import FundamentalsModel


# ── In-memory DB fixture ───────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def db_engine():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def session_factory(db_engine):
    return async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)


# ── Helpers ────────────────────────────────────────────────────────────────────

def _make_model(symbol: str = "AAPL", *, fetched_at=None, **overrides) -> FundamentalsModel:
    defaults: dict = dict(
        symbol=symbol,
        fiscal_period_end=date(2023, 9, 30),
        filed_date=date(2023, 11, 3),
        cik="0000320193",
        revenue=Decimal("383285000000"),
        net_income=Decimal("96995000000"),
        eps_diluted=Decimal("6.13"),
        gross_profit=Decimal("169148000000"),
        operating_income=Decimal("114301000000"),
        op_cash_flow=Decimal("110543000000"),
        capex=Decimal("10959000000"),
        total_debt=Decimal("95000000000"),
        stockholders_eq=Decimal("62146000000"),
        current_assets=Decimal("143566000000"),
        current_liab=Decimal("145308000000"),
        shares_diluted=Decimal("15697000000"),
        revenue_growth_yoy=-0.028,
        eps_growth_yoy=0.013,
        share_growth_yoy=-0.037,
        source="sec_edgar:v4",
        fetched_at=fetched_at or datetime.now(timezone.utc),
    )
    defaults.update(overrides)
    return FundamentalsModel(**defaults)


# ── Pure-function tests (no DB needed) ────────────────────────────────────────

def test_row_to_snapshot_preserves_growth_rates():
    """Cache hit must not zero out growth rates stored in the DB row."""
    from app.services.fundamentals_store import _row_to_snapshot

    row = _make_model(revenue_growth_yoy=-0.028, eps_growth_yoy=0.013, share_growth_yoy=-0.037)
    snap = _row_to_snapshot(row)

    assert snap.revenue_growth_yoy == pytest.approx(-0.028)
    assert snap.eps_growth_yoy == pytest.approx(0.013)
    assert snap.share_growth_yoy == pytest.approx(-0.037)


def test_row_to_snapshot_none_growth_stays_none():
    """NULL growth columns (legacy rows) must round-trip as None, not 0."""
    from app.services.fundamentals_store import _row_to_snapshot

    row = _make_model(revenue_growth_yoy=None, eps_growth_yoy=None, share_growth_yoy=None)
    snap = _row_to_snapshot(row)

    assert snap.revenue_growth_yoy is None
    assert snap.eps_growth_yoy is None
    assert snap.share_growth_yoy is None


def test_row_to_snapshot_recomputes_margins():
    """Margins are computed from stored raw fields, not fetched from a 'margin' column."""
    from app.services.fundamentals_store import _row_to_snapshot

    row = _make_model()
    snap = _row_to_snapshot(row)

    assert snap.gross_margin == pytest.approx(169148000000 / 383285000000, rel=1e-4)
    assert snap.current_ratio == pytest.approx(143566000000 / 145308000000, rel=1e-4)


def test_snapshot_to_model_stores_growth_rates():
    """Growth rates computed at EDGAR fetch time must be persisted to DB."""
    from app.services.fundamentals_store import _snapshot_to_model
    from app.data.edgar import FundamentalsSnapshot

    snap = FundamentalsSnapshot(
        symbol="AAPL",
        fiscal_period_end=date(2023, 9, 30),
        filed_date=date(2023, 11, 3),
        cik="0000320193",
        revenue_growth_yoy=-0.028,
        eps_growth_yoy=0.013,
        share_growth_yoy=-0.037,
    )
    model = _snapshot_to_model(snap)

    assert model.revenue_growth_yoy == pytest.approx(-0.028)
    assert model.eps_growth_yoy == pytest.approx(0.013)
    assert model.share_growth_yoy == pytest.approx(-0.037)
    assert model.source == "sec_edgar:v4"


# ── DB-layer tests ────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_get_fundamentals_cache_hit_skips_edgar(session_factory):
    """Fresh DB row must short-circuit; EDGAR must not be called."""
    import app.services.fundamentals_store as store

    async with session_factory() as s:
        s.add(_make_model(fetched_at=datetime.now(timezone.utc)))
        await s.commit()

    edgar_calls: list[str] = []

    async def _fake_to_thread(fn, *args, **kwargs):
        edgar_calls.append(args[0] if args else "unknown")
        return None

    with patch.object(store, "AsyncSessionLocal", session_factory), \
         patch("app.services.fundamentals_store.asyncio.to_thread", side_effect=_fake_to_thread):
        snap = await store.get_fundamentals("AAPL")

    assert snap is not None, "fresh row should be returned"
    assert snap.revenue_growth_yoy == pytest.approx(-0.028)
    assert edgar_calls == [], "EDGAR must not be called on fresh cache hit"


@pytest.mark.asyncio
async def test_get_fundamentals_stale_row_calls_edgar(session_factory):
    """Row older than staleness_days must trigger an EDGAR re-fetch."""
    import app.services.fundamentals_store as store

    stale_time = datetime.now(timezone.utc) - timedelta(days=100)
    async with session_factory() as s:
        s.add(_make_model(fetched_at=stale_time))
        await s.commit()

    edgar_calls: list[str] = []

    async def _fake_to_thread(fn, symbol):
        edgar_calls.append(symbol)
        return None  # EDGAR returns nothing

    with patch.object(store, "AsyncSessionLocal", session_factory), \
         patch("app.services.fundamentals_store.asyncio.to_thread", side_effect=_fake_to_thread):
        result = await store.get_fundamentals("AAPL")

    assert "AAPL" in edgar_calls, "stale row must trigger EDGAR fetch"
    # The refetch returned nothing: the old row stays readable.
    assert result is not None
    assert result.revenue == Decimal("383285000000")


@pytest.mark.asyncio
async def test_get_fundamentals_upserts_on_miss(session_factory):
    """Cache miss should upsert fresh data and return the snapshot."""
    import app.services.fundamentals_store as store
    from app.data.edgar import FundamentalsSnapshot

    fresh_snap = FundamentalsSnapshot(
        symbol="MSFT",
        fiscal_period_end=date(2023, 6, 30),
        filed_date=date(2023, 8, 1),
        cik="0000789019",
        revenue_growth_yoy=0.07,
        eps_growth_yoy=0.12,
        share_growth_yoy=-0.01,
    )

    async def _fake_to_thread(fn, symbol):
        return fresh_snap

    with patch.object(store, "AsyncSessionLocal", session_factory), \
         patch("app.services.fundamentals_store.asyncio.to_thread", side_effect=_fake_to_thread):
        result = await store.get_fundamentals("MSFT")

    assert result is not None
    assert result.symbol == "MSFT"
    assert result.revenue_growth_yoy == pytest.approx(0.07)

    # Verify row was persisted
    async with session_factory() as s:
        row = (await s.execute(
            select(FundamentalsModel).where(FundamentalsModel.symbol == "MSFT")
        )).scalar_one_or_none()
    assert row is not None
    assert row.revenue_growth_yoy == pytest.approx(0.07)
    assert row.source == "sec_edgar:v4"


# ── Reader version and industry code ──────────────────────────────────────────

def _fresh_snap(**overrides):
    from app.data.edgar import FundamentalsSnapshot

    fields: dict = dict(
        symbol="AAPL",
        fiscal_period_end=date(2023, 9, 30),
        filed_date=date(2023, 11, 3),
        cik="0000320193",
        revenue=Decimal("400000000000"),
    )
    fields.update(overrides)
    return FundamentalsSnapshot(**fields)


async def _seed(session_factory, *rows):
    async with session_factory() as s:
        s.add_all(rows)
        await s.commit()


async def _stored(session_factory):
    async with session_factory() as s:
        rows = await s.execute(
            select(FundamentalsModel).order_by(FundamentalsModel.fiscal_period_end)
        )
        return [(r.fiscal_period_end, r.source, r.revenue) for r in rows.scalars()]


async def _lookup(session_factory, fetched):
    """get_fundamentals("AAPL") with EDGAR answering `fetched`; also the fetch count."""
    import app.services.fundamentals_store as store

    with patch("app.data.edgar.get_snapshot", return_value=fetched) as edgar:
        snap = await store.get_fundamentals("AAPL", _session_maker=session_factory)
    return snap, edgar.call_count


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["sec_edgar", "sec_edgar:v2", "sec_edgar:v3"])
async def test_old_reader_row_within_staleness_is_refetched_and_replaced(session_factory, source):
    await _seed(session_factory, _make_model(source=source))

    snap, fetches = await _lookup(session_factory, _fresh_snap())

    assert fetches == 1
    assert snap.revenue == Decimal("400000000000")
    assert await _stored(session_factory) == [
        (date(2023, 9, 30), "sec_edgar:v4", Decimal("400000000000"))
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("source, age_days", [("sec_edgar", 0), (None, 0), ("sec_edgar:v4", 100)])
async def test_failed_refetch_returns_old_row_and_keeps_it(session_factory, source, age_days):
    fetched_at = datetime.now(timezone.utc) - timedelta(days=age_days)
    await _seed(session_factory, _make_model(source=source, fetched_at=fetched_at))

    snap, fetches = await _lookup(session_factory, None)

    assert fetches == 1
    assert snap.revenue == Decimal("383285000000")
    assert await _stored(session_factory) == [
        (date(2023, 9, 30), source, Decimal("383285000000"))
    ]


@pytest.mark.asyncio
async def test_no_row_and_no_edgar_data_is_none(session_factory):
    snap, fetches = await _lookup(session_factory, None)

    assert (snap, fetches) == (None, 1)


@pytest.mark.asyncio
async def test_current_version_row_wins_over_later_period_old_reader_row(session_factory):
    await _seed(
        session_factory,
        _make_model(source="sec_edgar", fiscal_period_end=date(2024, 9, 30), revenue=Decimal("1")),
        _make_model(),
    )

    snap, fetches = await _lookup(session_factory, _fresh_snap())

    assert fetches == 0
    assert snap.fiscal_period_end == date(2023, 9, 30)


@pytest.mark.asyncio
async def test_refetched_earlier_period_is_a_hit_next_time(session_factory):
    """A stale row for a later period must not make every lookup refetch."""
    stale = datetime.now(timezone.utc) - timedelta(days=100)
    await _seed(session_factory, _make_model(fiscal_period_end=date(2024, 9, 30), fetched_at=stale))

    await _lookup(session_factory, _fresh_snap())
    snap, fetches = await _lookup(session_factory, None)

    assert fetches == 0
    assert snap.fiscal_period_end == date(2023, 9, 30)
    assert snap.revenue == Decimal("400000000000")


@pytest.mark.asyncio
async def test_sic_round_trips_and_rebuilds_not_applicable(session_factory):
    await _lookup(session_factory, _fresh_snap(sic=6021))

    snap, fetches = await _lookup(session_factory, None)

    assert fetches == 0
    assert snap.sic == 6021
    assert snap.not_applicable == frozenset({"gross_margin", "current_ratio"})
