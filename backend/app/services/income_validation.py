"""INCOME-STAGE2-STUDY T2a (#1147): synthetic put chain and VIX-scaled IV model.

Pure offline pricing module implementing plan sections 3.1-3.3:
  * synthetic weekly (<= 60d) and 3rd-Friday monthly (<= 130d) expiries adjusted
    backward to the preceding NYSE trading day when a Friday is closed;
  * strictly no-look-ahead 20-session realized vol, VIX/RV_SPY scaling ratio k_t,
    entry and mark-day IV clipping, and optional linear OTM put skew;
  * pricing-scale strike grid (Decimal endpoints) and Cent-rounded Decimal bid/ask
    haircuts around Black-Scholes put mid prices, with live income_chain row keys.

SAFETY: Income code never imports an order, broker, exposure, daily-risk or auto-trade
module (tests/test_income_never_reaches_orders.py). To avoid running app/models/__init__.py
(which imports daily_risk and broker_attempt), black_scholes.py is loaded directly by path
via importlib.util.spec_from_file_location. No database import, no network.
"""
from __future__ import annotations

import importlib.util
import math
import statistics
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_DOWN, ROUND_FLOOR, ROUND_UP
from pathlib import Path
from typing import Any

from app.data.strike import canonical_strike
from app.scoring.contract_validator import hard_reject_liquidity_limits
from app.services import income_chain
from app.services import income_validation_data as ivd
from app.services.history_gap_detector import get_nyse_trading_days, is_nyse_trading_day

# Pinned to app.scoring.stop_cost.RISK_FREE_RATE (verified by test, never imported here).
RISK_FREE_RATE = 0.05
DEFAULT_SPREAD_PCT = 8.0
MIN_OPTION_BID = Decimal("0.05")
_CENT = Decimal("0.01")
_HUNDRED = Decimal("100")

RV_WINDOW = 20
RV_MIN_CLOSES = RV_WINDOW + 1
ANNUALIZATION_FACTOR = math.sqrt(252.0)

K_MIN = 0.80
K_MAX = 2.00
IV_MIN = 0.10
IV_MAX = 2.50
SKEW_SLOPE = 0.005
SKEW_CAP = 0.20

WEEKLY_EXPIRY_MAX_DAYS = 60
MONTHLY_EXPIRY_MAX_DAYS = 130

STRIKE_LOW_MULT = Decimal("0.50")
STRIKE_HIGH_MULT = Decimal("1.10")
LOW_PRICE_THRESHOLD = Decimal("25")
LOW_PRICE_STEP = Decimal("0.50")
HIGH_PRICE_STEP = Decimal("1.00")


