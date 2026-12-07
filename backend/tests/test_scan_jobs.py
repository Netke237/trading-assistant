"""MOBILE-P2-SCAN-JOBS T1: scan_jobs table, store, retention and result helpers."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.scan_job import ScanJob, ScanJobBase
from app.services import scan_job_store as store
from app.services.scan_job_results import candidate_status_counts, derive_regime, is_stale

NOW = datetime(2026, 12, 6, 15, 0, tzinfo=timezone.utc)


@pytest.fixture
async def factory(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'jobs.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(ScanJobBase.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def _create(db, entry_id="e1", mode="options", **kw):
    return store.create_job(db, entry_id=entry_id, profile_id="p1", profile_name="Swing bulls",
                            mode=mode, summary="Bullish Swing", **kw)


async def _finished(factory, entry_id, finished_at, status="succeeded"):
    async with factory() as db:
        job = await _create(db, entry_id=entry_id)
        await store.mark_running(db, job["id"], now=finished_at - timedelta(minutes=1))
        await store.finish_job(db, job["id"], status=status,
                               error=None if status == "succeeded" else "scan_failed",
                               result=OPTIONS_RESULT if status == "succeeded" else None, now=finished_at)
        return job["id"]


def _opt(status, sentiment_state=None):
    card = {"symbol": "AAPL", "finalStatus": status, "status": "PASS"}
    if sentiment_state:
        card["sentiment"] = {"state": sentiment_state}
    return card


OPTIONS_RESULT = {
    "candidates": [_opt("PASS", "Bull"), _opt("PASS", "Bull"), _opt("CAUTION", "Choppy"), _opt("REJECT")],
    "rejected": [], "fields_unavailable": [],
}
STOCKS_RESULT = {
    "candidates": [{"symbol": "MSFT", "stock_status": "PASS", "sentiment": {"state": "Bear"}},
                   {"symbol": "NVDA", "stock_status": "REJECT"}],
    "rejected": [], "fields_unavailable": [],
}


def test_status_counts_options_use_final_status_and_always_have_three_keys():
    assert candidate_status_counts(OPTIONS_RESULT, "options") == {"PASS": 2, "CAUTION": 1, "REJECT": 1}
    assert candidate_status_counts(STOCKS_RESULT, "stocks") == {"PASS": 1, "CAUTION": 0, "REJECT": 1}
    assert candidate_status_counts({"candidates": []}, "options") == {"PASS": 0, "CAUTION": 0, "REJECT": 0}


def test_status_counts_ignore_unknown_status_and_non_dict_cards():
    result = {"candidates": [{"finalStatus": "PENDING"}, "junk", {"finalStatus": "PASS"}]}
    assert candidate_status_counts(result, "options") == {"PASS": 1, "CAUTION": 0, "REJECT": 0}


def test_regime_is_the_most_common_candidate_state_else_none():
    assert derive_regime(OPTIONS_RESULT) == "Bull"
    assert derive_regime(STOCKS_RESULT) == "Bear"      # tie -> alphabetical
    assert derive_regime({"candidates": [_opt("PASS")]}) is None
    assert derive_regime({"candidates": []}) is None


def test_stale_means_finished_on_an_earlier_new_york_date():
    ny_evening = datetime(2026, 12, 5, 23, 30, tzinfo=timezone.utc)   # 18:30 on Dec 5 in New York
    assert is_stale(ny_evening, now=datetime(2026, 12, 6, 14, 0, tzinfo=timezone.utc)) is True
    # 03:00 UTC Dec 6 is still Dec 5 in New York; same NY day as 14:00 UTC Dec 5
    assert is_stale(datetime(2026, 12, 6, 3, 0, tzinfo=timezone.utc),
                    now=datetime(2026, 12, 6, 4, 0, tzinfo=timezone.utc)) is False
    assert is_stale(None, now=NOW) is False
    naive = datetime(2026, 12, 5, 12, 0)    # SQLite hands back naive UTC
    assert is_stale(naive, now=NOW) is True


async def test_job_lifecycle_stores_result_and_derived_columns(factory):
    async with factory() as db:
        job = await _create(db)
        assert job["status"] == "queued" and len(job["id"]) == 32 and job["error"] is None
        await store.mark_running(db, job["id"], now=NOW)
        done = await store.finish_job(db, job["id"], status="succeeded", result=OPTIONS_RESULT, now=NOW)
        assert done["status"] == "succeeded"
        assert done["candidate_count"] == 4 and done["regime"] == "Bull"
        assert done["status_counts"] == {"PASS": 2, "CAUTION": 1, "REJECT": 1}
        full = await store.get_job(db, job["id"], include_result=True)
        assert full["result"] == OPTIONS_RESULT
        assert "result" not in await store.get_job(db, job["id"])


async def test_result_is_stored_with_allow_nan_false(factory):
    async with factory() as db:
        job = await _create(db)
        await store.mark_running(db, job["id"], now=NOW)
        with pytest.raises(ValueError):
            await store.finish_job(db, job["id"], status="succeeded",
                                   result={"candidates": [{"finalStatus": "PASS", "x": float("nan")}]}, now=NOW)
        # the failed write left the job live, not half-finished
        assert (await store.get_job(db, job["id"]))["status"] == "running"


async def test_error_column_only_accepts_the_fixed_codes(factory):
    assert store.ERROR_CODES == {"scan_failed", "cancelled", "interrupted", "legacy_cap_units"}
    async with factory() as db:
        job = await _create(db)
        with pytest.raises(ValueError):
            await store.finish_job(db, job["id"], status="failed", error="Traceback: token=abc123", now=NOW)
        with pytest.raises(ValueError):
            await store.finish_job(db, job["id"], status="succeeded", error="scan_failed", result={}, now=NOW)
        await store.finish_job(db, job["id"], status="failed", error="legacy_cap_units", now=NOW)
        assert (await store.get_job(db, job["id"]))["error"] == "legacy_cap_units"
    async with factory() as db:   # and the database itself refuses anything else
        with pytest.raises(IntegrityError):
            await db.execute(text("UPDATE scan_jobs SET error = 'boom: secret'"))


async def test_second_live_job_for_an_entry_is_refused_with_the_existing_id(factory):
    async with factory() as db:
        first = await _create(db)
    async with factory() as db:
        with pytest.raises(store.ScanJobAlreadyLive) as exc:
            await _create(db)
        assert exc.value.existing_id == first["id"]
        await _create(db, entry_id="other")      # a different entry is fine
    async with factory() as db:
        await store.mark_running(db, first["id"], now=NOW)
        with pytest.raises(store.ScanJobAlreadyLive):
            await _create(db)                    # running is live too
        await store.finish_job(db, first["id"], status="cancelled", error="cancelled", now=NOW)
        again = await _create(db)                # finished no longer blocks
        assert again["id"] != first["id"]


async def test_index_raises_integrity_error_directly_on_a_second_live_insert(factory):
    async with factory() as db:
        await _create(db)
    async with factory() as db:
        db.add(ScanJob(id="f" * 32, entry_id="e1", profile_id="p", profile_name="n", mode="options",
                       status="running", created_at=NOW))
        with pytest.raises(IntegrityError):
            await db.commit()


async def test_two_concurrent_creates_leave_exactly_one_live_job(factory):
    async def attempt():
        async with factory() as db:
            try:
                return await _create(db)
            except store.ScanJobAlreadyLive:
                return None
    results = await asyncio.gather(*(attempt() for _ in range(5)))
    assert sum(1 for r in results if r) == 1


async def test_retention_drops_old_finished_jobs_but_never_live_ones(factory):
    old = NOW - timedelta(days=14, seconds=1)
    edge = NOW - timedelta(days=14)
    old_id = await _finished(factory, "old", old)
    edge_id = await _finished(factory, "edge", edge, status="failed")
    async with factory() as db:
        queued = await _create(db, entry_id="q")
        running = await _create(db, entry_id="r")
        await store.mark_running(db, running["id"], now=old)
        # age the live rows far past the limit
        await db.execute(text("UPDATE scan_jobs SET created_at = :c WHERE id IN (:a, :b)"),
                         {"c": NOW - timedelta(days=90), "a": queued["id"], "b": running["id"]})
        await db.commit()
        removed = await store.prune_jobs(db, now=NOW)
        assert removed == 1
        ids = {j["id"] for j in await store.list_jobs(db)}
        assert old_id not in ids
        assert {edge_id, queued["id"], running["id"]} <= ids


async def test_retention_keeps_the_newest_thirty_finished_jobs(factory):
    ids = []
    for i in range(32):
        ids.append(await _finished(factory, f"e{i}", NOW - timedelta(hours=32 - i)))   # ids[31] newest
    async with factory() as db:
        live = await _create(db, entry_id="live")
        assert await store.prune_jobs(db, now=NOW) == 2
        kept = {j["id"] for j in await store.list_jobs(db)}
        assert kept == set(ids[2:]) | {live["id"]}
    async with factory() as db:
        assert await store.prune_jobs(db, now=NOW) == 0     # exactly 30 finished: nothing more dropped


async def test_retention_with_many_live_jobs_does_not_count_them_against_the_limit(factory):
    ids = [await _finished(factory, f"e{i}", NOW - timedelta(hours=i)) for i in range(30)]
    async with factory() as db:
        for i in range(5):
            await _create(db, entry_id=f"live{i}")
        assert await store.prune_jobs(db, now=NOW) == 0
        assert len(await store.list_jobs(db)) == 35
    assert len(ids) == 30


async def test_list_is_newest_first_and_summaries_carry_stale_flag(factory):
    a = await _finished(factory, "a", NOW - timedelta(days=2))
    b = await _finished(factory, "b", NOW - timedelta(hours=1))
    async with factory() as db:
        jobs = await store.list_jobs(db, now=NOW)
        assert [j["id"] for j in jobs] == [b, a]
        assert jobs[0]["stale"] is False and jobs[1]["stale"] is True
        assert "result_json" not in jobs[0] and "result" not in jobs[0]
