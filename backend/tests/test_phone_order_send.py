"""MOBILE-P3-PAPER-TRADE T5 (#848): confirm, status, list, cancel and reconcile
(plan sections 3.6, 3.7 and 6).

The same real stack as test_phone_orders: SQLite file, real router, real passkey
ceremony, real position writer, real broker._submit with its durable attempt,
exposure hold and daily-risk ledger. Only market data and the Tradier adapter
are replaced; no network and no broker.
"""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update

from app.data.order_errors import OrderSubmissionUnknownError
from app.data.tradier_paper import OrderQueryError, OrderResult
from app.models.audit_event import AuditEventModel
from app.models.broker_attempt import BrokerAttempt, ExposureHold
from app.models.daily_risk import DailyRiskAttempt, DailyRiskBudget
from app.models.portfolio import PortfolioPositionModel
from app.routers import broker as broker_routes
from app.services import audit, daily_risk, daily_risk_hooks, mobile_auth, phone_order
from tests.soft_authenticator import SoftAuthenticator
from tests.test_phone_orders import (  # noqa: F401  (fixtures are used by name)
    BASE, CONTRACT, HEADERS, ORIGIN, RP_ID, _client, _login, _mobile_env, add_row, config, env,
    make_card, make_result, market, phone, preview, store_job, table_counts,
)

NOTHING = [0, 0, 0, 0]          # rows, daily attempts, daily budget days, broker attempts
# conftest swaps these out for most test files; taken at import, before it does.
REAL_RISK_HOOKS = daily_risk_hooks.capture_daily_risk_hooks


class FakeTradier:
    def __init__(self):
        self.placed, self.canceled, self.queried = [], [], []
        self.reply = OrderResult(order_id="1001", status="ok", broker="tradier_paper")
        self.place_error = None
        self.order = {"status": "open", "quantity": 3.0, "exec_quantity": 0.0, "avg_fill_price": 0.0}
        self.query_error = None
        self.cancel_error = None
        self.after_cancel = None

    def place_order(self, order):
        self.placed.append(order)
        if self.place_error:
            raise self.place_error
        return self.reply

    def get_order(self, order_id):
        self.queried.append(order_id)
        if self.query_error:
            raise self.query_error
        return dict(self.order)

    def cancel_order(self, order_id):
        self.canceled.append(order_id)
        if self.cancel_error:
            raise self.cancel_error
        if self.after_cancel:
            self.order = {**self.order, **self.after_cancel}


class FakeRouter:
    def __init__(self, adapter):
        self.adapter, self.resolve_error = adapter, None

    def resolve(self, key):
        assert key == "tradier_paper"
        if self.resolve_error:
            raise self.resolve_error
        return self.adapter


@pytest.fixture
def tradier(monkeypatch, env, tmp_path):
    fake = FakeTradier()
    fake.router = FakeRouter(fake)
    monkeypatch.setattr(broker_routes, "build_router_from_credentials", lambda: fake.router)
    monkeypatch.setattr(daily_risk, "reserve", env.ledger.reserve)
    monkeypatch.setattr(daily_risk, "resolve", env.ledger.resolve)
    monkeypatch.setattr(daily_risk_hooks, "capture_daily_risk_hooks", REAL_RISK_HOOKS)
    monkeypatch.setattr(audit, "_LOG_PATH", str(tmp_path / "audit.log"))
    return fake


# ── helpers ──────────────────────────────────────────────────────────────────

async def reviewed(env, phone, **over) -> dict:
    r = await preview(phone, await store_job(env), **over)
    assert r.status_code == 200, r.text
    return r.json()


def signed(phone, review) -> dict:
    return phone.authenticator.get(json.dumps(review["passkey"]))


async def confirm(phone, review, assertion=None):
    return await phone.post(
        f"{BASE}/confirm", headers=HEADERS,
        json={"draft_id": review["draft_id"],
              "assertion": signed(phone, review) if assertion is None else assertion})


async def sent(env, phone, **over) -> dict:
    review = await reviewed(env, phone, **over)
    r = await confirm(phone, review)
    assert r.status_code == 200, r.text
    return {**review, "answer": r.json()}


async def status_of(phone, rec_id) -> dict:
    r = await phone.get(f"{BASE}/{rec_id}")
    assert r.status_code == 200, r.text
    return r.json()


async def post(phone, rec_id, action):
    return await phone.post(f"{BASE}/{rec_id}/{action}", headers=HEADERS)


async def rows(env, model):
    async with env.factory() as db:
        return (await db.execute(select(model))).scalars().all()


async def books(env, rec_id):
    """(row or None, hold or None, daily attempt state or None)"""
    async with env.factory() as db:
        row = (await db.execute(select(PortfolioPositionModel).where(
            PortfolioPositionModel.rec_id == rec_id))).scalar_one_or_none()
        hold = await db.get(ExposureHold, f"phone-{rec_id}")
        daily = await db.get(DailyRiskAttempt, f"phone-{rec_id}")
        return row, hold, None if daily is None else daily.state


async def reserved_cents(env) -> int:
    return sum(b.reserved_cents for b in await rows(env, DailyRiskBudget))


async def edit_row(env, rec_id, **values):
    async with env.factory() as db:
        await db.execute(update(PortfolioPositionModel)
                         .where(PortfolioPositionModel.rec_id == rec_id).values(**values))
        await db.commit()


async def delete_row(env, rec_id):
    async with env.factory() as db:
        row = (await db.execute(select(PortfolioPositionModel).where(
            PortfolioPositionModel.rec_id == rec_id))).scalar_one()
        await db.delete(row)
        await db.commit()


# ── confirm: the happy paths ─────────────────────────────────────────────────

