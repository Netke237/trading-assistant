"""MOBILE-SCAN-RESULTS-812 T2: manual-run summaries and the three trade-card routes."""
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
from app.schemas import SCAN_RESULT_SCHEMA_VERSION, ScanResult
from app.schemas.stock_scan import StockScanResult
from app.services import scan_job_store as store
from app.services.scan_report_lifecycle import persisted_result
from app.services.scan_schedule_store import scan_schedule_store
from tests.identity_stamp import stamped
from tests.test_phone_trade_card import GRANT, _options_card, _stock_card

OPT_SCAN_ID = "20261209-a1b2c3d4"
STK_SCAN_ID = "REC-20261209-ABCDEF12"
NOW = datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)
TS = NOW.isoformat()


def _opt_result(version=SCAN_RESULT_SCHEMA_VERSION, ts=TS, scan_id=OPT_SCAN_ID):
    return stamped(ScanResult(scan_id=scan_id, timestamp=ts, schema_version=version,
                              candidates=[_options_card()], rejected=[]))


def _stk_result(ts=TS, scan_id=STK_SCAN_ID):
    return StockScanResult(scan_id=scan_id, timestamp=ts, candidates=[_stock_card()], rejected=[])


def _persisted(result):
    mode = "options" if isinstance(result, ScanResult) else "stocks"
    return persisted_result(result.model_dump(mode="json"), mode=mode)


@pytest.fixture
def held(monkeypatch):
    """Control the in-memory manual results."""
    from app.routers import scan as scan_mod
    from app.routers import stock_scan as stock_mod

    class H:
        def options(self, result):
            monkeypatch.setattr(scan_mod, "_last_result", result)

        def stocks(self, result, *, completed=True):
            monkeypatch.setattr(stock_mod, "_last_stock_result", result)
            monkeypatch.setattr(stock_mod, "_completed_scan_id",
                                result.scan_id if (completed and result is not None) else None)
    h = H()
    h.options(None)
    h.stocks(None)
    return h


