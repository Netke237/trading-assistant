"""MOBILE-ORDER-BLOCK-REASONS T4 (#978): the "Order: ..." line on result-list cards.

`order_hint` on each candidate of the three result lists (the PC's manual run, a
phone job, a scheduled run), worked out from the STORED scan only, with the same
gate functions the order uses (`select_contract` for the own contract,
`scan_earnings`, the stored REJECT status). It never says "ready". Only a result
that passes the order path's trust rule for its origin gets a hint.

Fast: pure calls plus a small router app on a SQLite file. Every live reader the
gates use is replaced by a fake that fails the test if it is called.
"""
from __future__ import annotations

import copy
import json
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database import get_db
from app.models.scan_job import ScanJobBase
from app.models.scheduled_scan_run import ScheduledScanRunBase, ScheduledScanRunModel
from app.services import auto_trader, manual_run_view, phone_order
from app.services import scan_job_store as store
from app.services import scheduled_run_view as view
from app.services.scan_schedule_store import scan_schedule_store
from tests.test_phone_orders import make_card, make_result

OPEN = {"state": "open_card", "code": None, "text": "open the card for the live check"}
NOT_PHONE = {"state": "not_phone", "code": None, "text": "not from the phone"}
CONFIRM = {"state": "confirm", "code": "reject_unconfirmed", "text": "needs your OK: rated REJECT"}
STALE = {"state": "blocked", "code": "stale_run",
         "text": "blocked: This scan is from an earlier trading day. Run a new scan."}
BEARISH = {"state": "blocked", "code": "bearish",
           "text": "blocked: Bearish setups are not validated yet, so no opening order is placed for them."}
SPREAD = {"state": "blocked", "code": "spread_card",
          "text": "blocked: Only a single call option can be ordered from the phone."}
RED = {"state": "blocked", "code": "earnings_red",
       "text": "blocked: Earnings in 10d, inside the 21d reject window. No order or tracking."}
UNVERIFIABLE = {"state": "blocked", "code": "earnings_unverifiable",
                "text": "blocked: This scan stored no earnings window, so earnings risk cannot be "
                        "checked. Run a new scan."}
PUT = {"state": "open_card", "code": "put_contract",
       "text": "own contract: Puts cannot be ordered from the phone; open the card to check the other contracts"}
NO_CONTRACT = {"state": "open_card", "code": "no_contract",
               "text": "own contract: This card has no usable option contract; "
                       "open the card to check the other contracts"}


def _fresh() -> datetime:
    return datetime.now(timezone.utc)


def _stale() -> datetime:
    return _fresh() - timedelta(days=3)


def put_card(**over) -> dict:
    card = make_card(**over)
    card["contractDetails"]["right"] = "P"
    return card


def no_contract_card(**over) -> dict:
    card = make_card(**over)
    card["contractDetails"]["strike"] = None
    return card


@pytest.fixture(autouse=True)
def no_live_reads(monkeypatch):
    """Building a list must never read live data: every reader fails the test."""
    def boom(*_a, **_k):
        raise AssertionError("a live read was made while building a result list")

    async def aboom(*_a, **_k):
        boom()

    monkeypatch.setattr(phone_order, "_live", aboom)
    monkeypatch.setattr(phone_order, "_fresh_earnings_days", aboom)
    monkeypatch.setattr(phone_order, "_earnings", aboom)
    monkeypatch.setattr(phone_order, "fetch_contract_quote_async", aboom)
    monkeypatch.setattr(phone_order, "fetch_price_async", aboom)
    monkeypatch.setattr(auto_trader, "_fetch_earnings_date", boom)


def hint(card=None, result=None, *, finished_at=None, mode="options"):
    result = result or make_result(card or make_card())
    stored = result["candidates"][0]
    return phone_order.order_hint(result, stored, mode, origin="phone", run_id="a" * 32,
                                  finished_at=(finished_at or _fresh()).isoformat())


