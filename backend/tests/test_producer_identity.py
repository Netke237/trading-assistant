"""#936 producer: the ORIGINAL Options candidate is checked before coercion, and
a refused contract is unavailable in every persisted copy (plan
docs/search-profiles/redesign/P01-936-producer-plan.md).

Synthetic only: fake chain, fake candles, temp SQLite, no network, no broker, no
notifications. The producer is the real `_execute_scan_core`; the three copies
are written by the real report lifecycle, job runner and scheduled runner.
`validate_contract` is pinned to one card, so the chain order decides which row
is the primary and which are runner-ups.
"""
from __future__ import annotations

import asyncio
import copy
import json
from contextlib import ExitStack
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.database as dbmod
from app.data import option_identity
from app.database import get_db
from app.models.scan_job import ScanJobBase
from app.models.scan_report import ScanReportBase
from app.models.scan_session import ScanSession
from app.models.scheduled_scan_run import ScheduledScanRunBase
from app.routers import scan as scan_module
from app.schemas import ScanResult
from app.scoring.contract_validator import ContractScoreBreakdown, ContractScoreCard
from app.scoring.spread_builder import SpreadLeg, build_bear_call
from app.services import phone_order, scan_reports
from app.services import scan_job_runner as runner
from app.services import scan_job_store as store
from app.services import scan_report_lifecycle as lifecycle
from app.services import scan_schedule_scheduler as sss
from app.services.audit import new_rec_id
from app.services.scan_schedule_store import scan_schedule_store
from tests.conftest import _TestSession
from tests.test_alternatives import _MOCK_CANDLES, _passing_card

EXP = (date.today() + timedelta(days=178)).isoformat()
EXP_2 = (date.today() + timedelta(days=206)).isoformat()
ENTRY_ID = "producer-identity"
LABEL = f"UPS|110.125|{EXP}|C"
SENTINEL_EXPIRY = "2027-06-18Z-LEAK"
SENTINEL_ID = "UPS|SENTINEL-ID-LEAK"


def row(symbol, strike, expiry=EXP, right="C", *, delta=0.55, bid=4.4, ask=4.6, iv_rank=50):
    return {"id": f"{symbol}|{strike}|{expiry}|{right}", "symbol": symbol, "strike": strike,
            "expiry": expiry, "right": right, "price": round((bid + ask) / 2, 2), "bid": bid,
            "ask": ask, "spread": 0.2, "delta": delta, "theta": -0.05, "ivRank": iv_rank,
            "dte": 178, "volume": 800, "open_interest": 2000}


def ups_chain(symbol="UPS"):
    return [row(symbol, 110.125), row(symbol, 115, delta=0.45), row(symbol, 120, EXP_2, delta=0.35)]


def brk_chains():
    """(puts, calls): a 22.5 P primary, a 25/30 bear_call and a bear_put alternative."""
    puts = [row("BRK.B", 22.5, right="P", delta=-0.50, bid=1.8, ask=2.0, iv_rank=70),
            row("BRK.B", 17.5, right="P", delta=-0.30, bid=0.8, ask=1.0, iv_rank=70)]
    calls = [row("BRK.B", 25, delta=0.30, bid=2.0, ask=2.2, iv_rank=70),
             row("BRK.B", 30, delta=0.15, bid=0.6, ask=0.8, iv_rank=70)]
    return puts, calls