async def test_a_limit_order_is_saved_then_sent_and_both_agree(env, phone, tradier):
    done = await sent(env, phone)
    rec_id = done["rec_id"]
    assert done["answer"] == {
        "result": "sent", "rec_id": rec_id, "action": "order", "contract": CONTRACT,
        "quantity": 3, "order_type": "LMT", "limit_price": 5.25, "order_id": "1001", "reason": None,
    }
    row, hold, daily = await books(env, rec_id)
    (order,) = tradier.placed
    assert (order.option_symbol, order.quantity, order.limit_price, order.order_type) == (
        row.contract, row.qty, 5.25, "LMT")
    assert (order.symbol, order.action, order.effect, order.tif, order.sec_type) == (
        "AAPL", "BUY", "OPEN", "DAY", "OPT")
    assert (row.contract, row.qty, row.order_attempt_id) == (CONTRACT, 3, f"phone-{rec_id}")
    assert row.prepared_order["limit"] == "5.25" and row.prepared_order["order_type"] == "LMT"
    assert hold.quantity == 3 and hold.saved_rec_id == rec_id and daily == "retained"
    (attempt,) = await rows(env, BrokerAttempt)
    assert (attempt.id, attempt.saved_rec_id, attempt.state, attempt.broker_order_id) == (
        f"phone-{rec_id}", rec_id, "submitted", "1001")
    assert json.loads(attempt.payload_canonical)["broker"] == "tradier_paper"
    assert rec_id not in phone_order.sending


async def test_a_market_order_is_saved_then_sent_and_both_agree(env, phone, tradier, monkeypatch):
    async def ask(instrument, order_type, limit_price):
        assert instrument == CONTRACT
        return 5.4

    monkeypatch.setattr(phone_order, "opening_price", ask)
    monkeypatch.setattr(daily_risk_hooks, "opening_price", ask)
    done = await sent(env, phone, order_type="MKT")
    assert done["answer"]["result"] == "sent", done["answer"]
    row, hold, _ = await books(env, done["rec_id"])
    (order,) = tradier.placed
    assert (order.option_symbol, order.quantity, order.order_type, order.limit_price) == (
        row.contract, row.qty, "MKT", None)
    assert row.prepared_order["order_type"] == "MKT" and row.prepared_order["limit"] is None
    assert hold.quantity == row.qty
    assert (done["answer"]["order_type"], done["answer"]["limit_price"]) == ("MKT", None)


async def test_track_only_saves_the_row_and_sends_nothing(env, phone, tradier):
    done = await sent(env, phone, action="track", quantity=2)
    rec_id = done["rec_id"]
    assert done["answer"] == {
        "result": "tracked", "rec_id": rec_id, "action": "track", "contract": CONTRACT,
        "quantity": 2, "order_type": None, "limit_price": None, "order_id": None, "reason": None,
    }
    row, hold, daily = await books(env, rec_id)
    assert row.qty == 2 and row.prepared_order is None and hold is None and daily is None
    assert tradier.placed == [] and await rows(env, BrokerAttempt) == []
    assert (await status_of(phone, rec_id))["status"] == "tracked"


async def test_a_draft_cannot_be_confirmed_twice(env, phone, tradier):
    done = await sent(env, phone)
    r = await phone.post(f"{BASE}/confirm", headers=HEADERS,
                         json={"draft_id": done["draft_id"], "assertion": signed(phone, done)})
    assert (r.status_code, r.json()["code"]) == (409, "draft_gone")
    assert len(tradier.placed) == 1 and len(await rows(env, PortfolioPositionModel)) == 1


async def test_two_confirms_at_once_send_one_order(env, phone, tradier):
    review = await reviewed(env, phone)
    first, second = signed(phone, review), signed(phone, review)
    a, b = await asyncio.gather(confirm(phone, review, first), confirm(phone, review, second))
    assert sorted([a.status_code, b.status_code]) == [200, 409]
    assert len(tradier.placed) == 1 and not phone_order.sending


async def test_an_unknown_draft_is_gone(env, phone, tradier):
    r = await phone.post(f"{BASE}/confirm", headers=HEADERS, json={"draft_id": "nope", "assertion": {}})
    assert (r.status_code, r.json()["code"]) == (409, "draft_gone")
    assert await table_counts(env) == NOTHING


async def test_an_expired_draft_is_gone(env, phone, tradier):
    review = await reviewed(env, phone)
    draft = phone_order.drafts.get(review["draft_id"])
    object.__setattr__(draft, "expires_at", datetime.now(timezone.utc) - timedelta(seconds=1))
    r = await confirm(phone, review)
    assert (r.status_code, r.json()["code"]) == (409, "draft_gone")
    assert await table_counts(env) == NOTHING and tradier.placed == []


async def test_another_sessions_confirm_does_not_burn_the_draft(env, phone, tradier):
    review = await reviewed(env, phone)
    async with _client(env) as other:
        other.authenticator = await _login(env, other)
        r = await confirm(other, review)
        assert (r.status_code, r.json()["code"]) == (409, "draft_gone")
    assert await table_counts(env) == NOTHING
    assert (await confirm(phone, review)).json()["result"] == "sent"


@pytest.mark.parametrize("path,body", [
    ("confirm", {"draft_id": "d", "assertion": {}}),
    ("REC-1700000000000-ABCD/cancel", None),
    ("REC-1700000000000-ABCD/reconcile", None),
])
async def test_the_new_writes_need_a_session_and_the_origin(env, tradier, path, body):
    async with _client(env) as nobody:
        assert (await nobody.post(f"{BASE}/{path}", json=body, headers=HEADERS)).status_code == 401
        assert (await nobody.post(f"{BASE}/{path}", json=body)).status_code == 403
    async with _client(env) as client:
        await _login(env, client)
        r = await client.post(f"{BASE}/{path}", json=body, headers={"Origin": "https://evil.test"})
        assert r.status_code == 403


