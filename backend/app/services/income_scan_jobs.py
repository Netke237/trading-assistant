"""The Income scan as an in-memory background job (INCOME-SCAN-JOB, #971).

One scan takes at least 22-32 s (80 Tradier calls at the governor's 2 requests/s in the
worst case; measured on #971), so the desktop starts a job and polls it instead of holding
one request open. Jobs live in this process only: no database table, no notification, no
scheduler semaphore (the synchronous endpoint never took it either). A restart loses every
job; the poller then gets 404.

- One live job at a time: a second scan would share the same Tradier bucket and slow both.
- The scan runs in a worker thread (`asyncio.to_thread`), like the synchronous `def`
  endpoint did, so Tradier admission waits never block the event loop.
- `result` is the IncomeScanResult model object, never pre-dumped: the router serialises it
  through `response_model`, the same path as POST /api/income/scan, so the JSON is the same.
- `error` is a fixed code and `message` its fixed text; exception text never reaches a job.

Never imports an order, broker, exposure, daily-risk or auto-trade module
(tests/test_income_never_reaches_orders.py).
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from datetime import datetime, timezone

from app.schemas.income import IncomeScanRequest
from app.services import income_config, income_scan

logger = logging.getLogger(__name__)

ERROR_MESSAGES = {
    "config_unusable": income_scan.CONFIG_UNUSABLE_MESSAGE,
    "scan_failed": "Income scan failed.",
}
KEEP_FINISHED = 20

_jobs: dict[str, dict] = {}            # insertion order = creation order
_tasks: dict[str, asyncio.Task] = {}   # strong references, so a running task is not collected


class IncomeJobAlreadyLive(Exception):
    def __init__(self, existing: dict):
        super().__init__("an Income scan is already running")
        self.existing = existing


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def view(job: dict) -> dict:
    """The job as the API shows it: `result` only once it succeeded."""
    out = {k: v for k, v in job.items() if k not in ("result", "_t0")}
    out["result"] = job["result"] if job["status"] == "succeeded" else None
    return out


def _live() -> dict | None:
    return next((j for j in _jobs.values() if j["status"] == "running"), None)


async def start(body: IncomeScanRequest) -> dict:
    """Create and spawn a job. Raises IncomeJobAlreadyLive (carrying the live job's view)."""
    live = _live()
    if live is not None:
        raise IncomeJobAlreadyLive(view(live))
    job_id = uuid.uuid4().hex
    job = {
        "id": job_id, "status": "running", "mode": body.mode, "beginner_only": body.beginner_only,
        "created_at": _now_iso(), "finished_at": None, "elapsed_s": None,
        "error": None, "message": None, "result": None, "_t0": time.monotonic(),
    }
    _jobs[job_id] = job
    task = asyncio.create_task(_run(job_id, body), name=f"income-scan-job-{job_id}")
    _tasks[job_id] = task
    task.add_done_callback(lambda t, jid=job_id: _tasks.pop(jid, None) if _tasks.get(jid) is t else None)
    return view(job)


async def _run(job_id: str, body: IncomeScanRequest) -> None:
    job = _jobs[job_id]
    try:
        result = await asyncio.to_thread(income_scan.run_income_scan, body)
        job.update(status="succeeded", result=result)
    except income_config.IncomeConfigError as exc:
        logger.error("income scan job %s refused: %s", job_id, exc)
        job.update(status="failed", error="config_unusable", message=ERROR_MESSAGES["config_unusable"])
    except Exception:
        logger.error("income scan job %s failed", job_id, exc_info=True)
        job.update(status="failed", error="scan_failed", message=ERROR_MESSAGES["scan_failed"])
    job["finished_at"] = _now_iso()
    job["elapsed_s"] = round(time.monotonic() - job["_t0"], 1)
    logger.info("income scan job %s (%s) %s in %.1fs", job_id, body.mode, job["status"], job["elapsed_s"])
    _prune()


def _prune() -> None:
    """Keep every live job and the newest KEEP_FINISHED finished ones."""
    finished = [jid for jid, j in _jobs.items() if j["status"] != "running"]
    for jid in finished[:-KEEP_FINISHED] if len(finished) > KEEP_FINISHED else []:
        _jobs.pop(jid, None)


def get(job_id: str) -> dict | None:
    job = _jobs.get(job_id)
    return view(job) if job is not None else None


def latest_succeeded_job() -> dict | None:
    """The newest succeeded job's record, `result` as the model object, or None. Read only."""
    return next((j for j in reversed(_jobs.values()) if j["status"] == "succeeded"), None)


def _reset_for_tests() -> None:
    _jobs.clear()
    _tasks.clear()
