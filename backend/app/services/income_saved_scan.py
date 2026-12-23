"""A saved Income scan: a scan-schedule entry with mode "income" (MOBILE-INCOME #972, ADR 0006).

Holds what the shared schedule and scan-job code needs to know about Income; that code calls
into this module, never the other way. Scan only: Income code never reaches an order, broker,
exposure, daily-risk or auto-trade module (tests/test_income_never_reaches_orders.py).
"""
from __future__ import annotations

import asyncio
import json

from app.schemas.income import IncomeScanRequest
from app.services import income_scan

# The same words as INCOME_MODES in frontend/lib/incomeScan.ts.
INCOME_MODE_LABELS = {
    "monthly_churn": "Monthly churn",
    "low_risk_weekly": "Low-risk weekly",
    "set_and_forget": "Set-and-forget",
    "aggressive_assignment": "Aggressive assignment",
}


async def run_for_request(req: IncomeScanRequest) -> dict:
    """The scan on a worker thread, as a JSON-safe dict (pydantic writes a non-finite float
    as null). IncomeConfigError and every other exception propagate."""
    result = await asyncio.to_thread(income_scan.run_income_scan, req)
    return json.loads(result.model_dump_json())


def summary_text(entry: dict) -> str:
    """"Income · <mode label>", plus " · beginner"; "Income" for an unknown or missing mode."""
    req = entry.get("resolved_request") if isinstance(entry.get("resolved_request"), dict) else {}
    label = INCOME_MODE_LABELS.get(str(req.get("mode")))
    if label is None:
        return "Income"
    beginner = " · beginner" if req.get("beginner_only") is True else ""
    return f"Income · {label}{beginner}"
