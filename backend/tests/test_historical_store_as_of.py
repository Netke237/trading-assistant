"""Read-only historical_store as-of adapter and settled confidence cache guards (#1132).

Covers T3 of P02.2 (#939):
- read_as_of_raw_rows: raw unscaled prices + provenance + verified_seam, zero writes/fetches
- get_as_of_series: daily validation, weekly/monthly start widening without end widening,
  intraday Unavailable
- get_as_of_benchmarks: SPY / sector_map / self; unknown sector -> Unavailable
- get_as_of_trend_inputs: all 6 presets, single DB read for symbol, explicit
  intraday_prices_are_raw, R3-F1 feed_lag_seconds gating & validation, missing intraday
  never silently substitutes daily
- confidence_history.has_complete_settled_history (leaving has_complete_history intact)
- confidence_cache.set_cached(..., is_settled_input=False) and set_cached_if_settled
"""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, time as dtime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.data.confidence_cache as cc
import app.services.confidence_history as ch
import app.services.historical_store as hs
from app.models.ohlcv_daily import OhlcvBase, OhlcvDailyModel, OhlcvHistoryStateModel
from app.services.history_gap_detector import get_nyse_trading_days
from app.services.scheduling_tz import MARKET_TZ


# ── Fixtures & helpers ────────────────────────────────────────────────────────

def _et(d: date, h: int, m: int = 0) -> datetime:
    return datetime.combine(d, dtime(h, m), tzinfo=MARKET_TZ)


def _raw_row_dict(
    d: date,
    close: float = 100.0,
    *,
    open_: float | None = None,
    high: float | None = None,
    low: float | None = None,
    volume: int = 1_000_000,
    adj_factor: float | None = 1.0,
    split_factor: float | None = 1.0,
    div_cash: float | None = 0.0,
    source: str | None = "tiingo",
    fetched_at: datetime | None = None,
) -> dict:
    o = close if open_ is None else open_
    hi = max(o, close) * 1.01 if high is None else high
    lo = min(o, close) * 0.99 if low is None else low
    return {
        "time": d.isoformat(),
        "open": o,
        "high": hi,
        "low": lo,
        "close": close,
        "volume": volume,
        "adj_factor": adj_factor,
        "split_factor": split_factor,
        "div_cash": div_cash,
        "source": source,
        "fetched_at": _et(d, 19, 0) if fetched_at is None else fetched_at,
    }


def _intraday_bar(
    ts: datetime,
    close: float = 100.0,
    *,
    source: str | None = "tradier",
    fetched_at: datetime | None = None,
    volume: int = 10_000,
) -> dict:
    return {
        "time": ts,
        "open": close,
        "high": close * 1.005,
        "low": close * 0.995,
        "close": close,
        "volume": volume,
        "source": source,
        "fetched_at": fetched_at,
    }


@pytest_asyncio.fixture
async def db_factory(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(OhlcvBase.metadata.create_all)
    factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )
    monkeypatch.setattr(hs, "AsyncSessionLocal", factory)
    yield factory
    await engine.dispose()


@pytest.fixture
def conf_cache(monkeypatch, tmp_path):
    """Isolated confidence cache (mirrors test_adjustment_refresh.conf_cache)."""
    monkeypatch.setattr(cc, "_DB_PATH", str(tmp_path / "confidence_cache.db"))
    monkeypatch.setattr(cc, "_store", {})
    monkeypatch.setattr(cc, "_generation", 0, raising=False)
    monkeypatch.setattr(cc, "_symbol_generation", {}, raising=False)
    monkeypatch.setattr(cc, "_clear_generation", 0, raising=False)
    cc._init_db()
    return cc


def _cache_db_keys(cache_mod) -> set[str]:
    conn = sqlite3.connect(cache_mod._DB_PATH)
    try:
        return {k for (k,) in conn.execute("SELECT cache_key FROM confidence_cache")}
    finally:
        conn.close()


async def _seed_rows(
    factory,
    symbol: str,
    rows: list[dict],
    *,
    state: OhlcvHistoryStateModel | None = None,
) -> None:
    async with factory() as db:
        for r in rows:
            fetched_at = r.get("fetched_at")
            if fetched_at is not None and fetched_at.tzinfo is not None:
                # SQLite stores DateTime(timezone=True) as naive wall clock without
                # converting offsets; store UTC just like historical_store._utcnow().
                fetched_at = fetched_at.astimezone(timezone.utc)
            db.add(
                OhlcvDailyModel(
                    symbol=symbol,
                    date=date.fromisoformat(r["time"]),
                    open=r["open"],
                    high=r["high"],
                    low=r["low"],
                    close=r["close"],
                    volume=r["volume"],
                    adj_factor=r.get("adj_factor"),
                    split_factor=r.get("split_factor"),
                    div_cash=r.get("div_cash"),
                    source=r.get("source"),
                    fetched_at=fetched_at,
                )
            )
        if state is not None:
            db.add(state)
        await db.commit()


