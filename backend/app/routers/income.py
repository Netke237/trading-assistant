"""Income / Wheel scanner endpoints (INCOME-SCANNER-T1/T3/T7/T8, #915): scan and display only.

T3 evaluates Gate 1 (market safety) before returning candidates; T7 adds Gate 3 (trend);
T8 adds Gates 4 and 5 (entry timing, weekly RSI tier); T9 adds Gate 6 (the put to sell).
This router never imports an order, broker, exposure, daily-risk or auto-trade module
(tests/test_income_never_reaches_orders.py).
"""
from __future__ import annotations

import logging
from datetime import datetime

from fastapi import APIRouter, HTTPException

from app.schemas.income import (
    IncomeIvThresholds, IncomeScanRequest, IncomeScanResult, PausedStock, WaitingStock,
)
from app.services import (
    income_chain, income_config, income_entry, income_market_safety, income_put_selection, income_swap,
    income_trend, income_universe,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/income", tags=["income"])


def _memo_candles():
    """One daily-candles fetch per symbol per scan, shared by Gates 3-5. Looks up
    income_trend.fetch_daily_candles at call time; a raised fetch is not cached."""
    cache: dict[str, list[dict]] = {}

    def candles(cfg: dict, symbol: str, *, now: datetime) -> list[dict]:
        if symbol not in cache:
            cache[symbol] = income_trend.fetch_daily_candles(cfg, symbol, now=now)
        return cache[symbol]
    return candles


def _memo_chain():
    """One put-chain and one spot-price fetch per symbol per scan, shared by Gate 2 (IV), the
    T6 swap and Gate 6 (put), so the IV and the put come from the same rows and the same price.
    Looks up income_chain.fetch_income_put_chain / fetch_spot_price at call time; a raised
    fetch is not cached."""
    chains: dict[tuple, dict] = {}
    spots: dict[str, float | None] = {}

    def chain(symbol: str, dte_min: int, dte_max: int, **kw) -> dict:
        key = (symbol, dte_min, dte_max)
        if key not in chains:
            chains[key] = income_chain.fetch_income_put_chain(symbol, dte_min, dte_max, **kw)
        return chains[key]

    def spot(symbol: str) -> float | None:
        if symbol not in spots:
            spots[symbol] = income_chain.fetch_spot_price(symbol)
        return spots[symbol]
    return chain, spot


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
    paused: list[PausedStock] = []
    waiting: list[WaitingStock] = []
    if safety.verdict == "safe":
        candidates, dropped = income_universe.qualify_universe(cfg, beginner_only=body.beginner_only)
        if body.mode == "monthly_churn":
            chain, spot = _memo_chain()
            candidates = income_chain.enrich_candidates_with_iv(
                cfg, candidates, mode=body.mode, chain_fn=chain, spot_fn=spot)
            candidates, swap_dropped = income_swap.apply_leveraged_swap(
                cfg, candidates, mode=body.mode, beginner_only=body.beginner_only,
                chain_fn=chain, spot_fn=spot)
            dropped = dropped + swap_dropped
            # Gates 3-5 run on the post-swap symbol, so a partner's own candles decide.
            now = income_market_safety._now_et()
            candles = _memo_candles()
            candidates, paused, waiting, trend_dropped = income_trend.apply_trend_gate(
                cfg, candidates, now=now, candles_fn=candles)
            candidates, entry_waiting, entry_dropped = income_entry.apply_entry_gate(
                cfg, candidates, now=now, candles_fn=candles)
            # Gate 6: the put to sell, from the same memoised chain rows (display only).
            candidates, put_dropped = income_put_selection.apply_put_selection(
                cfg, candidates, mode=body.mode, chain_fn=chain, spot_fn=spot)
            waiting = waiting + entry_waiting
            dropped = dropped + trend_dropped + entry_dropped + put_dropped
        else:
            warnings.append(
                f"Chain fetch, IV gate, trend gate, entry timing and RSI tier, and put selection "
                f"currently run for monthly_churn only; "
                f"{body.mode} lands in T10 (#928)."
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
        paused=paused,
        waiting=waiting,
        dropped=dropped,
        unverified_ripster_clouds=[c for c in income_config.CLOUD_IDS if not clouds[c]["verified"]],
        config_warnings=warnings,
        iv_thresholds=iv_thresholds,
    )


@router.get("/config-health")
def income_config_health() -> dict:
    """Always 200: the payload carries the verdict (like /api/config/health)."""
    return income_config.health()