# ── the hint for one stored card ─────────────────────────────────────────────

@pytest.mark.parametrize("name, build, expected", [
    ("bullish CAUTION", lambda: hint(make_card(finalStatus="CAUTION")), OPEN),
    ("bullish PASS", lambda: hint(make_card(finalStatus="PASS")), OPEN),
    ("stale run", lambda: hint(make_card(), finished_at=_stale()), STALE),
    ("Bearish", lambda: hint(make_card(direction="Bearish", finalStatus="CAUTION")), BEARISH),
    ("spread", lambda: hint(make_card(spreadType="bear_call")), SPREAD),
    ("scan earnings red", lambda: hint(make_card(earningsDays=10)), RED),
    ("no earnings window", lambda: hint(result=make_result(make_card(), event_window=None)), UNVERIFIABLE),
    ("REJECT", lambda: hint(make_card(finalStatus="REJECT")), CONFIRM),
    ("own put", lambda: hint(put_card()), PUT),
    ("own contract unusable", lambda: hint(no_contract_card()), NO_CONTRACT),
    # a select_contract refusal still lets the earnings and stale checks block
    ("own put, earnings red", lambda: hint(put_card(earningsDays=10)), RED),
    ("own put, no window", lambda: hint(result=make_result(put_card(), event_window=None)), UNVERIFIABLE),
    ("stale put", lambda: hint(put_card(), finished_at=_stale()), STALE),
    # card-wide blocks and own-contract refusals beat the REJECT OK
    ("stale REJECT", lambda: hint(make_card(finalStatus="REJECT"), finished_at=_stale()), STALE),
    ("REJECT, earnings red", lambda: hint(make_card(finalStatus="REJECT", earningsDays=10)), RED),
    ("REJECT put", lambda: hint(put_card(finalStatus="REJECT")), PUT),
    ("stock card", lambda: hint(mode="stocks"), NOT_PHONE),
])
def test_known_stored_cards_give_the_expected_hint(name, build, expected):
    assert build() == expected


def test_the_hint_never_says_ready():
    cards = [make_card(finalStatus=s) for s in ("PASS", "CAUTION", "REJECT")]
    for card in cards + [put_card(), no_contract_card()]:
        got = hint(card)
        assert got["state"] in view.ORDER_HINT_STATES and got["state"] != "ready"
        assert "ready" not in got["text"].lower()


def test_blocked_hints_use_the_gate_message_for_the_card_wide_codes():
    """The blocked text is the gate's own message, as the order check reports it."""
    for card, finished, code in ((make_card(direction="Bearish"), _fresh(), "bearish"),
                                 (make_card(spreadType="bear_call"), _fresh(), "spread_card"),
                                 (make_card(), _stale(), "stale_run")):
        loaded = phone_order.LoadedCard(
            ref={"origin": "phone", "id": "a" * 32, "symbol": "AAPL"}, card=card, finished_at=finished,
            event_window=None, request_context=None, rr_overrides={}, entry_overrides={})
        with pytest.raises(phone_order.PhoneOrderRefused) as refused:
            phone_order.select_contract(loaded, "auto")
        got = hint(card, finished_at=finished)
        assert got == {"state": "blocked", "code": code, "text": f"blocked: {refused.value.message}"}


def test_every_hint_code_is_a_gate_code_with_a_fix_line():
    assert view.ORDER_HINT_CODES <= set(phone_order.ORDER_REASON_FIX)
    assert view.ORDER_HINT_STATES == {"blocked", "confirm", "open_card", "not_phone"}


def test_a_card_with_an_unusable_symbol_or_mode_gets_no_hint():
    result = make_result(make_card())
    bad = {**result["candidates"][0], "symbol": "aapl"}
    assert phone_order.order_hint(result, bad, "options", origin="phone", run_id="a" * 32,
                                  finished_at=_fresh().isoformat()) is None
    assert phone_order.order_hint(result, result["candidates"][0], "crypto", origin="phone",
                                  run_id="a" * 32, finished_at=_fresh().isoformat()) is None


