"""Phone-started scan jobs: /api/scan-jobs (MOBILE-P2-SCAN-JOBS T3).

A job runs one saved scan (a scan-schedule entry) in the background. Responses
carry only stored columns and the fixed error codes, never exception text; the
detail view projects the stored result into compact candidate cards without
computing anything.

MOBILE-SCHEDULED-RESULTS T1: the list also carries each saved scan's latest
scheduled run next to its last phone job (`runsByEntry`, newest first), and
`GET /scheduled/{run_id}` opens one scheduled run; services/scheduled_run_view.py
decides the order, the error code and whether a stored result may be shown.
"""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.services import scan_job_runner as runner
from app.services import scan_job_store as store
from app.services import scheduled_run_view as run_view
from app.services.scan_schedule_store import (
    get_scheduled_scan_run, latest_scheduled_scan_runs, scan_schedule_store,
)

router = APIRouter(prefix="/api/scan-jobs", tags=["scan-jobs"])

_ID = re.compile(r"[0-9a-f]{32}")
# A scheduled run's id: str(uuid4()), canonical lowercase text.
_RUN_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


class StartBody(BaseModel):
    entry_id: str


compact_candidate = run_view.compact_candidate


def _listed_entries() -> list[dict]:
    """The stored scan-schedule entries the phone lists: a dict with an id and a known mode."""
    return [e for e in scan_schedule_store.list()
            if isinstance(e, dict) and e.get("mode") in ("options", "stocks") and e.get("id")]


@router.get("/entries")
async def list_entries() -> list[dict]:
    """The saved scans the phone may start (every stored scan-schedule entry)."""
    out = []
    for e in _listed_entries():
        req = e.get("resolved_request") if isinstance(e.get("resolved_request"), dict) else {}
        out.append({
            "id": e["id"], "label": e.get("label"), "mode": e["mode"], "profile_name": e.get("profile_name"),
            "direction": req.get("direction"), "horizon": req.get("horizon"),
            "summary": runner.summary_text(e),
        })
    return out


@router.post("", status_code=202)
async def start_job(body: StartBody) -> dict:
    try:
        return await runner.start(body.entry_id)
    except runner.EntryNotFound:
        raise HTTPException(404, "Saved scan not found")
    except store.ScanJobAlreadyLive as exc:
        raise HTTPException(409, {"message": "A job for this saved scan is already queued or running",
                                  "existing_id": exc.existing_id})
    except ValueError:
        raise HTTPException(422, "This saved scan cannot be started from the phone")


@router.get("")
async def list_jobs(db: AsyncSession = Depends(get_db)) -> dict:
    jobs = await store.list_jobs(db)
    last: dict[str, dict] = {}
    for job in jobs:                                   # newest first: the first per entry is its last run
        last.setdefault(job["entry_id"], job)
    entries = {e["id"]: e for e in _listed_entries()}
    latest = await latest_scheduled_scan_runs(db, list(entries))
    runs_by_entry = {}
    for entry_id, entry in entries.items():
        row = latest.get(entry_id)
        scheduled = run_view.run_summary(row, entry) if row is not None else None
        runs_by_entry[entry_id] = run_view.order_runs(last.get(entry_id), scheduled)
    return {"jobs": jobs, "lastByEntry": last, "runsByEntry": runs_by_entry}


@router.get("/scheduled/{run_id}")
async def get_scheduled_run(run_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    row = await get_scheduled_scan_run(db, run_id) if _RUN_ID.fullmatch(run_id) else None
    entry = scan_schedule_store.get(row.schedule_entry_id) if row is not None else None
    detail = run_view.run_detail(row, entry) if isinstance(entry, dict) else None
    if detail is None:
        raise HTTPException(404, "Run not found")
    return detail


@router.get("/{job_id}")
async def get_job(job_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    job = await store.get_job(db, job_id, include_result=True) if _ID.fullmatch(job_id) else None
    if job is None:
        raise HTTPException(404, "Job not found")
    result = job.pop("result", None)
    cards = result.get("candidates") if isinstance(result, dict) else None
    job["candidates"] = [compact_candidate(c, job["mode"]) for c in cards or [] if isinstance(c, dict)]
    return job


@router.post("/{job_id}/cancel")
async def cancel_job(job_id: str) -> dict:
    if not _ID.fullmatch(job_id):
        raise HTTPException(404, "Job not found")
    try:
        return await runner.cancel(job_id)
    except runner.JobNotFound:
        raise HTTPException(404, "Job not found")
    except runner.JobNotLive:
        raise HTTPException(409, "Job already finished")
