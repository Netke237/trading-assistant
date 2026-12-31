#!/usr/bin/env python3
"""options_profiles_offline_study.py -- offline, bars-only study of the 18 Options search profiles.

Phase OPTIONS-PROFILES-MEASURE (issue #712), tickets T1 (underlying-side core) and T2
(option proxy, sweeps, VIX context).

What this module does (T1):
  * loads the 18 search profiles and checks programmatically which keys differ across the
    Loose / Baseline / Restrictive tiers of one horizon + direction (tier-identity check);
  * loads daily bars from a fixture (`--bars-json`) or from a SELECT-only database reader
    (raw OHLC scaled by `adj_factor` on all four fields);
  * loads VIX / VIX9D / VIX3M closes from CSV with an as-of lookup that never returns a value
    dated after the asked date;
  * walks one global trading-calendar grid (every `stride`-th SPY trading day per horizon),
    scores every symbol on those dates with the repo's own `score_stock`, and records ATR-unit
    outcomes (forward return, excursions, first touch of target vs stop);
  * reports the gate funnel, the one-gate-dropped ablation, the per-tier table, the shortlist
    cap study (top-10 vs ranks 11-20) and the selection / held-out split.

T2 adds the Black-Scholes option proxy (IV modelled from realised vol and the VIX / SPY
ratio, so every proxy figure is `iv_modelled`), the stop-premium fraction, one-parameter
sweeps with paired / arm-mean differences, month-clustered SEs, held-out and plateau checks,
and the VIX context. T3 adds the verdict registry, the report writers and the directory CLI.

Safety: no write path exists in this file. The database reader opens the connection with
`default_transaction_read_only=on`, runs inside a read-only transaction and only issues the
two SELECT statements in `SQL_COUNTS` / `SQL_BARS`. The database URL comes from an environment
variable (or an argument) and is never printed. Repo code and config are only read. External
data (CSV, JSON) is parsed as data only.
"""
from __future__ import annotations

import argparse
import asyncio
import bisect
import csv
import datetime as dt
import hashlib
import json
import math
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

_BACKEND = Path(__file__).resolve().parents[1]
_REPO = _BACKEND.parent
if str(_BACKEND) not in sys.path:
    sys.path[:0] = [str(_BACKEND)]