# ── the sanitiser ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw, kept", [
    (OPEN, True), (STALE, True), (CONFIRM, True), (NOT_PHONE, True), (PUT, True),
    ({**OPEN, "state": "ready"}, False),
    ({**STALE, "code": "made_up"}, False),
    ({**STALE, "code": "daily_count"}, False),            # live-only code: never from stored data
    ({**OPEN, "text": 7}, False),
    ({**OPEN, "text": None}, False),
    ({"state": "open_card", "code": None}, False),
    ("open_card", False),
    (None, False),
])
def test_the_sanitiser_keeps_only_a_known_hint(raw, kept):
    card = view.compact_candidate(make_card(), "options")
    out = view._sanitise_card({**card, "order_hint": copy.deepcopy(raw)})
    assert out["order_hint"] == (raw if kept else None)


def test_the_sanitiser_without_a_hint_gives_null():
    assert view._sanitise_card(view.compact_candidate(make_card(), "options"))["order_hint"] is None


# ── the PC's manual run ──────────────────────────────────────────────────────

def _manual_summary(result, *, finished_at=None, mode="options"):
    return {"id": result.get("scan_id"), "mode": mode,
            "finished_at": (finished_at or _fresh()).isoformat()}


def test_manual_list_carries_the_hint_of_each_card():
    result = make_result(make_card())
    result["candidates"] = [make_card(), make_card(symbol="MSFT", direction="Bearish"),
                            make_card(symbol="NVDA", finalStatus="REJECT")]
    d = manual_run_view.manual_detail(_manual_summary(result), result)
    assert [c["order_hint"] for c in d["candidates"]] == [OPEN, BEARISH, CONFIRM]


def test_manual_stale_run_is_blocked_on_every_card():
    result = make_result(make_card())
    result["candidates"] = [make_card(), make_card(symbol="MSFT", finalStatus="REJECT")]
    d = manual_run_view.manual_detail(_manual_summary(result, finished_at=_stale()), result)
    assert [c["order_hint"] for c in d["candidates"]] == [STALE, STALE]


def test_manual_stocks_list_is_not_from_the_phone():
    result = {"candidates": [{"symbol": "MSFT", "stock_status": "PASS"}], "fields_unavailable": []}
    d = manual_run_view.manual_detail({"id": "REC-20261218-ABCDEF12", "mode": "stocks",
                                       "finished_at": _fresh().isoformat()}, result)
    assert d["candidates"][0]["order_hint"] == NOT_PHONE


def test_manual_run_with_an_id_the_order_path_refuses_gets_no_hint():
    result = make_result(make_card(), scan_id=None)
    d = manual_run_view.manual_detail(_manual_summary(result), result)
    assert d["candidates"][0]["order_hint"] is None


# ── a scheduled run ──────────────────────────────────────────────────────────

def _entry(mode="options"):
    return dict(id="sched-hint", label="Morning bulls", mode=mode, profile_id="p1",
                profile_name="My profile", resolved_request={"direction": "Bullish", "horizon": "Swing"},
                pattern="fixed_time", enabled=False, days_of_week=[0], fire_time="09:00")


def _run(result, *, fired_at=None, mode="options", status="success"):
    return ScheduledScanRunModel(id=str(uuid.uuid4()), schedule_entry_id="sched-hint", mode=mode,
                                 fired_at=fired_at or _fresh(), status=status, error=None,
                                 result_json=json.dumps(result))


def test_scheduled_list_carries_the_hint_of_each_card():
    result = make_result(make_card())
    result["candidates"] = [make_card(), put_card(symbol="MSFT"),
                            make_card(symbol="NVDA", earningsDays=10)]
    d = view.run_detail(_run(result), _entry())
    assert [c["order_hint"] for c in d["candidates"]] == [OPEN, PUT, RED]