@pytest.fixture
async def env(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'runs.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(ScanJobBase.metadata.create_all)
        await conn.run_sync(ScheduledScanRunBase.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    entry_ids = []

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

    def add_entry(mode="options", entry_id="man-e1"):
        scan_schedule_store.upsert(dict(
            id=entry_id, label="Morning", mode=mode, profile_id="p1", profile_name="P",
            profile_synced_at="2026-01-01T00:00:00Z",
            resolved_request={"universe": ["AAPL"], "direction": "Bullish", "horizon": "Swing", "overrides": {}},
            pattern="fixed_time", enabled=False, days_of_week=[0], fire_time="09:00"))
        entry_ids.append(entry_id)
        return entry_id

    async def add_job(result, *, mode="options", status="succeeded"):
        async with factory() as db:
            job = await store.create_job(db, entry_id="e1", profile_id="p1", profile_name="P", mode=mode,
                                         now=NOW - timedelta(minutes=2))
            await store.mark_running(db, job["id"], now=NOW - timedelta(minutes=1))
            if status == "succeeded":
                await store.finish_job(db, job["id"], status="succeeded", result=result, now=NOW)
            elif status == "failed":
                await store.finish_job(db, job["id"], status="failed", error="scan_failed", now=NOW)
        return job["id"]

    async def add_run(result, *, mode="options", status="success", entry_id=None):
        row = ScheduledScanRunModel(
            id=str(uuid.uuid4()), schedule_entry_id=entry_id or add_entry(mode), mode=mode, fired_at=NOW,
            status=status, error=None, result_json=json.dumps(result, allow_nan=False) if result else None)
        async with factory() as db:
            db.add(row)
            await db.commit()
        return row.id

    e.add_job, e.add_run, e.add_entry = add_job, add_run, add_entry
    yield e
    await client.aclose()
    for i in entry_ids:
        scan_schedule_store.delete(i)
    await engine.dispose()


def _assert_no_secret(response):
    text = response.text
    assert GRANT not in text and "cell_grant" not in text and "backtest_artifact" not in text
    assert "regimeGate" not in text


# ── manual summaries ─────────────────────────────────────────────────────────

async def test_manual_none_when_no_scan_has_run(env, held):
    r = await env.client.get("/api/scan-jobs/manual")
    assert r.status_code == 200 and r.json() == {"options": None, "stocks": None, "income": None}
    assert (await env.client.get("/api/scan-jobs/manual/options")).status_code == 404
    assert (await env.client.get("/api/scan-jobs/manual/stocks")).status_code == 404


async def test_manual_options_current(env, held):
    held.options(_opt_result())
    body = (await env.client.get("/api/scan-jobs/manual")).json()
    s = body["options"]
    assert body["stocks"] is None
    assert s["origin"] == "manual" and s["id"] == OPT_SCAN_ID and s["mode"] == "options"
    assert s["entry_id"] is None and s["profile_name"] is None and s["status"] == "succeeded"
    assert s["created_at"] is None and s["started_at"] is None and s["error"] is None
    assert s["finished_at"] == TS and s["candidate_count"] == 1
    assert s["status_counts"] == {"PASS": 0, "CAUTION": 1, "REJECT": 0}
    assert s["regime"] == "Bull" and s["result_unavailable"] is False
    assert "Manual run" in s["summary"]


async def test_manual_options_old_schema_is_unavailable_never_zeros(env, held):
    held.options(_opt_result(version=SCAN_RESULT_SCHEMA_VERSION - 1))
    s = (await env.client.get("/api/scan-jobs/manual")).json()["options"]
    assert s["result_unavailable"] is True
    assert s["candidate_count"] is None and s["status_counts"] is None and s["regime"] is None
    assert s["stale"] is False
    detail = await env.client.get("/api/scan-jobs/manual/options")
    assert detail.status_code == 200 and detail.json()["candidates"] == []
    held.options(_opt_result(version=None))
    assert (await env.client.get("/api/scan-jobs/manual")).json()["options"]["result_unavailable"] is True


async def test_manual_stale_flag(env, held):
    old = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
    held.options(_opt_result(ts=old))
    assert (await env.client.get("/api/scan-jobs/manual")).json()["options"]["stale"] is True
    held.options(_opt_result(ts=datetime.now(timezone.utc).isoformat()))
    assert (await env.client.get("/api/scan-jobs/manual")).json()["options"]["stale"] is False


async def test_manual_stocks_trusted_only_with_the_process_marker(env, held):
    held.stocks(_stk_result(), completed=True)
    s = (await env.client.get("/api/scan-jobs/manual")).json()["stocks"]
    assert s["origin"] == "manual" and s["id"] == STK_SCAN_ID and s["mode"] == "stocks"
    assert s["result_unavailable"] is False and s["candidate_count"] == 1
    assert s["status_counts"] == {"PASS": 1, "CAUTION": 0, "REJECT": 0}
    assert s["regime"] == "Bull"
    # restored from the database after a restart: no marker
    held.stocks(_stk_result(), completed=False)
    s = (await env.client.get("/api/scan-jobs/manual")).json()["stocks"]
    assert s["result_unavailable"] is True and s["candidate_count"] is None
    assert s["status_counts"] is None and s["regime"] is None
    # a marker for another scan does not match
    from app.routers import stock_scan as stock_mod
    stock_mod._completed_scan_id = "REC-20261201-00000000"
    assert (await env.client.get("/api/scan-jobs/manual")).json()["stocks"]["result_unavailable"] is True


async def test_manual_detail_lists_sanitised_cards_without_secrets(env, held):
    held.options(_opt_result())
    held.stocks(_stk_result())
    for mode, sym in (("options", "AAPL"), ("stocks", "MSFT")):
        r = await env.client.get(f"/api/scan-jobs/manual/{mode}")
        assert r.status_code == 200
        body = r.json()
        assert body["origin"] == "manual" and body["mode"] == mode
        assert [c["symbol"] for c in body["candidates"]] == [sym]
        assert set(body["candidates"][0]) == {"symbol", "price", "score", "status", "regime_alignment",
                                              "iv_rank", "event_days", "event_label", "event_veto",
                                              "reward_risk", "order_hint"}
        _assert_no_secret(r)
    assert (await env.client.get("/api/scan-jobs/manual/crypto")).status_code == 404


async def test_stock_scan_marker_is_set_by_a_completed_run_only():
    from app.routers import stock_scan as stock_mod
    assert hasattr(stock_mod, "_completed_scan_id")
    import inspect
    src = inspect.getsource(stock_mod.run_stock_scan)
    assert "_completed_scan_id = result.scan_id" in src
    # the revert branch never assigns the marker
    assert src.index("_completed_scan_id") < src.index("except Exception")


# ── manual card route ────────────────────────────────────────────────────────

async def test_manual_card_found(env, held):
    held.options(_opt_result())
    held.stocks(_stk_result())
    r = await env.client.get(f"/api/scan-jobs/manual/options/{OPT_SCAN_ID}/card/AAPL")
    assert r.status_code == 200
    b = r.json()
    assert b["mode"] == "options" and b["origin"] == "manual" and b["scan_id"] == OPT_SCAN_ID
    assert b["finished_at"] == TS and b["card"]["symbol"] == "AAPL" and b["card"]["contract"]
    r = await env.client.get(f"/api/scan-jobs/manual/stocks/{STK_SCAN_ID}/card/MSFT")
    assert r.status_code == 200
    assert r.json()["card"]["strategy"]["rr_ratio"] == 2.0
    _assert_no_secret(r)


async def test_manual_card_errors(env, held):
    held.options(_opt_result())
    held.stocks(_stk_result())
    base = f"/api/scan-jobs/manual/options/{OPT_SCAN_ID}/card"
    r = await env.client.get(f"{base}/ZZZZ")
    assert r.status_code == 404 and r.json()["detail"] == "Candidate not found"
    for bad in ("aapl", "A%20B", "1AAPL", "A" * 16):
        assert (await env.client.get(f"{base}/{bad}")).status_code == 404, bad
    r = await env.client.get("/api/scan-jobs/manual/options/20260101-deadbeef/card/AAPL")
    assert r.status_code == 404 and r.json()["detail"] == "Scan replaced by a newer run"
    assert (await env.client.get("/api/scan-jobs/manual/options/bad!id/card/AAPL")).status_code == 404
    assert (await env.client.get(f"/api/scan-jobs/manual/crypto/{OPT_SCAN_ID}/card/AAPL")).status_code == 404
    # untrusted options result
    held.options(_opt_result(version=SCAN_RESULT_SCHEMA_VERSION - 1))
    assert (await env.client.get(f"{base}/AAPL")).status_code == 404
    # stocks without the marker
    held.stocks(_stk_result(), completed=False)
    assert (await env.client.get(f"/api/scan-jobs/manual/stocks/{STK_SCAN_ID}/card/MSFT")).status_code == 404
    # nothing held
    held.options(None)
    assert (await env.client.get(f"{base}/AAPL")).status_code == 404


async def test_duplicate_symbols_serve_the_first_match(env, held):
    result = _opt_result()
    second = result.candidates[0].model_copy(update={"price": 999.0})
    result.candidates.append(second)
    held.options(result)
    r = await env.client.get(f"/api/scan-jobs/manual/options/{OPT_SCAN_ID}/card/AAPL")
    assert r.json()["card"]["price"] == 190.5


# ── job card route ───────────────────────────────────────────────────────────

async def test_job_card_found_for_both_modes(env, held):
    jid = await env.add_job(_persisted(_opt_result()))
    r = await env.client.get(f"/api/scan-jobs/{jid}/card/AAPL")
    assert r.status_code == 200
    b = r.json()
    assert b["origin"] == "phone" and b["id"] == jid and b["mode"] == "options"
    assert b["finished_at"] and b["card"]["symbol"] == "AAPL"
    assert b["card"]["contract"] == "AAPL|200|2027-01-15|C"   # a stored run keeps the contract label (#721 T1)
    sid = await env.add_job(_persisted(_stk_result()), mode="stocks")
    r = await env.client.get(f"/api/scan-jobs/{sid}/card/MSFT")
    assert r.status_code == 200 and r.json()["card"]["shares"] == 10
    _assert_no_secret(r)


async def test_job_card_errors(env, held):
    jid = await env.add_job(_persisted(_opt_result()))
    assert (await env.client.get(f"/api/scan-jobs/{jid}/card/ZZZZ")).status_code == 404
    assert (await env.client.get(f"/api/scan-jobs/{jid}/card/aapl")).status_code == 404
    assert (await env.client.get(f"/api/scan-jobs/{'0' * 32}/card/AAPL")).status_code == 404
    assert (await env.client.get("/api/scan-jobs/not-an-id/card/AAPL")).status_code == 404
    failed = await env.add_job(None, status="failed")
    assert (await env.client.get(f"/api/scan-jobs/{failed}/card/AAPL")).status_code == 404
    old = await env.add_job(_persisted(_opt_result(version=SCAN_RESULT_SCHEMA_VERSION - 1)))
    assert (await env.client.get(f"/api/scan-jobs/{old}/card/AAPL")).status_code == 404
    # a live job has no result
    async with env.factory() as db:
        live = await store.create_job(db, entry_id="e2", profile_id="p", profile_name="P", mode="options")
    assert (await env.client.get(f"/api/scan-jobs/{live['id']}/card/AAPL")).status_code == 404
    # the existing detail route is untouched
    assert (await env.client.get(f"/api/scan-jobs/{jid}")).status_code == 200


# ── scheduled card route ─────────────────────────────────────────────────────

async def test_scheduled_card_found_and_errors(env, held):
    rid = await env.add_run(_persisted(_opt_result()))
    r = await env.client.get(f"/api/scan-jobs/scheduled/{rid}/card/AAPL")
    assert r.status_code == 200
    b = r.json()
    assert b["origin"] == "schedule" and b["id"] == rid and b["mode"] == "options"
    assert b["card"]["contractDetails"]["strike"] == 200
    assert (await env.client.get(f"/api/scan-jobs/scheduled/{rid}/card/ZZZZ")).status_code == 404
    assert (await env.client.get(f"/api/scan-jobs/scheduled/{rid}/card/aapl")).status_code == 404
    assert (await env.client.get(f"/api/scan-jobs/scheduled/{uuid.uuid4()}/card/AAPL")).status_code == 404
    assert (await env.client.get("/api/scan-jobs/scheduled/nope/card/AAPL")).status_code == 404
    old = await env.add_run(_persisted(_opt_result(version=SCAN_RESULT_SCHEMA_VERSION - 1)))
    assert (await env.client.get(f"/api/scan-jobs/scheduled/{old}/card/AAPL")).status_code == 404
    failed = await env.add_run(None, status="error")
    assert (await env.client.get(f"/api/scan-jobs/scheduled/{failed}/card/AAPL")).status_code == 404
    sid = await env.add_run(_persisted(_stk_result()), mode="stocks")
    r = await env.client.get(f"/api/scan-jobs/scheduled/{sid}/card/MSFT")
    assert r.status_code == 200
    _assert_no_secret(r)
    # a stocks result without the persisted format (no fields_unavailable) is untrusted
    legacy = _stk_result().model_dump(mode="json")
    lid = await env.add_run(legacy, mode="stocks")
    assert (await env.client.get(f"/api/scan-jobs/scheduled/{lid}/card/MSFT")).status_code == 404


async def test_error_bodies_carry_only_fixed_messages(env, held):
    r = await env.client.get("/api/scan-jobs/manual/options/nope/card/AAPL")
    assert r.status_code == 404 and "Traceback" not in r.text
