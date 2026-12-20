"""MOBILE-ORDER-BLOCK-REASONS T2 (#976): the read-only order check,
GET /api/phone-orders/checks/{origin}/{id}/{symbol}.

The verdict comes only from the unchanged `run_gates`: the card's own contract,
then (unless the refusal comes before the contract is read) each listed
alternative until one passes. Same real router, passkey session, SQLite file and
faked live readers as test_phone_orders.py; no network and no broker.
"""
from __future__ import annotations

import copy
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.models.audit_event import AuditEventModel
from app.services import auto_trader, mobile_auth, phone_order
from tests.test_phone_orders import (  # noqa: F401  (fixtures used by name)
    BASE, CONTRACT, EXPIRY, _client, _login, _mobile_env, add_row, config, env, make_card, make_result,
    market, method, phone, preview, store_job, table_counts,
)

ALT0 = f"AAPL|195|{EXPIRY}|C"
LATER = "Size, daily budget and duplicate positions are checked on review."


def check_path(ref: dict) -> str:
    return f"{BASE}/checks/{ref['origin']}/{ref['id']}/{ref['symbol']}"


async def check(client, ref) -> dict:
    r = await client.get(check_path(ref))
    assert r.status_code == 200, r.text
    return r.json()


def codes(data: dict) -> list:
    return [x["code"] for x in data["reasons"]]


def tried(data: dict) -> list:
    return [(x["index"], x["code"]) for x in data["alternatives_tried"]]


def per_contract_quotes(monkeypatch, env, quotes: dict):
    """A live option quote per contract name; a name not listed has none."""
    async def contract_quote(client, contract_id):
        return copy.deepcopy(quotes.get(contract_id))

    monkeypatch.setattr(phone_order, "fetch_contract_quote_async", contract_quote)


def live_quote() -> dict:
    return {"price": 3.2, "quoteLive": True, "quoteState": "live", "spread": 0.1,
            "delta": 0.33, "theta": -0.04, "expiry": EXPIRY}


def put_card(**over) -> dict:
    card = make_card(**over)
    card["contractDetails"]["right"] = "P"
    return card


# ── the answer's shape ───────────────────────────────────────────────────────

async def test_a_bullish_caution_card_that_passes_every_gate_is_ready(env, phone):
    ref = await store_job(env, make_card(finalStatus="CAUTION"))
    data = await check(phone, ref)
    assert data["state"] == "ready"
    assert data["reasons"] == [] and data["alternatives_tried"] == []
    assert data["orderable_alternative"] is None and data["needs_ok"] is False
    assert data["warnings"] == []
    assert data["contract"] == CONTRACT
    assert data["later"] == LATER
    checked = datetime.fromisoformat(data["checked_at"])
    assert checked.tzinfo is not None and abs(datetime.now(timezone.utc) - checked) < timedelta(minutes=1)
    assert set(data) == {"state", "reasons", "alternatives_tried", "orderable_alternative", "needs_ok",
                         "warnings", "contract", "checked_at", "later"}


async def test_kenneths_bearish_caution_card_from_a_bear_run_is_blocked_as_bearish(env, phone):
    result = make_result(make_card(direction="Bearish", finalStatus="CAUTION"))
    result["request_context"]["direction"] = "Bearish"
    data = await check(phone, await store_job(env, result=result))
    assert data["state"] == "blocked"
    assert data["reasons"] == [{
        "code": "bearish",
        "message": "Bearish setups are not validated yet, so no opening order is placed for them.",
        "fix": "Nothing to do on the phone: only bullish setups can be ordered.",
    }]
    assert data["alternatives_tried"] == [] and data["orderable_alternative"] is None
    assert data["warnings"] == [] and data["needs_ok"] is False


# ── one known answer per reason ──────────────────────────────────────────────