async def _count_ohlcv_rows(factory, symbol: str | None = None) -> int:
    async with factory() as db:
        stmt = select(func.count()).select_from(OhlcvDailyModel)
        if symbol is not None:
            stmt = stmt.where(OhlcvDailyModel.symbol == symbol)
        return (await db.execute(stmt)).scalar_one()


def _forbid_providers(monkeypatch) -> list[str]:
    calls: list[str] = []

    async def _fail_fetch_chain(*args, **kwargs):
        calls.append("_fetch_chain")
        raise AssertionError("provider fetch must never be called by as-of adapters")

    def _fail_yf(*args, **kwargs):
        calls.append("_yfinance_fetch")
        raise AssertionError("yfinance must never be called by as-of adapters")

    async def _fail_tiingo(*args, **kwargs):
        calls.append("tiingo")
        raise AssertionError("tiingo must never be called by as-of adapters")

    monkeypatch.setattr(hs, "_fetch_chain", _fail_fetch_chain)
    monkeypatch.setattr(hs, "_yfinance_fetch", _fail_yf)
    monkeypatch.setattr(hs, "fetch_historical_candles", _fail_tiingo)
    return calls


# ── read_as_of_raw_rows ───────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_read_as_of_raw_rows_returns_unscaled_provenance_and_seam_read_only(
    db_factory, monkeypatch
):
    calls = _forbid_providers(monkeypatch)
    d1 = date(2026, 3, 2)
    d2 = date(2026, 3, 3)
    d3 = date(2026, 3, 4)
    # Deliberately store raw close=100 with adj_factor=0.5 so adjusted would be 50.
    seam_state = OhlcvHistoryStateModel(
        symbol="AAPL",
        seam_date=d2,
        old_source="alpaca",
        seam_signature="abc123",
    )
    naive_fetch = _et(d1, 19, 0).replace(tzinfo=None)
    await _seed_rows(
        db_factory,
        "AAPL",
        [
            _raw_row_dict(d1, 100.0, adj_factor=0.5, split_factor=2.0, div_cash=0.25,
                          source="tiingo", fetched_at=naive_fetch),
            _raw_row_dict(d2, 102.0, adj_factor=0.5, split_factor=1.0, div_cash=0.0,
                          source="tiingo", fetched_at=_et(d2, 19, 0)),
            _raw_row_dict(d3, 104.0, adj_factor=0.5, split_factor=1.0, div_cash=0.0,
                          source="tiingo", fetched_at=_et(d3, 19, 0)),
        ],
        state=seam_state,
    )
    before_count = await _count_ohlcv_rows(db_factory)

    # as_of on d2 caps results to min(end=d3, as_of_et_date=d2) = d2.
    rows, seam = await hs.read_as_of_raw_rows(
        "AAPL", d1, d3, as_of=_et(d2, 20, 0)
    )

    assert calls == []
    assert await _count_ohlcv_rows(db_factory) == before_count
    assert [r["time"] for r in rows] == [d1.isoformat(), d2.isoformat()]
    assert rows[0]["close"] == pytest.approx(100.0)  # raw, unscaled
    assert rows[0]["adj_factor"] == pytest.approx(0.5)
    assert rows[0]["split_factor"] == pytest.approx(2.0)
    assert rows[0]["div_cash"] == pytest.approx(0.25)
    assert rows[0]["source"] == "tiingo"
    assert rows[0]["fetched_at"].tzinfo == timezone.utc
    assert seam == {
        "seam_date": d2,
        "old_source": "alpaca",
        "seam_signature": "abc123",
    }


@pytest.mark.asyncio
async def test_read_as_of_raw_rows_accepts_caller_db_session_and_rejects_naive_as_of(
    db_factory, monkeypatch
):
    calls = _forbid_providers(monkeypatch)
    d1 = date(2026, 3, 2)
    await _seed_rows(db_factory, "MSFT", [_raw_row_dict(d1, 400.0)])

    with pytest.raises(ValueError, match="timezone-aware"):
        await hs.read_as_of_raw_rows("MSFT", d1, d1, as_of=datetime(2026, 3, 2, 20, 0))

    async with db_factory() as db:
        rows, seam = await hs.read_as_of_raw_rows(
            "MSFT", d1, d1, as_of=_et(d1, 20, 0), db=db
        )
    assert calls == []
    assert len(rows) == 1
    assert rows[0]["close"] == pytest.approx(400.0)
    assert seam is None


