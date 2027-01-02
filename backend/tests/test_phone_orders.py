"""MOBILE-P3-PAPER-TRADE T4 (#847): card loading, gates, exit methods, preview and
DailyRiskService.remaining() (plan sections 1, 2, 3.1-3.4 and 6).

Real SQLite file, real router, real passkey ceremony, real position writer and
daily-risk ledger. Only the market-data fetchers, the candle feed and the
earnings lookup are replaced; no network and no broker.
"""
from __future__ import annotations

import copy
import itertools
import json
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models  # noqa: F401  (registers every table on Base.metadata)
from app.config import get_settings
from app.database import Base, get_db
from app.models.broker_attempt import BrokerAttempt
from app.models.daily_risk import DailyRiskAttempt, DailyRiskBudget
from app.models.mobile_auth import MobileAuthBase
from app.models.portfolio import PortfolioPositionModel
from app.models.scan_job import ScanJobBase
from app.routers import contracts as contracts_router
from app.schemas import PortfolioPositionCreate
from app.services import auto_trader, mobile_auth, portfolio_risk, scan_job_store
from app.services import phone_order
from app.services.daily_risk import DailyRiskService
from tests.soft_authenticator import SoftAuthenticator

RP_ID = "example.test"
ORIGIN = "https://app.example.test"
SECRET = "s" * 40
FIXTURES = Path(__file__).parent / "fixtures"
PARITY = json.loads((FIXTURES / "phone_order_parity.json").read_text())
CANDLES = json.loads((FIXTURES / "AAPL_candles.json").read_text())
EXPIRY = (date.today() + timedelta(days=35)).isoformat()
CONTRACT = f"AAPL|190|{EXPIRY}|C"
HEADERS = {"Origin": ORIGIN}
_STRIKES = itertools.count()
BASE = "/api/phone-orders"


def make_card(**over) -> dict:
    card = copy.deepcopy(PARITY["stored_card"])
    card["contract"] = CONTRACT
    card["contractDetails"]["expiry"] = EXPIRY
    for alt in card["alternatives"]:
        alt["expiry"] = EXPIRY
    card.update(over)
    return card


def make_result(card, **over) -> dict:
    result = {
        "scan_id": "20261211-abcdef12", "schema_version": 3, "identity_checked": True,
        "candidates": [card], "rejected": [],
        "fields_unavailable": [],
        "event_window": {"reject_days": 21, "caution_days": 45, "veto_days": 21,
                         "hold_caution_days": None, "hold_max_days": 15},
        "request_context": {"universe": ["AAPL"], "direction": "Bullish", "horizon": "Swing",
                            "horizon_preset": "Swing", "hold_min_days": 5, "hold_max_days": 15},
        "rr_overrides": {}, "entry_overrides": {},
    }
    result.update(over)
    return result


@pytest.fixture(autouse=True)
def _mobile_env(monkeypatch):
    monkeypatch.setenv("MOBILE_EDGE_SECRET", SECRET)
    monkeypatch.setenv("WEBAUTHN_RP_ID", RP_ID)
    monkeypatch.setenv("WEBAUTHN_ORIGIN", ORIGIN)
    monkeypatch.delenv("MOBILE_SESSION_DAYS", raising=False)
    get_settings.cache_clear()
    mobile_auth.reset_runtime_state()
    phone_order.reset_runtime_state()
    yield
    get_settings.cache_clear()
    mobile_auth.reset_runtime_state()
    phone_order.reset_runtime_state()


@pytest.fixture
def config(monkeypatch):
    cfg = copy.deepcopy(portfolio_risk._load_config())
    cfg["portfolio"].update(
        portfolio_value=100000.0, min_portfolio_value=5000.0, max_total_exposure_pct=0.25,
        max_concurrent_positions=10, max_daily_recommendations=5, max_same_symbol_positions=1,
        max_single_position_pct=0.05, max_loss_per_trade_pct=0.0375)
    cfg["sizing"]["max_contracts_per_trade"] = 5
    cfg["auto_trade"]["max_daily_loss_pct"] = 0.02        # $2,000 a day
    monkeypatch.setattr(portfolio_risk, "_load_config", lambda: cfg)
    return cfg


class Market:
    def __init__(self):
        self.quote = {"price": 5.3, "quoteLive": True, "quoteState": "live", "spread": 0.1,
                      "delta": 0.45, "theta": -0.05, "expiry": EXPIRY}
        self.stock = 190.0

    async def contract_quote(self, client, contract_id):
        return copy.deepcopy(self.quote)

    async def price(self, client, symbol):
        return self.stock


@pytest.fixture
def market(monkeypatch):
    m = Market()
    monkeypatch.setattr(phone_order, "fetch_contract_quote_async", m.contract_quote)
    monkeypatch.setattr(phone_order, "fetch_price_async", m.price)
    monkeypatch.setattr(contracts_router, "fetch_candles_async", AsyncMock(return_value=CANDLES))
    monkeypatch.setattr(auto_trader, "_fetch_earnings_date",
                        lambda symbol: date.today() + timedelta(days=200))
    return m


