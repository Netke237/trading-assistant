"""MOBILE-P4 T2a (#1180): the PC switch for live phone orders, the paper proof
check it requires, today's use and the `phone_live` caps. No test calls Tradier
or writes the real config directory.
"""
import json
import os
import stat
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
import yaml
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.data.tradier_paper import OrderQueryError
from app.database import Base, get_db
from app.models.audit_event import AuditEventModel
from app.models.broker_attempt import BrokerAttempt
from app.models.closed_position import ClosedPositionModel
from app.models.portfolio import PortfolioPositionModel
from app.routers import broker as broker_routes
from app.routers import risk_settings
from app.services import broker_router, live_trading, portfolio_risk
from app.services.broker_attempts import canonicalize_payload
from app.services.broker_router import BrokerRouter
from app.services.credential_store import credential_store

NOW = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)
RISK_YAML = (
    "portfolio:\n  portfolio_value: 100000.0\n"
    "reward_risk:\n  premium_stop_pct: 0.6\n"
    "phone_live:\n  max_daily_orders: 1\n  max_daily_notional_pct: 0.01\n"
)


class _Paper:
    """The paper account's order book: order id -> reply, or an exception."""

    def __init__(self):
        self.orders = {}
        self.asked = []

    def get_order(self, order_id):
        self.asked.append(order_id)
        reply = self.orders[order_id]
        if isinstance(reply, Exception):
            raise reply
        return dict(reply)


def _live_credentials(monkeypatch, present=True):
    slot = {"token": "t", "account_id": "a"} if present else {"token": "", "account_id": ""}
    monkeypatch.setattr(credential_store, "load", lambda: None)
    monkeypatch.setattr(
        credential_store, "get", lambda key: slot if key == "tradier_live" else None,
    )


@pytest.fixture(autouse=True)
def files(tmp_path, monkeypatch):
    switch = tmp_path / "local_live_trading.yaml"
    risk = tmp_path / "risk_rules.yaml"
    risk.write_text(RISK_YAML)
    monkeypatch.setattr(live_trading, "SWITCH_PATH", switch)
    monkeypatch.setattr(portfolio_risk, "CONFIG_PATH", risk)
    monkeypatch.setattr(risk_settings, "_RISK_PATH", risk)
    portfolio_risk._load_config.cache_clear()
    yield SimpleNamespace(switch=switch, risk=risk)
    portfolio_risk._load_config.cache_clear()


@pytest.fixture
async def env(tmp_path, monkeypatch):
    import app.models  # noqa: F401

    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'live.db').as_posix()}")
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    paper = _Paper()
    monkeypatch.setattr(
        broker_router, "build_router_from_credentials",
        lambda: BrokerRouter({"tradier_paper": paper}),
    )
    _live_credentials(monkeypatch)
    async with factory() as db:
        yield SimpleNamespace(db=db, factory=factory, paper=paper)
    await engine.dispose()


async def _attempt(env, n, *, broker="tradier_paper", state="submitted", quantity=2,
                   limit="2.5", order_id=None, created=None, attempt_id=None):
    rec_id = f"REC-{n}"
    canonical, fingerprint = canonicalize_payload({
        "kind": "option", "broker": broker, "symbol": "AAPL",
        "instrument": f"AAPL261218C{n:08d}", "action": "BUY", "effect": "OPEN",
        "quantity": quantity, "order_type": "LMT", "limit": limit, "tif": "DAY", "conid": None,
    })
    created = created or NOW - timedelta(days=30) + timedelta(minutes=n)
    env.db.add(BrokerAttempt(
        id=attempt_id or f"phone-{rec_id}", payload_canonical=canonical,
        payload_fingerprint=fingerprint, state=state,
        broker_order_id=str(1000 + n) if order_id is None else order_id,
        verification_version=0, created_at=created, updated_at=created,
    ))
    await env.db.commit()
    return rec_id


async def _books(env, rec_id, open_qty=0, closed=()):
    if open_qty:
        env.db.add(PortfolioPositionModel(
            rec_id=rec_id, symbol="AAPL", contract=f"c-{rec_id}", direction="bullish",
            entry_price=2.5, qty=open_qty, entry_date="2027-01-01",
        ))
    for qty in closed:
        env.db.add(ClosedPositionModel(
            id=str(uuid.uuid4()), rec_id=rec_id, symbol="AAPL", contract=f"c-{rec_id}",
            direction="bullish", entry_price=2.5, exit_price=3.0, exit_date="2027-01-01",
            qty_closed=qty, realized_pnl_dollar=1.0, realized_pnl_pct=1.0,
        ))
    await env.db.commit()