# ── get_as_of_series ──────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_get_as_of_series_daily_scales_filters_provisional_and_post_as_of(
    db_factory, monkeypatch
):
    calls = _forbid_providers(monkeypatch)
    days = get_nyse_trading_days(date(2026, 3, 2), date(2026, 3, 6))
    d1, d2, d3, d4, d5 = days
    await _seed_rows(
        db_factory,
        "AAPL",
        [
            _raw_row_dict(d1, 100.0, adj_factor=0.5, fetched_at=_et(d1, 19, 0)),
            # Unhealed provisional row: fetched before 18:00 ET on d2
            _raw_row_dict(d2, 101.0, adj_factor=0.5, fetched_at=_et(d2, 15, 0)),
            # Settled row, fetched after as_of (d4 evening)
            _raw_row_dict(d3, 102.0, adj_factor=0.5, fetched_at=_et(d4, 21, 0)),
            _raw_row_dict(d4, 103.0, adj_factor=0.5, fetched_at=_et(d4, 19, 0)),
            # Settled row after as_of date (must never be read)
            _raw_row_dict(d5, 104.0, adj_factor=0.5, fetched_at=_et(d5, 19, 0)),
        ],
    )
    as_of = _et(d4, 20, 0)

    strict = await hs.get_as_of_series(
        "AAPL", d1, d5, as_of=as_of, timeframe="daily", required_warmup_bars=2
    )
    assert calls == []
    assert [b.bar_date for b in strict.bars] == [d1, d4]
    assert strict.bars[0].close == pytest.approx(50.0)  # scaled by adj_factor=0.5
    assert strict.bars[1].close == pytest.approx(51.5)
    assert strict.diagnostic.excluded_provisional == 1
    assert strict.diagnostic.excluded_late_publication == 1
    assert strict.diagnostic.is_point_in_time is True
    assert "history_gap" in strict.diagnostic.reasons
    assert strict.diagnostic.gap_dates == (d2, d3)
    assert strict.freshness == "Current"
    assert strict.diagnostic.session_basis == "NYSE/close-16:00ET/16:00ET+2h-settle"

    relaxed = await hs.get_as_of_series(
        "AAPL",
        d1,
        d5,
        as_of=as_of,
        timeframe="daily",
        required_warmup_bars=2,
        allow_post_as_of_fetch=True,
    )
    assert [b.bar_date for b in relaxed.bars] == [d1, d3, d4]
    assert relaxed.diagnostic.is_point_in_time is False
    assert "fetched_after_as_of" in relaxed.diagnostic.reasons


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rows_builder, expected_issue",
    [
        (
            lambda ds: [
                _raw_row_dict(ds[0], 10.0, fetched_at=_et(ds[0], 19, 0)),
                _raw_row_dict(ds[1], 80.0, fetched_at=_et(ds[1], 19, 0)),
            ],
            "jump",
        ),
        (
            lambda ds: [
                _raw_row_dict(ds[0], 100.0, adj_factor=0.98, fetched_at=_et(ds[0], 19, 0)),
                _raw_row_dict(ds[1], 100.0, adj_factor=1.0, fetched_at=_et(ds[1], 19, 0)),
            ],
            "batch_step",
        ),
        (
            lambda ds: [
                _raw_row_dict(ds[0], 100.0, source="alpaca", fetched_at=_et(ds[0], 19, 0)),
                _raw_row_dict(ds[1], 100.5, source="tiingo", fetched_at=_et(ds[1], 19, 0)),
            ],
            "mixed_basis",
        ),
        (
            lambda ds: [
                _raw_row_dict(ds[0], 100.0, adj_factor=0.99, source="tiingo", fetched_at=_et(ds[0], 19, 0)),
                _raw_row_dict(ds[1], 99.0, adj_factor=1.0, div_cash=1.0, source="tiingo", fetched_at=_et(ds[1], 19, 0)),
            ],
            "pre_action_fetch",
        ),
    ],
)
async def test_get_as_of_series_catches_stale_adjustment_reasons(
    db_factory, monkeypatch, rows_builder, expected_issue
):
    _forbid_providers(monkeypatch)
    days = get_nyse_trading_days(date(2026, 3, 2), date(2026, 3, 3))
    await _seed_rows(db_factory, "BAD", rows_builder(days))
    series = await hs.get_as_of_series(
        "BAD", days[0], days[-1], as_of=_et(days[-1], 20, 0), required_warmup_bars=1
    )
    assert expected_issue in series.diagnostic.adjustment_issues
    assert series.diagnostic.basis_coherent is False
    assert series.freshness == "Unavailable"
    assert series.bars == ()
    assert series.cache_safe is False