@pytest.mark.parametrize("path", ["", "/REC-1700000000000-ABCD"])
async def test_the_reads_need_a_session(env, tradier, path):
    async with _client(env) as nobody:
        assert (await nobody.get(f"{BASE}{path}")).status_code == 401


@pytest.mark.parametrize("extra", [{"quantity": 99}, {"limit_price": 0.01}, {"confirm_reject": True}])
async def test_confirm_rejects_extra_fields(env, phone, tradier, extra):
    review = await reviewed(env, phone)
    r = await phone.post(f"{BASE}/confirm", headers=HEADERS,
                         json={"draft_id": review["draft_id"], "assertion": signed(phone, review), **extra})
    assert r.status_code == 422
    assert await table_counts(env) == NOTHING and phone_order.drafts.get(review["draft_id"])


# ── confirm writes nothing without a valid passkey ───────────────────────────

async def _empty(env, phone, review):
    return {}


async def _wrong_credential(env, phone, review):
    return SoftAuthenticator(RP_ID, ORIGIN).get(json.dumps(review["passkey"]))


async def _another_passkey(env, phone, review):
    async with _client(env) as other:
        auth = await _login(env, other)
    return auth.get(json.dumps(review["passkey"]))


async def _replayed(env, phone, review):
    earlier = await reviewed(env, phone, action="track")
    assertion = signed(phone, earlier)
    async with env.factory() as db:
        await mobile_auth.finish_step_up(db, assertion, phone.authenticator.credential_id_b64,
                                         earlier["draft_id"], rp_id=RP_ID, origin=ORIGIN)
    return assertion


async def _expired(env, phone, review):
    with mobile_auth.challenges._lock:
        past = datetime.now(timezone.utc) - timedelta(seconds=1)
        for key, (_, binding) in list(mobile_auth.challenges._items.items()):
            mobile_auth.challenges._items[key] = (past, binding)
    return signed(phone, review)


async def _other_draft(env, phone, review):
    return signed(phone, await reviewed(env, phone, action="track"))


async def _no_user_verification(env, phone, review):
    phone.authenticator.user_verified = False
    return signed(phone, review)


@pytest.mark.parametrize("bad", [
    _empty, _wrong_credential, _another_passkey, _replayed, _expired, _other_draft, _no_user_verification,
])
async def test_confirm_writes_nothing_without_a_valid_passkey(env, phone, tradier, bad):
    review = await reviewed(env, phone)
    assertion = await bad(env, phone, review)
    r = await confirm(phone, review, assertion)
    assert (r.status_code, r.json()["code"]) == (403, "passkey_failed"), r.text
    assert await table_counts(env) == NOTHING and await rows(env, ExposureHold) == []
    assert tradier.placed == []
    # the draft is spent: a second try, even with a good passkey, sends nothing
    phone.authenticator.user_verified = True
    again = await confirm(phone, review)
    assert (again.status_code, again.json()["code"]) == (409, "draft_gone")
    assert tradier.placed == [] and not phone_order.sending
    assert (await status_of(phone, review["rec_id"]))["status"] == "not_sent"


async def test_confirm_without_an_assertion_field_changes_nothing(env, phone, tradier):
    review = await reviewed(env, phone)
    r = await phone.post(f"{BASE}/confirm", headers=HEADERS, json={"draft_id": review["draft_id"]})
    assert r.status_code == 422
    assert await table_counts(env) == NOTHING and tradier.placed == []


async def test_failed_confirmations_are_rate_limited_without_touching_sign_in(env, phone, tradier):
    review = await reviewed(env, phone)
    for _ in range(5):
        r = await phone.post(f"{BASE}/confirm", headers=HEADERS,
                             json={"draft_id": (await reviewed(env, phone, action="track"))["draft_id"],
                                   "assertion": {}})
        assert r.status_code == 403
    r = await confirm(phone, review)
    assert (r.status_code, r.json()["code"]) == (429, "too_many_attempts")
    assert phone_order.drafts.get(review["draft_id"]) is not None, "not spent while locked out"
    mobile_auth.limiter.check("203.0.113.5")           # the sign-in bucket is untouched
    assert tradier.placed == []


# ── confirm runs the gates again; the writer's refusals send nothing ─────────

def _alter(monkeypatch, change=None, **result_over):
    """The stored run reads differently from now on."""
    real = phone_order._load_result

    async def altered(db, origin, run_id):
        result, finished_at = await real(db, origin, run_id)
        result = json.loads(json.dumps(result))
        if change:
            change(result["candidates"][0])
        result.update(result_over)
        return result, finished_at

    monkeypatch.setattr(phone_order, "_load_result", altered)


async def _stale(env, monkeypatch):
    monkeypatch.setattr(phone_order, "is_stale", lambda *a, **k: True)


async def _bearish(env, monkeypatch):
    _alter(monkeypatch, lambda card: card.update(direction="Bearish"))


async def _no_contract(env, monkeypatch):
    _alter(monkeypatch, lambda card: card["contractDetails"].update(strike=None))


async def _earnings_red(env, monkeypatch):
    from app.services import auto_trader
    monkeypatch.setattr(auto_trader, "_fetch_earnings_date", lambda s: date.today() + timedelta(days=3))


async def _unverifiable(env, monkeypatch):
    _alter(monkeypatch, event_window=None)


async def _no_stop(env, monkeypatch):
    env.market.stock = 170.0


