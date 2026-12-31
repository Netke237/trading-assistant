"""INCOME-STAGE2-STUDY T2a-T5a (#1147-#1151): synthetic chain, gate replay, trades, and statistics.

Pure offline study engine implementing plan sections 2, 2.1, and 3.1-3.7:
  * synthetic weekly (<= 60d) and 3rd-Friday monthly (<= 130d) expiries adjusted
    backward to the preceding NYSE trading day when a Friday is closed;
  * strictly no-look-ahead 20-session realized vol, VIX/RV_SPY scaling ratio k_t,
    entry and mark-day IV clipping, and optional linear OTM put skew;
  * pricing-scale strike grid (Decimal endpoints) and Cent-rounded Decimal bid/ask
    haircuts around Black-Scholes put mid prices, with live income_chain row keys;
  * Stage 1 Gate 1-5 + Gate 2 IV/swap replay through shipped functions with live
    lookback windows (now = t 20:00 America/New_York), Gate 1 checked on both signal
    session t and fill session f, clean pre-launch partner drops, ablations, and the
    mechanical baseline (skipping Gates 1, 3, 4, and 5);
  * purged evaluation/holdout splits, per-(run, variant, split) statistics and a
    month-clustered bootstrap CI (section 4);
  * next-session trade simulation with fill-day raw pricing scale, contracts=1 put
    selection via apply_put_selection, greedy per-(run, variant, post_swap_symbol)
    de-overlap, Decimal early buy-back vs expiry settlement, and daily marks.

SAFETY: Income code never imports an order, broker, exposure, daily-risk or auto-trade
module (tests/test_income_never_reaches_orders.py). To avoid running app/models/__init__.py
(which imports daily_risk and broker_attempt), black_scholes.py is loaded directly by path
via importlib.util.spec_from_file_location. No database import, no network.
"""
from __future__ import annotations

import bisect
import copy
import importlib.util
import math
import random
import statistics
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_DOWN, ROUND_FLOOR, ROUND_UP
from pathlib import Path
from typing import Any

from app.data.strike import canonical_strike
from app.schemas.income import IncomeCandidate
from app.scoring.contract_validator import hard_reject_liquidity_limits
from app.services import income_chain
from app.services import income_config
from app.services import income_entry
from app.services import income_market_safety
from app.services import income_put_selection
from app.services import income_swap
from app.services import income_trend
from app.services import income_universe
from app.services import income_validation_data as ivd
from app.services.history_gap_detector import get_nyse_trading_days, is_nyse_trading_day
from app.services.scheduling_tz import MARKET_TZ

# Pinned to app.scoring.stop_cost.RISK_FREE_RATE (verified by test, never imported here).
RISK_FREE_RATE = 0.05
DEFAULT_SPREAD_PCT = 8.0
MIN_OPTION_BID = Decimal("0.05")
OPTION_FEE_PER_LEG = Decimal("0.65")
_CENT = Decimal("0.01")
_HUNDRED = Decimal("100")

VARIANTS: tuple[str, ...] = (
    "monthly_churn",
    "low_risk_weekly",
    "set_and_forget",
    "aggressive_assignment",
)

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


# ---------------------------------------------------------------------------
# §2 & §2.1 Stage 1 gate replay, ablations, and mechanical baseline (T2)
# ---------------------------------------------------------------------------

RUN_NAMES: tuple[str, ...] = (
    "full",
    "drop_gate1",
    "drop_gate3",
    "drop_gate4",
    "drop_gate5",
    "mechanical",
)
GATE2_SWAP_MODE = "monthly_churn"
MIN_DAILY_BARS = 650
VIX_WINDOW_DAYS = 30
PARTNER_NOT_LISTED_REASON = "leveraged partner not yet listed"
NO_BARS_REASON = "no bars"

_SKIP_GATE1 = frozenset({"drop_gate1", "mechanical"})
_SKIP_GATE3 = frozenset({"drop_gate3"})


@dataclass(frozen=True)
class UniverseDropRecord:
    date: str
    symbol: str
    mapped_from: str | None
    gate: str
    reason: str


@dataclass(frozen=True)
class FillCandidate:
    signal_date: str
    fill_date: str
    symbol: str
    mapped_from: str | None
    rsi_tier: str
    iv_status: str
    atm_iv_pct: float | None
    weekly_rsi: float | None
    daily_rsi: float | None
    day_change_pct: float | None
    pullback_pct: float | None
    weekly_green_clouds: int | None
    daily_green_clouds: int | None


@dataclass
class GateReplayResult:
    start: str
    end: str
    trading_days: list[str]
    signal_days: list[str]
    daily_lookback_days: int
    funnels: dict[str, dict[str, int]]
    fill_candidates: dict[str, list[FillCandidate]]
    gate1_by_date: dict[str, dict[str, Any]]
    universe_drops: list[UniverseDropRecord]


def daily_lookback_days(cfg: dict[str, Any]) -> int:
    """Live daily candle lookback window in calendar days from loaded Ripster config."""
    max_slow = max(int(cfg["ripster"][c]["slow"]) for c in income_config.CLOUD_IDS)
    return max(400, int(max(MIN_DAILY_BARS, max_slow * 7) * 1.75))


def session_now_et(session: date) -> datetime:
    """Canonical post-close timestamp (20:00 America/New_York) for a completed NYSE session."""
    return datetime(session.year, session.month, session.day, 20, 0, tzinfo=MARKET_TZ)


def _cfg_with_macro(
    cfg: dict[str, Any],
    macro_events: Sequence[dict[str, str]],
    *,
    macro_valid_through: str | None = None,
) -> dict[str, Any]:
    cfg_t = copy.deepcopy(cfg)
    events = [{"name": e["name"], "date": e["date"]} for e in macro_events]
    cfg_t["market_safety"]["macro_events"] = events
    if macro_valid_through is not None:
        cfg_t["market_safety"]["macro_events_valid_through"] = macro_valid_through
    else:
        cfg_t["market_safety"]["macro_events_valid_through"] = (
            max(e["date"] for e in events) if events else None
        )
    return cfg_t


def _cfg_drop_gate4(cfg: dict[str, Any]) -> dict[str, Any]:
    cfg_g4 = copy.deepcopy(cfg)
    cfg_g4["entry_timing"]["day_drop_min_pct"] = -1e9
    cfg_g4["entry_timing"]["day_drop_max_pct"] = 1e9
    return cfg_g4


def _cfg_drop_gate5(cfg: dict[str, Any]) -> dict[str, Any]:
    cfg_g5 = copy.deepcopy(cfg)
    rt = cfg_g5["rsi_tiers"]
    rt["wait_at_or_above"] = 1e9
    rt["atm_put"] = -1e9
    rt["buy_shares"] = -1e9 - 1
    rt["long_call"] = -1e9 - 2
    return cfg_g5


def _empty_funnel(sessions: int) -> dict[str, int]:
    return {
        "sessions": sessions,
        "gate1_unsafe_sessions": 0,
        "gate1_pass_sessions": 0,
        "gate2_no_bars": 0,
        "gate2_partner_not_listed": 0,
        "gate2_swap_dropped": 0,
        "gate2_no_iv": 0,
        "gate2_pass": 0,
        "gate3_pass": 0,
        "gate3_paused": 0,
        "gate3_hold": 0,
        "gate3_no_data": 0,
        "gate4_pass": 0,
        "gate4_wait_red_day": 0,
        "gate4_no_data": 0,
        "gate5_pass": 0,
        "gate5_wait_rsi": 0,
        "gate5_other_instrument": 0,
        "gate5_no_data": 0,
        "signals": 0,
        "no_fill_gate1": 0,
        "fill_candidates": 0,
    }


def _symbol_daily_window(
    bars_by_symbol: dict[str, ivd.SymbolBars],
    symbol: str,
    start_iso: str,
    end_iso: str,
) -> list[dict[str, Any]]:
    sb = bars_by_symbol.get(symbol)
    if sb is None:
        return []
    return sb.candles_in_range(start_iso, end_iso)