from app.models.black_scholes import bs_delta, bs_price  # noqa: E402
from app.scoring import stock_scorer  # noqa: E402
from app.scoring.dte_window import dte_window  # noqa: E402
from app.scoring.stop_cost import RISK_FREE_RATE  # noqa: E402
from app.services.config_loader import (  # noqa: E402
    load_direction_conviction_min_trend,
    load_scoring_cfg,
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DEFAULT_PROFILES = _REPO / "docs" / "search-profiles" / "search-profiles-export.json"
DEFAULT_VIX_DIR = _REPO / "docs" / "superpowers" / "measurements" / "options-profiles" / "data"
CONTRACT_RULES = _BACKEND / "config" / "contract_rules.yaml"

SCORING_HORIZON = {"Intraday": "Intraday", "Swing": "Swing", "SemiAnnual": "Position"}
DEFAULT_STRIDE = {"Intraday": 5, "Swing": 21, "SemiAnnual": 63}
DIRECTIONS = ("Bullish", "Bearish")
TIERS = ("Loose", "Baseline", "Restrictive")

SCORE_WINDOW = 300          # bars handed to the scorer (the last N up to and including t)
WARMUP_BARS = 250           # first grid index and minimum history per symbol
ATR_PERIOD = 14
MAX_EXIT_GAP_DAYS = 10      # calendar days past hold_max before an exit bar is a data gap
DEFAULT_MAX_SYMBOLS = 150
DEFAULT_MIN_BARS = 1000
SELECTION_END = "2024-12-31"
HELDOUT_YEAR = "2025"
SHORTLIST_MIN_CANDIDATES = 20
SHORTLIST_MIN_DATES = 60
SHORTLIST_MIN_DATES_HELDOUT = 20   # one held-out year holds ~12-50 grid dates; 20 is the floor
FLOAT_DIGITS = 6
VIX_MAX_STALE_DAYS = 7
VIX_PCT_WINDOW = 252
VIX_PCT_MIN_OBS = 60
BENCHMARK = "SPY"

TIER_EFFECT_TEXT = "shortlist cap only (see 2.7); liquidity: judgement-only"

#: Keys that are allowed to differ across tiers of one horizon + direction.
SHORTLIST_KEY = "scanSettings.shortlistMaxCandidates"
LIQUIDITY_EXACT = ("max_bid_ask_spread_pct", "min_volume", "min_open_interest")
LIQUIDITY_PREFIX = "preferred_"
#: Keys that never describe a profile's behaviour.
VOLATILE_PROFILE_KEYS = ("id", "name", "createdAt", "updatedAt")

SQL_COUNTS = "SELECT symbol, COUNT(*) AS n FROM ohlcv_daily GROUP BY symbol"
SQL_BARS = (
    "SELECT symbol, date, open, high, low, close, volume, adj_factor "
    "FROM ohlcv_daily WHERE symbol = ANY($1::text[]) AND date >= $2 "
    "ORDER BY symbol, date"
)

LIMITS = [
    "No real bid/ask or spread: ideal mid fills on both sides; option liquidity tiers "
    "(spread, volume, open interest) are judgement-only.",
    "No IV crush and no earnings: earnings dates are not stored, so event windows are "
    "judgement-only and earnings gaps sit inside the ATR outcomes.",
    "No skew: flat-smile Black-Scholes, one IV per contract.",
    "No dividends in the Black-Scholes repricing.",
    "IV is modelled from realised vol and the VIX / SPY ratio, not real option IV: every "
    "IV-path value (IV thresholds, stop-premium fractions, delta bands, DTE bands, max_iv_abs) "
    "is at most thin.",
    "Daily bars only: a stop or target touched on a bar is assumed filled at the level and "
    "intrabar order is unknown, so both touched on one bar means stop-first.",
    "Hold is in calendar days mapped to the first trading bar on or after the exit date.",
    "Survivorship: the stored universe is the current one; names that dropped out are absent, "
    "which biases bullish results up.",
    "The score is computed without earnings or IV inputs: the event rule returns PASS 90 (live "
    "scoring can give REJECT 5 inside the window) and the vol rule CAUTION 50, so the composite "
    "is on a different scale from live scores; the renormalised score (trend / pullback / "
    "trigger only) is reported alongside and min_stock_score is capped at thin.",
    "Continuous strikes and DTE: option expiry listing granularity is ignored.",
    "Single regime sample: 2010-2026 is bull-dominant.",
    "Shortlist study uses a deterministic symbol subset unless --max-symbols 0 is given.",
    "Live IV evidence stays with #189.",
]


# ---------------------------------------------------------------------------
# Small numeric helpers
# ---------------------------------------------------------------------------

def _finite(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def percentile(sorted_vals: Sequence[float], p: float) -> Optional[float]:
    """Linear-interpolation percentile (p in 0..100) of an already sorted list."""
    n = len(sorted_vals)
    if n == 0:
        return None
    if n == 1:
        return float(sorted_vals[0])
    pos = (p / 100.0) * (n - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, n - 1)
    frac = pos - lo
    return float(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac)


def cluster_diff_se(
    a: Sequence[Tuple[float, str]], b: Sequence[Tuple[float, str]]
) -> Tuple[Optional[float], Optional[float]]:
    """Difference of arm means (mean(a) - mean(b)) and its cluster-robust standard error.

    Each arm is a list of (value, cluster). The arms are UNPAIRED: no entry is matched to
    another. With an empty `b` this is the mean of `a` and its clustered SE. The influence of
    a cluster is the sum of its deviations scaled by the arm size, so within-cluster
    correlation (several symbols on one date or month) is respected.
    """
    if not a:
        return None, None
    ma = sum(v for v, _ in a) / len(a)
    mb = (sum(v for v, _ in b) / len(b)) if b else 0.0
    diff = ma - mb if b else ma
    contrib: Dict[str, float] = {}
    for v, c in a:
        contrib[c] = contrib.get(c, 0.0) + (v - ma) / len(a)
    for v, c in b:
        contrib[c] = contrib.get(c, 0.0) - (v - mb) / len(b)
    g = len(contrib)
    if g < 2:
        return diff, None
    var = (g / (g - 1.0)) * sum(x * x for x in contrib.values())
    return diff, math.sqrt(var)


def round_floats(obj: Any, digits: int = FLOAT_DIGITS) -> Any:
    """Recursively round floats; NaN / inf become None. Used before canonical dumping."""
    if isinstance(obj, bool) or obj is None:
        return obj
    if isinstance(obj, float):
        if not math.isfinite(obj):
            return None
        r = round(obj, digits)
        return 0.0 if r == 0 else r
    if isinstance(obj, dict):
        return {str(k): round_floats(v, digits) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [round_floats(v, digits) for v in obj]
    return obj


def dumps_canonical(obj: Any) -> str:
    """Byte-stable JSON: sorted keys, rounded floats, fixed separators, trailing newline."""
    return json.dumps(round_floats(obj), sort_keys=True, indent=1, ensure_ascii=True) + "\n"


# ---------------------------------------------------------------------------
# Profiles and the tier-identity check
# ---------------------------------------------------------------------------

def load_profiles(path: Path = DEFAULT_PROFILES) -> List[dict]:
    with open(path, "r", encoding="utf-8") as fh:
        doc = json.load(fh)
    profiles = doc["state"]["profiles"]
    if not isinstance(profiles, list):
        raise ValueError("profiles export has no state.profiles list")
    return profiles


def tier_of(profile: dict) -> str:
    """Tier from the profile name `<Horizon>_<Tier>_<Direction>`."""
    parts = str(profile.get("name", "")).split("_")
    if len(parts) != 3 or parts[1] not in TIERS:
        raise ValueError(f"unexpected profile name {profile.get('name')!r}")
    return parts[1]


def _flatten(node: Any, prefix: str = "") -> Dict[str, Any]:
    """Dotted-path view of a nested dict. Empty dicts contribute no keys."""
    out: Dict[str, Any] = {}
    if isinstance(node, dict):
        for k in sorted(node):
            for path, val in _flatten(node[k], f"{prefix}.{k}" if prefix else str(k)).items():
                out[path] = val
    else:
        out[prefix] = node
    return out


def is_allowed_tier_key(key: str) -> bool:
    """True for the only keys that may differ between tiers of one horizon + direction."""
    if key == SHORTLIST_KEY:
        return True
    if key.startswith("scanOverrides."):
        name = key[len("scanOverrides."):]
        return name in LIQUIDITY_EXACT or name.startswith(LIQUIDITY_PREFIX)
    return False


_MISSING = "<missing>"


def tier_identity_check(profiles: Sequence[dict]) -> dict:
    """Report, per horizon + direction, which keys differ across the tiers.

    `unexpected` lists differing keys outside the allowed set (liquidity overrides and the
    shortlist cap); an empty list means the tiers see the same underlying.
    """
    groups: Dict[Tuple[str, str], List[dict]] = {}
    for p in profiles:
        groups.setdefault((p["horizonPreset"], p["direction"]), []).append(p)
    out: Dict[str, Any] = {}
    all_unexpected: List[str] = []
    for (horizon, direction) in sorted(groups):
        members = sorted(groups[(horizon, direction)], key=lambda q: tier_of(q))
        flat = []
        for m in members:
            body = {k: v for k, v in m.items() if k not in VOLATILE_PROFILE_KEYS}
            flat.append(_flatten(body))
        keys = sorted({k for f in flat for k in f})
        differing = []
        for k in keys:
            vals = [json.dumps(f.get(k, _MISSING), sort_keys=True) for f in flat]
            if len(set(vals)) > 1:
                differing.append(k)
        unexpected = [k for k in differing if not is_allowed_tier_key(k)]
        label = f"{horizon}|{direction}"
        out[label] = {
            "tiers": [tier_of(m) for m in members],
            "differing_keys": differing,
            "unexpected_differences": unexpected,
            "shortlist_by_tier": {
                tier_of(m): m.get("scanSettings", {}).get("shortlistMaxCandidates")
                for m in members
            },
        }
        all_unexpected += [f"{label}:{k}" for k in unexpected]
    return {"groups": out, "unexpected_differences": all_unexpected,
            "tiers_identical_on_underlying": not all_unexpected}


# ---------------------------------------------------------------------------
# Thresholds (read-only)
# ---------------------------------------------------------------------------

def load_min_stock_score(path: Path = CONTRACT_RULES) -> float:
    import yaml

    with open(path, "r", encoding="utf-8") as fh:
        doc = yaml.safe_load(fh)
    return float(doc["hard_reject"]["min_stock_score"])


def load_thresholds() -> dict:
    floors: Dict[str, Optional[float]] = {}
    for sh in ("Intraday", "Swing", "Position"):
        for d in DIRECTIONS:
            floors[f"{sh}|{d}"] = load_direction_conviction_min_trend(d, sh)
    return {"min_stock_score": load_min_stock_score(), "trend_floor": floors}


# ---------------------------------------------------------------------------
# Bars
# ---------------------------------------------------------------------------

def _iso_to_ord(s: str) -> int:
    return dt.date.fromisoformat(s).toordinal()


@dataclass
class SymbolBars:
    symbol: str
    dates: List[str]
    ords: List[int]
    open: List[float]
    high: List[float]
    low: List[float]
    close: List[float]
    volume: List[float]
    index: Dict[str, int] = field(default_factory=dict)
    dicts: List[dict] = field(default_factory=list)

    def __len__(self) -> int:
        return len(self.dates)

    def window(self, t: int, size: int = SCORE_WINDOW) -> List[dict]:
        return self.dicts[max(0, t + 1 - size): t + 1]


def make_symbol_bars(symbol: str, rows: Iterable[dict]) -> SymbolBars:
    """Build sorted, de-duplicated, adjusted bars. `adj_factor` (if present) scales O/H/L/C."""
    clean: Dict[str, Tuple[float, float, float, float, float]] = {}
    for r in rows:
        try:
            d = str(r["date"])[:10]
            dt.date.fromisoformat(d)
            f = r.get("adj_factor")
            f = 1.0 if f is None else float(f)
            o, h, l, c = (float(r[k]) * f for k in ("open", "high", "low", "close"))
            v = float(r.get("volume", 0) or 0)
        except (KeyError, TypeError, ValueError):
            continue
        if not all(_finite(x) and x > 0 for x in (o, h, l, c)) or not _finite(v) or h < l:
            continue
        clean[d] = (o, h, l, c, v)
    dates = sorted(clean)
    sb = SymbolBars(
        symbol=symbol,
        dates=dates,
        ords=[_iso_to_ord(d) for d in dates],
        open=[clean[d][0] for d in dates],
        high=[clean[d][1] for d in dates],
        low=[clean[d][2] for d in dates],
        close=[clean[d][3] for d in dates],
        volume=[clean[d][4] for d in dates],
    )
    sb.index = {d: i for i, d in enumerate(dates)}
    sb.dicts = [
        {"date": d, "open": sb.open[i], "high": sb.high[i], "low": sb.low[i],
         "close": sb.close[i], "volume": sb.volume[i]}
        for i, d in enumerate(dates)
    ]
    return sb


def select_symbols(
    candidates: Iterable[str], max_symbols: int = DEFAULT_MAX_SYMBOLS,
    exclude: Sequence[str] = (BENCHMARK,),
) -> List[str]:
    """Deterministic subset ordered by sha256(symbol); `max_symbols` 0 keeps all (sorted)."""
    pool = sorted({s for s in candidates if s not in set(exclude)})
    pool.sort(key=lambda s: (hashlib.sha256(s.encode("utf-8")).hexdigest(), s))
    if max_symbols and max_symbols > 0:
        pool = pool[:max_symbols]
    return sorted(pool)


def load_bars_json(path: Path) -> Dict[str, List[dict]]:
    """Fixture format: a list of {"symbol": s, "bars": [...]} or a {symbol: [bars]} mapping."""
    with open(path, "r", encoding="utf-8") as fh:
        doc = json.load(fh)
    if isinstance(doc, dict):
        return {str(k): list(v) for k, v in doc.items()}
    return {str(item["symbol"]): list(item["bars"]) for item in doc}


def build_universe(
    raw: Dict[str, List[dict]], max_symbols: int = DEFAULT_MAX_SYMBOLS,
    min_bars: int = DEFAULT_MIN_BARS,
) -> Tuple[Dict[str, SymbolBars], SymbolBars, dict]:
    """Return (universe, benchmark bars, meta). The benchmark only supplies the calendar."""
    if BENCHMARK not in raw:
        raise ValueError(f"{BENCHMARK} bars are required for the trading calendar")
    spy = make_symbol_bars(BENCHMARK, raw[BENCHMARK])
    built = {s: make_symbol_bars(s, rows) for s, rows in raw.items() if s != BENCHMARK}
    eligible = [s for s, sb in built.items() if len(sb) >= min_bars]
    chosen = select_symbols(eligible, max_symbols)
    meta = {"symbols_available": len(built), "symbols_eligible": len(eligible),
            "symbols_used": len(chosen), "min_bars": min_bars, "max_symbols": max_symbols}
    return {s: built[s] for s in chosen}, spy, meta


def normalise_dsn(dsn: str) -> str:
    """Strip a SQLAlchemy driver suffix (`postgresql+asyncpg://`, `postgres+psycopg2://`) so
    asyncpg accepts the URL. Never logs or prints the URL."""
    import re

    return re.sub(r"^postgres(?:ql)?\+[A-Za-z0-9_]+://", "postgresql://", dsn)


async def _read_bars_db_async(
    dsn: str, min_bars: int, max_symbols: int, min_date: str,
    connect: Optional[Callable[..., Any]] = None,
) -> Dict[str, List[dict]]:
    if connect is None:
        import asyncpg

        connect = asyncpg.connect
    conn = await connect(normalise_dsn(dsn), server_settings={"default_transaction_read_only": "on"})
    try:
        async with conn.transaction(readonly=True):
            counts = await conn.fetch(SQL_COUNTS)
            eligible = [r["symbol"] for r in counts if int(r["n"]) >= min_bars]
            symbols = select_symbols(eligible, max_symbols) + [BENCHMARK]
            rows = await conn.fetch(SQL_BARS, symbols, dt.date.fromisoformat(min_date))
    finally:
        await conn.close()
    out: Dict[str, List[dict]] = {}
    for r in rows:
        out.setdefault(r["symbol"], []).append({
            "date": r["date"].isoformat(),
            "open": float(r["open"]), "high": float(r["high"]),
            "low": float(r["low"]), "close": float(r["close"]),
            "volume": float(r["volume"]),
            "adj_factor": None if r["adj_factor"] is None else float(r["adj_factor"]),
        })
    return out


def read_bars_db(
    dsn: str, min_bars: int = DEFAULT_MIN_BARS, max_symbols: int = DEFAULT_MAX_SYMBOLS,
    min_date: str = "2009-01-01", connect: Optional[Callable[..., Any]] = None,
) -> Dict[str, List[dict]]:
    """SELECT-only reader. `dsn` is never logged. Adjustment is applied by make_symbol_bars."""
    return asyncio.run(_read_bars_db_async(dsn, min_bars, max_symbols, min_date, connect))


# ---------------------------------------------------------------------------
# VIX series
# ---------------------------------------------------------------------------

@dataclass
class IndexSeries:
    name: str
    ords: List[int]
    values: List[float]

    def asof(self, date_iso: str, max_stale_days: int = VIX_MAX_STALE_DAYS) -> Optional[float]:
        """Latest close dated on or before `date_iso`; None when absent or too stale.

        A value dated after `date_iso` is never returned.
        """
        o = _iso_to_ord(date_iso)
        i = bisect.bisect_right(self.ords, o) - 1
        if i < 0 or o - self.ords[i] > max_stale_days:
            return None
        return self.values[i]

    def pct_rank(self, date_iso: str, window: int = VIX_PCT_WINDOW,
                 min_obs: int = VIX_PCT_MIN_OBS,
                 max_stale_days: int = VIX_MAX_STALE_DAYS) -> Optional[float]:
        """Percent (0-100) of the trailing `window` closes, up to the as-of date, that are
        <= the as-of close. Values dated after `date_iso` are never read."""
        o = _iso_to_ord(date_iso)
        i = bisect.bisect_right(self.ords, o) - 1
        if i < 0 or o - self.ords[i] > max_stale_days:
            return None
        win = self.values[max(0, i - window + 1): i + 1]
        if len(win) < min_obs:
            return None
        cur = self.values[i]
        return 100.0 * sum(1 for v in win if v <= cur) / len(win)


def parse_index_csv(name: str, text: str) -> IndexSeries:
    """Parse a CBOE history CSV (DATE,OPEN,HIGH,LOW,CLOSE with MM/DD/YYYY); CLOSE is used."""
    reader = csv.DictReader(text.splitlines())
    pts: Dict[int, float] = {}
    for row in reader:
        try:
            m, d, y = str(row["DATE"]).strip().split("/")
            o = dt.date(int(y), int(m), int(d)).toordinal()
            v = float(row["CLOSE"])
        except (KeyError, TypeError, ValueError):
            continue
        if math.isfinite(v) and v > 0:
            pts[o] = v
    ords = sorted(pts)
    return IndexSeries(name, ords, [pts[o] for o in ords])


def load_vix(data_dir: Path = DEFAULT_VIX_DIR, verify: bool = True) -> Dict[str, IndexSeries]:
    if verify:
        problems = verify_manifest(data_dir)
        if problems:
            raise ValueError("VIX data manifest mismatch: " + "; ".join(problems))
    out = {}
    for name in ("VIX", "VIX9D", "VIX3M"):
        out[name] = parse_index_csv(name, (data_dir / f"{name}.csv").read_text(encoding="ascii"))
    return out


def _lf_bytes(path: Path) -> bytes:
    """File bytes with CRLF folded to LF, so a Windows checkout hashes like the manifest."""
    return path.read_bytes().replace(bytes([13, 10]), bytes([10]))


def verify_manifest(data_dir: Path = DEFAULT_VIX_DIR) -> List[str]:
    """Problems list (empty = every file matches its recorded sha256, CRLF-insensitive)."""
    problems: List[str] = []
    try:
        man = json.loads((data_dir / "MANIFEST.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"manifest unreadable: {type(exc).__name__}"]
    for fname, meta in sorted(man.get("files", {}).items()):
        p = data_dir / fname
        if not p.is_file():
            problems.append(f"{fname} missing")
        elif hashlib.sha256(_lf_bytes(p)).hexdigest() != meta.get("sha256"):
            problems.append(f"{fname} sha256 differs")
    return problems


# ---------------------------------------------------------------------------
# Calendar grid, ATR, outcomes
# ---------------------------------------------------------------------------

def build_grid(spy_dates: Sequence[str], stride: int, warmup: int = WARMUP_BARS) -> List[str]:
    """Every `stride`-th trading day of the benchmark calendar, from index `warmup`."""
    if stride < 1:
        raise ValueError("stride must be >= 1")
    return [spy_dates[i] for i in range(warmup, len(spy_dates), stride)]


def wilder_atr(high: Sequence[float], low: Sequence[float], close: Sequence[float],
               period: int = ATR_PERIOD) -> List[Optional[float]]:
    """Wilder ATR; entry i uses only bars <= i (None before index `period`)."""
    n = len(close)
    out: List[Optional[float]] = [None] * n
    if n <= period:
        return out
    tr = [0.0] * n
    for i in range(1, n):
        tr[i] = max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
    atr = sum(tr[1: period + 1]) / period
    out[period] = atr
    for i in range(period + 1, n):
        atr = (atr * (period - 1) + tr[i]) / period
        out[i] = atr
    return out


def exit_index(ords: Sequence[int], t: int, hold_max: int) -> Optional[int]:
    """First trading bar after t dated on/after entry + hold_max calendar days.

    A hold of 0 (Intraday) maps to the minimum of one trading bar (t + 1).
    """
    if hold_max <= 0:
        j = t + 1
    else:
        j = bisect.bisect_left(ords, ords[t] + hold_max, t + 1)
    return j if j < len(ords) else None


def compute_outcome(sb: SymbolBars, t: int, atr: float, direction: str, hold_max: int,
                    target_mult: float, stop_mult: float) -> Optional[dict]:
    """ATR-unit outcome of an entry at the close of bar t; None when the exit bar is missing
    or sits past a long data gap (more than MAX_EXIT_GAP_DAYS beyond hold_max)."""
    j = exit_index(sb.ords, t, hold_max)
    if j is None or not atr or atr <= 0:
        return None
    if sb.ords[j] - sb.ords[t] > max(hold_max, 0) + MAX_EXIT_GAP_DAYS:
        return None
    sign = 1.0 if direction == "Bullish" else -1.0
    entry = sb.close[t]
    fwd = sign * (sb.close[j] - entry) / atr
    hi = max(sb.high[t + 1: j + 1])
    lo = min(sb.low[t + 1: j + 1])
    if sign > 0:
        mfe, mae = (hi - entry) / atr, (entry - lo) / atr
        tgt_px, stp_px = entry + target_mult * atr, entry - stop_mult * atr
    else:
        mfe, mae = (entry - lo) / atr, (hi - entry) / atr
        tgt_px, stp_px = entry - target_mult * atr, entry + stop_mult * atr
    touch, touch_bar = "none", None
    for k in range(t + 1, j + 1):
        if sign > 0:
            stop_hit, tgt_hit = sb.low[k] <= stp_px, sb.high[k] >= tgt_px
        else:
            stop_hit, tgt_hit = sb.high[k] >= stp_px, sb.low[k] <= tgt_px
        if stop_hit:                      # both on one bar => stop first (conservative)
            touch, touch_bar = "stop", k
            break
        if tgt_hit:
            touch, touch_bar = "target", k
            break
    return {"exit_idx": j, "exit_date": sb.dates[j], "hold_bars": j - t,
            "outcomes": {"fwd_atr": fwd, "mfe_atr": mfe, "mae_atr": mae},
            "touch": touch, "touch_bar": touch_bar}


# ---------------------------------------------------------------------------
# Entries
# ---------------------------------------------------------------------------

@dataclass
class Entry:
    """One scored entry. `outcomes` is the extension point for later tickets (option proxy)."""
    symbol: str
    horizon: str
    direction: str
    date: str
    idx: int
    composite: float
    trend: float
    renorm: float
    atr: float
    exit_date: str
    hold_bars: int
    touch: str
    outcomes: Dict[str, float]
    vix: Optional[float] = None

    @property
    def month(self) -> str:
        return self.date[:7]


@dataclass
class GroupSpec:
    horizon: str
    direction: str
    scoring_horizon: str
    stride: int
    hold_min: int
    hold_max: int
    target_mult: float
    stop_mult: float
    min_score: float
    trend_floor: Optional[float]
    profiles: List[str]

    @property
    def label(self) -> str:
        return f"{self.horizon}|{self.direction}"


def build_specs(profiles: Sequence[dict], thresholds: dict,
                strides: Optional[Dict[str, int]] = None) -> List[GroupSpec]:
    """One spec per horizon + direction, taken from the Baseline tier (tiers are identical
    on everything but liquidity and the shortlist cap, see tier_identity_check)."""
    strides = {**DEFAULT_STRIDE, **(strides or {})}
    groups: Dict[Tuple[str, str], List[dict]] = {}
    for p in profiles:
        groups.setdefault((p["horizonPreset"], p["direction"]), []).append(p)
    specs = []
    for (h, d) in sorted(groups):
        members = sorted(groups[(h, d)], key=lambda q: (tier_of(q) != "Baseline", q["name"]))
        base = members[0]
        sh = SCORING_HORIZON[h]
        atr = base["scanSettings"]["confidenceGate"]["atrMult"][sh.lower()]
        specs.append(GroupSpec(
            horizon=h, direction=d, scoring_horizon=sh, stride=strides[h],
            hold_min=int(base["holdMin"]), hold_max=int(base["holdMax"]),
            target_mult=float(atr["target"]), stop_mult=float(atr["stop"]),
            min_score=float(thresholds["min_stock_score"]),
            trend_floor=thresholds["trend_floor"][f"{sh}|{d}"],
            profiles=sorted(m["name"] for m in members),
        ))
    return specs


def renorm_weights(scoring_horizon: str) -> Dict[str, float]:
    """Trend / pullback / trigger weights of the horizon, re-scaled to sum to 1."""
    w = load_scoring_cfg()["horizons"][scoring_horizon.lower()]["weights"]
    keep = {k: float(w[k]) for k in ("trend", "pullback", "trigger")}
    total = sum(keep.values())
    return {k: v / total for k, v in keep.items()}


def renormalised_score(rules: Sequence[Any], weights: Dict[str, float]) -> float:
    by = {r.name: r.score for r in rules}
    return sum(by[k] * weights[k] for k in weights)


def score_entry(sb: SymbolBars, t: int, direction: str, scoring_horizon: str,
                weights: Dict[str, float]) -> Optional[Tuple[float, float, float, bool]]:
    """(composite, trend, renormalised, trend_measured) using bars[:t+1] only."""
    card = stock_scorer.score_stock(
        sb.symbol, direction, scoring_horizon, sb.window(t), scoring_mode="options",
    )
    trend = next((r for r in card.rules if r.name == "trend"), None)
    if trend is None:
        return None
    return (float(card.score), float(trend.score),
            renormalised_score(card.rules, weights), bool(trend.measured))


def walk_entries(universe: Dict[str, SymbolBars], grid: Sequence[str], spec: GroupSpec,
                 vix: Optional[IndexSeries] = None) -> Tuple[List[Entry], dict]:
    """Evaluate every symbol on every grid date for one horizon + direction."""
    weights = renorm_weights(spec.scoring_horizon)
    counters = {"slots": 0, "no_bars": 0, "unmeasured_trend": 0, "no_outcome": 0,
                "one_bar_holds": 0}
    entries: List[Entry] = []
    for sym in sorted(universe):
        sb = universe[sym]
        atr_series = wilder_atr(sb.high, sb.low, sb.close)
        for date in grid:
            counters["slots"] += 1
            t = sb.index.get(date)
            if t is None or t < WARMUP_BARS or atr_series[t] is None:
                counters["no_bars"] += 1
                continue
            scored = score_entry(sb, t, spec.direction, spec.scoring_horizon, weights)
            if scored is None or not scored[3]:
                counters["unmeasured_trend"] += 1
                continue
            out = compute_outcome(sb, t, atr_series[t], spec.direction, spec.hold_max,
                                  spec.target_mult, spec.stop_mult)
            if out is None:
                counters["no_outcome"] += 1
                continue
            if out["hold_bars"] == 1:
                counters["one_bar_holds"] += 1
            entries.append(Entry(
                symbol=sym, horizon=spec.horizon, direction=spec.direction, date=date, idx=t,
                composite=scored[0], trend=scored[1], renorm=scored[2], atr=atr_series[t],
                exit_date=out["exit_date"], hold_bars=out["hold_bars"], touch=out["touch"],
                outcomes=out["outcomes"], vix=None if vix is None else vix.asof(date),
            ))
    return entries, counters


# ---------------------------------------------------------------------------
# Stats, gates, partitions
# ---------------------------------------------------------------------------

def outcome_stats(entries: Sequence[Entry], metric: str = "fwd_atr") -> dict:
    vals = [(e.outcomes[metric], e.month) for e in entries if metric in e.outcomes]
    n = len(vals)
    if n == 0:
        return {"n": 0, "mean": None, "median": None, "hit_rate": None, "p10": None,
                "se_month": None, "target_first_rate": None, "stop_first_rate": None}
    xs = sorted(v for v, _ in vals)
    mean, se = cluster_diff_se(vals, [])
    return {
        "n": n, "mean": mean, "median": percentile(xs, 50),
        "hit_rate": sum(1 for v in xs if v > 0) / n, "p10": percentile(xs, 10),
        "se_month": se,
        "target_first_rate": sum(1 for e in entries if e.touch == "target") / len(entries),
        "stop_first_rate": sum(1 for e in entries if e.touch == "stop") / len(entries),
    }


def _score_of(e: Entry, score_key: str) -> float:
    return e.composite if score_key == "composite" else e.renorm


def gate_flags(e: Entry, spec: GroupSpec, score_key: str) -> Tuple[bool, bool]:
    """(score gate, trend gate). The data gate is implied by the entry existing."""
    g_score = _score_of(e, score_key) >= spec.min_score
    g_trend = spec.trend_floor is None or e.trend >= spec.trend_floor
    return g_score, g_trend


def funnel_and_ablation(entries: Sequence[Entry], spec: GroupSpec, score_key: str) -> dict:
    flags = [(e, *gate_flags(e, spec, score_key)) for e in entries]
    cand = [e for e, a, b in flags if a and b]
    arms = {
        "all_gates": cand,
        "no_score_gate": [e for e, a, b in flags if b],
        "no_trend_gate": [e for e, a, b in flags if a],
        "no_gates": list(entries),
    }
    return {
        "funnel": {
            "bars_ok": len(entries),
            "pass_score": sum(1 for _, a, _b in flags if a),
            "pass_trend": sum(1 for _, _a, b in flags if b),
            "candidates": len(cand),
        },
        "ablation": {k: {"candidates": len(v), "stats": outcome_stats(v)}
                     for k, v in arms.items()},
    }


def partition_of(e: Entry, selection_end: str = SELECTION_END,
                 heldout_year: str = HELDOUT_YEAR) -> str:
    """selection: outcome exit <= selection_end; heldout: entry in the held-out year;
    purged: entered in selection time but exits after selection_end; else other."""
    if e.exit_date <= selection_end:
        return "selection"
    if e.date[:4] == heldout_year:
        return "heldout"
    if e.date <= selection_end:
        return "purged"
    return "other"


def split_selection_heldout(entries: Sequence[Entry], selection_end: str = SELECTION_END,
                            heldout_year: str = HELDOUT_YEAR) -> dict:
    parts: Dict[str, List[Entry]] = {"selection": [], "heldout": [], "purged": [], "other": []}
    for e in entries:
        parts[partition_of(e, selection_end, heldout_year)].append(e)
    return parts


# ---------------------------------------------------------------------------
# Shortlist study (section 2.7)
# ---------------------------------------------------------------------------

def shortlist_study(entries: Sequence[Entry], spec: GroupSpec, metric: str = "fwd_atr") -> dict:
    """Top-10 vs ranks 11-20 (and vs top-20) per grid date, ranked on the renormalised score.

    Arms hold different entries: UNPAIRED difference of arm means, date-clustered SE.
    Dates with fewer than SHORTLIST_MIN_CANDIDATES gate-passing candidates are not used.
    """
    by_date: Dict[str, List[Entry]] = {}
    for e in entries:
        g_score, g_trend = gate_flags(e, spec, "renormalised")
        if g_score and g_trend:
            by_date.setdefault(e.date, []).append(e)
    arms: Dict[str, List[Tuple[Entry, str]]] = {"top10": [], "rank11_20": [], "top20": []}
    usable = []
    for date in sorted(by_date):
        ranked = sorted(by_date[date], key=lambda e: (-e.renorm, -e.composite, e.symbol))
        if len(ranked) < SHORTLIST_MIN_CANDIDATES:
            continue
        usable.append(date)
        for i, e in enumerate(ranked[:SHORTLIST_MIN_CANDIDATES]):
            arms["top20"].append((e, date))
            arms["top10" if i < 10 else "rank11_20"].append((e, date))
    result: Dict[str, Any] = {
        "metric": metric, "ranking_score": "renormalised",
        "candidate_dates": len(by_date), "dates_ge_20": len(usable),
        "note": "live scan ranks on the composite score; the live top-10 can differ",
    }
    for part in ("selection", "heldout"):
        sel = {k: [(e.outcomes[metric], d) for e, d in v
                   if partition_of(e) == part and metric in e.outcomes]
               for k, v in arms.items()}
        dates = sorted({d for k in sel for _, d in sel[k]})
        comp: Dict[str, Any] = {}
        for name, a, b in (("top10_vs_rank11_20", "top10", "rank11_20"),
                           ("top10_vs_top20", "top10", "top20")):
            diff, se = cluster_diff_se(sel[a], sel[b])
            comp[name] = {"n_a": len(sel[a]), "n_b": len(sel[b]), "diff_of_means": diff,
                          "se_date_clustered": se}
        min_dates = SHORTLIST_MIN_DATES if part == "selection" else SHORTLIST_MIN_DATES_HELDOUT
        thin = len(dates) < min_dates
        result[part] = {
            "dates_with_arms": len(dates), "comparisons": comp, "thin": thin,
            "thin_reason": (f"fewer than {min_dates} dates with >= "
                            f"{SHORTLIST_MIN_CANDIDATES} candidates; consider --max-symbols 0")
            if thin else None,
        }
    return result


# ---------------------------------------------------------------------------
# Option proxy (plan 2.3): Black-Scholes repricing of a long call / put per entry
# ---------------------------------------------------------------------------

MIN_PREMIUM = 0.05
CURRENT_TARGET_DELTA = 0.50     # midpoint of the preferred 0.30-0.70 delta band (assumption)
DELTA_BAND = (0.30, 0.70)
IV_FLOOR, IV_CAP = 0.10, 2.0
K_FLOOR, K_CAP = 0.8, 2.0
EXIT_IV_RATIO_FLOOR, EXIT_IV_RATIO_CAP = 0.5, 2.0
RV_WINDOW = 20
FIXED_K_GRID = (1.0, 1.2, 1.4)
SELECTION_Z = 2.0               # base selection bar, in cluster SEs
MIN_HELDOUT_N = 60

GRID_TARGET_DELTA = [0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80]
GRID_DTE = {"Intraday": [23, 30, 45, 58], "Swing": [36, 45, 60, 71]}
GRID_DTE_MULTIPLIER = [1.5, 2.0, 3.0]
GRID_TREND_FLOOR = [0, 20, 30, 40, 50, 60]
GRID_SCORE_FLOOR = [35, 45, 55, 65]
GRID_ATR_STOP = [1.0, 1.5, 2.0]
GRID_ATR_TARGET = [2.0, 2.5, 3.0, 4.0]
DTE_MULTIPLIER_CURRENT = 2.0

VERDICT_NONE = "no evidence to change"
VERDICT_PEAK = "peak, no recommendation"
VERDICT_CANDIDATE = "candidate change, held-out confirmed"
VERDICT_CAPPED = "capped: modelled-IV evidence, no recommendation"


def _clip(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def solve_strike(S: float, T: float, sigma: float, target_abs_delta: float, is_call: bool,
                 r: float = RISK_FREE_RATE) -> float:
    """Strike whose |Black-Scholes delta| equals `target_abs_delta` (bisection on the strike).

    |call delta| falls and |put delta| rises as the strike rises; put delta is negative, so
    the absolute value is solved.
    """
    lo, hi = S * 0.05, S * 20.0
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        too_high = abs(bs_delta(S, mid, T, r, sigma, is_call)) > target_abs_delta
        # call: delta too high -> raise the strike; put: delta too high -> lower the strike
        if is_call == too_high:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-10 * S:
            break
    return 0.5 * (lo + hi)


def realised_vol(closes: Sequence[float], i: int, window: int = RV_WINDOW) -> Optional[float]:
    """Annualised sample std of the last `window` log returns ending at index i (sqrt(252))."""
    if i < window or i >= len(closes):
        return None
    rets = [math.log(closes[j] / closes[j - 1]) for j in range(i - window + 1, i + 1)]
    m = sum(rets) / window
    var = sum((x - m) ** 2 for x in rets) / (window - 1)
    return math.sqrt(var) * math.sqrt(252.0)


def vix_scale_k(vix_points: float, rv_spy: float) -> Optional[float]:
    """k_t = clip((VIX/100) / rv_SPY, 0.8, 2.0): the market implied / realised ratio."""
    if not rv_spy or rv_spy <= 0 or not _finite(vix_points):
        return None
    return _clip((vix_points / 100.0) / rv_spy, K_FLOOR, K_CAP)


def model_iv(rv_stock: float, k: float) -> float:
    return _clip(rv_stock * k, IV_FLOOR, IV_CAP)


def exit_iv(iv_entry: float, vix_exit: float, vix_entry: float) -> float:
    """Entry IV moved with the market: x clip(VIX_exit / VIX_entry, 0.5, 2.0)."""
    return iv_entry * _clip(vix_exit / vix_entry, EXIT_IV_RATIO_FLOOR, EXIT_IV_RATIO_CAP)


def default_dte(spec: "GroupSpec", multiplier: float = DTE_MULTIPLIER_CURRENT) -> int:
    return int(dte_window(spec.hold_min, spec.hold_max, multiplier)[0])


def stop_premium_thresholds(cfg: Optional[dict] = None) -> Dict[str, float]:
    cfg = cfg if cfg is not None else load_scoring_cfg()
    return {sh: float(cfg["horizons"][sh.lower()]["stop_premium"]["pass_max_fraction"])
            for sh in ("Intraday", "Swing", "Position")}


def load_max_iv_abs(path: Path = CONTRACT_RULES) -> float:
    import yaml

    with open(path, "r", encoding="utf-8") as fh:
        doc = yaml.safe_load(fh)
    return float(doc["hard_reject"]["max_iv_abs"])


@dataclass(frozen=True)
class ProxyParams:
    """One point of the proxy parameter space; None = the profile's current value."""
    target_delta: float = CURRENT_TARGET_DELTA
    dte: Optional[int] = None
    k_fixed: Optional[float] = None
    target_mult: Optional[float] = None
    stop_mult: Optional[float] = None


class ProxyContext:
    """Bars, benchmark and index series the proxy needs; caches strike solves."""

    def __init__(self, universe: Dict[str, SymbolBars], spy: SymbolBars,
                 vix: Optional[Dict[str, IndexSeries]]):
        self.universe = universe
        self.spy = spy
        self.vix = vix
        self._strikes: Dict[Tuple[float, float, float, float, bool], float] = {}

    def strike(self, S: float, T: float, iv: float, delta: float, is_call: bool) -> float:
        key = (S, T, iv, delta, is_call)
        if key not in self._strikes:
            self._strikes[key] = solve_strike(S, T, iv, delta, is_call)
        return self._strikes[key]


def _term_ratios(vix: Dict[str, IndexSeries], date: str) -> Tuple[Optional[float], Optional[float]]:
    v = vix["VIX"].asof(date)
    v9 = vix["VIX9D"].asof(date) if "VIX9D" in vix else None
    v3 = vix["VIX3M"].asof(date) if "VIX3M" in vix else None
    r9 = (v9 / v) if (v and v9) else None
    r3 = (v / v3) if (v and v3) else None
    return r9, r3


def price_entry(e: Entry, spec: GroupSpec, ctx: ProxyContext, params: ProxyParams) -> dict:
    """Price one entry's long option, exit it, and return the proxy fields.

    Entry-side inputs use data dated on or before the entry date only. The exit is the earlier
    of the hold-end bar and the first touch of target / stop (stop first on a tie), the exit
    spot being the level touched. Returns {"skipped": reason} when it cannot be priced.
    """
    sb = ctx.universe[e.symbol]
    t = e.idx
    S = sb.close[t]
    rv = realised_vol(sb.close, t)
    vix = ctx.vix
    vix_entry = vix["VIX"].asof(e.date) if vix else None
    if rv is None:
        return {"skipped": "no_data"}
    if params.k_fixed is None:
        spy_i = ctx.spy.index.get(e.date)
        rv_spy = realised_vol(ctx.spy.close, spy_i) if spy_i is not None else None
        k = vix_scale_k(vix_entry, rv_spy) if (vix_entry is not None and rv_spy) else None
        if k is None:
            return {"skipped": "no_data"}
    else:
        k = float(params.k_fixed)
    iv = model_iv(rv, k)
    is_call = e.direction == "Bullish"
    dte = int(params.dte) if params.dte is not None else default_dte(spec)
    T0 = dte / 365.0
    K = ctx.strike(S, T0, iv, params.target_delta, is_call)
    premium = bs_price(S, K, T0, RISK_FREE_RATE, iv, is_call)
    if premium < MIN_PREMIUM:
        return {"skipped": "low_premium"}
    tmult = spec.target_mult if params.target_mult is None else params.target_mult
    smult = spec.stop_mult if params.stop_mult is None else params.stop_mult
    out = compute_outcome(sb, t, e.atr, e.direction, spec.hold_max, tmult, smult)
    if out is None:
        return {"skipped": "no_data"}
    sign = 1.0 if e.direction == "Bullish" else -1.0
    tgt_px = S + sign * tmult * e.atr
    stp_px = S - sign * smult * e.atr
    if out["touch"] == "stop":
        exit_bar, exit_spot, reason = out["touch_bar"], stp_px, "stop"
    elif out["touch"] == "target":
        exit_bar, exit_spot, reason = out["touch_bar"], tgt_px, "target"
    else:
        exit_bar, exit_spot, reason = out["exit_idx"], sb.close[out["exit_idx"]], "hold"
    days_held = sb.ords[exit_bar] - sb.ords[t]
    rem_T = (dte - days_held) / 365.0
    if rem_T <= 0:
        return {"skipped": "no_data"}
    exit_date = sb.dates[exit_bar]
    vix_exit = vix["VIX"].asof(exit_date) if vix else None
    iv_x = iv if (vix_exit is None or not vix_entry) else exit_iv(iv, vix_exit, vix_entry)
    exit_premium = bs_price(exit_spot, K, rem_T, RISK_FREE_RATE, iv_x, is_call)
    at_stop = bs_price(stp_px, K, T0, RISK_FREE_RATE, iv, is_call)   # same T, IV unchanged
    frac = _clip((premium - at_stop) / premium, 0.0, 1.0)
    r9, r3 = _term_ratios(vix, e.date) if vix else (None, None)
    return {
        "opt_ret": exit_premium / premium - 1.0, "premium": premium, "strike": K,
        "exit_premium": exit_premium, "exit_reason": reason, "exit_date": exit_date,
        "days_held": days_held, "rem_T": rem_T, "dte": dte, "entry_iv": iv, "exit_iv": iv_x,
        "rv": rv, "k": k, "vix_entry": vix_entry,
        "vix_pct252": vix["VIX"].pct_rank(e.date) if vix else None,
        "vix9d_ratio": r9, "vix3m_ratio": r3, "stop_premium_fraction": frac,
    }


PROXY_OUTCOME_KEYS = ("opt_ret", "premium", "entry_iv", "rv", "k", "vix_pct252",
                      "vix9d_ratio", "vix3m_ratio", "stop_premium_fraction")


def attach_proxy(entries: Sequence[Entry], spec: GroupSpec, ctx: ProxyContext,
                 params: Optional[ProxyParams] = None) -> dict:
    """Fill Entry.outcomes with the proxy fields at the profile's current parameters."""
    params = params or ProxyParams()
    counters = {"priced": 0, "skipped_low_premium": 0, "skipped_no_data": 0}
    for e in entries:
        res = price_entry(e, spec, ctx, params)
        if "skipped" in res:
            counters[f"skipped_{res['skipped']}"] += 1
            continue
        counters["priced"] += 1
        for key in PROXY_OUTCOME_KEYS:
            if res.get(key) is not None:
                e.outcomes[key] = float(res[key])
    return counters


# ---------------------------------------------------------------------------
# Sweep statistics (plan 2.3: paired / arm-mean differences, held-out, plateau)
# ---------------------------------------------------------------------------

def bonferroni_z(k: int, base_z: float = SELECTION_Z) -> float:
    """Selection bar for the best of k comparisons; equals `base_z` at k = 1."""
    from statistics import NormalDist

    nd = NormalDist()
    alpha = 2.0 * (1.0 - nd.cdf(base_z))
    return nd.inv_cdf(1.0 - alpha / (2.0 * max(1, int(k))))


def entry_id(e: Entry) -> Tuple[str, str]:
    return (e.symbol, e.date)


def entry_meta(entries: Sequence[Entry]) -> Dict[Any, Tuple[str, str]]:
    """id -> (cluster month, outcome-purged partition)."""
    return {entry_id(e): (e.month, partition_of(e)) for e in entries}


def _label(v: Any) -> str:
    if isinstance(v, tuple):
        return "/".join(_label(x) for x in v)
    if isinstance(v, float):
        return format(v, "g")
    return str(v)


def _compare(vx: Dict[Any, float], vc: Dict[Any, float], meta: Dict[Any, Tuple[str, str]],
             part: str, paired: bool) -> dict:
    if paired:
        ids = [i for i in sorted(set(vx) & set(vc)) if i in meta and meta[i][1] == part]
        diff, se = cluster_diff_se([(vx[i] - vc[i], meta[i][0]) for i in ids], [])
        return {"n": len(ids), "diff": diff, "se": se}
    a = [(vx[i], meta[i][0]) for i in sorted(vx) if i in meta and meta[i][1] == part]
    b = [(vc[i], meta[i][0]) for i in sorted(vc) if i in meta and meta[i][1] == part]
    diff, se = cluster_diff_se(a, b) if (a and b) else (None, None)
    return {"n": len(a), "n_current": len(b), "diff": diff, "se": se}


def _line_neighbours(points: Sequence[Any]) -> Dict[Any, List[Any]]:
    out = {}
    for i, p in enumerate(points):
        out[p] = [points[j] for j in (i - 1, i + 1) if 0 <= j < len(points)]
    return out


def _count_part(vals: Dict[Any, float], meta: Dict[Any, Tuple[str, str]], part: str) -> int:
    return sum(1 for i in vals if i in meta and meta[i][1] == part)


def analyse_sweep(name: str, paired: bool, points: Sequence[Any], current: Any,
                  point_values: Dict[Any, Dict[Any, float]],
                  meta: Dict[Any, Tuple[str, str]],
                  neighbours: Optional[Dict[Any, List[Any]]] = None,
                  coords: Optional[Dict[Any, Tuple[int, ...]]] = None,
                  iv_modelled: bool = True, verdict_cap: Optional[str] = None,
                  min_heldout: int = MIN_HELDOUT_N) -> dict:
    """One-parameter sweep: every point against the current value, selection then held-out.

    `paired` = same entries at every point (paired difference per entry); otherwise the arms
    hold different entries (difference of arm means). SE is clustered by entry month.
    Recommendation needs (i) selection diff >= z_k cluster-SEs (Bonferroni-style for k
    comparisons), (ii) held-out diff > 0 with 1-SE lower bound >= 0 and n >= min_heldout,
    (iii) plateau: the neighbour(s) on the OUTER side of the winner (farther from the current
    value; Manhattan distance on `coords`, default the position in `points`) share the
    winner's sign and sit within 1 SE of its difference. The current-value side is the
    baseline and exempt. A winner with no outer neighbour (grid edge) is a peak/edge.
    """
    pts = list(points)
    nb = neighbours if neighbours is not None else _line_neighbours(pts)
    xy = coords if coords is not None else {p: (i,) for i, p in enumerate(pts)}
    cur_vals = point_values.get(current, {})
    others = [p for p in pts if p != current]
    k = len(others)
    z_k = bonferroni_z(k)
    rows: Dict[str, dict] = {}
    for p in pts:
        if p == current:
            rows[_label(p)] = {
                "selection": {"n": _count_part(cur_vals, meta, "selection"), "diff": 0.0,
                              "se": None},
                "heldout": {"n": _count_part(cur_vals, meta, "heldout"), "diff": 0.0, "se": None},
                "is_current": True}
            continue
        vx = point_values.get(p, {})
        rows[_label(p)] = {"selection": _compare(vx, cur_vals, meta, "selection", paired),
                           "heldout": _compare(vx, cur_vals, meta, "heldout", paired),
                           "is_current": False}
    no_effect = False
    if paired:
        diffs = [abs(point_values.get(p, {})[i] - cur_vals[i])
                 for p in others for i in cur_vals if i in point_values.get(p, {})]
        no_effect = bool(others and diffs and max(diffs) < 1e-12)

    def sel(p: Any) -> dict:
        return rows[_label(p)]["selection"]

    cand = [p for p in others if sel(p)["diff"] is not None and sel(p)["diff"] > 0]
    winner = max(cand, key=lambda p: (sel(p)["diff"], -pts.index(p))) if cand else None
    result: Dict[str, Any] = {
        "name": name, "paired": paired, "iv_modelled": iv_modelled, "no_effect": no_effect,
        "current": _label(current), "points": rows, "k_comparisons": k, "z_threshold": z_k,
        "winner": None if winner is None else _label(winner), "plateau": None,
        "verdict": VERDICT_NONE, "recommendation": None, "reasons": [],
        "verdict_cap": verdict_cap,
    }
    if no_effect:
        result["reasons"].append("no-effect sweep: every point reprices identically")
        return result
    if winner is None:
        result["reasons"].append("no point beats the current value on the selection set")
        return result
    s, h = sel(winner), rows[_label(winner)]["heldout"]
    ok_sel = s["se"] is not None and s["diff"] >= z_k * s["se"]
    n_held = min(h["n"], h.get("n_current", h["n"]))
    ok_held = (h["diff"] is not None and h["diff"] > 0 and h["se"] is not None
               and h["diff"] - h["se"] >= 0 and n_held >= min_heldout)
    if not ok_sel:
        result["reasons"].append(f"selection diff below {z_k:.2f} SE")
    if not ok_held:
        result["reasons"].append("held-out diff not > 0 with 1-SE lower bound >= 0 and n >= "
                                 f"{min_heldout}")
    plateau_ok, detail = False, []

    def dist(q: Any) -> int:
        return sum(abs(a - b) for a, b in zip(xy[q], xy[current]))

    outer = [q for q in nb.get(winner, []) if q in xy and dist(q) > dist(winner)]
    edge = not outer
    if outer and s["se"] is not None:
        plateau_ok = True
        for q in outer:
            dq = sel(q)["diff"]
            good = dq is not None and dq > 0 and abs(dq - s["diff"]) <= s["se"]
            detail.append({"point": _label(q), "diff": dq, "ok": bool(good)})
            plateau_ok = plateau_ok and bool(good)
    result["plateau"] = {"ok": plateau_ok, "edge": edge, "rule": "outer neighbours",
                         "neighbours": detail}
    if ok_sel and ok_held:
        if plateau_ok and (iv_modelled or verdict_cap):
            result["verdict"] = VERDICT_CAPPED
            result["reasons"].append("modelled-IV or capped evidence: numbers kept, no "
                                     "recommendation")
        elif plateau_ok:
            result["verdict"] = VERDICT_CANDIDATE
            result["recommendation"] = {"value": _label(winner)}
        else:
            result["verdict"] = VERDICT_PEAK
            result["reasons"].append("plateau rule failed")
    return result


# ---------------------------------------------------------------------------
# Sweep drivers
# ---------------------------------------------------------------------------

def sweep_grids(spec: GroupSpec) -> Dict[str, dict]:
    """Grid and current value of every one-at-a-time sweep for one horizon + direction."""
    out: Dict[str, dict] = {
        "target_delta": {"grid": list(GRID_TARGET_DELTA), "current": CURRENT_TARGET_DELTA},
    }
    if spec.horizon == "SemiAnnual":
        out["dte_multiplier"] = {"grid": list(GRID_DTE_MULTIPLIER),
                                 "current": DTE_MULTIPLIER_CURRENT}
    else:
        out["dte"] = {"grid": list(GRID_DTE[spec.horizon]), "current": default_dte(spec)}
    out["trend_floor"] = {"grid": list(GRID_TREND_FLOOR),
                          "current": 0 if spec.trend_floor is None else spec.trend_floor}
    out["score_floor"] = {"grid": list(GRID_SCORE_FLOOR), "current": spec.min_score}
    out["atr"] = {"grid": [(s, t) for s in GRID_ATR_STOP for t in GRID_ATR_TARGET],
                  "current": (spec.stop_mult, spec.target_mult)}
    return out


def _grid_coords(points: Sequence[Tuple[float, float]]) -> Dict[Any, Tuple[int, int]]:
    stops = sorted({p[0] for p in points})
    tgts = sorted({p[1] for p in points})
    return {(s, t): (stops.index(s), tgts.index(t)) for (s, t) in points}


def _grid_neighbours(points: Sequence[Tuple[float, float]]) -> Dict[Any, List[Any]]:
    stops = sorted({p[0] for p in points})
    tgts = sorted({p[1] for p in points})
    have = set(points)
    out = {}
    for (s, t) in points:
        si, ti = stops.index(s), tgts.index(t)
        cand = [(stops[si + d], t) for d in (-1, 1) if 0 <= si + d < len(stops)]
        cand += [(s, tgts[ti + d]) for d in (-1, 1) if 0 <= ti + d < len(tgts)]
        out[(s, t)] = [c for c in cand if c in have]
    return out


def paired_sweep(name: str, entries: Sequence[Entry], spec: GroupSpec, ctx: ProxyContext,
                 points: Sequence[Tuple[Any, ProxyParams]], current: Any,
                 neighbours: Optional[Dict[Any, List[Any]]] = None,
                 coords: Optional[Dict[Any, Tuple[int, ...]]] = None) -> dict:
    """Same entries at every point; the metric is the option-proxy return."""
    values: Dict[Any, Dict[Any, float]] = {}
    for value, params in points:
        vals = {}
        for e in entries:
            res = price_entry(e, spec, ctx, params)
            if "skipped" not in res:
                vals[entry_id(e)] = res["opt_ret"]
        values[value] = vals
    res = analyse_sweep(name, True, [v for v, _ in points], current, values,
                        entry_meta(entries), neighbours, coords)
    res["selection_score"] = "renormalised"
    res["metric"] = "opt_ret"
    res["n_candidates"] = len(entries)
    return res


def gate_sweep(name: str, entries: Sequence[Entry], grid: Sequence[Any], current: Any,
               arm: Callable[[Entry, Any], bool], selection_score: str,
               verdict_cap: Optional[str] = None, metric: str = "opt_ret") -> dict:
    """Gate-floor sweep: arms hold different entries -> difference of arm means.

    `metric` "opt_ret" passes through the modelled IV (iv_modelled True); "fwd_atr" is the
    underlying-only ATR-unit forward return (iv_modelled False)."""
    priced = [e for e in entries if metric in e.outcomes]
    values = {x: {entry_id(e): e.outcomes[metric] for e in priced if arm(e, x)} for x in grid}
    res = analyse_sweep(name, False, list(grid), current, values, entry_meta(priced),
                        verdict_cap=verdict_cap, iv_modelled=(metric == "opt_ret"))
    res["selection_score"] = selection_score
    res["metric"] = metric
    return res


def run_sweeps(entries: Sequence[Entry], spec: GroupSpec, ctx: ProxyContext) -> Dict[str, dict]:
    """All one-at-a-time sweeps. `entries` must already carry the proxy outcomes."""
    grids = sweep_grids(spec)
    cands = [e for e in entries if "opt_ret" in e.outcomes
             and all(gate_flags(e, spec, "renormalised"))]
    sweeps: Dict[str, dict] = {}

    d_pts = [(d, ProxyParams(target_delta=d)) for d in grids["target_delta"]["grid"]]
    sweeps["target_delta"] = paired_sweep("target_delta", cands, spec, ctx, d_pts,
                                          grids["target_delta"]["current"])
    rows = sweeps["target_delta"]["points"]
    sweeps["target_delta"]["band_edges"] = {
        _label(b): rows[_label(b)] for b in DELTA_BAND if _label(b) in rows}
    sweeps["target_delta"]["band_note"] = ("preferred band 0.30-0.70; diffs are vs the "
                                           f"current target {CURRENT_TARGET_DELTA}")

    if "dte" in grids:
        pts = [(d, ProxyParams(dte=d)) for d in grids["dte"]["grid"]]
        sweeps["dte"] = paired_sweep("dte", cands, spec, ctx, pts, grids["dte"]["current"])
    else:
        pts = [(m, ProxyParams(dte=default_dte(spec, m)))
               for m in grids["dte_multiplier"]["grid"]]
        sweeps["dte_multiplier"] = paired_sweep("dte_multiplier", cands, spec, ctx, pts,
                                                grids["dte_multiplier"]["current"])

    atr_pts = [((s, t), ProxyParams(stop_mult=s, target_mult=t))
               for (s, t) in grids["atr"]["grid"]]
    sweeps["atr"] = paired_sweep("atr", cands, spec, ctx, atr_pts, grids["atr"]["current"],
                                 neighbours=_grid_neighbours(grids["atr"]["grid"]),
                                 coords=_grid_coords(grids["atr"]["grid"]))
    sweeps["atr"]["axes"] = "(stop, target) in ATR multiples"

    score_ok = [e for e in entries if gate_flags(e, spec, "renormalised")[0]]
    sweeps["trend_floor"] = gate_sweep(
        "trend_floor", score_ok, grids["trend_floor"]["grid"], grids["trend_floor"]["current"],
        lambda e, f: e.trend >= f, "renormalised")
    sweeps["trend_floor_underlying"] = gate_sweep(
        "trend_floor_underlying", score_ok, grids["trend_floor"]["grid"],
        grids["trend_floor"]["current"], lambda e, f: e.trend >= f, "renormalised",
        metric="fwd_atr")
    trend_ok = [e for e in entries if gate_flags(e, spec, "renormalised")[1]]
    for key, label in (("composite", "score_floor_composite"),
                       ("renormalised", "score_floor_renormalised")):
        sweeps[label] = gate_sweep(
            label, trend_ok, grids["score_floor"]["grid"], grids["score_floor"]["current"],
            lambda e, f, key=key: _score_of(e, key) >= f, key, verdict_cap="thin")
    return sweeps


# ---------------------------------------------------------------------------
# Stop-premium report, fixed-k sensitivity, VIX context (plan 2.3 / 2.4)
# ---------------------------------------------------------------------------

def stop_premium_report(entries: Sequence[Entry], spec: GroupSpec,
                        thresholds: Optional[Dict[str, float]] = None) -> dict:
    thr = thresholds or stop_premium_thresholds()
    own = thr[spec.scoring_horizon]
    have = [e for e in entries if "stop_premium_fraction" in e.outcomes]
    fr = sorted(e.outcomes["stop_premium_fraction"] for e in have)
    n = len(fr)
    passing = [e for e in have if e.outcomes["stop_premium_fraction"] < own]
    caution = [e for e in have if e.outcomes["stop_premium_fraction"] >= own]
    return {
        "iv_modelled": True, "threshold": own,
        "distribution": {"n": n, "mean": (sum(fr) / n) if n else None,
                         **{f"p{p}": percentile(fr, p) for p in (10, 25, 50, 75, 90)}},
        "share_passing": {_label(v): ((sum(1 for x in fr if x < v) / n) if n else None)
                          for v in sorted(thr.values())},
        "pass": {"opt_ret": outcome_stats(passing, "opt_ret")},
        "caution": {"opt_ret": outcome_stats(caution, "opt_ret")},
    }


def _value_stats(pairs: Sequence[Tuple[float, str]]) -> dict:
    n = len(pairs)
    if not n:
        return {"n": 0, "mean": None, "se_month": None}
    mean, se = cluster_diff_se(list(pairs), [])
    return {"n": n, "mean": mean, "se_month": se}


def fixed_k_sensitivity(cands: Sequence[Entry], spec: GroupSpec, ctx: ProxyContext) -> dict:
    """Option-proxy return of the candidates under a fixed implied/realised ratio k."""
    out: Dict[str, dict] = {}
    arms: List[Tuple[str, Optional[float]]] = [("vix_scaled", None)] + [
        (f"k={k}", k) for k in FIXED_K_GRID]
    for label, k in arms:
        by_part: Dict[str, List[Tuple[float, str]]] = {"selection": [], "heldout": []}
        skipped = 0
        for e in cands:
            res = price_entry(e, spec, ctx, ProxyParams(k_fixed=k))
            if "skipped" in res:
                skipped += 1
                continue
            part = partition_of(e)
            if part in by_part:
                by_part[part].append((res["opt_ret"], e.month))
        out[label] = {"iv_modelled": True, "skipped": skipped,
                      **{p: _value_stats(v) for p, v in by_part.items()}}
    return out


def tercile_cuts(values: Sequence[float]) -> Optional[Tuple[float, float]]:
    xs = sorted(values)
    if len(xs) < 3:
        return None
    return percentile(xs, 100.0 / 3.0), percentile(xs, 200.0 / 3.0)


def _bucket_stats(es: Sequence[Entry]) -> dict:
    return {"n": len(es), "opt_ret": outcome_stats(es, "opt_ret"),
            "fwd_atr": outcome_stats(es, "fwd_atr")}


def vix_context(cands: Sequence[Entry], spec: GroupSpec, limits: Optional[dict] = None,
                cfg: Optional[dict] = None) -> dict:
    """Outcome by VIX-percentile tercile (cuts from the selection period only), by term
    structure state, and by the modelled-IV gate (all marked iv_modelled)."""
    limits = limits or {"max_iv_abs": load_max_iv_abs()}
    cfg = cfg if cfg is not None else load_scoring_cfg()
    es = [e for e in cands if "opt_ret" in e.outcomes]
    sel_pct = [e.outcomes["vix_pct252"] for e in es
               if "vix_pct252" in e.outcomes and partition_of(e) == "selection"]
    cuts = tercile_cuts(sel_pct)
    terciles: Dict[str, Any] = {"cuts": None if cuts is None else list(cuts), "buckets": {}}
    if cuts is not None:
        groups: Dict[str, List[Entry]] = {"low": [], "mid": [], "high": []}
        for e in es:
            if "vix_pct252" not in e.outcomes:
                continue
            v = e.outcomes["vix_pct252"]
            groups["low" if v <= cuts[0] else "mid" if v <= cuts[1] else "high"].append(e)
        terciles["buckets"] = {k: _bucket_stats(v) for k, v in groups.items()}
    term: Dict[str, Any] = {}
    for key, name in (("vix9d_ratio", "vix9d_over_vix"), ("vix3m_ratio", "vix_over_vix3m")):
        back = [e for e in es if key in e.outcomes and e.outcomes[key] > 1.0]
        cont = [e for e in es if key in e.outcomes and e.outcomes[key] <= 1.0]
        term[name] = {"backwardation": _bucket_stats(back), "contango": _bucket_stats(cont)}
    vol = cfg["horizons"][spec.scoring_horizon.lower()]["vol"]
    pmax, cmax = vol.get("iv_abs_pass_max"), vol.get("iv_abs_caution_max")
    max_abs = limits.get("max_iv_abs")
    buckets: Dict[str, List[Entry]] = {}
    over = 0
    for e in es:
        iv = e.outcomes.get("entry_iv")
        if iv is None:
            continue
        pts = iv * 100.0
        if max_abs is not None and pts > max_abs:
            over += 1
        if pmax is None:
            name = "none"
        elif pts <= pmax:
            name = "pass"
        elif pts <= cmax:
            name = "caution"
        else:
            name = "reject"
        buckets.setdefault(name, []).append(e)
    total = sum(len(v) for v in buckets.values())
    names = ("none",) if pmax is None else ("pass", "caution", "reject")
    gate = {
        "iv_modelled": True,
        "thresholds": {"pass_max": pmax, "caution_max": cmax, "max_iv_abs": max_abs},
        "buckets": {n: _bucket_stats(buckets.get(n, [])) for n in names},
        "share": {n: (len(buckets.get(n, [])) / total) if total else None for n in names},
        "share_over_max_iv_abs": (over / total) if total else None,
    }
    return {"iv_modelled": True, "terciles": terciles, "term_structure": term, "iv_gate": gate,
            "circularity": "modelled IV derives from realised vol; no variance risk premium"}


def proxy_section(entries: Sequence[Entry], spec: GroupSpec, ctx: ProxyContext,
                  thresholds: Optional[dict] = None) -> dict:
    """The T2 block of one horizon + direction: proxy, stop fraction, sweeps, VIX context."""
    if ctx.vix is None:
        return {"iv_modelled": True, "skipped": "no VIX series supplied: option proxy not run"}
    counters = attach_proxy(entries, spec, ctx)
    cands = [e for e in entries if "opt_ret" in e.outcomes
             and all(gate_flags(e, spec, "renormalised"))]
    parts = {p: [e for e in cands if partition_of(e) == p] for p in ("selection", "heldout")}
    return {
        "iv_modelled": True,
        "counters": counters,
        "default": {"all_entries": outcome_stats(entries, "opt_ret"),
                    "candidates": outcome_stats(cands, "opt_ret"),
                    "selection": outcome_stats(parts["selection"], "opt_ret"),
                    "heldout": outcome_stats(parts["heldout"], "opt_ret")},
        "stop_premium": stop_premium_report(cands, spec),
        "fixed_k_sensitivity": fixed_k_sensitivity(cands, spec, ctx),
        "sweeps": run_sweeps(entries, spec, ctx),
        "vix_context": vix_context(cands, spec),
    }


# ---------------------------------------------------------------------------
# Study driver
# ---------------------------------------------------------------------------

def per_tier_table(profiles: Sequence[dict], group_results: Dict[str, dict]) -> List[dict]:
    rows = []
    for p in sorted(profiles, key=lambda q: q["name"]):
        label = f"{p['horizonPreset']}|{p['direction']}"
        g = group_results.get(label, {})
        ov = p.get("scanOverrides", {})
        rows.append({
            "profile": p["name"], "tier": tier_of(p), "horizon": p["horizonPreset"],
            "direction": p["direction"], "hold_min": p["holdMin"], "hold_max": p["holdMax"],
            "shortlist_cap": p["scanSettings"].get("shortlistMaxCandidates"),
            "liquidity_overrides": {k: ov[k] for k in sorted(ov)
                                    if k in LIQUIDITY_EXACT or k.startswith(LIQUIDITY_PREFIX)},
            "underlying_candidates_renormalised":
                g.get("renormalised", {}).get("funnel", {}).get("candidates"),
            "underlying_candidates_composite":
                g.get("composite", {}).get("funnel", {}).get("candidates"),
            "underlying_mean_fwd_atr":
                g.get("renormalised", {}).get("ablation", {}).get("all_gates", {})
                .get("stats", {}).get("mean"),
            "bars_measurable_tier_effect": TIER_EFFECT_TEXT,
        })
    return rows


def run_study(universe: Dict[str, SymbolBars], spy: SymbolBars, profiles: Sequence[dict],
              thresholds: dict, vix: Optional[Dict[str, IndexSeries]] = None,
              strides: Optional[Dict[str, int]] = None,
              progress: Optional[Callable[[str], None]] = None,
              source: str = "fixture") -> dict:
    """Run the T1 study; returns a plain dict with no timestamps (byte-stable once dumped)."""
    specs = build_specs(profiles, thresholds, strides)
    groups: Dict[str, dict] = {}
    for spec in specs:
        if progress:
            progress(f"walking {spec.label}")
        grid = build_grid(spy.dates, spec.stride)
        entries, counters = walk_entries(universe, grid, spec, (vix or {}).get("VIX"))
        parts = split_selection_heldout(entries)
        proxy = proxy_section(entries, spec, ProxyContext(universe, spy, vix))
        groups[spec.label] = {
            "spec": {"stride": spec.stride, "hold_min": spec.hold_min, "hold_max": spec.hold_max,
                     "target_atr": spec.target_mult, "stop_atr": spec.stop_mult,
                     "min_score": spec.min_score, "trend_floor": spec.trend_floor,
                     "scoring_horizon": spec.scoring_horizon, "profiles": spec.profiles,
                     "grid_dates": len(grid)},
            "counters": counters,
            "baseline": outcome_stats(entries),
            "composite": funnel_and_ablation(entries, spec, "composite"),
            "renormalised": funnel_and_ablation(entries, spec, "renormalised"),
            "partitions": {
                k: {"n": len(v), "baseline": outcome_stats(v),
                    "candidates_renormalised": outcome_stats(
                        [e for e in v if all(gate_flags(e, spec, "renormalised"))])}
                for k, v in sorted(parts.items())
            },
            "shortlist": shortlist_study(entries, spec),
            "proxy": proxy,
        }
    if source not in ("fixture", "real"):
        raise ValueError("source must be 'fixture' or 'real'")
    result = {
        "meta": {"symbols": len(universe), "selection_end": SELECTION_END,
                 "heldout_year": HELDOUT_YEAR, "limits": LIMITS, "source": source},
        "tier_identity": tier_identity_check(profiles),
        "groups": groups,
        "per_tier_table": per_tier_table(profiles, groups),
    }
    result["verdicts"] = verdict_rows(result, profiles, thresholds)
    return result


# ---------------------------------------------------------------------------
# Verdict registry (plan 2.5)
# ---------------------------------------------------------------------------

HORIZONS = ("Intraday", "Swing", "SemiAnnual")
REC_KEEP = "keep"
REC_NONE = "no evidence to change"
REC_CANDIDATE = VERDICT_CANDIDATE
REC_JUDGEMENT = "judgement-only: Kenneth decides"
IV_REASON = "IV modelled from realised vol, no option data"
SCORE_REASON = ("score computed without earnings/IV (event rule PASS 90 vs live, vol CAUTION "
                "50): scale differs from live scores; capped at thin")
MIN_SELECTION_N = 300
STATUS_ORDER = ("measured", "thin", "judgement-only")

_J_LIQUIDITY = ("no real bid/ask, spread, volume or open-interest history is stored; option "
                "liquidity cannot be measured from daily bars")
_J_EVENT = ("no earnings history is stored; event windows cannot be measured from daily bars")
_J_FUND = "no point-in-time fundamentals are stored; the fundamentals gate cannot be measured"
_J_SPREADS = "credit-spread block is out of scope of this long-option bars study"
_J_UNIVERSE = ("universe is a coverage choice; the study uses the stored, survivor-biased "
               "universe, so it cannot judge it")
_J_IVRANK = ("per-contract IV rank needs option-chain data (IBKR / tastytrade); not derivable "
             "from bars; live evidence stays with #189")
_J_CONF = ("the confidence gate is a stock-strategy backtest layer; it is not measured by this "
           "options study (stock-tuning outputs are never read)")
_E_NONE = "none (judgement-only); see LIMITS.md"
_E_SWEEP = "results.json groups.{g}.proxy.sweeps.%s; sweeps.md '{g}' %s"

#: Static registry: every value the 18 profiles and their config dependencies carry. `kind`
#: fixes the ceiling of a status: judgement/structural -> judgement-only; iv_path/score_floor
#: -> thin at most; underlying/shortlist -> measured only when the evidence rules pass.
REGISTRY_DEFS: List[dict] = [
    {"id": "hold_bounds", "label": "holdMin / holdMax", "kind": "underlying",
     "scope": "horizon", "sweep": None, "keys": [r"^holdMin$", r"^holdMax$"],
     "no_sweep_reason": "no hold-bound sweep in this study (hold is the outcome window)",
     "evidence": "results.json groups.{g}|*.spec; no sweep"},
    {"id": "atr_target_stop", "label": "atrMult target / stop", "kind": "underlying",
     "scope": "group", "sweep": ["atr"],
     "keys": [r"^scanSettings\.confidenceGate\.atrMult\."],
     "evidence": _E_SWEEP % ("atr", "atr")},
    {"id": "direction_conviction", "label": "direction_conviction trend floor",
     "kind": "underlying", "scope": "group", "sweep": ["trend_floor_underlying"], "keys": [],
     "evidence": _E_SWEEP % ("trend_floor_underlying", "trend_floor_underlying")},
    {"id": "min_stock_score", "label": "min_stock_score", "kind": "score_floor",
     "scope": "group", "sweep": ["score_floor_renormalised", "score_floor_composite"],
     "keys": [], "evidence": _E_SWEEP % ("score_floor_*", "score_floor")},
    {"id": "dte_multiplier", "label": "dte_holding_multiplier", "kind": "iv_path",
     "scope": "group", "sweep": ["dte_multiplier", "dte"], "keys": [],
     "evidence": _E_SWEEP % ("dte*", "dte")},
    {"id": "dte_band", "label": "derived min_dte / max_dte", "kind": "iv_path",
     "scope": "group", "sweep": ["dte_multiplier", "dte"], "keys": [],
     "evidence": _E_SWEEP % ("dte*", "dte")},
    {"id": "dte_static_limits", "label": "static DTE limits (21/90, preferred 21/60)",
     "kind": "iv_path", "scope": "global", "sweep": None, "keys": [],
     "no_sweep_reason": "static limits are overridden by the derived band",
     "evidence": "contract_rules.yaml hard_reject / soft_rank; no sweep"},
    {"id": "delta_hard", "label": "hard delta band", "kind": "iv_path",
     "scope": "group", "sweep": ["target_delta"], "keys": [],
     "evidence": _E_SWEEP % ("target_delta", "target_delta")},
    {"id": "delta_preferred", "label": "preferred delta band", "kind": "iv_path",
     "scope": "group", "sweep": ["target_delta"], "keys": [],
     "evidence": _E_SWEEP % ("target_delta", "target_delta")},
    {"id": "stop_premium_fraction", "label": "stop-premium pass_max_fraction",
     "kind": "iv_path", "scope": "horizon", "sweep": None, "keys": [],
     "no_sweep_reason": "reported, not swept",
     "evidence": "results.json groups.{g}|*.proxy.stop_premium; sweeps.md '{g}' stop-premium"},
    {"id": "iv_abs_thresholds", "label": "iv_abs pass / caution thresholds",
     "kind": "iv_path", "scope": "horizon", "sweep": None, "keys": [],
     "no_sweep_reason": "reported through the VIX context, not swept",
     "evidence": "results.json groups.{g}|*.proxy.vix_context.iv_gate; sweeps.md '{g}' VIX"},
    {"id": "max_iv_abs", "label": "max_iv_abs", "kind": "iv_path", "scope": "global",
     "sweep": None, "keys": [], "no_sweep_reason": "reported, not swept",
     "evidence": "results.json groups.*.proxy.vix_context.iv_gate.share_over_max_iv_abs"},
    {"id": "iv_rank_thresholds", "label": "iv_rank thresholds / max_iv_rank",
     "kind": "judgement", "scope": "horizon", "sweep": None, "keys": [],
     "judgement_reason": _J_IVRANK, "evidence": _E_NONE},
    {"id": "event_windows", "label": "event_reject_days / event_caution_days",
     "kind": "judgement", "scope": "horizon", "sweep": None,
     "keys": [r"^scanOverrides\.event_(reject|caution)_days$"],
     "judgement_reason": _J_EVENT, "evidence": _E_NONE},
    {"id": "liquidity", "label": "liquidity overrides (spread / volume / OI)",
     "kind": "judgement", "scope": "horizon_tier", "sweep": None,
     "keys": [r"^scanOverrides\.(max_bid_ask_spread_pct|min_volume|min_open_interest"
              r"|preferred_[a-z_]+)$"],
     "judgement_reason": _J_LIQUIDITY,
     "evidence": "none (judgement-only); per-tier-table.md; see LIMITS.md"},
    {"id": "shortlist_cap", "label": "shortlistMaxCandidates", "kind": "shortlist",
     "scope": "group_tier", "sweep": None,
     "keys": [r"^scanSettings\.shortlistMaxCandidates$"],
     "evidence": "results.json groups.{g}.shortlist; sweeps.md '{g}' shortlist"},
    {"id": "fundamentals_gate", "label": "fundamentalsGate", "kind": "judgement",
     "scope": "horizon", "sweep": None, "keys": [r"^scanSettings\.fundamentalsGate\."],
     "judgement_reason": _J_FUND, "evidence": _E_NONE},
    {"id": "confidence_gate", "label": "confidenceGate cautionBelow / rejectBelow",
     "kind": "judgement", "scope": "horizon", "sweep": None,
     "keys": [r"^scanSettings\.confidenceGate\.(enabled|cautionBelow|rejectBelow)$"],
     "judgement_reason": _J_CONF, "evidence": _E_NONE},
    {"id": "spreads_block", "label": "spreads block", "kind": "judgement",
     "scope": "horizon", "sweep": None, "keys": [r"^scanSettings\.spreads\."],
     "judgement_reason": _J_SPREADS, "evidence": _E_NONE},
    {"id": "universe", "label": "universe", "kind": "judgement", "scope": "global",
     "sweep": None, "keys": [r"^universe\."], "judgement_reason": _J_UNIVERSE,
     "evidence": _E_NONE},
    {"id": "profile_identity", "label": "profile identity fields", "kind": "structural",
     "scope": "none", "sweep": None,
     "keys": [r"^(mode|direction|horizonPreset|id|name|createdAt|updatedAt)$"],
     "evidence": "not a tunable value"},
]


def registry_item_for_key(key: str) -> Optional[str]:
    """Registry item id covering a flattened profile key, or None when uncovered."""
    import re

    for d in REGISTRY_DEFS:
        for pat in d["keys"]:
            if re.match(pat, key):
                return d["id"]
    return None


def _sweep_n(sw: dict, part: str) -> int:
    try:
        return int(sw["points"][sw["current"]][part]["n"])
    except (KeyError, TypeError, ValueError):
        return 0


def _shortlist_diff(sl: dict, part: str) -> Tuple[Optional[float], Optional[float]]:
    c = ((sl.get(part) or {}).get("comparisons") or {}).get("top10_vs_rank11_20") or {}
    return c.get("diff_of_means"), c.get("se_date_clustered")


def _shortlist_status(sl: Any) -> Tuple[str, str]:
    """Measured only with enough dates with both arms in EACH partition, an un-thin held-out
    partition and a reported top-10 vs ranks 11-20 difference in both."""
    if not isinstance(sl, dict):
        return "thin", "no shortlist study in the results"
    sel, held = sl.get("selection") or {}, sl.get("heldout") or {}
    n_sel, n_held = int(sel.get("dates_with_arms", 0)), int(held.get("dates_with_arms", 0))
    if n_sel < SHORTLIST_MIN_DATES or sel.get("thin", True):
        return "thin", (f"{n_sel} selection dates with both arms, need {SHORTLIST_MIN_DATES}; "
                        "consider --max-symbols 0")
    if n_held < SHORTLIST_MIN_DATES_HELDOUT or held.get("thin", True):
        return "thin", (f"{n_held} held-out dates with both arms, need "
                        f"{SHORTLIST_MIN_DATES_HELDOUT}; held-out partition is thin")
    for part in ("selection", "heldout"):
        diff, se = _shortlist_diff(sl, part)
        if diff is None or se is None:
            return "thin", f"top-10 vs ranks 11-20 difference not estimable in {part}"
    return "measured", (f"{n_sel} selection / {n_held} held-out dates with both arms; "
                        "unpaired date-clustered difference reported")


def assign_status(item: dict, evidence: Optional[dict]) -> Tuple[str, str]:
    """(status, reason) of one registry item. Rules are fixed by the item's `kind`."""
    kind = item["kind"]
    ev = evidence or {}
    if kind == "structural":
        return "judgement-only", "identity field, not a tunable value"
    if kind == "judgement":
        return "judgement-only", item["judgement_reason"]
    if kind == "iv_path":
        return "thin", IV_REASON
    if kind == "score_floor":
        return "thin", SCORE_REASON
    if kind == "shortlist":
        return _shortlist_status(ev.get("shortlist"))
    # underlying
    if item.get("sweep") is None:
        return "thin", item.get("no_sweep_reason", "no sweep in this study")
    sw = ev.get("sweep")
    if not isinstance(sw, dict):
        return "thin", "sweep missing from the results (option proxy not run?)"
    if sw.get("iv_modelled", True):
        return "thin", "sweep metric passes through modelled IV (option-proxy return)"
    if sw.get("no_effect"):
        return "thin", "no-effect sweep: every point reprices identically"
    if sw.get("verdict_cap"):
        return "thin", f"sweep verdict capped at {sw['verdict_cap']}"
    n_sel, n_held = _sweep_n(sw, "selection"), _sweep_n(sw, "heldout")
    if n_sel < MIN_SELECTION_N:
        return "thin", f"selection n {n_sel} < {MIN_SELECTION_N}"
    if n_held < MIN_HELDOUT_N:
        return "thin", f"held-out n {n_held} < {MIN_HELDOUT_N}"
    return "measured", (f"underlying-only value; selection n {n_sel}, held-out n {n_held}; "
                        "sweep metric is the underlying ATR-unit forward return")


def recommend(item: dict, status: str, evidence: Optional[dict]) -> str:
    kind = item["kind"]
    if kind in ("judgement", "structural") or status == "judgement-only":
        return REC_JUDGEMENT
    if status != "measured" or kind not in ("underlying", "shortlist"):
        return REC_NONE
    if kind == "shortlist":
        # keep only when top-10 is not significantly worse than ranks 11-20 in either
        # partition; a shortlist change is never recommended (no change rule is defined)
        sl = (evidence or {}).get("shortlist") or {}
        for part in ("selection", "heldout"):
            diff, se = _shortlist_diff(sl, part)
            if diff is None or se is None or diff < -SELECTION_Z * se:
                return REC_NONE
        return REC_KEEP
    sw = (evidence or {}).get("sweep")
    if (kind == "underlying" and isinstance(sw, dict)
            and sw.get("verdict") == VERDICT_CANDIDATE and not sw.get("no_effect")):
        return REC_CANDIDATE
    return REC_KEEP


def load_contract_rules(path: Path = CONTRACT_RULES) -> dict:
    import yaml

    with open(path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _distinct(values: Sequence[Any]) -> Any:
    uniq: List[Any] = []
    for v in values:
        if v not in uniq:
            uniq.append(v)
    if not uniq:
        return None
    return uniq[0] if len(uniq) == 1 else {"varies": uniq}


def _liq(p: dict) -> dict:
    ov = p.get("scanOverrides", {})
    return {k: ov[k] for k in sorted(ov)
            if k in LIQUIDITY_EXACT or k.startswith(LIQUIDITY_PREFIX)}


def build_registry_rows(profiles: Sequence[dict], thresholds: Optional[dict] = None,
                        cfg: Optional[dict] = None,
                        contract: Optional[dict] = None) -> List[dict]:
    """One row per registry item and scope (horizon / group / tier), with the CURRENT value
    read from the profiles and the YAML files. No status yet."""
    thresholds = thresholds if thresholds is not None else load_thresholds()
    cfg = cfg if cfg is not None else load_scoring_cfg()
    contract = contract if contract is not None else load_contract_rules()
    hard, soft = contract["hard_reject"], contract["soft_rank"]
    mult = float(contract["dte_holding_multiplier"])
    sp = stop_premium_thresholds(cfg)

    def of(h: str, d: Optional[str] = None, t: Optional[str] = None) -> List[dict]:
        return [p for p in profiles if p["horizonPreset"] == h
                and (d is None or p["direction"] == d) and (t is None or tier_of(p) == t)]

    def cur(defid: str, h: Optional[str], d: Optional[str], t: Optional[str]) -> Any:
        sh = SCORING_HORIZON[h] if h else None
        ps = of(h, d, t) if h else list(profiles)
        if defid == "hold_bounds":
            return _distinct([{"holdMin": p["holdMin"], "holdMax": p["holdMax"]} for p in ps])
        if defid == "atr_target_stop":
            return _distinct([p["scanSettings"]["confidenceGate"]["atrMult"][sh.lower()]
                              for p in ps])
        if defid == "direction_conviction":
            return thresholds["trend_floor"][f"{sh}|{d}"]
        if defid == "min_stock_score":
            return thresholds["min_stock_score"]
        if defid == "dte_multiplier":
            return mult
        if defid == "dte_band":
            hm = _distinct([{"a": p["holdMin"], "b": p["holdMax"]} for p in ps])
            lo, hi = dte_window(int(hm["a"]), int(hm["b"]), mult)
            return {"min_dte": lo, "max_dte": hi}
        if defid == "dte_static_limits":
            return {"min_dte": hard["min_dte"], "max_dte": hard["max_dte"],
                    "preferred_dte_min": soft["preferred_dte_min"],
                    "preferred_dte_max": soft["preferred_dte_max"]}
        if defid == "delta_hard":
            return {"min_delta": hard["min_delta"], "max_delta": hard["max_delta"]}
        if defid == "delta_preferred":
            return {"min": soft["preferred_delta_min"], "max": soft["preferred_delta_max"]}
        if defid == "stop_premium_fraction":
            return sp[sh]
        if defid == "iv_abs_thresholds":
            vol = cfg["horizons"][sh.lower()]["vol"]
            return {"pass_max": vol.get("iv_abs_pass_max"),
                    "caution_max": vol.get("iv_abs_caution_max")}
        if defid == "max_iv_abs":
            return float(hard["max_iv_abs"])
        if defid == "iv_rank_thresholds":
            vol = cfg["horizons"][sh.lower()]["vol"]
            return {"iv_rank_pass_max": vol.get("iv_rank_pass_max"),
                    "iv_rank_caution_max": vol.get("iv_rank_caution_max"),
                    "max_iv_rank": hard.get("max_iv_rank"),
                    "preferred_iv_rank_max": soft.get("preferred_iv_rank_max")}
        if defid == "event_windows":
            return _distinct([{k: p["scanOverrides"][k]
                               for k in ("event_reject_days", "event_caution_days")
                               if k in p.get("scanOverrides", {})} for p in ps])
        if defid == "liquidity":
            return _distinct([_liq(p) for p in ps])
        if defid == "shortlist_cap":
            return _distinct([p["scanSettings"].get("shortlistMaxCandidates") for p in ps])
        if defid == "fundamentals_gate":
            return _distinct([p["scanSettings"].get("fundamentalsGate") for p in ps])
        if defid == "confidence_gate":
            return _distinct([{k: p["scanSettings"]["confidenceGate"].get(k)
                               for k in ("enabled", "cautionBelow", "rejectBelow")}
                              for p in ps])
        if defid == "spreads_block":
            return _distinct([p["scanSettings"].get("spreads") for p in ps])
        if defid == "universe":
            return _distinct([p.get("universe") for p in ps])
        raise KeyError(defid)

    rows: List[dict] = []
    for d in REGISTRY_DEFS:
        scope = d["scope"]
        if scope == "none":
            continue
        combos: List[Tuple[Optional[str], Optional[str], Optional[str]]] = []
        if scope == "global":
            combos = [(None, None, None)]
        elif scope == "horizon":
            combos = [(h, None, None) for h in HORIZONS]
        elif scope == "group":
            combos = [(h, di, None) for h in HORIZONS for di in DIRECTIONS]
        elif scope == "horizon_tier":
            combos = [(h, None, t) for h in HORIZONS for t in TIERS]
        elif scope == "group_tier":
            combos = [(h, di, t) for h in HORIZONS for di in DIRECTIONS for t in TIERS]
        for (h, di, t) in combos:
            label = "|".join(x for x in (h, di, t) if x) or "global"
            rows.append({
                "item": d["id"], "id": f"{d['id']}|{label}", "label": d["label"],
                "kind": d["kind"], "horizon": h, "direction": di, "tier": t,
                "current": cur(d["id"], h, di, t),
            })
    return rows


def _def(item: str) -> dict:
    return next(d for d in REGISTRY_DEFS if d["id"] == item)


def verdict_rows(results: dict, profiles: Sequence[dict],
                 thresholds: Optional[dict] = None) -> List[dict]:
    """Registry rows with status, reason, recommendation and evidence pointer."""
    groups = results.get("groups", {})
    out = []
    for row in build_registry_rows(profiles, thresholds):
        d = _def(row["item"])
        h, di = row["horizon"], row["direction"]
        glabel = f"{h}|{di}" if di else (h or "global")
        grp = groups.get(f"{h}|{di}") if di else None
        sweeps = ((grp or {}).get("proxy") or {}).get("sweeps", {})
        sw_name = next((n for n in (d["sweep"] or []) if n in sweeps), None)
        evidence = {"sweep": sweeps.get(sw_name) if sw_name else None,
                    "shortlist": (grp or {}).get("shortlist")}
        status, reason = assign_status(d, evidence)
        rec = recommend(d, status, evidence)
        cand = None
        if rec == REC_CANDIDATE and (evidence["sweep"] or {}).get("recommendation"):
            cand = evidence["sweep"]["recommendation"].get("value")
        note = None
        if d["id"] in ("dte_multiplier", "dte_band") and h in ("Intraday", "Swing"):
            note = ("multiplier is non-binding here (hold_max + 21 floor dominates); the "
                    "DTE sweep is in calendar days")
        out.append({**row, "status": status, "reason": reason, "recommendation": rec,
                    "candidate_value": cand, "sweep": sw_name, "note": note,
                    "evidence": d["evidence"].format(g=glabel)})
    return out


POSITION_NOTE = [
    "Position, Quarterly and Annual have no profiles today: the frontend presets collapse "
    "them onto the Position scoring horizon, which the SemiAnnual profiles also use. This "
    "note is a recommendation only; no profile is created or changed by this study.",
    "Would transfer as a starting point (hold-independent, scored on the Position horizon): "
    "the Position trend floor, the score floor, the ATR target / stop multiples as ATR units, "
    "the stop-premium fraction as a definition, and the VIX-context method.",
    "Would NOT transfer: holdMin / holdMax, the DTE band and multiplier (they scale with the "
    "hold), the option-decay outcome of the proxy, the stride and outcome window, the event "
    "windows, the shortlist cap and the liquidity tiers. A Quarterly or Annual measurement "
    "needs its own run with its own hold.",
]


# ---------------------------------------------------------------------------
# Report writers
# ---------------------------------------------------------------------------

REPORT_FILES = ("LIMITS.md", "per-tier-table.md", "results.json", "sweeps.md", "verdicts.md")


def _header(results: dict) -> str:
    src = results.get("meta", {}).get("source")
    if src == "fixture":
        return "FIXTURE - NOT EVIDENCE"
    if src == "real":
        return "REAL DATA"
    raise ValueError(f"results.meta.source must be 'fixture' or 'real', got {src!r}")


def _f(x: Any, digits: int = 4) -> str:
    if x is None:
        return "n/a"
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return str(x)
    if not math.isfinite(x):
        return "n/a"
    return f"{x:.{digits}f}"


def _cell(x: Any) -> str:
    if isinstance(x, (dict, list)):
        return json.dumps(round_floats(x), sort_keys=True, separators=(",", ":")).replace(
            "|", "/")
    return "n/a" if x is None else str(x).replace("|", "/").replace("\n", " ")


def _table(head: Sequence[str], rows: Sequence[Sequence[Any]]) -> List[str]:
    out = ["| " + " | ".join(head) + " |", "| " + " | ".join("---" for _ in head) + " |"]
    out += ["| " + " | ".join(_cell(c) for c in r) + " |" for r in rows]
    return out


def _safe_write(out_dir: Path, name: str, text: str) -> Path:
    """Write `text` (LF endings, UTF-8) to `out_dir/name`; `name` must be a plain file name."""
    if (not name or name in (".", "..") or any(c in name for c in "/\\:")
            or name != Path(name).name):
        raise ValueError(f"refusing to write outside the output directory: {name!r}")
    root = Path(out_dir).resolve()
    target = (root / name).resolve()
    if target.parent != root:
        raise ValueError(f"refusing to write outside the output directory: {name!r}")
    target.write_bytes(text.replace("\r\n", "\n").encode("utf-8"))
    return target


def limits_md(results: dict) -> str:
    lines = [_header(results), "", "# Limits of this study", "",
             "Every figure in these files is a bars-only estimate. Read the verdicts with these "
             "limits in mind.", ""]
    lines += [f"{i}. {t}" for i, t in enumerate(results["meta"]["limits"], 1)]
    return "\n".join(lines) + "\n"


def per_tier_md(results: dict) -> str:
    lines = [_header(results), "", "# Per-tier table (all 18 profiles)", "",
             "Bullish and Bearish side by side. The three tiers of one horizon + direction see "
             "the same underlying candidates by construction (tier identity check below); only "
             "the shortlist cap and the option-liquidity overrides differ.", ""]
    ti = results.get("tier_identity", {})
    lines.append(f"Tier identity check: tiers identical on the underlying = "
                 f"{ti.get('tiers_identical_on_underlying')}; unexpected differences = "
                 f"{_cell(ti.get('unexpected_differences'))}.")
    lines.append("")
    by = {}
    for r in results["per_tier_table"]:
        by[(r["horizon"], r["tier"], r["direction"])] = r
    groups = results["groups"]
    head = ["Horizon", "Tier", "Profiles", "Shortlist cap",
            "Liquidity overrides (judgement-only)"]
    for d in DIRECTIONS:
        head += [f"{d} candidates (renorm / composite)", f"{d} mean fwd ATR",
                 f"{d} shortlist effect"]
    head.append("Bars-measurable tier effect")
    rows = []
    for h in HORIZONS:
        for t in TIERS:
            first = by.get((h, t, "Bullish")) or by.get((h, t, "Bearish"))
            if first is None:
                continue
            row = [h, t, ", ".join(by[(h, t, d)]["profile"] for d in DIRECTIONS
                                   if (h, t, d) in by),
                   first["shortlist_cap"], first["liquidity_overrides"]]
            for d in DIRECTIONS:
                r = by.get((h, t, d))
                sl = groups.get(f"{h}|{d}", {}).get("shortlist", {})
                cmp_ = ((sl.get("selection") or {}).get("comparisons") or {}).get(
                    "top10_vs_top20", {})
                row += [
                    f"{r['underlying_candidates_renormalised']} / "
                    f"{r['underlying_candidates_composite']}" if r else "n/a",
                    _f(r["underlying_mean_fwd_atr"]) if r else "n/a",
                    f"dates>=20 {sl.get('dates_ge_20', 'n/a')}; top10-top20 "
                    f"{_f(cmp_.get('diff_of_means'))} (se {_f(cmp_.get('se_date_clustered'))})",
                ]
            row.append(first["bars_measurable_tier_effect"])
            rows.append(row)
    lines += _table(head, rows)
    lines += ["", "## Gate funnel per horizon + direction", ""]
    frows = []
    for label in sorted(groups):
        g = groups[label]
        f = g["renormalised"]["funnel"]
        c = g["composite"]["funnel"]
        frows.append([label, f["bars_ok"], f["pass_score"], f["pass_trend"], f["candidates"],
                      c["candidates"], g["spec"]["grid_dates"]])
    lines += _table(["Group", "entries (bars ok)", "pass score (renorm)", "pass trend",
                     "candidates (renorm)", "candidates (composite)", "grid dates"], frows)
    return "\n".join(lines) + "\n"


def verdicts_md(results: dict) -> str:
    lines = [_header(results), "", "# Verdicts per value", "",
             "Status: `measured` only for underlying-only values with n >= 300 selection and "
             ">= 60 held-out; `thin` when evidence passes through modelled IV, the score floor, "
             "or fails n / held-out; `judgement-only` when bars cannot measure it. "
             "Recommendation `candidate change, held-out confirmed` needs a measured status and "
             "a plateau sweep. Evidence points to results.json paths and sweeps.md sections.", ""]
    counts: Dict[str, int] = {}
    for r in results["verdicts"]:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    lines.append("Status counts: " + ", ".join(f"{k} {counts.get(k, 0)}" for k in STATUS_ORDER)
                 + ".")
    lines.append("")
    rows = [[r["id"], r["current"], r["status"], r["recommendation"] +
             (f" ({r['candidate_value']})" if r.get("candidate_value") else ""),
             r["reason"] + (f" [{r['note']}]" if r.get("note") else ""), r["evidence"]]
            for r in results["verdicts"]]
    lines += _table(["Value", "Current", "Status", "Recommendation", "Reason", "Evidence"],
                    rows)
    lines += ["", "## Position / Quarterly / Annual (recommendation only)", ""]
    lines += [f"- {t}" for t in POSITION_NOTE]
    return "\n".join(lines) + "\n"


def _sweep_lines(name: str, sw: dict) -> List[str]:
    out = [f"#### {name}", ""]
    pl = sw.get("plateau") or {}
    out.append(
        f"current {sw.get('current')}; k comparisons {sw.get('k_comparisons')}; selection z "
        f"{_f(sw.get('z_threshold'), 2)}; paired {sw.get('paired')}; iv_modelled "
        f"{sw.get('iv_modelled')}; no_effect {sw.get('no_effect')}; verdict cap "
        f"{sw.get('verdict_cap')}; selection score {sw.get('selection_score')}.")
    out.append("")
    rows = []
    for label, p in sw.get("points", {}).items():
        s, h = p["selection"], p["heldout"]
        rows.append([label + (" (current)" if p.get("is_current") else ""), s["n"],
                     _f(s["diff"]), _f(s["se"]), h["n"], _f(h["diff"]), _f(h["se"])])
    out += _table(["Point", "sel n", "sel diff", "sel se", "held-out n", "held-out diff",
                   "held-out se"], rows)
    out.append("")
    nb = ", ".join(f"{n['point']} diff {_f(n['diff'])} ok {n['ok']}"
                   for n in pl.get("neighbours", []))
    out.append(f"Winner {sw.get('winner')}; plateau ok {pl.get('ok')} (edge {pl.get('edge')}; "
               f"outer neighbours: {nb or 'none'}); verdict: {sw.get('verdict')}"
               + (f"; reasons: {'; '.join(sw['reasons'])}" if sw.get("reasons") else "") + ".")
    out.append("")
    return out


def _stats_row(label: str, st: dict) -> List[Any]:
    return [label, st.get("n"), _f(st.get("mean")), _f(st.get("median")),
            _f(st.get("hit_rate")), _f(st.get("p10")), _f(st.get("se_month"))]


_STATS_HEAD = ["Arm", "n", "mean", "median", "hit rate", "p10", "se (month)"]


def sweeps_md(results: dict) -> str:
    lines = [_header(results), "", "# Sweeps, ablation and context", "",
             "All option-proxy figures are `iv_modelled` (IV from realised vol and the VIX / SPY "
             "ratio); see LIMITS.md. Plateau rule: the neighbour(s) on the outer side of the "
             "winner (farther from the current value) must share its sign and lie within 1 SE; "
             "the current-value side is exempt; a grid-edge winner has no recommendation.", ""]
    for label in sorted(results["groups"]):
        g = results["groups"][label]
        lines += [f"## {label}", ""]
        lines += ["### Ablation (one gate dropped; renormalised score, then composite)", ""]
        arows = [_stats_row("baseline (all entries)", g["baseline"])]
        for key in ("renormalised", "composite"):
            for arm, v in g[key]["ablation"].items():
                arows.append(_stats_row(f"{key} / {arm} ({v['candidates']} cand.)", v["stats"]))
        lines += _table(_STATS_HEAD, arows) + [""]
        lines += ["### Held-out and selection partitions", ""]
        prow = []
        for part, v in sorted(g["partitions"].items()):
            prow.append(_stats_row(f"{part} baseline (n entries {v['n']})", v["baseline"]))
            prow.append(_stats_row(f"{part} candidates", v["candidates_renormalised"]))
        lines += _table(_STATS_HEAD, prow) + [""]
        proxy = g.get("proxy", {})
        if "skipped" in proxy:
            lines += [f"Option proxy: {proxy['skipped']}", ""]
        else:
            d = proxy["default"]
            lines += ["### Option proxy (default parameters)", ""]
            lines += _table(_STATS_HEAD, [_stats_row(k, v) for k, v in d.items()]) + [""]
            lines += ["### Sweeps (selection / held-out / plateau)", ""]
            for name in sorted(proxy["sweeps"]):
                lines += _sweep_lines(name, proxy["sweeps"][name])
            sp = proxy["stop_premium"]
            lines += ["### Stop-premium report", "",
                      f"threshold {sp['threshold']}; distribution {_cell(sp['distribution'])}; "
                      f"share passing {_cell(sp['share_passing'])}", ""]
            lines += _table(_STATS_HEAD, [_stats_row("pass", sp["pass"]["opt_ret"]),
                                          _stats_row("caution", sp["caution"]["opt_ret"])])
            lines += ["", "### Fixed-k sensitivity (option-proxy return)", ""]
            krows = []
            for k, v in proxy["fixed_k_sensitivity"].items():
                for part in ("selection", "heldout"):
                    krows.append([k, part, v[part]["n"], _f(v[part]["mean"]),
                                  _f(v[part]["se_month"]), v["skipped"]])
            lines += _table(["k", "part", "n", "mean", "se (month)", "skipped"], krows) + [""]
            vc = proxy["vix_context"]
            lines += ["### VIX context", "",
                      f"VIX-percentile tercile cuts (selection only): "
                      f"{_cell(vc['terciles']['cuts'])}. {vc['circularity']}.", ""]
            vrows = [_stats_row(f"tercile {k}", v["opt_ret"])
                     for k, v in vc["terciles"]["buckets"].items()]
            for tname, tv in vc["term_structure"].items():
                for state, v in tv.items():
                    vrows.append(_stats_row(f"{tname} {state}", v["opt_ret"]))
            gate = vc["iv_gate"]
            for k, v in gate["buckets"].items():
                vrows.append(_stats_row(f"modelled IV gate {k}", v["opt_ret"]))
            lines += _table(_STATS_HEAD, vrows)
            lines += ["", f"Modelled IV gate thresholds {_cell(gate['thresholds'])}; shares "
                      f"{_cell(gate['share'])}; share over max_iv_abs "
                      f"{_f(gate['share_over_max_iv_abs'])}.", ""]
        sl = g["shortlist"]
        lines += ["### Shortlist cap (top-10 vs rank 11-20 vs top-20)", "",
                  f"candidate dates {sl['candidate_dates']}; dates with >= "
                  f"{SHORTLIST_MIN_CANDIDATES} candidates {sl['dates_ge_20']}; ranking score "
                  f"{sl['ranking_score']}. {sl['note']}.", ""]
        srows = []
        for part in ("selection", "heldout"):
            for cname, c in sl[part]["comparisons"].items():
                srows.append([part, cname, c["n_a"], c["n_b"], _f(c["diff_of_means"]),
                              _f(c["se_date_clustered"]), sl[part]["thin"]])
        lines += _table(["part", "comparison", "n a", "n b", "diff of means",
                         "se (date-clustered)", "thin"], srows) + [""]
    return "\n".join(lines) + "\n"


def write_outputs(results: dict, out_dir: Path) -> List[Path]:
    """Write the five deterministic report files into `out_dir` (created if missing)."""
    _header(results)                                    # validates meta.source first
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    texts = {
        "results.json": dumps_canonical(results),
        "per-tier-table.md": per_tier_md(results),
        "verdicts.md": verdicts_md(results),
        "sweeps.md": sweeps_md(results),
        "LIMITS.md": limits_md(results),
    }
    return [_safe_write(out, name, texts[name]) for name in sorted(texts)]


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _parse_strides(items: Sequence[str]) -> Dict[str, int]:
    out = {}
    for it in items:
        k, _, v = it.partition("=")
        if k not in DEFAULT_STRIDE or not v.isdigit() or int(v) < 1:
            raise SystemExit(f"bad --stride {it!r}; use Intraday=5 / Swing=21 / SemiAnnual=63")
        out[k] = int(v)
    return out


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--profiles", type=Path, default=DEFAULT_PROFILES)
    ap.add_argument("--bars-json", type=Path, help="fixture bars (no database access)")
    ap.add_argument("--db-url-env", default="DATABASE_URL",
                    help="name of the environment variable holding the database URL")
    ap.add_argument("--vix-dir", type=Path, default=DEFAULT_VIX_DIR)
    ap.add_argument("--max-symbols", type=int, default=DEFAULT_MAX_SYMBOLS,
                    help="deterministic subset size; 0 = all symbols")
    ap.add_argument("--min-bars", type=int, default=DEFAULT_MIN_BARS)
    ap.add_argument("--stride", action="append", default=[], metavar="HORIZON=N")
    ap.add_argument("--out", type=Path, help="directory for the report files (required)")
    args = ap.parse_args(argv)

    if args.out is None:
        print("error: --out DIR is required", file=sys.stderr)
        return 2
    if args.out.exists() and not args.out.is_dir():
        print("error: --out must be a directory, not a file", file=sys.stderr)
        return 2
    if args.bars_json:
        raw = load_bars_json(args.bars_json)
    else:
        dsn = os.environ.get(args.db_url_env)
        if not dsn:
            print(f"error: set {args.db_url_env} or pass --bars-json", file=sys.stderr)
            return 2
        raw = read_bars_db(dsn, args.min_bars, args.max_symbols)
    universe, spy, _meta = build_universe(raw, args.max_symbols, args.min_bars)
    result = run_study(
        universe, spy, load_profiles(args.profiles), load_thresholds(),
        vix=load_vix(args.vix_dir), strides=_parse_strides(args.stride),
        progress=lambda m: print(m, file=sys.stderr),
        source="fixture" if args.bars_json else "real",
    )
    for path in write_outputs(result, args.out):
        print(f"wrote {path.name}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