async def _no_quote(env, monkeypatch):
    env.market.quote["quoteLive"] = False


async def _rejected_now(env, monkeypatch):
    _alter(monkeypatch, lambda card: card.update(finalStatus="REJECT"))


async def _day_full(env, monkeypatch):
    await add_row(env, 5, price=0.5)


@pytest.mark.parametrize("code,change", [
    ("stale_run", _stale), ("bearish", _bearish), ("no_contract", _no_contract),
    ("earnings_red", _earnings_red), ("earnings_unverifiable", _unverifiable), ("no_stop", _no_stop),
    ("no_live_quote", _no_quote), ("reject_unconfirmed", _rejected_now), ("daily_count", _day_full),
])
async def test_every_gate_is_run_again_at_confirm(env, phone, tradier, monkeypatch, code, change):
    review = await reviewed(env, phone)
    await change(env, monkeypatch)
    before = await table_counts(env)
    r = await confirm(phone, review)
    assert (r.status_code, r.json()["code"]) == (422, code), r.text
    assert await table_counts(env) == before and tradier.placed == []
    assert not phone_order.sending


async def test_changed_values_ask_for_a_new_review(env, phone, tradier):
    review = await reviewed(env, phone)
    env.market.quote["price"] = 5.9
    r = await confirm(phone, review)
    assert (r.status_code, r.json()["code"]) == (412, "review_changed"), r.text
    assert await table_counts(env) == NOTHING and tradier.placed == []


async def test_the_writers_duplicate_refusal_sends_nothing(env, phone, tradier):
    review = await reviewed(env, phone)
    async with env.factory() as db:
        db.add(PortfolioPositionModel(
            rec_id="PC-1", symbol="AAPL", contract=CONTRACT, direction="Bullish", entry_price=1.0,
            qty=1, entry_date=date.today().isoformat(), targets=[]))
        await db.commit()
    r = await confirm(phone, review)
    assert (r.status_code, r.json()["code"]) == (409, "duplicate_contract"), r.text
    assert tradier.placed == [] and len(await rows(env, PortfolioPositionModel)) == 1


@pytest.mark.parametrize("limit,value", [
    ("max_total_exposure_pct", 0.001), ("max_concurrent_positions", 0), ("max_single_position_pct", 0.0001),
])
async def test_the_writers_limits_hold_at_confirm(env, phone, tradier, limit, value):
    review = await reviewed(env, phone)
    env.config["portfolio"][limit] = value
    r = await confirm(phone, review)
    assert r.status_code in (412, 422), r.text
    assert r.json()["code"] in ("over_limit", "review_changed")
    assert await table_counts(env) == NOTHING and tradier.placed == []


async def test_the_same_symbol_limit_holds_at_confirm(env, phone, tradier):
    review = await reviewed(env, phone)
    await add_row(env, symbol="AAPL", price=0.5)           # saved on the PC in between
    before = await table_counts(env)
    r = await confirm(phone, review)
    assert (r.status_code, r.json()["code"]) == (422, "over_limit"), r.text
    assert await table_counts(env) == before and tradier.placed == []


async def test_a_daily_budget_used_up_since_the_review_removes_the_row(env, phone, tradier):
    review = await reviewed(env, phone)
    await env.ledger.reserve("other", instrument="X", quantity=1, price=19.0, source="t", multiplier=100)
    r = await confirm(phone, review)
    assert r.status_code == 200, r.text
    assert r.json()["result"] == "not_sent" and "Daily risk budget" in r.json()["reason"]
    row, hold, daily = await books(env, review["rec_id"])
    assert (row, hold, daily) == (None, None, None) and tradier.placed == []
    assert (await status_of(phone, review["rec_id"]))["status"] == "not_sent"


# ── classification (port of frontend/lib/directOrder.ts) ─────────────────────

@pytest.mark.parametrize("status,detail", [
    (422, "quantity: Input should be greater than 0"),
    (503, "Broker credentials unavailable: ibkr_paper"),
    (400, "live trading via ibkr is not enabled"),
    (400, "Unknown broker: foo"),
    (502, "IBKR did not place the order: it asked for a confirmation"),
])
def test_provably_pre_submit_failures_are_not_sent(status, detail):
    assert phone_order.classify_failure(status, detail) == ("delete", detail, None)


@pytest.mark.parametrize("status,detail", [
    (400, "Expecting value: line 1 column 1"),
    (502, "Tradier paper order failed: HTTP 401 unauthorized"),
    (502, "Tradier paper order failed: HTTP 400 — IBKR did not place the order: x"),
    (400, "x Unknown broker y"),
    (503, "x Broker credentials unavailable"),
    (500, "boom"),
    (504, "Gateway Timeout"),
    (409, "Unresolved order fingerprint already exists"),
])
def test_every_other_failure_keeps_the_row(status, detail):
    assert phone_order.classify_failure(status, detail) == ("keep", detail, None)


def test_a_usable_id_with_a_live_status_is_placed():
    assert phone_order.classify_reply({"order_id": "ORD-1", "status": "Submitted"})[::2] == ("placed", "ORD-1")
    assert phone_order.classify_reply({"order_id": " ORD-2 "})[::2] == ("placed", "ORD-2")
    assert phone_order.classify_reply({"order_id": "ORD-1", "status": "accepted"})[::2] == ("placed", "ORD-1")
    assert phone_order.classify_reply({"order_id": "none-123", "status": "Submitted"})[::2] == (
        "placed", "none-123")


@pytest.mark.parametrize("status", ["Rejected", " REJECTED ", "OrderStatus.REJECTED"])
@pytest.mark.parametrize("order_id", ["ORD-1", "None", "null"])
def test_a_rejected_reply_is_not_sent(status, order_id):
    assert phone_order.classify_reply({"order_id": order_id, "status": status})[0] == "delete"


