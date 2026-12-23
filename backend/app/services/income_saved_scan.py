"""The saved Income scan (MOBILE-INCOME S1, #1073): a scan-schedule entry with mode "income".

The shared schedule code calls into this module, never the other way. It never imports an
order, broker, exposure, daily-risk or auto-trade module
(tests/test_income_never_reaches_orders.py).
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime

from app.schemas.income import IncomeScanRequest, IncomeScanResult
from app.services import income_scan, income_scan_jobs
from app.services.scan_job_results import is_stale

# The labels of INCOME_MODES in frontend/lib/incomeScan.ts.
INCOME_MODE_LABELS = {
    "monthly_churn": "Monthly churn",
    "low_risk_weekly": "Low-risk weekly",
    "set_and_forget": "Set-and-forget",
    "aggressive_assignment": "Aggressive assignment",
}


async def run_for_request(req: IncomeScanRequest) -> dict:
    """Run the Income scan in a worker thread and return the result as a JSON-safe dict:
    `model_dump_json` writes a non-finite float as null. Every error propagates."""
    result = await asyncio.to_thread(income_scan.run_income_scan, req)
    return json.loads(result.model_dump_json())


def summary_text(entry: dict) -> str:
    """"Income · <mode label>", plus " · beginner"; plain "Income" for an unknown mode."""
    req = entry.get("resolved_request")
    req = req if isinstance(req, dict) else {}
    mode = req.get("mode")
    label = INCOME_MODE_LABELS.get(mode) if isinstance(mode, str) else None
    if label is None:
        return "Income"
    return f"Income · {label}" + (" · beginner" if req.get("beginner_only") is True else "")


def trusted(result) -> dict | None:
    """A parsed stored result when it still matches today's schema (non-finite floats as
    null), else None: "result unavailable", never partly shown."""
    try:
        return json.loads(IncomeScanResult.model_validate(result).model_dump_json())
    except (ValueError, TypeError):          # pydantic's ValidationError is a ValueError
        return None


def trusted_json(result_json) -> dict | None:
    """`trusted` for the stored JSON text."""
    if not isinstance(result_json, (str, bytes)):
        return None
    try:
        result = json.loads(result_json)
    except (ValueError, TypeError, RecursionError):
        return None
    return trusted(result)


def candidate_count(trusted_result: dict) -> int:
    return len(trusted_result["candidates"])


def latest_manual_job() -> dict | None:
    """The PC desktop screen's newest succeeded Income job, or None. Read only."""
    return next((job for job in reversed(income_scan_jobs._jobs.values()) if job["status"] == "succeeded"), None)


def manual_view() -> tuple[dict, dict | None] | None:
    """(summary, trusted result or None) of `latest_manual_job`, shaped as
    `manual_run_view.manual_view`'s; None when the PC has no result."""
    job = latest_manual_job()
    if job is None:
        return None
    result = trusted(json.loads(job["result"].model_dump_json()))
    return {
        "id": job["id"], "origin": "manual", "entry_id": None, "profile_id": None, "profile_name": None,
        "mode": "income", "status": "succeeded", "created_at": job["created_at"], "started_at": None,
        "finished_at": job["finished_at"], "error": None,
        "candidate_count": candidate_count(result) if result is not None else None,
        "status_counts": None, "regime": None,
        "summary": summary_text({"resolved_request": {"mode": job["mode"], "beginner_only": job["beginner_only"]}}),
        "stale": result is not None and is_stale(datetime.fromisoformat(job["finished_at"])),
        "result_unavailable": result is None,
    }, result