def produce(client, chains, *, direction="Bullish", price=107.0, extra=()):
    """The real POST /api/scan. Returns (typed core result, desktop JSON)."""
    captured = []
    real_core = scan_module._execute_scan_core

    async def spy(*args, **kwargs):
        captured.append(await real_core(*args, **kwargs))
        return captured[-1]

    async def chain(_client, symbol, expiry=None, option_type="C", **_kw):
        rows = chains[symbol]
        if direction == "Bearish":
            rows = rows[0] if option_type == "P" else rows[1]
        return copy.deepcopy(rows)

    contract_card = ContractScoreCard(
        contract_id="X", symbol="X", strike=1.0, expiry=EXP, is_call=True, score=70, status="PASS",
        breakdown=ContractScoreBreakdown(60, 60, 60, 60, 60, 60))
    with ExitStack() as stack:
        for p in (
            patch("app.routers.scan._execute_scan_core", spy),
            patch("app.routers.scan.fetch_price_async", AsyncMock(return_value=price)),
            patch("app.routers.scan.fetch_candles_async", AsyncMock(return_value=_MOCK_CANDLES)),
            patch("app.routers.scan.fetch_option_chain_async", chain),
            patch("app.routers.scan.fetch_company_name_async", AsyncMock(return_value="Synthetic")),
            patch("app.routers.scan.fetch_fundamentals_calendar", AsyncMock(return_value=None)),
            patch("app.routers.scan.fetch_calendar_dates_async", AsyncMock(return_value=(None, None))),
            patch("app.routers.scan.score_stock", return_value=_passing_card(direction)),
            patch("app.routers.scan.validate_contract", return_value=contract_card),
            patch("app.routers.scan.fetch_quotes", return_value={}),
            patch("app.services.historical_store.get_bars", AsyncMock(return_value=[])),
            patch("app.data.confidence_cache.get_cached",
                  return_value={"confidence": 70, "sample_size": 40}),
            patch("app.data.confidence_cache.set_cached", AsyncMock()),
            patch("app.routers.scan._HESTON_PRICING_ENABLED", False),
            *extra,
        ):
            stack.enter_context(p)
        r = client.post("/api/scan", json={"universe": list(chains), "direction": direction,
                                           "horizon": "Swing", "overrides": {}})
    assert r.status_code == 200, r.text
    assert sorted(c.symbol for c in captured[0].candidates) == sorted(chains), r.json()["rejected"]
    return captured[0], r.json()


def broken_primary(**change):
    chain = ups_chain()
    chain[0].update(change)
    return {"UPS": chain}


def broken_runner_up(index=1, **change):
    chain = ups_chain()
    chain[index + 1].update(change)
    return {"UPS": chain}


def card_of(result, symbol="UPS"):
    return next(c for c in result.candidates if c.symbol == symbol)


def alt_refusals(card):
    return [a.summary for a in card.contractIdentity.alternatives]


# ── 1. unit checks on the originals ──────────────────────────────────────────

def check(**change):
    original = row("UPS", 110.125)
    for key, value in change.items():
        if value is ...:
            del original[key]
        else:
            original[key] = value
    return option_identity.check_chain_row(original, symbol="UPS", right="C").reason


@pytest.mark.parametrize("change", [{}, {"symbol": ...}, {"id": ...}],
                         ids=["coherent", "no-symbol", "no-id"])
def test_a_coherent_row_passes(change):
    assert check(**change) is None


@pytest.mark.parametrize("change, reason", [
    ({"strike": 110.0004}, "malformed"), ({"strike": "110"}, "malformed"),
    ({"strike": True}, "malformed"), ({"strike": 0}, "malformed"), ({"strike": -1}, "malformed"),
    ({"strike": float("nan")}, "malformed"), ({"strike": ...}, "missing"),
    ({"expiry": ...}, "missing"), ({"expiry": "TBD"}, "malformed"),
    ({"expiry": "2027-6-18"}, "malformed"), ({"expiry": "2027-02-30"}, "malformed"),
    ({"right": ...}, "missing"), ({"right": "call"}, "malformed"), ({"right": "P"}, "conflict"),
    ({"symbol": "MSFT"}, "conflict"),
    ({"id": f"UPS|111|{EXP}|C"}, "conflict"), ({"id": f"UPS|110.125|{EXP_2}|C"}, "conflict"),
    ({"id": f"UPS|110.125|{EXP}|P"}, "conflict"), ({"id": 7}, "malformed"),
], ids=repr)
def test_a_defective_row_gives_its_reason(change, reason):
    assert check(**change) == reason


def test_a_non_dict_row_is_malformed():
    assert option_identity.check_chain_row(["UPS"], symbol="UPS", right="C").reason == "malformed"


@pytest.mark.parametrize("change, reason", [
    ({}, None), ({"qty": True}, "malformed"), ({"qty": 1.0}, "malformed"), ({"qty": 0}, "malformed"),
    ({"qty": "1"}, "malformed"), ({"action": "buy"}, "malformed"), ({"right": "P"}, "conflict"),
    ({"strike": 110.0004}, "malformed"), ({"expiry": "TBD"}, "malformed"),
], ids=repr)
def test_spread_leg_checks(change, reason):
    leg = SpreadLeg(**{"right": "C", "strike": 115, "expiry": EXP, "action": "SELL", "qty": 1,
                       "bid": 1.0, "ask": 1.2, **change})
    assert option_identity.check_spread_leg(leg, right="C").reason == reason


# ── 2. the producer ──────────────────────────────────────────────────────────