@pytest.mark.parametrize("status", [
    "Inactive", "Error", "Canceled", "Cancelled", "Expired", "Removed", "Partially Removed"])
def test_a_terminal_reply_keeps_the_row_with_its_id(status):
    assert phone_order.classify_reply({"order_id": "ORD-9", "status": status}) == (
        "keep", f"broker status {status}", "ORD-9")
    assert phone_order.classify_reply({"order_id": "None", "status": status}) == (
        "keep", f"broker status {status}", None)


@pytest.mark.parametrize("body", [
    {"order_id": "", "status": "Submitted"}, {"order_id": " Unknown ", "status": "Submitted"},
    {"status": "Submitted"}, {"order_id": 42}, None,
    {"order_id": "None", "status": "Submitted"}, {"order_id": "NONE", "status": "Submitted"},
    {"order_id": " none ", "status": "Submitted"}, {"order_id": "null", "status": "Submitted"},
])
def test_a_reply_without_a_usable_id_keeps_the_row(body):
    verdict, why, order_id = phone_order.classify_reply(body)
    assert (verdict, order_id) == ("keep", None)
    assert why.startswith("broker reply had no usable order ID")


# ── each outcome leaves the right row / hold / reservation ───────────────────

async def _rejected_by_broker(tradier):
    tradier.reply = OrderResult(order_id="1001", status="rejected", broker="tradier_paper")


async def _unknown_broker(tradier):
    tradier.router.resolve_error = ValueError("Unknown broker 'tradier_paper'. Available: []")


@pytest.mark.parametrize("fail", [_rejected_by_broker, _unknown_broker])
async def test_a_provably_unsent_order_removes_the_row_and_releases_everything(env, phone, tradier, fail):
    await fail(tradier)
    done = await sent(env, phone)
    assert done["answer"]["result"] == "not_sent" and done["answer"]["reason"], done["answer"]
    assert done["answer"]["order_id"] is None
    row, hold, daily = await books(env, done["rec_id"])
    assert row is None and hold is None and daily in (None, "released")
    assert await reserved_cents(env) == 0
    assert (await status_of(phone, done["rec_id"]))["status"] == "not_sent"


async def test_missing_broker_credentials_are_not_sent(env, phone, tradier, monkeypatch):
    def broken():
        raise RuntimeError("no file")

    monkeypatch.setattr(broker_routes, "build_router_from_credentials", broken)
    done = await sent(env, phone)
    assert done["answer"]["result"] == "not_sent"
    assert done["answer"]["reason"].startswith("Broker credentials unavailable")
    assert await books(env, done["rec_id"]) == (None, None, None)


@pytest.mark.parametrize("failure", ["transport", "no_id"])
async def test_an_unproven_outcome_keeps_row_hold_and_reservation(env, phone, tradier, failure):
    if failure == "transport":
        tradier.place_error = OrderSubmissionUnknownError("Tradier paper order failed: connection error")
    else:
        tradier.reply = OrderResult(order_id="", status="ok", broker="tradier_paper")
    done = await sent(env, phone)
    assert done["answer"]["result"] == "unknown" and done["answer"]["reason"], done["answer"]
    row, hold, daily = await books(env, done["rec_id"])
    assert row is not None and hold is not None and daily == "retained"
    assert len(tradier.placed) == 1


async def test_a_terminal_reply_that_is_not_a_rejection_keeps_the_row(env, phone, tradier):
    """As on the PC: the confirm keeps the row (directOrder.ts TERMINAL_KEEP),
    while broker.py itself counts "error" as rejected and releases its hold and
    reservation."""
    tradier.reply = OrderResult(order_id="1001", status="error", broker="tradier_paper")
    done = await sent(env, phone)
    assert (done["answer"]["result"], done["answer"]["order_id"]) == ("unknown", "1001")
    row, hold, daily = await books(env, done["rec_id"])
    assert row is not None and hold is None and daily == "released"


