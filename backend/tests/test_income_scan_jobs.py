"""INCOME-SCAN-JOB (#971): the Income scan as an in-memory background job.

POST /api/income/scan-jobs starts a job (202, or 409 while one runs); GET
/api/income/scan-jobs/{id} returns its status and, once succeeded, the same
IncomeScanResult JSON the synchronous POST /api/income/scan returns.
"""
from __future__ import annotations

import asyncio
import re
import threading
from datetime import date

import httpx
import pytest

from app.main import create_app
from app.services import income_config, income_scan, income_scan_jobs
from tests.test_income_scan_endpoint import ENTRY_ATM, _qualifying_put, _stub_safe_market

_HEX32 = re.compile(r"[0-9a-f]{32}")


@pytest.fixture(autouse=True)
def _fresh_jobs(monkeypatch):
    from app.services import income_earnings, income_market_safety, income_trend
    income_scan_jobs._reset_for_tests()
    monkeypatch.setattr(income_earnings, "lookup_next_earnings", lambda _sym: (date(2099, 1, 1), False))
    monkeypatch.setattr(income_market_safety, "fetch_market_safety_inputs", lambda _cfg: ([], [], None))
    monkeypatch.setattr(income_trend, "fetch_daily_candles", lambda _cfg, _sym, **_kw: ENTRY_ATM)
    yield
    income_scan_jobs._reset_for_tests()


@pytest.fixture()
async def client():
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def _wait_done(client, job_id: str, timeout: float = 10.0) -> dict:
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        r = await client.get(f"/api/income/scan-jobs/{job_id}")
        assert r.status_code == 200, r.text
        body = r.json()
        if body["status"] != "running":
            return body
        assert asyncio.get_running_loop().time() < deadline, "job never finished"
        await asyncio.sleep(0.02)


async def test_start_returns_202_running_then_get_returns_the_result(client):
    r = await client.post("/api/income/scan-jobs", json={"mode": "monthly_churn"})
    assert r.status_code == 202, r.text
    job = r.json()
    assert _HEX32.fullmatch(job["id"])
    assert job["status"] == "running"
    assert job["mode"] == "monthly_churn" and job["beginner_only"] is False
    assert job.get("result") is None and job["error"] is None and job["finished_at"] is None

    done = await _wait_done(client, job["id"])
    assert done["status"] == "succeeded"
    assert done["error"] is None and done["message"] is None
    assert done["result"]["mode"] == "monthly_churn"
    assert done["elapsed_s"] is not None and done["elapsed_s"] >= 0
    assert done["finished_at"] is not None


async def test_second_start_while_running_is_409_with_the_live_job(client, monkeypatch):
    release = threading.Event()
    real = income_scan.run_income_scan

    def _blocking(body):
        release.wait(5)
        return real(body)

    monkeypatch.setattr(income_scan, "run_income_scan", _blocking)
    first = (await client.post("/api/income/scan-jobs", json={"mode": "monthly_churn"})).json()
    r = await client.post("/api/income/scan-jobs", json={"mode": "low_risk_weekly", "beginner_only": True})
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert detail["message"] == "An Income scan is already running"
    assert detail["existing"]["id"] == first["id"]
    assert detail["existing"]["mode"] == "monthly_churn"
    assert detail["existing"]["beginner_only"] is False

    release.set()
    assert (await _wait_done(client, first["id"]))["status"] == "succeeded"
    third = await client.post("/api/income/scan-jobs", json={"mode": "monthly_churn"})
    assert third.status_code == 202
    await _wait_done(client, third.json()["id"])


async def test_job_result_equals_the_synchronous_scan(client, monkeypatch):
    from app.services import income_chain, income_universe
    _stub_safe_market(monkeypatch)
    caps = {"NVDA": 3_000_000_000_000, "TSLA": 900_000_000_000}
    monkeypatch.setattr(income_universe, "fetch_market_cap", lambda sym: caps.get(sym))
    monkeypatch.setattr(income_universe, "fetch_fundamentals_snapshot", lambda _sym: None, raising=False)

    def _chain(sym, dte_min, dte_max, **_kw):
        return {"status": "ok", "expiry": "2027-01-22", "dte": 32, "reason": None,
                "rows": [_qualifying_put(sym)]}

    monkeypatch.setattr(income_chain, "fetch_income_put_chain", _chain)
    monkeypatch.setattr(income_chain, "fetch_spot_price", lambda _sym: 100.0)
    req = {"mode": "monthly_churn", "beginner_only": False}

    sync = await client.post("/api/income/scan", json=req)
    assert sync.status_code == 200
    job = (await client.post("/api/income/scan-jobs", json=req)).json()
    done = await _wait_done(client, job["id"])
    assert done["status"] == "succeeded"
    assert sync.json()["candidates"], "the parity check must compare real candidates"
    assert done["result"] == sync.json()


async def test_config_error_fails_with_the_fixed_message(client, monkeypatch):
    def _bad(_body):
        raise income_config.IncomeConfigError("rules broken")

    monkeypatch.setattr(income_scan, "run_income_scan", _bad)
    job = (await client.post("/api/income/scan-jobs", json={"mode": "monthly_churn"})).json()
    done = await _wait_done(client, job["id"])
    assert done["status"] == "failed"
    assert done["error"] == "config_unusable"
    assert done["message"] == "Income rules file is unusable; see /api/income/config-health"
    assert done.get("result") is None


