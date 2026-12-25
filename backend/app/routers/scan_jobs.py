"""Phone-started scan jobs: /api/scan-jobs (MOBILE-P2-SCAN-JOBS T3).

A job runs one saved scan (a scan-schedule entry) in the background. Responses
carry only stored columns and the fixed error codes, never exception text; the
detail view projects the stored result into compact candidate cards without
computing anything.

MOBILE-SCHEDULED-RESULTS T1: the list also carries each saved scan's latest
scheduled run next to its last phone job (`runsByEntry`, newest first), and
`GET /scheduled/{run_id}` opens one scheduled run; services/scheduled_run_view.py
decides the order, the error code and whether a stored result may be shown.

MOBILE-SCAN-RESULTS-812 T2 (all GET): the PC's last manual scans (`/manual`,
`/manual/{mode}`; services/manual_run_view.py, and `/manual/income` from
services/income_saved_scan.py) and one whitelisted trade card
per candidate (`/manual/{mode}/{scan_id}/card/{symbol}`, `/{job_id}/card/{symbol}`,
`/scheduled/{run_id}/card/{symbol}`; services/phone_trade_card.py). A card is
served only from a trusted result; every error is a fixed message.
"""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.services import income_saved_scan
from app.services import linked_reads
from app.services import scan_job_runner as runner
from app.services import scan_job_store as store
from app.services import manual_run_view as manual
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
            if isinstance(e, dict) and e.get("mode") in ("options", "stocks", "income") and e.get("id")]


@router.get("/entries")
async def list_entries() -> list[dict]:
    """The saved scans the phone may start (every stored scan-schedule entry)."""
    out = []
    for e in _listed_entries():
        req = e.get("resolved_request") if isinstance(e.get("resolved_request"), dict) else {}
        if e["mode"] == "income":
            req = {}                                       # no direction and no horizon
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


def _manual_held(mode: str):
    """(held result object or None, stocks marker matches) read at call time from the PC's globals."""
    if mode == "options":
        from app.routers import scan as scan_mod
        return scan_mod._last_result, False
    from app.routers import stock_scan as stock_mod
    held = stock_mod._last_stock_result
    return held, held is not None and held.scan_id == stock_mod._completed_scan_id


def _manual_view(mode: str):
    held, marker_ok = _manual_held(mode)
    return manual.manual_view(held, mode, stocks_marker_ok=marker_ok)


def _unverified(result) -> dict:
    """`identity_unverified: true` on a response whose contracts cannot be verified (#936):
    the saved report was replaced, or the run was saved before the check."""
    return {"identity_unverified": True} if linked_reads.identity_unverified(result) else {}


def _card_response(mode: str, origin: str, run_id: str, finished_at, result, symbol: str, **extra) -> dict:
    if not manual.SYMBOL.fullmatch(symbol):
        raise HTTPException(404, "Candidate not found")
    found = manual.find_card(result, symbol)
    if found is None:
        raise HTTPException(404, "Candidate not found")
    view = manual.card_for_mode(found, mode)
    if view is None:
        raise HTTPException(404, "Trade card not available")
    return {"mode": mode, "origin": origin, "id": run_id, **extra, "finished_at": finished_at, "card": view}


@router.get("/manual")
async def get_manual_runs() -> dict:
    out = {}
    for mode in manual.MODES:
        view = _manual_view(mode)
        out[mode] = view[0] if view is not None else None
    income = income_saved_scan.manual_view()
    out["income"] = income[0] if income is not None else None
    return out


@router.get("/manual/income")                          # before "/manual/{mode}", which would take it
async def get_manual_income_run() -> dict:
    view = income_saved_scan.manual_view()
    if view is None:
        raise HTTPException(404, "No manual run")
    summary, result = view
    return {**summary, "candidates": [], "income": result}


@router.get("/manual/{mode}")
async def get_manual_run(mode: str) -> dict:
    view = _manual_view(mode) if mode in manual.MODES else None
    if view is None:
        raise HTTPException(404, "No manual run")
    return manual.manual_detail(*view)


