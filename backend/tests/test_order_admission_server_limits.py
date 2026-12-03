"""Order admission judges against the SERVER risk config only.

A client that sends its own portfolio value or limits with an order must not
be able to loosen the caps (MOBILE-P0-SHARED-STATE ticket 3a). Real route,
real exposure book, file-backed SQLite; the broker adapter is mocked.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.data.ibkr_paper import OrderResult
from app.database import Base, get_db
from app.routers import broker
from app.services import portfolio_risk
from app.services.portfolio_exposure import book

SERVER_PORTFOLIO = 100_000
SINGLE_STOCK_PCT = 0.01  # server cap: $1,000 per stock position


def _order(qty, **extra):
    body = {
        "broker": "ibkr_paper", "symbol": "AAPL", "action": "BUY", "effect": "OPEN",
        "quantity": qty, "order_type": "LMT", "limit_price": 100, "tif": "DAY",
    }
    body.update(extra)
    return body


@pytest_asyncio.fixture
async def rig(tmp_path, monkeypatch):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{(tmp_path / 'admit.db').as_posix()}",
        connect_args={"timeout": 30, "check_same_thread": False},
    )
    sessions = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    raw = portfolio_risk._load_config()
    cfg = {
        **raw,
        "portfolio": {
            **raw["portfolio"],
            "portfolio_value": SERVER_PORTFOLIO,
            "max_single_stock_position_pct": SINGLE_STOCK_PCT,
            "max_total_stock_exposure_pct": 1.0,
        },
    }
    monkeypatch.setattr(portfolio_risk, "_load_config", lambda: cfg)
    monkeypatch.setattr(book, "sessions", sessions)
    adapter = MagicMock()
    adapter.execute.return_value = OrderResult(order_id="m-1", status="PreSubmitted", broker="ibkr_paper")
    monkeypatch.setattr(broker, "build_router_from_credentials", lambda: adapter)
    broker._idempotency_cache.clear()
    broker._idempotency_inflight.clear()
    app = FastAPI()
    app.include_router(broker.router)

    async def _db():
        async with sessions() as session:
            yield session

    app.dependency_overrides[get_db] = _db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield SimpleNamespace(client=client, adapter=adapter, cfg=cfg)
    await engine.dispose()


@pytest.mark.asyncio
async def test_within_server_cap_is_admitted(rig):
    # Control: 5 x $100 = $500 fits the server's $1,000 cap, so the refusal
    # below is caused by the cap, not by a broken rig.
    response = await rig.client.post("/broker/stock-order", json=_order(5, attempt_id="ok-1"))
    assert response.status_code == 200, response.text
    assert rig.adapter.execute.call_count == 1


@pytest.mark.asyncio
async def test_over_server_cap_is_refused(rig):
    response = await rig.client.post("/broker/stock-order", json=_order(20, attempt_id="over-1"))
    assert response.status_code != 200, response.text
    assert rig.adapter.execute.call_count == 0


@pytest.mark.asyncio
async def test_client_sent_portfolio_value_and_limits_cannot_loosen_admission(rig):
    loosened = _order(
        20,
        attempt_id="loose-1",
        portfolio_value=1_000_000_000,
        portfolioValue=1_000_000_000,
        max_single_stock_position_pct=1.0,
        maxSingleStockPositionPct=1.0,
        limits={"portfolio_value": 1_000_000_000, "max_single_stock_position_pct": 1.0},
    )
    response = await rig.client.post("/broker/stock-order", json=loosened)
    assert response.status_code != 200, response.text
    assert rig.adapter.execute.call_count == 0
    # The server config object was not mutated by the request.
    assert rig.cfg["portfolio"]["portfolio_value"] == SERVER_PORTFOLIO
    assert rig.cfg["portfolio"]["max_single_stock_position_pct"] == SINGLE_STOCK_PCT