def replay_gates(
    cfg: dict[str, Any],
    bars_by_symbol: dict[str, ivd.SymbolBars],
    vix: ivd.VixSeries,
    macro_events: Sequence[dict[str, str]],
    *,
    start: str,
    end: str,
    symbols: Sequence[str] | None = None,
    macro_valid_through: str | None = None,
    spread_pct: float = DEFAULT_SPREAD_PCT,
    risk_free_rate: float = RISK_FREE_RATE,
    skew_enabled: bool = False,
    runs: Sequence[str] = RUN_NAMES,
) -> GateReplayResult:
    """Replay Stage 1 Gates 1-5 + Gate 2 IV/swap across ``[start, end]`` for all 6 runs.

    Gate 1 is checked on both signal session ``t`` and fill session ``f`` (the next NYSE
    session) for ``full``, ``drop_gate3``, ``drop_gate4``, and ``drop_gate5``; ``drop_gate1``
    and ``mechanical`` skip both Gate 1 checks. ``mechanical`` skips Gates 1, 3, 4, and 5
    (without computing weekly RSI) and sets ``rsi_tier="atm_put"``.
    """
    start_d = date.fromisoformat(ivd.parse_strict_iso_date(start, field_name="start"))
    end_d = date.fromisoformat(ivd.parse_strict_iso_date(end, field_name="end"))
    if start_d > end_d:
        raise ValueError(f"start ({start}) is after end ({end})")

    trading_days = get_nyse_trading_days(start_d, end_d)
    signal_days = trading_days[:-1] if len(trading_days) >= 2 else []
    lookback = daily_lookback_days(cfg)

    cfg_macro = _cfg_with_macro(cfg, macro_events, macro_valid_through=macro_valid_through)
    cfg_entry_variants = {
        "default": cfg,
        "drop_gate4": _cfg_drop_gate4(cfg),
        "drop_gate5": _cfg_drop_gate5(cfg),
    }

    mega_caps = {s.strip().upper() for s in cfg["universe"]["mega_caps"]}
    partner_symbols = {
        s.strip().upper()
        for s in (cfg.get("leveraged_mapping") or {}).values()
        if isinstance(s, str) and s.strip()
    }
    qualified_base, _init_drops = income_universe.qualify_universe(
        cfg,
        symbols=None if symbols is None else list(symbols),
        market_cap_fn=lambda s: 1e15 if s.strip().upper() in mega_caps else None,
        fundamentals_fn=lambda _s: None,
    )

    # Gate 1 once per trading day (includes the final day so it serves as fill session f).
    gate1_by_date: dict[str, dict[str, Any]] = {}
    for day in trading_days:
        d_iso = day.isoformat()
        daily_start_iso = (day - timedelta(days=lookback)).isoformat()
        vix_start_iso = (day - timedelta(days=VIX_WINDOW_DAYS)).isoformat()
        qqq_daily = _symbol_daily_window(bars_by_symbol, "QQQ", daily_start_iso, d_iso)
        vix_daily = vix.window(vix_start_iso, d_iso)
        safety = income_market_safety.evaluate_market_safety(
            cfg_macro,
            qqq_daily=qqq_daily,
            vix_daily=vix_daily,
            live_vix=None,
            now=session_now_et(day),
        )
        gate1_by_date[d_iso] = safety.model_dump()

    funnels = {run: _empty_funnel(len(signal_days)) for run in RUN_NAMES}
    fill_candidates: dict[str, list[FillCandidate]] = {run: [] for run in RUN_NAMES}
    universe_drops: list[UniverseDropRecord] = []

    for idx, t_day in enumerate(signal_days):
        f_day = trading_days[idx + 1]
        t_iso = t_day.isoformat()
        f_iso = f_day.isoformat()
        now_t = session_now_et(t_day)
        daily_start_iso = (t_day - timedelta(days=lookback)).isoformat()

        # Gate 2 IV + swap once per signal session (reused across all 4 variants and 6 runs).
        chain_fn, spot_fn = make_chain_and_spot_fns(
            bars_by_symbol,
            vix,
            as_of=t_day,
            spread_pct=spread_pct,
            risk_free_rate=risk_free_rate,
            skew_enabled=skew_enabled,
        )
        enriched = income_chain.enrich_candidates_with_iv(
            cfg,
            qualified_base,
            mode=GATE2_SWAP_MODE,
            chain_fn=chain_fn,
            spot_fn=spot_fn,
            today_et=t_day,
        )
        post_swap, swap_drops = income_swap.apply_leveraged_swap(
            cfg,
            enriched,
            mode=GATE2_SWAP_MODE,
            chain_fn=chain_fn,
            spot_fn=spot_fn,
            today_et=t_day,
        )

        sess_no_bars = 0
        sess_partner_unlisted = 0
        sess_swap_dropped = len(swap_drops)
        for sd in swap_drops:
            universe_drops.append(UniverseDropRecord(
                date=t_iso,
                symbol=sd.symbol,
                mapped_from=None,
                gate=sd.gate,
                reason=sd.reason,
            ))

        with_bars = []
        for cand in post_swap:
            sym = cand.symbol.strip().upper()
            sb = bars_by_symbol.get(sym)
            if sb is None or t_iso not in sb.index:
                if sym in partner_symbols:
                    sess_partner_unlisted += 1
                    reason = PARTNER_NOT_LISTED_REASON
                else:
                    sess_no_bars += 1
                    reason = NO_BARS_REASON
                universe_drops.append(UniverseDropRecord(
                    date=t_iso,
                    symbol=sym,
                    mapped_from=cand.mapped_from,
                    gate="universe",
                    reason=reason,
                ))
                continue
            with_bars.append(cand)

        g2_pass_cands = [c for c in with_bars if c.iv_status == "pass"]
        sess_no_iv = len(with_bars) - len(g2_pass_cands)

        # Lazy per-session caches so shared gates run at most once per (symbol, t).
        stock_candles_cache: dict[str, list[dict[str, Any]]] = {}
        trend_cache: dict[str, dict[str, Any]] = {}
        entry_cache: dict[tuple[str, str], dict[str, Any]] = {}

        def _get_candles(sym: str) -> list[dict[str, Any]]:
            if sym not in stock_candles_cache:
                stock_candles_cache[sym] = _symbol_daily_window(
                    bars_by_symbol, sym, daily_start_iso, t_iso
                )
            return stock_candles_cache[sym]

        def _get_trend(sym: str) -> dict[str, Any]:
            if sym not in trend_cache:
                trend_cache[sym] = income_trend.evaluate_stock_trend(
                    cfg, _get_candles(sym), now=now_t
                )
            return trend_cache[sym]

        def _get_entry(variant_key: str, sym: str) -> dict[str, Any]:
            key = (variant_key, sym)
            if key not in entry_cache:
                entry_cache[key] = income_entry.evaluate_entry(
                    cfg_entry_variants[variant_key], _get_candles(sym), now=now_t
                )
            return entry_cache[key]

        g1_t_safe = gate1_by_date[t_iso]["verdict"] == "safe"
        g1_f_safe = gate1_by_date[f_iso]["verdict"] == "safe"

        for run in runs:
            fc = funnels[run]
            if run not in _SKIP_GATE1 and not g1_t_safe:
                fc["gate1_unsafe_sessions"] += 1
                continue
            fc["gate1_pass_sessions"] += 1
            fc["gate2_no_bars"] += sess_no_bars
            fc["gate2_partner_not_listed"] += sess_partner_unlisted
            fc["gate2_swap_dropped"] += sess_swap_dropped
            fc["gate2_no_iv"] += sess_no_iv
            fc["gate2_pass"] += len(g2_pass_cands)

            for cand in g2_pass_cands:
                sym = cand.symbol.strip().upper()
                if run == "mechanical":
                    fc["signals"] += 1
                    fc["fill_candidates"] += 1
                    fill_candidates[run].append(FillCandidate(
                        signal_date=t_iso,
                        fill_date=f_iso,
                        symbol=sym,
                        mapped_from=cand.mapped_from,
                        rsi_tier="atm_put",
                        iv_status=cand.iv_status,
                        atm_iv_pct=cand.atm_iv_pct,
                        weekly_rsi=None,
                        daily_rsi=None,
                        day_change_pct=None,
                        pullback_pct=None,
                        weekly_green_clouds=None,
                        daily_green_clouds=None,
                    ))
                    continue

                if run not in _SKIP_GATE3:
                    t_res = _get_trend(sym)
                    t_verdict = t_res["verdict"]
                    if t_verdict != "pass":
                        fc[f"gate3_{t_verdict}"] += 1
                        continue
                    w_green = t_res["weekly_green"]
                    d_green = t_res["daily_green"]
                else:
                    w_green = None
                    d_green = None
                fc["gate3_pass"] += 1

                entry_key = run if run in ("drop_gate4", "drop_gate5") else "default"
                e_res = _get_entry(entry_key, sym)
                e_verdict = e_res["verdict"]
                if e_verdict == "wait_red_day":
                    fc["gate4_wait_red_day"] += 1
                    continue
                if e_verdict == "no_data" and e_res["gate"] != "rsi_tier":
                    fc["gate4_no_data"] += 1
                    continue
                fc["gate4_pass"] += 1

                if e_verdict == "wait_rsi":
                    fc["gate5_wait_rsi"] += 1
                    continue
                if e_verdict == "other_instrument":
                    fc["gate5_other_instrument"] += 1
                    continue
                if e_verdict == "no_data":
                    fc["gate5_no_data"] += 1
                    continue
                fc["gate5_pass"] += 1
                fc["signals"] += 1

                if run not in _SKIP_GATE1 and not g1_f_safe:
                    fc["no_fill_gate1"] += 1
                    continue
                fc["fill_candidates"] += 1
                fill_candidates[run].append(FillCandidate(
                    signal_date=t_iso,
                    fill_date=f_iso,
                    symbol=sym,
                    mapped_from=cand.mapped_from,
                    rsi_tier=e_res["rsi_tier"],
                    iv_status=cand.iv_status,
                    atm_iv_pct=cand.atm_iv_pct,
                    weekly_rsi=e_res["weekly_rsi"],
                    daily_rsi=e_res["daily_rsi"],
                    day_change_pct=e_res["day_change_pct"],
                    pullback_pct=e_res["pullback_pct"],
                    weekly_green_clouds=w_green,
                    daily_green_clouds=d_green,
                ))

    return GateReplayResult(
        start=start_d.isoformat(),
        end=end_d.isoformat(),
        trading_days=[d.isoformat() for d in trading_days],
        signal_days=[d.isoformat() for d in signal_days],
        daily_lookback_days=lookback,
        funnels=funnels,
        fill_candidates=fill_candidates,
        gate1_by_date=gate1_by_date,
        universe_drops=universe_drops,
    )