async def _paper_order(env, n, *, status="filled", exec_quantity=2.0, open_qty=2,
                       closed=(), quantity=2, **attempt):
    rec_id = await _attempt(env, n, quantity=quantity, **attempt)
    await _books(env, rec_id, open_qty, closed)
    env.paper.orders[str(1000 + n)] = {
        "status": status, "quantity": float(quantity), "exec_quantity": exec_quantity,
        "avg_fill_price": 2.5,
    }
    return rec_id


async def _clean_orders(env, count, first=1):
    for n in range(first, first + count):
        await _paper_order(env, n)


async def _record(env):
    return await live_trading.paper_track_record(env.db)


async def _events(env):
    rows = (await env.db.execute(
        select(AuditEventModel).order_by(AuditEventModel.created_at))).scalars().all()
    return [(row.event_type, row.payload) for row in rows]


# ── the proof check (plan 3.3) ──────────────────────────────────────────────

@pytest.mark.parametrize("over,clean,mismatches,unreadable", [
    ({}, 1, 0, 0),
    # Partial close on the PC: open 1 + closed 1 = 2 filled.
    ({"open_qty": 1, "closed": (1,)}, 1, 0, 0),
    ({"open_qty": 0, "closed": (1, 1)}, 1, 0, 0),
    # Books disagree with a filled order.
    ({"open_qty": 1}, 0, 1, 0),
    ({"exec_quantity": 1.5, "status": "filled"}, 0, 1, 0),
    ({"exec_quantity": 0.5, "status": "canceled", "open_qty": 2}, 0, 1, 0),
    # Filled, books agree with the broker, but not the quantity that was sent.
    ({"exec_quantity": 1.0, "open_qty": 1}, 0, 1, 0),
    # Ended orders whose row was never reconciled.
    ({"status": "expired", "exec_quantity": 0.0}, 0, 1, 0),
    ({"status": "canceled", "exec_quantity": 1.0}, 0, 1, 0),
    ({"status": "rejected", "exec_quantity": 0.0}, 0, 1, 0),
    # Ended and reconciled: counts neither way.
    ({"status": "canceled", "exec_quantity": 0.0, "open_qty": 0}, 0, 0, 0),
    ({"status": "canceled", "exec_quantity": 1.0, "open_qty": 1}, 0, 0, 0),
    # Not ended.
    ({"status": "partially_filled", "exec_quantity": 1.0}, 0, 0, 0),
    ({"status": "open", "exec_quantity": 0.0}, 0, 0, 0),
    ({"status": "pending", "exec_quantity": 0.0}, 0, 0, 0),
])
async def test_proof_case(env, over, clean, mismatches, unreadable):
    await _paper_order(env, 1, **over)
    record = await _record(env)
    assert record == {
        "clean": clean, "mismatches": mismatches, "inspected": 1,
        "unreadable": unreadable, "passed": False,
    }


async def test_a_broker_read_error_is_unreadable(env):
    await _paper_order(env, 1)
    env.paper.orders["1001"] = OrderQueryError("HTTP 500")
    record = await _record(env)
    assert (record["clean"], record["mismatches"], record["unreadable"]) == (0, 0, 1)


async def test_missing_paper_credentials_make_every_order_unreadable(env, monkeypatch):
    await _paper_order(env, 1)
    monkeypatch.setattr(broker_router, "build_router_from_credentials", lambda: BrokerRouter({}))
    record = await _record(env)
    assert (record["clean"], record["unreadable"]) == (0, 1)


async def test_only_sent_phone_paper_orders_are_inspected(env):
    await _paper_order(env, 1, state="filled")
    await _attempt(env, 2, broker="tradier_live")
    await _attempt(env, 3, state="proven-not-submitted")
    await _attempt(env, 4, state="outcome-unknown")
    await _attempt(env, 5, order_id="")
    await _attempt(env, 6, order_id="unknown")
    await _attempt(env, 7, attempt_id="desktop-7")
    record = await _record(env)
    assert (record["clean"], record["inspected"]) == (1, 1)
    assert env.paper.asked == ["1001"]


async def test_only_the_newest_fifty_are_inspected(env):
    await _paper_order(env, 1, open_qty=1)          # the oldest: a mismatch
    await _clean_orders(env, 50, first=2)
    await _attempt(env, 60, broker="tradier_live", created=NOW)  # takes no slot
    record = await _record(env)
    assert (record["clean"], record["mismatches"], record["inspected"]) == (50, 0, 50)
    assert record["passed"] is True


