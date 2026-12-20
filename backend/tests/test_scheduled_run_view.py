"""MOBILE-SCHEDULED-RESULTS T1: scheduled runs in the phone scan API.

Plan `2026-12-08-mobile-scheduled-results-plan.md`, decisions D3 (which run is
latest), D4 (fixed error codes only), D5 (a stored result is shown only when
its values still mean what the phone says), design items 1-3.
"""
from __future__ import annotations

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
from app.schemas import SCAN_RESULT_SCHEMA_VERSION
from app.services import scan_job_store as store
from app.services import scheduled_run_view as view
from app.services.scan_report_lifecycle import persisted_result
from app.services.scan_schedule_store import (
    get_scheduled_scan_run, latest_scheduled_scan_runs, scan_schedule_store,
)

NOW = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
SECRET = "Traceback (most recent call last): token=tok_live_9f8e7d6c5b4a"
LEGACY_CAP = store.ERROR_MESSAGES["legacy_cap_units"]
UNAVAILABLE = {"result_unavailable": True, "candidate_count": None, "status_counts": None,
               "regime": None, "stale": False}

OPT_CARD = {"symbol": "AAPL", "price": 190.5, "stockScore": 81, "finalStatus": "CAUTION",
            "sentiment": {"state": "Bull", "alignment": "Aligned"}, "contractDetails": {"ivRank": 42},
            "nextEventDays": 30, "nextEventLabel": "earnings", "earningsVeto": False, "rrRatio": 2.4}
OPT_CARD_2 = {**OPT_CARD, "symbol": "MSFT", "finalStatus": "PASS"}
STK_CARD = {"symbol": "MSFT", "price": 410.0, "stock_score": 77, "stock_status": "PASS",
            "sentiment": {"state": "Bear", "alignment": "Diverging"}, "next_event_days": 3,
            "next_event_label": "dividend", "earnings_veto": True, "strategy": {"rr_ratio": 1.8}}


def _entry(entry_id="sched-e1", mode="options", **over):
    base = dict(
        id=entry_id, label="Morning bulls", mode=mode, profile_id="p1", profile_name="My profile",
        profile_synced_at="2026-01-01T00:00:00Z",
        resolved_request={"universe": ["AAPL"], "direction": "Bullish", "horizon": "Swing", "overrides": {}},
        pattern="fixed_time", enabled=False, days_of_week=[0, 1, 2, 3, 4], fire_time="09:00",
    )
    base.update(over)
    return base


def _legacy_options(version):
    """The pre-persisted_result format: ScanResult.model_dump_json(), no fields_unavailable."""
    return json.dumps({"scan_id": "s1", "timestamp": "2026-12-01T15:00:00Z", "schema_version": version,
                       "candidates": [OPT_CARD, OPT_CARD_2], "rejected": []})


def _persisted_options(version):
    blob = {"scan_id": "s1", "candidates": [OPT_CARD, OPT_CARD_2], "rejected": []}
    if version is not None:
        blob["schema_version"] = version
    return json.dumps(persisted_result(blob), allow_nan=False)


def _row(*, mode="options", status="success", error=None, result_json=None, fired_at=NOW,
         entry_id="sched-e1", run_id=None):
    return ScheduledScanRunModel(id=run_id or str(uuid.uuid4()), schedule_entry_id=entry_id, mode=mode,
                                 fired_at=fired_at, status=status, error=error, result_json=result_json)


# ── D5: trusted_result ───────────────────────────────────────────────────────

@pytest.mark.parametrize("fmt", [_legacy_options, _persisted_options])
def test_options_only_the_current_schema_version_is_trusted_in_either_format(fmt):
    assert SCAN_RESULT_SCHEMA_VERSION == 3
    assert view.trusted_result(fmt(None), "options") is None          # unstamped
    assert view.trusted_result(fmt(2), "options") is None
    assert view.trusted_result(fmt(1), "options") is None
    trusted = view.trusted_result(fmt(3), "options")
    assert isinstance(trusted, dict) and len(trusted["candidates"]) == 2


def test_options_version_that_is_not_an_int_is_unavailable():
    for bad in ('"3"', "true", "3.5", "[3]"):
        raw = '{"candidates": [], "schema_version": %s}' % bad
        assert view.trusted_result(raw, "options") is None, bad


def test_stocks_only_the_persisted_result_format_is_trusted():
    legacy = json.dumps({"candidates": [STK_CARD], "rejected": []})
    assert view.trusted_result(legacy, "stocks") is None
    current = json.dumps(persisted_result({"candidates": [STK_CARD], "rejected": []}))
    assert view.trusted_result(current, "stocks")["candidates"][0]["symbol"] == "MSFT"
    # fields_unavailable must be the list persisted_result writes
    assert view.trusted_result(json.dumps({"candidates": [], "fields_unavailable": None}), "stocks") is None


