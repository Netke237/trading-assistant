"""MOBILE-P2-SCAN-JOBS T3: job runner, /api/scan-jobs router and Telegram notice."""
from __future__ import annotations

import asyncio
import inspect
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.database as dbmod
from app.database import get_db
from app.models.push_subscription import PushBase, PushSubscription
from app.models.scan_job import ScanJob, ScanJobBase
from app.models.scheduled_scan_run import ScheduledScanRunBase
from app.schemas import ScanResult
from app.services import scan_job_runner as runner
from app.services import scan_job_store as store
from app.services import scan_schedule_scheduler as sss
from app.services.scan_schedule_store import scan_schedule_store

SECRET_TOKEN = "tok_live_9f8e7d6c5b4a39281706"


def _entry(entry_id="job-e1", **over):
    base = dict(
        id=entry_id, label="Swing <bulls>", mode="options", profile_id="p1", profile_name="My profile",
        profile_synced_at="2026-01-01T00:00:00Z",
        resolved_request={"universe": ["AAPL"], "direction": "Bullish", "horizon": "Swing", "overrides": {}},
        pattern="fixed_time", enabled=False, days_of_week=[0, 1, 2, 3, 4], fire_time="09:00",
    )
    base.update(over)
    return base


def _result(n=0):
    return ScanResult(scan_id="s1", timestamp="2026-12-06T15:00:00Z", candidates=[], rejected=[])


