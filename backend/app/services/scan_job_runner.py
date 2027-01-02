"""Phone-started scan jobs: the runner (MOBILE-P2-SCAN-JOBS T3).

A job runs one saved scan (a scan-schedule entry) in the background, through the
same globals-free cores the scheduler uses and under the scheduler's semaphore, so
only one scan runs at a time on the machine. It never calls POST /api/scan or
/api/stock-scan, so `_last_result` / `_last_request` and the auto-trader are
untouched. The `error` column, the API and the notices carry only the fixed codes
in scan_job_store.ERROR_MESSAGES, never exception text.
"""
from __future__ import annotations

import asyncio
import html
import logging
from datetime import datetime, timezone

from sqlalchemy import update

from app.models.scan_job import LIVE_STATUSES, ScanJob
from app.services import income_saved_scan
from app.services import scan_job_store as store
from app.services import scan_schedule_scheduler as sss
from app.services.scan_report_lifecycle import persisted_result, run_reported_scan
from app.services.scan_schedule_store import scan_schedule_store

logger = logging.getLogger(__name__)

_tasks: dict[str, asyncio.Task] = {}


class EntryNotFound(Exception):
    pass


class JobNotFound(Exception):
    pass


class JobNotLive(Exception):
    pass


def _session():
    from app import database
    return database.AsyncSessionLocal()          # looked up per call, like the scheduler


def summary_text(entry: dict) -> str:
    if entry.get("mode") == "income":
        return income_saved_scan.summary_text(entry)
    req = entry.get("resolved_request") if isinstance(entry.get("resolved_request"), dict) else {}
    parts = [str(req[k]) for k in ("direction", "horizon") if isinstance(req.get(k), str) and req.get(k)]
    return " ".join(parts) or str(entry.get("label") or "")


async def start(entry_id: str) -> dict:
    """Create a queued job for a saved scan and spawn its task. Raises EntryNotFound,
    ValueError (unsupported mode) or store.ScanJobAlreadyLive (carries the live id)."""
    entry = scan_schedule_store.get(entry_id)
    if entry is None:
        raise EntryNotFound(entry_id)
    mode = entry.get("mode")
    if mode not in ("options", "stocks", "income"):
        raise ValueError(f"unsupported mode {mode!r}")
    async with _session() as db:
        job = await store.create_job(
            db, entry_id=entry_id, profile_id=str(entry.get("profile_id") or ""),
            profile_name=str(entry.get("profile_name") or ""), mode=mode, summary=summary_text(entry))
    task = asyncio.create_task(_run(job["id"], entry), name=f"scan-job-{job['id']}")
    _tasks[job["id"]] = task
    task.add_done_callback(lambda t, jid=job["id"]: _tasks.pop(jid, None) if _tasks.get(jid) is t else None)
    return job


async def _execute(entry: dict):
    """Run the core exactly as the scheduler does; returns the candidate-bearing result."""
    mode = entry["mode"]
    req = sss.build_request_from_entry(entry)
    if mode == "income":
        return await income_saved_scan.run_for_request(req)
    async with _session() as db:
        if mode == "options":
            from app.routers.scan import _execute_scan_core
            result = await run_reported_scan(req, category="options", trigger="scheduled",
                                             callback=lambda: _execute_scan_core(req, db, previous_result=None))
        else:
            from app.routers.stock_scan import _execute_stock_scan_core
            result = await run_reported_scan(req, category=req.category, trigger="scheduled",
                                             callback=lambda: _execute_stock_scan_core(req, db, previous_result=None))
    return persisted_result(result, mode=mode)


async def _finish(job_id: str, **kw) -> dict | None:
    async with _session() as db:
        finished = await store.finish_job(db, job_id, **kw)
    if finished is not None:
        try:
            async with _session() as db:
                await store.prune_jobs(db)
        except Exception:
            logger.error("scan_job: retention failed", exc_info=True)
    return finished


async def _run(job_id: str, entry: dict) -> None:
    try:
        async with sss._SCHEDULED_SCAN_SEMAPHORE:
            async with _session() as db:
                if await store.mark_running(db, job_id) is None:
                    return                                   # cancelled while queued
            try:
                snapshot = await _execute(entry)
                finished = await _finish(job_id, status="succeeded", result=snapshot)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                code = "legacy_cap_units" if isinstance(exc, sss._LegacyCapUnitsError) else "scan_failed"
                logger.error("scan_job: job %s (entry %s) failed with %s", job_id, entry.get("id"), code,
                             exc_info=not isinstance(exc, sss._LegacyCapUnitsError))
                finished = await _finish(job_id, status="failed", error=code)
    except asyncio.CancelledError:
        await asyncio.shield(_finish(job_id, status="cancelled", error="cancelled"))
        raise
    if finished is not None:
        await _notify(finished)


def notice_text(job: dict) -> tuple[str, str] | None:
    """(subject, plain) for a finished job, or None when no notice is due."""
    if job["status"] == "succeeded":
        n = job["candidate_count"]
        found = "result unavailable" if n is None else f"{n} candidate{'' if n == 1 else 's'}"
        return "Scan done", f"Scan done: {found}, {job.get('summary') or job['profile_name']}"
    if job["status"] == "failed":
        reason = store.ERROR_MESSAGES.get(job.get("error") or "scan_failed", store.ERROR_MESSAGES["scan_failed"])
        return "Scan failed", f"Scan failed: {reason}"
    return None


async def _notify(job: dict) -> None:
    text = notice_text(job)
    if text is None:
        return
    subject, plain = text
    html_body = f"<b>{html.escape(subject)}</b>\n{html.escape(plain)}"
    try:
        from app.services.notifications.dispatch import notify_enabled_channels
        await notify_enabled_channels(subject, plain, html_body)
    except Exception:
        logger.error("scan_job: notification failed for job %s", job["id"], exc_info=True)
    # Web Push: the same fixed text, counts and labels only. Its own try/except: a push
    # failure never changes the job status and never hides the Telegram notice.
    try:
        from app.services import push
        await push.send_to_all(subject, plain, job["id"])
    except Exception:
        logger.error("scan_job: push failed for job %s", job["id"], exc_info=True)


async def cancel(job_id: str) -> dict:
    """Cancel a live job. Raises JobNotFound / JobNotLive."""
    async with _session() as db:
        job = await store.get_job(db, job_id)
    if job is None:
        raise JobNotFound(job_id)
    if job["status"] not in LIVE_STATUSES:
        raise JobNotLive(job_id)
    task = _tasks.get(job_id)
    if task is not None and not task.done():
        task.cancel()
        await asyncio.wait({task}, timeout=10)
    # No live task (restart leftover, dead task) or the task could not finish the row: set it here.
    await _finish(job_id, status="cancelled", error="cancelled")
    async with _session() as db:
        return await store.get_job(db, job_id)


async def recover_interrupted_jobs() -> int:
    """Startup: no task survives a restart, so every queued/running row becomes interrupted."""
    async with _session() as db:
        res = await db.execute(
            update(ScanJob).where(ScanJob.status.in_(LIVE_STATUSES))
            .values(status="interrupted", error="interrupted", finished_at=datetime.now(timezone.utc)))
        await db.commit()
        return res.rowcount or 0