@pytest.mark.parametrize("raw", [None, "", "{not json", "[1, 2]", '"text"', "42",
                                 '{"schema_version": 3, "fields_unavailable": [], "candidates": {"a": 1}}',
                                 '{"schema_version": 3, "fields_unavailable": [], "candidates": null}',
                                 '{"schema_version": 3, "fields_unavailable": []}'])
def test_damaged_json_or_non_list_candidates_is_unavailable(raw):
    assert view.trusted_result(raw, "options") is None
    assert view.trusted_result(raw, "stocks") is None


def test_unknown_mode_is_never_trusted():
    assert view.trusted_result(_persisted_options(3), "unknown") is None


# ── run_summary / run_detail ─────────────────────────────────────────────────

def test_trusted_success_summary_has_the_job_shape_plus_origin():
    row = _row(result_json=_persisted_options(3), fired_at=NOW - timedelta(hours=1))
    s = view.run_summary(row, _entry(), now=NOW)
    assert s == {
        "id": row.id, "entry_id": "sched-e1", "profile_id": "p1", "profile_name": "My profile",
        "mode": "options", "status": "succeeded", "created_at": None, "started_at": None,
        "finished_at": (NOW - timedelta(hours=1)).isoformat(), "error": None,
        "candidate_count": 2, "status_counts": {"PASS": 1, "CAUTION": 1, "REJECT": 0},
        "regime": "Bull", "summary": "Bullish Swing", "stale": False,
        "result_unavailable": False, "origin": "schedule",
    }
    # same keys as a phone job summary
    assert set(s) == set(store.to_summary(_phone_job_model()))


def _phone_job_model():
    from app.models.scan_job import ScanJob
    return ScanJob(id="a" * 32, entry_id="sched-e1", profile_id="p", profile_name="n", mode="options",
                   status="queued", created_at=NOW, candidate_count=0)


def test_phone_job_summary_gains_origin_and_result_unavailable():
    s = store.to_summary(_phone_job_model())
    assert s["origin"] == "phone" and s["result_unavailable"] is False


def test_trusted_success_from_an_earlier_new_york_day_is_stale():
    row = _row(result_json=_persisted_options(3), fired_at=NOW - timedelta(days=1))
    assert view.run_summary(row, _entry(), now=NOW)["stale"] is True


@pytest.mark.parametrize("result_json", [
    _legacy_options(None), _legacy_options(2), _persisted_options(None), _persisted_options(2),
    "{damaged", None, '{"schema_version": 3, "fields_unavailable": [], "candidates": "x"}',
])
def test_untrusted_options_result_is_unavailable_never_zeros(result_json):
    row = _row(result_json=result_json, fired_at=NOW - timedelta(days=3))     # would be stale if trusted
    s = view.run_summary(row, _entry(), now=NOW)
    assert s["status"] == "succeeded"
    assert {k: s[k] for k in UNAVAILABLE} == UNAVAILABLE
    d = view.run_detail(row, _entry(), now=NOW)
    assert d["candidates"] == [] and {k: d[k] for k in UNAVAILABLE} == UNAVAILABLE


def test_legacy_stocks_result_is_unavailable_and_persisted_one_is_shown():
    legacy = _row(mode="stocks", result_json=json.dumps({"candidates": [STK_CARD], "rejected": []}))
    s = view.run_summary(legacy, _entry(mode="stocks"), now=NOW)
    assert {k: s[k] for k in UNAVAILABLE} == UNAVAILABLE
    assert view.run_detail(legacy, _entry(mode="stocks"), now=NOW)["candidates"] == []
    current = _row(mode="stocks", result_json=json.dumps(persisted_result({"candidates": [STK_CARD]})))
    d = view.run_detail(current, _entry(mode="stocks"), now=NOW)
    assert d["result_unavailable"] is False and d["candidate_count"] == 1
    assert d["status_counts"] == {"PASS": 1, "CAUTION": 0, "REJECT": 0} and d["regime"] == "Bear"
    assert d["candidates"] == [{
        "symbol": "MSFT", "price": 410.0, "score": 77, "status": "PASS", "regime_alignment": "Diverging",
        "iv_rank": None, "event_days": 3, "event_label": "dividend", "event_veto": True, "reward_risk": 1.8,
        "order_hint": {"state": "not_phone", "code": None, "text": "not from the phone"}}]