def gate_replay_summary(result: GateReplayResult) -> dict[str, Any]:
    """Compact JSON-safe summary of a ``GateReplayResult`` for ``report.json``."""
    return {
        "daily_lookback_days": result.daily_lookback_days,
        "trading_days": len(result.trading_days),
        "signal_sessions": len(result.signal_days),
        "runs": result.funnels,
        "universe_drops_count": len(result.universe_drops),
        "partner_not_listed_drops": sum(
            1 for d in result.universe_drops if d.reason == PARTNER_NOT_LISTED_REASON
        ),
    }


# ---------------------------------------------------------------------------
# §3.4-3.7 Trade simulation, de-overlap, pricing scale, and daily marks (T3)
# ---------------------------------------------------------------------------

@dataclass
class TradeSimulationResult:
    variants: tuple[str, ...]
    counts: dict[str, dict[str, dict[str, int]]]
    trades: dict[str, dict[str, list[dict[str, Any]]]]
    # Fill dates of the signals counted in ``skipped_overlap``, per run and variant.
    skipped_overlap_fills: dict[str, dict[str, list[str]]] = field(default_factory=dict)


def _empty_trade_counts(candidates: int) -> dict[str, int]:
    return {
        "candidates": candidates,
        "no_fill": 0,
        "no_put": 0,
        "skipped_overlap": 0,
        "incomplete": 0,
        "vix_missing": 0,
        "completed": 0,
    }


def _vix_close_for_mark(vix: ivd.VixSeries | None, date_iso: str) -> float | None:
    """Return ``vix.asof(date_iso)`` only while ``date_iso <= vix.last_date``."""
    if vix is None or vix.last_date is None or date_iso > vix.last_date:
        return None
    return vix.asof(date_iso)


def simulate_single_put_lifecycle(
    *,
    symbol: str,
    bars: ivd.SymbolBars,
    vix: ivd.VixSeries | None,
    fill_date: str,
    expiry: str,
    strike: float,
    credit: float,
    sell_ask_fill: float,
    buy_back_price: float,
    scale: float,
    iv_entry: float | None = None,
    vix_entry: float | None = None,
    spread_pct: float = DEFAULT_SPREAD_PCT,
    risk_free_rate: float = RISK_FREE_RATE,
    skew_enabled: bool = False,
    mid_fn: Callable[[str, float, float], float] | None = None,
) -> tuple[str, dict[str, Any] | None]:
    """Simulate one open short put from fill session ``fill_date`` to exit.

    Requires ``bars.last_date >= settlement_d`` (the last NYSE trading day on or before
    ``expiry``) upfront so late-dataset early buy-back winners cannot enter the sample
    while unclosed expiry-loss peers are excluded as ``incomplete``.

    When marks are priced from VIX (``mid_fn is None``), ``vix.last_date`` must likewise
    reach ``settlement_d``, else ``vix_missing``: a trade whose life passes the VIX file's
    end is excluded whether it would win or lose.

    Early buy-back checks run on every bar strictly between ``fill_date`` and the
    settlement bar (last bar dated ``<= expiry``) using exact ``Decimal`` comparison
    ``sell_ask_u <= Decimal(str(buy_back_price))`` and charge 2x ``$0.65``. Otherwise
    the put settles at expiry intrinsic value on the settlement bar and charges 1x
    ``$0.65``.
    """
    _sym = symbol.strip().upper()
    if not _is_finite_num(scale) or scale <= 0:
        raise ValueError(f"{_sym}: scale must be finite and > 0 (got {scale!r})")
    fill_d = date.fromisoformat(ivd.parse_strict_iso_date(fill_date, field_name="fill_date"))
    expiry_d = date.fromisoformat(ivd.parse_strict_iso_date(expiry, field_name="expiry"))
    settlement_d = _adjust_to_trading_day(expiry_d)
    if settlement_d <= fill_d:
        return "incomplete", None
    if bars.last_date is None or bars.last_date < settlement_d.isoformat():
        return "incomplete", None
    if mid_fn is None and (
        vix is None or vix.last_date is None or vix.last_date < settlement_d.isoformat()
    ):
        return "vix_missing", None

    lo = bisect.bisect_right(bars.dates, fill_date)
    hi_incl = bisect.bisect_right(bars.dates, expiry)
    if hi_incl <= lo:
        return "incomplete", None
    expiry_idx = hi_incl - 1

    credit_d = Decimal(str(credit))
    sell_ask_fill_d = Decimal(str(sell_ask_fill))
    buy_back_d = Decimal(str(buy_back_price))
    strike_d = Decimal(str(strike))
    collateral_d = strike_d * _HUNDRED

    m_f_d = (credit_d - sell_ask_fill_d) * _HUNDRED - OPTION_FEE_PER_LEG
    marks: list[dict[str, Any]] = [
        {"date": fill_date, "sell_ask": float(sell_ask_fill_d), "m": float(m_f_d)}
    ]

    for idx in range(lo, expiry_idx):
        u_iso = bars.dates[idx]
        u_d = date.fromisoformat(u_iso)
        spot_p_u = bars.close[idx] * scale
        t_u = (expiry_d - u_d).days / 365.0

        if mid_fn is not None:
            mid_u = float(mid_fn(u_iso, spot_p_u, t_u))
        else:
            vix_u = _vix_close_for_mark(vix, u_iso)
            if vix_u is None:
                return "vix_missing", None
            iv_u_atm = iv_on_day(iv_entry, vix_u, vix_entry)
            if iv_u_atm is None:
                return "vix_missing", None
            iv_u = skewed_iv(iv_u_atm, spot_p_u, float(strike), skew_enabled=skew_enabled)
            mid_u = float(bs_price(spot_p_u, float(strike), t_u, risk_free_rate, iv_u, is_call=False))

        _bid_u_d, sell_ask_u_d = haircut_bid_ask(mid_u, spread_pct)
        if sell_ask_u_d <= buy_back_d:
            net_pnl_d = (credit_d - buy_back_d) * _HUNDRED - OPTION_FEE_PER_LEG * 2
            marks.append({"date": u_iso, "sell_ask": float(sell_ask_u_d), "m": float(net_pnl_d)})
            days_held = max(1, (u_d - fill_d).days)
            roc = float(net_pnl_d / collateral_d)
            return "completed", {
                "exit_date": u_iso,
                "days_held": days_held,
                "exit_reason": "early_buyback",
                "assigned": False,
                "assignment_loss": 0.0,
                "net_pnl": float(net_pnl_d),
                "collateral": float(collateral_d),
                "return_on_collateral": roc,
                "annualized_roc": roc * (365.0 / days_held),
                "marks": marks,
            }

        m_u_d = (credit_d - sell_ask_u_d) * _HUNDRED - OPTION_FEE_PER_LEG
        marks.append({"date": u_iso, "sell_ask": float(sell_ask_u_d), "m": float(m_u_d)})

    exp_iso = bars.dates[expiry_idx]
    exp_d = date.fromisoformat(exp_iso)
    close_p_exp = bars.close[expiry_idx] * scale
    assignment_loss_d = max(Decimal("0"), strike_d - Decimal(str(close_p_exp)))
    net_pnl_d = (credit_d - assignment_loss_d) * _HUNDRED - OPTION_FEE_PER_LEG
    assigned = assignment_loss_d > 0
    exit_reason = "assigned_at_expiry" if assigned else "expired_worthless"
    marks.append({"date": exp_iso, "sell_ask": float(assignment_loss_d), "m": float(net_pnl_d)})
    days_held = max(1, (exp_d - fill_d).days)
    roc = float(net_pnl_d / collateral_d)
    return "completed", {
        "exit_date": exp_iso,
        "days_held": days_held,
        "exit_reason": exit_reason,
        "assigned": assigned,
        "assignment_loss": float(assignment_loss_d),
        "net_pnl": float(net_pnl_d),
        "collateral": float(collateral_d),
        "return_on_collateral": roc,
        "annualized_roc": roc * (365.0 / days_held),
        "marks": marks,
    }