def test_a_coherent_run_is_checked_and_the_desktop_output_carries_the_status(client):
    result, desktop = produce(client, {"UPS": ups_chain()})
    assert result.identity_checked is True
    card = card_of(result)
    assert card.contractIdentity.primary is None and card.contractIdentity.legs == []
    assert alt_refusals(card) == [None, None]

    shown = desktop["candidates"][0]
    assert shown["contract"] == LABEL
    assert [(a["strike"], a["expiry"], a["right"]) for a in shown["alternatives"]] == [
        (115, EXP, "C"), (120, EXP_2, "C")]
    # The route adds only the report link to what the producer returned.
    link = {k: desktop[k] for k in ("report_run_id", "report_generation", "report_persistence")}
    assert desktop == {**result.model_dump(mode="json"), **link}
    assert desktop["identity_checked"] is True
    assert shown["contractIdentity"] == {"primary": None, "legs": [], "primaryParts": [], "alternatives": [
        {"summary": None, "legs": [], "summaryParts": []}, {"summary": None, "legs": [], "summaryParts": []}]}

    async def stored():
        async with _TestSession() as db:
            return (await db.execute(select(ScanSession).where(ScanSession.id == "current"))
                    ).scalar_one().last_result_json

    saved = json.loads(asyncio.run(stored()))
    assert saved["identity_checked"] is True
    assert saved["candidates"][0]["contractIdentity"] == shown["contractIdentity"]


def test_a_primary_with_the_wrong_right_is_refused_and_the_desktop_card_keeps_today(client):
    result, desktop = produce(client, broken_primary(right="P"))
    card = card_of(result)
    assert card.contractIdentity.primary == "conflict"
    assert alt_refusals(card) == [None, None]
    shown = desktop["candidates"][0]
    assert (shown["contract"], shown["contractDetails"]["right"]) == (LABEL, "C")


def test_a_primary_strike_that_only_rounds_to_a_valid_one_is_malformed(client):
    result, desktop = produce(client, broken_primary(strike=110.0004, id=f"UPS|110|{EXP}|C"))
    assert card_of(result).contractIdentity.primary == "malformed"
    assert desktop["candidates"][0]["contractDetails"]["strike"] == 110


@pytest.mark.parametrize("change, reason", [
    ({"right": "P"}, "conflict"), ({"strike": 115.0004}, "malformed"),
    ({"id": "UPS|999|2027-01-15|C"}, "conflict"), ({"expiry": "TBD"}, "malformed"),
], ids=repr)
def test_a_defective_runner_up_is_refused_at_its_own_position(client, change, reason):
    result, _ = produce(client, broken_runner_up(**change))
    card = card_of(result)
    assert card.contractIdentity.primary is None
    assert alt_refusals(card) == [None, reason]


def test_a_skipped_runner_up_does_not_shift_the_later_verdicts(client):
    chain = ups_chain()
    del chain[1]["price"]                    # the existing skip rule drops it
    chain[2]["right"] = "P"
    result, _ = produce(client, {"UPS": chain})
    card = card_of(result)
    assert [a.strike for a in card.alternatives] == [120]
    assert alt_refusals(card) == ["conflict"]
    stored = lifecycle.persisted_result(result, mode="options")["candidates"][0]
    assert stored["contract"] == LABEL
    assert stored["alternatives"][0]["expiry_unavailable"] is True


def first_leg_qty_true(*args, **kwargs):
    spread = build_bear_call(*args, **kwargs)
    spread.legs[0].qty = True
    return spread


def test_a_defective_spread_leg_is_refused_without_touching_its_neighbours(client):
    result, _ = produce(client, {"BRK.B": brk_chains()}, direction="Bearish", price=23.0,
                        extra=(patch("app.routers.scan.build_bear_call", first_leg_qty_true),))
    card = card_of(result, "BRK.B")
    assert card.spreadType == "bear_call"
    assert [a.spreadType for a in card.alternatives] == [None, "bear_put"]
    verdict = card.contractIdentity
    assert verdict.primary is None and verdict.legs == ["malformed", None]
    assert [(a.summary, a.legs) for a in verdict.alternatives] == [(None, []), (None, [None, None])]

    stored = lifecycle.persisted_result(result, mode="options")["candidates"][0]
    assert stored["contract"] == f"BRK.B|22.5|{EXP}|P"
    bad, good = stored["legs"]
    assert (bad["expiry"], bad["qty_unavailable"], bad["strike_unavailable"]) == ("", True, True)
    assert (good["expiry"], good["strike"]) == (EXP, 30)
    assert "strike_unavailable" not in good
    assert [leg["expiry"] for leg in stored["alternatives"][1]["legs"]] == [EXP, EXP]


