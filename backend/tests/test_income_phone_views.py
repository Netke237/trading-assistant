"""MOBILE-INCOME S2 (#1074): the phone's read views of Income runs.

Plan `2026-12-23-mobile-income-plan.md`, D5: the list row is the usual summary
with no status counts or regime; a detail has `candidates: []` plus `income`
(the validated stored result, or null); no order hint and no trade card.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from app.schemas.income import IncomeCandidate, IncomeScanResult, MarketSafety
from app.services import income_scan_jobs
from app.services import scan_job_store as store
from tests.test_scheduled_run_view import (  # noqa: F401  (env is a fixture)
    NOW, STK_CARD, _persisted_options, env,
)

INCOME_REQUEST = {"mode": "low_risk_weekly", "beginner_only": True}


def _stored() -> dict:
    """A stored Income result, exactly as `run_for_request` writes it."""
    result = IncomeScanResult(
        mode="low_risk_weekly", beginner_only=True, label="Unvalidated", nothing_sent_text="nothing sent",
        market_safety=MarketSafety(verdict="safe"),
        candidates=[IncomeCandidate(symbol="AAA"), IncomeCandidate(symbol="BBB")],
    )
    return json.loads(result.model_dump_json())


def _damaged() -> dict:
    result = _stored()
    del result["market_safety"]
    return result


def _income_entry(env, entry_id):
    return env.add_entry(entry_id=entry_id, mode="income", label="Income · Low-risk weekly",
                         profile_id="income:low_risk_weekly", profile_name="Low-risk weekly (beginner)",
                         resolved_request=INCOME_REQUEST)


async def _job(env, entry_id, *, mode="income", result=None, status="succeeded"):
    async with env.factory() as db:
        job = await store.create_job(db, entry_id=entry_id, profile_id="p", profile_name="n", mode=mode)
        await store.finish_job(db, job["id"], status=status, now=NOW,
                               result=result if status == "succeeded" else None,
                               error=None if status == "succeeded" else "scan_failed")
    return job["id"]


async def _run(env, entry_id, result: dict):
    return await env.add_run(entry_id=entry_id, mode="income", result_json=json.dumps(result))


@pytest.fixture
def no_order_hint(monkeypatch):
    from app.services import phone_order

    def boom(*a, **k):
        raise AssertionError("an Income run must never reach the order hint")

    monkeypatch.setattr(phone_order, "order_hint", boom)


async def test_entries_list_an_income_entry(env):
    eid = _income_entry(env, "inc-view-entry")

    rows = [r for r in (await env.client.get("/api/scan-jobs/entries")).json() if r["id"] == eid]

    assert rows == [{
        "id": eid, "label": "Income · Low-risk weekly", "mode": "income",
        "profile_name": "Low-risk weekly (beginner)", "direction": None, "horizon": None,
        "summary": "Income · Low-risk weekly · beginner",
    }]


async def test_a_succeeded_income_job_has_the_stored_result_and_no_order_hint(env, no_order_hint):
    jid = await _job(env, "inc-view-job", result=_stored())

    r = await env.client.get(f"/api/scan-jobs/{jid}")

    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["mode"], body["candidate_count"], body["status_counts"], body["regime"]) == ("income", 2, None, None)
    assert body["candidates"] == [] and body["income"] == _stored()
    assert "order_hint" not in r.text and "result" not in body


async def test_a_failed_income_job_has_no_result(env, no_order_hint):
    jid = await _job(env, "inc-view-failed", status="failed")

    body = (await env.client.get(f"/api/scan-jobs/{jid}")).json()

    assert (body["status"], body["candidates"], body["income"]) == ("failed", [], None)


async def test_a_stored_income_result_that_no_longer_validates_is_not_shown(env, no_order_hint):
    eid = _income_entry(env, "inc-view-damaged")
    jid = await _job(env, eid, result=_damaged())
    rid = await _run(env, eid, _damaged())

    job = (await env.client.get(f"/api/scan-jobs/{jid}")).json()
    run = (await env.client.get(f"/api/scan-jobs/scheduled/{rid}")).json()

    assert (job["result_unavailable"], job["candidate_count"], job["income"]) == (True, None, None)
    assert job["candidates"] == []
    assert (run["result_unavailable"], run["candidate_count"], run["income"]) == (True, None, None)
    assert run["candidates"] == []


async def test_a_phone_income_job_with_an_untrusted_result_shows_no_count_anywhere(env, no_order_hint):
    eid = _income_entry(env, "inc-view-job-untrusted")
    jid = await _job(env, eid, result=_damaged())

    detail = (await env.client.get(f"/api/scan-jobs/{jid}")).json()
    listed = (await env.client.get("/api/scan-jobs")).json()

    rows = [detail, next(j for j in listed["jobs"] if j["id"] == jid), listed["lastByEntry"][eid],
            next(r for r in listed["runsByEntry"][eid] if r["id"] == jid)]
    for row in rows:
        assert (row["status"], row["result_unavailable"], row["candidate_count"], row["stale"]) == (
            "succeeded", True, None, False)
    assert detail["income"] is None


async def test_a_scheduled_income_run_is_listed_and_opened(env, no_order_hint):
    eid = _income_entry(env, "inc-view-sched")
    rid = await _run(env, eid, _stored())

    r = await env.client.get(f"/api/scan-jobs/scheduled/{rid}")
    listed = (await env.client.get("/api/scan-jobs")).json()["runsByEntry"][eid]

    assert r.status_code == 200, r.text
    detail = r.json()
    assert detail.pop("income") == _stored() and detail.pop("candidates") == []
    assert [detail] == listed
    assert {k: detail[k] for k in ("id", "origin", "mode", "status", "candidate_count", "status_counts",
                                   "regime", "summary", "result_unavailable")} == {
        "id": rid, "origin": "schedule", "mode": "income", "status": "succeeded", "candidate_count": 2,
        "status_counts": None, "regime": None, "summary": "Income · Low-risk weekly · beginner",
        "result_unavailable": False,
    }
    assert "order_hint" not in r.text


async def test_an_income_run_has_no_trade_card(env, no_order_hint):
    eid = _income_entry(env, "inc-view-card")
    jid = await _job(env, eid, result=_stored())
    rid = await _run(env, eid, _stored())

    for path in (f"/api/scan-jobs/{jid}/card/AAA", f"/api/scan-jobs/scheduled/{rid}/card/AAA"):
        r = await env.client.get(path)
        assert (r.status_code, r.json()) == (404, {"detail": "Trade card not available"}), path
    r = await env.client.get("/api/scan-jobs/manual/income/20261202-ab12cd34/card/AAA")
    assert r.status_code == 404


async def test_options_and_stocks_details_gain_no_income_key(env):
    stocks = {"candidates": [STK_CARD], "fields_unavailable": []}
    for mode, result in (("options", json.loads(_persisted_options(3))), ("stocks", stocks)):
        eid = env.add_entry(entry_id=f"inc-view-{mode}", mode=mode)
        jid = await _job(env, eid, mode=mode, result=result)
        rid = await env.add_run(entry_id=eid, mode=mode, result_json=json.dumps(result))
        for path in (f"/api/scan-jobs/{jid}", f"/api/scan-jobs/scheduled/{rid}"):
            body = (await env.client.get(path)).json()
            assert body["candidates"] and "income" not in body, path


# MOBILE-INCOME S3 (#1075): the PC's last manual Income run (the desktop's in-memory job).

MANUAL_JOB_ID = "ab" * 16


@pytest.fixture
def desktop_jobs():
    income_scan_jobs._reset_for_tests()
    yield income_scan_jobs._jobs
    income_scan_jobs._reset_for_tests()


def _desktop_job(jobs, job_id, *, status="succeeded", finished_at=None, vix_latest=None):
    """A job record as `income_scan_jobs` keeps it: `result` is the model object."""
    finished_at = finished_at or datetime.now(timezone.utc).isoformat()
    result = None
    if status == "succeeded":
        result = IncomeScanResult.model_validate(_stored())
        result.market_safety.vix_latest = vix_latest
    jobs[job_id] = {
        "id": job_id, "status": status, "mode": "low_risk_weekly", "beginner_only": True,
        "created_at": "2026-12-01T14:00:00+00:00", "finished_at": finished_at, "result": result,
    }
    return jobs[job_id]


async def test_the_pcs_last_income_run_is_listed_and_opened(env, desktop_jobs, no_order_hint):
    none = await env.client.get("/api/scan-jobs/manual")
    assert none.json()["income"] is None
    r = await env.client.get("/api/scan-jobs/manual/income")
    assert (r.status_code, r.json()) == (404, {"detail": "No manual run"})

    finished = datetime.now(timezone.utc).isoformat()
    _desktop_job(desktop_jobs, "cd" * 16, finished_at="2026-01-05T15:00:00+00:00")
    job = _desktop_job(desktop_jobs, MANUAL_JOB_ID, finished_at=finished, vix_latest=float("nan"))
    _desktop_job(desktop_jobs, "ef" * 16, status="failed")          # newer, but not a result

    summary = (await env.client.get("/api/scan-jobs/manual")).json()["income"]
    detail = await env.client.get("/api/scan-jobs/manual/income")

    assert summary == {
        "id": MANUAL_JOB_ID, "origin": "manual", "entry_id": None, "profile_id": None, "profile_name": None,
        "mode": "income", "status": "succeeded", "created_at": "2026-12-01T14:00:00+00:00", "started_at": None,
        "finished_at": finished, "error": None, "candidate_count": 2, "status_counts": None, "regime": None,
        "summary": "Income · Low-risk weekly · beginner", "stale": False, "result_unavailable": False,
    }
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body.pop("candidates") == [] and body.pop("income") == _stored()     # NaN reads null
    assert body == summary and "order_hint" not in detail.text
    assert job["result"].market_safety.vix_latest != job["result"].market_safety.vix_latest   # not mutated


async def test_an_old_desktop_income_run_is_stale(env, desktop_jobs):
    _desktop_job(desktop_jobs, MANUAL_JOB_ID, finished_at="2026-01-05T15:00:00+00:00")

    assert (await env.client.get("/api/scan-jobs/manual")).json()["income"]["stale"] is True


async def test_the_manual_income_run_has_no_trade_card(env, desktop_jobs, no_order_hint):
    _desktop_job(desktop_jobs, MANUAL_JOB_ID)

    r = await env.client.get(f"/api/scan-jobs/manual/income/{MANUAL_JOB_ID}/card/AAA")

    assert r.status_code == 404


# Combined MOBILE-INCOME + #936 identity-verification boundary tests.

async def test_income_runs_bypass_linked_reads_and_ignore_identity_markers(env, no_order_hint, monkeypatch):
    from app.services import linked_reads

    async def boom(*a, **k):
        raise AssertionError("an Income run must never reach linked_reads")

    monkeypatch.setattr(linked_reads, "check", boom)
    monkeypatch.setattr(linked_reads, "checked_job", boom)

    eid = _income_entry(env, "inc-view-identity")
    payload = {**_stored(), "identity_checked": False, "identity_unverified": True,
               "report_run_id": "fake-report-id", "report_persistence": "saved"}
    jid = await _job(env, eid, result=payload)
    rid = await _run(env, eid, payload)

    for path in (f"/api/scan-jobs/{jid}", f"/api/scan-jobs/scheduled/{rid}"):
        r = await env.client.get(path)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["candidates"] == [] and body["income"] == _stored(), path
        assert "identity_unverified" not in body and "order_hint" not in r.text, path


async def test_income_run_detail_ignores_checked_argument(env, no_order_hint):
    from app.services import scan_schedule_store, scheduled_run_view

    eid = _income_entry(env, "inc-view-checked-arg")
    rid = await _run(env, eid, _stored())
    async with env.factory() as db:
        row = await scan_schedule_store.get_scheduled_scan_run(db, rid)
    entry = scan_schedule_store.scan_schedule_store.get(eid)

    detail = scheduled_run_view.run_detail(
        row, entry, checked={"candidates": [STK_CARD], "identity_unverified": True},
    )

    assert detail is not None
    assert detail["candidates"] == [] and detail["income"] == _stored()
    assert "identity_unverified" not in detail
