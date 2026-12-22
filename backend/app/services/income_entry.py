"""INCOME-SCANNER-T8 (#926): Gate 4 (entry timing) and Gate 5 (weekly RSI tier router).

Gate 4, on COMPLETED daily bars (today's still-forming bar is ignored, as in T7): the last
session's change against the session before must be a drop of `entry_timing.day_drop_min_pct`
to `day_drop_max_pct`, or the last close must sit `pullback_min_pct` to `pullback_max_pct` below
the highest daily high of the last `pullback_lookback_sessions` sessions. Otherwise the stock
waits ("wait for a red day", kept visible in `waiting`). Only candidates that passed Gate 3 reach
here, so the weekly trend is intact by construction.

Gate 5: Wilder RSI (`rsi_tiers.period`) on COMPLETED weekly closes picks the tier (daily RSI is
shown only). `rsi_tiers` are lower bounds: wait -> `waiting`; OTM / ATM put -> stays a
candidate; buy shares, long call and under every bound -> dropped at `rsi_tier` as "different
instrument, not an income setup".

Numbers are rounded to 2 decimals and the rules are decided on the rounded values, so what the
screen shows is what was tested (exactly -5.00% qualifies).

Runs on `candidate.symbol`, which after the T6 swap is the leveraged partner: the partner's
candles decide and the original (`mapped_from`) is never fetched.

SAFETY: Income code never imports an order, broker, exposure, daily-risk or auto-trade module
(tests/test_income_never_reaches_orders.py).
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Literal

from app.schemas.income import (
    DroppedStock, IncomeCandidate, IncomeEntryTrigger, IncomeGate, IncomeRsiTier, WaitingStock,
)
from app.services import income_config, income_trend
from app.services.history_gap_detector import is_nyse_trading_day
from app.services.indicator_compute import _wilder_rsi_last_two

logger = logging.getLogger(__name__)

EntryVerdict = Literal["pass", "wait_red_day", "wait_rsi", "other_instrument", "no_data"]

# RSI_TIER_ORDER key -> tier value, highest bound first.
_TIER_OF_KEY: dict[str, IncomeRsiTier] = {
    "wait_at_or_above": "wait", "otm_put": "otm_put", "atm_put": "atm_put",
    "buy_shares": "buy_shares", "long_call": "long_call",
}


def rsi_tier(cfg: dict, weekly_rsi: float) -> IncomeRsiTier:
    """The highest tier whose lower bound is at or below `weekly_rsi`; "below_tiers" under all."""
    bounds = cfg["rsi_tiers"]
    for key in income_config.RSI_TIER_ORDER:
        if weekly_rsi >= bounds[key]:
            return _TIER_OF_KEY[key]
    return "below_tiers"


def _num(v: float) -> str:
    return f"{v:g}"


def _previous_trading_day(d: date) -> date:
    prev = d - timedelta(days=1)
    while not is_nyse_trading_day(prev):
        prev -= timedelta(days=1)
    return prev


def _rsi(closes: list[float], period: int) -> float | None:
    pair = _wilder_rsi_last_two(closes, period)
    return None if pair is None else round(pair[1], 2)


def _tier_reason(cfg: dict, tier: IncomeRsiTier, weekly: float, daily: float | None) -> str:
    rt = cfg["rsi_tiers"]
    w = f"Weekly RSI {weekly:.2f}"
    if tier == "wait":
        d = "—" if daily is None else f"{daily:.2f}"
        return f"{w} is {_num(rt['wait_at_or_above'])} or above: wait (daily RSI {d})"
    if tier == "buy_shares":
        return (f"{w} ({_num(rt['buy_shares'])} to under {_num(rt['atm_put'])}): buy the shares; "
                f"different instrument, not an income setup")
    if tier == "long_call":
        return (f"{w} ({_num(rt['long_call'])} to under {_num(rt['buy_shares'])}): long-dated call; "
                f"different instrument, not an income setup")
    return f"{w} (under {_num(rt['long_call'])}, below every tier): not an income setup"


def evaluate_entry(cfg: dict, daily_candles: list[dict], *, now: datetime) -> dict:
    """Gates 4 and 5 for one stock (first failure wins). The numbers computed before the deciding
    step are returned whatever the verdict."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    et, rt = cfg["entry_timing"], cfg["rsi_tiers"]
    out: dict = {"verdict": "no_data", "gate": "entry_timing", "reason": None,
                 "day_change_pct": None, "pullback_pct": None, "recent_high": None,
                 "entry_triggers": [], "weekly_rsi": None, "daily_rsi": None, "rsi_tier": None}

    def fail(gate: IncomeGate, reason: str, verdict: EntryVerdict = "no_data") -> dict:
        out.update(verdict=verdict, gate=gate, reason=reason)
        return out

    if not daily_candles:
        return fail("entry_timing", "daily candles unavailable")
    try:  # validates every row (finite numbers, strict dates)
        weeks, _ = income_trend.completed_weekly_bars(daily_candles, now=now)
    except ValueError as exc:
        return fail("entry_timing", f"daily candles invalid: {exc}")
    days, expected_session = income_trend.completed_daily_bars(daily_candles, now=now)
    if not days or days[-1]["time"] != expected_session.isoformat():
        latest = days[-1]["time"] if days else "none"
        return fail("entry_timing", (f"daily bars are stale (latest bar {latest}, "
                                     f"expected session {expected_session.isoformat()})"))
    expected_prev = _previous_trading_day(expected_session).isoformat()
    if len(days) < 2 or days[-2]["time"] != expected_prev:
        got = days[-2]["time"] if len(days) >= 2 else "none"
        return fail("entry_timing", (f"previous session bar missing (latest {days[-1]['time']}, "
                                     f"previous bar {got}, expected {expected_prev})"))
    last_close, prev_close = float(days[-1]["close"]), float(days[-2]["close"])
    if last_close <= 0 or prev_close <= 0:
        return fail("entry_timing", "daily candles invalid: close must be > 0")
    lookback = int(et["pullback_lookback_sessions"])
    if len(days) < lookback:
        return fail("entry_timing", (f"daily history shorter than the {lookback}-session pullback "
                                     f"window (got {len(days)} sessions)"))
    recent_high = max(float(b["high"]) for b in days[-lookback:])
    if recent_high <= 0:
        return fail("entry_timing", "daily candles invalid: high must be > 0")

    # Gate 4: entry timing.
    day_change = round((last_close / prev_close - 1) * 100, 2)
    pullback = round((1 - last_close / recent_high) * 100, 2)
    triggers: list[IncomeEntryTrigger] = []
    if et["day_drop_min_pct"] <= -day_change <= et["day_drop_max_pct"]:
        triggers.append("day_drop")
    if et["pullback_min_pct"] <= pullback <= et["pullback_max_pct"]:
        triggers.append("pullback")
    out.update(day_change_pct=day_change, pullback_pct=pullback, recent_high=recent_high,
               entry_triggers=triggers)
    if not triggers:
        return fail("entry_timing", (
            f"Wait for a red day: last session {day_change:+.2f}%, {pullback:.2f}% below the "
            f"{lookback}-session high (entry needs a {_num(et['day_drop_min_pct'])}-"
            f"{_num(et['day_drop_max_pct'])}% one-day drop or a {_num(et['pullback_min_pct'])}-"
            f"{_num(et['pullback_max_pct'])}% pullback)"), verdict="wait_red_day")

    # Gate 5: RSI tier on completed weekly closes; daily RSI shown only.
    period = int(rt["period"])
    weekly_rsi = _rsi([float(b["close"]) for b in weeks], period)
    daily_rsi = _rsi([float(b["close"]) for b in days], period)
    out.update(weekly_rsi=weekly_rsi, daily_rsi=daily_rsi)
    if weekly_rsi is None:
        return fail("rsi_tier", (f"weekly RSI unavailable (need {period + 2} completed weekly bars, "
                                 f"got {len(weeks)})"))
    tier = rsi_tier(cfg, weekly_rsi)
    out["rsi_tier"] = tier
    if tier in ("otm_put", "atm_put"):
        out.update(verdict="pass", gate=None)
        return out
    verdict: EntryVerdict = "wait_rsi" if tier == "wait" else "other_instrument"
    return fail("rsi_tier", _tier_reason(cfg, tier, weekly_rsi, daily_rsi), verdict=verdict)