@pytest.mark.asyncio
async def test_get_as_of_series_respects_verified_seam(db_factory, monkeypatch):
    from app.services.history_basis import seam_signature

    _forbid_providers(monkeypatch)
    d1, d2 = get_nyse_trading_days(date(2026, 3, 2), date(2026, 3, 3))
    f1, f2 = _et(d1, 19, 0), _et(d2, 19, 0)
    left = (d1, 100.0, 0.98, 1.0, 0.0, "tiingo", f1)
    right = (d2, 100.0, 1.0, 1.0, 0.0, "alpaca", f2)
    good_sig = seam_signature(left, right)

    await _seed_rows(
        db_factory,
        "SEAM",
        [
            _raw_row_dict(d1, 100.0, adj_factor=0.98, source="tiingo", fetched_at=f1),
            _raw_row_dict(d2, 100.0, adj_factor=1.0, source="alpaca", fetched_at=f2),
        ],
        state=OhlcvHistoryStateModel(
            symbol="SEAM",
            seam_date=d2,
            old_source="tiingo",
            seam_signature=good_sig,
        ),
    )
    ok_series = await hs.get_as_of_series(
        "SEAM", d1, d2, as_of=_et(d2, 20, 0), required_warmup_bars=1
    )
    assert ok_series.diagnostic.basis_coherent is True
    assert ok_series.diagnostic.adjustment_issues == ()
    assert ok_series.freshness == "Current"
    assert len(ok_series.bars) == 2

    # Same rows with a bad signature must fail closed.
    await _seed_rows(
        db_factory,
        "BADS",
        [
            _raw_row_dict(d1, 100.0, adj_factor=0.98, source="tiingo", fetched_at=f1),
            _raw_row_dict(d2, 100.0, adj_factor=1.0, source="alpaca", fetched_at=f2),
        ],
        state=OhlcvHistoryStateModel(
            symbol="BADS",
            seam_date=d2,
            old_source="tiingo",
            seam_signature="wrong-signature",
        ),
    )
    bad_series = await hs.get_as_of_series(
        "BADS", d1, d2, as_of=_et(d2, 20, 0), required_warmup_bars=1
    )
    assert bad_series.diagnostic.basis_coherent is False
    assert "mixed_basis" in bad_series.diagnostic.adjustment_issues
    assert bad_series.freshness == "Unavailable"
    assert bad_series.bars == ()


@pytest.mark.asyncio
async def test_get_as_of_series_weekly_and_monthly_widen_start_never_widen_end(
    db_factory, monkeypatch
):
    _forbid_providers(monkeypatch)
    # Full Jan 2026 + Feb 2026 daily rows
    all_days = get_nyse_trading_days(date(2026, 1, 2), date(2026, 2, 27))
    await _seed_rows(
        db_factory,
        "SPY",
        [_raw_row_dict(d, 500.0 + i * 0.5) for i, d in enumerate(all_days)],
    )
    as_of = _et(date(2026, 3, 2), 20, 0)

    # Weekly: start is Wednesday 2026-01-07, end is Wednesday 2026-01-21.
    # Start must widen back to Mon 2026-01-05 (yielding complete week ending 2026-01-09),
    # while end MUST NOT widen past Wed 2026-01-21 (trailing partial week stays forming!).
    weekly = await hs.get_as_of_series(
        "SPY",
        date(2026, 1, 7),
        date(2026, 1, 21),
        as_of=as_of,
        timeframe="weekly",
        required_warmup_bars=1,
    )
    assert [b.bar_date for b in weekly.bars] == [date(2026, 1, 9), date(2026, 1, 16)]
    assert weekly.forming_observation is not None
    assert weekly.forming_observation.is_forming is True
    assert weekly.forming_observation.bar_date == date(2026, 1, 23)
    # Ensure trailing partial week close is Wednesday's close, not Friday's!
    wed_idx = all_days.index(date(2026, 1, 21))
    assert weekly.forming_observation.close == pytest.approx(500.0 + wed_idx * 0.5)

    # Monthly: start is mid-January 2026-01-15, end is mid-February 2026-02-18.
    # Start widens back to 2026-01-02 (complete January bar), end does NOT widen past 2026-02-18.
    monthly = await hs.get_as_of_series(
        "SPY",
        date(2026, 1, 15),
        date(2026, 2, 18),
        as_of=as_of,
        timeframe="monthly",
        required_warmup_bars=1,
    )
    assert [b.bar_date for b in monthly.bars] == [date(2026, 1, 30)]
    assert monthly.forming_observation is not None
    assert monthly.forming_observation.is_forming is True
    assert monthly.forming_observation.bar_date == date(2026, 2, 27)
    feb18_idx = all_days.index(date(2026, 2, 18))
    assert monthly.forming_observation.close == pytest.approx(500.0 + feb18_idx * 0.5)