def _load_black_scholes():
    """Load backend/app/models/black_scholes.py directly without loading app.models."""
    mod_name = "_income_validation_black_scholes"
    existing = sys.modules.get(mod_name)
    if existing is not None:
        return existing
    bs_path = Path(__file__).resolve().parents[1] / "models" / "black_scholes.py"
    spec = importlib.util.spec_from_file_location(mod_name, bs_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load black_scholes module from {bs_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(mod_name, None)
        raise
    return module


_BS = _load_black_scholes()
bs_price = _BS.bs_price
bs_delta = _BS.bs_delta


# ---------------------------------------------------------------------------
# Small numeric helpers
# ---------------------------------------------------------------------------

def _is_finite_num(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def _clip(val: float, lo: float, hi: float) -> float:
    return min(hi, max(lo, val))


def _adjust_to_trading_day(d: date) -> date:
    cur = d
    while not is_nyse_trading_day(cur):
        cur -= timedelta(days=1)
    return cur


# ---------------------------------------------------------------------------
# §3.1 Synthetic expiries
# ---------------------------------------------------------------------------

def synthetic_expiries(as_of: date) -> list[str]:
    """Return sorted, deduplicated ISO expiry dates as of ``as_of``.

    Includes every Friday with ``0 < days <= 60`` and every 3rd Friday of a month with
    ``0 < days <= 130``. When a Friday is not an NYSE trading day, it moves back to the
    preceding NYSE trading day (dropping any result on or before ``as_of``).
    """
    expiries: set[str] = set()
    for offset in range(1, MONTHLY_EXPIRY_MAX_DAYS + 1):
        cand = as_of + timedelta(days=offset)
        if cand.weekday() != 4:
            continue
        is_weekly = offset <= WEEKLY_EXPIRY_MAX_DAYS
        is_third_friday = 15 <= cand.day <= 21
        if not (is_weekly or is_third_friday):
            continue
        adjusted = _adjust_to_trading_day(cand)
        if adjusted > as_of:
            expiries.add(adjusted.isoformat())
    return sorted(expiries)


# ---------------------------------------------------------------------------
# §3.2 IV model (strictly no look-ahead)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SessionIvInputs:
    vix_close: float
    rv_spy: float
    k_t: float


def realized_vol_20(bars: ivd.SymbolBars, as_of: str) -> float | None:
    """Annualised sample std of the last 20 daily log returns of adjusted closes ending on ``as_of``."""
    idx = bars.index.get(as_of)
    if idx is None or idx < RV_WINDOW:
        return None
    closes = bars.close[idx - RV_WINDOW : idx + 1]
    if len(closes) != RV_MIN_CLOSES or any(not _is_finite_num(c) or c <= 0 for c in closes):
        return None
    log_rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, RV_MIN_CLOSES)]
    rv = statistics.stdev(log_rets) * ANNUALIZATION_FACTOR
    return rv if math.isfinite(rv) else None


def vol_risk_premium_ratio(vix_close: float | None, rv_spy: float | None) -> float | None:
    """``clip((vix_close / 100) / rv_spy, 0.80, 2.00)``; None if inputs are missing or non-positive."""
    if not _is_finite_num(vix_close) or not _is_finite_num(rv_spy):
        return None
    if vix_close <= 0 or rv_spy <= 0:
        return None
    raw_k = (float(vix_close) / 100.0) / float(rv_spy)
    return _clip(raw_k, K_MIN, K_MAX) if math.isfinite(raw_k) else None


def entry_iv(rv_stock: float | None, k_t: float | None) -> float | None:
    """``clip(rv_stock * k_t, 0.10, 2.50)``; None if inputs are missing or invalid."""
    if not _is_finite_num(rv_stock) or not _is_finite_num(k_t):
        return None
    if rv_stock < 0 or k_t <= 0:
        return None
    val = float(rv_stock) * float(k_t)
    return _clip(val, IV_MIN, IV_MAX) if math.isfinite(val) else None


def iv_on_day(iv_entry: float | None, vix_u: float | None, vix_entry: float | None) -> float | None:
    """``clip(iv_entry * (vix_u / vix_entry), 0.10, 2.50)``; None if inputs are missing or non-positive."""
    if not (_is_finite_num(iv_entry) and _is_finite_num(vix_u) and _is_finite_num(vix_entry)):
        return None
    if iv_entry <= 0 or vix_u <= 0 or vix_entry <= 0:
        return None
    val = float(iv_entry) * (float(vix_u) / float(vix_entry))
    return _clip(val, IV_MIN, IV_MAX) if math.isfinite(val) else None


def skewed_iv(
    iv_atm: float,
    spot: float,
    strike: float,
    *,
    skew_enabled: bool = False,
) -> float:
    """Linear OTM put skew (capped at ``iv_atm + 0.20``), clipped to ``[0.10, 2.50]``.

    ATM and ITM puts (``strike >= spot``) are unaffected.
    """
    if not skew_enabled or spot <= 0:
        return _clip(float(iv_atm), IV_MIN, IV_MAX)
    otm_pct = max(0.0, (float(spot) - float(strike)) / float(spot) * 100.0)
    bumped = min(float(iv_atm) + SKEW_CAP, float(iv_atm) + SKEW_SLOPE * otm_pct)
    return _clip(bumped, IV_MIN, IV_MAX)


def session_iv_inputs(
    bars_by_symbol: dict[str, ivd.SymbolBars],
    vix: ivd.VixSeries,
    as_of: str,
) -> SessionIvInputs | None:
    """Return ``(vix_close, rv_spy, k_t)`` on ``as_of``, or None if SPY/VIX inputs are missing."""
    spy_bars = bars_by_symbol.get("SPY")
    if spy_bars is None:
        return None
    rv_spy = realized_vol_20(spy_bars, as_of)
    if rv_spy is None:
        return None
    vix_close = vix.exact(as_of)
    k_t = vol_risk_premium_ratio(vix_close, rv_spy)
    if k_t is None or vix_close is None:
        return None
    return SessionIvInputs(vix_close=float(vix_close), rv_spy=rv_spy, k_t=k_t)


def compute_entry_iv(
    symbol_bars: ivd.SymbolBars,
    bars_by_symbol: dict[str, ivd.SymbolBars],
    vix: ivd.VixSeries,
    as_of: str,
) -> tuple[float, float] | None:
    """Return ``(iv_entry, vix_close)`` for ``symbol_bars`` on ``as_of``, or None."""
    inputs = session_iv_inputs(bars_by_symbol, vix, as_of)
    if inputs is None:
        return None
    rv_stock = realized_vol_20(symbol_bars, as_of)
    if rv_stock is None:
        return None
    iv_val = entry_iv(rv_stock, inputs.k_t)
    if iv_val is None:
        return None
    return iv_val, inputs.vix_close


# ---------------------------------------------------------------------------
# §3.3 Strike grid, Decimal bid/ask haircut, and synthetic put chain rows
# ---------------------------------------------------------------------------

def pricing_scale(bars: ivd.SymbolBars, fill_date: str) -> float | None:
    """Per-trade pricing scale ``raw_close / adj_close`` on ``fill_date`` (1.0 if unknown scale)."""
    idx = bars.index.get(fill_date)
    if idx is None:
        return None
    if bars.raw_scale_unknown:
        return 1.0
    adj = bars.close[idx]
    raw = bars.raw_close[idx]
    if not (_is_finite_num(adj) and _is_finite_num(raw)) or adj <= 0 or raw <= 0:
        return None
    scale = raw / adj
    return scale if math.isfinite(scale) and scale > 0 else None


def build_strike_grid(spot_p: float) -> list[int | float]:
    """Pricing-scale strikes in ``[0.50 * spot_p, 1.10 * spot_p]`` using exact Decimal bounds."""
    if not _is_finite_num(spot_p) or spot_p <= 0:
        raise ValueError(f"spot_p must be finite and > 0 (got {spot_p!r})")
    spot_d = Decimal(str(spot_p))
    step = LOW_PRICE_STEP if spot_d < LOW_PRICE_THRESHOLD else HIGH_PRICE_STEP
    inv_step = Decimal("2") if step == LOW_PRICE_STEP else Decimal("1")
    lo = spot_d * STRIKE_LOW_MULT
    hi = spot_d * STRIKE_HIGH_MULT
    first_idx = int((lo * inv_step).to_integral_value(rounding=ROUND_CEILING))
    last_idx = int((hi * inv_step).to_integral_value(rounding=ROUND_FLOOR))
    strikes: list[int | float] = []
    for i in range(first_idx, last_idx + 1):
        val = step * i
        if val > 0:
            strikes.append(canonical_strike(float(val)))
    return strikes


def haircut_bid_ask(
    mid: float,
    spread_pct: float = DEFAULT_SPREAD_PCT,
) -> tuple[Decimal, Decimal]:
    """Haircut ``mid`` by ``spread_pct``: ``ROUND_DOWN`` bid, ``ROUND_UP`` ask to the cent."""
    if not _is_finite_num(mid) or mid <= 0:
        return Decimal("0.00"), Decimal("0.00")
    if not _is_finite_num(spread_pct) or spread_pct < 0 or spread_pct >= 200:
        raise ValueError(f"spread_pct must be in [0, 200) (got {spread_pct!r})")
    half = Decimal(str(spread_pct)) / Decimal("200")
    mid_d = Decimal(str(mid))
    sell_bid_d = (mid_d * (Decimal("1") - half)).quantize(_CENT, rounding=ROUND_DOWN)
    sell_ask_d = (mid_d * (Decimal("1") + half)).quantize(_CENT, rounding=ROUND_UP)
    return sell_bid_d, sell_ask_d


def _option_symbol(symbol: str, expiry: str, strike: int | float) -> str:
    exp_compact = expiry.replace("-", "")[2:]
    strike_milli = int(round(float(strike) * 1000))
    return f"{symbol}{exp_compact}P{strike_milli:08d}"


def build_synthetic_put_row(
    symbol: str,
    spot_p: float,
    strike: int | float,
    expiry: str,
    dte: int,
    iv_atm: float,
    *,
    spread_pct: float = DEFAULT_SPREAD_PCT,
    risk_free_rate: float = RISK_FREE_RATE,
    skew_enabled: bool = False,
    min_open_interest: int | None = None,
) -> dict[str, Any]:
    """Build one synthetic put row matching ``income_chain.build_income_put_row`` keys."""
    sym = symbol.strip().upper()
    canon_k = canonical_strike(strike)
    oi = hard_reject_liquidity_limits()[0] if min_open_interest is None else int(min_open_interest)

    iv_k = skewed_iv(iv_atm, spot_p, float(canon_k), skew_enabled=skew_enabled)
    t_years = float(dte) / 365.0
    mid = float(bs_price(spot_p, float(canon_k), t_years, risk_free_rate, iv_k, is_call=False))
    delta = float(bs_delta(spot_p, float(canon_k), t_years, risk_free_rate, iv_k, is_call=False))
    sell_bid_d, sell_ask_d = haircut_bid_ask(mid, spread_pct)

    if mid <= 0 or sell_bid_d < MIN_OPTION_BID:
        sell_bid = 0.0
        sell_ask = float(sell_ask_d) if mid > 0 else 0.0
        has_bid = False
        sell_iv_pct_d: Decimal | None = None
        sell_iv_pct: float | None = None
    else:
        sell_bid = float(sell_bid_d)
        sell_ask = float(sell_ask_d)
        has_bid = True
        sell_iv_pct_d = Decimal(str(iv_atm)) * _HUNDRED
        sell_iv_pct = float(sell_iv_pct_d)

    return {
        "optionSymbol": _option_symbol(sym, expiry, canon_k),
        "symbol": sym,
        "strike": canon_k,
        "expiry": expiry,
        "dte": int(dte),
        "sellBid": sell_bid,
        "sellAsk": sell_ask,
        "hasBid": has_bid,
        "crossed": False,
        "sellIvPct": sell_iv_pct,
        "sellIvPctDecimal": sell_iv_pct_d,
        "delta": delta,
        "openInterest": oi,
        "volume": 0,
        "bidDateMs": None,
        "askDateMs": None,
        "greeksUpdatedAt": None,
        "quoteState": "live",
        "quoteLive": True,
        "bidAgeS": 0.0,
    }


def build_synthetic_put_chain(
    symbol: str,
    spot_p: float,
    expiry: str,
    dte: int,
    iv_atm: float,
    *,
    spread_pct: float = DEFAULT_SPREAD_PCT,
    risk_free_rate: float = RISK_FREE_RATE,
    skew_enabled: bool = False,
    min_open_interest: int | None = None,
) -> list[dict[str, Any]]:
    """Build all synthetic put rows across ``build_strike_grid(spot_p)``."""
    oi = hard_reject_liquidity_limits()[0] if min_open_interest is None else int(min_open_interest)
    return [
        build_synthetic_put_row(
            symbol,
            spot_p,
            strike,
            expiry,
            dte,
            iv_atm,
            spread_pct=spread_pct,
            risk_free_rate=risk_free_rate,
            skew_enabled=skew_enabled,
            min_open_interest=oi,
        )
        for strike in build_strike_grid(spot_p)
    ]


# ---------------------------------------------------------------------------
# chain_fn / spot_fn adapters for shipped Income gates
# ---------------------------------------------------------------------------

def _resolve_spot_p(
    sb: ivd.SymbolBars,
    date_iso: str,
    *,
    spot_override: float | None,
    scale_override: float | None,
) -> float | None:
    if spot_override is not None:
        return float(spot_override)
    adj_close = sb.adj_close_by_date(date_iso)
    if adj_close is None or not _is_finite_num(adj_close) or adj_close <= 0:
        return None
    if scale_override is not None:
        spot_p = adj_close * float(scale_override)
    else:
        scale = pricing_scale(sb, date_iso)
        if scale is None:
            return None
        spot_p = adj_close * scale
    return spot_p if _is_finite_num(spot_p) and spot_p > 0 else None


def make_chain_and_spot_fns(
    bars_by_symbol: dict[str, ivd.SymbolBars],
    vix: ivd.VixSeries,
    *,
    as_of: date | None = None,
    spread_pct: float = DEFAULT_SPREAD_PCT,
    risk_free_rate: float = RISK_FREE_RATE,
    skew_enabled: bool = False,
    spot_override: float | None = None,
    scale_override: float | None = None,
) -> tuple[Callable[..., dict[str, Any]], Callable[[str], float | None]]:
    """Return ``(chain_fn, spot_fn)`` compatible with ``enrich_candidates_with_iv`` and ``apply_put_selection``."""
    if spot_override is not None and (not _is_finite_num(spot_override) or spot_override <= 0):
        raise ValueError(f"spot_override must be finite and > 0 (got {spot_override!r})")
    if scale_override is not None and (not _is_finite_num(scale_override) or scale_override <= 0):
        raise ValueError(f"scale_override must be finite and > 0 (got {scale_override!r})")

    last_date_by_symbol: dict[str, date] = {}

    def _no_chain(date_iso: str, expiry: str | None = None, dte: int | None = None) -> dict[str, Any]:
        return {
            "status": "no_chain",
            "expiry": expiry,
            "dte": dte,
            "rows": [],
            "reason": f"no bars on {date_iso}",
        }

    def chain_fn(
        symbol: str,
        dte_min: int,
        dte_max: int,
        today_et: date | None = None,
    ) -> dict[str, Any]:
        eff_date = today_et if today_et is not None else as_of
        if eff_date is None:
            raise ValueError("today_et or as_of is required")
        sym = symbol.strip().upper()
        if as_of is None:
            last_date_by_symbol[sym] = eff_date
        date_iso = eff_date.isoformat()

        sb = bars_by_symbol.get(sym)
        if sb is None or date_iso not in sb.index:
            return _no_chain(date_iso)
        iv_pair = compute_entry_iv(sb, bars_by_symbol, vix, date_iso)
        if iv_pair is None:
            return _no_chain(date_iso)
        iv_atm, _vix_close = iv_pair

        expiries = synthetic_expiries(eff_date)
        exp = income_chain.pick_income_expiration(expiries, int(dte_min), int(dte_max), eff_date)
        if exp is None:
            return {
                "status": "no_expiry_in_window",
                "expiry": None,
                "dte": None,
                "rows": [],
                "reason": "no expiry in window",
            }
        dte = (date.fromisoformat(exp) - eff_date).days
        spot_p = _resolve_spot_p(sb, date_iso, spot_override=spot_override, scale_override=scale_override)
        if spot_p is None:
            return _no_chain(date_iso, exp, dte)

        rows = build_synthetic_put_chain(
            sym,
            spot_p,
            exp,
            dte,
            iv_atm,
            spread_pct=spread_pct,
            risk_free_rate=risk_free_rate,
            skew_enabled=skew_enabled,
        )
        if not rows:
            return _no_chain(date_iso, exp, dte)
        return {"status": "ok", "expiry": exp, "dte": dte, "rows": rows, "reason": None}

    def spot_fn(symbol: str) -> float | None:
        sym = symbol.strip().upper()
        eff_date = as_of if as_of is not None else last_date_by_symbol.get(sym)
        if eff_date is None:
            return None
        sb = bars_by_symbol.get(sym)
        if sb is None:
            return None
        return _resolve_spot_p(
            sb,
            eff_date.isoformat(),
            spot_override=spot_override,
            scale_override=scale_override,
        )

    return chain_fn, spot_fn


# ---------------------------------------------------------------------------
# Report summary helpers (CLI extension for T2a)
# ---------------------------------------------------------------------------

def serialize_chain_row(row: dict[str, Any]) -> dict[str, Any]:
    """Return a JSON-safe row dict (converts ``Decimal`` fields to plain decimal strings)."""
    out: dict[str, Any] = {}
    for key, val in row.items():
        if isinstance(val, Decimal):
            out[key] = format(val.normalize(), "f")
        else:
            out[key] = val
    return out


def summarize_chains_for_report(
    cfg: dict[str, Any],
    bars_by_symbol: dict[str, ivd.SymbolBars],
    vix: ivd.VixSeries,
    *,
    start: str,
    end: str,
    spread_pct: float = DEFAULT_SPREAD_PCT,
    risk_free_rate: float = RISK_FREE_RATE,
    skew_enabled: bool = False,
) -> dict[str, Any]:
    """Compute per-session ``no_iv_inputs`` count and one ``monthly_churn`` sample chain per symbol."""
    start_d = date.fromisoformat(ivd.parse_strict_iso_date(start, field_name="start"))
    end_d = date.fromisoformat(ivd.parse_strict_iso_date(end, field_name="end"))
    trading_days = get_nyse_trading_days(start_d, end_d)

    valid_inputs_dates: set[str] = set()
    no_iv_inputs = 0
    for day in trading_days:
        iso = day.isoformat()
        if session_iv_inputs(bars_by_symbol, vix, iso) is None:
            no_iv_inputs += 1
        else:
            valid_inputs_dates.add(iso)

    mode_cfg = cfg["put_selection"]["modes"]["monthly_churn"]
    sample_chains: dict[str, dict[str, Any]] = {}
    for sym in sorted(bars_by_symbol):
        sb = bars_by_symbol[sym]
        chosen: dict[str, Any] | None = None
        for d_iso in reversed(sb.dates):
            if d_iso not in valid_inputs_dates:
                continue
            if realized_vol_20(sb, d_iso) is None:
                continue
            eff_date = date.fromisoformat(d_iso)
            chain_fn, spot_fn = make_chain_and_spot_fns(
                bars_by_symbol,
                vix,
                as_of=eff_date,
                spread_pct=spread_pct,
                risk_free_rate=risk_free_rate,
                skew_enabled=skew_enabled,
            )
            res = income_chain.fetch_mode_chain(mode_cfg, sym, chain_fn=chain_fn, today_et=eff_date)
            rows = [serialize_chain_row(r) for r in res["rows"]]
            chosen = {
                "symbol": sym,
                "as_of": d_iso,
                "spot": spot_fn(sym),
                "status": res["status"],
                "expiry": res["expiry"],
                "dte": res["dte"],
                "reason": res["reason"],
                "row_count": len(rows),
                "rows": rows,
            }
            break
        if chosen is None:
            chosen = {
                "symbol": sym,
                "as_of": None,
                "spot": None,
                "status": "no_chain",
                "expiry": None,
                "dte": None,
                "reason": "no valid IV inputs",
                "row_count": 0,
                "rows": [],
            }
        sample_chains[sym] = chosen

    return {
        "no_iv_inputs": no_iv_inputs,
        "sample_chains": sample_chains,
    }