@router.get("/manual/{mode}/{scan_id}/card/{symbol}")
async def get_manual_card(mode: str, scan_id: str, symbol: str) -> dict:
    view = _manual_view(mode) if mode in manual.MODES and manual.SCAN_ID.fullmatch(scan_id) else None
    if view is None:
        raise HTTPException(404, "No manual run")
    summary, trusted = view
    if summary["id"] != scan_id:
        raise HTTPException(404, "Scan replaced by a newer run")
    if trusted is None:
        raise HTTPException(404, "Result unavailable")
    return _card_response(mode, "manual", scan_id, summary["finished_at"], trusted, symbol, scan_id=scan_id,
                          **_unverified(trusted))


@router.get("/scheduled/{run_id}/card/{symbol}")
async def get_scheduled_card(run_id: str, symbol: str, db: AsyncSession = Depends(get_db)) -> dict:
    row = await get_scheduled_scan_run(db, run_id) if _RUN_ID.fullmatch(run_id) else None
    entry = scan_schedule_store.get(row.schedule_entry_id) if row is not None else None
    summary = run_view.run_summary(row, entry) if isinstance(entry, dict) else None
    if summary is not None and summary["mode"] == "income":
        raise HTTPException(404, "Trade card not available")
    if summary is None or summary["status"] != "succeeded" or summary["result_unavailable"]:
        raise HTTPException(404, "Run not found")
    result = await linked_reads.check(db, row.result_json,
                                      run_view.trusted_result(row.result_json, summary["mode"]),
                                      summary["mode"])
    return _card_response(summary["mode"], "schedule", run_id, summary["finished_at"], result, symbol,
                          **_unverified(result))


@router.get("/{job_id}/card/{symbol}")
async def get_job_card(job_id: str, symbol: str, db: AsyncSession = Depends(get_db)) -> dict:
    job = await store.get_job(db, job_id, include_result=True) if _ID.fullmatch(job_id) else None
    if job is not None and job["mode"] == "income":
        raise HTTPException(404, "Trade card not available")
    result = await linked_reads.checked_job(db, job) if job is not None and job["status"] == "succeeded" else None
    if result is None:
        raise HTTPException(404, "Job not found")
    return _card_response(job["mode"], "phone", job_id, job["finished_at"], result, symbol,
                          **_unverified(result))


@router.get("/scheduled/{run_id}")
async def get_scheduled_run(run_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    row = await get_scheduled_scan_run(db, run_id) if _RUN_ID.fullmatch(run_id) else None
    entry = scan_schedule_store.get(row.schedule_entry_id) if row is not None else None
    summary = run_view.run_summary(row, entry) if isinstance(entry, dict) else None
    if summary is None:
        raise HTTPException(404, "Run not found")
    if summary["mode"] == "income":
        return run_view.run_detail(row, entry)
    trusted = (run_view.trusted_result(row.result_json, summary["mode"])
               if summary["status"] == "succeeded" else None)
    checked = await linked_reads.check(db, row.result_json, trusted, summary["mode"])
    return {**run_view.run_detail(row, entry, checked=checked), **_unverified(checked)}


@router.get("/{job_id}")
async def get_job(job_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    job = await store.get_job(db, job_id, include_result=True) if _ID.fullmatch(job_id) else None
    if job is None:
        raise HTTPException(404, "Job not found")
    if job["mode"] == "income":
        result = job.pop("result", None)
        # Returns before linked_reads and order_hint: an Income run never reaches the order path.
        job["candidates"] = []
        job["income"] = income_saved_scan.trusted(result) if job["status"] == "succeeded" else None
        return job
    # The order hint only for a result the order path trusts (phone_order._load_result),
    # and that result's cards as the order path reads them (linked_reads.check).
    trusted = await linked_reads.checked_job(db, job) if job["status"] == "succeeded" else None
    result = job.pop("result", None)
    if trusted is not None:
        result = trusted
        job.update(_unverified(trusted))
    cards = result.get("candidates") if isinstance(result, dict) else None
    from app.services.phone_order import order_hint     # late: phone_order imports this router lazily

    job["candidates"] = [{
        **compact_candidate(c, job["mode"]),
        "order_hint": order_hint(trusted, c, job["mode"], origin="phone", run_id=job_id,
                                 finished_at=job["finished_at"]) if trusted is not None else None,
    } for c in cards or [] if isinstance(c, dict)]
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