# ── enable / disable ────────────────────────────────────────────────────────

async def test_nine_clean_orders_do_not_enable(env, files):
    await _clean_orders(env, 9)
    with pytest.raises(live_trading.LiveProofNotMet) as refused:
        await live_trading.enable("tradier_live", env.db)
    assert (refused.value.proof["clean"], refused.value.proof["mismatches"]) == (9, 0)
    assert not files.switch.exists()
    assert await _events(env) == []


async def test_one_mismatch_blocks_ten_clean_orders(env, files):
    await _clean_orders(env, 10)
    await _paper_order(env, 11, open_qty=1)
    with pytest.raises(live_trading.LiveProofNotMet) as refused:
        await live_trading.enable("tradier_live", env.db)
    assert (refused.value.proof["clean"], refused.value.proof["mismatches"]) == (10, 1)
    assert not files.switch.exists()


async def test_missing_live_credentials_do_not_enable(env, files, monkeypatch):
    await _clean_orders(env, 10)
    _live_credentials(monkeypatch, present=False)
    with pytest.raises(broker_router.LiveBrokerUnavailable):
        await live_trading.enable("tradier_live", env.db)
    assert not files.switch.exists()


@pytest.mark.parametrize("key", ["ibkr_live", "alpaca_live", "tastytrade_live", "tradier_paper"])
async def test_only_tradier_live_can_be_switched_on(env, files, key):
    await _clean_orders(env, 10)
    with pytest.raises(live_trading.LiveSwitchRefused):
        await live_trading.enable(key, env.db)
    assert not files.switch.exists()


async def test_ten_clean_orders_enable(env, files):
    await _clean_orders(env, 10)
    await live_trading.enable("tradier_live", env.db)
    assert live_trading.is_enabled("tradier_live") is True
    assert stat.S_IMODE(os.stat(files.switch).st_mode) == 0o600
    assert list(files.switch.parent.glob("local_live_trading*")) == [files.switch]
    saved = yaml.safe_load(files.switch.read_text())["tradier_live"]
    assert saved["enabled"] is True
    assert saved["changed_at"].endswith("Z")
    assert (saved["proof"]["clean"], saved["proof"]["mismatches"]) == (10, 0)
    [(event, payload)] = await _events(env)
    assert event == "live_trading_enabled"
    assert (payload["broker"], payload["clean"], payload["mismatches"]) == ("tradier_live", 10, 0)


async def test_disable_works_without_proof_or_credentials(env, files, monkeypatch):
    await _clean_orders(env, 10)
    await live_trading.enable("tradier_live", env.db)
    _live_credentials(monkeypatch, present=False)
    env.paper.orders.clear()
    await live_trading.disable("tradier_live", env.db)
    assert live_trading.is_enabled("tradier_live") is False
    assert stat.S_IMODE(os.stat(files.switch).st_mode) == 0o600
    event, payload = (await _events(env))[-1]
    assert event == "live_trading_disabled"
    assert (payload["clean"], payload["mismatches"]) == (10, 0)


async def test_disable_overwrites_a_broken_switch_file(env, files):
    files.switch.write_text("tradier_live: [")
    await live_trading.disable("tradier_live", env.db)
    assert yaml.safe_load(files.switch.read_text())["tradier_live"]["enabled"] is False


async def test_disable_switches_off_when_the_audit_cannot_be_written(env, files):
    files.switch.write_text("tradier_live:\n  enabled: true\n")

    class _Broken:
        def add(self, row):
            raise RuntimeError("database is gone")

        async def rollback(self):
            pass

    await live_trading.disable("tradier_live", _Broken())
    assert live_trading.is_enabled("tradier_live") is False


# ── today's use (plan 3.4) ──────────────────────────────────────────────────

async def _live(env, n, **over):
    fields = {"broker": "tradier_live", "created": NOW, "quantity": 1, "limit": "1.00"}
    fields.update(over)
    await _attempt(env, n, **fields)


async def test_used_today_known_answer(env):
    await _live(env, 1, state="submitted", quantity=2, limit="3.40")         # 680
    await _live(env, 2, state="outcome-unknown", quantity=1, limit="0.10")   # 10
    await _live(env, 3, state="filled", quantity=3, limit="0.07",
                created=NOW.replace(hour=0, minute=0))                       # 21
    await _live(env, 4, state="proven-not-submitted", quantity=5)
    await _live(env, 5, created=NOW.replace(hour=0) - timedelta(seconds=1))
    await _live(env, 6, created=NOW.replace(hour=0) + timedelta(days=1))
    await _live(env, 7, broker="tradier_paper")
    await _live(env, 8, attempt_id="desktop-8")
    used = await live_trading.used_today(env.db, NOW)
    assert used == {"orders": 3, "notional": Decimal("711")}
    assert isinstance(used["notional"], Decimal)