async def _reason_case(env, monkeypatch, code):
    """A stored card that hits exactly `code` for every contract it lists."""
    if code == "card_not_found":
        return {"origin": "phone", "id": "f" * 32, "symbol": "AAPL"}
    if code == "stale_run":
        return await store_job(env, finished_at=datetime.now(timezone.utc) - timedelta(days=3))
    if code == "bearish":
        return await store_job(env, make_card(direction="Bearish"))
    if code == "spread_card":
        return await store_job(env, make_card(spreadType="bear_call"))
    if code == "put_contract":
        return await store_job(env, put_card(alternatives=[]))
    if code == "no_contract":
        card = make_card(alternatives=[])
        card["contractDetails"]["strike"] = None
        return await store_job(env, card)
    if code == "earnings_red":
        return await store_job(env, make_card(earningsDays=10))
    if code == "earnings_unverifiable":
        return await store_job(env, result=make_result(make_card(), event_window=None))
    if code == "no_live_quote":
        env.market.stock = None
        return await store_job(env)
    if code == "no_stop":
        env.market.stock = 181.0                       # below the stored structural stop of 182
        return await store_job(env)
    if code == "reject_unconfirmed":
        return await store_job(env, make_card(finalStatus="REJECT"))
    if code == "daily_count":
        await add_row(env, 5, price=0.5)
        return await store_job(env)
    raise AssertionError(code)


@pytest.mark.parametrize("code,state", [
    ("card_not_found", "blocked"), ("stale_run", "blocked"), ("bearish", "blocked"),
    ("spread_card", "blocked"), ("put_contract", "blocked"), ("no_contract", "blocked"),
    ("earnings_red", "blocked"), ("earnings_unverifiable", "blocked"), ("no_live_quote", "blocked"),
    ("no_stop", "blocked"), ("reject_unconfirmed", "confirm"), ("daily_count", "blocked"),
])
async def test_each_reason_has_the_gates_message_and_the_tables_fix(env, phone, monkeypatch, code, state):
    ref = await _reason_case(env, monkeypatch, code)
    async with env.factory() as db:
        with pytest.raises(phone_order.PhoneOrderRefused) as gate:
            await phone_order.run_gates(db, ref, "auto", confirm_reject=False)
    data = await check(phone, ref)
    assert data["state"] == state
    assert data["reasons"][0] == {
        "code": code, "message": gate.value.message, "fix": phone_order.ORDER_REASON_FIX[code]}
    assert data["orderable_alternative"] is None
    if state == "confirm":
        assert data["reasons"] == data["reasons"][:1] and data["needs_ok"] is True
        assert data["contract"] == CONTRACT
    else:
        assert data["needs_ok"] is False and data["warnings"] == []


async def test_a_card_that_is_not_found_still_answers_200_with_words(env, phone):
    data = await check(phone, {"origin": "schedule", "id": "x", "symbol": "AAPL"})
    assert data["state"] == "blocked" and codes(data) == ["card_not_found"]
    assert data["contract"] is None and data["alternatives_tried"] == []


async def test_reject_card_at_the_daily_limit_is_blocked_by_the_limit_and_lists_reject(env, phone):
    await add_row(env, 5, price=0.5)
    data = await check(phone, await store_job(env, make_card(finalStatus="REJECT")))
    assert data["state"] == "blocked"
    assert codes(data) == ["daily_count", "reject_unconfirmed"]
    assert data["reasons"][0]["message"] == "The limit of 5 new positions a day is reached."
    assert tried(data) == [(0, "daily_count"), (1, "no_contract")]


# ── alternatives ─────────────────────────────────────────────────────────────

async def test_own_contract_without_a_quote_offers_the_alternative_that_has_one(env, phone, monkeypatch):
    per_contract_quotes(monkeypatch, env, {ALT0: live_quote()})
    ref = await store_job(env)
    data = await check(phone, ref)
    assert data["state"] == "contract"
    assert codes(data) == ["no_live_quote"]
    assert data["orderable_alternative"] == 0 and data["needs_ok"] is False
    assert data["alternatives_tried"] == []
    assert data["contract"] == CONTRACT
    # What the check promised, the order path keeps: alternative 0 calculates and previews.
    r = await method(phone, ref, contract=0)
    assert r.status_code == 200, r.text
    r = await preview(phone, ref, contract=0)
    assert r.status_code == 200, r.text


