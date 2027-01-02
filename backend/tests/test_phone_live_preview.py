"""MOBILE-P4 T3a (#1182): the phone's live order PREVIEW (plan 3.4, 3.5, 3.6
last bullet, 3.7). Real router, real passkey, real position writer; the switch
file, the caps file and the credential store are stand-ins in tmp_path.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.models.broker_attempt import BrokerAttempt
from app.services import live_trading, phone_order
from app.services.broker_attempts import canonicalize_payload
from app.services.credential_store import credential_store
from tests.test_phone_orders import (  # noqa: F401  (fixtures are used by name)
    BASE, HEADERS, _client, _mobile_env, config, env, make_card, market, phone, preview,
    refused, store_job, table_counts,
)

pytestmark = pytest.mark.asyncio

NOTHING = [0, 0, 0, 0]


@pytest.fixture(autouse=True)
def live(tmp_path, monkeypatch):
    """Live on, credentials present, 1 order and 1% a day. Each test breaks one."""
    switch = tmp_path / "local_live_trading.yaml"
    caps = tmp_path / "phone_live.yaml"
    slot = {"token": "t", "account_id": "a"}
    monkeypatch.setattr(live_trading, "SWITCH_PATH", switch)
    monkeypatch.setattr(live_trading, "CAPS_PATH", caps)
    monkeypatch.setattr(credential_store, "load", lambda: None)
    monkeypatch.setattr(
        credential_store, "get", lambda key: slot if key == "tradier_live" else None)

    def on(enabled=True):
        switch.write_text(f"tradier_live:\n  enabled: {'true' if enabled else 'false'}\n")

    def set_caps(orders=1, pct=0.01):
        caps.write_text(f"max_daily_orders: {orders}\nmax_daily_notional_pct: {pct}\n")

    on()
    set_caps()
    return SimpleNamespace(switch=switch, caps=caps, slot=slot, on=on, set_caps=set_caps)


async def store_priced(env, limit=3.40) -> dict:
    card = make_card()
    card["entry"]["limit"] = limit
    return await store_job(env, card)


async def live_preview(client, ref, **over):
    body = {"account": "live", "confirm_live": True}
    body.update(over)
    return await preview(client, ref, **body)


async def add_live_attempt(env, n=1, *, quantity=2, limit="3.50", state="submitted"):
    canonical, fingerprint = canonicalize_payload({
        "kind": "option", "broker": "tradier_live", "symbol": "ZZ",
        "instrument": f"ZZ261218C{n:08d}", "action": "BUY", "effect": "OPEN",
        "quantity": quantity, "order_type": "LMT", "limit": limit, "tif": "DAY", "conid": None,
    })
    now = datetime.now(timezone.utc)
    async with env.factory() as db:
        db.add(BrokerAttempt(
            id=f"phone-REC-{n}", payload_canonical=canonical, payload_fingerprint=fingerprint,
            state=state, verification_version=0, created_at=now, updated_at=now))
        await db.commit()


# ── the review ──────────────────────────────────────────────────────────────

async def test_a_live_review_says_live_and_what_is_left_today(env, phone):
    r = await live_preview(phone, await store_priced(env))
    assert r.status_code == 200, r.text
    data = r.json()
    assert (data["account"], data["broker"]) == ("live", "Tradier LIVE")
    assert data["live_caps"] == {"orders_left": 1, "notional_left": 1000.0}
    assert "This is a real-money order." in data["warnings"]
    # $100,000 at 1% = $1,000 at $340 a contract; the paper limits alone allow 5.
    assert (data["quantity"], data["max_quantity"], data["max_loss"]) == (2, 2, 680.0)
    assert phone_order.drafts.get(data["draft_id"]).account == "live"


async def test_a_paper_review_differs_only_by_the_account(env, phone, live):
    live.on(False)
    r = await preview(phone, await store_priced(env))
    assert r.status_code == 200, r.text
    data = r.json()
    assert (data["account"], data["broker"]) == ("paper", "Tradier paper")
    assert "live_caps" not in data and "This is a real-money order." not in data["warnings"]
    assert (data["quantity"], data["max_quantity"]) == (5, 5)
    assert phone_order.drafts.get(data["draft_id"]).account == "paper"


async def test_track_only_cannot_be_live(env, phone):
    r = await live_preview(phone, await store_priced(env), action="track")
    assert r.status_code == 422, r.text
    assert "code" not in r.json()
    assert await table_counts(env) == NOTHING


@pytest.mark.parametrize("extra", [
    {"account": "LIVE"}, {"account": None}, {"confirm_live": "true"}, {"confirm_live": 1},
])
async def test_the_new_choices_are_strict(env, phone, extra):
    r = await preview(phone, await store_priced(env), **extra)
    assert r.status_code == 422, r.text


# ── the refusals ────────────────────────────────────────────────────────────

async def refuse_live(env, phone, code, **over):
    r = await live_preview(phone, await store_priced(env), **over)
    refused(r, code)
    assert not phone_order.drafts._items


async def test_live_off(env, phone, live):
    live.on(False)
    await refuse_live(env, phone, "live_off")


async def test_live_credentials(env, phone, live):
    live.slot["token"] = ""
    await refuse_live(env, phone, "live_credentials")


async def test_live_market(env, phone):
    await refuse_live(env, phone, "live_market", order_type="MKT")


@pytest.mark.parametrize("confirmed", [False, None])
async def test_live_unconfirmed(env, phone, confirmed):
    ref = await store_priced(env)
    over = {} if confirmed is None else {"confirm_live": confirmed}
    refused(await preview(phone, ref, account="live", **over), "live_unconfirmed")


async def test_live_config(env, phone, live):
    live.caps.unlink()
    await refuse_live(env, phone, "live_config")


@pytest.mark.parametrize("orders, used", [(1, 1), (0, 0)])
async def test_live_daily_count(env, phone, live, orders, used):
    live.set_caps(orders=orders)
    if used:
        await add_live_attempt(env, quantity=1, limit="0.10")
    await refuse_live(env, phone, "live_daily_count")


async def test_live_over_notional_after_700_used(env, phone, live):
    live.set_caps(orders=5)
    await add_live_attempt(env, quantity=2, limit="3.50")      # $700 of $1,000
    await refuse_live(env, phone, "live_over_notional")


async def test_the_quantity_is_limited_by_what_is_left(env, phone, live):
    live.set_caps(orders=5)
    await add_live_attempt(env, quantity=1, limit="3.20")      # $680 left = exactly 2
    ref = await store_priced(env)
    data = (await live_preview(phone, ref)).json()
    assert (data["max_quantity"], data["live_caps"]) == (2, {"orders_left": 4, "notional_left": 680.0})
    refused(await live_preview(phone, ref, quantity=3), "over_limit")
    assert (await live_preview(phone, ref, quantity=1)).json()["quantity"] == 1


async def test_a_smaller_paper_maximum_wins(env, phone):
    env.config["sizing"]["max_contracts_per_trade"] = 1
    data = (await live_preview(phone, await store_priced(env))).json()
    assert (data["quantity"], data["max_quantity"]) == (1, 1)


@pytest.mark.parametrize("breaks, code", [
    (("off", "credentials", "market", "unconfirmed", "config"), "live_off"),
    (("credentials", "market", "unconfirmed", "config"), "live_credentials"),
    (("market", "unconfirmed", "config"), "live_market"),
    (("unconfirmed", "config"), "live_unconfirmed"),
    (("config", "count"), "live_config"),
    (("count", "notional"), "live_daily_count"),
])
async def test_the_live_gates_answer_in_order(env, phone, live, breaks, code):
    over = {}
    if "off" in breaks:
        live.on(False)
    if "credentials" in breaks:
        live.slot["token"] = ""
    if "market" in breaks:
        over["order_type"] = "MKT"
    if "unconfirmed" in breaks:
        over["confirm_live"] = False
    if "notional" in breaks:
        live.set_caps(pct=0.001)
    if "count" in breaks:
        await add_live_attempt(env, quantity=1, limit="0.10")
    if "config" in breaks:
        live.caps.write_text("nonsense")
    await refuse_live(env, phone, code, **over)


async def test_the_existing_gates_answer_first(env, phone, live):
    live.on(False)
    ref = await store_priced(env)
    env.market.quote["quoteLive"] = False
    refused(await live_preview(phone, ref, pick={
        "result_id": (await phone.post(
            f"{BASE}/exit-methods", json={"ref": ref, "contract": "auto", "method": "ladder"},
            headers=HEADERS)).json()["result_id"],
        "method": "ladder", "row": 1, "stop_basis": "stock"}), "no_live_quote")


# ── confirm, until T3b ──────────────────────────────────────────────────────

async def test_confirming_a_live_draft_sends_and_saves_nothing(env, phone, monkeypatch):
    async def no_send(*args, **kwargs):
        raise AssertionError("a live draft reached the sender")

    monkeypatch.setattr(phone_order, "_send", no_send)
    review = (await live_preview(phone, await store_priced(env))).json()
    r = await phone.post(f"{BASE}/confirm", headers=HEADERS, json={
        "draft_id": review["draft_id"],
        "assertion": phone.authenticator.get(json.dumps(review["passkey"]))})
    assert r.status_code == 200, r.text
    answer = r.json()
    assert (answer["result"], answer["rec_id"], answer["order_id"]) == (
        "not_sent", review["rec_id"], None)
    assert "Nothing was saved or sent" in answer["reason"]
    assert await table_counts(env) == NOTHING
    assert not phone_order.sending and not phone_order.drafts.holds_rec(review["rec_id"])


# ── GET /api/phone-orders/live ──────────────────────────────────────────────

async def state(phone):
    r = await phone.get(f"{BASE}/live")
    assert r.status_code == 200, r.text
    return r.json()


async def test_the_live_state(env, phone, live):
    assert await state(phone) == {
        "enabled": True, "max_daily_orders": 1, "orders_left": 1, "notional_left": 1000.0}
    live.set_caps(orders=3)
    await add_live_attempt(env, quantity=1, limit="3.40")
    await add_live_attempt(env, 2, quantity=5, state="proven-not-submitted")
    assert await state(phone) == {
        "enabled": True, "max_daily_orders": 3, "orders_left": 2, "notional_left": 660.0}


async def test_the_live_state_never_goes_below_zero(env, phone, live):
    live.set_caps(orders=0, pct=0.001)
    await add_live_attempt(env, quantity=2, limit="3.50")
    live.on(False)
    assert await state(phone) == {
        "enabled": False, "max_daily_orders": 0, "orders_left": 0, "notional_left": 0.0}


async def test_the_live_state_with_unusable_caps(env, phone, live):
    live.caps.unlink()
    assert await state(phone) == {
        "enabled": True, "max_daily_orders": None, "orders_left": None, "notional_left": None}


async def test_the_live_state_calls_no_broker(env, phone, monkeypatch):
    def no_broker():
        raise AssertionError("a broker was built")

    monkeypatch.setattr(phone_order.broker_router, "build_live_tradier_adapter", no_broker)
    assert (await state(phone))["enabled"] is True


async def test_the_live_state_needs_a_session(env):
    async with _client(env) as client:
        r = await client.get(f"{BASE}/live")
    assert r.status_code == 401, r.text