@pytest.mark.parametrize("right", ["C", "P"])
def test_an_unknown_spread_type_refuses_every_leg(right):
    legs = [SpreadLeg(right=right, strike=strike, expiry=EXP, action=action, qty=1, bid=1.0, ask=1.2)
            for strike, action in ((25, "SELL"), (30, "BUY"))]
    spread = SimpleNamespace(spread_type="iron_condor", legs=legs)
    assert scan_module._leg_identity(spread)[0] == ("conflict", "conflict")


def test_a_runner_up_without_an_expiry_is_refused_at_its_own_position(client):
    chain = ups_chain()
    del chain[1]["expiry"]
    result, _ = produce(client, {"UPS": chain})
    card = card_of(result)
    assert card.contractIdentity.primary is None
    assert alt_refusals(card) == ["missing", None]
    stored = lifecycle.persisted_result(result, mode="options")["candidates"][0]
    assert stored["contract"] == LABEL and stored["contractDetails"]["expiry"] == EXP
    bad, good = stored["alternatives"]
    assert (bad["strike_unavailable"], bad["expiry_unavailable"], bad["right_unavailable"]) == (
        True, True, True)
    assert bad["expiry"] == ""
    assert (good["strike"], good["expiry"]) == (120, EXP_2) and "expiry_unavailable" not in good


# ── 3, 4, 7, 8. the three copies and the phone ───────────────────────────────