async def test_used_today_takes_the_utc_date_of_now(env):
    await _live(env, 1)
    # 01:00 on 3 January at UTC+2 is still 2 January in UTC.
    local = datetime(2027, 1, 3, 1, 0, tzinfo=timezone(timedelta(hours=2)))
    assert (await live_trading.used_today(env.db, local))["orders"] == 1


# ── caps ────────────────────────────────────────────────────────────────────

def _risk(files, text):
    files.risk.write_text(text)
    portfolio_risk._load_config.cache_clear()


def test_caps_known_answer():
    caps = live_trading.load_caps()
    assert (caps.max_daily_orders, caps.max_daily_notional_pct) == (1, 0.01)
    assert caps.max_daily_notional == Decimal("1000")
    assert isinstance(caps.max_daily_notional, Decimal)


def test_zero_caps_are_valid(files):
    _risk(files, "portfolio:\n  portfolio_value: 100000.0\n"
                 "phone_live:\n  max_daily_orders: 0\n  max_daily_notional_pct: 0\n")
    caps = live_trading.load_caps()
    assert (caps.max_daily_orders, caps.max_daily_notional) == (0, Decimal("0"))


def _section(orders="1", pct="0.01", value="100000.0"):
    return (f"portfolio:\n  portfolio_value: {value}\n"
            f"phone_live:\n  max_daily_orders: {orders}\n  max_daily_notional_pct: {pct}\n")


@pytest.mark.parametrize("text", [
    "portfolio:\n  portfolio_value: 100000.0\n",
    "phone_live: 5\n",
    "phone_live:\n  max_daily_orders: 1\n",
    "phone_live:\n  max_daily_notional_pct: 0.01\n",
    _section(orders="-1"), _section(orders="1.0"), _section(orders="true"),
    _section(orders="'1'"), _section(orders=".inf"),
    _section(pct="-0.01"), _section(pct="1.01"), _section(pct=".nan"), _section(pct=".inf"),
    _section(pct="true"), _section(pct="'0.01'"),
    _section(value="-1"),
    "phone_live: [",
])
def test_unusable_caps_are_refused(files, text):
    _risk(files, text)
    with pytest.raises(live_trading.LiveConfigInvalid):
        live_trading.load_caps()


# ── Settings > Risk ─────────────────────────────────────────────────────────

def _client(env=None):
    app = FastAPI()
    app.include_router(broker_routes.router)
    app.include_router(risk_settings.router)
    if env is not None:
        async def _db():
            async with env.factory() as db:
                yield db
        app.dependency_overrides[get_db] = _db
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_risk_settings_round_trip_both_caps(files):
    async with _client() as client:
        before = (await client.get("/settings/risk")).json()
        saved = await client.post("/settings/risk", json={
            "phoneLiveMaxDailyOrders": 2, "phoneLiveMaxDailyNotionalPct": 0.02,
        })
        after = (await client.get("/settings/risk")).json()
    assert (before["phoneLiveMaxDailyOrders"], before["phoneLiveMaxDailyNotionalPct"]) == (1, 0.01)
    assert saved.status_code == 200
    assert (saved.json()["phoneLiveMaxDailyOrders"],
            saved.json()["phoneLiveMaxDailyNotionalPct"]) == (2, 0.02)
    assert (after["phoneLiveMaxDailyOrders"], after["phoneLiveMaxDailyNotionalPct"]) == (2, 0.02)
    assert yaml.safe_load(files.risk.read_text())["phone_live"] == {
        "max_daily_orders": 2, "max_daily_notional_pct": 0.02,
    }
    # The cached config is cleared, so the new caps apply without a restart.
    assert live_trading.load_caps().max_daily_notional == Decimal("2000")


async def test_a_save_without_the_caps_keeps_phone_live(files):
    async with _client() as client:
        assert (await client.post("/settings/risk", json={"premiumStopPct": 0.5})).status_code == 200
    assert yaml.safe_load(files.risk.read_text())["phone_live"] == {
        "max_daily_orders": 1, "max_daily_notional_pct": 0.01,
    }