@pytest_asyncio.fixture
async def env(tmp_path, monkeypatch, config, market):
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'p.db').as_posix()}")
    async with engine.begin() as conn:
        for meta in (Base.metadata, MobileAuthBase.metadata, ScanJobBase.metadata):
            await conn.run_sync(meta.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    ledger = DailyRiskService(factory, history_provider=lambda: [])
    monkeypatch.setattr(phone_order.daily_risk, "service", ledger)

    async def _get_db():
        async with factory() as session:
            yield session

    from app.routers.mobile_auth import router as auth_router
    from app.routers.phone_orders import router
    api = FastAPI()
    api.include_router(auth_router)
    api.include_router(router)
    api.dependency_overrides[get_db] = _get_db

    class Env:
        pass

    e = Env()
    e.app, e.factory, e.ledger, e.market, e.config = api, factory, ledger, market, config
    yield e
    await engine.dispose()


def _client(env):
    return AsyncClient(transport=ASGITransport(app=env.app, client=("203.0.113.5", 4321)), base_url=ORIGIN)


async def _login(env, client):
    auth = SoftAuthenticator(RP_ID, ORIGIN)
    async with env.factory() as db:
        code = await mobile_auth.create_enrol_code(db)
    r = await client.post("/api/mobile-auth/register/begin", json={"code": code}, headers=HEADERS)
    r = await client.post("/api/mobile-auth/register/finish",
                          json={"code": code, "label": "p", "credential": auth.create(r.text)}, headers=HEADERS)
    assert r.status_code == 200, r.text
    r = await client.post("/api/mobile-auth/login/begin", json={}, headers=HEADERS)
    r = await client.post("/api/mobile-auth/login/finish", json={"credential": auth.get(r.text)}, headers=HEADERS)
    assert r.status_code == 200, r.text
    return auth


@pytest_asyncio.fixture
async def phone(env):
    async with _client(env) as client:
        client.authenticator = await _login(env, client)
        yield client


async def store_job(env, card=None, result=None, *, finished_at=None, mode="options") -> dict:
    """A finished phone job holding one card; returns the card reference."""
    result = result or make_result(card or make_card())
    async with env.factory() as db:
        job = await scan_job_store.create_job(db, entry_id=f"e{id(result)}", profile_id="p",
                                              profile_name="n", mode=mode)
        await scan_job_store.mark_running(db, job["id"])
        await scan_job_store.finish_job(db, job["id"], status="succeeded", result=result,
                                        now=finished_at or datetime.now(timezone.utc))
    return {"origin": "phone", "id": job["id"], "symbol": "AAPL"}


async def method(client, ref, name="ladder", contract="auto"):
    return await client.post(f"{BASE}/exit-methods",
                             json={"ref": ref, "contract": contract, "method": name}, headers=HEADERS)


async def preview(client, ref, *, name="ladder", row=1, contract="auto", pick="auto", **over):
    if pick == "auto":
        r = await method(client, ref, name, contract)
        assert r.status_code == 200, r.text
        pick = {"result_id": r.json()["result_id"], "method": name, "row": row, "stop_basis": "stock"}
    body = {"ref": ref, "contract": contract, "order_type": "LMT", "quantity": None, "pick": pick,
            "confirm_reject": False, "action": "order"}
    body.update(over)
    return await client.post(f"{BASE}/preview", json=body, headers=HEADERS)


def refused(r, code, status=422):
    assert r.status_code == status, r.text
    assert r.json()["code"] == code, r.text
    assert r.json()["detail"], r.text


async def add_row(env, n=1, *, symbol=None, qty=1, price=1.0, created_at=None):
    async with env.factory() as db:
        for i in range(n):
            sym = symbol or f"ZZ{i}"
            db.add(PortfolioPositionModel(
                rec_id=f"REC-X-{sym}-{uuid.uuid4().hex}", symbol=sym, contract=f"{sym}|{10 + next(_STRIKES)}|{EXPIRY}|C",
                direction="Bullish", entry_price=price, qty=qty, entry_date=date.today().isoformat(),
                targets=[], created_at=created_at or datetime.now(timezone.utc)))
        await db.commit()


async def table_counts(env):
    async with env.factory() as db:
        out = []
        for model in (PortfolioPositionModel, DailyRiskAttempt, DailyRiskBudget, BrokerAttempt):
            out.append((await db.execute(select(func.count()).select_from(model))).scalar_one())
        return out


# ── parity with the PC's TypeScript ──────────────────────────────────────────

@pytest.mark.parametrize("name,action,order_type", [
    ("order_lmt", "order", "LMT"), ("order_mkt", "order", "MKT"), ("track", "track", "LMT"),
])
def test_create_body_equals_the_body_the_pc_builds(name, action, order_type):
    """The expected bodies are what the PC sends for this stored card:
    frontend/lib/submissionDraft.ts:295-369 (trackingRequest), 371-413
    (directPosition) and 415-428 (orderRequest: limit = entry limit, null for
    MKT), then frontend/lib/portfolioStore.ts:348-439 (toBackendPayload:
    premiumStopDollar/Pct null when untouched, holdMaxDays null for options,
    stopIsUserSet false) and 539-544 (createPayload adds orderType and
    orderLimitPrice only when an order follows)."""
    i = PARITY["inputs"]
    body = phone_order.build_create_body(
        PARITY["stored_card"], action=action, order_type=order_type, quantity=i["quantity"],
        live_price=i["live_price"], pick=i["pick"], structural_stop=None, exit_plan=None,
        rec_id=i["rec_id"], entry_date=i["entry_date"], portfolio_value=i["portfolio_value"])
    assert body == PARITY["expected"][name]
    PortfolioPositionCreate(**body)


def test_entry_price_falls_back_as_the_pc_does():
    # submissionDraft.ts:278-290: live mid, scan mid, the entry limit.
    i = PARITY["inputs"]
    card = copy.deepcopy(PARITY["stored_card"])
    kw = dict(action="order", order_type="LMT", quantity=1, pick=i["pick"], structural_stop=None,
              exit_plan=None, rec_id=i["rec_id"], entry_date=i["entry_date"], portfolio_value=1e5)
    assert phone_order.build_create_body(card, live_price=0, **kw)["entryPrice"] == 5.2
    card["contractDetails"]["mid"] = 0
    assert phone_order.build_create_body(card, live_price=None, **kw)["entryPrice"] == 5.25


def test_a_blanked_pricing_method_is_labelled_unavailable_not_dropped():
    i = PARITY["inputs"]
    card = copy.deepcopy(PARITY["stored_card"])
    for t in card["exit"]["targets"]:
        t["pricingMethod"] = ""
        t["pricingMethod_unavailable"] = True
    body = phone_order.build_create_body(
        card, action="order", order_type="LMT", quantity=1, live_price=5.3, pick=i["pick"],
        structural_stop=None, exit_plan=None, rec_id=i["rec_id"], entry_date=i["entry_date"],
        portfolio_value=1e5)
    assert [t["pricingMethod"] for t in body["targets"]] == ["Unavailable"] * 3
    assert all("pricingMethod_unavailable" not in t for t in body["targets"])
    assert [t["targetPrice"] for t in body["targets"]] == [198.0, 206.0, 214.0]


def test_new_stored_results_keep_the_pricing_method():
    from app.schemas import PricingMethod
    from app.services.scan_report_lifecycle import persisted_result

    for value in PricingMethod:
        stored = persisted_result({"candidates": [{"exit": {"targets": [{"pricingMethod": value.value}]}}]})
        assert stored["candidates"][0]["exit"]["targets"][0]["pricingMethod"] == value.value
    stored = persisted_result({"candidates": [{"exit": {"targets": [{"pricingMethod": "secret text"}]}}]})
    assert stored["candidates"][0]["exit"]["targets"][0]["pricingMethod"] == ""


# ── session, origin, strict bodies ───────────────────────────────────────────

@pytest.mark.parametrize("path", ["exit-methods", "preview"])
async def test_both_routes_need_a_session_and_the_origin(env, path):
    ref = {"origin": "phone", "id": "0" * 32, "symbol": "AAPL"}
    body = {"ref": ref, "contract": "auto", "method": "ladder"} if path == "exit-methods" else {
        "ref": ref, "contract": "auto", "order_type": "LMT", "quantity": None, "pick": None,
        "confirm_reject": False, "action": "order"}
    async with _client(env) as client:
        r = await client.post(f"{BASE}/{path}", json=body, headers=HEADERS)
        assert r.status_code == 401, r.text
        await _login(env, client)
        r = await client.post(f"{BASE}/{path}", json=body, headers={"Origin": "https://evil.test"})
        assert r.status_code == 403, r.text
        r = await client.post(f"{BASE}/{path}", json=body)
        assert r.status_code == 403, r.text


@pytest.mark.parametrize("where", ["top", "ref", "pick"])
@pytest.mark.parametrize("extra", ["limit_price", "stop", "entryPrice", "option_symbol", "broker", "max_quantity"])
async def test_extra_body_fields_are_rejected(env, phone, where, extra):
    ref = await store_job(env)
    r = await method(phone, ref)
    pick = {"result_id": r.json()["result_id"], "method": "ladder", "row": 0, "stop_basis": "stock"}
    body = {"ref": dict(ref), "contract": "auto", "order_type": "LMT", "quantity": 1, "pick": pick,
            "confirm_reject": False, "action": "order"}
    {"top": body, "ref": body["ref"], "pick": body["pick"]}[where][extra] = 999
    r = await phone.post(f"{BASE}/preview", json=body, headers=HEADERS)
    assert r.status_code == 422, r.text
    assert "extra_forbidden" in r.text


async def test_exit_methods_rejects_extra_fields(env, phone):
    ref = await store_job(env)
    r = await phone.post(f"{BASE}/exit-methods", headers=HEADERS,
                         json={"ref": ref, "contract": "auto", "method": "ladder", "premium": 1})
    assert r.status_code == 422 and "extra_forbidden" in r.text


@pytest.mark.parametrize("over", [
    {"quantity": 0}, {"quantity": -1}, {"quantity": 1.5}, {"quantity": "2"}, {"order_type": "STP"},
    {"action": "close"}, {"contract": -1}, {"contract": "alt"},
])
async def test_malformed_choices_are_rejected(env, phone, over):
    ref = await store_job(env)
    r = await preview(phone, ref, pick=None, **over)
    assert r.status_code == 422, r.text
    assert "code" not in r.json()


# ── card reference ───────────────────────────────────────────────────────────

async def test_unknown_cards_are_404(env, phone):
    ref = await store_job(env)
    for bad in ({**ref, "symbol": "MSFT"}, {**ref, "id": "f" * 32}, {**ref, "id": "../x"},
                {"origin": "schedule", "id": "x", "symbol": "AAPL"},
                {"origin": "manual", "id": "20261211-abcdef12", "symbol": "AAPL"}):
        refused(await method(phone, bad), "card_not_found", 404)


async def test_a_stocks_job_is_not_orderable(env, phone):
    ref = await store_job(env, mode="stocks", result=make_result(make_card()))
    refused(await method(phone, ref), "card_not_found", 404)


async def test_manual_card_needs_the_current_scan_id(env, phone, monkeypatch):
    from app.routers import scan as scan_mod

    class Held:
        def model_dump(self, mode="json"):
            # the held result of a checked run: each card carries its own all-clear status
            card = make_card()
            card["contractIdentity"] = {
                "primary": None, "legs": [None] * len(card.get("legs") or []),
                "alternatives": [{"summary": None, "legs": [None] * len(a.get("legs") or [])}
                                 for a in card["alternatives"]]}
            return {**make_result(card), "timestamp": datetime.now(timezone.utc).isoformat()}

    monkeypatch.setattr(scan_mod, "_last_result", Held())
    ref = {"origin": "manual", "id": "20261211-abcdef12", "symbol": "AAPL"}
    assert (await method(phone, ref)).status_code == 200
    refused(await method(phone, {**ref, "id": "20261211-00000000"}), "card_not_found", 404)


async def test_scheduled_card_loads(env, phone, monkeypatch):
    from app.models.scheduled_scan_run import ScheduledScanRunBase, ScheduledScanRunModel
    from app.services.scan_schedule_store import scan_schedule_store

    async with env.factory() as db:
        conn = await db.connection()
        await conn.run_sync(ScheduledScanRunBase.metadata.create_all)
        run_id = "12345678-1234-1234-1234-123456789012"
        db.add(ScheduledScanRunModel(id=run_id, schedule_entry_id="s1", mode="options", status="success",
                                     fired_at=datetime.now(timezone.utc),
                                     result_json=json.dumps(make_result(make_card()))))
        await db.commit()
    monkeypatch.setattr(scan_schedule_store, "get",
                        lambda i: {"id": "s1", "mode": "options", "resolved_request": {}})
    r = await method(phone, {"origin": "schedule", "id": run_id, "symbol": "AAPL"})
    assert r.status_code == 200, r.text


# ── exit methods ─────────────────────────────────────────────────────────────

async def test_ladder_rows_are_the_cards_own_targets(env, phone):
    r = await method(phone, await store_job(env))
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["method"] == "ladder" and data["contract"] == CONTRACT and data["result_id"]
    assert data["rows"] == [
        {"row": 0, "label": "T1", "price": 198.0, "stock_price": 198.0, "option_price": None,
         "estimated_option_price": 7.1, "days": None},
        {"row": 1, "label": "T2", "price": 206.0, "stock_price": 206.0, "option_price": None,
         "estimated_option_price": 10.4, "days": None},
        {"row": 2, "label": "T3", "price": 214.0, "stock_price": 214.0, "option_price": None,
         "estimated_option_price": 15.9, "days": None},
    ]


async def test_arithmetic_sends_the_pcs_inputs(env, phone, monkeypatch):
    seen = []
    real = contracts_router.exit_plan

    async def spy(req):
        seen.append(req)
        return await real(req)

    monkeypatch.setattr(contracts_router, "exit_plan", spy)
    env.market.stock = 191.25
    ref = await store_job(env, result=make_result(make_card(), rr_overrides={"rr_target_r_multiple": 2.5}))
    r = await method(phone, ref, "arithmetic")
    assert r.status_code == 200, r.text
    # TradeCard/index.tsx:1049-1076
    assert seen[0].model_dump(exclude_none=True) == {
        "symbol": "AAPL", "direction": "Bullish", "entry_price": 191.25, "strike": 190.0, "dte": 35,
        "premium": 5.3, "trend_score": 82.0, "target_r_multiple": 2.5, "horizon_preset": "Swing"}
    rows = r.json()["rows"]
    assert rows and all(x["label"].endswith(":1") and x["stock_price"] == x["price"]
                        and x["option_price"] is None for x in rows)


@pytest.mark.parametrize("name", ["monte_carlo", "barrier_race"])
async def test_simulation_methods_run_the_structural_stop_first(env, phone, monkeypatch, name):
    from app.routers.contracts import StructuralStopResponse
    monkeypatch.setattr(contracts_router, "structural_stop", AsyncMock(return_value=StructuralStopResponse(
        available=True, price=183.5, source="swing_low", confidence=70, distancePct=3.4)))
    seen = []
    real = contracts_router.first_passage

    async def spy(req):
        seen.append(req)
        return await real(req)

    monkeypatch.setattr(contracts_router, "first_passage", spy)
    r = await method(phone, await store_job(env), name)
    assert r.status_code == 200, r.text
    structural = contracts_router.structural_stop.await_args.args[0]
    assert (structural.stock_price, structural.strike, structural.dte, structural.premium,
            structural.horizon_preset) == (190.0, 190.0, 35, 5.3, "Swing")
    req = seen[0]
    assert (req.invalidation_price, req.delta, req.trend_score, req.premium_stop_pct) == (183.5, 0.45, 82, None)
    assert (req.horizon_preset, req.hold_min, req.hold_max) == ("Swing", 5, 15)
    rows = r.json()["rows"]
    assert len(rows) == 3 and [x["label"] for x in rows] == ["T20%", "T35%", "T50%"]
    if name == "barrier_race":
        assert all(x["stock_price"] is None and x["option_price"] == x["price"] for x in rows)
    else:
        assert all(x["option_price"] == x["price"] for x in rows)


async def test_without_a_structural_level_the_simulation_uses_the_cards_stop(env, phone, monkeypatch):
    from app.routers.contracts import StructuralStopResponse
    monkeypatch.setattr(contracts_router, "structural_stop",
                        AsyncMock(return_value=StructuralStopResponse(available=False)))
    seen = []
    real = contracts_router.first_passage

    async def spy(req):
        seen.append(req)
        return await real(req)

    monkeypatch.setattr(contracts_router, "first_passage", spy)
    assert (await method(phone, await store_job(env), "monte_carlo")).status_code == 200
    assert seen[0].invalidation_price == 182.0


async def test_a_method_that_cannot_be_calculated_says_so(env, phone, monkeypatch):
    monkeypatch.setattr(contracts_router, "fetch_candles_async", AsyncMock(return_value=[]))
    refused(await method(phone, await store_job(env), "arithmetic"), "method_unavailable")


async def test_an_alternative_gets_a_server_recomputed_plan(env, phone, monkeypatch):
    seen = []
    real = contracts_router.recompute_plan

    async def spy(req):
        seen.append(req)
        return await real(req)

    monkeypatch.setattr(contracts_router, "recompute_plan", spy)
    env.market.quote["price"] = 3.2
    ref = await store_job(env)
    r = await method(phone, ref, contract=0)
    assert r.status_code == 200, r.text
    assert r.json()["contract"] == f"AAPL|195|{EXPIRY}|C"
    req = seen[0]
    # step-7-trade-card/page.tsx:914-932
    assert (req.symbol, req.direction, req.stock_price, req.strike, req.dte, req.premium, req.delta,
            req.spread, req.quote_live) == ("AAPL", "Bullish", 190.0, 195.0, 35, 3.2, 0.33, 0.1, True)
    assert req.final_stop.price == 182.0
    assert (req.target_stock_price, req.target_source) == (206.0, "arithmetic")
    assert (req.horizon_preset, req.hold_min, req.hold_max) == ("Swing", 5, 15)

    r = await preview(phone, ref, contract=0, pick={
        "result_id": r.json()["result_id"], "method": "ladder", "row": 0, "stop_basis": "premium"})
    assert r.status_code == 200, r.text
    draft = phone_order.drafts.get(r.json()["draft_id"])
    assert draft.body["contract"] == draft.option_symbol == f"AAPL|195|{EXPIRY}|C"
    assert draft.body["orderLimitPrice"] == r.json()["limit_price"] == 3.2
    assert draft.body["tradeCardSnapshot"]["strike"] == 195
    assert draft.body["tradeCardSnapshot"]["contractScore"] == 68
    assert draft.body["stop"] == 182.0
    assert draft.body["pickedStopBasis"] == "premium"


@pytest.mark.parametrize("index", [1, 7])
async def test_a_spread_or_missing_alternative_is_refused(env, phone, index):
    refused(await method(phone, await store_job(env), contract=index), "no_contract")


@pytest.mark.parametrize("variant", ["missing", "none"])
async def test_an_alternative_index_on_a_card_without_an_alternatives_list_is_refused(env, phone, variant):
    card = make_card()
    if variant == "missing":
        del card["alternatives"]
    else:
        card["alternatives"] = None
    refused(await method(phone, await store_job(env, card), contract=0), "no_contract")


# ── the pick ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("action", ["order", "track"])
async def test_a_pick_is_required(env, phone, action):
    ref = await store_job(env)
    refused(await preview(phone, ref, pick=None, action=action), "pick_required")


async def test_a_pick_is_bound_to_its_card_contract_method_and_session(env, phone):
    ref, other = await store_job(env), await store_job(env, result=make_result(make_card()))
    r = await method(phone, ref)
    pick = {"result_id": r.json()["result_id"], "method": "ladder", "row": 0, "stop_basis": "stock"}
    refused(await preview(phone, other, pick=pick), "pick_required")
    refused(await preview(phone, ref, contract=0, pick=pick), "pick_required")
    refused(await preview(phone, ref, pick={**pick, "method": "arithmetic"}), "pick_required")
    refused(await preview(phone, ref, pick={**pick, "row": 3}), "pick_required")
    refused(await preview(phone, ref, pick={**pick, "result_id": "nope"}), "pick_required")
    async with _client(env) as second:
        await _login(env, second)
        refused(await preview(second, ref, pick=pick), "pick_required")
    assert (await preview(phone, ref, pick=pick)).status_code == 200
    assert (await preview(phone, ref, pick={**pick, "row": None})).status_code == 200


async def test_a_method_result_expires_after_15_minutes(env, phone):
    ref = await store_job(env)
    r = await method(phone, ref)
    result_id = r.json()["result_id"]
    later = datetime.now(timezone.utc) + timedelta(minutes=16)
    stored = phone_order.method_results.get(result_id)
    assert stored is not None
    assert phone_order.method_results.get(result_id, now=later) is None


# ── preview ──────────────────────────────────────────────────────────────────

async def test_preview_returns_the_review_and_writes_nothing(env, phone):
    ref = await store_job(env)
    r = await preview(phone, ref)
    assert r.status_code == 200, r.text
    data = r.json()
    assert await table_counts(env) == [0, 0, 0, 0]
    assert re.fullmatch(r"REC-[0-9]{13}-[A-Z0-9]{4}", data["rec_id"])
    assert data["action"] == "order" and data["broker"] == "Tradier paper"
    assert (data["contract"], data["order_type"], data["limit_price"]) == (CONTRACT, "LMT", 5.25)
    # $2,000 daily budget at $5.25 -> 3; the position caps alone would allow 5.
    assert (data["quantity"], data["max_quantity"]) == (3, 3)
    assert data["max_loss"] == 1575.0 and data["stock_stop"] == 182.0
    assert (data["scan_price"], data["live_price"]) == (190.0, 190.0)
    assert data["earnings"]["zone"] == "none"
    assert data["pick"]["method"] == "ladder" and data["pick"]["row"] == 1
    assert [x["label"] for x in data["pick"]["rows"]] == ["T1", "T2", "T3"]
    options = data["passkey"]
    assert options["userVerification"] == "required"
    assert [c["id"] for c in options["allowCredentials"]] == [phone.authenticator.credential_id_b64]

    draft = phone_order.drafts.get(data["draft_id"])
    assert draft.rec_id == data["rec_id"] and draft.fingerprint.startswith("v1:")
    assert draft.credential_id == phone.authenticator.credential_id_b64
    assert (draft.body["recId"], draft.body["contract"], draft.body["qty"], draft.body["orderType"],
            draft.body["orderLimitPrice"]) == (data["rec_id"], CONTRACT, 3, "LMT", 5.25)
    assert (draft.order_type, draft.limit_price, draft.quantity, draft.option_symbol, draft.symbol) == (
        "LMT", 5.25, 3, CONTRACT, "AAPL")
    # The challenge verifies for this draft only (what T5's confirm will do).
    assertion = phone.authenticator.get(json.dumps(options))
    async with env.factory() as db:
        await mobile_auth.finish_step_up(db, assertion, draft.credential_id, draft.draft_id,
                                         rp_id=RP_ID, origin=ORIGIN)


async def test_the_drafts_body_is_what_the_writer_accepts_unchanged(env, phone):
    from app.services.position_writer import create_position

    data = (await preview(phone, await store_job(env), quantity=2)).json()
    draft = phone_order.drafts.get(data["draft_id"])
    async with env.factory() as db:
        outcome = await create_position(
            PortfolioPositionCreate(**draft.body), db, review_fingerprint=draft.fingerprint,
            quote_fetcher=env.market.contract_quote, price_fetcher=env.market.price)
    row = outcome.position
    assert (row.rec_id, row.contract, row.qty) == (draft.rec_id, CONTRACT, 2)
    assert row.prepared_order["quantity"] == 2 and row.prepared_order["limit"] == "5.25"
    assert row.prepared_order["instrument"] == draft.option_symbol
    assert row.premium_stop_pct is None


async def test_market_order_prices_the_budget_at_the_ask(env, phone, monkeypatch):
    seen = []

    async def ask(instrument, order_type, limit_price):
        seen.append((instrument, order_type, limit_price))
        return 7.0

    monkeypatch.setattr(phone_order, "opening_price", ask)
    data = (await preview(phone, await store_job(env), order_type="MKT")).json()
    assert seen == [(CONTRACT, "MKT", None)]
    assert (data["order_type"], data["limit_price"], data["quantity"], data["max_loss"]) == ("MKT", None, 2, 1400.0)
    draft = phone_order.drafts.get(data["draft_id"])
    assert (draft.body["orderType"], draft.body["orderLimitPrice"], draft.limit_price) == ("MKT", None, None)


async def test_an_unreadable_order_price_refuses(env, phone, monkeypatch):
    from app.services.daily_risk import DailyRiskError

    async def broken(*a):
        raise DailyRiskError("Daily risk budget requires a finite positive opening price")

    monkeypatch.setattr(phone_order, "opening_price", broken)
    refused(await preview(phone, await store_job(env), order_type="MKT"), "over_limit")


async def test_track_ignores_the_money_budget_and_sends_no_order_fields(env, phone):
    await env.ledger.reserve("spent", instrument="X|STOCK", quantity=1, price=2000, source="manual")
    data = (await preview(phone, await store_job(env), action="track")).json()
    assert (data["quantity"], data["max_quantity"]) == (5, 5)
    assert data["broker"] is None and data["order_type"] is None and data["limit_price"] is None
    assert data["max_loss"] == 2650.0
    body = phone_order.drafts.get(data["draft_id"]).body
    assert "orderType" not in body and "orderLimitPrice" not in body


async def test_arithmetic_pick_carries_the_exit_plan(env, phone):
    ref = await store_job(env)
    r = await method(phone, ref, "arithmetic")
    row = r.json()["rows"][0]
    data = (await preview(phone, ref, pick={"result_id": r.json()["result_id"], "method": "arithmetic",
                                            "row": 0, "stop_basis": "stock"})).json()
    body = phone_order.drafts.get(data["draft_id"]).body
    assert body["pickedMethod"] == "arithmetic" and body["pickedRowStockPrice"] == row["stock_price"]
    assert body["exitPlan"]["computedAt"] and body["exitPlan"]["targets"][0]["price"] == row["price"]
    assert body["structuralStop"] is None


async def test_monte_carlo_pick_carries_the_structural_stop(env, phone, monkeypatch):
    from app.routers.contracts import StructuralStopResponse
    monkeypatch.setattr(contracts_router, "structural_stop", AsyncMock(return_value=StructuralStopResponse(
        available=True, price=183.5, source="swing_low", confidence=70, distancePct=3.4)))
    data = (await preview(phone, await store_job(env), name="monte_carlo", row=0)).json()
    body = phone_order.drafts.get(data["draft_id"]).body
    assert body["structuralStop"] == 183.5 and body["exitPlan"] is None
    assert body["pickedMethod"] == "monte_carlo"


# ── gates: one refusing and one passing case each, and again later ───────────

async def gates(env, ref, **kw):
    kw.setdefault("confirm_reject", False)
    async with env.factory() as db:
        return await phone_order.run_gates(db, ref, "auto", **kw)


async def gate_code(env, ref, **kw):
    with pytest.raises(phone_order.PhoneOrderRefused) as exc:
        await gates(env, ref, **kw)
    return exc.value.code


async def test_gates_pass_on_a_good_card(env):
    report = await gates(env, await store_job(env))
    assert report.stock_price == 190.0 and report.quote["price"] == 5.3
    assert report.contract.option_symbol == CONTRACT and report.earnings["zone"] == "none"


async def test_gate_stale_run(env, phone):
    old = datetime.now(timezone.utc) - timedelta(days=3)
    ref = await store_job(env, finished_at=old)
    refused(await method(phone, ref), "stale_run")
    assert await gate_code(env, ref) == "stale_run"
    fresh = await store_job(env, result=make_result(make_card()))
    assert (await preview(phone, fresh)).status_code == 200
    # state changed between preview and confirm: the same function, a day later
    assert await gate_code(env, fresh, now=datetime.now(timezone.utc) + timedelta(days=1, hours=1)) == "stale_run"


async def test_gate_stale_run_when_finished_at_is_missing(env, monkeypatch):
    ref = await store_job(env)
    real = phone_order.load_card

    async def no_time(db, r):
        loaded = await real(db, r)
        object.__setattr__(loaded, "finished_at", None)
        return loaded

    monkeypatch.setattr(phone_order, "load_card", no_time)
    assert await gate_code(env, ref) == "stale_run"


@pytest.mark.parametrize("change,code", [
    ({"direction": "Bearish"}, "bearish"),
    ({"spreadType": "bear_call"}, "spread_card"), ({"spreadType": "bear_put"}, "spread_card"),
    ({"direction": "Bearish", "spreadType": "bear_put"}, "bearish"),   # direction is checked first
])
async def test_gate_bearish(env, phone, change, code):
    ref = await store_job(env, make_card(**change))
    refused(await method(phone, ref), code)
    assert await gate_code(env, ref) == code


async def test_gate_bearish_put_right(env):
    card = make_card()
    card["contractDetails"]["right"] = "P"
    assert await gate_code(env, await store_job(env, card)) == "put_contract"
    card = make_card(spreadType="single")
    assert (await gates(env, await store_job(env, card))).contract.right == "C"


@pytest.mark.parametrize("field,value", [
    ("strike", None), ("expiry", ""), ("right", ""),
    ("expiry", (date.today() - timedelta(days=2)).isoformat()), ("expiry", "TBD"),
])
async def test_gate_no_contract(env, phone, field, value):
    card = make_card()
    card["contractDetails"][field] = value
    ref = await store_job(env, card)
    refused(await method(phone, ref), "no_contract")
    assert await gate_code(env, ref) == "no_contract"


async def test_gate_no_contract_without_contract_details(env):
    assert await gate_code(env, await store_job(env, make_card(contractDetails=None))) == "no_contract"


@pytest.mark.parametrize("change", [{"earningsDays": 10}, {"earningsVeto": True, "earningsDays": 30}])
@pytest.mark.parametrize("action", ["order", "track"])
async def test_gate_earnings_red_from_the_scan(env, phone, change, action):
    ref = await store_job(env, make_card(**change))
    refused(await preview(phone, ref, action=action), "earnings_red")


async def test_gate_earnings_red_from_a_fresh_date(env, phone, monkeypatch):
    ref = await store_job(env)
    assert (await preview(phone, ref)).status_code == 200
    monkeypatch.setattr(auto_trader, "_fetch_earnings_date", lambda s: date.today() + timedelta(days=20))
    assert await gate_code(env, ref) == "earnings_red"
    refused(await preview(phone, ref), "earnings_red")
    monkeypatch.setattr(auto_trader, "_fetch_earnings_date", lambda s: date.today() + timedelta(days=21))
    assert (await preview(phone, ref)).status_code == 200


async def test_gate_earnings_scan_value_is_aged_by_the_runs_age(env):
    """earningsGate.ts:113-148: days at scan minus calendar days since the run.
    22 days at a run 2 days old is 20: inside the 21-day window."""
    card = make_card(earningsDays=22)
    run_at = datetime.now(timezone.utc)
    ref = await store_job(env, card, finished_at=run_at)
    assert (await gates(env, ref)).earnings["days"] == 22
    loaded_later = run_at + timedelta(days=2)
    async with env.factory() as db:
        loaded = await phone_order.load_card(db, ref)
    state = phone_order.scan_earnings(loaded, now=loaded_later)
    assert (state["days"], state["zone"]) == (20, "red")


async def test_gate_earnings_window_without_veto_days_uses_the_hold(env):
    # earningsGate.ts:194-203: max(reject, hold) for a hold under 90 days.
    result = make_result(make_card(earningsDays=14), event_window={"reject_days": 10, "caution_days": 20})
    assert await gate_code(env, await store_job(env, result=result)) == "earnings_red"
    result = make_result(make_card(earningsDays=16), event_window={"reject_days": 10, "caution_days": 20})
    assert (await gates(env, await store_job(env, result=result))).earnings["zone"] == "none"


async def test_yellow_and_unknown_earnings_warn_but_do_not_block(env, phone, monkeypatch):
    window = {"reject_days": 21, "caution_days": 45, "veto_days": 21, "hold_caution_days": 120}
    ref = await store_job(env, result=make_result(make_card(earningsDays=60), event_window=window))
    data = (await preview(phone, ref)).json()
    assert data["earnings"]["zone"] == "yellow" and data["earnings"]["days"] == 60
    assert any("hold through earnings" in w for w in data["warnings"])

    def broken(symbol):
        raise RuntimeError("down")

    monkeypatch.setattr(auto_trader, "_fetch_earnings_date", broken)
    data = (await preview(phone, await store_job(env, result=make_result(
        make_card(earningsDays=None, earningsUnknown=True))))).json()
    assert data["earnings"]["unknown"] is True and data["earnings"]["zone"] == "none"
    assert any("unknown" in w.lower() for w in data["warnings"])


@pytest.mark.parametrize("window", [None, {}, {"veto_days": None}, {"veto_days": "21"}])
async def test_gate_earnings_unverifiable(env, phone, window):
    ref = await store_job(env, result=make_result(make_card(), event_window=window))
    refused(await preview(phone, ref), "earnings_unverifiable")


@pytest.mark.parametrize("stop", [None, 0, -1.0, 190.0, 195.0])
async def test_gate_no_stop(env, phone, stop):
    card = make_card()
    card["exit"]["invalidation"] = stop
    refused(await preview(phone, await store_job(env, card)), "no_stop")


async def test_gate_no_stop_when_the_stock_falls_before_confirm(env, phone):
    ref = await store_job(env)
    data = (await preview(phone, ref)).json()
    draft = phone_order.drafts.get(data["draft_id"])
    env.market.stock = 181.0
    assert await gate_code(env, ref, planned_card=draft.card) == "no_stop"


@pytest.mark.parametrize("quote", [
    None, {"price": 5.3, "quoteLive": False}, {"price": 5.3}, {"price": 0, "quoteLive": True},
])
async def test_gate_no_live_quote(env, phone, quote):
    ref = await store_job(env)
    r = await method(phone, ref)
    pick = {"result_id": r.json()["result_id"], "method": "ladder", "row": 0, "stop_basis": "stock"}
    assert (await preview(phone, ref, pick=pick)).status_code == 200
    env.market.quote = quote
    refused(await preview(phone, ref, pick=pick), "no_live_quote")
    assert await gate_code(env, ref) == "no_live_quote"


async def test_gate_no_live_quote_without_a_stock_price(env):
    env.market.stock = None
    assert await gate_code(env, await store_job(env)) == "no_live_quote"


async def test_gate_reject_unconfirmed(env, phone):
    ref = await store_job(env, make_card(finalStatus="REJECT"))
    refused(await preview(phone, ref), "reject_unconfirmed")
    r = await preview(phone, ref, confirm_reject=True)
    assert r.status_code == 200, r.text
    assert phone_order.drafts.get(r.json()["draft_id"]).confirm_reject is True
    assert await gate_code(env, ref) == "reject_unconfirmed"
    await gates(env, ref, confirm_reject=True)


async def test_gate_daily_count(env, phone):
    ref = await store_job(env)
    await add_row(env, 3, price=0.5, created_at=datetime.now(timezone.utc) - timedelta(days=1))
    await add_row(env, 4, price=0.5)
    assert (await preview(phone, ref)).status_code == 200
    await add_row(env, 1, symbol="QQ", price=0.5)          # the fifth today, saved between
    assert await gate_code(env, ref) == "daily_count"
    refused(await preview(phone, ref), "daily_count")


# ── over each limit: refused, whatever the body asks ─────────────────────────

async def test_quantity_above_the_maximum_is_refused_not_resized(env, phone):
    ref = await store_job(env)
    refused(await preview(phone, ref, quantity=4), "over_limit")
    refused(await preview(phone, ref, quantity=10 ** 9), "over_limit")
    refused(await preview(phone, ref, quantity=6, action="track"), "over_limit")
    assert (await preview(phone, ref, quantity=3)).json()["quantity"] == 3
    assert (await preview(phone, ref, quantity=1)).json()["quantity"] == 1


async def test_single_trade_limit(env, phone):
    env.config["portfolio"]["max_loss_per_trade_pct"] = 0.011     # $1,100 -> 2 contracts
    ref = await store_job(env)
    assert (await preview(phone, ref)).json()["max_quantity"] == 2
    refused(await preview(phone, ref, quantity=3), "over_limit")
    env.config["portfolio"]["max_loss_per_trade_pct"] = 0.004     # $400 -> not one
    refused(await preview(phone, ref, quantity=1), "over_limit")


@pytest.mark.parametrize("action", ["order", "track"])
async def test_total_exposure_limit(env, phone, action):
    await add_row(env, 1, price=249.0, qty=1)                      # $24,900 of $25,000
    r = await preview(phone, await store_job(env), action=action, quantity=1)
    refused(r, "over_limit")
    assert "total_exposure_limit_reached" in r.json()["detail"]


async def test_concurrent_position_limit(env, phone):
    env.config["portfolio"]["max_concurrent_positions"] = 2
    await add_row(env, 2, price=0.5, created_at=datetime.now(timezone.utc) - timedelta(days=2))
    r = await preview(phone, await store_job(env), quantity=1)
    refused(r, "over_limit")
    assert "max_concurrent_positions_reached" in r.json()["detail"]


async def test_same_symbol_limit(env, phone):
    await add_row(env, 1, symbol="AAPL", price=0.5)
    r = await preview(phone, await store_job(env), quantity=1)
    refused(r, "over_limit")
    assert "duplicate_symbol_already_open" in r.json()["detail"]


async def test_duplicate_contract_is_refused(env, phone):
    async with env.factory() as db:
        db.add(PortfolioPositionModel(rec_id="REC-D", symbol="AAPL", contract=CONTRACT, direction="Bullish",
                                      entry_price=1.0, qty=1, entry_date=date.today().isoformat(), targets=[]))
        await db.commit()
    refused(await preview(phone, await store_job(env), quantity=1), "duplicate_contract", 409)


async def test_daily_money_budget_limit(env, phone):
    await env.ledger.reserve("a", instrument="X|STOCK", quantity=1, price=1000, source="manual")
    ref = await store_job(env)
    assert (await preview(phone, ref)).json()["max_quantity"] == 1       # $1,000 left, $525 each
    refused(await preview(phone, ref, quantity=2), "over_limit")
    await env.ledger.reserve("b", instrument="X|STOCK", quantity=1, price=500, source="manual")
    r = await preview(phone, ref, quantity=1)
    refused(r, "over_limit")
    assert "daily risk budget" in r.json()["detail"].lower()


# ── DailyRiskService.remaining ───────────────────────────────────────────────

async def test_remaining_is_what_reserve_would_still_accept(env):
    from app.services.daily_risk import DailyRiskError

    ledger = env.ledger
    assert await ledger.remaining() == 200000
    assert (await table_counts(env))[2] == 0, "remaining() writes nothing"
    await ledger.reserve("a", instrument="X|STOCK", quantity=1, price=1234.565, source="manual")
    assert await ledger.remaining() == 200000 - 123457
    with pytest.raises(DailyRiskError):
        await ledger.reserve("b", instrument="X|STOCK", quantity=1, price=765.44, source="manual")
    await ledger.reserve("c", instrument="X|STOCK", quantity=1, price=765.43, source="manual")
    assert await ledger.remaining() == 0


async def test_remaining_counts_losses_not_yet_imported_without_importing_them(env):
    from app.models.closed_position import ClosedPositionModel
    from app.models.daily_risk import DailyRiskLoss

    async with env.factory() as db:
        db.add(ClosedPositionModel(
            id="c1", rec_id="r", symbol="X", contract="X|STOCK", direction="Bullish", entry_price=20.0,
            exit_price=5.0, exit_date=date.today().isoformat(), qty_closed=100,
            realized_pnl_dollar=-1500.0, realized_pnl_pct=-75.0, closed_at=datetime.now(timezone.utc)))
        await db.commit()
    assert await env.ledger.remaining() == 50000
    async with env.factory() as db:
        assert (await db.execute(select(func.count()).select_from(DailyRiskLoss))).scalar_one() == 0


# ── the draft store T5 consumes ──────────────────────────────────────────────

async def test_a_draft_is_single_use_bound_and_expires(env, phone):
    data = (await preview(phone, await store_job(env))).json()
    draft_id, rec_id = data["draft_id"], data["rec_id"]
    cred = phone.authenticator.credential_id_b64
    assert phone_order.drafts.holds_rec(rec_id)
    assert phone_order.drafts.consume(draft_id, "someone-else") is None
    assert phone_order.drafts.holds_rec(rec_id), "another credential cannot burn it"
    later = datetime.now(timezone.utc) + timedelta(minutes=6)
    assert phone_order.drafts.get(draft_id) is not None
    assert not phone_order.drafts.holds_rec(rec_id, now=later)
    assert phone_order.drafts.consume(draft_id, cred, now=later) is None

    data = (await preview(phone, await store_job(env, result=make_result(make_card())))).json()
    first = phone_order.drafts.consume(data["draft_id"], cred)
    assert first is not None and first.rec_id == data["rec_id"]
    assert phone_order.drafts.consume(data["draft_id"], cred) is None
    assert not phone_order.drafts.holds_rec(data["rec_id"])


# ── mounting ─────────────────────────────────────────────────────────────────

def _paths(application):
    from tests.route_inventory import iter_api_routes
    return {r.path for r in iter_api_routes(application.routes)}


def test_the_router_is_mounted_only_with_mobile_login(monkeypatch):
    from app.main import create_app

    on = _paths(create_app())
    assert {f"{BASE}/exit-methods", f"{BASE}/preview"} <= on
    monkeypatch.delenv("WEBAUTHN_RP_ID")
    get_settings.cache_clear()
    assert not [p for p in _paths(create_app()) if p.startswith(BASE)]


# ── the reason vocabulary (MOBILE-ORDER-BLOCK-REASONS) ───────────────────────

def _gate_codes() -> set:
    import inspect
    import re
    functions = (phone_order.load_card, phone_order.select_contract, phone_order._earnings_window,
                 phone_order._earnings, phone_order.run_gates)
    found = set()
    for fn in functions:
        found |= set(re.findall(r'PhoneOrderRefused\(\s*"(\w+)"', inspect.getsource(fn)))
    return found


def test_every_gate_code_has_a_reason_row():
    codes = _gate_codes()
    assert codes == {
        "card_not_found", "stale_run", "bearish", "spread_card", "put_contract", "no_contract",
        "earnings_red", "earnings_unverifiable", "no_live_quote", "no_stop", "reject_unconfirmed",
        "daily_count", "identity_unverified",
    }
    missing = codes - set(phone_order.ORDER_REASON_FIX)
    assert not missing, f"gate codes with no 'what you can do' line: {sorted(missing)}"
    for code in codes:
        line = phone_order.ORDER_REASON_FIX[code]
        assert isinstance(line, str) and line.strip()
    assert phone_order.NEEDS_OK == {"reject_unconfirmed"}


async def test_split_refusals_say_what_was_refused(env):
    async def message(card):
        try:
            await gates(env, await store_job(env, card))
        except phone_order.PhoneOrderRefused as exc:
            return exc.code, exc.status, exc.message
        raise AssertionError("not refused")

    code, status, text = await message(make_card(direction="Bearish"))
    assert (code, status) == ("bearish", 422) and "not validated" in text
    code, status, text = await message(make_card(spreadType="bear_call"))
    assert (code, status) == ("spread_card", 422) and "single call" in text
    put = make_card()
    put["contractDetails"]["right"] = "P"
    code, status, text = await message(put)
    assert (code, status) == ("put_contract", 422) and "Puts" in text