@pytest.mark.asyncio
@pytest.mark.parametrize("tf", ["5min", "15min", "1h", "4h"])
async def test_get_as_of_series_intraday_returns_unavailable(db_factory, monkeypatch, tf):
    calls = _forbid_providers(monkeypatch)
    as_of = _et(date(2026, 3, 4), 14, 0)
    series = await hs.get_as_of_series(
        "AAPL", date(2026, 3, 2), date(2026, 3, 4), as_of=as_of, timeframe=tf
    )
    assert calls == []
    assert series.freshness == "Unavailable"
    assert series.bars == ()
    assert "intraday_history_unavailable" in series.diagnostic.reasons
    assert series.cache_safe is False


# ── get_as_of_benchmarks ──────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_get_as_of_benchmarks_resolves_sector_and_flags_unknown_sector(
    db_factory, monkeypatch
):
    calls = _forbid_providers(monkeypatch)
    days = get_nyse_trading_days(date(2026, 3, 2), date(2026, 3, 4))
    for sym, px in [("SPY", 500.0), ("XLK", 200.0), ("AAPL", 180.0), ("ZZZZ", 50.0)]:
        await _seed_rows(db_factory, sym, [_raw_row_dict(d, px) for d in days])

    as_of = _et(days[-1], 20, 0)
    known = await hs.get_as_of_benchmarks(
        "AAPL", days[0], days[-1], as_of=as_of, required_warmup_bars=1
    )
    assert calls == []
    assert known.market_symbol == "SPY"
    assert known.market_available is True
    assert known.sector_name == "Technology"
    assert known.sector_etf == "XLK"
    assert known.sector_available is True
    assert known.sector_series is not None and len(known.sector_series.bars) == 3
    assert known.self_available is True

    unknown = await hs.get_as_of_benchmarks(
        "ZZZZ", days[0], days[-1], as_of=as_of, required_warmup_bars=1
    )
    assert unknown.market_available is True
    assert unknown.self_available is True
    assert unknown.sector_etf is None
    assert unknown.sector_available is False
    assert unknown.sector_series is not None
    assert unknown.sector_series.freshness == "Unavailable"
    assert "sector_benchmark_unknown" in unknown.sector_series.diagnostic.reasons
    assert unknown.sector_series.cache_safe is False


# ── get_as_of_trend_inputs ────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize(
    "preset, expected_primary, expected_pullback, expected_trigger",
    [
        ("Intraday", ("1h",), "15min", "5min"),
        ("Swing", ("daily",), "4h", "1h"),
        ("Position", ("weekly",), "daily", "4h"),
        ("Quarterly", ("weekly",), "daily", "daily"),
        ("SemiAnnual", ("weekly", "monthly"), "daily", "daily"),
        ("Annual", ("monthly", "weekly"), "weekly", "daily"),
    ],
)
async def test_get_as_of_trend_inputs_all_presets_load_daily_once(
    db_factory, monkeypatch, preset, expected_primary, expected_pullback, expected_trigger
):
    calls = _forbid_providers(monkeypatch)
    days = get_nyse_trading_days(date(2026, 1, 2), date(2026, 3, 6))
    for sym, px in [("SPY", 500.0), ("XLK", 200.0), ("AAPL", 180.0)]:
        await _seed_rows(db_factory, sym, [_raw_row_dict(d, px) for d in days])

    read_calls: list[str] = []
    orig_read = hs.read_as_of_raw_rows

    async def _counting_read(symbol, *args, **kwargs):
        read_calls.append(symbol)
        return await orig_read(symbol, *args, **kwargs)

    monkeypatch.setattr(hs, "read_as_of_raw_rows", _counting_read)

    as_of = _et(date(2026, 3, 6), 20, 0)
    bundle = await hs.get_as_of_trend_inputs(
        "AAPL", preset, as_of=as_of, start=date(2026, 1, 2)
    )

    assert calls == []
    assert read_calls.count("AAPL") == 1
    assert tuple(s.timeframe for s in bundle.primary_series) == expected_primary
    assert bundle.pullback_series.timeframe == expected_pullback
    assert bundle.trigger_series.timeframe == expected_trigger
    assert bundle.benchmarks.market_available is True
    assert bundle.benchmarks.sector_available is True
    assert bundle.benchmarks.self_available is True

    # Missing intraday_bars must yield Unavailable intraday_history_unavailable,
    # never substituting daily bars.
    all_role_series = (*bundle.primary_series, bundle.pullback_series, bundle.trigger_series)
    for s in all_role_series:
        if s.timeframe in ("5min", "15min", "1h", "4h"):
            assert s.freshness == "Unavailable"
            assert s.bars == ()
            assert "intraday_history_unavailable" in s.diagnostic.reasons
        else:
            assert s.freshness != "Unavailable"
            assert len(s.bars) > 0


