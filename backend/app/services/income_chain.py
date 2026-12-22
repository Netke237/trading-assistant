"""Income / Wheel scanner put-chain fetch, bid-only freshness, and Gate 2 IV (INCOME-SCANNER-T5, #923).

Reads Tradier's raw option chains through Income's own path:
- Uses `sellBid` and `sellAsk` (never keys named `bid` or `ask`, never rebuilt from mid/spread).
- Enforces the exact mode DTE band `[dte_min, dte_max]` (zero tolerance; no 10-day fallback).
- Reads `greeks.mid_iv` * 100 ONLY (never top-level `implied_volatility`, `smv_vol`, or `iv_rank`).
  Per T2 (#920), `mid_iv == 0` means "no IV" (not "no quote"), and `bid <= 0` never supplies IV.
- Judges freshness on the bid's own timestamp (`bid_date`, epoch ms) alone — never `ask_date`.
- Verifies `expiration_date`, `root_symbol == symbol`, and non-bool `contract_size == 100`.
- Uses `America/New_York` (`MARKET_TZ`) date and NYSE trading-day / early-close calendar.

SAFETY: Income code never imports an order, broker, exposure, daily-risk or auto-trade
module (tests/test_income_never_reaches_orders.py).
"""
from __future__ import annotations

import logging
import math
from datetime import date, datetime, time as dtime
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP, ROUND_UP
from typing import Any, Callable

from app.data.quote_liveness import QuoteState, _stamp_s
from app.data.strike import canonical_strike
from app.schemas.income import IncomeCandidate
from app.scoring.contract_validator import max_quote_age_seconds
from app.services import income_config, income_indicators
from app.services.history_gap_detector import is_nyse_trading_day
from app.services.scheduling_tz import MARKET_TZ

logger = logging.getLogger(__name__)

_HUNDRED = Decimal("100")
_CENT = Decimal("0.01")
_NYSE_OPEN = dtime(9, 30)


def _parse_decimal_nonneg(val: Any) -> Decimal | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(f) or f < 0:
        return None
    try:
        d = Decimal(str(val))
    except Exception:
        return None
    if not d.is_finite() or d < 0:
        return None
    return d


def _parse_decimal_pos(val: Any) -> Decimal | None:
    d = _parse_decimal_nonneg(val)
    if d is None or d <= 0:
        return None
    return d


