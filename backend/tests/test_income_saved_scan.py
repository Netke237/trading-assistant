"""MOBILE-INCOME S1 (#1073): a saved Income scan is a schedule entry that runs."""
from __future__ import annotations

import asyncio
import json
import math
import re
import threading
from pathlib import Path

import pytest

from app.schemas.income import IncomeCandidate, IncomeScanRequest, IncomeScanResult, MarketSafety
from app.services.income_config import IncomeConfigError
from tests.test_scan_job_runner import _wait_status, env  # noqa: F401  (env is a fixture)


def _income_body(**overrides) -> dict:
    base = dict(
        label="Income · Low-risk weekly", mode="income",
        profile_id="income:low_risk_weekly", profile_name="Low-risk weekly (beginner)",
        profile_synced_at="2026-01-01T00:00:00Z",
        resolved_request={"mode": "low_risk_weekly", "beginner_only": True},
        pattern="fixed_time", enabled=True, days_of_week=[0, 1, 2, 3, 4], fire_time="09:00",
    )
    base.update(overrides)
    return base


def _result(req: IncomeScanRequest, **safety) -> IncomeScanResult:
    return IncomeScanResult(
        mode=req.mode, beginner_only=req.beginner_only, label="Unvalidated", nothing_sent_text="nothing sent",
        market_safety=MarketSafety(**safety),
        candidates=[IncomeCandidate(symbol="AAA"), IncomeCandidate(symbol="BBB")],
    )


def _patch_scan(monkeypatch, *, exc: Exception | None = None, **safety) -> list:
    from app.services import income_scan
    calls: list = []

    def fake(req):
        calls.append(req)
        if exc is not None:
            raise exc
        return _result(req, **safety)

    monkeypatch.setattr(income_scan, "run_income_scan", fake)
    return calls


# ── Saving ───────────────────────────────────────────────────────────────────

def test_an_income_entry_is_saved_and_a_bad_income_request_is_refused(client):
    r = client.post("/api/scan-schedule", json=_income_body())
    assert r.status_code == 200, r.text
    entry_id = r.json()["id"]
    try:
        assert r.json()["mode"] == "income"
        assert r.json()["resolved_request"] == {"mode": "low_risk_weekly", "beginner_only": True}
        listed = [e for e in client.get("/api/scan-schedule").json() if e["id"] == entry_id]
        assert [e["mode"] for e in listed] == ["income"]
        for bad in (
            {"mode": "nope"},
            {"mode": "low_risk_weekly", "beginner_only": False, "extra": 1},
            {"universe": ["AAPL"], "direction": "Bullish", "horizon": "Swing", "overrides": {}},
        ):
            assert client.post("/api/scan-schedule", json=_income_body(resolved_request=bad)).status_code == 422, bad
            assert client.put(f"/api/scan-schedule/{entry_id}",
                              json=_income_body(resolved_request=bad)).status_code == 422, bad
    finally:
        client.delete(f"/api/scan-schedule/{entry_id}")


def test_build_request_from_an_income_entry():
    from app.services.scan_schedule_scheduler import build_request_from_entry

    req = build_request_from_entry(_income_body(id="inc-build"))
    assert isinstance(req, IncomeScanRequest)
    assert (req.mode, req.beginner_only) == ("low_risk_weekly", True)


# ── income_saved_scan ────────────────────────────────────────────────────────

async def test_run_for_request_returns_a_json_safe_dict(monkeypatch):
    from app.services import income_saved_scan

    _patch_scan(monkeypatch, vix_latest=math.nan, vix_change_pct=math.inf)
    out = await income_saved_scan.run_for_request(IncomeScanRequest(mode="set_and_forget"))

    assert out["market_safety"]["vix_latest"] is None
    assert out["market_safety"]["vix_change_pct"] is None
    assert [c["symbol"] for c in out["candidates"]] == ["AAA", "BBB"]
    json.dumps(out, allow_nan=False)


@pytest.mark.parametrize("request_body, expected", [
    ({"mode": "monthly_churn", "beginner_only": False}, "Income · Monthly churn"),
    ({"mode": "set_and_forget", "beginner_only": True}, "Income · Set-and-forget · beginner"),
    ({"mode": "nope", "beginner_only": True}, "Income"),
    ({}, "Income"),
    (None, "Income"),
])
def test_summary_text(request_body, expected):
    from app.services import income_saved_scan

    assert income_saved_scan.summary_text({"mode": "income", "resolved_request": request_body}) == expected