async def test_an_unreadable_stock_price_blocks_every_contract(env, phone):
    env.market.stock = None
    data = await check(phone, await store_job(env))
    assert data["state"] == "blocked" and codes(data) == ["no_live_quote"]
    assert tried(data) == [(0, "no_live_quote"), (1, "no_contract")]
    assert all(x["message"] for x in data["alternatives_tried"])


async def test_a_stored_structural_stop_above_the_price_blocks_every_contract(env, phone):
    env.market.stock = 181.0
    data = await check(phone, await store_job(env))
    assert data["state"] == "blocked" and codes(data) == ["no_stop"]
    assert tried(data) == [(0, "no_stop"), (1, "no_contract")]


def card_without_alternatives(variant: str) -> dict:
    card = make_card()
    if variant == "missing":
        del card["alternatives"]
    else:
        card["alternatives"] = None
    return card


@pytest.mark.parametrize("variant", ["missing", "none"])
async def test_a_card_without_an_alternatives_list_gets_its_real_reason(env, phone, monkeypatch, variant):
    per_contract_quotes(monkeypatch, env, {})
    ref = await store_job(env, card_without_alternatives(variant))
    async with env.factory() as db:
        with pytest.raises(phone_order.PhoneOrderRefused) as gate:
            await phone_order.run_gates(db, ref, "auto", confirm_reject=False)
    data = await check(phone, ref)
    assert data["state"] == "blocked"
    assert codes(data) == ["no_live_quote"]
    assert data["reasons"][0]["message"] == gate.value.message
    assert data["alternatives_tried"] == []
    assert data["orderable_alternative"] is None
    assert data["contract"] == CONTRACT


async def test_without_a_structural_stop_an_alternatives_flat_stop_can_pass(env, phone):
    card = make_card()
    card["exit"]["finalStop"] = None
    card["exit"]["invalidation"] = 195.0               # the card's own stop, above the 190 price
    data = await check(phone, await store_job(env, card))
    assert data["state"] == "contract" and codes(data) == ["no_stop"]
    assert data["orderable_alternative"] == 0


async def test_own_put_with_red_scan_earnings_is_blocked_by_earnings_on_the_alternatives(env, phone):
    data = await check(phone, await store_job(env, put_card(earningsDays=10)))
    assert data["state"] == "blocked" and codes(data) == ["put_contract"]
    assert tried(data) == [(0, "earnings_red"), (1, "no_contract")]


async def test_own_put_without_an_earnings_window_is_blocked_as_unverifiable(env, phone):
    data = await check(phone, await store_job(env, result=make_result(put_card(), event_window=None)))
    assert data["state"] == "blocked" and codes(data) == ["put_contract"]
    assert tried(data) == [(0, "earnings_unverifiable"), (1, "no_contract")]


async def test_own_put_at_the_daily_limit_is_blocked_by_the_limit_on_the_alternatives(env, phone):
    await add_row(env, 5, price=0.5)
    data = await check(phone, await store_job(env, put_card()))
    assert data["state"] == "blocked" and codes(data) == ["put_contract"]
    assert tried(data) == [(0, "daily_count"), (1, "no_contract")]


async def test_own_put_with_a_good_call_alternative_offers_it(env, phone):
    data = await check(phone, await store_job(env, put_card()))
    assert data["state"] == "contract" and codes(data) == ["put_contract"]
    assert data["orderable_alternative"] == 0 and data["contract"] is None


@pytest.mark.parametrize("case", ["bearish", "stale", "spread"])
async def test_a_card_wide_refusal_tries_no_alternative(env, phone, monkeypatch, case):
    reads = []

    async def counted_quote(client, contract_id):
        reads.append(contract_id)
        return None

    def counted_earnings(symbol):
        reads.append(symbol)
        return date.today() + timedelta(days=200)

    monkeypatch.setattr(phone_order, "fetch_contract_quote_async", counted_quote)
    monkeypatch.setattr(auto_trader, "_fetch_earnings_date", counted_earnings)
    if case == "stale":
        ref = await store_job(env, finished_at=datetime.now(timezone.utc) - timedelta(days=3))
    else:
        ref = await store_job(env, make_card(**({"direction": "Bearish"} if case == "bearish"
                                                else {"spreadType": "bear_call"})))
    data = await check(phone, ref)
    assert data["state"] == "blocked" and len(data["reasons"]) == 1
    assert data["alternatives_tried"] == []
    assert reads == []


