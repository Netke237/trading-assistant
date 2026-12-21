"""Income / Wheel scanner Gate 1: market safety (INCOME-SCANNER-T3, #921).

Checks QQQ completed weekly Ripster clouds (2, 3, 4; cloud 1 is off), VIX 1-day direction
(using exact Decimal arithmetic and the canonical NYSE trading-day calendar), and the
hand-maintained macro-event calendar. Always fails closed when data is missing, stale,
non-adjacent, or corrupt.

SAFETY: Income code never imports an order, broker, exposure, daily-risk or auto-trade
module (tests/test_income_never_reaches_orders.py).
"""
from __future__ import annotations

import logging
import math
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from app.schemas.income import MarketSafety, RipsterCloudSnapshot
from app.services import income_config, income_indicators
from app.services.history_gap_detector import is_nyse_trading_day
from app.services.scheduling_tz import MARKET_TZ

logger = logging.getLogger(__name__)

_DEFAULT_QQQ_DAILY_BARS = 650
_MACRO_OUT_OF_DATE_MSG = (
    "macro event list (FOMC, CPI, jobs) is empty or out of date: "
    "the macro-event check cannot protect the scan until it is filled in"
)


def _now_et() -> datetime:
    return datetime.now(MARKET_TZ)


def _fmt_pct(v: int | float) -> str:
    d = Decimal(str(v))
    if d == d.to_integral_value():
        return str(int(d))
    return format(d.normalize(), "f")


def format_cash_reserve_text(cash_reserve_cfg: dict) -> str:
    """Format the cash-reserve guidance text from config (text only, never enforced)."""
    healthy = _fmt_pct(cash_reserve_cfg["healthy_max_pct"])
    risky = _fmt_pct(cash_reserve_cfg["risky_pct"])
    return f"Recommended cash reserve (text only, not enforced): under {healthy}% healthy, about {risky}% risky."


def _expected_session_date(now_et: datetime) -> date:
    d = now_et.date()
    if is_nyse_trading_day(d) and now_et.time() >= income_indicators.nyse_session_close_time(d):
        return d
    cur = d - timedelta(days=1)
    while not is_nyse_trading_day(cur):
        cur -= timedelta(days=1)
    return cur


def _are_adjacent_trading_days(prev_d: date, latest_d: date) -> bool:
    if prev_d >= latest_d:
        return False
    if not (is_nyse_trading_day(prev_d) and is_nyse_trading_day(latest_d)):
        return False
    cur = prev_d + timedelta(days=1)
    while cur < latest_d:
        if is_nyse_trading_day(cur):
            return False
        cur += timedelta(days=1)
    return True


