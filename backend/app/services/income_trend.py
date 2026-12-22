"""INCOME-SCANNER-T7 (#925): Gate 3, the per-stock trend gate.

Ripster clouds 2, 3 and 4 (cloud 1 off) on each candidate's COMPLETED weekly bars, then on its
COMPLETED daily bars. Weekly under `ripster.weekly_green_clouds_min` -> paused; daily under
`ripster.daily_green_clouds_min` -> waiting ("hold off today"); missing, stale, short or corrupt
history -> dropped at the `trend` gate (fails closed, never guessed).

Runs on `candidate.symbol`, which after the T6 swap is the leveraged partner, so the partner's
candles decide and the original (`mapped_from`) is never fetched.

Completed bars only, like the QQQ check (T3): today's still-forming daily bar and the current
week's bar are ignored, so an intraday drop (Gate 4's entry signal) cannot flip the trend.

SAFETY: Income code never imports an order, broker, exposure, daily-risk or auto-trade module
(tests/test_income_never_reaches_orders.py).
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date, datetime
from typing import Literal

from app.schemas.income import DroppedStock, IncomeCandidate, PausedStock, WaitingStock
from app.services import income_config, income_indicators, income_market_safety
from app.services.scheduling_tz import MARKET_TZ

logger = logging.getLogger(__name__)

_MIN_DAILY_BARS = 650  # same window as the QQQ weekly check (T3)

TrendVerdict = Literal["pass", "paused", "hold", "no_data"]


def fetch_daily_candles(cfg: dict, symbol: str, *, now: datetime) -> list[dict]:
    """Uncached daily OHLCV for `symbol`, long enough for the slowest weekly cloud."""
    max_slow = max(int(cfg["ripster"][c]["slow"]) for c in income_config.CLOUD_IDS)
    bars = max(_MIN_DAILY_BARS, max_slow * 7)
    calendar_days = max(400, int(bars * 1.75))
    return income_market_safety._fetch_history_uncached(
        symbol, calendar_days=calendar_days, end_date=now.astimezone(MARKET_TZ).date())


def completed_weekly_bars(daily_candles: list[dict], *, now: datetime) -> tuple[list[dict], date]:
    """ISO-week bars up to the latest COMPLETED week, and that week's expected last trading day.

    Raises ValueError on any corrupt daily row (build_weekly_bars validates every row).
    """
    all_weeks = income_indicators.build_weekly_bars(daily_candles)
    expected_last_day = income_indicators.expected_completed_week_last_trading_day(now)
    expected_iso = expected_last_day.isocalendar()
    expected_week = (expected_iso.year, expected_iso.week)
    weeks = [b for b in all_weeks if income_indicators.iso_week_key(b["time"]) <= expected_week]
    return weeks, expected_last_day


def completed_daily_bars(daily_candles: list[dict], *, now: datetime) -> tuple[list[dict], date]:
    """Daily bars dated up to the last COMPLETED session (today's forming bar dropped), and that
    session's date. One bar per date, last occurrence wins. Does not validate the rows."""
    expected_session = income_market_safety._expected_session_date(now.astimezone(MARKET_TZ))
    by_date = {row["time"]: row for row in daily_candles}
    days = [by_date[k] for k in sorted(by_date) if k <= expected_session.isoformat()]
    return days, expected_session


def _verdict(verdict: TrendVerdict, reason: str | None, weekly: int | None = None,
             daily: int | None = None) -> dict:
    return {"verdict": verdict, "reason": reason, "weekly_green": weekly, "daily_green": daily}


def _insufficient(label: str, res: dict) -> str:
    missing = [c for c, info in res["clouds"].items() if info["state"] == "unavailable"]
    return (f"{label} history insufficient for Ripster {', '.join(missing)} "
            f"(need {res['min_bars_needed']} {label} bars, got {res['bar_count']})")


def evaluate_stock_trend(cfg: dict, daily_candles: list[dict], *, now: datetime) -> dict:
    """Gate 3 verdict for one stock: pass | paused | hold | no_data (first failure wins)."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    rip = cfg["ripster"]
    if not daily_candles:
        return _verdict("no_data", "daily candles unavailable")

    # Weekly: identical procedure to the QQQ check in income_market_safety.
    try:
        weeks, expected_last_day = completed_weekly_bars(daily_candles, now=now)
    except ValueError as exc:
        return _verdict("no_data", f"daily candles invalid: {exc}")
    if not weeks:
        return _verdict("no_data", "completed weekly bars unavailable")
    if weeks[-1]["time"] != expected_last_day.isoformat():
        return _verdict("no_data", (
            f"weekly bars are incomplete or stale (latest bar {weeks[-1]['time']}, "
            f"expected completed week ending {expected_last_day.isoformat()})"))
    w_min = int(rip["weekly_green_clouds_min"])
    wres = income_indicators.evaluate_ripster_clouds(weeks, rip, min_green=w_min)
    if not wres["complete"]:
        return _verdict("no_data", _insufficient("weekly", wres))
    if not wres["passed"]:
        return _verdict("paused", (
            f"Weekly trend red: {wres['green_count']} of 3 Ripster clouds green "
            f"(need at least {w_min})"), weekly=wres["green_count"])

    # Daily: completed sessions only (build_weekly_bars already validated every row).
    days, expected_session = completed_daily_bars(daily_candles, now=now)
    if not days:
        return _verdict("no_data", "completed daily bars unavailable")
    if days[-1]["time"] != expected_session.isoformat():
        return _verdict("no_data", (
            f"daily bars are stale (latest bar {days[-1]['time']}, "
            f"expected session {expected_session.isoformat()})"))
    d_min = int(rip["daily_green_clouds_min"])
    dres = income_indicators.evaluate_ripster_clouds(days, rip, min_green=d_min)
    if not dres["complete"]:
        return _verdict("no_data", _insufficient("daily", dres))
    if not dres["passed"]:
        return _verdict("hold", (
            f"Daily trend red: {dres['green_count']} of 3 Ripster clouds green "
            f"(need at least {d_min}); hold off today"),
            weekly=wres["green_count"], daily=dres["green_count"])
    return _verdict("pass", None, weekly=wres["green_count"], daily=dres["green_count"])


def apply_trend_gate(
    cfg: dict,
    candidates: list[IncomeCandidate],
    *,
    now: datetime,
    candles_fn: Callable[..., list[dict]] | None = None,
) -> tuple[list[IncomeCandidate], list[PausedStock], list[WaitingStock], list[DroppedStock]]:
    """Run Gate 3 on every candidate's own (post-swap) symbol; return the four lists."""
    fetch = candles_fn or fetch_daily_candles
    kept: list[IncomeCandidate] = []
    paused: list[PausedStock] = []
    waiting: list[WaitingStock] = []
    dropped: list[DroppedStock] = []
    for cand in candidates:
        try:
            candles = fetch(cfg, cand.symbol, now=now)
        except Exception as exc:
            logger.warning("income trend gate: candles failed for %s: %s", cand.symbol, exc)
            candles = []
        res = evaluate_stock_trend(cfg, candles or [], now=now)
        if res["verdict"] == "pass":
            kept.append(cand.model_copy(update={
                "weekly_green_clouds": res["weekly_green"], "daily_green_clouds": res["daily_green"]}))
            continue
        reason = res["reason"] + (f"; mapped from {cand.mapped_from}" if cand.mapped_from else "")
        if res["verdict"] == "paused":
            paused.append(PausedStock(symbol=cand.symbol, reason=reason))
        elif res["verdict"] == "hold":
            waiting.append(WaitingStock(symbol=cand.symbol, reason=reason))
        else:
            dropped.append(DroppedStock(symbol=cand.symbol, gate="trend", reason=reason))
    return kept, paused, waiting, dropped
