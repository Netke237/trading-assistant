"""P04.1 (#1189): terminal scan evidence is copied to scan_evidence_history in the
same transaction, before cleanup deletes it. Every test runs on SQLite (temp file)
and on PostgreSQL (only against the explicitly supplied
SCAN_EVIDENCE_TEST_POSTGRES_URL, a throwaway database; skipped otherwise)."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import uuid
from datetime import datetime

import pytest
from sqlalchemy import delete, event, inspect, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import get_settings
from app.models.scan_job import ScanJobBase
from app.models.scan_report import (
    ScanEvidenceHistory, ScanReport, ScanReportBase, ScanReportHead,
)
from app.models.scan_session import ScanSession, ScanSessionBase
from app.services import scan_job_store, scan_reports
from app.services.scan_reports import (
    ScanReportStorageError, begin_run, finish_run, get_envelope_json, get_latest,
    get_legacy, get_run, recover_interrupted,
)

_FLAG = "SCAN_EVIDENCE_HISTORY_ENABLED"
_LOGGER = "app.services.scan_evidence_history"
_BASES = (ScanReportBase, ScanSessionBase, ScanJobBase)


def _history_module():
    from app.services import scan_evidence_history
    return scan_evidence_history


def _retention(monkeypatch, enabled):
    if enabled:
        monkeypatch.setenv(_FLAG, "true")
    else:
        monkeypatch.delenv(_FLAG, raising=False)
    get_settings.cache_clear()


@pytest.fixture(params=["sqlite", "postgresql"])
async def store(request, tmp_path, monkeypatch):
    if request.param == "sqlite":
        url = f"sqlite+aiosqlite:///{(tmp_path / 'history.db').as_posix()}"
    else:
        url = os.getenv("SCAN_EVIDENCE_TEST_POSTGRES_URL")
        if not url:
            pytest.skip("SCAN_EVIDENCE_TEST_POSTGRES_URL not supplied")
    engine = create_async_engine(url)
    async with engine.connect() as conn:
        existing = await conn.run_sync(lambda c: inspect(c).get_table_names())
    if existing:
        await engine.dispose()
        pytest.fail(f"SCAN_EVIDENCE_TEST_POSTGRES_URL is not a throwaway database: {existing}")
    async with engine.begin() as conn:
        for base in _BASES:
            await conn.run_sync(base.metadata.create_all)
    _retention(monkeypatch, False)
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
        async with engine.begin() as conn:
            for base in _BASES:
                await conn.run_sync(base.metadata.drop_all)
        await engine.dispose()


@pytest.fixture
def enabled(store, monkeypatch):
    _retention(monkeypatch, True)


def _is_postgres(store):
    return store.kw["bind"].dialect.name == "postgresql"


async def _begin(store, category="stocks"):
    async with store() as db:
        return await begin_run(db, category=category, trigger="manual", inputs={"symbols": ["AAPL"]})


async def _finish(store, run, status="complete", **kw):
    if status == "complete":
        kw.setdefault("diagnostics", {"scanned": 1, "accepted": ["AAPL"]})
        kw.setdefault("result", {"symbols": ["AAPL"]})
    async with store() as db:
        return await finish_run(db, run["run_id"], status=status, **kw)


async def _write(store, category="stocks", **kw):
    return await _finish(store, await _begin(store, category), **kw)


async def _recover(store):
    async with store() as db:
        return await recover_interrupted(db)


async def _history(store):
    async with store() as db:
        return (await db.execute(select(ScanEvidenceHistory).order_by(ScanEvidenceHistory.id))).scalars().all()


async def _report_ids(store):
    async with store() as db:
        return set((await db.execute(select(ScanReport.id))).scalars().all())


async def _heads(store):
    async with store() as db:
        return {h.category: (h.generation, h.latest_id, h.usable_id)
                for h in (await db.execute(select(ScanReportHead))).scalars().all()}


async def _envelope(store, run_id):
    async with store() as db:
        return await get_envelope_json(db, run_id)


def _sha(envelope_json):
    return hashlib.sha256(envelope_json.encode("utf-8")).hexdigest()


# 5
async def test_disabled_default_records_nothing_and_prunes_as_before(store):
    statements = []
    sync_engine = store.kw["bind"].sync_engine
    listener = lambda conn, cursor, statement, *a: statements.append(statement)
    event.listen(sync_engine, "before_cursor_execute", listener)
    try:
        reports = [await _write(store) for _ in range(3)]
    finally:
        event.remove(sync_engine, "before_cursor_execute", listener)

    assert statements
    assert not [s for s in statements if "scan_evidence_history" in s]
    newest = reports[-1]["run_id"]
    assert await _history(store) == []
    assert await _report_ids(store) == {newest}
    assert await _heads(store) == {"stocks": (3, newest, newest)}
    assert json.loads(await _envelope(store, newest)) == reports[-1]


# 6
async def test_three_successes_are_all_retained_byte_for_byte(store, enabled):
    reports, committed = [], []
    for _ in range(3):
        report = await _write(store)
        reports.append(report)
        committed.append(await _envelope(store, report["run_id"]))

    newest = reports[-1]["run_id"]
    assert await _report_ids(store) == {newest}
    assert await _heads(store) == {"stocks": (3, newest, newest)}
    rows = await _history(store)
    assert [r.source for r in rows] == ["scan_report"] * 3
    assert [r.source_id for r in rows] == [r["run_id"] for r in reports]
    assert [r.envelope_json for r in rows] == committed
    assert [r.envelope_json for r in rows] == [scan_reports._encode(r) for r in reports]
    assert [r.content_sha256 for r in rows] == [_sha(t) for t in committed]
    assert [(r.category, r.generation, r.status, r.schema_version) for r in rows] == [
        ("stocks", g, "complete", 1) for g in (1, 2, 3)]
    assert all(datetime.fromisoformat(r.recorded_at).utcoffset().total_seconds() == 0 for r in rows)


async def test_record_report_refuses_running_and_skips_an_already_recorded_row(store, enabled):
    history = _history_module()
    running = await _begin(store)
    done = await _write(store, category="fib")
    async with store() as db:
        async with db.begin():
            with pytest.raises(ValueError):
                await history.record_report(db, await db.get(ScanReport, running["run_id"]))
            assert await history.record_report(db, await db.get(ScanReport, done["run_id"])) is False
    async with store() as db:
        entries = await history.entries_for(db, source="scan_report", source_id=done["run_id"])
        assert await history.entries_for(db, source="legacy_session", source_id=done["run_id"]) == []
    assert len(entries) == 1
    assert set(entries[0]) == {c.name for c in ScanEvidenceHistory.__table__.columns}
    assert entries[0]["envelope_json"] == await _envelope(store, done["run_id"])


# 7
async def test_failed_and_cancelled_runs_are_recorded_once(store, enabled):
    failed = await _write(store, status="failed", error_code="scan_failed")
    cancelled = await _write(store, status="cancelled", error_code="cancelled")
    partial = await _write(store, status="failed", diagnostics={"scanned": 7}, promote_usable=False)

    rows = await _history(store)
    assert [(r.source_id, r.status) for r in rows] == [
        (failed["run_id"], "failed"), (cancelled["run_id"], "cancelled"), (partial["run_id"], "failed")]
    assert json.loads(rows[0].envelope_json)["diagnostics"] is None
    assert json.loads(rows[2].envelope_json)["diagnostics"] == {"scanned": 7}


# 8
async def test_interrupted_runs_are_recorded_once(store, enabled):
    run = await _begin(store)
    assert await _recover(store) == 1
    rows = await _history(store)
    assert [(r.source_id, r.status) for r in rows] == [(run["run_id"], "interrupted")]
    assert rows[0].envelope_json == await _envelope(store, run["run_id"])

    assert await _recover(store) == 0
    assert [r.id for r in await _history(store)] == [rows[0].id]


# 8a
@pytest.mark.parametrize("trigger", ["begin_run", "finish_run", "recover_interrupted"])
async def test_rows_written_before_switch_on_are_recorded_before_pruning(store, monkeypatch, trigger):
    if trigger == "finish_run":
        # A is usable; the running run's completion replaces it.
        a = await _write(store)
        running = await _begin(store)
        b = None
    else:
        b = await _write(store)
        a = await _write(store, status="failed", diagnostics={"scanned": 2}, promote_usable=False)
    doomed = await _envelope(store, a["run_id"])
    if trigger == "recover_interrupted":
        # Startup recovery only prunes; leave A outside both retained pointers.
        async with store() as db:
            head = await db.get(ScanReportHead, "stocks")
            head.latest_id = b["run_id"]
            await db.commit()
    assert a["run_id"] in await _report_ids(store)
    assert await _history(store) == []

    _retention(monkeypatch, True)
    if trigger == "begin_run":
        await _begin(store)
    elif trigger == "finish_run":
        await _finish(store, running)
    else:
        assert await _recover(store) == 0

    ids = await _report_ids(store)
    assert a["run_id"] not in ids
    recorded = {r.source_id: r.envelope_json for r in await _history(store)}
    assert recorded[a["run_id"]] == doomed
    if b is not None:
        assert b["run_id"] in ids
        assert b["run_id"] not in recorded


# 9
@pytest.mark.parametrize("failing", ["_prune", "record_report"])
async def test_failure_rolls_back_the_terminal_write_and_the_history_row(store, enabled, monkeypatch, failing):
    history = _history_module()
    prior = await _write(store)
    run = await _begin(store)
    heads, rows = await _heads(store), await _history(store)
    text_before = await _envelope(store, run["run_id"])
    inside = []

    async def broken_prune(db, category):
        inside.extend((await db.execute(select(ScanEvidenceHistory.source_id))).scalars().all())
        raise SQLAlchemyError("boom")

    async def broken_record(db, row):
        raise SQLAlchemyError("boom")

    if failing == "_prune":
        monkeypatch.setattr(scan_reports, "_prune", broken_prune)
    else:
        monkeypatch.setattr(history, "record_report", broken_record)
    with pytest.raises(ScanReportStorageError, match="storage unavailable"):
        await _finish(store, run)

    if failing == "_prune":
        assert run["run_id"] in inside  # the row was written, then rolled back
    assert await _envelope(store, run["run_id"]) == text_before
    async with store() as db:
        assert (await get_run(db, run["run_id"]))["status"] == "running"
    assert await _heads(store) == heads
    assert await _report_ids(store) == {prior["run_id"], run["run_id"]}
    assert [r.id for r in await _history(store)] == [r.id for r in rows]


@pytest.mark.parametrize("path", ["begin_run", "finish_run", "recover_interrupted"])
async def test_history_write_failure_rolls_back_and_is_logged_safely(store, monkeypatch, caplog, path):
    if path == "begin_run":
        # A is about to be pruned by the next begin_run.
        await _write(store)
        failing = await _write(store, status="failed")
    else:
        await _write(store)
        failing = await _begin(store)
    ids, heads = await _report_ids(store), await _heads(store)
    before = await _envelope(store, failing["run_id"])
    _retention(monkeypatch, True)
    async with store() as db:
        await db.execute(text("DROP TABLE scan_evidence_history"))
        await db.commit()

    with caplog.at_level(logging.ERROR, logger=_LOGGER):
        with pytest.raises(ScanReportStorageError) as raised:
            if path == "begin_run":
                await _begin(store)
            elif path == "finish_run":
                await _finish(store, failing)
            else:
                await _recover(store)

    assert str(raised.value) == "Scan report storage unavailable"
    assert await _report_ids(store) == ids
    assert await _heads(store) == heads
    assert await _envelope(store, failing["run_id"]) == before
    records = [r for r in caplog.records if r.name == _LOGGER]
    assert [r.levelno for r in records] == [logging.ERROR]
    message = records[0].getMessage()
    for expected in ("scan_evidence_history", failing["run_id"], "stocks",
                     "SCAN_EVIDENCE_HISTORY_ENABLED=False"):
        assert expected in message
    # No payload and no database exception text.
    for leaked in ("AAPL", "INSERT", "no such table", "does not exist", "envelope_json"):
        assert leaked not in message
    assert records[0].exc_info is None


# 10
async def test_pruning_one_category_never_touches_another(store, enabled):
    other = await _write(store, category="fib")
    before = [(r.id, r.source_id, r.envelope_json) for r in await _history(store)]
    for _ in range(3):
        await _write(store, category="stocks")

    rows = await _history(store)
    assert [(r.id, r.source_id, r.envelope_json) for r in rows if r.category == "fib"] == before
    assert len([r for r in rows if r.category == "stocks"]) == 3
    assert other["run_id"] in await _report_ids(store)


# 11
async def test_deleting_transient_rows_never_cascades_into_history(store, enabled):
    report = await _write(store)
    before = [(r.id, r.source_id, r.envelope_json) for r in await _history(store)]
    assert [r[1] for r in before] == [report["run_id"]]
    async with store() as db:
        job = await scan_job_store.create_job(
            db, entry_id="e-1", profile_id="p-1", profile_name="n", mode="stocks")
        await scan_job_store.finish_job(db, job["id"], status="succeeded")
        assert await scan_job_store.prune_jobs(db, keep=0) == 1
    async with store() as db:
        await db.execute(delete(ScanReport).where(ScanReport.id == report["run_id"]))
        await db.commit()

    assert await _report_ids(store) == set()
    assert [(r.id, r.source_id, r.envelope_json) for r in await _history(store)] == before


# 12
async def test_old_readers_return_the_same_values_with_retention_on(store, monkeypatch):
    async def sequence():
        ticks, run_ids = iter(range(1000)), iter(range(1000))
        monkeypatch.setattr(scan_reports, "_now", lambda: f"2027-01-01T00:00:{next(ticks):06d}+00:00")
        monkeypatch.setattr(scan_reports, "uuid4", lambda: uuid.UUID(int=next(run_ids) + 1))
        runs = []
        for category in ("stocks", "options"):
            runs.append(await _write(store, category=category))
            runs.append(await _write(store, category=category))
            runs.append(await _write(store, category=category, status="failed", error_code="scan_failed"))
        runs.append(await _begin(store, "fib"))
        await _recover(store)
        async with store() as db:
            db.add(ScanSession(id="stock-current", status="complete", last_request_json='{"a":1}',
                               last_result_json='{"symbols":["OLD"]}',
                               created_at=datetime(2026, 12, 1), updated_at=datetime(2026, 12, 2)))
            await db.commit()
        seen = {}
        async with store() as db:
            for run in runs:
                rid = run["run_id"]
                seen[rid] = (await get_run(db, rid), await get_run(db, rid, display=True),
                             await get_envelope_json(db, rid))
            for category in scan_reports.CATEGORIES:
                for display in (False, True):
                    seen[category, display] = await get_latest(db, category, display=display)
            seen["legacy"] = await get_legacy(db)
        async with store() as db:
            for table in (ScanReport, ScanReportHead, ScanSession):
                await db.execute(delete(table))
            await db.commit()
        return seen

    off = await sequence()
    assert await _history(store) == []
    _retention(monkeypatch, True)
    on = await sequence()

    assert await _history(store)
    assert on == off


# 13
async def test_concurrent_finishes_in_different_categories_all_record(store, enabled):
    if not _is_postgres(store):
        pytest.skip("PostgreSQL only: SQLite serializes writers")
    runs = [await _begin(store, category) for category in scan_reports.CATEGORIES]

    await asyncio.gather(*(_finish(store, run) for run in runs))

    rows = await _history(store)
    assert sorted(r.source_id for r in rows) == sorted(r["run_id"] for r in runs)
    assert {r.status for r in rows} == {"complete"}