def test_scheduled_stale_run_is_blocked_on_every_card():
    result = make_result(make_card())
    result["candidates"] = [make_card(), make_card(symbol="MSFT", direction="Bearish")]
    d = view.run_detail(_run(result, fired_at=_stale()), _entry())
    assert [c["order_hint"] for c in d["candidates"]] == [STALE, STALE]


def test_scheduled_stocks_run_is_not_from_the_phone():
    result = {"candidates": [{"symbol": "MSFT", "stock_status": "PASS"}], "fields_unavailable": []}
    d = view.run_detail(_run(result, mode="stocks"), _entry("stocks"))
    assert d["candidates"][0]["order_hint"] == NOT_PHONE


def test_untrusted_scheduled_run_lists_no_card_and_no_hint():
    result = make_result(make_card(), schema_version=2)
    assert view.run_detail(_run(result), _entry())["candidates"] == []


# ── a phone job (the router applies the trust rule for the hint) ─────────────

@pytest.fixture
async def env(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'hints.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(ScanJobBase.metadata.create_all)
        await conn.run_sync(ScheduledScanRunBase.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    api = FastAPI()
    from app.routers.scan_jobs import router
    api.include_router(router)

    async def _db():
        async with factory() as s:
            yield s

    api.dependency_overrides[get_db] = _db
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://t")

    class Env:
        pass
    e = Env()
    e.factory, e.client = factory, client
    yield e
    await client.aclose()
    scan_schedule_store.delete("sched-hint")
    await engine.dispose()


async def _job(env, result, *, mode="options", finished_at=None, status="succeeded"):
    async with env.factory() as db:
        job = await store.create_job(db, entry_id=f"e{uuid.uuid4().hex}", profile_id="p",
                                     profile_name="n", mode=mode)
        await store.mark_running(db, job["id"])
        await store.finish_job(db, job["id"], status=status, result=result,
                               now=finished_at or _fresh())
    return job["id"]


async def _candidates(env, job_id):
    r = await env.client.get(f"/api/scan-jobs/{job_id}")
    assert r.status_code == 200, r.text
    return r.json()["candidates"]


async def test_phone_job_list_carries_the_hint_of_each_card(env):
    result = make_result(make_card())
    result["candidates"] = [make_card(), make_card(symbol="MSFT", direction="Bearish"),
                            make_card(symbol="NVDA", finalStatus="REJECT")]
    cards = await _candidates(env, await _job(env, result))
    assert [c["order_hint"] for c in cards] == [OPEN, BEARISH, CONFIRM]


async def test_phone_job_stale_run_is_blocked_on_every_card(env):
    result = make_result(make_card())
    result["candidates"] = [make_card(), make_card(symbol="MSFT")]
    cards = await _candidates(env, await _job(env, result, finished_at=_stale()))
    assert [c["order_hint"] for c in cards] == [STALE, STALE]


async def test_untrusted_phone_job_result_gets_no_hint(env):
    """The job list shows the cards (as before) but only a trusted result gets a hint."""
    unversioned = make_result(make_card())
    del unversioned["schema_version"]
    old = make_result(make_card(), schema_version=2)
    for result in (unversioned, old):
        cards = await _candidates(env, await _job(env, result))
        assert [c["symbol"] for c in cards] == ["AAPL"]
        assert cards[0]["order_hint"] is None


async def test_phone_job_stocks_result(env):
    trusted = {"candidates": [{"symbol": "MSFT", "stock_status": "PASS"}], "fields_unavailable": []}
    untrusted = {"candidates": [{"symbol": "MSFT", "stock_status": "PASS"}]}
    assert (await _candidates(env, await _job(env, trusted, mode="stocks")))[0]["order_hint"] == NOT_PHONE
    assert (await _candidates(env, await _job(env, untrusted, mode="stocks")))[0]["order_hint"] is None