def simulate_trades(
    cfg: dict[str, Any],
    replay: GateReplayResult,
    bars_by_symbol: dict[str, ivd.SymbolBars],
    vix: ivd.VixSeries,
    *,
    variants: Sequence[str] = VARIANTS,
    spread_pct: float = DEFAULT_SPREAD_PCT,
    risk_free_rate: float = RISK_FREE_RATE,
    skew_enabled: bool = False,
    runs: Sequence[str] = RUN_NAMES,
) -> TradeSimulationResult:
    """Simulate trades across every run and variant from ``replay.fill_candidates``.

    Prices everything on fill session ``f`` using a constant per-trade raw pricing scale
    ``s = raw_close_f / adj_close_f`` (``1.0`` when ``raw_scale_unknown``), deep-copies
    ``cfg`` with ``put_selection.contracts = 1``, and applies greedy de-overlap per
    ``(run, variant, post_swap_symbol)`` over completed trades (``open_fill <= f <= open_exit``).
    Excluded ``incomplete`` and ``vix_missing`` trades are counted, omitted from ``trades``,
    and do not block ``open_until`` for later signals.
    """
    variant_tuple = tuple(variants)
    cfg_1 = copy.deepcopy(cfg)
    cfg_1["put_selection"]["contracts"] = 1

    counts: dict[str, dict[str, dict[str, int]]] = {}
    trades_out: dict[str, dict[str, list[dict[str, Any]]]] = {}
    open_until: dict[tuple[str, str, str], str] = {}
    skipped_fills: dict[str, dict[str, list[str]]] = {}

    # Pure memoization across runs/variants within one simulate_trades call (all pricing
    # parameters are fixed for this call). Open-position state stays strictly per
    # (run, variant, post_swap_symbol).
    expiries_by_date: dict[date, list[str]] = {}
    chain_by_expiry: dict[tuple[str, str, str], dict[str, Any]] = {}
    entry_inputs_cache: dict[tuple[str, str], tuple[float, float, float, float] | None] = {}
    put_cache: dict[tuple[str, str, str, str], Any] = {}
    lifecycle_cache: dict[
        tuple[str, str, str, float, float, float, float, float],
        tuple[str, dict[str, Any] | None],
    ] = {}

    def _entry_inputs(sym: str, f_iso: str) -> tuple[float, float, float, float] | None:
        ekey = (sym, f_iso)
        if ekey in entry_inputs_cache:
            return entry_inputs_cache[ekey]
        sb = bars_by_symbol.get(sym)
        if sb is None or f_iso not in sb.index:
            entry_inputs_cache[ekey] = None
            return None
        scale = pricing_scale(sb, f_iso)
        iv_pair = compute_entry_iv(sb, bars_by_symbol, vix, f_iso)
        if scale is None or iv_pair is None:
            entry_inputs_cache[ekey] = None
            return None
        spot_p_f = (
            sb.adj_close_by_date(f_iso)
            if sb.raw_scale_unknown
            else sb.raw_close_by_date(f_iso)
        )
        if spot_p_f is None or not _is_finite_num(spot_p_f) or spot_p_f <= 0:
            entry_inputs_cache[ekey] = None
            return None
        iv_entry, vix_entry = iv_pair
        val = (scale, iv_entry, vix_entry, float(spot_p_f))
        entry_inputs_cache[ekey] = val
        return val

    def _cached_chain_fn(
        base_chain_fn: Callable[..., dict[str, Any]],
        sym: str,
        f_iso: str,
        f_date: date,
    ) -> Callable[..., dict[str, Any]]:
        def _fetch(
            symbol: str,
            dte_min: int,
            dte_max: int,
            today_et: date | None = None,
        ) -> dict[str, Any]:
            eff_date = today_et if today_et is not None else f_date
            if eff_date not in expiries_by_date:
                expiries_by_date[eff_date] = synthetic_expiries(eff_date)
            exp = income_chain.pick_income_expiration(
                expiries_by_date[eff_date], int(dte_min), int(dte_max), eff_date
            )
            if exp is None:
                return {
                    "status": "no_expiry_in_window",
                    "expiry": None,
                    "dte": None,
                    "rows": [],
                    "reason": "no expiry in window",
                }
            ckey = (sym, f_iso, exp)
            if ckey not in chain_by_expiry:
                chain_by_expiry[ckey] = base_chain_fn(symbol, dte_min, dte_max, today_et=eff_date)
            return chain_by_expiry[ckey]

        return _fetch

    for run in runs:
        raw_cands = replay.fill_candidates.get(run, [])
        sorted_cands = sorted(
            raw_cands,
            key=lambda c: (c.fill_date, c.signal_date, c.symbol.strip().upper()),
        )
        counts[run] = {}
        trades_out[run] = {}

        for variant in variant_tuple:
            bucket_counts = _empty_trade_counts(len(sorted_cands))
            bucket_trades: list[dict[str, Any]] = []

            for cand in sorted_cands:
                sym = cand.symbol.strip().upper()
                f_iso = cand.fill_date
                key = (run, variant, sym)

                open_exit = open_until.get(key)
                if open_exit is not None and f_iso <= open_exit:
                    bucket_counts["skipped_overlap"] += 1
                    skipped_fills.setdefault(run, {}).setdefault(variant, []).append(f_iso)
                    continue

                entry = _entry_inputs(sym, f_iso)
                if entry is None:
                    bucket_counts["no_fill"] += 1
                    continue
                scale, iv_entry, vix_entry, spot_p_f = entry
                sb = bars_by_symbol[sym]

                pkey = (variant, sym, f_iso, cand.rsi_tier)
                if pkey in put_cache:
                    put = put_cache[pkey]
                else:
                    f_date = date.fromisoformat(f_iso)
                    base_chain_fn, spot_fn = make_chain_and_spot_fns(
                        bars_by_symbol,
                        vix,
                        as_of=f_date,
                        spread_pct=spread_pct,
                        risk_free_rate=risk_free_rate,
                        skew_enabled=skew_enabled,
                        spot_override=spot_p_f,
                        scale_override=scale,
                    )
                    cand_obj = IncomeCandidate(
                        symbol=sym,
                        mapped_from=cand.mapped_from,
                        iv_status="pass",
                        rsi_tier=cand.rsi_tier,
                        weekly_rsi=cand.weekly_rsi,
                    )
                    selected, _dropped = income_put_selection.apply_put_selection(
                        cfg_1,
                        [cand_obj],
                        mode=variant,
                        chain_fn=_cached_chain_fn(base_chain_fn, sym, f_iso, f_date),
                        spot_fn=spot_fn,
                        today_et=f_date,
                    )
                    put = selected[0].put if selected else None
                    put_cache[pkey] = put

                if put is None or put.ask is None or put.expiry is None:
                    bucket_counts["no_put"] += 1
                    continue

                lkey = (
                    sym,
                    f_iso,
                    put.expiry,
                    float(put.strike),
                    float(put.credit),
                    float(put.ask),
                    float(put.buy_back_price),
                    scale,
                )
                if lkey in lifecycle_cache:
                    status, cached_outcome = lifecycle_cache[lkey]
                    outcome = None if cached_outcome is None else copy.deepcopy(cached_outcome)
                else:
                    status, outcome_raw = simulate_single_put_lifecycle(
                        symbol=sym,
                        bars=sb,
                        vix=vix,
                        fill_date=f_iso,
                        expiry=put.expiry,
                        strike=float(put.strike),
                        credit=float(put.credit),
                        sell_ask_fill=float(put.ask),
                        buy_back_price=float(put.buy_back_price),
                        scale=scale,
                        iv_entry=iv_entry,
                        vix_entry=vix_entry,
                        spread_pct=spread_pct,
                        risk_free_rate=risk_free_rate,
                        skew_enabled=skew_enabled,
                    )
                    lifecycle_cache[lkey] = (status, outcome_raw)
                    outcome = None if outcome_raw is None else copy.deepcopy(outcome_raw)

                if status != "completed" or outcome is None:
                    bucket_counts[status] += 1
                    continue

                open_until[key] = outcome["exit_date"]
                bucket_counts["completed"] += 1
                bucket_trades.append({
                    "run": run,
                    "variant": variant,
                    "signal_date": cand.signal_date,
                    "fill_date": f_iso,
                    "entry_date": f_iso,
                    "symbol": sym,
                    "mapped_from": cand.mapped_from,
                    "rsi_tier": cand.rsi_tier,
                    "strike": float(put.strike),
                    "expiry": put.expiry,
                    "dte": put.dte,
                    "credit": float(put.credit),
                    "buy_back_price": float(put.buy_back_price),
                    "collateral": outcome["collateral"],
                    "scale": scale,
                    "raw_scale_unknown": sb.raw_scale_unknown,
                    "exit_date": outcome["exit_date"],
                    "days_held": outcome["days_held"],
                    "exit_reason": outcome["exit_reason"],
                    "assigned": outcome["assigned"],
                    "assignment_loss": outcome["assignment_loss"],
                    "net_pnl": outcome["net_pnl"],
                    "return_on_collateral": outcome["return_on_collateral"],
                    "annualized_roc": outcome["annualized_roc"],
                    "iv_entry": iv_entry,
                    "vix_entry": vix_entry,
                    "marks": outcome["marks"],
                })

            counts[run][variant] = bucket_counts
            trades_out[run][variant] = bucket_trades

    return TradeSimulationResult(
        variants=variant_tuple,
        counts=counts,
        trades=trades_out,
        skipped_overlap_fills=skipped_fills,
    )