async def test_an_exception_after_the_row_is_saved_is_unknown_never_not_sent(env, phone, tradier, monkeypatch):
    async def explode(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(broker_routes, "_submit", explode)
    done = await sent(env, phone)
    assert done["answer"]["result"] == "unknown"
    row, _, _ = await books(env, done["rec_id"])
    assert row is not None and not phone_order.sending
    assert (await status_of(phone, done["rec_id"]))["status"] == "unknown"     # rule 4


async def test_a_writer_that_fails_after_its_commit_is_unknown(env, phone, tradier, monkeypatch):
    real = phone_order.position_writer.create_position

    async def commits_then_fails(*a, **k):
        await real(*a, **k)
        raise RuntimeError("refresh failed")

    monkeypatch.setattr(phone_order.position_writer, "create_position", commits_then_fails)
    done = await sent(env, phone)
    assert done["answer"]["result"] == "unknown" and tradier.placed == []
    assert (await books(env, done["rec_id"]))[0] is not None


async def test_a_row_that_cannot_be_removed_is_unknown(env, phone, tradier, monkeypatch):
    from app.routers import portfolio as portfolio_routes

    async def cannot(rec_id, db):
        raise RuntimeError("locked")

    monkeypatch.setattr(portfolio_routes, "delete_position", cannot)
    await _rejected_by_broker(tradier)
    done = await sent(env, phone)
    assert done["answer"]["result"] == "unknown"
    assert (await books(env, done["rec_id"]))[0] is not None


# ── status (plan 3.7 rules 1-6) ──────────────────────────────────────────────

@pytest.mark.parametrize("where", ["before_the_row", "between_row_and_claim"])
async def test_status_is_sending_while_confirm_is_blocked(env, phone, tradier, monkeypatch, where):
    reached, release = asyncio.Event(), asyncio.Event()
    if where == "before_the_row":
        target, name = phone_order.position_writer, "create_position"
    else:
        target, name = broker_routes, "_submit"
    real = getattr(target, name)

    async def blocked(*a, **k):
        reached.set()
        await release.wait()
        return await real(*a, **k)

    monkeypatch.setattr(target, name, blocked)
    review = await reviewed(env, phone)
    rec_id = review["rec_id"]
    task = asyncio.create_task(confirm(phone, review))
    await asyncio.wait_for(reached.wait(), 10)
    try:
        assert phone_order.drafts.get(review["draft_id"]) is None, "rule 1, not rule 2"
        row, _, _ = await books(env, rec_id)
        assert (row is not None) == (where == "between_row_and_claim")
        assert (await status_of(phone, rec_id))["status"] == "sending"
        for action in ("reconcile", "cancel"):
            r = await post(phone, rec_id, action)
            assert (r.json()["status"], r.json()["books"]) == ("sending", "unchanged"), r.text
        assert tradier.canceled == [] and tradier.queried == []
    finally:
        release.set()
    r = await task
    assert r.json()["result"] == "sent", r.text
    assert (await status_of(phone, rec_id))["status"] == "working"


async def test_rule_2_an_unused_draft_is_sending(env, phone, tradier):
    review = await reviewed(env, phone)
    assert (await status_of(phone, review["rec_id"])) == {
        "rec_id": review["rec_id"], "status": "sending", "contract": None, "quantity": None,
        "order_type": None, "limit_price": None, "filled_quantity": None, "avg_fill_price": None,
    }


async def test_rule_3_asks_the_broker(env, phone, tradier):
    done = await sent(env, phone)
    tradier.order = {"status": "partially_filled", "quantity": 3.0, "exec_quantity": 2.0,
                     "avg_fill_price": 5.1}
    assert await status_of(phone, done["rec_id"]) == {
        "rec_id": done["rec_id"], "status": "partially_filled", "contract": CONTRACT, "quantity": 3,
        "order_type": "LMT", "limit_price": 5.25, "filled_quantity": 2, "avg_fill_price": 5.1,
    }
    assert tradier.queried == ["1001"]


@pytest.mark.parametrize("broker_status,shown", [
    ("open", "working"), ("pending", "working"), ("partially_filled", "partially_filled"),
    ("filled", "filled"), ("canceled", "canceled"), ("rejected", "rejected"), ("expired", "expired"),
    ("calculated", "unreadable"), ("held", "unreadable"), ("something_new", "unreadable"),
])
async def test_rule_3_status_words(env, phone, tradier, broker_status, shown):
    done = await sent(env, phone)
    tradier.order["status"] = broker_status
    assert (await status_of(phone, done["rec_id"]))["status"] == shown


async def test_the_status_read_changes_nothing(env, phone, tradier):
    done = await sent(env, phone)
    tradier.order = {"status": "canceled", "quantity": 3.0, "exec_quantity": 0.0, "avg_fill_price": 0.0}
    assert (await status_of(phone, done["rec_id"]))["status"] == "canceled"
    row, hold, daily = await books(env, done["rec_id"])
    assert row.qty == 3 and hold is not None and daily == "retained"


@pytest.mark.parametrize("state,order_id,shown", [
    ("proven-not-submitted", None, "not_sent"), ("proven-not-submitted", "1001", "not_sent"),
    ("preparing", None, "unknown"), ("dispatching", None, "unknown"), ("outcome-unknown", "1001", "unknown"),
    ("submitted", None, "unknown"), ("submitted", "None", "unknown"), ("filled", "", "unknown"),
])
async def test_rule_3_without_asking_the_broker(env, phone, tradier, state, order_id, shown):
    done = await sent(env, phone)
    async with env.factory() as db:
        await db.execute(update(BrokerAttempt).values(state=state, broker_order_id=order_id))
        await db.commit()
    assert (await status_of(phone, done["rec_id"]))["status"] == shown
    for action in ("reconcile", "cancel"):
        r = await post(phone, done["rec_id"], action)
        assert (r.status_code, r.json()["status"], r.json()["books"]) == (200, shown, "unchanged")
    assert tradier.queried == [] and tradier.canceled == []
    assert (await books(env, done["rec_id"]))[1] is not None


@pytest.mark.parametrize("error", [OrderQueryError("down"), ValueError("Unknown broker"), RuntimeError("x")])
async def test_rule_3_unreadable(env, phone, tradier, error):
    done = await sent(env, phone)
    tradier.query_error = error
    assert (await status_of(phone, done["rec_id"]))["status"] == "unreadable"


async def test_rules_4_5_and_6_without_an_attempt(env, phone, tradier):
    async with env.factory() as db:
        for rec_id, strike, prepared in (("REC-1700000000000-AAAA", 101, {"instrument": "x"}),
                                         ("REC-1700000000000-BBBB", 102, None)):
            db.add(PortfolioPositionModel(
                rec_id=rec_id, symbol="AAPL", contract=f"AAPL|{strike}|2027-01-15|C", direction="Bullish",
                entry_price=1.0, qty=2, entry_date=date.today().isoformat(), targets=[],
                prepared_order=prepared))
        await db.commit()
    four = await status_of(phone, "REC-1700000000000-AAAA")
    assert (four["status"], four["contract"], four["quantity"]) == ("unknown", "AAPL|101|2027-01-15|C", 2)
    assert (await status_of(phone, "REC-1700000000000-BBBB"))["status"] == "tracked"
    assert (await status_of(phone, "REC-1700000000000-CCCC"))["status"] == "not_sent"


@pytest.mark.parametrize("rec_id", ["x", "REC-1-ABCD", "REC-1700000000000-abcd", "REC-1700000000000-ABCDE"])
async def test_a_malformed_rec_id_is_404(env, phone, tradier, rec_id):
    assert (await phone.get(f"{BASE}/{rec_id}")).status_code == 404
    for action in ("cancel", "reconcile"):
        assert (await post(phone, rec_id, action)).status_code == 404
    assert tradier.canceled == []


# ── the list ─────────────────────────────────────────────────────────────────

async def test_the_list_holds_the_last_7_days_of_phone_orders_and_asks_no_broker(env, phone, tradier):
    done = await sent(env, phone)
    now = datetime.now(timezone.utc)
    async with env.factory() as db:
        base = (await db.execute(select(BrokerAttempt))).scalar_one()
        for attempt_id, age in (("phone-REC-1600000000000-OLD1", timedelta(days=8)),
                                ("pc-attempt", timedelta(hours=1))):
            db.add(BrokerAttempt(
                id=attempt_id, payload_canonical=base.payload_canonical,
                payload_fingerprint=base.payload_fingerprint, state="submitted", verification_version=1,
                created_at=now - age, updated_at=now - age))
        await db.commit()
    r = await phone.get(BASE)
    assert r.status_code == 200, r.text
    (order,) = r.json()["orders"]
    created = datetime.fromisoformat(order.pop("created_at"))
    assert created.tzinfo is not None and abs((created - now).total_seconds()) < 60
    month, day, year = date.fromisoformat(CONTRACT.split("|")[2]).strftime("%m %d %y").split()
    assert order == {"rec_id": done["rec_id"], "label": f"AAPL 190C {month}/{day}/{year}",
                     "quantity": 3, "order_type": "LMT", "limit_price": 5.25}
    assert tradier.queried == []


# ── reconcile ────────────────────────────────────────────────────────────────

def ended(tradier, status="canceled", filled=0.0, price=0.0):
    tradier.order = {"status": status, "quantity": 3.0, "exec_quantity": filled, "avg_fill_price": price}


async def reconcile(phone, rec_id) -> dict:
    r = await post(phone, rec_id, "reconcile")
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("status", ["canceled", "expired", "rejected"])
async def test_an_unfilled_ended_order_removes_row_hold_and_reservation(env, phone, tradier, status):
    done = await sent(env, phone)
    rec_id = done["rec_id"]
    assert any(e.rec_id == rec_id for e in await rows(env, AuditEventModel))
    ended(tradier, status)
    answer = await reconcile(phone, rec_id)
    assert answer == {
        "rec_id": rec_id, "status": status, "contract": CONTRACT, "quantity": 3, "order_type": "LMT",
        "limit_price": 5.25, "filled_quantity": 0, "avg_fill_price": None, "books": "removed",
        "message": answer["message"],
    }
    assert answer["message"]
    assert await books(env, rec_id) == (None, None, "released")
    assert await reserved_cents(env) == 0
    assert not any(e.rec_id == rec_id for e in await rows(env, AuditEventModel))


async def test_reconcile_twice_is_harmless(env, phone, tradier):
    done = await sent(env, phone)
    ended(tradier)
    await reconcile(phone, done["rec_id"])
    again = await reconcile(phone, done["rec_id"])
    assert again["books"] == "released"
    assert await reserved_cents(env) == 0


@pytest.mark.parametrize("filled", [2.0, 2])
async def test_a_partial_fill_shrinks_the_row_to_whole_numbers(env, phone, tradier, filled):
    done = await sent(env, phone)
    rec_id = done["rec_id"]
    await edit_row(env, rec_id, targets=[{"id": "tp1", "stockPrice": 198.0, "contractsToSell": 2},
                                         {"id": "tp2", "stockPrice": 206.0, "contractsToSell": 1}])
    before = await reserved_cents(env)
    ended(tradier, "canceled", filled, 5.11)
    answer = await reconcile(phone, rec_id)
    assert (answer["books"], answer["filled_quantity"], answer["avg_fill_price"]) == ("reduced", 2, 5.11)
    row, hold, daily = await books(env, rec_id)
    assert row.qty == 2 and type(row.qty) is int and row.entry_price == 5.11
    shares = [t["contractsToSell"] for t in row.targets]
    assert all(type(s) is int for s in shares) and sum(shares) <= 2
    assert hold is None and daily == "retained" and await reserved_cents(env) == before
    assert (await reconcile(phone, rec_id))["books"] == "released"
    assert (await books(env, rec_id))[0].qty == 2


@pytest.mark.parametrize("price", [0.0, -1.0])
async def test_a_partial_fill_without_a_price_keeps_the_entry(env, phone, tradier, price):
    done = await sent(env, phone)
    entry = (await books(env, done["rec_id"]))[0].entry_price
    ended(tradier, "expired", 1.0, price)
    assert (await reconcile(phone, done["rec_id"]))["books"] == "reduced"
    assert (await books(env, done["rec_id"]))[0].entry_price == entry


@pytest.mark.parametrize("status,filled", [
    ("canceled", 1.5), ("canceled", 0.5), ("open", 0.0), ("pending", 0.0), ("partially_filled", 2.0),
    ("filled", 3.0), ("canceled", 3.0), ("canceled", 4.0), ("canceled", -1.0), ("held", 0.0),
    ("canceled", float("nan")),
])
async def test_reconcile_changes_nothing_without_proof(env, phone, tradier, status, filled):
    done = await sent(env, phone)
    ended(tradier, status, filled, 5.0)
    answer = await reconcile(phone, done["rec_id"])
    assert answer["books"] == "unchanged", answer
    if status == "held" or not float(filled).is_integer():
        assert answer["status"] == "unreadable"
    row, hold, daily = await books(env, done["rec_id"])
    assert row.qty == 3 and hold is not None and daily == "retained"


async def test_reconcile_changes_nothing_when_the_broker_cannot_be_read(env, phone, tradier):
    done = await sent(env, phone)
    tradier.query_error = OrderQueryError("down")
    answer = await reconcile(phone, done["rec_id"])
    assert (answer["status"], answer["books"]) == ("unreadable", "unchanged")
    assert (await books(env, done["rec_id"]))[1] is not None


@pytest.mark.parametrize("filled", [0.0, 2.0])
@pytest.mark.parametrize("edit", [{"qty": 1}, {"qty": 5}])
async def test_a_row_edited_on_the_pc_is_left_alone(env, phone, tradier, filled, edit):
    done = await sent(env, phone)
    await edit_row(env, done["rec_id"], **edit)
    ended(tradier, "canceled", filled, 5.0)
    answer = await reconcile(phone, done["rec_id"])
    assert answer["books"] == "left_alone" and "PC" in answer["message"], answer
    row, hold, daily = await books(env, done["rec_id"])
    assert row.qty == edit["qty"] and hold is not None and daily == "retained"


async def test_a_row_no_longer_linked_to_the_order_is_left_alone(env, phone, tradier):
    done = await sent(env, phone)
    await edit_row(env, done["rec_id"], order_attempt_id=None)
    ended(tradier)
    assert (await reconcile(phone, done["rec_id"]))["books"] == "left_alone"
    assert (await books(env, done["rec_id"]))[1] is not None


@pytest.mark.parametrize("filled,daily_after", [(0.0, "released"), (2.0, "retained")])
async def test_a_row_deleted_on_the_pc_still_releases_the_hold(env, phone, tradier, filled, daily_after):
    done = await sent(env, phone)
    await delete_row(env, done["rec_id"])
    ended(tradier, "canceled", filled, 5.0)
    assert (await reconcile(phone, done["rec_id"]))["books"] == "released"
    assert await books(env, done["rec_id"]) == (None, None, daily_after)


async def test_a_failed_daily_release_is_repaired_by_the_next_run(env, phone, tradier, monkeypatch):
    done = await sent(env, phone)
    ended(tradier)

    async def down(*a, **k):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(daily_risk, "resolve", down)
    r = await post(phone, done["rec_id"], "reconcile")
    assert (r.status_code, r.json()["code"]) == (503, "release_failed"), r.text
    assert await books(env, done["rec_id"]) == (None, None, "retained"), "row and hold committed"
    monkeypatch.setattr(daily_risk, "resolve", env.ledger.resolve)
    assert (await reconcile(phone, done["rec_id"]))["books"] == "released"
    assert await books(env, done["rec_id"]) == (None, None, "released")
    assert await reserved_cents(env) == 0


async def test_a_missing_daily_reservation_is_ignored(env, phone, tradier):
    done = await sent(env, phone)
    async with env.factory() as db:
        await db.delete(await db.get(DailyRiskAttempt, f"phone-{done['rec_id']}"))
        await db.commit()
    ended(tradier)
    assert (await reconcile(phone, done["rec_id"]))["books"] == "removed"


# ── cancel ───────────────────────────────────────────────────────────────────

async def test_cancel_asks_the_broker_then_applies_the_books(env, phone, tradier):
    done = await sent(env, phone)
    tradier.after_cancel = {"status": "canceled"}
    r = await post(phone, done["rec_id"], "cancel")
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["books"]) == ("canceled", "removed")
    assert tradier.canceled == ["1001"] and await books(env, done["rec_id"]) == (None, None, "released")


