"""Income / Wheel scanner endpoints (INCOME-SCANNER-T1, #915): scan and display only.

T1 ships an EMPTY scan: the full result shape with no candidates and the market-safety
verdict "not_checked". The gates arrive in later tickets. This router never imports an
order, broker, exposure, daily-risk or auto-trade module
(tests/test_income_never_reaches_orders.py).
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException

from app.schemas.income import IncomeScanRequest, IncomeScanResult, MarketSafety
from app.services import income_config, income_universe

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/income", tags=["income"])


@router.post("/scan", response_model=IncomeScanResult)
def income_scan(body: IncomeScanRequest) -> IncomeScanResult:
    try:
        cfg = income_config.load_income_rules()
    except income_config.IncomeConfigError as exc:
        logger.error("income scan refused: %s", exc)
        raise HTTPException(status_code=503, detail="Income rules file is unusable; see /api/income/config-health")
    clouds = cfg["ripster"]
    candidates, dropped = income_universe.qualify_universe(cfg, beginner_only=body.beginner_only)
    return IncomeScanResult(
        mode=body.mode,
        beginner_only=body.beginner_only,
        label=cfg["labels"]["unvalidated"],
        nothing_sent_text=cfg["labels"]["nothing_sent"],
        market_safety=MarketSafety(verdict="not_checked"),
        candidates=candidates,
        dropped=dropped,
        unverified_ripster_clouds=[c for c in income_config.CLOUD_IDS if not clouds[c]["verified"]],
        config_warnings=[w["message"] for w in income_config.health()["warnings"]],
    )


@router.get("/config-health")
def income_config_health() -> dict:
    """Always 200: the payload carries the verdict (like /api/config/health)."""
    return income_config.health()