def _summarize_trade_for_report(trade: dict[str, Any]) -> dict[str, Any]:
    marks = trade["marks"]
    return {
        "signal_date": trade["signal_date"],
        "fill_date": trade["fill_date"],
        "symbol": trade["symbol"],
        "mapped_from": trade["mapped_from"],
        "rsi_tier": trade["rsi_tier"],
        "strike": trade["strike"],
        "expiry": trade["expiry"],
        "dte": trade["dte"],
        "credit": trade["credit"],
        "buy_back_price": trade["buy_back_price"],
        "collateral": trade["collateral"],
        "scale": trade["scale"],
        "raw_scale_unknown": trade["raw_scale_unknown"],
        "exit_date": trade["exit_date"],
        "days_held": trade["days_held"],
        "exit_reason": trade["exit_reason"],
        "assigned": trade["assigned"],
        "assignment_loss": trade["assignment_loss"],
        "net_pnl": trade["net_pnl"],
        "return_on_collateral": trade["return_on_collateral"],
        "annualized_roc": trade["annualized_roc"],
        "marks_count": len(marks),
        "min_mark": min((m["m"] for m in marks), default=None),
        "final_mark": marks[-1]["m"] if marks else None,
    }


def trades_summary_for_report(result: TradeSimulationResult) -> dict[str, Any]:
    """JSON-safe per-run, per-variant trade counts and summaries (omits raw daily marks)."""
    return {
        run: {
            variant: {
                "counts": dict(result.counts[run][variant]),
                "trades_summary": [
                    _summarize_trade_for_report(t)
                    for t in result.trades[run][variant]
                ],
            }
            for variant in result.variants
        }
        for run in RUN_NAMES
    }


# ---------------------------------------------------------------------------
# §4 Purged splits, per-split statistics, and month-clustered bootstrap (T5a)
# ---------------------------------------------------------------------------

BOOTSTRAP_RESAMPLES = 2000
BOOTSTRAP_SEED = 20261225
SPLIT_EVAL_START = "2009-01-01"
SPLIT_EVAL_END = "2024-12-31"
SPLIT_HOLDOUT_START = "2025-01-01"
SPLIT_HOLDOUT_END = "2026-12-31"


def trade_split(fill_date: str, expiry: str) -> str | None:
    """Purged split of one observation by entry and end date; ``None`` if outside both.

    Trades pass fill date and EXPIRY (not exit date); Track 3 passes entry and exit date.
    """
    if SPLIT_EVAL_START <= fill_date <= SPLIT_EVAL_END:
        return "evaluation" if expiry <= SPLIT_EVAL_END else "purged"
    if SPLIT_HOLDOUT_START <= fill_date <= SPLIT_HOLDOUT_END:
        return "holdout"
    return None


def _percentile(sorted_vals: Sequence[float], p: float) -> float:
    """Linear interpolation (p in 0..100), as in ``options_profiles_offline_study.percentile``."""
    pos = (p / 100.0) * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_vals) - 1)
    return float(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo))


def bootstrap_mean_ci(trades: Sequence[dict[str, Any]]) -> tuple[float, float] | None:
    """95% CI of mean return on collateral, resampling whole entry calendar months.

    ``None`` with fewer than 2 entry months.
    """
    months: dict[str, list[float]] = {}
    for t in trades:
        months.setdefault(t["fill_date"][:7], []).append(t["return_on_collateral"])
    if len(months) < 2:
        return None
    clusters = [(math.fsum(months[m]), len(months[m])) for m in sorted(months)]
    rng = random.Random(BOOTSTRAP_SEED)
    means: list[float] = []
    for _ in range(BOOTSTRAP_RESAMPLES):
        sample = rng.choices(clusters, k=len(clusters))
        means.append(math.fsum(c[0] for c in sample) / sum(c[1] for c in sample))
    means.sort()
    return _percentile(means, 2.5), _percentile(means, 97.5)