@pytest.mark.parametrize("after", ["open", "pending", "partially_filled", "unreadable"])
async def test_a_cancel_not_yet_done_changes_nothing(env, phone, tradier, after):
    done = await sent(env, phone)
    if after == "unreadable":
        tradier.query_error = OrderQueryError("down")
    else:
        tradier.order["status"] = after
    r = await post(phone, done["rec_id"], "cancel")
    assert (r.json()["status"], r.json()["books"]) == ("cancel_requested", "unchanged"), r.text
    row, hold, _ = await books(env, done["rec_id"])
    assert row.qty == 3 and hold is not None


async def test_a_refused_cancel_says_so(env, phone, tradier):
    done = await sent(env, phone)
    tradier.cancel_error = OrderQueryError("HTTP 400")
    r = await post(phone, done["rec_id"], "cancel")
    assert (r.status_code, r.json()["code"]) == (502, "cancel_failed"), r.text
    assert (await books(env, done["rec_id"]))[1] is not None


async def test_cancelling_a_filled_order_touches_nothing(env, phone, tradier):
    done = await sent(env, phone)
    tradier.cancel_error = OrderQueryError("HTTP 400")
    ended(tradier, "filled", 3.0, 5.2)
    r = await post(phone, done["rec_id"], "cancel")
    assert (r.status_code, r.json()["status"], r.json()["books"]) == (200, "filled", "unchanged"), r.text
    row, hold, daily = await books(env, done["rec_id"])
    assert row.qty == 3 and hold is not None and daily == "retained"


async def test_cancelling_a_tracked_position_calls_no_broker(env, phone, tradier):
    done = await sent(env, phone, action="track")
    r = await post(phone, done["rec_id"], "cancel")
    assert (r.json()["status"], r.json()["books"]) == ("tracked", "unchanged")
    assert tradier.canceled == [] and (await books(env, done["rec_id"]))[0] is not None