def apply_entry_gate(
    cfg: dict,
    candidates: list[IncomeCandidate],
    *,
    now: datetime,
    candles_fn: Callable[..., list[dict]] | None = None,
) -> tuple[list[IncomeCandidate], list[WaitingStock], list[DroppedStock]]:
    """Run Gates 4 and 5 on every candidate's own (post-swap) symbol.

    Returns (kept candidates ordered by lowest weekly RSI, waiting, dropped). The sort is stable,
    so equal RSIs keep their order; put ranking (T9) must keep weekly RSI as its tie-break.
    """
    fetch = candles_fn or income_trend.fetch_daily_candles
    kept: list[IncomeCandidate] = []
    waiting: list[WaitingStock] = []
    dropped: list[DroppedStock] = []
    for cand in candidates:
        try:
            candles = fetch(cfg, cand.symbol, now=now)
        except Exception as exc:
            logger.warning("income entry gate: candles failed for %s: %s", cand.symbol, exc)
            candles = []
        res = evaluate_entry(cfg, candles or [], now=now)
        if res["verdict"] == "pass":
            kept.append(cand.model_copy(update={
                k: res[k] for k in ("day_change_pct", "pullback_pct", "recent_high",
                                    "entry_triggers", "weekly_rsi", "daily_rsi", "rsi_tier")}))
            continue
        reason = res["reason"] + (f"; mapped from {cand.mapped_from}" if cand.mapped_from else "")
        if res["verdict"] in ("wait_red_day", "wait_rsi"):
            waiting.append(WaitingStock(symbol=cand.symbol, reason=reason))
        else:
            dropped.append(DroppedStock(symbol=cand.symbol, gate=res["gate"], reason=reason))
    kept.sort(key=lambda c: c.weekly_rsi)  # every kept row has a weekly RSI
    return kept, waiting, dropped
