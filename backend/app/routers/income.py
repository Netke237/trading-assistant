"""Income / Wheel scanner endpoints (INCOME-SCANNER-T1/T3/T7/T8, #915): scan and display only.

T3 evaluates Gate 1 (market safety) before returning candidates; T7 adds Gate 3 (trend);
T8 adds Gates 4 and 5 (entry timing, weekly RSI tier); T9 adds Gate 6 (the put to sell);
T10 runs Gates 2-6 for all four modes; T11 adds Gate 7 (earnings).
INCOME-SCAN-JOB (#971): the scan body lives in services/income_scan.py; /scan-jobs runs it as an
in-memory background job (services/income_scan_jobs.py) that the desktop starts and polls.
This router never imports an order, broker, exposure, daily-risk or auto-trade module
(tests/test_income_never_reaches_orders.py).
"""
from __future__ import annotations

import logging
import re

from fastapi import APIRouter, HTTPException

from app.schemas.income import IncomeScanJobView, IncomeScanRequest, IncomeScanResult
from app.services import income_config, income_scan_jobs
from app.services import income_scan as income_scan_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/income", tags=["income"])

_JOB_ID = re.compile(r"[0-9a-f]{32}")


@router.post("/scan", response_model=IncomeScanResult)
def income_scan(body: IncomeScanRequest) -> IncomeScanResult:
    """Synchronous scan (kept for direct callers; the desktop uses the job endpoints below)."""
    try:
        return income_scan_service.run_income_scan(body)
    except income_config.IncomeConfigError as exc:
        logger.error("income scan refused: %s", exc)
        raise HTTPException(status_code=503, detail=income_scan_jobs.ERROR_MESSAGES["config_unusable"])


@router.post("/scan-jobs", status_code=202, response_model=IncomeScanJobView)
async def start_income_scan_job(body: IncomeScanRequest) -> dict:
    """INCOME-SCAN-JOB (#971): start the scan in the background; 409 while one runs."""
    try:
        return await income_scan_jobs.start(body)
    except income_scan_jobs.IncomeJobAlreadyLive as exc:
        raise HTTPException(409, {"message": "An Income scan is already running", "existing": exc.existing})


@router.get("/scan-jobs/{job_id}", response_model=IncomeScanJobView)
async def get_income_scan_job(job_id: str) -> dict:
    job = income_scan_jobs.get(job_id) if _JOB_ID.fullmatch(job_id) else None
    if job is None:
        raise HTTPException(404, "Income scan job not found")
    return job


@router.get("/config-health")
def income_config_health() -> dict:
    """Always 200: the payload carries the verdict (like /api/config/health)."""
    return income_config.health()