@pytest.mark.asyncio
async def test_get_as_of_trend_inputs_requires_explicit_intraday_prices_are_raw(
    db_factory, monkeypatch
):
    _forbid_providers(monkeypatch)
    as_of = _et(date(2026, 3, 4), 12, 0)
    with pytest.raises(ValueError, match="intraday_prices_are_raw"):
        await hs.get_as_of_trend_inputs(
            "AAPL",
            "Intraday",
            as_of=as_of,
            intraday_bars={"1h": [], "15min": [], "5min": []},
            intraday_prices_are_raw=None,
        )


@pytest.mark.asyncio
async def test_get_as_of_trend_inputs_scalar_feed_lag_gated_to_tradier_intervals(
    db_factory, monkeypatch
):
    _forbid_providers(monkeypatch)
    # as_of = 11:05 ET.
    # 1h bar starting 10:00 ET ends at 11:00 ET -> settled with lag 0, forming with lag 900!
    # 4h bar starting 06:00 ET (span 18000s = 5h) ends at 11:00 ET -> settled with lag 0!
    # 15min bar starting 10:45 ET ends at 11:00 ET (+900s -> 11:15 ET -> forming!).
    # 5min bar starting 10:55 ET ends at 11:00 ET (+900s -> 11:15 ET -> forming!).
    as_of = _et(date(2026, 3, 4), 11, 5)
    intraday = {
        "1h": [_intraday_bar(_et(date(2026, 3, 4), 10, 0), fetched_at=_et(date(2026, 3, 4), 11, 1))],
        "15min": [_intraday_bar(_et(date(2026, 3, 4), 10, 45), fetched_at=_et(date(2026, 3, 4), 11, 1))],
        "5min": [_intraday_bar(_et(date(2026, 3, 4), 10, 55), fetched_at=_et(date(2026, 3, 4), 11, 1))],
        "4h": [_intraday_bar(_et(date(2026, 3, 4), 6, 0), fetched_at=_et(date(2026, 3, 4), 11, 1))],
    }

    bundle = await hs.get_as_of_trend_inputs(
        "AAPL",
        "Intraday",
        as_of=as_of,
        intraday_bars=intraday,
        intraday_prices_are_raw=False,
        feed_lag_seconds=900,
    )
    h1 = bundle.primary_series[0]
    m15 = bundle.pullback_series
    m5 = bundle.trigger_series
    assert len(h1.bars) == 1 and h1.diagnostic.session_basis == "intraday:1h"
    assert m15.bars == () and m15.diagnostic.session_basis == "intraday:15min+lag900s"
    assert m5.bars == () and m5.diagnostic.session_basis == "intraday:5min+lag900s"

    # Also verify 4h gets lag 0 under scalar feed_lag_seconds=900 (Swing pullback=4h, trigger=1h).
    swing = await hs.get_as_of_trend_inputs(
        "AAPL",
        "Swing",
        as_of=as_of,
        intraday_bars=intraday,
        intraday_prices_are_raw=False,
        feed_lag_seconds=900,
    )
    assert len(swing.pullback_series.bars) == 1
    assert swing.pullback_series.diagnostic.session_basis == "intraday:4h"
    assert len(swing.trigger_series.bars) == 1
    assert swing.trigger_series.diagnostic.session_basis == "intraday:1h"

    # Explicit Mapping[str, int] overrides per timeframe (including 1h!).
    overridden = await hs.get_as_of_trend_inputs(
        "AAPL",
        "Intraday",
        as_of=as_of,
        intraday_bars=intraday,
        intraday_prices_are_raw=False,
        feed_lag_seconds={"1h": 600, "15min": 0, "5min": 0},
    )
    assert overridden.primary_series[0].bars == ()
    assert overridden.primary_series[0].diagnostic.session_basis == "intraday:1h+lag600s"
    assert len(overridden.pullback_series.bars) == 1
    assert overridden.pullback_series.diagnostic.session_basis == "intraday:15min"
    assert len(overridden.trigger_series.bars) == 1
    assert overridden.trigger_series.diagnostic.session_basis == "intraday:5min"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_lag",
    [-1, -900, True, False, {"15min": -1}, {"1h": True}, {"5min": False}],
)
async def test_get_as_of_trend_inputs_rejects_invalid_feed_lag(
    db_factory, monkeypatch, bad_lag
):
    _forbid_providers(monkeypatch)
    with pytest.raises(ValueError, match="feed_lag_seconds"):
        await hs.get_as_of_trend_inputs(
            "AAPL",
            "Intraday",
            as_of=_et(date(2026, 3, 4), 12, 0),
            intraday_bars={"1h": [], "15min": [], "5min": []},
            intraday_prices_are_raw=False,
            feed_lag_seconds=bad_lag,
        )