def test_detail_candidates_of_a_trusted_options_run():
    row = _row(result_json=_legacy_options(3))
    d = view.run_detail(row, _entry(), now=NOW)
    assert d["candidates"][0] == {
        "symbol": "AAPL", "price": 190.5, "score": 81, "status": "CAUTION", "regime_alignment": "Aligned",
        "iv_rank": 42, "event_days": 30, "event_label": "earnings", "event_veto": False, "reward_risk": 2.4,
        # OPT_CARD stores no direction: only a Bullish card can be ordered
        "order_hint": {"state": "blocked", "code": "bearish", "text": "blocked: Bearish setups are not "
                       "validated yet, so no opening order is placed for them."}}
    assert d["candidate_count"] == len(d["candidates"]) == 2


def test_each_card_value_is_type_checked():
    bad = {"symbol": "aapl; rm -rf", "price": float("nan"), "stockScore": float("inf"),
           "finalStatus": "PENDING", "sentiment": {"alignment": "A" * 500},
           "contractDetails": {"ivRank": "42"}, "nextEventDays": True, "nextEventLabel": 7,
           "earningsVeto": "no", "rrRatio": -float("inf")}
    raw = json.dumps({"schema_version": 3, "fields_unavailable": [], "candidates": [bad, OPT_CARD, "junk"]},
                     allow_nan=True)
    d = view.run_detail(_row(result_json=raw), _entry(), now=NOW)
    # a bad symbol keeps its card (symbol None) so the card list matches candidate_count
    assert d["candidate_count"] == len(d["candidates"]) == 2
    first = d["candidates"][0]
    assert first["symbol"] is None and first["price"] is None and first["score"] is None
    assert first["status"] is None and first["iv_rank"] is None and first["event_days"] is None
    assert first["event_label"] is None and first["event_veto"] is None and first["reward_risk"] is None
    assert first["regime_alignment"] == "A" * view.LABEL_MAX
    assert d["candidates"][1]["symbol"] == "AAPL"
    json.dumps(d, allow_nan=False)                        # nothing non-finite left in the response


# ── D4: fixed error codes ────────────────────────────────────────────────────

@pytest.mark.parametrize("stored, code", [
    ("scan_failed", "scan_failed"), (LEGACY_CAP, "legacy_cap_units"), (SECRET, "scan_failed"),
    ("legacy_cap_units", "scan_failed"), (None, "scan_failed"), ("", "scan_failed"),
])
def test_error_run_shows_only_a_fixed_code(stored, code):
    row = _row(status="error", error=stored)
    s = view.run_summary(row, _entry(), now=NOW)
    assert s["status"] == "failed" and s["error"] == code
    assert s["candidate_count"] is None and s["status_counts"] is None and s["stale"] is False
    d = view.run_detail(row, _entry(), now=NOW)
    assert d["candidates"] == []
    assert "Traceback" not in json.dumps(d) and "tok_live" not in json.dumps(d)


def test_mode_unknown_error_row_falls_back_to_the_entry_mode():
    row = _row(mode="unknown", status="error", error="scan_failed")
    assert view.run_summary(row, _entry(mode="stocks"), now=NOW)["mode"] == "stocks"
    assert view.run_summary(row, _entry(mode="weird"), now=NOW) is None
    assert view.run_detail(row, _entry(mode="weird"), now=NOW) is None
    # a known row mode wins over the entry's
    assert view.run_summary(_row(mode="options", status="error"), _entry(mode="stocks"), now=NOW)["mode"] == "options"


# ── D3: ordering ─────────────────────────────────────────────────────────────

def _phone(status="succeeded", finished=None):
    return {"id": "a" * 32, "origin": "phone", "status": status,
            "finished_at": finished.isoformat() if finished else None}


def _sched(fired):
    return {"id": "r", "origin": "schedule", "status": "succeeded", "finished_at": fired.isoformat()}


def test_order_live_phone_job_is_newest():
    for live in ("queued", "running"):
        assert [r["origin"] for r in view.order_runs(_phone(live), _sched(NOW + timedelta(days=1)))] == \
            ["phone", "schedule"]


def test_order_later_finish_wins_either_way_and_a_tie_puts_the_phone_first():
    early, late = NOW - timedelta(minutes=5), NOW
    assert [r["origin"] for r in view.order_runs(_phone(finished=late), _sched(early))] == ["phone", "schedule"]
    assert [r["origin"] for r in view.order_runs(_phone(finished=early), _sched(late))] == ["schedule", "phone"]
    assert [r["origin"] for r in view.order_runs(_phone("failed", late), _sched(late))] == ["phone", "schedule"]
    # microseconds compare as times, not as text
    a = datetime(2026, 12, 8, 15, 0, 0, tzinfo=timezone.utc)
    b = datetime(2026, 12, 8, 15, 0, 0, 500000, tzinfo=timezone.utc)
    assert [r["origin"] for r in view.order_runs(_phone(finished=a), _sched(b))] == ["schedule", "phone"]