def _parse_finite_float(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(f):
        return None
    return f


def _fmt_pct(d: Decimal) -> str:
    """Format a threshold Decimal without trailing zeros (`50`, `49.5`, `49.995`)."""
    if d == d.to_integral_value():
        return str(int(d))
    return format(d.normalize(), "f")


def _cmp(a: Decimal, b: Decimal) -> int:
    if a < b:
        return -1
    if a > b:
        return 1
    return 0


def _format_iv_pct(iv_d: Decimal, thresholds: tuple[Decimal, ...]) -> str:
    """Format IV percent with trailing `%`, preserving `< / == / >` vs every threshold.

    Tries `(ROUND_HALF_UP, ROUND_DOWN, ROUND_UP)` to 0.01 in order and returns the first
    2-dp candidate that does not flip or collapse any threshold comparison; otherwise falls
    back to the exact normalized value with a trailing `%`.
    """
    checks = (*thresholds, Decimal("0"))
    for mode in (ROUND_HALF_UP, ROUND_DOWN, ROUND_UP):
        rounded = iv_d.quantize(_CENT, rounding=mode)
        if all(_cmp(rounded, t) == _cmp(iv_d, t) for t in checks):
            return f"{rounded:.2f}%"
    return f"{format(iv_d.normalize(), 'f')}%"


def _as_list(val: Any) -> list:
    if val is None:
        return []
    if isinstance(val, list):
        return val
    return [val]


def pick_income_expiration(
    dates: list[str],
    dte_min: int,
    dte_max: int,
    today_et: date,
) -> str | None:
    """Return the listed expiry inside `[dte_min, dte_max]` (inclusive, zero tolerance).

    Picks the expiry closest to the midpoint `(dte_min + dte_max) / 2`, breaking ties by
    shorter DTE. Malformed dates are skipped.
    """
    if dte_min > dte_max:
        return None
    mid_2 = dte_min + dte_max  # compare |2*dte - (dte_min + dte_max)| in exact ints
    candidates: list[tuple[int, int, str]] = []
    for raw in dates:
        try:
            exp_d = income_config.parse_strict_date(raw)
        except ValueError:
            logger.warning("income chain skipped malformed expiration date: %r", raw)
            continue
        if exp_d is None:
            continue
        dte = (exp_d - today_et).days
        if dte_min <= dte <= dte_max:
            candidates.append((abs(2 * dte - mid_2), dte, exp_d.isoformat()))
    if not candidates:
        return None
    return min(candidates)[2]


def income_quote_liveness_inputs() -> tuple[float, bool, float, float]:
    """Capture `(now_s, session_open, feed_lag_s, max_age_s)` once per chain fetch."""
    from app.data import market

    now_s = float(market._now())
    now_et = datetime.fromtimestamp(now_s, tz=MARKET_TZ)
    d = now_et.date()
    session_open = (
        is_nyse_trading_day(d)
        and _NYSE_OPEN <= now_et.time() <= income_indicators.nyse_session_close_time(d)
    )
    feed_lag_s = float(market.intraday_feed_lag_seconds())
    max_age_s = float(max_quote_age_seconds())
    return (now_s, session_open, feed_lag_s, max_age_s)


def classify_sell_quote(
    sell_bid: float | None,
    bid_date_ms: Any,
    *,
    now_s: float,
    session_open: bool,
    feed_lag_s: float,
    max_age_s: float,
) -> tuple[QuoteState, float | None]:
    """Classify quote liveness from the bid side and `bid_date_ms` ALONE (never `ask_date`)."""
    stamp_s = _stamp_s(bid_date_ms)
    bid_age_s = (now_s - stamp_s - feed_lag_s) if stamp_s is not None else None

    if sell_bid is None or not math.isfinite(sell_bid) or sell_bid <= 0:
        return "one_sided", bid_age_s
    if not session_open:
        return "session_closed", bid_age_s
    if bid_age_s is None:
        return "stale", None
    if bid_age_s > max_age_s:
        return "stale", bid_age_s
    return "live", bid_age_s


def build_income_put_row(
    raw: dict,
    symbol: str,
    expiry: str,
    dte: int,
    quote_inputs: tuple[float, bool, float, float],
) -> dict | None:
    """Build one Income put row with `sellBid`/`sellAsk` (never `bid`/`ask`)."""
    if not isinstance(raw, dict):
        return None
    if raw.get("option_type") != "put":
        return None

    try:
        expected_exp = income_config.parse_strict_date(expiry)
        row_exp = income_config.parse_strict_date(raw.get("expiration_date"))
    except ValueError:
        return None
    if expected_exp is None or row_exp is None or row_exp != expected_exp:
        return None

    root = raw.get("root_symbol")
    if not isinstance(root, str) or root.strip().upper() != symbol.strip().upper():
        return None

    cs = raw.get("contract_size")
    if isinstance(cs, bool) or not isinstance(cs, (int, float)) or cs != 100:
        return None

    try:
        strike = canonical_strike(raw.get("strike"))
    except (TypeError, ValueError):
        return None

    sell_bid_d = _parse_decimal_nonneg(raw.get("bid"))
    sell_ask_d = _parse_decimal_nonneg(raw.get("ask"))
    sell_bid = float(sell_bid_d) if sell_bid_d is not None else None
    sell_ask = float(sell_ask_d) if sell_ask_d is not None else None

    has_bid = sell_bid_d is not None and sell_bid_d > 0
    crossed = sell_bid_d is not None and sell_ask_d is not None and sell_bid_d > sell_ask_d

    greeks = raw.get("greeks") if isinstance(raw.get("greeks"), dict) else {}
    mid_iv_d = _parse_decimal_pos(greeks.get("mid_iv"))
    if has_bid and not crossed and mid_iv_d is not None:
        sell_iv_pct_d: Decimal | None = mid_iv_d * _HUNDRED
        sell_iv_pct: float | None = float(sell_iv_pct_d)
    else:
        sell_iv_pct_d = None
        sell_iv_pct = None

    delta = _parse_finite_float(greeks.get("delta"))

    now_s, session_open, feed_lag_s, max_age_s = quote_inputs
    quote_state, bid_age_s = classify_sell_quote(
        sell_bid,
        raw.get("bid_date"),
        now_s=now_s,
        session_open=session_open,
        feed_lag_s=feed_lag_s,
        max_age_s=max_age_s,
    )

    oi_raw = raw.get("open_interest")
    vol_raw = raw.get("volume")
    open_interest = int(oi_raw) if isinstance(oi_raw, (int, float)) and not isinstance(oi_raw, bool) and math.isfinite(oi_raw) and oi_raw >= 0 else None
    volume = int(vol_raw) if isinstance(vol_raw, (int, float)) and not isinstance(vol_raw, bool) and math.isfinite(vol_raw) and vol_raw >= 0 else None

    return {
        "optionSymbol": raw.get("symbol"),
        "symbol": symbol.strip().upper(),
        "strike": strike,
        "expiry": expected_exp.isoformat(),
        "dte": int(dte),
        "sellBid": sell_bid,
        "sellAsk": sell_ask,
        "hasBid": has_bid,
        "crossed": crossed,
        "sellIvPct": sell_iv_pct,
        "sellIvPctDecimal": sell_iv_pct_d,
        "delta": delta,
        "openInterest": open_interest,
        "volume": volume,
        "bidDateMs": raw.get("bid_date"),
        "askDateMs": raw.get("ask_date"),
        "greeksUpdatedAt": greeks.get("updated_at"),
        "quoteState": quote_state,
        "quoteLive": quote_state == "live",
        "bidAgeS": round(bid_age_s, 1) if bid_age_s is not None else None,
    }


def fetch_spot_price(symbol: str) -> float | None:
    """Fetch uncached spot price from Tradier `/v1/markets/quotes` (`last`, else `close`)."""
    from app.data import market

    try:
        resp = market._tradier_get(
            f"{market._tradier_base()}/v1/markets/quotes",
            headers=market._headers(),
            params={"symbols": symbol},
            timeout=10,
        )
        resp.raise_for_status()
        quote = (resp.json().get("quotes") or {}).get("quote")
        if isinstance(quote, list):
            quote = quote[0] if quote else None
        if not isinstance(quote, dict):
            return None
        for key in ("last", "close"):
            d = _parse_decimal_pos(quote.get(key))
            if d is not None:
                return float(d)
        return None
    except Exception as exc:
        logger.warning("income spot price fetch failed for %s: %s", symbol, exc)
        return None


def fetch_income_put_chain(
    symbol: str,
    dte_min: int,
    dte_max: int,
    *,
    today_et: date | None = None,
) -> dict:
    """Fetch raw Tradier puts for the exact `[dte_min, dte_max]` band (GET only)."""
    from app.data import market

    def _no_chain(expiry: str | None = None, dte: int | None = None) -> dict:
        return {"status": "no_chain", "expiry": expiry, "dte": dte, "rows": [], "reason": "no option chain"}

    if today_et is None:
        today_et = datetime.fromtimestamp(float(market._now()), tz=MARKET_TZ).date()

    try:
        exp_resp = market._tradier_get(
            f"{market._tradier_base()}/v1/markets/options/expirations",
            headers=market._headers(),
            params={"symbol": symbol, "includeAllRoots": "false"},
            timeout=10,
        )
        exp_resp.raise_for_status()
        expirations = exp_resp.json().get("expirations")
        if not isinstance(expirations, dict):
            return _no_chain()
        dates = _as_list(expirations.get("date"))
        if not dates:
            return _no_chain()
    except Exception as exc:
        logger.warning("income expirations fetch failed for %s: %s", symbol, exc)
        return _no_chain()

    valid_dates: list[str] = []
    for raw_d in dates:
        try:
            parsed_d = income_config.parse_strict_date(raw_d)
        except ValueError:
            continue
        if parsed_d is not None:
            valid_dates.append(parsed_d.isoformat())
    if not valid_dates:
        return _no_chain()

    target_exp = pick_income_expiration(valid_dates, dte_min, dte_max, today_et)
    if target_exp is None:
        return {
            "status": "no_expiry_in_window",
            "expiry": None,
            "dte": None,
            "rows": [],
            "reason": "no expiry in window",
        }

    exp_date = date.fromisoformat(target_exp)
    dte = (exp_date - today_et).days

    try:
        chain_resp = market._tradier_get(
            f"{market._tradier_base()}/v1/markets/options/chains",
            headers=market._headers(),
            params={"symbol": symbol, "expiration": target_exp, "greeks": "true"},
            timeout=10,
        )
        chain_resp.raise_for_status()
        options_data = chain_resp.json().get("options")
        if not isinstance(options_data, dict):
            return _no_chain(target_exp, dte)
        contracts = _as_list(options_data.get("option"))
        if not contracts:
            return _no_chain(target_exp, dte)
    except Exception as exc:
        logger.warning("income chain fetch failed for %s %s: %s", symbol, target_exp, exc)
        return _no_chain(target_exp, dte)

    quote_inputs = income_quote_liveness_inputs()
    rows = []
    for raw in contracts:
        row = build_income_put_row(raw, symbol=symbol, expiry=target_exp, dte=dte, quote_inputs=quote_inputs)
        if row is not None:
            rows.append(row)
    if not rows:
        return _no_chain(target_exp, dte)
    return {"status": "ok", "expiry": target_exp, "dte": dte, "rows": rows, "reason": None}


def fetch_mode_chain(
    mode_cfg: dict,
    symbol: str,
    *,
    chain_fn: Callable[..., dict],
    today_et: date | None = None,
) -> dict:
    """The one chain Gate 2 (IV) and Gate 6 (put) read for a mode.

    The exact `[dte_min, dte_max]` band; only when no expiry lies in it and the mode has a
    `dte_hard_max`, one more fetch of `[dte_min, dte_hard_max]`, whose midpoint pick takes the
    listed expiry nearest `(dte_min + dte_hard_max) / 2` (90 days with the shipped 60 and 120,
    which equals `dte_max`; other values move that target).
    """
    dte_min = int(mode_cfg["dte_min"])
    result = chain_fn(symbol, dte_min, int(mode_cfg["dte_max"]), today_et=today_et)
    if result.get("status") == "no_expiry_in_window" and "dte_hard_max" in mode_cfg:
        return chain_fn(symbol, dte_min, int(mode_cfg["dte_hard_max"]), today_et=today_et)
    return result


def evaluate_iv_gate(
    cfg: dict,
    *,
    chain_result: dict,
    spot_price: float | None,
) -> dict:
    """Evaluate Gate 2 absolute ATM IV on the exact-expiry put chain."""
    status = chain_result.get("status")
    expiry = chain_result.get("expiry")
    dte = chain_result.get("dte")
    base = {
        "atm_iv_pct": None,
        "atm_iv_display": None,
        "atm_strike": None,
        "chain_expiry": expiry,
        "chain_dte": dte,
        "iv_status": "no_chain",
        "iv_in_sweet_spot": None,
        "iv_flags": [],
        "iv_reason": chain_result.get("reason") or "no option chain",
        "quote_state": None,
        "quote_live": None,
        "bid_age_s": None,
    }
    if status == "no_expiry_in_window":
        base["iv_status"] = "no_expiry_in_window"
        base["iv_reason"] = chain_result.get("reason") or "no expiry in window"
        return base
    if status != "ok":
        return base
    rows = chain_result.get("rows") or []
    if not rows:
        return base

    spot_d = _parse_decimal_pos(spot_price)
    if spot_d is None:
        base["iv_status"] = "no_iv"
        base["iv_reason"] = "no IV (spot price unavailable for ATM IV)"
        return base

    atm = min(
        rows,
        key=lambda r: (abs(Decimal(str(r["strike"])) - spot_d), Decimal(str(r["strike"]))),
    )
    base.update({
        "atm_strike": float(atm["strike"]),
        "quote_state": atm.get("quoteState"),
        "quote_live": atm.get("quoteLive"),
        "bid_age_s": atm.get("bidAgeS"),
    })

    if not atm.get("hasBid"):
        base["iv_status"] = "no_iv"
        base["iv_reason"] = "no IV (ATM put has no bid)"
        return base
    if atm.get("crossed"):
        base["iv_status"] = "no_iv"
        base["iv_reason"] = "no IV (ATM put quote is crossed)"
        return base

    iv_d = atm.get("sellIvPctDecimal")
    if iv_d is None and atm.get("sellIvPct") is not None:
        iv_d = _parse_decimal_pos(atm.get("sellIvPct"))
    if iv_d is None:
        base["iv_status"] = "no_iv"
        base["iv_reason"] = "no IV (ATM put mid IV missing or 0)"
        return base

    u = cfg["universe"]
    min_iv = Decimal(str(u["min_iv_pct"]))
    sweet_low = Decimal(str(u["iv_sweet_spot_low_pct"]))
    sweet_high = Decimal(str(u["iv_sweet_spot_high_pct"]))
    flag_above = Decimal(str(u["iv_flag_above_pct"]))

    iv_disp = _format_iv_pct(iv_d, (min_iv, sweet_low, sweet_high, flag_above))
    in_sweet_spot = sweet_low <= iv_d <= sweet_high
    flags: list[str] = []
    if iv_d > flag_above:
        flags.append(f"iv_above_{_fmt_pct(flag_above)}")
    if not atm.get("quoteLive"):
        flags.append("not live")

    base.update({
        "atm_iv_pct": float(iv_d),
        "atm_iv_display": iv_disp,
        "iv_in_sweet_spot": in_sweet_spot,
        "iv_flags": flags,
    })

    if iv_d < min_iv:
        base["iv_status"] = "below_min"
        base["iv_reason"] = f"IV {iv_disp} below {_fmt_pct(min_iv)}% minimum (swap eligible)"
    else:
        base["iv_status"] = "pass"
        base["iv_reason"] = f"IV above {_fmt_pct(flag_above)}%: quality check" if iv_d > flag_above else None
    return base


def enrich_candidates_with_iv(
    cfg: dict,
    candidates: list[IncomeCandidate],
    *,
    mode: str,
    chain_fn: Callable[..., dict] | None = None,
    spot_fn: Callable[[str], float | None] | None = None,
    today_et: date | None = None,
) -> list[IncomeCandidate]:
    """Attach Gate 2 chain/IV fields to each qualified candidate without dropping on errors."""
    mode_cfg = cfg["put_selection"]["modes"][mode]
    fetch_chain = fetch_income_put_chain if chain_fn is None else chain_fn
    fetch_spot = fetch_spot_price if spot_fn is None else spot_fn

    out: list[IncomeCandidate] = []
    for cand in candidates:
        try:
            chain_result = fetch_mode_chain(mode_cfg, cand.symbol, chain_fn=fetch_chain, today_et=today_et)
            spot = fetch_spot(cand.symbol) if chain_result.get("status") == "ok" else None
            updates = evaluate_iv_gate(cfg, chain_result=chain_result, spot_price=spot)
        except Exception as exc:
            logger.warning("income IV enrichment failed for %s: %s", cand.symbol, exc)
            updates = {
                "iv_status": "no_chain",
                "iv_reason": "no option chain",
            }
        out.append(cand.model_copy(update=updates))
    return out