@pytest.mark.parametrize("body", [
    {"phoneLiveMaxDailyOrders": -1}, {"phoneLiveMaxDailyOrders": 1.5},
    {"phoneLiveMaxDailyOrders": True}, {"phoneLiveMaxDailyNotionalPct": -0.1},
    {"phoneLiveMaxDailyNotionalPct": 1.1}, {"phoneLiveMaxDailyNotionalPct": True},
])
async def test_risk_settings_refuses_bad_caps(files, body):
    async with _client() as client:
        assert (await client.post("/settings/risk", json=body)).status_code == 422
    assert files.risk.read_text() == RISK_YAML


async def test_risk_settings_shows_unusable_caps_as_missing(files):
    _risk(files, "portfolio:\n  portfolio_value: 100000.0\n"
                 "phone_live:\n  max_daily_orders: many\n")
    async with _client() as client:
        response = await client.get("/settings/risk")
    assert response.status_code == 200
    assert response.json()["phoneLiveMaxDailyOrders"] is None
    assert response.json()["phoneLiveMaxDailyNotionalPct"] is None


# ── the PC routes ───────────────────────────────────────────────────────────

OFF = {
    "enabled": False, "changed_at": None, "credentials_present": True,
    "proof": {"clean": None, "mismatches": None, "needed": 10, "checked_at": None,
              "inspected": None},
    "caps": {"max_daily_orders": 1, "max_daily_notional_pct": 0.01,
             "max_daily_notional": 1000.0},
    "used_today": {"orders": 0, "notional": 0.0},
}


async def test_get_reads_the_stored_proof_without_a_broker_call(env):
    await _clean_orders(env, 1)
    async with _client(env) as client:
        response = await client.get("/broker/live/tradier")
    assert response.status_code == 200
    assert response.json() == OFF
    assert env.paper.asked == []


async def test_get_with_check_runs_the_proof(env, files):
    await _clean_orders(env, 2)
    await _live(env, 30, created=datetime.now(timezone.utc), quantity=2, limit="3.40")
    async with _client(env) as client:
        body = (await client.get("/broker/live/tradier?check=1")).json()
    proof = body["proof"]
    assert (proof["clean"], proof["mismatches"], proof["inspected"], proof["needed"]) == (2, 0, 2, 10)
    assert proof["checked_at"].endswith("Z")
    assert body["used_today"] == {"orders": 1, "notional": 680.0}
    assert body["enabled"] is False
    assert not files.switch.exists()          # a check changes nothing


async def test_get_answers_with_invalid_caps_and_no_credentials(env, files, monkeypatch):
    _risk(files, "portfolio:\n  portfolio_value: 100000.0\n")
    _live_credentials(monkeypatch, present=False)
    async with _client(env) as client:
        response = await client.get("/broker/live/tradier")
    assert response.status_code == 200
    assert response.json()["caps"] == {
        "max_daily_orders": None, "max_daily_notional_pct": None, "max_daily_notional": None,
    }
    assert response.json()["credentials_present"] is False


async def test_enable_route_answers_409_with_the_counts(env, files):
    await _clean_orders(env, 9)
    async with _client(env) as client:
        response = await client.post("/broker/live/tradier/enable")
    assert response.status_code == 409
    assert isinstance(response.json()["detail"], str)
    assert response.json()["proof"] == {
        "clean": 9, "mismatches": 0, "needed": 10, "inspected": 9, "unreadable": 0,
    }
    assert not files.switch.exists()


async def test_enable_route_answers_409_without_live_credentials(env, files, monkeypatch):
    await _clean_orders(env, 10)
    _live_credentials(monkeypatch, present=False)
    async with _client(env) as client:
        response = await client.post("/broker/live/tradier/enable")
    assert response.status_code == 409
    assert "credentials" in response.json()["detail"]
    assert not files.switch.exists()


async def test_enable_then_disable_routes(env):
    await _clean_orders(env, 10)
    async with _client(env) as client:
        on = await client.post("/broker/live/tradier/enable")
        stored = await client.get("/broker/live/tradier")
        off = await client.post("/broker/live/tradier/disable")
    assert (on.status_code, on.json()["enabled"]) == (200, True)
    assert stored.json()["enabled"] is True
    assert stored.json()["changed_at"] == on.json()["changed_at"] is not None
    assert (stored.json()["proof"]["clean"], stored.json()["proof"]["inspected"]) == (10, 10)
    assert (off.status_code, off.json()["enabled"]) == (200, False)
    assert off.json()["proof"] == stored.json()["proof"]
    assert live_trading.is_enabled("tradier_live") is False
