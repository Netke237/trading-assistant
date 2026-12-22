"""Income / Wheel scanner technical helpers (INCOME-SCANNER-T3, #921).

Pure helpers for NYSE early-close session boundaries, ISO weekly bar resampling from
daily OHLCV candles, and Ripster EMA clouds (clouds 2, 3, 4; cloud 1 is off).

SAFETY: Income code never imports an order, broker, exposure, daily-risk or auto-trade
module (tests/test_income_never_reaches_orders.py). Uses scheduling_tz.MARKET_TZ and
history_gap_detector.is_nyse_trading_day directly — never imports market_session or
composite_trigger_evaluator (which lazy-load DB models).
"""
from __future__ import annotations

import math
import re
from datetime import date, datetime, time, timedelta
from typing import Any

from app.services import income_config
from app.services.history_gap_detector import is_nyse_trading_day
from app.services.indicator_compute import _ema_seeded
from app.services.scheduling_tz import MARKET_TZ

_STRICT_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_REGULAR_CLOSE = time(16, 0)
_EARLY_CLOSE = time(13, 0)


def _finite_float(val: Any, label: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"{label} must be a finite number")
    out = float(val)
    if not math.isfinite(out):
        raise ValueError(f"{label} must be finite")
    return out


def _parse_bar_date(val: Any) -> date:
    if not isinstance(val, str) or not _STRICT_DATE_RE.fullmatch(val):
        raise ValueError(f"bar time must be YYYY-MM-DD (got {val!r})")
    return date.fromisoformat(val)


def nyse_session_close_time(d: date) -> time:
    """Return regular NYSE equity close time in MARKET_TZ (13:00 on early-close half-days, else 16:00)."""
    if not is_nyse_trading_day(d):
        return _REGULAR_CLOSE
    # Black Friday: Friday immediately after Thanksgiving (4th Thursday of November).
    if d.month == 11 and d.weekday() == 4:
        first_thu_nov = 1 + (3 - date(d.year, 11, 1).weekday()) % 7
        thanksgiving = date(d.year, 11, first_thu_nov + 21)
        if d == thanksgiving + timedelta(days=1):
            return _EARLY_CLOSE
    # Christmas Eve (when it is a trading day; when Dec 25 is Sat, Dec 24 is already closed).
    if d.month == 12 and d.day == 24:
        return _EARLY_CLOSE
    # July 3 (when it is a trading day; when Jul 4 is Sat, Jul 3 is already closed).
    if d.month == 7 and d.day == 3:
        return _EARLY_CLOSE
    return _REGULAR_CLOSE


def iso_week_key(iso_date: str) -> tuple[int, int]:
    """ISO (year, week) tuple for a strict YYYY-MM-DD string."""
    d = _parse_bar_date(iso_date)
    iso = d.isocalendar()
    return (iso.year, iso.week)


