"""MOBILE-INCOME S1 (#1073): a saved Income scan is a schedule entry that runs."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

import pytest

from app.schemas.income import IncomeCandidate, IncomeScanRequest, IncomeScanResult, MarketSafety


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