@pytest.fixture
async def env(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'jobs.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(ScanJobBase.metadata.create_all)
        await conn.run_sync(PushBase.metadata.create_all)
        # GET /api/scan-jobs also reads each listed entry's latest scheduled run (MOBILE-SCHEDULED-RESULTS)
        await conn.run_sync(ScheduledScanRunBase.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(dbmod, "AsyncSessionLocal", factory)
    monkeypatch.setattr(sss, "_SCHEDULED_SCAN_SEMAPHORE", asyncio.Semaphore(1))
    runner._tasks.clear()

    sent = []

    async def _notify(subject, plain, html_body):
        sent.append((subject, plain, html_body))
        return True

    import app.services.notifications.dispatch as dispatch
    monkeypatch.setattr(dispatch, "notify_enabled_channels", _notify)

    ids = []

    def add_entry(**over):
        e = _entry(**over)
        scan_schedule_store.upsert(e)
        ids.append(e["id"])
        return e["id"]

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
    e.factory, e.sent, e.add_entry, e.client = factory, sent, add_entry, client
    yield e
    for t in list(runner._tasks.values()):
        t.cancel()
    await asyncio.gather(*runner._tasks.values(), return_exceptions=True)
    await client.aclose()
    for i in ids:
        scan_schedule_store.delete(i)
    await engine.dispose()


async def _wait_status(factory, job_id, wanted, timeout=5):
    deadline = asyncio.get_event_loop().time() + timeout
    while True:
        async with factory() as db:
            job = await store.get_job(db, job_id)
        if job and job["status"] in wanted:
            return job
        assert asyncio.get_event_loop().time() < deadline, (job, wanted)
        await asyncio.sleep(0.02)


def _fake_core(monkeypatch, *, result=None, exc=None, gate=None, calls=None):
    import app.routers.scan as scan_module

    async def core(req, db, previous_result=None):
        if calls is not None:
            calls.append(req)
        if gate is not None:
            await gate.wait()
        if exc is not None:
            raise exc
        return result or _result()

    monkeypatch.setattr(scan_module, "_execute_scan_core", core)


# ── start / success ──────────────────────────────────────────────────────────

async def test_start_returns_202_and_job_runs_to_succeeded(env, monkeypatch):
    _fake_core(monkeypatch)
    eid = env.add_entry()
    r = await env.client.post("/api/scan-jobs", json={"entry_id": eid})
    assert r.status_code == 202
    body = r.json()
    assert body["status"] == "queued" and body["entry_id"] == eid and body["summary"] == "Bullish Swing"
    job = await _wait_status(env.factory, body["id"], {"succeeded"})
    assert job["candidate_count"] == 0 and job["finished_at"]
    task = runner._tasks.get(body["id"])
    if task is not None:
        await asyncio.wait_for(task, 5)                      # notice and retention finish, then it is dropped
    await asyncio.sleep(0)
    assert body["id"] not in runner._tasks


async def test_start_unknown_entry_is_404_and_ignores_enabled_flag(env, monkeypatch):
    _fake_core(monkeypatch)
    assert (await env.client.post("/api/scan-jobs", json={"entry_id": "nope"})).status_code == 404
    eid = env.add_entry(enabled=False)          # a disabled entry is phone/manual only: it runs
    assert (await env.client.post("/api/scan-jobs", json={"entry_id": eid})).status_code == 202


async def test_job_does_not_touch_last_scan_globals_or_auto_trader(env, monkeypatch):
    import app.routers.scan as scan_module
    import app.routers.stock_scan as stock_module
    before = (scan_module._last_request, scan_module._last_result)
    stock_before = (stock_module._last_stock_request, stock_module._last_stock_result)

    async def boom(*a, **k):
        raise AssertionError("a phone job must never call the manual scan endpoint")

    monkeypatch.setattr(scan_module, "run_scan", boom)
    monkeypatch.setattr(stock_module, "run_stock_scan", boom)
    _fake_core(monkeypatch)
    eid = env.add_entry()
    r = await env.client.post("/api/scan-jobs", json={"entry_id": eid})
    await _wait_status(env.factory, r.json()["id"], {"succeeded"})
    assert (scan_module._last_request, scan_module._last_result) == before
    assert (stock_module._last_stock_request, stock_module._last_stock_result) == stock_before


async def test_runner_runs_core_with_trigger_scheduled(env, monkeypatch):
    seen = []
    import app.services.scan_report_lifecycle as lifecycle
    real = lifecycle.run_reported_scan

    async def spy(request, *, category, trigger, callback, response=None):
        seen.append((category, trigger))
        return await real(request, category=category, trigger=trigger, callback=callback, response=response)

    monkeypatch.setattr(runner, "run_reported_scan", spy)
    _fake_core(monkeypatch)
    eid = env.add_entry()
    r = await env.client.post("/api/scan-jobs", json={"entry_id": eid})
    await _wait_status(env.factory, r.json()["id"], {"succeeded"})
    assert seen == [("options", "scheduled")]


# ── 409 ──────────────────────────────────────────────────────────────────────

async def test_two_concurrent_starts_give_one_job_and_409_with_existing_id(env, monkeypatch):
    gate = asyncio.Event()
    _fake_core(monkeypatch, gate=gate)
    eid = env.add_entry()
    a, b = await asyncio.gather(
        env.client.post("/api/scan-jobs", json={"entry_id": eid}),
        env.client.post("/api/scan-jobs", json={"entry_id": eid}),
    )
    assert sorted([a.status_code, b.status_code]) == [202, 409]
    ok, dup = (a, b) if a.status_code == 202 else (b, a)
    assert dup.json()["detail"]["existing_id"] == ok.json()["id"]
    async with env.factory() as db:
        rows = (await db.execute(select(ScanJob))).scalars().all()
    assert len(rows) == 1
    gate.set()
    await _wait_status(env.factory, ok.json()["id"], {"succeeded"})
    # once it is finished the entry can start again
    assert (await env.client.post("/api/scan-jobs", json={"entry_id": eid})).status_code == 202


# ── queued / running / cancel ────────────────────────────────────────────────

async def test_job_is_queued_while_the_shared_semaphore_is_held_then_runs(env, monkeypatch):
    calls = []
    _fake_core(monkeypatch, calls=calls)
    eid = env.add_entry()
    sem = sss._SCHEDULED_SCAN_SEMAPHORE
    await sem.acquire()                                     # a scheduled scan is running
    r = await env.client.post("/api/scan-jobs", json={"entry_id": eid})
    jid = r.json()["id"]
    await asyncio.sleep(0.1)
    async with env.factory() as db:
        assert (await store.get_job(db, jid))["status"] == "queued"
    assert calls == []
    sem.release()
    await _wait_status(env.factory, jid, {"succeeded"})
    assert len(calls) == 1


async def test_cancel_running_job(env, monkeypatch):
    gate = asyncio.Event()
    _fake_core(monkeypatch, gate=gate)
    eid = env.add_entry()
    jid = (await env.client.post("/api/scan-jobs", json={"entry_id": eid})).json()["id"]
    await _wait_status(env.factory, jid, {"running"})
    r = await env.client.post(f"/api/scan-jobs/{jid}/cancel")
    assert r.status_code == 200
    assert r.json()["status"] == "cancelled" and r.json()["error"] == "cancelled"
    await asyncio.sleep(0.05)
    assert jid not in runner._tasks


async def test_cancel_queued_job_never_runs_the_core(env, monkeypatch):
    calls = []
    _fake_core(monkeypatch, calls=calls)
    eid = env.add_entry()
    sem = sss._SCHEDULED_SCAN_SEMAPHORE
    await sem.acquire()
    jid = (await env.client.post("/api/scan-jobs", json={"entry_id": eid})).json()["id"]
    r = await env.client.post(f"/api/scan-jobs/{jid}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    sem.release()
    await asyncio.sleep(0.1)
    assert calls == []
    async with env.factory() as db:
        assert (await store.get_job(db, jid))["status"] == "cancelled"


async def test_cancel_live_row_with_no_task_sets_cancelled(env):
    async with env.factory() as db:
        job = await store.create_job(db, entry_id="ghost", profile_id="p", profile_name="n", mode="options")
        await store.mark_running(db, job["id"])
    assert job["id"] not in runner._tasks
    r = await env.client.post(f"/api/scan-jobs/{job['id']}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled" and r.json()["error"] == "cancelled"


async def test_cancel_finished_unknown_and_malformed(env, monkeypatch):
    _fake_core(monkeypatch)
    eid = env.add_entry()
    jid = (await env.client.post("/api/scan-jobs", json={"entry_id": eid})).json()["id"]
    await _wait_status(env.factory, jid, {"succeeded"})
    assert (await env.client.post(f"/api/scan-jobs/{jid}/cancel")).status_code == 409
    assert (await env.client.post(f"/api/scan-jobs/{'0' * 32}/cancel")).status_code == 404
    assert (await env.client.post("/api/scan-jobs/not-an-id/cancel")).status_code == 404


# ── restart recovery ─────────────────────────────────────────────────────────

async def test_recover_interrupted_marks_queued_and_running_only(env):
    async with env.factory() as db:
        q = await store.create_job(db, entry_id="q", profile_id="p", profile_name="n", mode="options")
        r = await store.create_job(db, entry_id="r", profile_id="p", profile_name="n", mode="options")
        await store.mark_running(db, r["id"])
        d = await store.create_job(db, entry_id="d", profile_id="p", profile_name="n", mode="options")
        await store.mark_running(db, d["id"])
        await store.finish_job(db, d["id"], status="succeeded", result={"candidates": []})
    assert await runner.recover_interrupted_jobs() == 2
    async with env.factory() as db:
        for jid in (q["id"], r["id"]):
            job = await store.get_job(db, jid)
            assert job["status"] == "interrupted" and job["error"] == "interrupted" and job["finished_at"]
        assert (await store.get_job(db, d["id"]))["status"] == "succeeded"


def test_lifespan_recovers_jobs_next_to_scan_reports():
    import app.main as main
    src = inspect.getsource(main.lifespan)
    assert "recover_interrupted_jobs" in src
    assert src.index("recover_interrupted()") < src.index("recover_interrupted_jobs")


def test_router_is_registered_on_the_app():
    from tests.route_inventory import iter_api_routes
    from app.main import create_app
    pairs = {(m, r.path) for r in iter_api_routes(create_app().routes) for m in r.methods}
    assert {("POST", "/api/scan-jobs"), ("GET", "/api/scan-jobs"), ("GET", "/api/scan-jobs/{job_id}"),
            ("POST", "/api/scan-jobs/{job_id}/cancel"), ("GET", "/api/scan-jobs/entries")} <= pairs


# ── notification ─────────────────────────────────────────────────────────────

async def test_success_notice_through_notify_enabled_channels_escaped(env, monkeypatch):
    _fake_core(monkeypatch)
    eid = env.add_entry()
    jid = (await env.client.post("/api/scan-jobs", json={"entry_id": eid})).json()["id"]
    await _wait_status(env.factory, jid, {"succeeded"})
    await asyncio.sleep(0.05)
    assert len(env.sent) == 1
    subject, plain, html_body = env.sent[0]
    assert plain == "Scan done: 0 candidates, Bullish Swing"
    assert html_body == "<b>Scan done</b>\nScan done: 0 candidates, Bullish Swing"


async def test_notice_html_is_escaped(env):
    job = {"id": "x", "status": "succeeded", "candidate_count": 1, "summary": "<b>x</b> & y", "profile_name": "p"}
    await runner._notify(job)
    assert env.sent[0][1] == "Scan done: 1 candidate, <b>x</b> & y"
    assert env.sent[0][2] == "<b>Scan done</b>\nScan done: 1 candidate, &lt;b&gt;x&lt;/b&gt; &amp; y"


async def test_notification_failure_never_changes_job_status(env, monkeypatch):
    import app.services.notifications.dispatch as dispatch

    async def broken(*a, **k):
        raise RuntimeError("telegram down")

    monkeypatch.setattr(dispatch, "notify_enabled_channels", broken)
    _fake_core(monkeypatch)
    eid = env.add_entry()
    jid = (await env.client.post("/api/scan-jobs", json={"entry_id": eid})).json()["id"]
    job = await _wait_status(env.factory, jid, {"succeeded", "failed"})
    await asyncio.sleep(0.05)
    async with env.factory() as db:
        assert (await store.get_job(db, jid))["status"] == "succeeded"
    assert job["status"] == "succeeded"


async def test_exception_text_appears_nowhere(env, monkeypatch):
    _fake_core(monkeypatch, exc=RuntimeError(f"auth failed with {SECRET_TOKEN}"))
    eid = env.add_entry()
    jid = (await env.client.post("/api/scan-jobs", json={"entry_id": eid})).json()["id"]
    job = await _wait_status(env.factory, jid, {"failed"})
    await asyncio.sleep(0.05)
    assert job["error"] == "scan_failed"
    async with env.factory() as db:
        row = (await db.execute(select(ScanJob))).scalars().one()
    blob = json.dumps({c.name: str(getattr(row, c.name)) for c in ScanJob.__table__.columns})
    assert SECRET_TOKEN not in blob
    for path in ("/api/scan-jobs", f"/api/scan-jobs/{jid}", "/api/scan-jobs/entries"):
        assert SECRET_TOKEN not in (await env.client.get(path)).text
    assert len(env.sent) == 1
    assert SECRET_TOKEN not in " ".join(env.sent[0])
    assert env.sent[0][1].startswith("Scan failed: ")


def _enable_push(env, monkeypatch, *, send=None):
    from app.services import push
    pushed = []

    def fake_send(info, payload, vapid):
        pushed.append(payload)
        return 201

    monkeypatch.setattr(push, "vapid_config", lambda: ("pub", "priv", "mailto:x@example.test"))
    monkeypatch.setattr(push, "_http_send", send or fake_send)
    monkeypatch.setattr(push, "_resolve", lambda host: ["34.120.1.1"])
    return pushed


async def _add_subscription(env):
    async with env.factory() as db:
        db.add(PushSubscription(id="c" * 32, endpoint="https://fcm.googleapis.com/fcm/send/x",
                                p256dh="p", auth="a"))
        await db.commit()


async def test_push_payload_for_a_failed_job_never_carries_exception_text(env, monkeypatch):
    pushed = _enable_push(env, monkeypatch)
    await _add_subscription(env)
    _fake_core(monkeypatch, exc=RuntimeError(f"auth failed with {SECRET_TOKEN}"))
    eid = env.add_entry()
    jid = (await env.client.post("/api/scan-jobs", json={"entry_id": eid})).json()["id"]
    await _wait_status(env.factory, jid, {"failed"})
    await asyncio.sleep(0.1)
    assert len(pushed) == 1
    assert SECRET_TOKEN not in pushed[0]
    data = json.loads(pushed[0])
    assert data["body"] == env.sent[0][1] and data["title"] == env.sent[0][0]      # same fixed text as Telegram
    assert data["url"] == f"#/scan/{jid}"
    assert set(data) == {"title", "body", "url"}


async def test_push_payload_for_a_succeeded_job_has_counts_and_label_only(env, monkeypatch):
    pushed = _enable_push(env, monkeypatch)
    await _add_subscription(env)
    _fake_core(monkeypatch)
    eid = env.add_entry()
    jid = (await env.client.post("/api/scan-jobs", json={"entry_id": eid})).json()["id"]
    await _wait_status(env.factory, jid, {"succeeded"})
    await asyncio.sleep(0.1)
    assert json.loads(pushed[0])["body"] == "Scan done: 0 candidates, Bullish Swing"


async def test_push_failure_never_changes_job_status_and_telegram_still_sent(env, monkeypatch):
    def broken(info, payload, vapid):
        raise RuntimeError("push service down")

    _enable_push(env, monkeypatch, send=broken)
    await _add_subscription(env)
    _fake_core(monkeypatch)
    eid = env.add_entry()
    jid = (await env.client.post("/api/scan-jobs", json={"entry_id": eid})).json()["id"]
    await _wait_status(env.factory, jid, {"succeeded"})
    await asyncio.sleep(0.1)
    async with env.factory() as db:
        assert (await store.get_job(db, jid))["status"] == "succeeded"
    assert len(env.sent) == 1


async def test_push_crash_in_the_sender_itself_is_swallowed(env, monkeypatch):
    from app.services import push

    async def crash(*a, **k):
        raise RuntimeError("db gone")

    monkeypatch.setattr(push, "send_to_all", crash)
    _fake_core(monkeypatch)
    eid = env.add_entry()
    jid = (await env.client.post("/api/scan-jobs", json={"entry_id": eid})).json()["id"]
    job = await _wait_status(env.factory, jid, {"succeeded", "failed"})
    await asyncio.sleep(0.05)
    assert job["status"] == "succeeded" and len(env.sent) == 1


async def test_cancelled_job_sends_no_push(env, monkeypatch):
    pushed = _enable_push(env, monkeypatch)
    await _add_subscription(env)
    from app.services import push
    await runner._notify({"id": "x", "status": "cancelled", "candidate_count": 0, "summary": None, "profile_name": "p"})
    assert pushed == [] and env.sent == []


async def test_legacy_cap_units_uses_its_fixed_code_and_message(env, monkeypatch):
    calls = []
    _fake_core(monkeypatch, calls=calls)
    eid = env.add_entry(resolved_request={"universe": ["AAPL"], "direction": "Bullish", "horizon": "Swing",
                                          "overrides": {}, "min_cap_usd": 5.0})
    jid = (await env.client.post("/api/scan-jobs", json={"entry_id": eid})).json()["id"]
    job = await _wait_status(env.factory, jid, {"failed"})
    await asyncio.sleep(0.05)
    assert job["error"] == "legacy_cap_units" and calls == []
    assert "Re-save the Search Profile" in env.sent[0][1]


# ── retention ────────────────────────────────────────────────────────────────

async def test_retention_runs_after_each_finished_job(env, monkeypatch):
    now = datetime.now(timezone.utc)
    async with env.factory() as db:
        for i in range(30):
            j = await store.create_job(db, entry_id=f"old{i}", profile_id="p", profile_name="n", mode="options")
            await store.finish_job(db, j["id"], status="succeeded", result={"candidates": []},
                                   now=now - timedelta(hours=i + 1))
    _fake_core(monkeypatch)
    eid = env.add_entry()
    jid = (await env.client.post("/api/scan-jobs", json={"entry_id": eid})).json()["id"]
    await _wait_status(env.factory, jid, {"succeeded"})
    await asyncio.sleep(0.1)
    async with env.factory() as db:
        rows = (await db.execute(select(ScanJob))).scalars().all()
    assert len(rows) == 30 and jid in {r.id for r in rows}


# ── reads ────────────────────────────────────────────────────────────────────

OPTIONS_RESULT = {"candidates": [{
    "symbol": "AAPL", "price": 190.5, "stockScore": 81, "finalStatus": "CAUTION", "status": "PASS",
    "sentiment": {"state": "Bull", "alignment": "Aligned"}, "contractDetails": {"ivRank": 42},
    "nextEventDays": 30, "nextEventLabel": "earnings", "earningsVeto": False, "rrRatio": 2.4,
    "stockBreakdown": {"big": "payload"}}]}


async def test_list_has_last_by_entry_and_detail_has_compact_candidates(env):
    async with env.factory() as db:
        job = await store.create_job(db, entry_id="E", profile_id="p", profile_name="n", mode="options")
        await store.finish_job(db, job["id"], status="succeeded", result=OPTIONS_RESULT)
    body = (await env.client.get("/api/scan-jobs")).json()
    assert [j["id"] for j in body["jobs"]] == [job["id"]]
    last = body["lastByEntry"]["E"]
    assert last["status"] == "succeeded" and last["candidate_count"] == 1
    assert last["status_counts"] == {"PASS": 0, "CAUTION": 1, "REJECT": 0} and last["regime"] == "Bull"
    assert "result" not in body["jobs"][0]
    detail = (await env.client.get(f"/api/scan-jobs/{job['id']}")).json()
    assert detail["candidates"] == [{
        "symbol": "AAPL", "price": 190.5, "score": 81, "status": "CAUTION", "regime_alignment": "Aligned",
        "iv_rank": 42, "event_days": 30, "event_label": "earnings", "event_veto": False,
        "reward_risk": 2.4, "order_hint": None}]                   # unversioned result: untrusted
    assert "stockBreakdown" not in json.dumps(detail) and "result" not in detail
    assert (await env.client.get(f"/api/scan-jobs/{'f' * 32}")).status_code == 404


async def test_stocks_candidate_projection(env):
    res = {"candidates": [{"symbol": "MSFT", "price": 410.0, "stock_score": 77, "stock_status": "PASS",
                           "sentiment": {"state": "Bull", "alignment": "Diverging"},
                           "next_event_days": 3, "next_event_label": "dividend", "earnings_veto": True,
                           "strategy": {"rr_ratio": 1.8}}]}
    async with env.factory() as db:
        job = await store.create_job(db, entry_id="S", profile_id="p", profile_name="n", mode="stocks")
        await store.finish_job(db, job["id"], status="succeeded", result=res)
    detail = (await env.client.get(f"/api/scan-jobs/{job['id']}")).json()
    assert detail["candidates"] == [{
        "symbol": "MSFT", "price": 410.0, "score": 77, "status": "PASS", "regime_alignment": "Diverging",
        "iv_rank": None, "event_days": 3, "event_label": "dividend", "event_veto": True, "reward_risk": 1.8,
        "order_hint": None}]                                          # no fields_unavailable: untrusted


async def test_entries_lists_saved_scans(env):
    eid = env.add_entry()
    rows = (await env.client.get("/api/scan-jobs/entries")).json()
    mine = [r for r in rows if r["id"] == eid]
    assert mine == [{"id": eid, "label": "Swing <bulls>", "mode": "options", "profile_name": "My profile",
                     "direction": "Bullish", "horizon": "Swing", "summary": "Bullish Swing"}]