async def test_other_errors_fail_without_exception_text(client, monkeypatch):
    def _boom(_body):
        raise RuntimeError("secret text")

    monkeypatch.setattr(income_scan, "run_income_scan", _boom)
    job = (await client.post("/api/income/scan-jobs", json={"mode": "monthly_churn"})).json()
    r = await client.get(f"/api/income/scan-jobs/{job['id']}")
    done = await _wait_done(client, job["id"])
    assert done["status"] == "failed" and done["error"] == "scan_failed"
    assert done["message"] == "Income scan failed."
    final = await client.get(f"/api/income/scan-jobs/{job['id']}")
    assert "secret text" not in final.text and "secret text" not in r.text


async def test_unknown_or_malformed_id_is_404(client):
    for jid in ("nope", "A" * 32, "0" * 32, "../" + "0" * 29):
        r = await client.get(f"/api/income/scan-jobs/{jid}")
        assert r.status_code == 404, jid


async def test_retention_keeps_the_newest_20_finished_jobs(client, monkeypatch):
    from app.schemas.income import IncomeScanResult, MarketSafety

    def _fast(body):
        return IncomeScanResult(mode=body.mode, beginner_only=body.beginner_only, label="U",
                                nothing_sent_text="N", market_safety=MarketSafety())

    monkeypatch.setattr(income_scan, "run_income_scan", _fast)
    ids = []
    for _ in range(25):
        job = (await client.post("/api/income/scan-jobs", json={"mode": "monthly_churn"})).json()
        await _wait_done(client, job["id"])
        ids.append(job["id"])
    for jid in ids[:5]:
        assert (await client.get(f"/api/income/scan-jobs/{jid}")).status_code == 404
    for jid in ids[5:]:
        assert (await client.get(f"/api/income/scan-jobs/{jid}")).status_code == 200


async def test_bad_body_is_422(client):
    assert (await client.post("/api/income/scan-jobs", json={"mode": "nope"})).status_code == 422
    r = await client.post("/api/income/scan-jobs", json={"mode": "monthly_churn", "extra": 1})
    assert r.status_code == 422
    ok = await client.post("/api/income/scan-jobs", json={"mode": "monthly_churn"})
    assert ok.status_code == 202          # a refused body started no job
    await _wait_done(client, ok.json()["id"])


async def test_non_finite_numbers_serialise_like_the_synchronous_scan(client, monkeypatch):
    """Plan audit round 1: model_dump(mode="json") would keep NaN; both endpoints go through
    response_model, which writes null, so the job JSON equals the sync JSON."""
    from app.schemas.income import IncomeCandidate, IncomeScanResult, MarketSafety

    def _nan(body):
        return IncomeScanResult(
            mode=body.mode, beginner_only=body.beginner_only, label="U", nothing_sent_text="N",
            market_safety=MarketSafety(verdict="safe", vix_latest=float("nan"), vix_change_pct=float("inf")),
            candidates=[IncomeCandidate(symbol="QQQ", qualification="beginner_etf", atm_iv_pct=float("nan"))])

    monkeypatch.setattr(income_scan, "run_income_scan", _nan)
    sync = await client.post("/api/income/scan", json={"mode": "monthly_churn"})
    assert sync.status_code == 200
    job = (await client.post("/api/income/scan-jobs", json={"mode": "monthly_churn"})).json()
    done = await _wait_done(client, job["id"])
    assert done["status"] == "succeeded"
    assert done["result"]["market_safety"]["vix_latest"] is None
    assert done["result"] == sync.json()


async def test_each_poll_returns_its_own_job_and_result(client, monkeypatch):
    """Code audit round 1, F1: with several jobs held, GET /{id} returns that job's own record
    and result, never another job's (same settings, so the page guard would not catch it)."""
    from app.schemas.income import IncomeScanResult, MarketSafety
    gate = {"n": 0, "block": None}

    def _stamped(body):
        gate["n"] += 1
        n = gate["n"]
        if gate["block"] is not None:
            gate["block"].wait(5)
        return IncomeScanResult(mode=body.mode, beginner_only=body.beginner_only, label=f"run-{n}",
                                nothing_sent_text="N", market_safety=MarketSafety())

    monkeypatch.setattr(income_scan, "run_income_scan", _stamped)
    a = (await client.post("/api/income/scan-jobs", json={"mode": "monthly_churn"})).json()
    assert (await _wait_done(client, a["id"]))["result"]["label"] == "run-1"

    gate["block"] = threading.Event()
    b = (await client.post("/api/income/scan-jobs", json={"mode": "monthly_churn"})).json()
    assert b["id"] != a["id"]
    ga = (await client.get(f"/api/income/scan-jobs/{a['id']}")).json()
    gb = (await client.get(f"/api/income/scan-jobs/{b['id']}")).json()
    assert ga["id"] == a["id"] and ga["status"] == "succeeded" and ga["result"]["label"] == "run-1"
    assert gb["id"] == b["id"] and gb["status"] == "running" and gb["result"] is None

    gate["block"].set()
    done_b = await _wait_done(client, b["id"])
    assert done_b["id"] == b["id"] and done_b["result"]["label"] == "run-2"
    ga2 = (await client.get(f"/api/income/scan-jobs/{a['id']}")).json()
    assert ga2["id"] == a["id"] and ga2["result"]["label"] == "run-1"
