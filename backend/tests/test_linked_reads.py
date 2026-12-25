"""#936 linked reads: the phone job and scheduled copies of an Options result are
checked against the saved scan report of the same run before the phone shows or
orders a contract (plan docs/search-profiles/redesign/P01-936-linked-reads-plan.md).

Synthetic SQLite file, real scan-report lifecycle (begin_run / finish_run, so a
newer completed scan really prunes the older report), the real scan-jobs router
in process and the real order-path loader. No live reads, no broker.
"""
from __future__ import annotations

import copy
import json
import uuid
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database import get_db
from app.models.scan_job import ScanJobBase
from app.models.scan_report import ScanReportBase
from app.models.scheduled_scan_run import ScheduledScanRunBase, ScheduledScanRunModel
from app.services import auto_trader, linked_reads, phone_order, scan_reports
from app.services import scan_job_store as store
from app.services.scan_schedule_store import scan_schedule_store

EXP = (date.today() + timedelta(days=35)).isoformat()
OTHER_EXP = (date.today() + timedelta(days=63)).isoformat()
SCAN_ID = "20261221-5ca1ab1e"
ENTRY_ID = "sched-linked"
LABEL = f"UPS|110.125|{EXP}|C"
OPEN = {"state": "open_card", "code": None, "text": "open the card for the live check"}
TAIL = "so it cannot be quoted, tracked or ordered. Run a new scan."
UNCHECKABLE = f"This contract's saved details could not be checked, {TAIL}"


def differs(words):
    return f"This contract's {words} did not match its other saved details, {TAIL}"


def own_refused(text_):
    return {"state": "open_card", "code": "no_contract",
            "text": f"own contract: {text_.rstrip('.')}; open the card to check the other contracts"}


NO_CONTRACT = own_refused(UNCHECKABLE)
SPREAD = {"state": "blocked", "code": "spread_card",
          "text": "blocked: Only a single call option can be ordered from the phone."}
UNVERIFIED = {"state": "blocked", "code": "identity_unverified",
              "text": "blocked: this scan's saved report was replaced by a newer scan, so its "
                      "contracts cannot be verified. Use the newest run."}

# Every option-contract number the phone card or the compact row renders for a
# disputed primary contract (phone_trade_card.options_card_view, compact_candidate).
CARD_FIGURES = ("contractScore", "rrRatio", "netDebitCredit", "maxProfit", "maxLoss", "breakeven",
                "stopCostPct")
DETAIL_FIGURES = ("strike", "expiry", "right", "delta", "theta", "ivRank", "iv", "ivPercentile")
ALT_FIGURES = ("strike", "expiry", "right", "delta", "score", "rrRatio")
LEG_FIGURES = ("strike", "expiry", "right", "qty", "action")


def alternative(strike, mid):
    return {"symbol": "UPS", "strike": strike, "expiry": EXP, "right": "C", "dte": 35, "mid": mid,
            "delta": 0.45, "score": 55, "rrRatio": 1.4, "contractConfidence": "CAUTION",
            "reason": "Nearby strike"}


def option_card(symbol="UPS", strike=110.125, price=107.0, **over):
    card = {
        "symbol": symbol, "company": "Synthetic", "price": price, "direction": "Bullish",
        "status": "PASS", "stockScore": 72, "stockConfidence": "PASS", "finalStatus": "CAUTION",
        "contract": f"{symbol}|{strike}|{EXP}|C", "contractScore": 59, "contractConfidence": "CAUTION",
        "contractBreakdown": {"dteFit": 50, "delta": 51, "ivAttractiveness": 52, "liquidity": 53,
                              "spread": 54},
        "contractDetails": {"strike": strike, "expiry": EXP, "right": "C", "mid": 8.65, "delta": 0.5,
                            "theta": -0.05, "ivRank": 40, "iv": 0.31, "ivPercentile": 55, "dte": 35},
        "entry": {"limit": 8.65, "maxFill": 8.7, "orderType": "Limit"},
        "exit": {"invalidation": 95.0, "premiumStop": 2.0, "timeStopDays": 10, "target": 118.0,
                 "targets": [{"targetPrice": 118.0, "stockPrice": 118.0, "estimatedOptionPrice": 12.4}]},
        "rrRatio": 1.61, "netDebitCredit": -865.0, "maxProfit": 1240.0, "maxLoss": 865.0,
        "breakeven": 118.775, "stopCostPct": 0.12, "earningsDays": 200, "nextEventDays": 200,
        "nextEventLabel": "Earnings", "earningsVeto": False,
        "sentiment": {"state": "Bull", "alignment": "aligned"},
        "spreadType": "single", "legs": None,
        "alternatives": [alternative(105, 9.9), alternative(115, 6.1), alternative(120, 4.2)]
        if symbol == "UPS" else [],
    }
    card.update(over)
    return card


def spread_card(**over):
    legs = [{"strike": 115, "expiry": EXP, "right": "C", "action": "SELL", "qty": 1, "bid": 6.0, "ask": 6.2},
            {"strike": 120, "expiry": EXP, "right": "C", "action": "BUY", "qty": 1, "bid": 4.1, "ask": 4.3}]
    return option_card(strike=115, spreadType="bear_call", legs=legs, alternatives=[], **over)


def options_result(link, cards):
    return {
        "scan_id": SCAN_ID, "schema_version": 3, "identity_checked": True, **link, "candidates": cards, "rejected": [],
        "fields_unavailable": [],
        "event_window": {"reject_days": 21, "caution_days": 45, "veto_days": 21,
                         "hold_caution_days": None, "hold_max_days": 15},
        "request_context": {"universe": ["UPS", "MSFT"], "direction": "Bullish", "horizon": "Swing",
                            "horizon_preset": "Swing", "hold_min_days": 5, "hold_max_days": 15},
        "rr_overrides": {}, "entry_overrides": {},
    }


def two_cards():
    return [option_card(), option_card("MSFT", 400, 395.0)]


