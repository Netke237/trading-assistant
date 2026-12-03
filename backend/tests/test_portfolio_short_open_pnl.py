"""SHORT-STOCK-OPEN-PNL (#768) -- open P&L of a short stock position.

A short (`SYMBOL|STOCK` + `Bearish`) loses when the price rises. GET
/api/portfolio, and the equity snapshot it writes, must say so. A Bearish
OPTION is a long put and keeps the long rule.
"""
from __future__ import annotations

import math
from contextlib import contextmanager
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models  # noqa: F401  (registers all tables on Base.metadata)
from app.database import Base, get_db
from app.models.closed_position import EquitySnapshotModel
from app.models.portfolio import PortfolioPositionModel
from app.routers.portfolio import router as portfolio_router

SHORT = ("XOM|STOCK", "Bearish")
LONG = ("AAPL|STOCK", "Bullish")
CALL = ("MSFT|400|2027-01-15|C", "Bullish")
PUT = ("NVDA|100|2027-01-15|P", "Bearish")


@pytest_asyncio.fixture
async def env():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:",
                                 connect_args={"check_same_thread": False})
    Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def _get_db():
        async with Session() as s:
            yield s

    test_app = FastAPI()
    test_app.include_router(portfolio_router)
    test_app.dependency_overrides[get_db] = _get_db
    async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://t") as c:
        yield c, Session
    await engine.dispose()


async def _add(Session, rec_id: str, kind: tuple[str, str], entry: float, qty: int) -> None:
    contract, direction = kind
    async with Session() as s:
        s.add(PortfolioPositionModel(
            rec_id=rec_id, symbol=contract.split("|")[0], contract=contract,
            direction=direction, entry_price=entry, qty=qty, entry_date="2026-11-01",
            targets=[],
        ))
        await s.commit()


@contextmanager
def _quotes(prices: dict[str, float]):
    async def _quote(_client, contract):
        return {"price": prices[contract], "delta": None, "theta": None, "ivRank": None}

    with patch("app.routers.portfolio.fetch_contract_quote_async", side_effect=_quote), \
         patch("app.routers.portfolio.fetch_price_async", new=AsyncMock(return_value=100.0)):
        yield


async def _open_rows(client, prices) -> dict[str, dict]:
    with _quotes(prices):
        resp = await client.get("/api/portfolio")
    assert resp.status_code == 200, resp.text
    return {row["recId"]: row for row in resp.json()}


async def _snapshot(Session) -> EquitySnapshotModel:
    async with Session() as s:
        return (await s.execute(select(EquitySnapshotModel))).scalar_one()


@pytest.mark.asyncio
async def test_losing_short_stock_reads_as_a_loss(env):
    client, Session = env
    await _add(Session, "S", SHORT, entry=100.0, qty=10)

    row = (await _open_rows(client, {SHORT[0]: 112.0}))["S"]

    assert row["pnlDollar"] == -120.0
    assert row["pnlPct"] == -12.0
    snap = await _snapshot(Session)
    assert snap.open_pnl == -120.0
    # entry cost 1000 plus the -120 open P&L, not the 1120 it costs to buy back
    assert snap.open_value == 880.0
    assert snap.total_value == 880.0


@pytest.mark.asyncio
async def test_winning_short_stock_reads_as_a_gain(env):
    client, Session = env
    await _add(Session, "S", SHORT, entry=100.0, qty=10)

    row = (await _open_rows(client, {SHORT[0]: 91.5}))["S"]

    assert row["pnlDollar"] == 85.0
    assert row["pnlPct"] == 8.5
    snap = await _snapshot(Session)
    assert snap.open_pnl == 85.0
    assert snap.open_value == 1085.0


@pytest.mark.asyncio
async def test_flat_short_stock_has_no_minus_sign(env):
    client, Session = env
    await _add(Session, "S", SHORT, entry=100.0, qty=10)

    row = (await _open_rows(client, {SHORT[0]: 100.0}))["S"]

    for key in ("pnlDollar", "pnlPct"):
        assert row[key] == 0.0
        assert math.copysign(1.0, row[key]) == 1.0, key


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,mult", [(LONG, 1), (CALL, 100), (PUT, 100)])
async def test_long_stock_and_long_options_are_unchanged(env, kind, mult):
    client, Session = env
    await _add(Session, "P", kind, entry=10.0, qty=2)

    row = (await _open_rows(client, {kind[0]: 12.0}))["P"]

    assert row["pnlDollar"] == 4.0 * mult
    assert row["pnlPct"] == 20.0
    snap = await _snapshot(Session)
    assert snap.open_pnl == 4.0 * mult
    assert snap.open_value == 24.0 * mult


@pytest.mark.asyncio
async def test_mixed_book_snapshot_sums_both_sides(env):
    client, Session = env
    await _add(Session, "S", SHORT, entry=100.0, qty=10)
    await _add(Session, "L", LONG, entry=200.0, qty=5)
    await _add(Session, "P", PUT, entry=3.0, qty=1)

    await _open_rows(client, {SHORT[0]: 110.0, LONG[0]: 210.0, PUT[0]: 2.5})

    snap = await _snapshot(Session)
    assert snap.open_pnl == -100.0 + 50.0 - 50.0
    assert snap.open_value == 900.0 + 1050.0 + 250.0
    assert snap.total_value == 2200.0


@pytest.mark.asyncio
async def test_total_value_falls_when_a_short_loses(env):
    client, Session = env
    await _add(Session, "S", SHORT, entry=100.0, qty=10)

    await _open_rows(client, {SHORT[0]: 100.0})
    before = (await _snapshot(Session)).total_value
    await _open_rows(client, {SHORT[0]: 130.0})
    after = (await _snapshot(Session)).total_value

    assert after - before == -300.0


@pytest.mark.asyncio
async def test_open_pnl_equals_realized_pnl_of_closing_at_the_same_price(env):
    client, Session = env
    await _add(Session, "S", SHORT, entry=100.0, qty=10)
    row = (await _open_rows(client, {SHORT[0]: 112.0}))["S"]

    with _quotes({SHORT[0]: 112.0}):
        closed = await client.post("/api/portfolio/S/close", json={"exitPrice": 112.0})

    assert closed.status_code == 201, closed.text
    assert closed.json()["realizedPnlDollar"] == row["pnlDollar"]
    assert closed.json()["realizedPnlPct"] == row["pnlPct"]