def test_order_with_only_one_kind_or_none():
    assert [r["origin"] for r in view.order_runs(_phone(finished=NOW), None)] == ["phone"]
    assert [r["origin"] for r in view.order_runs(None, _sched(NOW))] == ["schedule"]
    assert view.order_runs(None, None) == []


# ── store reads and the router ───────────────────────────────────────────────

@pytest.fixture
async def env(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'runs.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(ScanJobBase.metadata.create_all)
        await conn.run_sync(ScheduledScanRunBase.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    ids = []

    def add_entry(**kw):
        e = _entry(**kw)
        scan_schedule_store.upsert(e)
        ids.append(e["id"])
        return e["id"]

    async def add_run(**kw):
        row = _row(**kw)
        async with factory() as db:
            db.add(row)
            await db.commit()
        return row.id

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
    e.factory, e.add_entry, e.add_run, e.client = factory, add_entry, add_run, client
    yield e
    await client.aclose()
    for i in ids:
        scan_schedule_store.delete(i)
    await engine.dispose()


async def _phone_job(env, entry_id, *, finished_at=None, live=False):
    async with env.factory() as db:
        job = await store.create_job(db, entry_id=entry_id, profile_id="p1", profile_name="My profile",
                                     mode="options", now=(finished_at or NOW) - timedelta(minutes=2))
        if not live:
            await store.mark_running(db, job["id"], now=finished_at - timedelta(minutes=1))
            await store.finish_job(db, job["id"], status="succeeded",
                                   result=json.loads(_persisted_options(3)), now=finished_at)
    return job["id"]


async def test_store_reads_latest_per_entry_and_by_id(env):
    old = await env.add_run(entry_id="A", fired_at=NOW - timedelta(hours=2))
    new = await env.add_run(entry_id="A", fired_at=NOW)
    b = await env.add_run(entry_id="B", fired_at=NOW - timedelta(days=1))
    async with env.factory() as db:
        latest = await latest_scheduled_scan_runs(db, ["A", "B", "C"])
        assert {k: v.id for k, v in latest.items()} == {"A": new, "B": b}
        assert await latest_scheduled_scan_runs(db, []) == {}
        assert (await get_scheduled_scan_run(db, old)).id == old
        assert await get_scheduled_scan_run(db, str(uuid.uuid4())) is None


async def test_store_latest_breaks_a_fired_at_tie_by_id(env):
    lo = "00000000-0000-4000-8000-000000000000"
    hi = "ffffffff-ffff-4fff-bfff-ffffffffffff"
    await env.add_run(entry_id="T", fired_at=NOW, run_id=lo)
    await env.add_run(entry_id="T", fired_at=NOW, run_id=hi)
    async with env.factory() as db:
        assert (await latest_scheduled_scan_runs(db, ["T"]))["T"].id == hi


async def test_list_keeps_jobs_and_last_by_entry_and_adds_runs_by_entry(env):
    eid = env.add_entry(entry_id="sched-list")
    job = await _phone_job(env, eid, finished_at=NOW - timedelta(minutes=5))
    run = await env.add_run(entry_id=eid, fired_at=NOW, result_json=_persisted_options(3))
    body = (await env.client.get("/api/scan-jobs")).json()
    assert [j["id"] for j in body["jobs"]] == [job]
    assert body["lastByEntry"][eid]["id"] == job and body["lastByEntry"][eid]["origin"] == "phone"
    runs = body["runsByEntry"][eid]
    assert [(r["origin"], r["id"]) for r in runs] == [("schedule", run), ("phone", job)]
    assert runs[0]["candidate_count"] == 2 and runs[0]["result_unavailable"] is False


async def test_list_live_phone_job_is_first_even_if_the_schedule_finished_later(env):
    eid = env.add_entry(entry_id="sched-live")
    job = await _phone_job(env, eid, live=True)
    await env.add_run(entry_id=eid, fired_at=NOW + timedelta(hours=1), result_json=_persisted_options(3))
    runs = (await env.client.get("/api/scan-jobs")).json()["runsByEntry"][eid]
    assert [r["origin"] for r in runs] == ["phone", "schedule"] and runs[0]["id"] == job


async def test_list_tie_and_later_phone_finish_put_the_phone_first(env):
    tie = env.add_entry(entry_id="sched-tie")
    await _phone_job(env, tie, finished_at=NOW)
    await env.add_run(entry_id=tie, fired_at=NOW)
    later = env.add_entry(entry_id="sched-later")
    await _phone_job(env, later, finished_at=NOW)
    await env.add_run(entry_id=later, fired_at=NOW - timedelta(seconds=1))
    body = (await env.client.get("/api/scan-jobs")).json()["runsByEntry"]
    assert [r["origin"] for r in body[tie]] == ["phone", "schedule"]
    assert [r["origin"] for r in body[later]] == ["phone", "schedule"]


async def test_list_only_one_kind_none_and_a_deleted_entry(env):
    only_sched = env.add_entry(entry_id="sched-only")
    only_phone = env.add_entry(entry_id="phone-only")
    nothing = env.add_entry(entry_id="nothing-yet")
    run = await env.add_run(entry_id=only_sched, fired_at=NOW)
    job = await _phone_job(env, only_phone, finished_at=NOW)
    gone = await env.add_run(entry_id="deleted-entry", fired_at=NOW)
    body = (await env.client.get("/api/scan-jobs")).json()["runsByEntry"]
    assert [r["id"] for r in body[only_sched]] == [run]
    assert [r["id"] for r in body[only_phone]] == [job]
    assert body[nothing] == []
    assert "deleted-entry" not in body and gone not in json.dumps(body)
    assert (await env.client.get(f"/api/scan-jobs/scheduled/{gone}")).status_code == 404


async def test_list_never_carries_raw_error_text(env):
    eid = env.add_entry(entry_id="sched-err")
    await env.add_run(entry_id=eid, mode="unknown", status="error", error=SECRET)
    raw = (await env.client.get("/api/scan-jobs")).text
    assert "Traceback" not in raw and "tok_live" not in raw
    run = json.loads(raw)["runsByEntry"][eid][0]
    assert run["error"] == "scan_failed" and run["mode"] == "options" and run["status"] == "failed"


async def test_detail_returns_the_summary_plus_sanitised_candidates(env):
    eid = env.add_entry(entry_id="sched-detail")
    run = await env.add_run(entry_id=eid, fired_at=NOW, result_json=_persisted_options(3))
    r = await env.client.get(f"/api/scan-jobs/scheduled/{run}")
    assert r.status_code == 200
    d = r.json()
    assert d["id"] == run and d["origin"] == "schedule" and d["status"] == "succeeded"
    assert [c["symbol"] for c in d["candidates"]] == ["AAPL", "MSFT"]
    assert "result" not in d and "result_json" not in d and "fields_unavailable" not in r.text


async def test_detail_of_an_old_schema_run_is_unavailable(env):
    eid = env.add_entry(entry_id="sched-old")
    run = await env.add_run(entry_id=eid, fired_at=NOW, result_json=_legacy_options(2))
    d = (await env.client.get(f"/api/scan-jobs/scheduled/{run}")).json()
    assert d["candidates"] == [] and {k: d[k] for k in UNAVAILABLE} == UNAVAILABLE


async def test_detail_error_run_shows_the_code_only(env):
    eid = env.add_entry(entry_id="sched-detail-err")
    cap = await env.add_run(entry_id=eid, status="error", error=LEGACY_CAP)
    raw = await env.add_run(entry_id=eid, status="error", error=SECRET)
    assert (await env.client.get(f"/api/scan-jobs/scheduled/{cap}")).json()["error"] == "legacy_cap_units"
    r = await env.client.get(f"/api/scan-jobs/scheduled/{raw}")
    assert r.json()["error"] == "scan_failed" and "Traceback" not in r.text and "tok_live" not in r.text


async def test_detail_with_an_unresolvable_mode_is_404(env):
    eid = env.add_entry(entry_id="sched-weird", mode="weird")
    run = await env.add_run(entry_id=eid, mode="unknown", status="error", error="scan_failed")
    assert (await env.client.get(f"/api/scan-jobs/scheduled/{run}")).status_code == 404


async def test_detail_bad_run_ids_are_404(env):
    eid = env.add_entry(entry_id="sched-bad-id")
    run = await env.add_run(entry_id=eid, fired_at=NOW)
    assert (await env.client.get(f"/api/scan-jobs/scheduled/{run}")).status_code == 200
    for bad in (run.upper(), run.replace("-", ""), run + "0", "x", "a" * 32, run[:-1], f" {run}",
                str(uuid.uuid4())):
        assert (await env.client.get(f"/api/scan-jobs/scheduled/{bad}")).status_code == 404, bad