@pytest.fixture(autouse=True)
def no_live_reads(monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("a linked read must never make a live read")

    async def aboom(*_a, **_k):
        boom()

    monkeypatch.setattr(phone_order, "_live", aboom)
    monkeypatch.setattr(phone_order, "_fresh_earnings_days", aboom)
    monkeypatch.setattr(phone_order, "fetch_contract_quote_async", aboom)
    monkeypatch.setattr(phone_order, "fetch_price_async", aboom)
    monkeypatch.setattr(auto_trader, "_fetch_earnings_date", boom)


@pytest.fixture
async def env(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'linked.db').as_posix()}")
    async with engine.begin() as conn:
        for meta in (ScanJobBase.metadata, ScheduledScanRunBase.metadata, ScanReportBase.metadata):
            await conn.run_sync(meta.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    entry = dict(id=ENTRY_ID, label="Morning bulls", mode="options", profile_id="p1",
                 profile_name="My profile", resolved_request={"direction": "Bullish", "horizon": "Swing"},
                 pattern="fixed_time", enabled=False, days_of_week=[0], fire_time="09:00")
    real_get = scan_schedule_store.get
    monkeypatch.setattr(scan_schedule_store, "get",
                        lambda entry_id: copy.deepcopy(entry) if entry_id == ENTRY_ID else real_get(entry_id))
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
    e.factory, e.client, e.engine = factory, client, engine
    yield e
    await client.aclose()
    await engine.dispose()


async def report_run(env, build):
    """A real completed Options report whose result is build(link)."""
    async with env.factory() as db:
        run = await scan_reports.begin_run(db, category="options", trigger="scheduled", inputs={})
    link = dict(report_run_id=run["run_id"], report_generation=run["generation"],
                report_persistence="saved")
    async with env.factory() as db:
        await scan_reports.finish_run(db, run["run_id"], status="complete", diagnostics={},
                                      result=build(link))
    return link


async def add_job(env, result):
    async with env.factory() as db:
        job = await store.create_job(db, entry_id=f"e{uuid.uuid4().hex}", profile_id="p",
                                     profile_name="n", mode="options")
        await store.mark_running(db, job["id"])
        await store.finish_job(db, job["id"], status="succeeded", result=result,
                               now=datetime.now(timezone.utc))
    return job["id"]


async def add_scheduled(env, result):
    run_id = str(uuid.uuid4())
    async with env.factory() as db:
        db.add(ScheduledScanRunModel(id=run_id, schedule_entry_id=ENTRY_ID, mode="options",
                                     fired_at=datetime.now(timezone.utc), status="success", error=None,
                                     result_json=json.dumps(result)))
        await db.commit()
    return run_id


async def linked(env, report_cards, job_edit=None, scheduled_edit=None, job_cards=None):
    """(link, job id, scheduled run id): job and scheduled copies of one saved report."""
    link = await report_run(env, lambda link: options_result(link, report_cards()))
    job = options_result(link, job_cards() if job_cards else report_cards())
    scheduled = options_result(link, report_cards())
    if job_edit:
        job_edit(job)
    if scheduled_edit:
        scheduled_edit(scheduled)
    return link, await add_job(env, job), await add_scheduled(env, scheduled)


async def snapshot(env):
    async with env.factory() as db:
        out = []
        for sql in ("SELECT id, result_json FROM scan_jobs ORDER BY id",
                    "SELECT id, result_json FROM scheduled_scan_runs ORDER BY id",
                    "SELECT id, envelope_json FROM scan_reports ORDER BY id"):
            out.append([tuple(r) for r in (await db.execute(text(sql))).all()])
    return out


def base(origin, rid):
    return f"/api/scan-jobs/{rid}" if origin == "phone" else f"/api/scan-jobs/scheduled/{rid}"


async def detail(env, origin, rid):
    r = await env.client.get(base(origin, rid))
    assert r.status_code == 200, r.text
    return r.json()


async def card(env, origin, rid, symbol="UPS"):
    r = await env.client.get(base(origin, rid) + f"/card/{symbol}")
    assert r.status_code == 200, r.text
    return r.json()


async def load(env, origin, rid, symbol="UPS"):
    async with env.factory() as db:
        try:
            return await phone_order.load_card(db, {"origin": origin, "id": rid, "symbol": symbol})
        except phone_order.PhoneOrderRefused as exc:
            return exc.code


def pick(loaded, choice="auto"):
    try:
        return phone_order.select_contract(loaded, choice).option_symbol
    except phone_order.PhoneOrderRefused as exc:
        return exc.code


def assert_primary_blank(view, compact):
    """A disputed primary: no identity and no figure computed for that contract."""
    assert view["contract"] is None
    for key in CARD_FIGURES:
        assert view[key] is None, key
    for key in DETAIL_FIGURES:
        assert view["contractDetails"][key] is None, key
    assert (view["contractDetails"]["mid"], view["contractDetails"]["dte"]) == (8.65, 35)
    assert view["entry"]["limit"] is None and view["entry"]["maxFill"] is None
    assert view["exit"]["premiumStop"] is None and view["exit"]["stockStopLoss"] is None
    assert [t["estimatedOptionPrice"] for t in view["exit"]["targets"]] == [None]
    assert view["contractBreakdown"] is None
    # stock-level fields stay
    assert (view["price"], view["stockScore"], view["finalStatus"], view["direction"]) == (
        107.0, 72, "CAUTION", "Bullish")
    assert (view["exit"]["invalidation"], view["exit"]["target"]) == (95.0, 118.0)
    assert view["exit"]["targets"][0]["stockPrice"] == 118.0
    assert compact["iv_rank"] is None and compact["reward_risk"] is None
    assert (compact["price"], compact["score"], compact["status"]) == (107.0, 72, "CAUTION")


def assert_primary_intact(view, compact):
    assert view["contract"] == LABEL
    assert view["contractDetails"]["strike"] == 110.125 and view["contractDetails"]["expiry"] == EXP
    assert view["contractDetails"]["dte"] == 35 and view["entry"]["limit"] == 8.65
    assert compact["iv_rank"] == 40 and compact["reward_risk"] == 1.61


# ── 0. no rendered option-contract figure survives a disputed slot ───────────

def _leaves(value, path=""):
    """(path, leaf) of every scalar in a nested view; list indexes become `[]`."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _leaves(item, f"{path}.{key}" if path else key)
    elif isinstance(value, list):
        for item in value:
            yield from _leaves(item, path + "[]")
    else:
        yield path, value


# The only numbers a disputed card may still render: stock-level, not option-contract.
STOCK_LEVEL = {"price", "stockScore", "nextEventDays", "earningsDays", "alternativesCount",
               "exit.invalidation", "exit.timeStopDays", "exit.target",
               "exit.targets[].targetPrice", "exit.targets[].stockPrice",
               "sentiment.conviction_pct", "stockBreakdown.trend", "stockBreakdown.pullback",
               "stockBreakdown.trigger", "stockBreakdown.event", "stockBreakdown.volatility"}
STOCK_LEVEL_PREFIX = ("exit.finalStop.",)
# The quoted price and days to expiry a blocked slot keeps (Kenneth: "Mid, bid, ask + DTE").
KEPT_FIGURES = {"contractDetails.mid", "contractDetails.dte", "alternatives[].mid", "alternatives[].dte",
                "legs[].bid", "legs[].ask"}
COMPACT_STOCK_LEVEL = {"price", "score", "event_days"}


def _leg(strike, action, bid):
    return {"strike": strike, "expiry": EXP, "right": "C", "action": action, "qty": 1, "bid": bid,
            "ask": bid + 0.2, "mid": bid + 0.1, "delta": 0.3}


def full_candidate():
    """A spread Options candidate with every numeric field the phone card and the
    compact row can render, on the primary, its legs and its alternatives."""
    legs = [_leg(115, "SELL", 6.0), _leg(120, "BUY", 4.1)]
    alts = [{**alternative(s, 5.0 + s / 100), "bid": 4.9, "ask": 5.1, "spread": 0.2, "gamma": 0.01,
             "theta": -0.04, "vega": 0.2, "iv": 0.3, "ivRank": 41, "ivPercentile": 52,
             "openInterest": 300, "volume": 40, "spreadType": "bear_call",
             "legs": [_leg(s, "SELL", 6.0), _leg(s + 5, "BUY", 4.1)]} for s in (105, 110)]
    card = option_card(strike=115, spreadType="bear_call", legs=legs, alternatives=alts,
                       alternativesCount=2, nextEventDays=30)
    card["contractDetails"].update(bid=8.6, ask=8.7, spread=0.1, gamma=0.02, vega=0.3, openInterest=500,
                                   volume=80, strike=115)
    card["exit"].update(stockStopLoss=96.0, finalStop={"price": 95.0, "structuralPrice": 94.0,
                                                       "atrFloorPrice": 93.0, "distanceDollar": 12.0,
                                                       "atr": 2.5, "source": "structural"})
    card["stockBreakdown"] = {"trend": 60, "pullback": 61, "trigger": 62, "event": 63, "volatility": 64}
    card["sentiment"] = {"state": "Bull", "alignment": "aligned", "conviction_pct": 70}
    return card


def assert_only_stock_level(view):
    """A blocked card renders no option-contract figure or contract text but the quote and DTE."""
    for path, value in _leaves(view):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            assert path in STOCK_LEVEL | KEPT_FIGURES or path.startswith(STOCK_LEVEL_PREFIX), path
        if path.split(".")[-1] in ("contract", "expiry", "right", "action"):
            assert value is None, path


def assert_compact_stock_level(compact):
    for path, value in _leaves(compact):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            assert path in COMPACT_STOCK_LEVEL, path


async def test_a_disputed_slot_renders_no_option_contract_figure(env):
    def dispute(result):
        card = result["candidates"][0]
        card["legs"][1]["strike"] = 125            # structure: primary and every leg
        for alt in card["alternatives"]:
            alt["expiry"] = OTHER_EXP              # every alternative, at its own position

    # one saved report: the job copy is disputed, the scheduled copy agrees with it
    _, job_id, ok_id = await linked(env, lambda: [full_candidate()], job_edit=dispute)
    ok_view = (await card(env, "schedule", ok_id))["card"]
    ok_compact = (await detail(env, "schedule", ok_id))["candidates"][0]
    view = (await card(env, "phone", job_id))["card"]
    compact = (await detail(env, "phone", job_id))["candidates"][0]
    # the same card, undisputed, renders the figures (so the fixture really is full)
    shown = {p for p, v in _leaves(ok_view) if isinstance(v, (int, float)) and not isinstance(v, bool)}
    assert {"contractScore", "rrRatio", "contractDetails.theta", "legs[].bid", "alternatives[].delta",
            "alternatives[].rrRatio", "entry.limit", "exit.premiumStop",
            "exit.targets[].estimatedOptionPrice", "contractBreakdown.delta"} <= shown
    assert ok_compact["iv_rank"] == 40 and ok_compact["reward_risk"] == 1.61
    # disputed: only stock-level numbers and no contract text remain
    assert_only_stock_level(view)
    assert view["spreadType"] == "bear_call" and len(view["legs"]) == 2 and len(view["alternatives"]) == 2
    # the quoted price and days to expiry stay, as stored
    assert (view["contractDetails"]["mid"], view["contractDetails"]["dte"]) == (8.65, 35)
    assert [(leg["bid"], leg["ask"]) for leg in view["legs"]] == [(6.0, 6.2), (4.1, 4.3)]
    assert [(a["mid"], a["dte"]) for a in view["alternatives"]] == [(6.05, 35), (6.1, 35)]
    stored = (await load(env, "phone", job_id)).card
    assert [stored["contractDetails"][k] for k in ("mid", "bid", "ask", "dte")] == [8.65, 8.6, 8.7, 35]
    assert [stored["alternatives"][0][k] for k in ("mid", "bid", "ask", "dte")] == [6.05, 4.9, 5.1, 35]
    assert [stored["alternatives"][0]["legs"][0][k] for k in ("mid", "bid", "ask")] == [6.1, 6.0, 6.2]
    assert_compact_stock_level(compact)
    assert (view["price"], view["stockScore"]) == (107.0, 72)
    assert (compact["price"], compact["score"], compact["status"]) == (107.0, 72, "CAUTION")


# ── 1. every copy agrees: unchanged ──────────────────────────────────────────

async def test_agreeing_copies_read_exactly_as_an_unlinked_result(env):
    _, job_id, run_id = await linked(env, two_cards)
    plain_job = await add_job(env, options_result({}, two_cards()))
    plain_run = await add_scheduled(env, options_result({}, two_cards()))
    before = await snapshot(env)
    for origin, rid, plain in (("phone", job_id, plain_job), ("schedule", run_id, plain_run)):
        got, want = await detail(env, origin, rid), await detail(env, origin, plain)
        assert got["candidates"] == want["candidates"]
        assert [c["order_hint"] for c in got["candidates"]] == [OPEN, OPEN]
        assert "identity_unverified" not in got
        view, plain_view = await card(env, origin, rid), await card(env, origin, plain)
        assert view["card"] == plain_view["card"] and "identity_unverified" not in view
        assert_primary_intact(view["card"], got["candidates"][0])
        loaded = await load(env, origin, rid)
        assert loaded.card == option_card()
        assert pick(loaded) == LABEL
        assert pick(loaded, 1) == f"UPS|115|{EXP}|C"
    assert await snapshot(env) == before


# ── 2. the job's primary expiry differs from the report ──────────────────────

def other_expiry(result):
    first = result["candidates"][0]
    first["contract"] = f"UPS|110.125|{OTHER_EXP}|C"
    first["contractDetails"]["expiry"] = OTHER_EXP


async def test_job_primary_disagreeing_with_report_is_unavailable_and_unorderable(env):
    _, job_id, run_id = await linked(env, two_cards, job_edit=other_expiry)
    before = await snapshot(env)
    got = await detail(env, "phone", job_id)
    view = await card(env, "phone", job_id)
    assert_primary_blank(view["card"], got["candidates"][0])
    assert OTHER_EXP not in json.dumps(view) and OTHER_EXP not in json.dumps(got)
    # alternatives agree in both copies and keep their identity
    assert [a["strike"] for a in view["card"]["alternatives"]] == [105, 115, 120]
    assert [c["order_hint"] for c in got["candidates"]] == [own_refused(differs("expiry")), OPEN]
    assert view["card"]["contractBlockedReason"] == differs("expiry")
    loaded = await load(env, "phone", job_id)
    assert pick(loaded) == "no_contract"
    assert pick(loaded, 0) == f"UPS|105|{EXP}|C"
    # the scheduled sibling agrees with the report and is unaffected
    sibling = await detail(env, "schedule", run_id)
    assert_primary_intact((await card(env, "schedule", run_id))["card"], sibling["candidates"][0])
    assert [c["order_hint"] for c in sibling["candidates"]] == [OPEN, OPEN]
    assert pick(await load(env, "schedule", run_id)) == LABEL
    assert await snapshot(env) == before


# ── 3. one alternative differs: only that position goes ──────────────────────

def other_alternative(result):
    result["candidates"][0]["alternatives"][1]["expiry"] = OTHER_EXP


async def test_disagreeing_alternative_is_blanked_at_its_own_position(env):
    _, job_id, _ = await linked(env, two_cards, job_edit=other_alternative)
    before = await snapshot(env)
    got = await detail(env, "phone", job_id)
    view = (await card(env, "phone", job_id))["card"]
    assert_primary_intact(view, got["candidates"][0])
    alts = view["alternatives"]
    assert len(alts) == 3
    assert (alts[0]["strike"], alts[0]["expiry"], alts[0]["mid"]) == (105, EXP, 9.9)
    assert (alts[2]["strike"], alts[2]["expiry"], alts[2]["mid"]) == (120, EXP, 4.2)
    for key in ALT_FIGURES:
        assert alts[1][key] is None, key
    assert alts[1]["contractConfidence"] == "CAUTION"
    assert OTHER_EXP not in json.dumps(view)
    loaded = await load(env, "phone", job_id)
    assert pick(loaded) == LABEL
    assert pick(loaded, 1) == "no_contract"
    assert pick(loaded, 0) == f"UPS|105|{EXP}|C"
    assert pick(loaded, 2) == f"UPS|120|{EXP}|C"
    assert await snapshot(env) == before


# ── 4. spread legs disagree: legs and primary go, spreadType stays ──────────

def other_leg(result):
    result["candidates"][0]["legs"][1]["strike"] = 125


async def test_spread_leg_disagreement_blanks_legs_and_primary_but_keeps_spread_type(env):
    _, job_id, _ = await linked(env, lambda: [spread_card()], job_edit=other_leg)
    before = await snapshot(env)
    got = await detail(env, "phone", job_id)
    view = (await card(env, "phone", job_id))["card"]
    assert view["spreadType"] == "bear_call"
    assert view["contract"] is None and view["contractDetails"]["strike"] is None
    assert view["contractDetails"]["dte"] == 35 and view["entry"]["limit"] is None
    assert [(leg["bid"], leg["ask"]) for leg in view["legs"]] == [(6.0, 6.2), (4.1, 4.3)]
    assert len(view["legs"]) == 2
    for leg in view["legs"]:
        for key in LEG_FIGURES:
            assert leg[key] is None, key
    assert got["candidates"][0]["iv_rank"] is None and got["candidates"][0]["reward_risk"] is None
    assert got["candidates"][0]["order_hint"] == SPREAD
    loaded = await load(env, "phone", job_id)
    assert loaded.card["spreadType"] == "bear_call"
    assert pick(loaded) == "spread_card"
    assert await snapshot(env) == before


async def test_single_in_job_and_spread_in_report_blanks_the_primary(env):
    _, job_id, _ = await linked(env, lambda: [spread_card(contract=LABEL, contractDetails=
                                                          option_card()["contractDetails"])],
                                job_cards=lambda: [option_card(alternatives=[])])
    before = await snapshot(env)
    got = await detail(env, "phone", job_id)
    view = (await card(env, "phone", job_id))["card"]
    assert view["spreadType"] == "single"
    assert view["contract"] is None and view["contractDetails"]["strike"] is None
    assert view["contractDetails"]["dte"] == 35
    assert got["candidates"][0]["order_hint"] == NO_CONTRACT
    assert pick(await load(env, "phone", job_id)) == "no_contract"
    assert await snapshot(env) == before


async def test_spread_in_job_and_single_in_report_blanks_every_job_leg(env):
    _, job_id, _ = await linked(env, lambda: [option_card(contract=f"UPS|115|{EXP}|C", alternatives=[],
                                                          contractDetails={**option_card()["contractDetails"],
                                                                           "strike": 115})],
                                job_cards=lambda: [spread_card()])
    view = (await card(env, "phone", job_id))["card"]
    assert view["spreadType"] == "bear_call"
    assert view["contract"] is None
    for leg in view["legs"]:
        for key in LEG_FIGURES:
            assert leg[key] is None, key
    loaded = await load(env, "phone", job_id)
    assert all(leg.get("strike") is None and leg.get("qty") is None for leg in loaded.card["legs"])
    assert pick(loaded) == "spread_card"


# ── 5. whole-result refusals ─────────────────────────────────────────────────

async def tamper(env, run_id, change):
    async with env.factory() as db:
        raw = (await db.execute(text("SELECT envelope_json FROM scan_reports WHERE id = :i"),
                                {"i": run_id})).scalar_one()
        await db.execute(text("UPDATE scan_reports SET envelope_json = :e WHERE id = :i"),
                         {"e": change(raw), "i": run_id})
        await db.commit()


def edit_envelope(fn):
    def change(raw):
        envelope = json.loads(raw)
        fn(envelope)
        return json.dumps(envelope)
    return change


@pytest.mark.parametrize("change", [
    edit_envelope(lambda e: e.update(run_id="another-run")),
    edit_envelope(lambda e: e.update(generation=e["generation"] + 1)),
    edit_envelope(lambda e: e["result"].update(scan_id="another-scan")),
    edit_envelope(lambda e: e.update(schema_version=2)),
    edit_envelope(lambda e: e["result"]["candidates"].append(option_card("NVDA", 150, 140.0))),
    lambda raw: raw[:-7] + " token=not-json",
], ids=["run_id", "generation", "scan_id", "version", "candidate_count", "malformed"])
async def test_whole_result_refusal_blanks_every_candidate_and_keeps_the_rest(env, change):
    link, job_id, run_id = await linked(env, two_cards)
    await tamper(env, link["report_run_id"], change)
    before = await snapshot(env)
    for origin, rid in (("phone", job_id), ("schedule", run_id)):
        got = await detail(env, origin, rid)
        assert [c["score"] for c in got["candidates"]] == [72, 72]
        assert [c["order_hint"] for c in got["candidates"]] == [NO_CONTRACT, NO_CONTRACT]
        for symbol, compact in zip(("UPS", "MSFT"), got["candidates"]):
            view = (await card(env, origin, rid, symbol))["card"]
            assert view["contract"] is None and view["contractDetails"]["strike"] is None
            assert view["contractDetails"]["dte"] == 35 and view["rrRatio"] is None
            assert view["contractBlockedReason"] == UNCHECKABLE
            assert [a["blockedReason"] for a in view["alternatives"]] == [UNCHECKABLE] * len(view["alternatives"])
            assert compact["iv_rank"] is None and compact["reward_risk"] is None
            assert (view["stockScore"], view["finalStatus"]) == (72, "CAUTION")
            assert all(a["strike"] is None and a["expiry"] is None for a in view["alternatives"])
            assert "token" not in json.dumps(view)
            loaded = await load(env, origin, rid, symbol)
            assert pick(loaded) == "no_contract"
            assert all(pick(loaded, i) == "no_contract" for i in range(len(view["alternatives"])))
    assert await snapshot(env) == before


# ── 6. unlinked, and a linked report pruned by a newer scan ──────────────────

@pytest.mark.parametrize("link", [{}, {"report_run_id": "gone", "report_generation": 1,
                                       "report_persistence": "unavailable"}])
async def test_unlinked_result_reads_as_today(env, link):
    job_id = await add_job(env, options_result(link, two_cards()))
    got = await detail(env, "phone", job_id)
    assert [c["order_hint"] for c in got["candidates"]] == [OPEN, OPEN]
    assert "identity_unverified" not in got
    view = await card(env, "phone", job_id)
    assert "identity_unverified" not in view
    assert_primary_intact(view["card"], got["candidates"][0])
    assert pick(await load(env, "phone", job_id)) == LABEL


async def test_report_pruned_by_a_newer_scan_blocks_every_order(env):
    link, job_id, run_id = await linked(env, two_cards)
    # a newer completed Options scan the same trading day prunes the older report
    await report_run(env, lambda newer: options_result(newer, two_cards()))
    async with env.factory() as db:
        assert await scan_reports.get_run(db, link["report_run_id"]) is None
    before = await snapshot(env)
    for origin, rid in (("phone", job_id), ("schedule", run_id)):
        got = await detail(env, origin, rid)
        assert got["identity_unverified"] is True
        assert [c["order_hint"] for c in got["candidates"]] == [UNVERIFIED, UNVERIFIED]
        view = await card(env, origin, rid)
        assert view["identity_unverified"] is True
        assert_primary_intact(view["card"], got["candidates"][0])     # still shown
        assert await load(env, origin, rid) == "identity_unverified"
        async with env.factory() as db:
            checked = await phone_order.check_order(db, {"origin": origin, "id": rid, "symbol": "UPS"})
        assert checked["state"] == "blocked"
        assert [r["code"] for r in checked["reasons"]] == ["identity_unverified"]
    assert phone_order.ORDER_REASON_FIX["identity_unverified"]
    assert await snapshot(env) == before


# ── 7. the report read itself fails ──────────────────────────────────────────

async def test_report_read_error_fails_closed(env):
    _, job_id, run_id = await linked(env, two_cards)
    async with env.factory() as db:
        await db.execute(text("DROP TABLE scan_reports"))
        await db.commit()
    for origin, rid in (("phone", job_id), ("schedule", run_id)):
        got = await detail(env, origin, rid)
        assert [c["order_hint"] for c in got["candidates"]] == [NO_CONTRACT, NO_CONTRACT]
        view = (await card(env, origin, rid))["card"]
        assert view["contract"] is None and view["contractDetails"]["strike"] is None
        assert pick(await load(env, origin, rid)) == "no_contract"


# ── any reason shared by both copies blanks the slot (plan step 3, G2) ───────

async def test_a_slot_malformed_the_same_way_in_both_copies_is_blanked_and_refused(env):
    # strike 0 fails the identity check in the job copy and in the report alike
    _, job_id, run_id = await linked(env, lambda: [option_card(strike=0)])
    for origin, rid in (("phone", job_id), ("schedule", run_id)):
        got = await detail(env, origin, rid)
        view = (await card(env, origin, rid))["card"]
        assert view["contract"] is None and view["contractDetails"]["strike"] is None
        assert view["contractDetails"]["expiry"] is None and view["entry"]["limit"] is None
        assert (view["stockScore"], view["price"]) == (72, 107.0)
        assert got["candidates"][0]["iv_rank"] is None
        assert got["candidates"][0]["order_hint"] == NO_CONTRACT
        assert pick(await load(env, origin, rid)) == "no_contract"


async def test_a_shared_bad_expiry_on_an_alternative_blanks_only_that_alternative(env):
    def bad_alt():
        cards = two_cards()
        cards[0]["alternatives"][1]["expiry"] = "not-a-date"
        return cards

    _, job_id, _ = await linked(env, bad_alt)
    view = (await card(env, "phone", job_id))["card"]
    alts = view["alternatives"]
    assert (alts[0]["strike"], alts[2]["strike"]) == (105, 120)
    for key in ALT_FIGURES:
        assert alts[1][key] is None, key
    assert view["contract"] == LABEL
    loaded = await load(env, "phone", job_id)
    assert pick(loaded, 1) == "no_contract" and pick(loaded, 0) == f"UPS|105|{EXP}|C"


async def test_a_shared_non_conflict_spread_reason_blanks_primary_and_legs_keeps_spread_type(env):
    def bad_leg():
        card_ = spread_card()
        card_["legs"][1]["qty"] = 0                # malformed in both copies, not a disagreement
        return [card_]

    _, job_id, _ = await linked(env, bad_leg)
    got = await detail(env, "phone", job_id)
    view = (await card(env, "phone", job_id))["card"]
    assert view["spreadType"] == "bear_call"
    assert view["contract"] is None and view["contractDetails"]["strike"] is None
    assert len(view["legs"]) == 2
    for leg in view["legs"]:
        for key in LEG_FIGURES:
            assert leg[key] is None, key
    assert got["candidates"][0]["order_hint"] == SPREAD
    assert pick(await load(env, "phone", job_id)) == "spread_card"


# ── 8. a copy saved before the check is still compared with its report ────────

UNCHECKED = {"state": "blocked", "code": "identity_unverified",
             "text": "blocked: this scan was saved before contracts were checked, so its contracts "
                     "cannot be verified. Run a new scan to trade."}


def pre_check(result):
    del result["identity_checked"]


def pre_check_other_expiry(result):
    pre_check(result)
    other_expiry(result)


async def assert_unchecked(env, origin, rid):
    got = await detail(env, origin, rid)
    assert got["identity_unverified"] is True
    assert [c["order_hint"] for c in got["candidates"]] == [UNCHECKED, UNCHECKED]
    view = await card(env, origin, rid)
    assert view["identity_unverified"] is True
    assert await load(env, origin, rid) == "identity_unverified"
    return got, view


async def test_pre_check_copy_disagreeing_with_report_is_blanked_and_unverified(env):
    _, job_id, run_id = await linked(env, two_cards, job_edit=pre_check_other_expiry,
                                     scheduled_edit=pre_check_other_expiry)
    before = await snapshot(env)
    for origin, rid in (("phone", job_id), ("schedule", run_id)):
        got, view = await assert_unchecked(env, origin, rid)
        assert_primary_blank(view["card"], got["candidates"][0])
        assert OTHER_EXP not in json.dumps(view) and OTHER_EXP not in json.dumps(got)
        assert [a["strike"] for a in view["card"]["alternatives"]] == [105, 115, 120]
    assert await snapshot(env) == before


async def test_pre_check_copy_with_a_report_read_error_is_blanked_and_unverified(env):
    _, job_id, run_id = await linked(env, two_cards, job_edit=pre_check, scheduled_edit=pre_check)
    async with env.factory() as db:
        await db.execute(text("DROP TABLE scan_reports"))
        await db.commit()
    for origin, rid in (("phone", job_id), ("schedule", run_id)):
        _, view = await assert_unchecked(env, origin, rid)
        assert view["card"]["contract"] is None and view["card"]["contractDetails"]["strike"] is None
        assert all(a["strike"] is None for a in view["card"]["alternatives"])


async def test_pre_check_linked_copy_without_source_text_is_blanked_and_unverified(env):
    link = await report_run(env, lambda link: options_result(link, two_cards()))
    trusted = options_result(link, two_cards())
    pre_check(trusted)
    async with env.factory() as db:
        got = await linked_reads.check(db, None, trusted, "options")
    assert got["identity_unverified"] is True and got["identity_unverified_cause"] == "unchecked"
    assert all("strike" not in c["contractDetails"] for c in got["candidates"])


async def test_pre_check_copy_with_its_report_gone_reads_as_unchecked_not_replaced(env):
    link = {"report_run_id": "gone", "report_generation": 1, "report_persistence": "saved"}
    result = options_result(link, two_cards())
    pre_check(result)
    rows = ("phone", await add_job(env, result)), ("schedule", await add_scheduled(env, result))
    for origin, rid in rows:
        got, view = await assert_unchecked(env, origin, rid)
        assert_primary_intact(view["card"], got["candidates"][0])     # still shown


# ── #936 phone slice: a blocked slot says why ────────────────────────────────

@pytest.mark.parametrize("parts,words", [
    (("expiry",), "expiry"), (("expiry", "strike"), "strike and expiry"),
    (("right", "symbol", "strike"), "symbol, strike and call/put"), (("right",), "call/put"),
])
def test_the_reason_names_the_parts_in_words(parts, words):
    assert linked_reads.blocked_reason(parts) == differs(words)


def test_the_reason_without_parts_is_plain():
    assert linked_reads.blocked_reason(()) == UNCHECKABLE


def refused_text(loaded, choice="auto"):
    with pytest.raises(phone_order.PhoneOrderRefused) as refused:
        phone_order.select_contract(loaded, choice)
    return refused.value.code, refused.value.message


def disagreeing_and_marked(result):
    """A job copy that differs from its report, with saved markers that say something else."""
    other_expiry(result)
    card_ = result["candidates"][0]
    card_["contractIdentityParts"] = ["strike"]
    card_["alternatives"][1]["expiry"] = OTHER_EXP
    card_["alternatives"][1]["identityParts"] = ["symbol"]


async def test_the_parts_found_by_this_read_win_over_the_saved_marker(env):
    _, job_id, _ = await linked(env, two_cards, job_edit=disagreeing_and_marked)
    view = (await card(env, "phone", job_id))["card"]
    assert view["contractBlockedReason"] == differs("expiry")
    assert [a["blockedReason"] for a in view["alternatives"]] == [None, differs("expiry"), None]


def flagged_with_parts(cards):
    """A new run's saved copy of a scan-caught conflict: the slot flagged, its parts beside it."""
    def build():
        built = cards()
        first = built[0]
        first["contractDetails_unavailable"] = True
        first["contractIdentityParts"] = ["right"]
        first["alternatives"][1]["expiry_unavailable"] = True
        first["alternatives"][1]["identityParts"] = ["strike", "expiry"]
        first["alternatives"][2]["expiry_unavailable"] = True          # a copy saved without parts
        return built
    return build


async def test_a_scan_caught_conflict_is_named_from_the_saved_marker(env):
    _, job_id, run_id = await linked(env, flagged_with_parts(two_cards))
    before = await snapshot(env)
    for origin, rid in (("phone", job_id), ("schedule", run_id)):
        view = (await card(env, origin, rid))["card"]
        assert view["contractBlockedReason"] == differs("call/put")
        assert [a["blockedReason"] for a in view["alternatives"]] == [
            None, differs("strike and expiry"), UNCHECKABLE]
        assert view["alternatives"][1]["mid"] == 6.1 and view["alternatives"][1]["dte"] == 35
        loaded = await load(env, origin, rid)
        assert refused_text(loaded) == ("no_contract", differs("call/put"))
        assert refused_text(loaded, 1) == ("no_contract", differs("strike and expiry"))
        assert refused_text(loaded, 2) == ("no_contract", UNCHECKABLE)
        assert pick(loaded, 0) == f"UPS|105|{EXP}|C"
        assert (await detail(env, origin, rid))["candidates"][0]["order_hint"] == own_refused(
            differs("call/put"))
    assert await snapshot(env) == before


async def test_the_order_check_lists_the_slots_text(env):
    def only_blocked():
        built = two_cards()
        built[0]["alternatives"] = built[0]["alternatives"][:1]
        built[0]["contractDetails_unavailable"] = True
        built[0]["contractIdentityParts"] = ["right"]
        built[0]["alternatives"][0]["expiry_unavailable"] = True
        built[0]["alternatives"][0]["identityParts"] = ["strike"]
        return built

    _, job_id, _ = await linked(env, only_blocked)
    async with env.factory() as db:
        checked = await phone_order.check_order(db, {"origin": "phone", "id": job_id, "symbol": "UPS"})
    assert [r["message"] for r in checked["reasons"]] == [differs("call/put")]
    assert [t["message"] for t in checked["alternatives_tried"]] == [differs("strike")]


async def test_an_unknown_word_in_a_saved_marker_is_never_read_as_a_part(env):
    def bad():
        built = two_cards()
        built[0]["contractDetails_unavailable"] = True
        built[0]["contractIdentityParts"] = ["value"]
        return built

    _, job_id, _ = await linked(env, bad)
    assert (await card(env, "phone", job_id))["card"]["contractBlockedReason"] == UNCHECKABLE


async def test_a_stored_row_cannot_preset_a_reason_or_parts(env):
    def preset(result):
        card_ = result["candidates"][0]
        card_["contractBlockedReason"] = "Safe to order"
        card_["contractIdentityParts"] = ["strike"]
        card_["alternatives"][0]["blockedReason"] = "Safe to order"
        card_["alternatives"][0]["identityParts"] = ["strike"]

    _, job_id, run_id = await linked(env, two_cards, job_edit=preset, scheduled_edit=preset)
    plain = await add_job(env, options_result({}, two_cards()))
    preset_unlinked = options_result({}, two_cards())
    preset(preset_unlinked)
    for origin, rid in (("phone", job_id), ("schedule", run_id),
                        ("phone", await add_job(env, preset_unlinked)), ("phone", plain)):
        view = (await card(env, origin, rid))["card"]
        assert view["contractBlockedReason"] is None
        assert [a["blockedReason"] for a in view["alternatives"]] == [None] * 3
        loaded = await load(env, origin, rid)
        assert pick(loaded) == LABEL and pick(loaded, 0) == f"UPS|105|{EXP}|C"
        assert "contractBlockedReason" not in loaded.card and "contractIdentityParts" not in loaded.card
        assert "blockedReason" not in loaded.card["alternatives"][0]
        assert "identityParts" not in loaded.card["alternatives"][0]


async def test_a_slot_without_a_text_keeps_the_generic_message_and_wider_refusals_win(env):
    plain = option_card()
    plain["contractDetails"]["strike"] = None          # unusable, but nothing blanked it
    job_id = await add_job(env, options_result({}, [plain]))
    loaded = await load(env, "phone", job_id)
    assert refused_text(loaded) == ("no_contract", "This card has no usable option contract.")

    blocked = {"contractBlockedReason": differs("strike")}
    for change, code in (({"direction": "Bearish"}, "bearish"), ({"spreadType": "bear_call"}, "spread_card"),
                         ({"contractDetails": {"right": "P"}}, "put_contract")):
        loaded.card.clear()
        loaded.card.update(option_card(**change), **blocked)
        assert refused_text(loaded)[0] == code


# ── a slot the producer refused stays blank where nothing is compared ────────

def producer_refused(card_, *, legs=True, alternatives=True):
    """The markers `scan_report_lifecycle._mark_refused_identities` leaves on a saved copy."""
    card_["contract_unavailable"] = card_["contractDetails_unavailable"] = True
    card_["contractIdentityParts"] = ["right"]
    keys = ("strike", "expiry", "right", "qty", "action")
    if legs:
        for leg in card_["legs"] or []:
            leg.update({f"{k}_unavailable": True for k in keys})
    if alternatives:
        first, second = card_["alternatives"][:2]
        first.update({f"{k}_unavailable": True for k in ("strike", "expiry", "right")})
        first["identityParts"] = ["expiry"]
        for leg in second.get("legs") or []:          # refused by its legs alone
            leg.update({f"{k}_unavailable": True for k in keys})
        if not second.get("legs"):
            second["strike_unavailable"] = True


async def not_compared(env, kind, origin, build):
    """The id of a copy of build() that no saved report is compared with."""
    add = add_job if origin == "phone" else add_scheduled
    if kind == "unlinked":
        return await add(env, options_result({}, build()))
    link = await report_run(env, lambda link: options_result(link, build()))
    rid = await add(env, options_result(link, build()))
    await report_run(env, lambda newer: options_result(newer, build()))     # prunes the first
    return rid


NOT_COMPARED = [(kind, origin) for kind in ("unlinked", "replaced") for origin in ("phone", "schedule")]


@pytest.mark.parametrize("kind,origin", NOT_COMPARED)
async def test_a_producer_refused_slot_renders_no_figure_without_a_report(env, kind, origin):
    def build():
        card_ = full_candidate()
        producer_refused(card_)
        return [card_]

    rid = await not_compared(env, kind, origin, build)
    before = await snapshot(env)
    view = (await card(env, origin, rid))["card"]
    compact = (await detail(env, origin, rid))["candidates"][0]
    assert_only_stock_level(view)
    assert_compact_stock_level(compact)
    assert view["contractBlockedReason"] == differs("call/put")
    assert [a["blockedReason"] for a in view["alternatives"]] == [differs("expiry"), UNCHECKABLE]
    assert (view["contractDetails"]["mid"], view["contractDetails"]["dte"]) == (8.65, 35)
    assert [(a["mid"], a["dte"]) for a in view["alternatives"]] == [(6.05, 35), (6.1, 35)]
    assert [(leg["bid"], leg["ask"]) for leg in view["legs"]] == [(6.0, 6.2), (4.1, 4.3)]
    assert await snapshot(env) == before


@pytest.mark.parametrize("origin", ["phone", "schedule"])
async def test_a_producer_refused_slot_is_refused_with_its_own_words(env, origin):
    def build():
        cards = two_cards()
        producer_refused(cards[0], legs=False)
        cards[1]["contractDetails_unavailable"] = True          # a copy saved without parts
        return cards

    rid = await not_compared(env, "unlinked", origin, build)
    loaded = await load(env, origin, rid)
    assert refused_text(loaded) == ("no_contract", differs("call/put"))
    assert refused_text(loaded, 0) == ("no_contract", differs("expiry"))
    assert refused_text(loaded, 1) == ("no_contract", UNCHECKABLE)
    assert pick(loaded, 2) == f"UPS|120|{EXP}|C"
    assert refused_text(await load(env, origin, rid, "MSFT")) == ("no_contract", UNCHECKABLE)


@pytest.mark.parametrize("flag", ["strike", "expiry", "right", "qty", "action"])
async def test_one_refused_leg_blanks_the_primary_and_every_leg(env, flag):
    def build():
        card_ = spread_card()
        card_["legs"][1][f"{flag}_unavailable"] = True
        card_["contractIdentityParts"] = ["strike"]
        return [card_]

    rid = await not_compared(env, "unlinked", "phone", build)
    view = (await card(env, "phone", rid))["card"]
    assert view["contractBlockedReason"] == differs("strike")
    assert view["contract"] is None and view["entry"]["limit"] is None and view["rrRatio"] is None
    for leg in view["legs"]:
        for key in LEG_FIGURES:
            assert leg[key] is None, key
