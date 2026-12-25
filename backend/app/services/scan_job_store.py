"""Storage for phone-started scan jobs (MOBILE-P2-SCAN-JOBS T1).

Persistence and retention only; no runner, no router. Functions take an
AsyncSession and commit. The one-live-job-per-entry rule is the database's
partial unique index: the insert's IntegrityError becomes ScanJobAlreadyLive.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.scan_job import ERROR_CODES as _ERROR_CODES, LIVE_STATUSES, STATUSES, ScanJob
from app.services import income_saved_scan
from app.services.scan_job_results import candidate_status_counts, derive_regime, is_stale

ERROR_CODES = set(_ERROR_CODES)
# The only message text a job may carry; everything else is the bare code.
ERROR_MESSAGES = {
    "scan_failed": "Scan failed.",
    "cancelled": "Scan cancelled.",
    "interrupted": "Scan interrupted by a restart.",
    "legacy_cap_units": ("Re-save the Search Profile and confirm market-cap filter units "
                         "before running this schedule."),
}
FINISHED_STATUSES = tuple(s for s in STATUSES if s not in LIVE_STATUSES)
RETENTION_DAYS = 14
RETENTION_KEEP = 30


class ScanJobAlreadyLive(Exception):
    def __init__(self, existing_id: str | None):
        super().__init__("a job for this entry is already queued or running")
        self.existing_id = existing_id


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _iso(dt: datetime | None) -> str | None:
    return _utc(dt).isoformat() if dt is not None else None


def to_summary(job: ScanJob, *, now: datetime | None = None) -> dict:
    """The compact view: every column except the stored result."""
    # An Income result that no longer validates is never partly shown, its count included
    # (the rule of a scheduled and a manual Income run).
    unavailable = (job.mode == "income" and job.status == "succeeded"
                   and income_saved_scan.trusted_json(job.result_json) is None)
    return {
        "id": job.id, "entry_id": job.entry_id, "profile_id": job.profile_id,
        "profile_name": job.profile_name, "mode": job.mode, "status": job.status,
        "created_at": _iso(job.created_at), "started_at": _iso(job.started_at),
        "finished_at": _iso(job.finished_at), "error": job.error,
        "candidate_count": None if unavailable else job.candidate_count or 0,
        "status_counts": json.loads(job.status_counts_json) if job.status_counts_json else None,
        "regime": job.regime, "summary": job.summary,
        "stale": job.status == "succeeded" and not unavailable and is_stale(job.finished_at, now=now),
        # MOBILE-SCHEDULED-RESULTS: same shape as a scheduled run's summary
        # (services/scheduled_run_view.py). An options or stocks job is never marked here.
        "result_unavailable": unavailable, "origin": "phone",
    }


async def create_job(db: AsyncSession, *, entry_id: str, profile_id: str, profile_name: str,
                     mode: str, summary: str | None = None, now: datetime | None = None) -> dict:
    job = ScanJob(id=uuid.uuid4().hex, entry_id=entry_id, profile_id=profile_id or "",
                  profile_name=profile_name or "", mode=mode, status="queued",
                  created_at=now or _now(), candidate_count=0, summary=summary)
    db.add(job)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing = (await db.execute(
            select(ScanJob.id).where(ScanJob.entry_id == entry_id, ScanJob.status.in_(LIVE_STATUSES))
        )).scalars().first()
        raise ScanJobAlreadyLive(existing) from None
    return to_summary(job)


async def mark_running(db: AsyncSession, job_id: str, *, now: datetime | None = None) -> dict | None:
    job = await db.get(ScanJob, job_id)
    if job is None or job.status != "queued":
        return None
    job.status = "running"
    job.started_at = now or _now()
    await db.commit()
    return to_summary(job)


async def finish_job(db: AsyncSession, job_id: str, *, status: str, error: str | None = None,
                     result: dict | None = None, now: datetime | None = None) -> dict | None:
    """Move a live job to a terminal status. Validation runs before any write, so a
    rejected call (bad error code, NaN in the result) leaves the job as it was."""
    if status not in FINISHED_STATUSES:
        raise ValueError(f"not a terminal status: {status!r}")
    if error is not None and error not in ERROR_CODES:
        raise ValueError(f"error must be one of {sorted(ERROR_CODES)}")
    if status == "succeeded" and error is not None:
        raise ValueError("a succeeded job carries no error")
    if status != "succeeded" and result is not None:
        raise ValueError("only a succeeded job stores a result")
    job = await db.get(ScanJob, job_id)
    if job is None or job.status not in LIVE_STATUSES:
        return None
    if status == "succeeded":
        result = result if result is not None else {}
        job.result_json = json.dumps(result, allow_nan=False)
        job.candidate_count = len([c for c in (result.get("candidates") or []) if isinstance(c, dict)])
        # An Income candidate has no PASS/CAUTION/REJECT and no sentiment: counts of zero
        # would be a wrong number on screen.
        if job.mode != "income":
            job.status_counts_json = json.dumps(candidate_status_counts(result, job.mode))
            job.regime = derive_regime(result)
    job.status = status
    job.error = error
    job.finished_at = now or _now()
    await db.commit()
    return to_summary(job, now=now)


async def get_job(db: AsyncSession, job_id: str, *, include_result: bool = False,
                  now: datetime | None = None) -> dict | None:
    job = await db.get(ScanJob, job_id)
    if job is None:
        return None
    out = to_summary(job, now=now)
    if include_result:
        out["result"] = json.loads(job.result_json) if job.result_json else None
    return out


async def get_result_json(db: AsyncSession, job_id: str) -> str | None:
    """The stored result text of one job, exactly as written (the linked-read
    check, #936, compares original bytes, not the parsed dict). Reads only."""
    job = await db.get(ScanJob, job_id)
    return job.result_json if job is not None else None


async def list_jobs(db: AsyncSession, *, now: datetime | None = None) -> list[dict]:
    rows = (await db.execute(select(ScanJob))).scalars().all()
    rows.sort(key=lambda j: _utc(j.finished_at or j.started_at or j.created_at), reverse=True)
    return [to_summary(j, now=now) for j in rows]


async def prune_jobs(db: AsyncSession, *, now: datetime | None = None,
                     max_age_days: int = RETENTION_DAYS, keep: int = RETENTION_KEEP) -> int:
    """Delete finished jobs older than `max_age_days` or beyond the newest `keep`.
    queued/running rows are never selected. Returns the number deleted."""
    cutoff = _utc(now or _now()) - timedelta(days=max_age_days)
    finished = (await db.execute(
        select(ScanJob.id, ScanJob.finished_at, ScanJob.created_at).where(ScanJob.status.in_(FINISHED_STATUSES))
    )).all()
    ordered = sorted(finished, key=lambda r: (_utc(r.finished_at or r.created_at), r.id), reverse=True)
    doomed = [r.id for i, r in enumerate(ordered)
              if i >= keep or _utc(r.finished_at or r.created_at) < cutoff]
    if not doomed:
        return 0
    await db.execute(delete(ScanJob).where(ScanJob.id.in_(doomed), ScanJob.status.in_(FINISHED_STATUSES)))
    await db.commit()
    return len(doomed)
