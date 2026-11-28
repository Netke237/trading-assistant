#!/usr/bin/env python3
"""options_profiles_offline_study.py -- offline, bars-only study of the 18 Options search profiles.

Phase OPTIONS-PROFILES-MEASURE (issue #712), ticket T1: the underlying-side core.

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

The option proxy, sweeps, verdict registry and report writers belong to later tickets; the
`Entry.outcomes` dict and the plain-dict return values are the extension points.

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

from app.scoring import stock_scorer  # noqa: E402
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
DEFAULT_MAX_SYMBOLS = 150
DEFAULT_MIN_BARS = 1000
SELECTION_END = "2024-12-31"
HELDOUT_YEAR = "2025"
SHORTLIST_MIN_CANDIDATES = 20
SHORTLIST_MIN_DATES = 60
FLOAT_DIGITS = 6
VIX_MAX_STALE_DAYS = 7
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
    "No real bid/ask or spread: option liquidity tiers are judgement-only.",
    "Scorer runs without earnings dates and without IV: the composite score is on a different "
    "scale from live scores; the renormalised score (trend/pullback/trigger only) is reported "
    "alongside.",
    "Daily bars only: stop and target touches are assumed at the level, both on one bar => "
    "stop first.",
    "Hold is in calendar days mapped to the first trading bar on or after the exit date.",
    "Survivorship: the stored universe is the current one; one regime sample.",
    "Shortlist study uses a deterministic symbol subset unless --max-symbols 0 is given.",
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


async def _read_bars_db_async(
    dsn: str, min_bars: int, max_symbols: int, min_date: str,
    connect: Optional[Callable[..., Any]] = None,
) -> Dict[str, List[dict]]:
    if connect is None:
        import asyncpg

        connect = asyncpg.connect
    conn = await connect(dsn, server_settings={"default_transaction_read_only": "on"})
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
    """ATR-unit outcome of an entry at the close of bar t; None when the exit bar is missing."""
    j = exit_index(sb.ords, t, hold_max)
    if j is None or not atr or atr <= 0:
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
        thin = len(dates) < SHORTLIST_MIN_DATES
        result[part] = {
            "dates_with_arms": len(dates), "comparisons": comp, "thin": thin,
            "thin_reason": (f"fewer than {SHORTLIST_MIN_DATES} dates with >= "
                            f"{SHORTLIST_MIN_CANDIDATES} candidates; consider --max-symbols 0")
            if thin else None,
        }
    return result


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
              progress: Optional[Callable[[str], None]] = None) -> dict:
    """Run the T1 study; returns a plain dict with no timestamps (byte-stable once dumped)."""
    specs = build_specs(profiles, thresholds, strides)
    groups: Dict[str, dict] = {}
    for spec in specs:
        if progress:
            progress(f"walking {spec.label}")
        grid = build_grid(spy.dates, spec.stride)
        entries, counters = walk_entries(universe, grid, spec, (vix or {}).get("VIX"))
        parts = split_selection_heldout(entries)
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
        }
    return {
        "meta": {"symbols": len(universe), "selection_end": SELECTION_END,
                 "heldout_year": HELDOUT_YEAR, "limits": LIMITS},
        "tier_identity": tier_identity_check(profiles),
        "groups": groups,
        "per_tier_table": per_tier_table(profiles, groups),
    }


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
    ap.add_argument("--out", type=Path, help="write canonical JSON here (default: stdout)")
    args = ap.parse_args(argv)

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
    )
    text = dumps_canonical(result)
    if args.out:
        args.out.write_text(text, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