# ── confidence_history.has_complete_settled_history ───────────────────────────

def _settled_series(n: int, end: date = date(2026, 6, 10)) -> tuple[list[dict], datetime]:
    days = get_nyse_trading_days(end - timedelta(days=n * 2 + 30), end)[-n:]
    bars = [_raw_row_dict(d, 100.0 + i * 0.01) for i, d in enumerate(days)]
    return bars, _et(days[-1], 20, 0)


def test_has_complete_settled_history_and_legacy_contract():
    max_intraday = ch._max_bars("Intraday")
    # Legacy helper remains 100% unchanged.
    assert ch.has_complete_history("Intraday", [{}] * max_intraday) is True
    assert ch.has_complete_history("Intraday", [{}] * (max_intraday - 1)) is False

    bars, as_of = _settled_series(max_intraday)
    assert ch.has_complete_settled_history(
        "Intraday", bars, as_of=as_of, prices_are_raw=True
    ) is True

    # Forming bar pushes length over max_bars while settled count is short -> False.
    next_td = get_nyse_trading_days(as_of.date() + timedelta(days=1), as_of.date() + timedelta(days=7))[0]
    forming_bar = _raw_row_dict(next_td, 105.0, fetched_at=_et(next_td, 12, 0))
    short_plus_forming = bars[:-1] + [forming_bar]
    assert len(short_plus_forming) == max_intraday
    assert ch.has_complete_settled_history(
        "Intraday", short_plus_forming, as_of=_et(next_td, 13, 0), prices_are_raw=True
    ) is False

    # Forming bar present even when settled count alone >= max_bars -> False.
    full_plus_forming = bars + [forming_bar]
    assert ch.has_complete_settled_history(
        "Intraday", full_plus_forming, as_of=_et(next_td, 13, 0), prices_are_raw=True
    ) is False

    # Missing provenance fails when require_provenance=True, passes when False.
    stripped = [{k: v for k, v in b.items() if k not in ("fetched_at", "source")} for b in bars]
    assert ch.has_complete_settled_history(
        "Intraday", stripped, as_of=as_of, prices_are_raw=True, require_provenance=True
    ) is False
    assert ch.has_complete_settled_history(
        "Intraday", stripped, as_of=as_of, prices_are_raw=True, require_provenance=False
    ) is True


# ── confidence_cache guards ───────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_confidence_cache_set_cached_unsettled_writes_nothing(conf_cache):
    assert conf_cache.BARS_BASIS_VERSION == "b5"
    key = conf_cache.cache_key("AAPL", "Bullish", "Swing")
    await conf_cache.set_cached(key, {"confidence": 0.72, "sample_size": 50}, is_settled_input=False)
    assert conf_cache.get_cached(key) is None
    assert _cache_db_keys(conf_cache) == set()

    # Default (is_settled_input=True) keeps existing behavior unchanged.
    await conf_cache.set_cached(key, {"confidence": 0.72, "sample_size": 50})
    assert conf_cache.get_cached(key) == {"confidence": 0.72, "sample_size": 50}
    assert _cache_db_keys(conf_cache) == {key}


