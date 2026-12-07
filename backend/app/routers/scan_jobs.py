"""Phone-started scan jobs: /api/scan-jobs (MOBILE-P2-SCAN-JOBS T3).

A job runs one saved scan (a scan-schedule entry) in the background. Responses
carry only stored columns and the fixed error codes, never exception text; the
detail view projects the stored result into compact candidate cards without
computing anything.
"""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.services import scan_job_runner as runner
from app.services import scan_job_store as store
from app.services.scan_schedule_store import scan_schedule_store

router = APIRouter(prefix="/api/scan-jobs", tags=["scan-jobs"])

_ID = re.compile(r"[0-9a-f]{32}")


class StartBody(BaseModel):
    entry_id: str


def _get(d, *path):
    for key in path:
        if not isinstance(d, dict):
            return None
        d = d.get(key)
    return d


def compact_candidate(card: dict, mode: str) -> dict:
    """Stored fields only, renamed to one shape; a missing field is None."""
    if mode == "stocks":
        return {
            "symbol": card.get("symbol"), "price": card.get("price"), "score": card.get("stock_score"),
            "status": card.get("stock_status"), "regime_alignment": _get(card, "sentiment", "alignment"),
            "iv_rank": None, "event_days": card.get("next_event_days"),
            "event_label": card.get("next_event_label"), "event_veto": card.get("earnings_veto"),
            "reward_risk": _get(card, "strategy", "rr_ratio"),
        }
    return {
        "symbol": card.get("symbol"), "price": card.get("price"), "score": card.get("stockScore"),
        "status": card.get("finalStatus"), "regime_alignment": _get(card, "sentiment", "alignment"),
        "iv_rank": _get(card, "contractDetails", "ivRank"), "event_days": card.get("nextEventDays"),
        "event_label": card.get("nextEventLabel"), "event_veto": card.get("earningsVeto"),
        "reward_risk": card.get("rrRatio"),
    }


@router.get("/entries")
async def list_entries() -> list[dict]:
    """The saved scans the phone may start (every stored scan-schedule entry)."""
    out = []
    for e in scan_schedule_store.list():
        if not isinstance(e, dict) or e.get("mode") not in ("options", "stocks") or not e.get("id"):
            continue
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
    return {"jobs": jobs, "lastByEntry": last}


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