def test_mode_labels_match_the_desktop_screen():
    from app.services import income_saved_scan

    ts = (Path(__file__).resolve().parents[2] / "frontend" / "lib" / "incomeScan.ts").read_text(encoding="utf-8")
    block = ts.split("export const INCOME_MODES", 1)[1].split("];", 1)[0]
    desktop = dict(re.findall(r"id: '([a-z_]+)', label: '([^']+)'", block))
    assert len(desktop) == 4
    assert income_saved_scan.INCOME_MODE_LABELS == desktop


def test_the_orders_guard_covers_the_new_module():
    from tests.test_income_never_reaches_orders import income_files

    assert "income_saved_scan.py" in {p.name for p in income_files()}


# ── Scheduled run ────────────────────────────────────────────────────────────

@pytest.fixture
def scheduled(monkeypatch):
    """One Income schedule entry, the test DB, Telegram and Web Push recorded."""
    import app.database as dbmod
    from app.services import push
    from app.services import scan_schedule_scheduler as sss
    from app.services.notifications import dispatch
    from app.services.scan_schedule_store import list_scheduled_scan_runs, scan_schedule_store
    from tests.conftest import _TestSession

    monkeypatch.setattr(dbmod, "AsyncSessionLocal", _TestSession)
    telegram: list = []
    pushed: list = []

    async def _telegram(subject, plain, html_body):
        telegram.append(plain)

    async def _push(subject, plain, run_id):
        pushed.append((plain, run_id))

    monkeypatch.setattr(dispatch, "notify_enabled_channels", _telegram)
    monkeypatch.setattr(push, "send_scheduled_run", _push)

    ids: list[str] = []

    async def run(entry_id: str):
        scan_schedule_store.upsert(_income_body(id=entry_id))
        ids.append(entry_id)
        await sss._run_scheduled_entry(entry_id)
        async with _TestSession() as db:
            return await list_scheduled_scan_runs(db, entry_id)

    try:
        yield run, telegram, pushed
    finally:
        for entry_id in ids:
            scan_schedule_store.delete(entry_id)


async def test_a_scheduled_income_run_is_recorded_and_announced(scheduled, monkeypatch):
    run, telegram, pushed = scheduled
    calls = _patch_scan(monkeypatch, vix_latest=math.nan)

    rows = await run("inc-sched-ok")

    assert [(c.mode, c.beginner_only) for c in calls] == [("low_risk_weekly", True)]
    assert [(r.mode, r.status, r.error) for r in rows] == [("income", "success", None)]
    stored = json.loads(rows[0].result_json)
    assert [c["symbol"] for c in stored["candidates"]] == ["AAA", "BBB"]
    assert stored["market_safety"]["vix_latest"] is None
    assert telegram == ["Scan entry 'Income · Low-risk weekly': 2 candidate(s) found"]
    assert pushed == [("Scheduled scan done: 2 candidate(s), Income · Low-risk weekly", rows[0].id)]


async def test_a_failed_scheduled_income_run_records_only_the_fixed_code(scheduled, monkeypatch):
    run, telegram, pushed = scheduled
    calls = _patch_scan(monkeypatch, exc=RuntimeError("secret"))

    rows = await run("inc-sched-err")

    assert len(calls) == 1
    assert [(r.mode, r.status, r.error, r.result_json) for r in rows] == [("income", "error", "scan_failed", None)]
    assert telegram == ["Scan entry 'Income · Low-risk weekly' failed: scan_failed"]
    assert len(pushed) == 1 and "secret" not in pushed[0][0]


# ── Phone job (MOBILE-INCOME S2, #1074) ──────────────────────────────────────

@pytest.fixture
def pushed(monkeypatch):
    """Web Push recorded, never sent (the `env` fixture records Telegram)."""
    from app.services import push
    out: list = []

    async def _push(subject, plain, job_id):
        out.append(plain)

    monkeypatch.setattr(push, "send_to_all", _push)
    return out