@pytest.fixture
async def env(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'producer.db').as_posix()}")
    async with engine.begin() as conn:
        for meta in (ScanJobBase.metadata, ScheduledScanRunBase.metadata, ScanReportBase.metadata):
            await conn.run_sync(meta.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(dbmod, "AsyncSessionLocal", factory)
    monkeypatch.setattr(lifecycle, "AsyncSessionLocal", factory)
    monkeypatch.setattr(sss, "_SCHEDULED_SCAN_SEMAPHORE", asyncio.Semaphore(1))
    for module, name in ((runner, "_notify"), (sss, "_notify_scan_schedule_success"),
                         (sss, "_notify_scan_schedule_error"), (sss, "_push_scheduled_run")):
        monkeypatch.setattr(module, name, AsyncMock())
    entry = dict(id=ENTRY_ID, label="Synthetic", mode="options", profile_id="p1",
                 profile_name="My profile", enabled=True, pattern="fixed_time", days_of_week=[0],
                 fire_time="09:00", profile_synced_at="2026-01-01T00:00:00Z",
                 resolved_request={"universe": ["UPS"], "direction": "Bullish", "horizon": "Swing",
                                   "overrides": {}})
    monkeypatch.setattr(scan_schedule_store, "get",
                        lambda entry_id: copy.deepcopy(entry) if entry_id == ENTRY_ID else None)
    from app.routers import scan_jobs, scan_reports as report_routes
    api = FastAPI()
    api.include_router(scan_jobs.router)
    api.include_router(report_routes.router)

    async def _db():
        async with factory() as s:
            yield s

    api.dependency_overrides[get_db] = _db
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://t")
    yield SimpleNamespace(factory=factory, client=client)
    await client.aclose()
    await engine.dispose()


async def persist(env, monkeypatch, result, origin):
    """One producer result through the job runner ("phone") or the scheduled
    runner ("schedule"), with its saved report. A newer report prunes the older
    one, so each origin is read before the next is written."""
    async def core(req, db, previous_result=None):
        return result

    monkeypatch.setattr(scan_module, "_execute_scan_core", core)
    if origin == "phone":
        rid = (await runner.start(ENTRY_ID))["id"]
        await runner._tasks[rid]
    else:
        await sss._run_scheduled_entry(ENTRY_ID)
    async with env.factory() as db:
        if origin == "phone":
            job = await store.get_job(db, rid, include_result=True)
            assert job["status"] == "succeeded", job
            stored, url = job["result"], f"/api/scan-jobs/{rid}"
        else:
            rid, scheduled_json = (await db.execute(text(
                "SELECT id, result_json FROM scheduled_scan_runs WHERE status = 'success'"))).one()
            stored, url = json.loads(scheduled_json), f"/api/scan-jobs/scheduled/{rid}"
        report_id = stored["report_run_id"]
        envelope = json.loads(await scan_reports.get_envelope_json(db, report_id))
    return SimpleNamespace(id=rid, url=url, report_id=report_id, stored=stored,
                           report=envelope["result"])


async def all_copies(env, monkeypatch, result):
    copies = {}
    for origin in ("phone", "schedule"):
        saved = await persist(env, monkeypatch, result, origin)
        copies[origin], copies[origin + "_report"] = saved.stored, saved.report
    return copies


def identity_view(copy_):
    """What one stored copy says about every identity, scores and ids aside."""
    keys = ("contract", "contract_unavailable", "contractDetails_unavailable", "strike",
            "strike_unavailable", "expiry", "expiry_unavailable", "right", "right_unavailable")

    def pick(record):
        return {k: record[k] for k in keys if k in record}

    return [(pick(c), pick(c["contractDetails"]), [pick(a) for a in c["alternatives"]])
            for c in copy_["candidates"]]


async def test_a_refused_primary_is_unavailable_in_all_three_copies(client, env, monkeypatch):
    result, _ = await asyncio.to_thread(produce, client, broken_primary(right="P"))
    copies = await all_copies(env, monkeypatch, result)
    for name, copy_ in copies.items():
        card = copy_["candidates"][0]
        assert (card["contract"], card["contract_unavailable"]) == ("", True), name
        details = card["contractDetails"]
        assert card["contractDetails_unavailable"] is True
        assert (details["expiry"], details["expiry_unavailable"], details["right_unavailable"],
                details["strike"], details["strike_unavailable"]) == ("", True, True, 110.125, True)
        for path in ("contract", "contractDetails.expiry"):
            assert f"result.candidates[0].{path}" in copy_["fields_unavailable"], name
        assert [(a["strike"], a["expiry"]) for a in card["alternatives"]] == [(115, EXP), (120, EXP_2)]
    views = [identity_view(c) for c in copies.values()]
    assert all(v == views[0] for v in views)


async def test_a_refused_alternative_keeps_its_position_in_all_three_copies(client, env, monkeypatch):
    result, _ = await asyncio.to_thread(produce, client, broken_runner_up(right="P"))
    copies = await all_copies(env, monkeypatch, result)
    for name, copy_ in copies.items():
        card = copy_["candidates"][0]
        assert (card["contract"], card["contractDetails"]["strike"],
                card["contractDetails"]["expiry"]) == (LABEL, 110.125, EXP), name
        good, bad = card["alternatives"]
        assert (good["strike"], good["expiry"]) == (115, EXP) and "expiry_unavailable" not in good
        assert (bad["expiry"], bad["expiry_unavailable"], bad["strike_unavailable"],
                bad["right_unavailable"], bad["score"]) == ("", True, True, True, 70)
        assert "result.candidates[0].alternatives[1].expiry" in copy_["fields_unavailable"], name
    views = [identity_view(c) for c in copies.values()]
    assert all(v == views[0] for v in views)


async def rows_snapshot(env):
    async with env.factory() as db:
        return [[tuple(r) for r in (await db.execute(text(sql))).all()] for sql in (
            "SELECT id, result_json FROM scan_jobs ORDER BY id",
            "SELECT id, result_json FROM scheduled_scan_runs ORDER BY id",
            "SELECT id, envelope_json FROM scan_reports ORDER BY id")]


async def choose(env, origin, rid, choice):
    try:
        async with env.factory() as db:
            loaded = await phone_order.load_card(db, {"origin": origin, "id": rid, "symbol": "UPS"})
        return phone_order.select_contract(loaded, choice).option_symbol
    except phone_order.PhoneOrderRefused as exc:
        return exc.code


async def test_the_phone_refuses_a_refused_primary_without_writing(client, env, monkeypatch):
    result, _ = await asyncio.to_thread(produce, client, broken_primary(right="P"))
    for origin in ("phone", "schedule"):
        saved = await persist(env, monkeypatch, result, origin)
        before = await rows_snapshot(env)
        shown = (await env.client.get(saved.url + "/card/UPS")).json()["card"]
        assert shown["contract"] is None and shown["contractDetails"]["expiry"] is None
        hint = (await env.client.get(saved.url)).json()["candidates"][0]["order_hint"]
        assert hint["code"] == "no_contract", hint
        assert await choose(env, origin, saved.id, "auto") == "no_contract"
        assert await rows_snapshot(env) == before


async def test_the_phone_refuses_only_the_refused_alternative(client, env, monkeypatch):
    result, _ = await asyncio.to_thread(produce, client, broken_runner_up(right="P"))
    for origin in ("phone", "schedule"):
        saved = await persist(env, monkeypatch, result, origin)
        before = await rows_snapshot(env)
        assert (await env.client.get(saved.url + "/card/UPS")).status_code == 200
        assert await choose(env, origin, saved.id, 1) == "no_contract"
        assert await choose(env, origin, saved.id, 0) == f"UPS|115|{EXP}|C"
        assert await choose(env, origin, saved.id, "auto") == LABEL
        assert await rows_snapshot(env) == before


async def test_rejected_text_never_leaves_the_producer(client, env, monkeypatch, caplog):
    caplog.set_level("DEBUG")
    chain = ups_chain()
    chain[0]["id"] = SENTINEL_ID
    chain[2]["expiry"] = SENTINEL_EXPIRY
    result, _ = await asyncio.to_thread(produce, client, {"UPS": chain})
    produced = len(caplog.records)
    assert produced, "the producer run must be among the checked log records"
    seen = []
    for origin in ("phone", "schedule"):
        saved = await persist(env, monkeypatch, result, origin)
        seen.append(json.dumps(await rows_snapshot(env)))
        async with env.factory() as db:
            seen.append(json.dumps(await scan_reports.get_run(db, saved.report_id), default=str))
        for url in (f"/api/scan-reports/runs/{saved.report_id}", saved.url, saved.url + "/card/UPS"):
            response = await env.client.get(url)
            assert response.status_code == 200, url
            seen.append(response.text)
    # The SQLite driver's DEBUG echo of the desktop session INSERT is left out of
    # the producer run only: that row keeps the producer's values by design.
    records = [r for i, r in enumerate(caplog.records) if i >= produced or r.name != "aiosqlite"]
    seen.append("\n".join(caplog.handler.format(r) for r in records))
    for blob in seen:
        assert "LEAK" not in blob


# ── 5, 6. fail closed, and everything unchecked stays as before ──────────────

def test_a_checked_result_with_a_missing_or_short_verdict_fails_closed(client):
    result, _ = produce(client, {s: ups_chain(s) for s in ("UPS", "MSFT", "AAPL")})
    card_of(result, "UPS").contractIdentity = None
    short = card_of(result, "MSFT")
    short.alternatives.append(short.alternatives[0].model_copy())
    stored = {c["symbol"]: c for c in lifecycle.persisted_result(result, mode="options")["candidates"]}
    for symbol in ("UPS", "MSFT"):
        card = stored[symbol]
        assert card["contract"] == "" and card["contractDetails"]["expiry"] == "", symbol
        assert [a["expiry"] for a in card["alternatives"]] == [""] * len(card["alternatives"])
    assert stored["AAPL"]["contract"] == f"AAPL|110.125|{EXP}|C"
    assert [a["expiry"] for a in stored["AAPL"]["alternatives"]] == [EXP, EXP_2]


def assert_every_identity_unavailable(card):
    assert card["contract"] == "" and card["contract_unavailable"] is True
    assert card["contractDetails_unavailable"] is True
    for leg in card["legs"] or []:
        assert all(leg[k + "_unavailable"] is True
                   for k in ("strike", "expiry", "right", "qty", "action"))
    for alt in card["alternatives"]:
        assert all(alt[k + "_unavailable"] is True for k in ("strike", "expiry", "right"))
        for leg in alt["legs"] or []:
            assert all(leg[k + "_unavailable"] is True
                       for k in ("strike", "expiry", "right", "qty", "action"))


@pytest.mark.parametrize("wrong", ["ok", {"primary": None}], ids=["string", "dict"])
def test_a_verdict_of_the_wrong_type_fails_closed(client, wrong):
    result, _ = produce(client, {"BRK.B": brk_chains()}, direction="Bearish", price=23.0)
    card_of(result, "BRK.B").contractIdentity = wrong
    stored = lifecycle.persisted_result(result, mode="options")["candidates"][0]
    assert stored["legs"] and stored["alternatives"][1]["legs"]
    assert_every_identity_unavailable(stored)


def test_an_alternative_verdict_of_the_wrong_type_fails_closed(client):
    result, _ = produce(client, {"BRK.B": brk_chains()}, direction="Bearish", price=23.0)
    card = card_of(result, "BRK.B")
    verdict = card.contractIdentity
    card.contractIdentity = verdict.model_copy(
        update={"alternatives": [{"summary": None, "legs": []}, verdict.alternatives[1]]})
    stored = lifecycle.persisted_result(result, mode="options")["candidates"][0]
    assert_every_identity_unavailable(stored)


def test_an_unchecked_result_is_persisted_as_before(client):
    result, _ = produce(client, broken_primary(right="P"))
    unchecked = ScanResult.model_validate(result.model_dump(mode="json"))
    unchecked.identity_checked = False
    for c in unchecked.candidates:
        c.contractIdentity = None
    stored = lifecycle.persisted_result(unchecked, mode="options")
    card = stored["candidates"][0]
    assert card["contract"] == LABEL and card["contractDetails"]["expiry"] == EXP
    assert not [p for p in stored["fields_unavailable"] if p.endswith((".contract", ".expiry"))]
    assert (lifecycle.persisted_result(result, mode="stocks")
            == lifecycle.persisted_result(unchecked, mode="stocks"))


# ── 0. the real scan id survives the saved copies ────────────────────────────

def saved_ids(scan_id):
    result = ScanResult(scan_id=scan_id, previous_run_id=scan_id, timestamp="2026-12-22T00:00:00Z",
                        candidates=[], rejected=[])
    stored = lifecycle.persisted_result(result, mode="options")
    return stored["scan_id"], stored["previous_run_id"]


def test_a_real_scan_id_survives_the_saved_copy():
    scan_id = new_rec_id()
    assert saved_ids(scan_id) == (scan_id, scan_id)
    assert saved_ids("20261221-5ca1ab1e") == ("20261221-5ca1ab1e", "20261221-5ca1ab1e")


@pytest.mark.parametrize("bad", [
    "rec-20261222-8BD7BD27", "REC-20261222-8bd7bd27", "REC-20261222-8BD7BD27;x",
    "REC-20261222-8BD7BD27\n", "x REC-20261222-8BD7BD27", "REC-2026122-8BD7BD27",
    "REC-20261222-8BD7BD271", "REC-20261222-8BD7BD2", "REC-\u0662\u0660261222-8BD7BD27",
    "REC-20261222-8BD7BD2G",
], ids=ascii)
def test_anything_but_the_exact_scan_id_shape_is_still_blanked(bad):
    assert saved_ids(bad) == ("", "")


def test_the_report_run_id_rule_is_unchanged():
    result = ScanResult(scan_id=new_rec_id(), report_run_id=new_rec_id(),
                        timestamp="2026-12-22T00:00:00Z", candidates=[], rejected=[])
    assert lifecycle.persisted_result(result, mode="options")["report_run_id"] == ""


async def test_a_coherent_real_run_is_linked_and_orderable(client, env, monkeypatch):
    result, _ = await asyncio.to_thread(produce, client, {"UPS": ups_chain()})
    for origin in ("phone", "schedule"):
        saved = await persist(env, monkeypatch, result, origin)
        assert saved.stored["scan_id"] == result.scan_id
        shown = (await env.client.get(saved.url + "/card/UPS")).json()["card"]
        assert shown["contract"] == LABEL
        assert await choose(env, origin, saved.id, "auto") == LABEL
        assert await choose(env, origin, saved.id, 0) == f"UPS|115|{EXP}|C"


async def test_a_row_already_saved_with_a_blank_scan_id_stays_refused(client, env, monkeypatch):
    result, _ = await asyncio.to_thread(produce, client, {"UPS": ups_chain()})
    saved = await persist(env, monkeypatch, result, "phone")
    old = {**saved.stored, "scan_id": "", "scan_id_unavailable": True}
    async with env.factory() as db:
        await db.execute(text("UPDATE scan_jobs SET result_json = :r WHERE id = :i"),
                         {"r": json.dumps(old), "i": saved.id})
        await db.commit()
    assert await choose(env, "phone", saved.id, "auto") == "no_contract"
    assert await choose(env, "phone", saved.id, 0) == "no_contract"


# ── #936 phone slice: the parts a scan-caught conflict is about ──────────────

def parts_of(**change):
    original = row("UPS", 110.125)
    original.update(change)
    return option_identity.check_chain_row(original, symbol="UPS", right="C")


@pytest.mark.parametrize("change, parts", [
    ({}, ()), ({"right": "P"}, ("right",)), ({"symbol": "MSFT"}, ("symbol",)),
    ({"symbol": "MSFT", "right": "P"}, ("symbol", "right")),
    ({"id": f"UPS|111|{EXP}|C"}, ("strike",)), ({"id": f"UPS|110.125|{EXP_2}|C"}, ("expiry",)),
    ({"id": f"IBM|110.125|{EXP}|P"}, ("symbol", "right")),
    ({"id": "UPS|110.125|C"}, ()), ({"right": "P", "id": 7}, ("right",)),
    ({"strike": "110"}, ()), ({"expiry": None}, ()),
], ids=repr)
def test_a_chain_row_conflict_names_its_parts(change, parts):
    assert parts_of(**change).parts == parts


def test_a_spread_leg_conflict_names_call_put():
    leg = SpreadLeg(right="P", strike=115, expiry=EXP, action="SELL", qty=1, bid=1.0, ask=1.2)
    assert option_identity.check_spread_leg(leg, right="C").parts == ("right",)


def wrong_right_leg(*args, **kwargs):
    spread = build_bear_call(*args, **kwargs)
    spread.legs[0].right = "P"
    return spread


@pytest.mark.parametrize("change, parts", [
    ({"right": "P"}, ["right"]), ({"id": f"UPS|110.125|{EXP_2}|C"}, ["expiry"]),
    ({"id": "UPS|110.125|C"}, []),
], ids=repr)
def test_the_producer_keeps_the_primary_parts(client, change, parts):
    result, desktop = produce(client, broken_primary(**change))
    identity = card_of(result).contractIdentity
    assert (identity.primary, identity.primaryParts) == ("conflict", parts)
    assert desktop["candidates"][0]["contractIdentity"]["primaryParts"] == parts
    assert [a.summaryParts for a in identity.alternatives] == [[], []]


def test_the_producer_keeps_a_spread_legs_part(client):
    result, _ = produce(client, {"BRK.B": brk_chains()}, direction="Bearish", price=23.0,
                        extra=(patch("app.routers.scan.build_bear_call", wrong_right_leg),))
    identity = card_of(result, "BRK.B").contractIdentity
    assert identity.legs == ["conflict", None] and identity.primaryParts == ["right"]


def test_an_identity_block_saved_without_parts_still_validates():
    from app.schemas import ContractIdentity
    old = ContractIdentity.model_validate({"primary": "conflict", "legs": [],
                                           "alternatives": [{"summary": None, "legs": []}]})
    assert old.primaryParts == [] and old.alternatives[0].summaryParts == []


async def test_saved_copies_carry_the_parts_and_the_phone_says_them(client, env, monkeypatch):
    chain = ups_chain()
    chain[0]["right"] = "P"
    chain[2]["id"] = f"UPS|120|{EXP}|C"                  # its expiry is EXP_2
    result, _ = await asyncio.to_thread(produce, client, {"UPS": chain})
    tail = ("did not match its other saved details, so it cannot be quoted, tracked or ordered. "
            "Run a new scan.")
    for origin in ("phone", "schedule"):
        saved = await persist(env, monkeypatch, result, origin)
        for copy_ in (saved.stored, saved.report):
            card = copy_["candidates"][0]
            assert card["contractIdentityParts"] == ["right"]
            assert [a.get("identityParts") for a in card["alternatives"]] == [None, ["expiry"]]
        before = await rows_snapshot(env)
        shown = (await env.client.get(saved.url + "/card/UPS")).json()["card"]
        assert shown["contractBlockedReason"] == f"This contract's call/put {tail}"
        assert [a["blockedReason"] for a in shown["alternatives"]] == [None, f"This contract's expiry {tail}"]
        assert shown["contractDetails"]["mid"] == 4.5 and shown["contractDetails"]["dte"] == 178
        assert await rows_snapshot(env) == before


def test_no_parts_are_saved_when_the_identity_block_does_not_fit(client):
    result, _ = produce(client, broken_primary(right="P"))
    card_of(result).contractIdentity.alternatives.pop()
    stored = lifecycle.persisted_result(result, mode="options")["candidates"][0]
    assert stored["contract_unavailable"] is True and "contractIdentityParts" not in stored
    assert not any("identityParts" in a for a in stored["alternatives"])


def test_the_saved_copy_keeps_only_the_fixed_part_words():
    words = ["value", "2027-06-18", "right", "symbol"]
    stored = lifecycle.persisted_result(
        {"candidates": [{"symbol": "UPS", "contractIdentityParts": words,
                         "alternatives": [{"symbol": "UPS", "identityParts": words}]}]}, mode="options")
    card = stored["candidates"][0]
    assert card["contractIdentityParts"] == ["right", "symbol"]
    assert card["alternatives"][0]["identityParts"] == ["right", "symbol"]