def summarize_split_trades(trades: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Statistics of one trade list; every value but the two counts is ``None`` when empty.

    ``tail_adjusted_return`` is ``mean / |P5|`` when ``P5 != 0``; at ``P5 == 0`` it is
    ``math.inf`` for a positive mean, else ``None``.
    """
    n = len(trades)
    out: dict[str, Any] = {
        "trades": n,
        "symbols": len({t["symbol"] for t in trades}),
        "mean_return_on_collateral": None,
        "median_return_on_collateral": None,
        "mean_annualized_roc": None,
        "assignment_rate": None,
        "early_exit_rate": None,
        "p5_return_on_collateral": None,
        "worst_return_on_collateral": None,
        "tail_adjusted_return": None,
        "ci95": None,
    }
    if n == 0:
        return out
    rocs = sorted(t["return_on_collateral"] for t in trades)
    mean = math.fsum(rocs) / n
    p5 = _percentile(rocs, 5.0)
    if p5 != 0:
        tail = mean / abs(p5)
    else:
        tail = math.inf if mean > 0 else None
    out.update(
        mean_return_on_collateral=mean,
        median_return_on_collateral=float(statistics.median(rocs)),
        mean_annualized_roc=math.fsum(t["annualized_roc"] for t in trades) / n,
        assignment_rate=sum(1 for t in trades if t["assignment_loss"] > 0) / n,
        early_exit_rate=sum(1 for t in trades if t["exit_reason"] == "early_buyback") / n,
        p5_return_on_collateral=p5,
        worst_return_on_collateral=rocs[0],
        tail_adjusted_return=tail,
        ci95=bootstrap_mean_ci(trades),
    )
    return out


def statistics_for_report(result: TradeSimulationResult) -> dict[str, Any]:
    """JSON-safe per-(run, variant, split) statistics; ``+inf`` is written as ``"inf"``.

    A skipped-overlap signal never gets an expiry, so it is assigned to evaluation or
    holdout by its fill date alone; the purged split carries only its trade count.
    """
    out: dict[str, Any] = {}
    for run in RUN_NAMES:
        out[run] = {}
        for variant in result.variants:
            by_split: dict[str | None, list[dict[str, Any]]] = {}
            for t in result.trades[run][variant]:
                by_split.setdefault(trade_split(t["fill_date"], t["expiry"]), []).append(t)
            skipped = result.skipped_overlap_fills.get(run, {}).get(variant, [])
            buckets: dict[str, Any] = {"purged": {"trades": len(by_split.get("purged", []))}}
            for split in _TRACK3_SPLITS:
                st = summarize_split_trades(by_split.get(split, []))
                if st["tail_adjusted_return"] == math.inf:
                    st["tail_adjusted_return"] = "inf"
                # A fill date is its own latest possible expiry: only evaluation/holdout result.
                st["skipped_overlap"] = sum(1 for f in skipped if trade_split(f, f) == split)
                buckets[split] = st
            out[run][variant] = buckets
    return out


# ---------------------------------------------------------------------------
# §2.2 Track 3: all-14-symbol underlying entry study (T4)
# ---------------------------------------------------------------------------

TRACK3_HORIZONS: tuple[int, ...] = (10, 30, 75)
ATR_PERIOD = 14
TRACK3_EXCURSION_SIGN = (
    "long_underlying: mfe=(high-close_t)/denom, mae=(close_t-low)/denom (positive=adverse)"
)
_TRACK3_SPLITS: tuple[str, ...] = ("evaluation", "holdout")
_TRACK3_COHORTS: tuple[str, ...] = ("signal", "all")


@dataclass
class Track3Result:
    horizons: tuple[int, ...]
    base_symbols: tuple[str, ...]
    excursion_sign: str
    atr_period: int
    per_symbol: dict[str, dict[str, Any]]
    pooled: dict[str, Any]
    missing_horizon_counts: dict[str, dict[int, int]]
    purged_counts: dict[str, dict[int, int]]
    warmup_skipped: dict[str, int]
    gate_no_data_counts: dict[str, dict[str, int]]
    observations: list[dict[str, Any]]


def wilder_atr(
    high: Sequence[float],
    low: Sequence[float],
    close: Sequence[float],
    period: int = ATR_PERIOD,
) -> list[float | None]:
    """Wilder ATR; entry i uses only bars <= i (None before index ``period``).

    Copied from ``options_profiles_offline_study.wilder_atr`` so this module never
    imports the script package.
    """
    n = len(close)
    if len(high) != n or len(low) != n:
        raise ValueError(f"OHLC lengths must match (high={len(high)}, low={len(low)}, close={n})")
    out: list[float | None] = [None] * n
    if period <= 0 or n <= period:
        return out
    tr = [0.0] * n
    for i in range(1, n):
        tr[i] = max(
            high[i] - low[i],
            abs(high[i] - close[i - 1]),
            abs(low[i] - close[i - 1]),
        )
    atr = sum(tr[1 : period + 1]) / period
    out[period] = atr
    for i in range(period + 1, n):
        atr = (atr * (period - 1) + tr[i]) / period
        out[i] = atr
    return out


def base_universe_symbols(cfg: dict[str, Any]) -> list[str]:
    """Deduplicated uppercased ``mega_caps + beginner_etfs`` preserving config order."""
    uni = cfg["universe"]
    seen: set[str] = set()
    out: list[str] = []
    for raw in (*uni["mega_caps"], *uni["beginner_etfs"]):
        sym = raw.strip().upper()
        if sym and sym not in seen:
            seen.add(sym)
            out.append(sym)
    return out


def _summarize_track3_cohort(rows: Sequence[dict[str, float]]) -> dict[str, int | float | None]:
    if not rows:
        return {
            "count": 0,
            "mean_fwd_ret_pct": None,
            "median_fwd_ret_pct": None,
            "mean_fwd_ret_atr": None,
            "median_fwd_ret_atr": None,
            "mean_mfe_pct": None,
            "mean_mae_pct": None,
            "mean_mfe_atr": None,
            "mean_mae_atr": None,
        }
    fwd_pct = [r["fwd_ret_pct"] for r in rows]
    fwd_atr = [r["fwd_ret_atr"] for r in rows]
    return {
        "count": len(rows),
        "mean_fwd_ret_pct": statistics.fmean(fwd_pct),
        "median_fwd_ret_pct": statistics.median(fwd_pct),
        "mean_fwd_ret_atr": statistics.fmean(fwd_atr),
        "median_fwd_ret_atr": statistics.median(fwd_atr),
        "mean_mfe_pct": statistics.fmean(r["mfe_pct"] for r in rows),
        "mean_mae_pct": statistics.fmean(r["mae_pct"] for r in rows),
        "mean_mfe_atr": statistics.fmean(r["mfe_atr"] for r in rows),
        "mean_mae_atr": statistics.fmean(r["mae_atr"] for r in rows),
    }


def _empty_track3_buckets(
    horizons: Sequence[int],
) -> dict[str, dict[int, dict[str, list[dict[str, float]]]]]:
    return {
        split: {h: {cohort: [] for cohort in _TRACK3_COHORTS} for h in horizons}
        for split in _TRACK3_SPLITS
    }


def _build_track3_scope_summary(
    *,
    horizons: Sequence[int],
    buckets: dict[str, dict[int, dict[str, list[dict[str, float]]]]],
    sessions: int,
    signal_sessions: int,
    warmup_skipped: int,
    gate_no_data_counts: dict[str, int],
    missing_horizon_counts: dict[int, int],
    purged_counts: dict[int, int],
    in_bars: bool | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if in_bars is not None:
        out["in_bars"] = in_bars
    out.update({
        "sessions": sessions,
        "signal_sessions": signal_sessions,
        "warmup_skipped": warmup_skipped,
        "gate_no_data_counts": dict(gate_no_data_counts),
        "missing_horizon_counts": {str(h): missing_horizon_counts[h] for h in horizons},
        "purged_counts": {str(h): purged_counts[h] for h in horizons},
        "splits": {
            split: {
                str(h): {
                    cohort: _summarize_track3_cohort(buckets[split][h][cohort])
                    for cohort in _TRACK3_COHORTS
                }
                for h in horizons
            }
            for split in _TRACK3_SPLITS
        },
    })
    return out


def run_underlying_entry_study(
    cfg: dict[str, Any],
    bars_by_symbol: dict[str, ivd.SymbolBars],
    vix: ivd.VixSeries,
    macro_events: Sequence[dict[str, str]],
    *,
    start: str,
    end: str,
    gate1_by_date: dict[str, dict[str, Any]] | None = None,
    macro_valid_through: str | None = None,
    horizons: Sequence[int] = TRACK3_HORIZONS,
    atr_period: int = ATR_PERIOD,
) -> Track3Result:
    """Run Track 3 underlying entry study on the 14 base symbols (adjusted bars only).

    No leveraged swap, no IV filter, and no synthetic option chain are applied; leveraged
    partner tickers outside ``mega_caps + beginner_etfs`` are never evaluated here. Forward
    outcomes use adjusted OHLC only, with Wilder ATR(``atr_period``) computed strictly from
    bars ``<= t`` over each symbol's full loaded history (including pre-``start`` warm-up).
    """
    start_iso = ivd.parse_strict_iso_date(start, field_name="start")
    end_iso = ivd.parse_strict_iso_date(end, field_name="end")
    if start_iso > end_iso:
        raise ValueError(f"start ({start_iso}) is after end ({end_iso})")
    if not isinstance(atr_period, int) or isinstance(atr_period, bool) or atr_period <= 0:
        raise ValueError(f"atr_period must be a positive int (got {atr_period!r})")
    horizon_list: list[int] = []
    for h in horizons:
        if not isinstance(h, int) or isinstance(h, bool) or h <= 0:
            raise ValueError(f"horizon must be a positive int (got {h!r})")
        if h not in horizon_list:
            horizon_list.append(h)
    horizon_tuple = tuple(horizon_list)

    base_syms = tuple(base_universe_symbols(cfg))
    lookback = daily_lookback_days(cfg)

    g1_cache: dict[str, dict[str, Any]] = dict(gate1_by_date) if gate1_by_date is not None else {}
    cfg_macro: dict[str, Any] | None = None

    def _gate1_safe(t_iso: str, t_day: date) -> bool:
        nonlocal cfg_macro
        cached = g1_cache.get(t_iso)
        if cached is None:
            if cfg_macro is None:
                cfg_macro = _cfg_with_macro(
                    cfg, macro_events, macro_valid_through=macro_valid_through
                )
            daily_start_iso = (t_day - timedelta(days=lookback)).isoformat()
            vix_start_iso = (t_day - timedelta(days=VIX_WINDOW_DAYS)).isoformat()
            qqq_daily = _symbol_daily_window(bars_by_symbol, "QQQ", daily_start_iso, t_iso)
            vix_daily = vix.window(vix_start_iso, t_iso)
            cached = income_market_safety.evaluate_market_safety(
                cfg_macro,
                qqq_daily=qqq_daily,
                vix_daily=vix_daily,
                live_vix=None,
                now=session_now_et(t_day),
            ).model_dump()
            g1_cache[t_iso] = cached
        return cached["verdict"] == "safe"

    pooled_buckets = _empty_track3_buckets(horizon_tuple)
    pooled_sessions = 0
    pooled_signals = 0
    pooled_warmup = 0
    pooled_no_data = {"gate3_no_data": 0, "gate4_no_data": 0, "gate5_no_data": 0}
    pooled_missing = {h: 0 for h in horizon_tuple}
    pooled_purged = {h: 0 for h in horizon_tuple}

    per_symbol: dict[str, dict[str, Any]] = {}
    missing_by_sym: dict[str, dict[int, int]] = {}
    purged_by_sym: dict[str, dict[int, int]] = {}
    warmup_by_sym: dict[str, int] = {}
    no_data_by_sym: dict[str, dict[str, int]] = {}
    observations: list[dict[str, Any]] = []

    for sym in base_syms:
        sym_buckets = _empty_track3_buckets(horizon_tuple)
        sym_sessions = 0
        sym_signals = 0
        sym_warmup = 0
        sym_no_data = {"gate3_no_data": 0, "gate4_no_data": 0, "gate5_no_data": 0}
        sym_missing = {h: 0 for h in horizon_tuple}
        sym_purged = {h: 0 for h in horizon_tuple}

        sb = bars_by_symbol.get(sym)
        in_bars = sb is not None
        if sb is not None:
            atr_series = wilder_atr(sb.high, sb.low, sb.close, period=atr_period)
            lo_idx = bisect.bisect_left(sb.dates, start_iso)
            hi_idx = bisect.bisect_right(sb.dates, end_iso)
            n_bars = len(sb.dates)

            for idx in range(lo_idx, hi_idx):
                atr_t = atr_series[idx]
                entry = sb.close[idx]
                if atr_t is None or not _is_finite_num(atr_t) or atr_t <= 0 or not _is_finite_num(entry) or entry <= 0:
                    sym_warmup += 1
                    continue

                t_iso = sb.dates[idx]
                t_day = date.fromisoformat(t_iso)
                now_t = session_now_et(t_day)
                daily_start_iso = (t_day - timedelta(days=lookback)).isoformat()
                candles = sb.candles_in_range(daily_start_iso, t_iso)

                g1_safe = _gate1_safe(t_iso, t_day)
                t_res = income_trend.evaluate_stock_trend(cfg, candles, now=now_t)
                e_res = income_entry.evaluate_entry(cfg, candles, now=now_t)

                if t_res["verdict"] == "no_data":
                    sym_no_data["gate3_no_data"] += 1
                g4_no_data = e_res["verdict"] == "no_data" and e_res["gate"] != "rsi_tier"
                g5_no_data = e_res["verdict"] == "no_data" and e_res["gate"] == "rsi_tier"
                if g4_no_data:
                    sym_no_data["gate4_no_data"] += 1
                if g5_no_data:
                    sym_no_data["gate5_no_data"] += 1

                g3_pass = t_res["verdict"] == "pass"
                g4_pass = not (e_res["verdict"] == "wait_red_day" or g4_no_data)
                g5_pass = e_res["verdict"] == "pass"
                is_signal = g1_safe and g3_pass and g4_pass and g5_pass

                sym_sessions += 1
                if is_signal:
                    sym_signals += 1

                outcomes: dict[int, dict[str, Any]] = {}
                for h in horizon_tuple:
                    j = idx + h
                    if j >= n_bars:
                        sym_missing[h] += 1
                        continue
                    exit_date = sb.dates[j]
                    split = trade_split(t_iso, exit_date)
                    close_j = sb.close[j]
                    hi = max(sb.high[idx + 1 : j + 1])
                    lo = min(sb.low[idx + 1 : j + 1])
                    rec = {
                        "exit_date": exit_date,
                        "split": split,
                        "fwd_ret_pct": (close_j - entry) / entry * 100.0,
                        "fwd_ret_atr": (close_j - entry) / atr_t,
                        "mfe_pct": (hi - entry) / entry * 100.0,
                        "mae_pct": (entry - lo) / entry * 100.0,
                        "mfe_atr": (hi - entry) / atr_t,
                        "mae_atr": (entry - lo) / atr_t,
                    }
                    outcomes[h] = rec
                    if split == "purged":
                        sym_purged[h] += 1
                    elif split in ("evaluation", "holdout"):
                        sym_buckets[split][h]["all"].append(rec)
                        pooled_buckets[split][h]["all"].append(rec)
                        if is_signal:
                            sym_buckets[split][h]["signal"].append(rec)
                            pooled_buckets[split][h]["signal"].append(rec)

                observations.append({
                    "symbol": sym,
                    "date": t_iso,
                    "atr": atr_t,
                    "g1_safe": g1_safe,
                    "g3_pass": g3_pass,
                    "g4_pass": g4_pass,
                    "g5_pass": g5_pass,
                    "is_signal": is_signal,
                    "outcomes": outcomes,
                })

        pooled_sessions += sym_sessions
        pooled_signals += sym_signals
        pooled_warmup += sym_warmup
        for k in pooled_no_data:
            pooled_no_data[k] += sym_no_data[k]
        for h in horizon_tuple:
            pooled_missing[h] += sym_missing[h]
            pooled_purged[h] += sym_purged[h]

        missing_by_sym[sym] = sym_missing
        purged_by_sym[sym] = sym_purged
        warmup_by_sym[sym] = sym_warmup
        no_data_by_sym[sym] = sym_no_data
        per_symbol[sym] = _build_track3_scope_summary(
            horizons=horizon_tuple,
            buckets=sym_buckets,
            sessions=sym_sessions,
            signal_sessions=sym_signals,
            warmup_skipped=sym_warmup,
            gate_no_data_counts=sym_no_data,
            missing_horizon_counts=sym_missing,
            purged_counts=sym_purged,
            in_bars=in_bars,
        )

    pooled = _build_track3_scope_summary(
        horizons=horizon_tuple,
        buckets=pooled_buckets,
        sessions=pooled_sessions,
        signal_sessions=pooled_signals,
        warmup_skipped=pooled_warmup,
        gate_no_data_counts=pooled_no_data,
        missing_horizon_counts=pooled_missing,
        purged_counts=pooled_purged,
    )

    return Track3Result(
        horizons=horizon_tuple,
        base_symbols=base_syms,
        excursion_sign=TRACK3_EXCURSION_SIGN,
        atr_period=atr_period,
        per_symbol=per_symbol,
        pooled=pooled,
        missing_horizon_counts=missing_by_sym,
        purged_counts=purged_by_sym,
        warmup_skipped=warmup_by_sym,
        gate_no_data_counts=no_data_by_sym,
        observations=observations,
    )


def track3_summary_for_report(result: Track3Result) -> dict[str, Any]:
    """JSON-safe Track 3 summary for ``report.json`` (omits per-session observations)."""
    return {
        "horizons": list(result.horizons),
        "base_symbols": list(result.base_symbols),
        "excursion_sign": result.excursion_sign,
        "atr_period": result.atr_period,
        "eval_start": SPLIT_EVAL_START,
        "eval_end": SPLIT_EVAL_END,
        "holdout_start": SPLIT_HOLDOUT_START,
        "holdout_end": SPLIT_HOLDOUT_END,
        "pooled": copy.deepcopy(result.pooled),
        "per_symbol": copy.deepcopy(result.per_symbol),
        "warmup_skipped": dict(result.warmup_skipped),
        "gate_no_data_counts": {s: dict(v) for s, v in result.gate_no_data_counts.items()},
        "missing_horizon_counts": {
            s: {str(h): c for h, c in v.items()} for s, v in result.missing_horizon_counts.items()
        },
        "purged_counts": {
            s: {str(h): c for h, c in v.items()} for s, v in result.purged_counts.items()
        },
    }


# ---------------------------------------------------------------------------
# §4-5 Crash windows, sensitivity runs, adoption bar, and Track 2 slice (T5b)
# ---------------------------------------------------------------------------

CRASH_WINDOWS: tuple[tuple[str, str, str], ...] = (
    ("2011", "2011-05-01", "2011-10-31"),
    ("2018-Q4", "2018-10-01", "2018-12-31"),
    ("2020-Q1", "2020-02-01", "2020-04-30"),
    ("2022", "2022-01-01", "2022-12-31"),
)
ADOPTION_CRASH_WINDOWS = ("2020-Q1", "2022")
ADOPTION_MIN_EVAL_TRADES = 60
ADOPTION_MIN_EVAL_SYMBOLS = 3
ADOPTION_MIN_HOLDOUT_TRADES = 15
ADOPTION_MAX_DRAWDOWN = -0.25
VERDICT_CANDIDATE = "Backtested (estimated premiums) candidate"
VERDICT_UNVALIDATED = "Unvalidated (Income)"
VERDICT_INCONCLUSIVE = "Inconclusive"
TRACK2_START = "2022-01-01"
TRACK2_FLAG = "short history / single regime"
TRACK2_NO_SWAP = "(no swap)"


def crash_window_drawdown(
    trades: Sequence[dict[str, Any]], sessions: Sequence[str]
) -> float | None:
    """Max drawdown of the active-collateral equity curve over ``sessions`` (``None`` if empty).

    A put is open from its fill session through its exit session. Its day return is the
    change of its mark over ``strike * 100`` (the mark before the fill is 0; a session
    without a bar keeps the last mark). The day return of the book is the equal-weighted
    mean over the open puts, 0 when none. Equity and its running max start at 1.
    """
    if not sessions:
        return None
    book = [
        (
            t["fill_date"],
            t["exit_date"],
            [m["date"] for m in t["marks"]],
            [m["m"] for m in t["marks"]],
            t["strike"] * 100.0,
        )
        for t in trades
        if t["fill_date"] <= sessions[-1] and t["exit_date"] >= sessions[0]
    ]
    equity = peak = 1.0
    worst = 0.0
    for u in sessions:
        returns = []
        for fill, exit_date, dates, marks, collateral in book:
            if not fill <= u <= exit_date:
                continue
            now_i = bisect.bisect_right(dates, u)
            prev_i = bisect.bisect_left(dates, u)
            m_now = marks[now_i - 1] if now_i else 0.0
            m_prev = marks[prev_i - 1] if prev_i else 0.0
            returns.append((m_now - m_prev) / collateral)
        if returns:
            equity *= 1.0 + math.fsum(returns) / len(returns)
        peak = max(peak, equity)
        worst = min(worst, equity / peak - 1.0)
    return worst


def crash_window_stats(
    trades: Sequence[dict[str, Any]],
    *,
    data_first: str | None,
    data_last: str | None,
) -> dict[str, dict[str, Any]]:
    """Per crash window: drawdown over the sessions the data covers, plus entered-trade stats.

    ``complete`` is False when the data does not span the whole window; ``max_drawdown``
    is ``None`` (not 0) when it covers none of it.
    """
    out: dict[str, dict[str, Any]] = {}
    for name, start, end in CRASH_WINDOWS:
        all_sessions = [
            d.isoformat()
            for d in get_nyse_trading_days(date.fromisoformat(start), date.fromisoformat(end))
        ]
        sessions = [
            u for u in all_sessions
            if data_first is not None and data_last is not None and data_first <= u <= data_last
        ]
        entered = [t for t in trades if start <= t["fill_date"] <= end]
        rocs = sorted(t["return_on_collateral"] for t in entered)
        out[name] = {
            "start": start,
            "end": end,
            "sessions": len(sessions),
            "sessions_total": len(all_sessions),
            "complete": len(sessions) == len(all_sessions),
            "max_drawdown": crash_window_drawdown(trades, sessions),
            "trades": len(entered),
            "assignment_rate": (
                sum(1 for t in entered if t["assignment_loss"] > 0) / len(entered)
                if entered else None
            ),
            "worst_return_on_collateral": rocs[0] if rocs else None,
            "p5_return_on_collateral": _percentile(rocs, 5.0) if rocs else None,
        }
    return out


def crash_windows_for_report(
    result: TradeSimulationResult, *, data_first: str | None, data_last: str | None
) -> dict[str, Any]:
    return {
        run: {
            variant: crash_window_stats(trades, data_first=data_first, data_last=data_last)
            for variant, trades in by_variant.items()
        }
        for run, by_variant in result.trades.items()
    }


def adoption_verdict(
    evaluation: dict[str, Any],
    holdout: dict[str, Any],
    mechanical: dict[str, Any],
    crash: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """The 4-part Income adoption bar (plan section 5) for one variant.

    ``evaluation`` / ``holdout`` / ``mechanical`` (evaluation split of the baseline) are
    ``summarize_split_trades`` results; ``crash`` is the variant's ``crash_window_stats``.
    """
    sample = (
        evaluation["trades"] >= ADOPTION_MIN_EVAL_TRADES
        and evaluation["symbols"] >= ADOPTION_MIN_EVAL_SYMBOLS
        and holdout["trades"] >= ADOPTION_MIN_HOLDOUT_TRADES
    )
    ci = evaluation["ci95"]
    holdout_mean = holdout["mean_return_on_collateral"]
    edge = ci is not None and ci[0] > 0 and holdout_mean is not None and holdout_mean > 0

    def _beats(key: str) -> bool:
        ours, theirs = evaluation[key], mechanical[key]
        return ours is not None and (theirs is None or ours > theirs)

    beats = _beats("mean_annualized_roc") or _beats("tail_adjusted_return")
    drawdown_ok = all(
        crash[w]["complete"]
        and crash[w]["max_drawdown"] is not None
        and crash[w]["max_drawdown"] > ADOPTION_MAX_DRAWDOWN
        for w in ADOPTION_CRASH_WINDOWS
    )
    if not sample:
        verdict = VERDICT_INCONCLUSIVE
    elif edge and beats and drawdown_ok:
        verdict = VERDICT_CANDIDATE
    else:
        verdict = VERDICT_UNVALIDATED
    return {
        "verdict": verdict,
        "sample_size": sample,
        "positive_edge": edge,
        "beats_mechanical": beats,
        "crash_drawdown": drawdown_ok,
    }


def _split_trades(trades: Sequence[dict[str, Any]], split: str) -> dict[str, Any]:
    return summarize_split_trades(
        [t for t in trades if trade_split(t["fill_date"], t["expiry"]) == split]
    )


def assess_variant(
    full_trades: Sequence[dict[str, Any]],
    mechanical_trades: Sequence[dict[str, Any]],
    *,
    data_first: str | None,
    data_last: str | None,
) -> dict[str, Any]:
    """Evaluation figures of the ``full`` run and its adoption-bar verdict."""
    evaluation = _split_trades(full_trades, "evaluation")
    holdout = _split_trades(full_trades, "holdout")
    mechanical = _split_trades(mechanical_trades, "evaluation")
    crash = crash_window_stats(full_trades, data_first=data_first, data_last=data_last)
    return {
        **adoption_verdict(evaluation, holdout, mechanical, crash),
        "trades": evaluation["trades"],
        "symbols": evaluation["symbols"],
        "holdout_trades": holdout["trades"],
        "mean_return_on_collateral": evaluation["mean_return_on_collateral"],
        "ci95": evaluation["ci95"],
        "mechanical_mean_return_on_collateral": mechanical["mean_return_on_collateral"],
    }


def verdicts_for_report(
    result: TradeSimulationResult, *, data_first: str | None, data_last: str | None
) -> dict[str, Any]:
    return {
        variant: assess_variant(
            result.trades["full"][variant],
            result.trades["mechanical"][variant],
            data_first=data_first,
            data_last=data_last,
        )
        for variant in result.variants
    }


def sensitivity_settings(
    cfg: dict[str, Any],
) -> list[tuple[str, dict[str, Any], dict[str, Any], bool]]:
    """The eight one-change runs as ``(name, cfg, pricing kwargs, rerun_mechanical)``.

    A pricing change moves the mechanical baseline too, so it is re-run under the same
    change; the two config changes sit in Gates 1 and 4, which the baseline skips.
    """
    def _with(section: str, key: str, value: int) -> dict[str, Any]:
        out = copy.deepcopy(cfg)
        out[section][key] = value
        return out

    return [
        ("spread_4pct", cfg, {"spread_pct": 4.0}, True),
        ("spread_16pct", cfg, {"spread_pct": 16.0}, True),
        ("r_0", cfg, {"risk_free_rate": 0.0}, True),
        ("skew_on", cfg, {"skew_enabled": True}, True),
        ("vix_spike_pct_15", _with("market_safety", "vix_spike_pct", 15), {}, False),
        ("vix_spike_pct_25", _with("market_safety", "vix_spike_pct", 25), {}, False),
        ("pullback_lookback_42", _with("entry_timing", "pullback_lookback_sessions", 42), {}, False),
        ("pullback_lookback_126", _with("entry_timing", "pullback_lookback_sessions", 126), {}, False),
    ]


def run_sensitivity(
    cfg: dict[str, Any],
    bars_by_symbol: dict[str, ivd.SymbolBars],
    vix: ivd.VixSeries,
    macro_events: Sequence[dict[str, str]],
    baseline: TradeSimulationResult,
    *,
    start: str,
    end: str,
    symbols: Sequence[str] | None,
    macro_valid_through: str | None,
    data_first: str | None,
    data_last: str | None,
) -> dict[str, Any]:
    """Per setting (``baseline`` first) and variant: the ``assess_variant`` figures."""
    out: dict[str, Any] = {
        "baseline": verdicts_for_report(baseline, data_first=data_first, data_last=data_last)
    }
    for name, cfg_s, pricing, rerun_mechanical in sensitivity_settings(cfg):
        runs = ("full", "mechanical") if rerun_mechanical else ("full",)
        replay = replay_gates(
            cfg_s,
            bars_by_symbol,
            vix,
            macro_events,
            start=start,
            end=end,
            symbols=symbols,
            macro_valid_through=macro_valid_through,
            runs=runs,
            **pricing,
        )
        result = simulate_trades(cfg_s, replay, bars_by_symbol, vix, runs=runs, **pricing)
        mechanical = (result if rerun_mechanical else baseline).trades["mechanical"]
        out[name] = {
            variant: assess_variant(
                result.trades["full"][variant],
                mechanical[variant],
                data_first=data_first,
                data_last=data_last,
            )
            for variant in result.variants
        }
    return out


def track2_for_report(result: TradeSimulationResult) -> dict[str, Any]:
    """Track 2: ``full`` trades entered from 2022, by post-swap symbol and by ``mapped_from``."""
    variants: dict[str, Any] = {}
    for variant in result.variants:
        by_symbol: dict[str, list[dict[str, Any]]] = {}
        by_base: dict[str, list[dict[str, Any]]] = {}
        for t in result.trades["full"][variant]:
            if t["fill_date"] < TRACK2_START:
                continue
            by_symbol.setdefault(t["symbol"], []).append(t)
            by_base.setdefault(t["mapped_from"] or TRACK2_NO_SWAP, []).append(t)
        variants[variant] = {
            "by_symbol": {k: summarize_split_trades(v) for k, v in by_symbol.items()},
            "by_mapped_from": {k: summarize_split_trades(v) for k, v in by_base.items()},
        }
    return {"start": TRACK2_START, "flag": TRACK2_FLAG, "variants": variants}