async def _finished_job(env, job_id):
    """The job's row once its task (finish, notices, retention) is done."""
    from app.services import scan_job_runner as runner
    task = runner._tasks.get(job_id)
    if task is not None:
        await asyncio.wait({task}, timeout=5)
    return await _wait_status(env.factory, job_id, {"succeeded", "failed", "cancelled"})


def _add_income_entry(env, entry_id):
    body = _income_body()
    body.pop("label")
    return env.add_entry(entry_id=entry_id, label="Income · Low-risk weekly", **body)


async def test_a_phone_income_job_succeeds_with_no_status_counts_or_regime(env, pushed, monkeypatch):
    calls = _patch_scan(monkeypatch)
    eid = _add_income_entry(env, "inc-job-ok")

    r = await env.client.post("/api/scan-jobs", json={"entry_id": eid})
    assert r.status_code == 202, r.text
    assert r.json()["mode"] == "income"
    job = await _finished_job(env, r.json()["id"])

    assert [(c.mode, c.beginner_only) for c in calls] == [("low_risk_weekly", True)]
    assert (job["status"], job["candidate_count"], job["status_counts"], job["regime"]) == ("succeeded", 2, None, None)
    text = "Scan done: 2 candidates, Income · Low-risk weekly · beginner"
    assert [plain for _, plain, _ in env.sent] == [text]
    assert pushed == [text]


async def test_a_phone_income_job_with_an_unreadable_result_is_announced_without_a_count(env, pushed, monkeypatch):
    from app.services import income_saved_scan

    async def unreadable(req):
        return {"candidates": [{"symbol": "AAA"}]}          # no longer today's schema

    monkeypatch.setattr(income_saved_scan, "run_for_request", unreadable)
    eid = _add_income_entry(env, "inc-job-unreadable")

    r = await env.client.post("/api/scan-jobs", json={"entry_id": eid})
    job = await _finished_job(env, r.json()["id"])

    assert (job["status"], job["result_unavailable"], job["candidate_count"]) == ("succeeded", True, None)
    text = "Scan done: result unavailable, Income · Low-risk weekly · beginner"
    assert [plain for _, plain, _ in env.sent] == [text]
    assert pushed == [text]


@pytest.mark.parametrize("exc", [IncomeConfigError("secret"), RuntimeError("secret")])
async def test_a_failed_phone_income_job_carries_only_the_fixed_code(env, pushed, monkeypatch, exc):
    calls = _patch_scan(monkeypatch, exc=exc)
    eid = _add_income_entry(env, "inc-job-err")

    r = await env.client.post("/api/scan-jobs", json={"entry_id": eid})
    assert r.status_code == 202, r.text
    jid = r.json()["id"]
    job = await _finished_job(env, jid)

    assert len(calls) == 1
    assert (job["status"], job["error"]) == ("failed", "scan_failed")
    for path in ("/api/scan-jobs", f"/api/scan-jobs/{jid}", "/api/scan-jobs/entries"):
        assert "secret" not in (await env.client.get(path)).text
    assert [plain for _, plain, _ in env.sent] == ["Scan failed: Scan failed."]
    assert pushed == ["Scan failed: Scan failed."]


async def test_cancelling_a_running_income_job_stays_cancelled_when_the_thread_returns(env, pushed, monkeypatch):
    from app.services import income_scan

    started, release, returned = threading.Event(), threading.Event(), threading.Event()

    def slow(req):
        started.set()
        release.wait(5)
        returned.set()
        return _result(req)

    monkeypatch.setattr(income_scan, "run_income_scan", slow)
    eid = _add_income_entry(env, "inc-job-cancel")
    try:
        r = await env.client.post("/api/scan-jobs", json={"entry_id": eid})
        assert r.status_code == 202, r.text
        jid = r.json()["id"]
        assert await asyncio.to_thread(started.wait, 5)
        c = await env.client.post(f"/api/scan-jobs/{jid}/cancel")
        assert c.status_code == 200 and (c.json()["status"], c.json()["error"]) == ("cancelled", "cancelled")
        assert not returned.is_set()          # the worker thread is still running
    finally:
        release.set()
    assert await asyncio.to_thread(returned.wait, 5)
    await asyncio.sleep(0.1)

    assert (await _finished_job(env, jid))["status"] == "cancelled"
    assert env.sent == [] and pushed == []