async def test_a_reject_card_whose_only_passing_contract_is_an_alternative_needs_the_ok(env, phone, monkeypatch):
    per_contract_quotes(monkeypatch, env, {ALT0: live_quote()})
    data = await check(phone, await store_job(env, make_card(finalStatus="REJECT")))
    assert data["state"] == "contract" and codes(data) == ["no_live_quote"]
    assert data["orderable_alternative"] == 0 and data["needs_ok"] is True


# ── warnings ─────────────────────────────────────────────────────────────────

async def test_hold_through_and_unknown_earnings_are_warnings_of_a_passing_check(env, phone, monkeypatch):
    window = {"reject_days": 21, "caution_days": 45, "veto_days": 21, "hold_caution_days": 120}
    data = await check(phone, await store_job(env, result=make_result(make_card(earningsDays=60), event_window=window)))
    assert data["state"] == "ready" and data["warnings"] == ["You will hold through earnings"]

    def broken(symbol):
        raise RuntimeError("down")

    monkeypatch.setattr(auto_trader, "_fetch_earnings_date", broken)
    data = await check(phone, await store_job(env, result=make_result(
        make_card(earningsDays=None, earningsUnknown=True))))
    assert data["state"] == "ready" and data["warnings"] == ["The next earnings date is unknown"]


# ── it writes nothing ────────────────────────────────────────────────────────

async def test_a_check_of_every_state_writes_nothing_and_calls_no_broker(env, phone, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("the check must not reach this")

    monkeypatch.setattr(phone_order, "_broker_adapter", forbidden)
    monkeypatch.setattr(mobile_auth, "begin_step_up", forbidden)
    monkeypatch.setattr(phone_order, "log_approval", forbidden)

    async def audit_rows():
        async with env.factory() as db:
            return (await db.execute(select(func.count()).select_from(AuditEventModel))).scalar_one()

    before = (await table_counts(env), await audit_rows())
    seen = set()
    seen.add((await check(phone, await store_job(env)))["state"])
    seen.add((await check(phone, await store_job(env, make_card(finalStatus="REJECT"))))["state"])
    seen.add((await check(phone, await store_job(env, put_card())))["state"])
    seen.add((await check(phone, await store_job(env, make_card(direction="Bearish"))))["state"])
    assert seen == {"ready", "confirm", "contract", "blocked"}
    assert (await table_counts(env), await audit_rows()) == before
    assert len(phone_order.drafts._items) == 0 and len(phone_order.method_results._items) == 0
    assert not phone_order.sending


# ── the route ────────────────────────────────────────────────────────────────

async def test_the_check_needs_a_session(env):
    ref = await store_job(env)
    async with _client(env) as client:
        r = await client.get(check_path(ref))
        assert r.status_code == 401, r.text
        await _login(env, client)
        r = await client.get(check_path(ref))          # a GET needs no Origin header
        assert r.status_code == 200, r.text


@pytest.mark.parametrize("path", [
    "checks/stocks/abc/AAPL", f"checks/phone/{'a' * 65}/AAPL", f"checks/phone/abc/{'A' * 16}",
])
async def test_a_malformed_check_path_is_422(env, phone, path):
    r = await phone.get(f"{BASE}/{path}")
    assert r.status_code == 422, r.text


async def test_a_bad_rec_id_still_answers_not_found(env, phone):
    for bad in ("checks", "REC-1"):
        r = await phone.get(f"{BASE}/{bad}")
        assert r.status_code == 404 and r.json()["code"] == "not_found", r.text


def test_fix_lines_fit_a_blocked_card():
    """A blocked answer has already tried every listed contract, and red earnings has no override."""
    from app.services.phone_order import ORDER_REASON_FIX
    assert "cannot be overridden" in ORDER_REASON_FIX["earnings_red"]
    for code in ("put_contract", "no_contract"):
        assert "from the card" not in ORDER_REASON_FIX[code]
        assert "new scan" in ORDER_REASON_FIX[code]
