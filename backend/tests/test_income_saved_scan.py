"""MOBILE-INCOME T1 (#1073): Income as a saved-scan mode that runs on the PC.

A saved Income scan is a scan-schedule entry with mode "income"; the scheduler (and
"Run now") runs it and sends the existing Telegram notice and Web Push.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.schemas.income import IncomeCandidate, IncomeScanRequest, IncomeScanResult, MarketSafety
from app.services import income_scan


def _income_body(**overrides) -> dict:
    base = dict(
        label="Income · Low-risk weekly (beginner)", mode="income",
        profile_id="income:low_risk_weekly", profile_name="Low-risk weekly (beginner)",
        profile_synced_at="2026-12-23T00:00:00Z",
        resolved_request={"mode": "low_risk_weekly", "beginner_only": True},
        pattern="fixed_time", enabled=True, days_of_week=[0, 1, 2, 3, 4], fire_time="09:00",
    )
    base.update(overrides)
    return base


def _result(symbols=("AAA", "BBB"), **safety) -> IncomeScanResult:
    return IncomeScanResult(
        mode="low_risk_weekly", beginner_only=True, label="Unvalidated",
        nothing_sent_text="Nothing is sent to a broker.",
        market_safety=MarketSafety(verdict="safe", **safety),
        candidates=[IncomeCandidate(symbol=s, market_cap_usd=None, qualified_by="beginner_etf")
                    for s in symbols],
    )


# ── Schedule entry (D1) ──────────────────────────────────────────────────────

def test_an_income_entry_is_saved_and_listed(client):
    r = client.post("/api/scan-schedule", json=_income_body())
    assert r.status_code == 200, r.text
    entry_id = r.json()["id"]
    try:
        listed = next(e for e in client.get("/api/scan-schedule").json() if e["id"] == entry_id)
        assert listed["mode"] == "income"
        assert listed["resolved_request"] == {"mode": "low_risk_weekly", "beginner_only": True}
    finally:
        client.delete(f"/api/scan-schedule/{entry_id}")


@pytest.mark.parametrize("request_body", [
    {"mode": "nope", "beginner_only": False},
    {"mode": "monthly_churn", "beginner_only": False, "extra": 1},
    {"universe": ["AAPL"], "direction": "Bullish", "horizon": "Swing", "overrides": {}},
])
def test_a_bad_income_request_is_refused(client, request_body):
    r = client.post("/api/scan-schedule", json=_income_body(resolved_request=request_body))
    assert r.status_code == 422, r.text
    assert "resolved_request does not match a valid request for mode=income" in r.text


def test_build_request_from_entry_gives_the_income_request():
    from app.services.scan_schedule_scheduler import build_request_from_entry
    req = build_request_from_entry(_income_body(id="e1"))
    assert isinstance(req, IncomeScanRequest)
    assert (req.mode, req.beginner_only) == ("low_risk_weekly", True)


def test_scheduled_run_out_accepts_income():
    from app.schemas.scan_schedule import ScheduledScanRunOut
    out = ScheduledScanRunOut(id="r1", schedule_entry_id="e1", mode="income",
                              fired_at="2026-12-23T09:00:00Z", status="success")
    assert out.mode == "income"


# ── The Income module (D2) ───────────────────────────────────────────────────

async def test_run_for_request_turns_non_finite_floats_into_none(monkeypatch):
    from app.services import income_saved_scan
    result = _result(vix_latest=float("nan"), vix_change_pct=float("inf"))
    monkeypatch.setattr(income_scan, "run_income_scan", lambda _req: result)

    out = await income_saved_scan.run_for_request(IncomeScanRequest(mode="low_risk_weekly"))

    assert out["market_safety"]["vix_latest"] is None
    assert out["market_safety"]["vix_change_pct"] is None
    json.dumps(out, allow_nan=False)


@pytest.mark.parametrize("request_body,expected", [
    ({"mode": "set_and_forget", "beginner_only": False}, "Income · Set-and-forget"),
    ({"mode": "monthly_churn", "beginner_only": True}, "Income · Monthly churn · beginner"),
    ({"mode": "nope"}, "Income"),
    ({}, "Income"),
])
def test_summary_text(request_body, expected):
    from app.services import income_saved_scan
    assert income_saved_scan.summary_text({"resolved_request": request_body}) == expected


def test_mode_labels_match_the_frontend():
    from app.services.income_saved_scan import INCOME_MODE_LABELS
    ts = (Path(__file__).resolve().parents[2] / "frontend" / "lib" / "incomeScan.ts").read_text(encoding="utf-8")
    block = ts.split("export const INCOME_MODES", 1)[1].split("];", 1)[0]
    frontend = dict(re.findall(r"id: '(\w+)', label: '([^']+)'", block))
    assert INCOME_MODE_LABELS == frontend


def test_the_orders_guard_covers_the_new_module():
    from tests.test_income_never_reaches_orders import income_files
    assert "income_saved_scan.py" in [p.name for p in income_files()]


# ── Scheduled runs (D4) ──────────────────────────────────────────────────────

@pytest.fixture
def run_env(monkeypatch):
    """One Income entry in the store, the test DB, Telegram and Web Push recorded."""
    from app.services import push
    from app.services import scan_schedule_scheduler as sss
    from app.services.scan_schedule_store import list_scheduled_scan_runs, scan_schedule_store
    from tests.conftest import _TestSession
    import app.database as dbmod

    monkeypatch.setattr(dbmod, "AsyncSessionLocal", _TestSession)
    sent: list[tuple[str, str]] = []

    async def _telegram(subject, plain, html_body):
        sent.append(("telegram", plain))

    monkeypatch.setattr("app.services.notifications.dispatch.notify_enabled_channels", _telegram)

    async def _push(subject, plain, run_id):
        sent.append(("push", plain))

    monkeypatch.setattr(push, "send_scheduled_run", _push)

    async def run(entry_id: str):
        scan_schedule_store.upsert(_income_body(id=entry_id, label="Weekly income"))
        try:
            await sss._run_scheduled_entry(entry_id)
        finally:
            scan_schedule_store.delete(entry_id)
        async with _TestSession() as db:
            return await list_scheduled_scan_runs(db, entry_id)

    return run, sent


async def test_a_scheduled_income_run_is_recorded_and_announced(monkeypatch, run_env):
    run, sent = run_env
    asked = []

    def _scan(req):
        asked.append((req.mode, req.beginner_only))
        return _result()

    monkeypatch.setattr(income_scan, "run_income_scan", _scan)

    [row] = await run("income-ok")

    assert asked == [("low_risk_weekly", True)]
    assert (row.mode, row.status, row.error) == ("income", "success", None)
    assert [c["symbol"] for c in json.loads(row.result_json)["candidates"]] == ["AAA", "BBB"]
    assert sent == [
        ("telegram", "Scan entry 'Weekly income': 2 candidate(s) found"),
        ("push", "Scheduled scan done: 2 candidate(s), Weekly income"),
    ]


async def test_a_failed_scheduled_income_run_records_scan_failed(monkeypatch, run_env):
    run, sent = run_env

    def _scan(_req):
        raise RuntimeError("secret")

    monkeypatch.setattr(income_scan, "run_income_scan", _scan)

    [row] = await run("income-bad")

    assert (row.mode, row.status, row.error, row.result_json) == ("income", "error", "scan_failed", None)
    assert [channel for channel, _ in sent] == ["telegram", "push"]
    assert sent[0][1] == "Scan entry 'Weekly income' failed: scan_failed"
    assert not any("secret" in text for _, text in sent)