def _valid_positive_float(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    f = float(val)
    if not math.isfinite(f) or f <= 0:
        return None
    return f


def check_vix_spike(
    vix_daily: list[dict],
    vix_spike_pct: float,
    *,
    now: datetime,
    live_vix: dict | None = None,
) -> dict:
    """Check whether VIX rose >= `vix_spike_pct` over one strictly adjacent NYSE session.

    Never trusts `live_vix["prev_close"]` (Tradier rolls prevclose on weekends/pre-market).
    Uses exact Decimal(str(...)) arithmetic for the spike boundary check.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    now_et = now.astimezone(MARKET_TZ)
    expected_session = _expected_session_date(now_et)

    def _fail(reason: str) -> dict:
        return {
            "ok": False, "spiking": None, "change_pct": None,
            "latest_close": None, "prev_close": None,
            "latest_date": None, "prev_date": None, "reason": reason,
        }

    # Validate every daily row up front (fail closed on corrupt data).
    by_date: dict[date, float] = {}
    for row in vix_daily:
        if not isinstance(row, dict):
            return _fail("VIX daily history contains an invalid row")
        try:
            d = income_config.parse_strict_date(row.get("time"))
        except ValueError:
            return _fail("VIX daily history contains an invalid date")
        if d is None:
            return _fail("VIX daily history contains a missing date")
        c = _valid_positive_float(row.get("close"))
        if c is None:
            return _fail("VIX daily history contains an invalid or non-positive close")
        by_date[d] = c

    if not by_date:
        return _fail("VIX daily history unavailable")

    dates_sorted = sorted(by_date)
    rows = [(d, by_date[d]) for d in dates_sorted]
    latest_daily_date, latest_daily_close = rows[-1]

    # Optionally incorporate a live quote ONLY when anchored to verified daily history.
    prev_date: date | None = None
    prev_close: float | None = None
    latest_date: date | None = None
    latest_close: float | None = None

    if isinstance(live_vix, dict):
        live_last = _valid_positive_float(live_vix.get("last"))
        live_date = live_vix.get("trade_date")
        if isinstance(live_date, datetime):
            live_date = None
        if (
            live_last is not None
            and isinstance(live_date, date)
            and is_nyse_trading_day(live_date)
            and expected_session <= live_date <= now_et.date()
        ):
            if live_date > latest_daily_date:
                prev_date, prev_close = latest_daily_date, latest_daily_close
                latest_date, latest_close = live_date, live_last
            elif (
                live_date == latest_daily_date == now_et.date()
                and len(rows) >= 2
                and now_et.time() < income_indicators.nyse_session_close_time(now_et.date())
            ):
                prev_date, prev_close = rows[-2]
                latest_date, latest_close = live_date, live_last

    if latest_close is None or prev_close is None or latest_date is None or prev_date is None:
        if len(rows) < 2:
            return _fail("VIX daily history insufficient (need at least 2 valid daily closes)")
        prev_date, prev_close = rows[-2]
        latest_date, latest_close = rows[-1]

    if not is_nyse_trading_day(latest_date):
        return _fail(f"VIX latest bar date {latest_date.isoformat()} is not an NYSE trading day")
    if latest_date > now_et.date():
        return _fail(f"VIX latest bar date {latest_date.isoformat()} is in the future")
    if latest_date < expected_session:
        return _fail(
            f"VIX data is stale (latest {latest_date.isoformat()}, expected session {expected_session.isoformat()})"
        )
    if not _are_adjacent_trading_days(prev_date, latest_date):
        return _fail(
            f"VIX bars are not consecutive NYSE trading days ({prev_date.isoformat()} -> {latest_date.isoformat()})"
        )

    prev_d = Decimal(str(prev_close))
    latest_d = Decimal(str(latest_close))
    limit_d = Decimal(str(vix_spike_pct))
    spiking = (latest_d - prev_d) * Decimal(100) >= limit_d * prev_d
    change_pct_d = ((latest_d - prev_d) * Decimal(100) / prev_d).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    change_pct = float(change_pct_d)

    reason = None
    if spiking:
        reason = (
            f"VIX spiking: +{change_pct:.2f}% in one session "
            f"({prev_close:.2f} -> {latest_close:.2f}; limit {_fmt_pct(vix_spike_pct)}%)"
        )
    return {
        "ok": True,
        "spiking": spiking,
        "change_pct": change_pct,
        "latest_close": latest_close,
        "prev_close": prev_close,
        "latest_date": latest_date.isoformat(),
        "prev_date": prev_date.isoformat(),
        "reason": reason,
    }


def check_macro_events(market_safety_cfg: dict, today: date | None = None) -> dict:
    """Check the hand-maintained macro-event calendar (FOMC, CPI, JOBS)."""
    if today is None:
        today = _now_et().date()
    window_days = int(market_safety_cfg["event_window_days"])
    events = market_safety_cfg.get("macro_events")
    blocking: list[str] = []
    warnings: list[str] = []

    if not isinstance(events, list):
        return {
            "blocking_reasons": ["macro event list is invalid (expected a list)"],
            "warnings": [],
            "out_of_date": True,
        }

    for idx, item in enumerate(events):
        if not isinstance(item, dict):
            blocking.append(f"macro event entry #{idx + 1} is invalid")
            continue
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            blocking.append(f"macro event entry #{idx + 1} has an invalid name")
            continue
        try:
            ev_d = income_config.parse_strict_date(item.get("date"))
        except ValueError:
            ev_d = None
        if ev_d is None:
            blocking.append(f"macro event {name.strip()} has an invalid date")
            continue
        delta = (ev_d - today).days
        if 0 <= delta <= window_days:
            unit = "day" if delta == 1 else "days"
            blocking.append(
                f"Macro event imminent: {name.strip()} on {ev_d.isoformat()} "
                f"({delta} {unit} away; window is {window_days} days)"
            )

    through_raw = market_safety_cfg.get("macro_events_valid_through")
    out_of_date = False
    try:
        through_d = income_config.parse_strict_date(through_raw)
    except ValueError:
        blocking.append("macro_events_valid_through is invalid (expected YYYY-MM-DD or null)")
        out_of_date = True
        through_d = None
    else:
        if not events or through_d is None or through_d < today:
            out_of_date = True
            warnings.append(_MACRO_OUT_OF_DATE_MSG)

    return {"blocking_reasons": blocking, "warnings": warnings, "out_of_date": out_of_date}


def evaluate_market_safety(
    cfg: dict,
    *,
    qqq_daily: list[dict],
    vix_daily: list[dict],
    live_vix: dict | None = None,
    now: datetime | None = None,
) -> MarketSafety:
    """Evaluate Gate 1 (market safety) from supplied QQQ/VIX inputs. Always fails closed."""
    if now is None:
        now = _now_et()
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    ms_cfg = cfg["market_safety"]
    rip_cfg = cfg["ripster"]
    cash_text = format_cash_reserve_text(cfg["cash_reserve"])
    reasons: list[str] = []

    qqq_green: int | None = None
    qqq_clouds: dict[str, RipsterCloudSnapshot] | None = None

    # 1. QQQ completed weekly Ripster clouds (validate -> trim unclosed week -> freshness -> evaluate).
    if not qqq_daily:
        reasons.append("QQQ daily candles unavailable")
    else:
        try:
            all_weeks = income_indicators.build_weekly_bars(qqq_daily)
        except ValueError as exc:
            reasons.append(f"QQQ daily candles invalid: {exc}")
        else:
            expected_last_day = income_indicators.expected_completed_week_last_trading_day(now)
            expected_iso = expected_last_day.isocalendar()
            expected_week = (expected_iso.year, expected_iso.week)
            completed = [b for b in all_weeks if income_indicators.iso_week_key(b["time"]) <= expected_week]
            if not completed:
                reasons.append("QQQ completed weekly bars unavailable")
            else:
                latest_time = completed[-1]["time"]
                if latest_time != expected_last_day.isoformat():
                    reasons.append(
                        f"QQQ weekly bars are incomplete or stale (latest bar {latest_time}, "
                        f"expected completed week ending {expected_last_day.isoformat()})"
                    )
                else:
                    min_green = int(ms_cfg["qqq_weekly_green_clouds_min"])
                    res = income_indicators.evaluate_ripster_clouds(completed, rip_cfg, min_green=min_green)
                    qqq_green = res["green_count"]
                    qqq_clouds = {
                        cid: RipsterCloudSnapshot(
                            fast=info["fast"],
                            slow=info["slow"],
                            state=info["state"],
                            verified=info["verified"],
                        )
                        for cid, info in res["clouds"].items()
                    }
                    if not res["complete"]:
                        missing = [c for c, info in res["clouds"].items() if info["state"] == "unavailable"]
                        reasons.append(
                            f"QQQ weekly history insufficient for Ripster {', '.join(missing)} "
                            f"(need {res['min_bars_needed']} weekly bars, got {res['bar_count']})"
                        )
                    elif not res["passed"]:
                        reasons.append(
                            f"QQQ weekly trend is red ({res['green_count']} of 3 Ripster clouds green; "
                            f"need at least {min_green})"
                        )

    # 2. VIX 1-day direction.
    vix_res = check_vix_spike(vix_daily, ms_cfg["vix_spike_pct"], now=now, live_vix=live_vix)
    if not vix_res["ok"]:
        reasons.append(vix_res["reason"])
    elif vix_res["spiking"]:
        reasons.append(vix_res["reason"])

    # 3. Macro events (FOMC, CPI, JOBS).
    macro_res = check_macro_events(ms_cfg, today=now.astimezone(MARKET_TZ).date())
    reasons.extend(macro_res["blocking_reasons"])

    return MarketSafety(
        verdict="unsafe" if reasons else "safe",
        reasons=reasons,
        cash_reserve_text=cash_text,
        qqq_weekly_green_clouds=qqq_green,
        qqq_weekly_clouds=qqq_clouds,
        vix_change_pct=vix_res["change_pct"],
        vix_latest=vix_res["latest_close"],
        macro_events_out_of_date=macro_res["out_of_date"],
    )


def _fetch_history_uncached(symbol: str, *, calendar_days: int, end_date: date) -> list[dict]:
    """Fetch daily OHLCV bars directly from Tradier (or yfinance fallback) without touching _candles_cache."""
    from app.data import market

    start_date = end_date - timedelta(days=calendar_days)
    try:
        resp = market._tradier_get(
            f"{market._tradier_base()}/v1/markets/history",
            headers=market._headers(),
            params={
                "symbol": symbol,
                "interval": "daily",
                "start": start_date.isoformat(),
                "end": end_date.isoformat(),
            },
            timeout=10,
        )
        resp.raise_for_status()
        history = resp.json().get("history")
        if history:
            day_list = history.get("day", [])
            if isinstance(day_list, dict):
                day_list = [day_list]
            rows = [
                {
                    "time": d["date"],
                    "open": round(float(d["open"]), 2),
                    "high": round(float(d["high"]), 2),
                    "low": round(float(d["low"]), 2),
                    "close": round(float(d["close"]), 2),
                    "volume": int(d.get("volume") or 0),
                }
                for d in day_list
            ]
            if rows:
                return rows
    except Exception as exc:
        logger.warning("income market-safety Tradier history failed for %s: %s", symbol, exc)

    try:
        rows = market._fetch_daily_yf(symbol)
        return rows if isinstance(rows, list) else []
    except Exception as exc:
        logger.warning("income market-safety yfinance history failed for %s: %s", symbol, exc)
        return []


def _fetch_live_vix_quote_uncached() -> dict | None:
    """Fetch a trade_date-stamped live VIX quote from Tradier without touching _candles_cache."""
    from app.data import market

    try:
        resp = market._tradier_get(
            f"{market._tradier_base()}/v1/markets/quotes",
            headers=market._headers(),
            params={"symbols": "VIX"},
            timeout=10,
        )
        resp.raise_for_status()
        quote = resp.json().get("quotes", {}).get("quote")
        if isinstance(quote, list):
            quote = quote[0] if quote else None
        if not isinstance(quote, dict):
            return None
        last = _valid_positive_float(quote.get("last"))
        trade_date_ms = quote.get("trade_date")
        if last is None or isinstance(trade_date_ms, bool) or not isinstance(trade_date_ms, (int, float)):
            return None
        if not math.isfinite(float(trade_date_ms)) or trade_date_ms <= 0:
            return None
        # Tradier trade_date is epoch milliseconds; seconds would decode to 1970 and fail freshness cleanly.
        trade_date = datetime.fromtimestamp(float(trade_date_ms) / 1000.0, tz=MARKET_TZ).date()
        return {"last": last, "trade_date": trade_date}
    except Exception as exc:
        logger.warning("income market-safety live VIX quote failed: %s", exc)
        return None


def fetch_market_safety_inputs(cfg: dict) -> tuple[list[dict], list[dict], dict | None]:
    """Fetch uncached QQQ daily bars, VIX daily bars, and optional stamped live VIX quote."""
    market_today = _now_et().date()
    max_slow = max(int(cfg["ripster"][c]["slow"]) for c in income_config.CLOUD_IDS)
    qqq_bars = max(_DEFAULT_QQQ_DAILY_BARS, max_slow * 7)
    qqq_days = max(400, int(qqq_bars * 1.75))

    qqq_daily = _fetch_history_uncached("QQQ", calendar_days=qqq_days, end_date=market_today)
    vix_daily = _fetch_history_uncached("VIX", calendar_days=30, end_date=market_today)
    live_vix = _fetch_live_vix_quote_uncached()
    return qqq_daily, vix_daily, live_vix
