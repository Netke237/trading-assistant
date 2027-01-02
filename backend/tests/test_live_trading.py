"""MOBILE-P4 T1 (#1179): a live order reaches the broker only through a
single-use grant checked against the switch file at dispatch. Every other
path stays refused and places nothing.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.data.ibkr_paper import BrokerOrder, OrderResult
from app.data.order_errors import OrderPreflightRefusedError
from app.database import Base, get_db
from app.models.broker_attempt import BrokerAttempt
from app.routers import broker as broker_routes
from app.services import auto_trader, broker_router, live_trading
from app.services.broker_router import BrokerRouter
from app.services.credential_store import credential_store

SYMBOL = "AAPL261218C00185000"
ATTEMPT = "phone-REC-live-1"
NOT_ACTIVATED = "live trading via '{}' is not yet activated. Enable it explicitly before use."
OTHER_LIVE = ["ibkr_live", "alpaca_live", "tastytrade_live"]


def _order(**over):
    fields = {
        "symbol": "AAPL", "action": "BUY", "effect": "OPEN", "quantity": 2,
        "order_type": "LMT", "limit_price": 2.5, "tif": "DAY",
        "option_symbol": SYMBOL, "sec_type": "OPT",
    }
    fields.update(over)
    return BrokerOrder(**fields)


def _switch(text):
    live_trading.SWITCH_PATH.write_text(text, encoding="utf-8")


def _on():
    _switch("tradier_live:\n  enabled: true\n")


def _off():
    _switch("tradier_live:\n  enabled: false\n")


def _mint(**over):
    fields = {"attempt_id": ATTEMPT, "instrument": SYMBOL, "quantity": 2, "limit": 2.5}
    fields.update(over)
    return live_trading.mint_grant(**fields)


@pytest.fixture(autouse=True)
def switch_file(tmp_path, monkeypatch):
    """No test reads or writes the real config directory."""
    path = tmp_path / "local_live_trading.yaml"
    monkeypatch.setattr(live_trading, "SWITCH_PATH", path)
    return path


# ── the switch file fails closed ────────────────────────────────────────────

def test_switch_default_path_is_the_gitignored_config_file(monkeypatch):
    monkeypatch.undo()
    assert live_trading.SWITCH_PATH.parts[-3:] == ("backend", "config", "local_live_trading.yaml")


def test_missing_switch_file_is_off():
    assert live_trading.is_enabled("tradier_live") is False


@pytest.mark.parametrize("text", [
    "", "tradier_live: [", "just a string", "- a\n- b\n", "tradier_live: true\n",
    "tradier_live:\n  changed_at: x\n",
    "tradier_live:\n  enabled: \"true\"\n",
    "tradier_live:\n  enabled: 1\n",
    "ibkr_live:\n  enabled: true\n",
])
def test_unusable_switch_file_is_off(text):
    _switch(text)
    assert live_trading.is_enabled("tradier_live") is False


def test_unreadable_bytes_are_off(switch_file):
    switch_file.write_bytes(b"\xff\xfe\x00")
    assert live_trading.is_enabled("tradier_live") is False


def test_switch_is_read_fresh_on_every_call():
    _on()
    assert live_trading.is_enabled("tradier_live") is True
    _off()
    assert live_trading.is_enabled("tradier_live") is False


@pytest.mark.parametrize("key", [*OTHER_LIVE, "tradier_paper"])
def test_only_tradier_live_can_be_enabled(key):
    _switch(f"{key}:\n  enabled: true\ntradier_live:\n  enabled: true\n")
    assert live_trading.is_enabled(key) is False


# ── the grant ───────────────────────────────────────────────────────────────

def test_grant_is_consumed_once():
    _on()
    token = _mint()
    live_trading.consume_grant(token, _order(), ATTEMPT)
    with pytest.raises(live_trading.LiveGrantRefused):
        live_trading.consume_grant(token, _order(), ATTEMPT)


def test_a_refused_use_also_burns_the_grant():
    _on()
    token = _mint()
    with pytest.raises(live_trading.LiveGrantRefused):
        live_trading.consume_grant(token, _order(quantity=3), ATTEMPT)
    with pytest.raises(live_trading.LiveGrantRefused):
        live_trading.consume_grant(token, _order(), ATTEMPT)


def test_grant_limit_is_compared_as_a_normalized_decimal():
    _on()
    live_trading.consume_grant(_mint(limit="2.50"), _order(limit_price=2.5), ATTEMPT)


@pytest.mark.parametrize("over", [
    {"quantity": 3}, {"option_symbol": "AAPL261218C00190000"}, {"limit_price": 2.51},
    {"limit_price": None}, {"order_type": "MKT"}, {"sec_type": "STK"},
    {"action": "SELL"}, {"effect": "CLOSE"}, {"tif": "GTC"},
])
def test_grant_is_bound_to_one_order(over):
    _on()
    with pytest.raises(live_trading.LiveGrantRefused):
        live_trading.consume_grant(_mint(), _order(**over), ATTEMPT)


@pytest.mark.parametrize("age,ok", [(59.0, True), (60.0, False)])
def test_grant_expires_after_sixty_seconds(monkeypatch, age, ok):
    _on()
    clock = {"now": 1000.0}
    monkeypatch.setattr(live_trading, "time", SimpleNamespace(monotonic=lambda: clock["now"]))
    token = _mint()
    clock["now"] += age
    if ok:
        live_trading.consume_grant(token, _order(), ATTEMPT)
    else:
        with pytest.raises(live_trading.LiveGrantRefused):
            live_trading.consume_grant(token, _order(), ATTEMPT)


# ── credentials for the live adapter ────────────────────────────────────────

def _live_credentials(monkeypatch, values):
    monkeypatch.setattr(credential_store, "load", lambda: None)
    monkeypatch.setattr(credential_store, "get", lambda key: values if key == "tradier_live" else None)


@pytest.mark.parametrize("values", [
    None, {}, {"token": "t", "account_id": ""}, {"token": "", "account_id": "a"},
    {"token": "  ", "account_id": "a"},
])
def test_live_adapter_needs_both_stored_credentials(monkeypatch, values):
    _live_credentials(monkeypatch, values)
    monkeypatch.setenv("TRADIER_LIVE_TOKEN", "env-token")
    monkeypatch.setenv("TRADIER_LIVE_ACCOUNT_ID", "env-account")
    with pytest.raises(broker_router.LiveBrokerUnavailable):
        broker_router.build_live_tradier_adapter()


def test_live_adapter_is_built_from_the_live_slot_only(monkeypatch):
    from app.data.tradier_paper import TradierLiveAdapter
    _live_credentials(monkeypatch, {"token": "t", "account_id": "a"})
    assert type(broker_router.build_live_tradier_adapter()) is TradierLiveAdapter


def test_the_router_never_holds_a_live_adapter(monkeypatch):
    slot = {"token": "t", "account_id": "a"}
    monkeypatch.setattr(credential_store, "load", lambda: None)
    monkeypatch.setattr(credential_store, "get", lambda key: slot if key == "tradier_live" else None)
    monkeypatch.delenv("TRADIER_PAPER_TOKEN", raising=False)
    assert broker_router.build_router_from_credentials()._adapters == {}


# ── dispatch ────────────────────────────────────────────────────────────────

class _Double:
    def __init__(self, broker):
        self.broker = broker
        self.orders = []

    def place_order(self, order):
        self.orders.append(order)
        return OrderResult(order_id="77", status="ok", broker=self.broker)


@pytest.fixture
async def env(tmp_path, monkeypatch):
    import app.models  # noqa: F401

    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'attempts.db').as_posix()}")
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    live = _Double("tradier_live")
    # A double under every live key proves the refusal is not a missing adapter.
    others = {key: _Double(key) for key in [*OTHER_LIVE, "tradier_live"]}
    monkeypatch.setattr(broker_routes, "build_router_from_credentials", lambda: BrokerRouter(others))
    monkeypatch.setattr(broker_routes, "build_live_tradier_adapter", lambda: live, raising=False)
    monkeypatch.setattr("app.services.portfolio_risk.account_value", lambda *a, **k: 100_000.0)
    hooks = MagicMock()
    monkeypatch.setattr("app.services.daily_risk_hooks.capture_daily_risk_hooks", lambda: hooks)
    monkeypatch.setattr(broker_routes, "log_event", lambda *a: None)
    yield SimpleNamespace(factory=factory, live=live, others=others, hooks=hooks)
    await engine.dispose()


def _request(grant, **over):
    fields = {
        "broker": "tradier_live", "live_grant": grant, "symbol": "AAPL", "option_symbol": SYMBOL,
        "action": "BUY", "effect": "OPEN", "quantity": 2, "order_type": "LMT",
        "limit_price": 2.5, "tif": "DAY", "attempt_id": ATTEMPT,
    }
    fields.update(over)
    return broker_routes.PhoneLiveOptionOrder(**fields)


async def _submit(env, req):
    order = _order(
        quantity=req.quantity, order_type=req.order_type, limit_price=req.limit_price,
        option_symbol=req.option_symbol,
    )
    async with env.factory() as db:
        response = await broker_routes._submit("option", req, order, db)
        rows = (await db.execute(select(BrokerAttempt))).scalars().all()
    return response, rows


def _exposure_spy(monkeypatch):
    spy = MagicMock()
    monkeypatch.setattr(
        "app.services.portfolio_exposure_hooks.capture_exposure_hooks", lambda *a: spy,
    )
    return spy


def _refused(env, response, rows, spy, detail):
    assert response.status_code == 400
    assert detail in response.body.decode()
    assert [(r.id, r.state) for r in rows] == [(ATTEMPT, "proven-not-submitted")]
    assert env.live.orders == []
    assert all(double.orders == [] for double in env.others.values())
    assert spy.admit.call_count == 0
    assert env.hooks.reserve.call_count == 0


async def test_valid_grant_with_the_switch_on_places_one_order(env):
    _on()
    response, rows = await _submit(env, _request(_mint()))
    assert response == {"order_id": "77", "status": "ok", "broker": "tradier_live", "deduped": False}
    assert [(r.id, r.state) for r in rows] == [(ATTEMPT, "submitted")]
    assert [(o.option_symbol, o.quantity, o.limit_price) for o in env.live.orders] == [(SYMBOL, 2, 2.5)]
    assert all(double.orders == [] for double in env.others.values())


@pytest.mark.parametrize("case", [
    "wrong", "reused", "quantity", "instrument", "limit", "attempt", "market", "switched_off",
    "expired",
])
async def test_a_bad_grant_places_nothing(env, monkeypatch, case):
    _on()
    spy = _exposure_spy(monkeypatch)
    minted = {
        "quantity": {"quantity": 1},
        "instrument": {"instrument": "AAPL261218C00190000"},
        "limit": {"limit": 2.4},
        "attempt": {"attempt_id": "phone-REC-other"},
    }.get(case, {})
    clock = {"now": 1000.0}
    monkeypatch.setattr(live_trading, "time", SimpleNamespace(monotonic=lambda: clock["now"]))
    token = _mint(**minted)
    over = {}
    if case == "wrong":
        token = "not-a-grant"
    elif case == "reused":
        live_trading.consume_grant(token, _order(), ATTEMPT)
    elif case == "market":
        over = {"order_type": "MKT", "limit_price": None}
        # No quote source in a test: price the market order so that only the grant can refuse it.
        monkeypatch.setattr(broker_routes, "_exposure_price", lambda *a: 2.5)
    elif case == "switched_off":
        _off()
    elif case == "expired":
        clock["now"] += 61
    response, rows = await _submit(env, _request(token, **over))
    _refused(env, response, rows, spy, "live order refused: ")


async def test_no_grant_places_nothing(env, monkeypatch):
    _on()
    spy = _exposure_spy(monkeypatch)
    req = _request("x").model_copy(update={"live_grant": None})
    response, rows = await _submit(env, req)
    _refused(env, response, rows, spy, NOT_ACTIVATED.format("tradier_live"))


async def test_missing_live_credentials_at_dispatch_places_nothing(env, monkeypatch):
    _on()
    spy = _exposure_spy(monkeypatch)
    monkeypatch.setattr(
        broker_routes, "build_live_tradier_adapter", broker_router.build_live_tradier_adapter,
    )
    _live_credentials(monkeypatch, {"token": "", "account_id": ""})
    response, rows = await _submit(env, _request(_mint()))
    _refused(env, response, rows, spy, "live order refused: live credentials missing")


@pytest.mark.parametrize("broker", OTHER_LIVE)
def test_dispatch_refuses_other_live_brokers_even_with_a_grant(env, broker):
    _on()
    with pytest.raises(OrderPreflightRefusedError) as refused:
        broker_routes._dispatch_order(
            BrokerRouter(env.others), broker, _order(), env.hooks, ATTEMPT, live_grant=_mint(),
        )
    assert str(refused.value) == NOT_ACTIVATED.format(broker)
    assert env.live.orders == [] and env.others[broker].orders == []
    assert env.hooks.reserve.call_count == 0


@pytest.mark.parametrize("broker", OTHER_LIVE)
async def test_submit_stores_no_attempt_for_other_live_brokers(env, broker):
    _on()
    req = _request(_mint()).model_copy(update={"broker": broker})
    response, rows = await _submit(env, req)
    assert response.status_code == 422
    assert rows == []
    assert env.live.orders == [] and env.others[broker].orders == []


def test_phone_request_type_accepts_tradier_live_only():
    with pytest.raises(ValidationError):
        _request("x", broker="ibkr_live")


@pytest.mark.parametrize("broker", [*OTHER_LIVE, "tradier_live"])
@pytest.mark.parametrize("path", ["/broker/option-order", "/broker/stock-order"])
async def test_desktop_routes_refuse_every_live_broker(env, path, broker):
    _on()
    app = FastAPI()
    app.include_router(broker_routes.router)
    app.dependency_overrides[get_db] = lambda: None
    body = {
        "broker": broker, "symbol": "AAPL", "option_symbol": SYMBOL, "action": "BUY",
        "effect": "OPEN", "quantity": 2, "order_type": "LMT", "limit_price": 2.5,
        "live_grant": _mint(),
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(path, json=body)
    assert response.status_code == 422
    assert env.live.orders == []


@pytest.mark.parametrize("broker", [*OTHER_LIVE, "tradier_live"])
def test_auto_trader_cannot_place_a_live_order(env, monkeypatch, broker):
    _on()
    monkeypatch.setattr(broker_router, "build_router_from_credentials", lambda: BrokerRouter(env.others))
    strategy = SimpleNamespace(
        broker=broker, symbol="AAPL", action="BUY", quantity=2, order_type="LMT",
        limit_price=2.5, conid=None, option_symbol=SYMBOL,
    )
    with pytest.raises(auto_trader.OrderNotSubmittedError, match="is not yet activated"):
        auto_trader.execute_option_order(strategy)
    assert env.live.orders == [] and env.others[broker].orders == []