@pytest.mark.asyncio
async def test_set_cached_if_settled_accepts_valid_and_rejects_contaminated_inputs(conf_cache):
    days = get_nyse_trading_days(date(2026, 3, 2), date(2026, 3, 6))
    valid_bars = [_raw_row_dict(d, 100.0 + i) for i, d in enumerate(days)]
    as_of = _et(days[-1], 20, 0)
    k_ok = conf_cache.cache_key("AAPL", "Bullish", "Swing")

    # Reject forming bar (before 18:00 ET settle)
    k_forming = conf_cache.cache_key("FORM", "Bullish", "Swing")
    forming_bars = valid_bars[:-1] + [_raw_row_dict(days[-1], 105.0, fetched_at=_et(days[-1], 14, 0))]
    assert await conf_cache.set_cached_if_settled(
        k_forming, {"confidence": 0.6}, bars=forming_bars, as_of=_et(days[-1], 15, 0), prices_are_raw=True
    ) is False
    assert conf_cache.get_cached(k_forming) is None
    assert k_forming not in _cache_db_keys(conf_cache)

    # Reject provisional row
    k_prov = conf_cache.cache_key("PROV", "Bullish", "Swing")
    prov_bars = valid_bars[:-1] + [_raw_row_dict(days[-1], 105.0, fetched_at=_et(days[-1], 15, 0))]
    assert await conf_cache.set_cached_if_settled(
        k_prov, {"confidence": 0.6}, bars=prov_bars, as_of=as_of, prices_are_raw=True
    ) is False
    assert conf_cache.get_cached(k_prov) is None
    assert k_prov not in _cache_db_keys(conf_cache)

    # Reject missing-provenance (_read_bars-shape dicts)
    k_strip = conf_cache.cache_key("STRIP", "Bullish", "Swing")
    read_bars_shape = [
        {"time": b["time"], "open": b["open"], "high": b["high"], "low": b["low"],
         "close": b["close"], "volume": b["volume"]}
        for b in valid_bars
    ]
    assert await conf_cache.set_cached_if_settled(
        k_strip, {"confidence": 0.6}, bars=read_bars_shape, as_of=as_of, prices_are_raw=True
    ) is False
    assert conf_cache.get_cached(k_strip) is None
    assert k_strip not in _cache_db_keys(conf_cache)

    # Reject incoherent adjustment (8x reverse split jump)
    k_adj = conf_cache.cache_key("ADJ", "Bullish", "Swing")
    jump_bars = [
        _raw_row_dict(days[0], 10.0),
        _raw_row_dict(days[1], 80.0),
    ]
    assert await conf_cache.set_cached_if_settled(
        k_adj, {"confidence": 0.6}, bars=jump_bars, as_of=_et(days[1], 20, 0), prices_are_raw=True
    ) is False
    assert conf_cache.get_cached(k_adj) is None
    assert k_adj not in _cache_db_keys(conf_cache)

    # Accept valid settled provenance-bearing rows -> writes both memory and SQLite
    assert await conf_cache.set_cached_if_settled(
        k_ok, {"confidence": 0.81, "sample_size": 120}, bars=valid_bars, as_of=as_of, prices_are_raw=True
    ) is True
    assert conf_cache.get_cached(k_ok) == {"confidence": 0.81, "sample_size": 120}
    assert _cache_db_keys(conf_cache) == {k_ok}


@pytest.mark.asyncio
async def test_trend_inputs_semiannual_midweek_month_start_has_zero_incomplete_periods(db_factory, monkeypatch):
    """Code audit F3: SemiAnnual/Annual on a month starting mid-week (2025-01-02 Thu)
    must not feed a mid-week start into weekly resampling and falsely report
    excluded_incomplete_periods=1 on a clean settled history."""
    _forbid_providers(monkeypatch)
    days = get_nyse_trading_days(date(2024, 12, 26), date(2025, 2, 28))
    await _seed_rows(db_factory, "AAPL", [_raw_row_dict(d, 150.0 + i * 0.1) for i, d in enumerate(days)])
    await _seed_rows(db_factory, "SPY", [_raw_row_dict(d, 500.0 + i * 0.1) for i, d in enumerate(days)])
    await _seed_rows(db_factory, "XLK", [_raw_row_dict(d, 200.0 + i * 0.1) for i, d in enumerate(days)])

    monkeypatch.setattr(
        "app.data.sector_map.sector_for_symbol",
        lambda sym: ("Technology", "XLK") if sym == "AAPL" else (None, None),
    )

    bundle = await hs.get_as_of_trend_inputs(
        "AAPL",
        "SemiAnnual",
        as_of=_et(date(2025, 2, 28), 19, 0),
        start=date(2025, 1, 15),
    )
    weekly, monthly = bundle.primary_series
    assert weekly.timeframe == "weekly"
    assert monthly.timeframe == "monthly"
    assert weekly.diagnostic.excluded_incomplete_periods == 0
    assert monthly.diagnostic.excluded_incomplete_periods == 0
    assert "incomplete_period" not in weekly.diagnostic.reasons
    assert "incomplete_period" not in monthly.diagnostic.reasons
