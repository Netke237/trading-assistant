"""Income / Wheel scanner endpoints (INCOME-SCANNER-T1/T3, #915): scan and display only.

T3 evaluates Gate 1 (market safety) before returning candidates. This router never imports
an order, broker, exposure, daily-risk or auto-trade module
(tests/test_income_never_reaches_orders.py).
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException

from app.schemas.income import IncomeIvThresholds, IncomeScanRequest, IncomeScanResult
from app.services import income_chain, income_config, income_market_safety, income_swap, income_universe

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/income", tags=["income"])


@router.post("/scan", response_model=IncomeScanResult)
def income_scan(body: IncomeScanRequest) -> IncomeScanResult:
    try:
        cfg = income_config.load_income_rules()
    except income_config.IncomeConfigError as exc:
        logger.error("income scan refused: %s", exc)
        raise HTTPException(status_code=503, detail="Income rules file is unusable; see /api/income/config-health")

    qqq_daily, vix_daily, live_vix = income_market_safety.fetch_market_safety_inputs(cfg)
    safety = income_market_safety.evaluate_market_safety(
        cfg,
        qqq_daily=qqq_daily,
        vix_daily=vix_daily,
        live_vix=live_vix,
    )

    warnings = [w["message"] for w in income_config.health()["warnings"]]
    if safety.macro_events_out_of_date and not any("macro" in w.lower() for w in warnings):
        warnings.append(income_market_safety._MACRO_OUT_OF_DATE_MSG)

    clouds = cfg["ripster"]
    uni = cfg["universe"]
    iv_thresholds = IncomeIvThresholds(
        min_iv_pct=float(uni["min_iv_pct"]),
        iv_sweet_spot_low_pct=float(uni["iv_sweet_spot_low_pct"]),
        iv_sweet_spot_high_pct=float(uni["iv_sweet_spot_high_pct"]),
        iv_flag_above_pct=float(uni["iv_flag_above_pct"]),
    )
    if safety.verdict == "safe":
        candidates, dropped = income_universe.qualify_universe(cfg, beginner_only=body.beginner_only)
        if body.mode == "monthly_churn":
            candidates = income_chain.enrich_candidates_with_iv(cfg, candidates, mode=body.mode)
            candidates, swap_dropped = income_swap.apply_leveraged_swap(
                cfg, candidates, mode=body.mode, beginner_only=body.beginner_only)
            dropped = dropped + swap_dropped
        else:
            warnings.append(
                f"Chain fetch and IV gate currently run for monthly_churn only; {body.mode} lands in T10 (#928)."
            )
    else:
        candidates, dropped = [], []
    return IncomeScanResult(
        mode=body.mode,
        beginner_only=body.beginner_only,
        label=cfg["labels"]["unvalidated"],
        nothing_sent_text=cfg["labels"]["nothing_sent"],
        market_safety=safety,
        candidates=candidates,
        paused=[],
        waiting=[],
        dropped=dropped,
        unverified_ripster_clouds=[c for c in income_config.CLOUD_IDS if not clouds[c]["verified"]],
        config_warnings=warnings,
        iv_thresholds=iv_thresholds,
    )


@router.get("/config-health")
def income_config_health() -> dict:
    """Always 200: the payload carries the verdict (like /api/config/health)."""
    return income_config.health()