def expected_completed_week_last_trading_day(now: datetime) -> date:
    """Return the last NYSE trading day of the latest COMPLETED trading week at aware `now`."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now_et = now.astimezone(MARKET_TZ)
    d = now_et.date()
    monday = d - timedelta(days=d.weekday())
    last_trading_day = monday + timedelta(days=4)
    while last_trading_day >= monday and not is_nyse_trading_day(last_trading_day):
        last_trading_day -= timedelta(days=1)
    if last_trading_day >= monday and (
        d > last_trading_day
        or (d == last_trading_day and now_et.time() >= nyse_session_close_time(last_trading_day))
    ):
        return last_trading_day
    prev_last = monday - timedelta(days=3)  # Friday of the preceding week
    while not is_nyse_trading_day(prev_last):
        prev_last -= timedelta(days=1)
    return prev_last


def expected_completed_week_key(now: datetime) -> tuple[int, int]:
    """Return the ISO (year, week) of the latest COMPLETED NYSE trading week at aware `now`."""
    iso = expected_completed_week_last_trading_day(now).isocalendar()
    return (iso.year, iso.week)


def build_weekly_bars(daily_candles: list[dict]) -> list[dict]:
    """Resample daily OHLCV candles into chronological ISO-week bars.

    Validates every row before sorting/deduplicating (last occurrence wins per ISO date)
    and raises ValueError on any corrupt or non-finite row instead of silently dropping it.
    """
    if not daily_candles:
        return []
    by_date: dict[str, dict] = {}
    for row in daily_candles:
        if not isinstance(row, dict):
            raise ValueError("each daily candle must be a mapping")
        t = row.get("time")
        _parse_bar_date(t)
        o = _finite_float(row.get("open"), "open")
        h = _finite_float(row.get("high"), "high")
        lo = _finite_float(row.get("low"), "low")
        c = _finite_float(row.get("close"), "close")
        raw_vol = row.get("volume", 0)
        if raw_vol is None:
            vol = 0
        else:
            vf = _finite_float(raw_vol, "volume")
            if vf < 0:
                raise ValueError("volume must be >= 0")
            vol = int(vf)
        by_date[t] = {"time": t, "open": o, "high": h, "low": lo, "close": c, "volume": vol}

    ordered = [by_date[k] for k in sorted(by_date)]
    groups: dict[tuple[int, int], list[dict]] = {}
    for row in ordered:
        wk = iso_week_key(row["time"])
        groups.setdefault(wk, []).append(row)

    out: list[dict] = []
    for wk in sorted(groups):
        bucket = groups[wk]
        out.append({
            "time": bucket[-1]["time"],
            "open": bucket[0]["open"],
            "high": max(r["high"] for r in bucket),
            "low": min(r["low"] for r in bucket),
            "close": bucket[-1]["close"],
            "volume": sum(r["volume"] for r in bucket),
        })
    return out


def evaluate_ripster_clouds(candles: list[dict], ripster_cfg: dict, *, min_green: int) -> dict:
    """Evaluate Ripster clouds 2, 3, and 4 on chronological candles (fast EMA > slow EMA = green).

    Polarity uses raw unrounded floats. Fails closed (`complete=False`, `passed=False`) if
    any of the three clouds lacks sufficient bars.
    """
    closes: list[float] = []
    prev_date: date | None = None
    for row in candles:
        if not isinstance(row, dict):
            raise ValueError("each candle must be a mapping")
        if "time" in row and row["time"] is not None:
            cur_date = _parse_bar_date(row["time"])
            if prev_date is not None and cur_date <= prev_date:
                raise ValueError("candles must be strictly sorted ascending with unique dates")
            prev_date = cur_date
        closes.append(_finite_float(row.get("close"), "close"))

    clouds: dict[str, dict] = {}
    green_count = 0
    available_count = 0
    unverified: list[str] = []
    min_bars_needed = 0

    for cid in income_config.CLOUD_IDS:
        ccfg = ripster_cfg[cid]
        fast = int(ccfg["fast"])
        slow = int(ccfg["slow"])
        verified = bool(ccfg["verified"])
        min_bars_needed = max(min_bars_needed, slow)
        if not verified:
            unverified.append(cid)

        fast_val = _ema_seeded(closes, fast)[-1] if closes else None
        slow_val = _ema_seeded(closes, slow)[-1] if closes else None
        if fast_val is None or slow_val is None:
            state = "unavailable"
            green: bool | None = None
        else:
            available_count += 1
            if fast_val > slow_val:
                state = "green"
                green = True
                green_count += 1
            elif fast_val < slow_val:
                state = "red"
                green = False
            else:
                state = "neutral"
                green = False
        clouds[cid] = {
            "fast": fast,
            "slow": slow,
            "fast_ema": None if fast_val is None else round(fast_val, 4),
            "slow_ema": None if slow_val is None else round(slow_val, 4),
            "state": state,
            "green": green,
            "verified": verified,
        }

    complete = available_count == len(income_config.CLOUD_IDS)
    return {
        "clouds": clouds,
        "green_count": green_count,
        "available_count": available_count,
        "complete": complete,
        "passed": complete and green_count >= min_green,
        "unverified_clouds": unverified,
        "bar_count": len(closes),
        "min_bars_needed": min_bars_needed,
    }
