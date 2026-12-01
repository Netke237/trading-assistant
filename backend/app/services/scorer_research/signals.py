"""Signals, replay and outcomes for the T3 scorer research (ticket 08b).

Implements plan sections 2 (steps 1-2), 3 and 4 items 1-3 and 10 of
``docs/superpowers/plans/2026-12-01-stocks-horizon-t3-research-script-plan.md``
against the approved protocol ``...-t3-protocol.md`` (sections 3, 4, 5).

* reads the frozen ``export_tuning_bars`` export, verifying every bars file's
  sha256 against its manifest (a mismatch is a hard stop);
* replays ``score_stock`` (``scoring_mode="stock"``, trailing 120 bars, no regime,
  fundamentals, dates or overrides, benchmark aligned as ``horizon_tuning/gates.py``
  does) on every candidate bar of a segment, keeps the bars that pass the live
  direction-conviction floor (the ALL view: a raw-REJECT band does NOT disqualify),
  de-overlaps greedily per symbol inside the segment, and measures the barrier
  outcome (``evaluate_fire``) and the forward return in ATR, gross and net;
* writes deterministic gzip JSON-lines signal files and a signals manifest.

Nothing here reads a database or scores a bar after the signal's own bar
(the outcome window is read only after the score and the floor are decided).
The HOLDOUT segment is replayed and written only when ``include_holdout=True``.
"""
from __future__ import annotations

import bisect
import concurrent.futures
import dataclasses
import datetime as dt
import gzip
import hashlib
import io
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np

from app.data import universe_exclusions
from app.routers.stock_scan import _direction_conviction_drop
from app.scoring.signal_confidence import evaluate_fire, load_backtest_cfg
from app.scoring.stock_scorer import _atr, score_stock
from app.services.config_loader import load_direction_conviction_min_trend

SCORING_HORIZONS = ("Swing", "Position")
DIRECTIONS = ("Bullish", "Bearish")
WINDOW_BARS = 120                 # routers/stock_scan.py: score_stock(bars=bars[-120:])
WARMUP_BARS = 260                 # equal to walk_forward.WARMUP_BARS (pinned by a test)
COST_PER_LEG = 0.002              # protocol section 5: the live gate's 0.2% per leg (strategy_params.yaml)
SCORING_MODE = "stock"
RULES = ("trend", "pullback", "trigger", "vol")   # the event rule has weight 0 in stock mode
SEGMENT_NAMES = ("HOLDOUT", "TRAIN", "VALIDATION", "RECENT")
SCHEMA = 1
_SYMBOL = "TUNE"                  # score_stock and the drop helper only echo it back


class ExportIntegrityError(ValueError):
    """The export does not match its manifest (hash, order, bounds, membership)."""


# --------------------------------------------------------------------- segments

def segment_bounds(first_scorable: dt.date, data_end: dt.date) -> dict[str, tuple[dt.date, dt.date]]:
    """Protocol section 4 signal-date segments (60-day embargoes are in the dates)."""
    return {
        "HOLDOUT": (first_scorable, dt.date(2016, 12, 31)),
        "TRAIN": (dt.date(2017, 3, 1), dt.date(2020, 12, 31)),
        "VALIDATION": (dt.date(2021, 3, 1), dt.date(2024, 12, 31)),
        "RECENT": (dt.date(2025, 3, 1), data_end),
    }


# ----------------------------------------------------------------- export reading

def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _day(bar: dict) -> str:
    return bar["time"][:10]


def load_manifest(bars_dir) -> tuple[dict, str]:
    """``(manifest, sha256 of the raw manifest.json bytes)``."""
    path = Path(bars_dir) / "manifest.json"
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ExportIntegrityError(f"cannot read export manifest {path}: {exc}") from exc
    try:
        manifest = json.loads(raw)
    except ValueError as exc:
        raise ExportIntegrityError(f"export manifest {path} is not valid JSON: {exc}") from exc
    for key in ("bounds", "files", "universes", "available"):
        if key not in manifest:
            raise ExportIntegrityError(f"export manifest has no {key!r}")
    return manifest, _sha256(raw)


def read_bars_verified(bars_dir, manifest: dict, symbol: str) -> list[dict]:
    """The symbol's bars, after checking the file's sha256 against the manifest,
    strictly ascending days, and no bar after the manifest's end date."""
    entry = manifest["files"].get(symbol)
    if entry is None:
        raise ExportIntegrityError(f"symbol {symbol!r} is not in the export manifest")
    name = entry["file"]
    if not name or Path(name).name != name:
        raise ExportIntegrityError(f"unsafe bars file name {name!r} for {symbol}")
    path = Path(bars_dir) / name
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ExportIntegrityError(f"cannot read bars file for {symbol}: {exc}") from exc
    if _sha256(raw) != entry["sha256"]:
        raise ExportIntegrityError(f"sha256 mismatch for {symbol} ({name}): file differs from the manifest")
    bars = json.loads(raw)
    if not isinstance(bars, list):
        raise ExportIntegrityError(f"bars file for {symbol} is not a list")
    end = str(manifest["bounds"]["end"])[:10]
    prev = ""
    for b in bars:
        t = b.get("time") if isinstance(b, dict) else None
        if not isinstance(t, str) or len(t) < 10:
            raise ExportIntegrityError(f"{symbol}: a bar has no ISO string time")
        day = t[:10]
        if day <= prev:
            raise ExportIntegrityError(f"{symbol}: bar times are not strictly ascending at {day}")
        if day > end:
            raise ExportIntegrityError(f"{symbol}: bar dated {day} is after the manifest end {end}")
        prev = day
    return bars


def research_universe(manifest: dict) -> tuple[list[str], list[dict], list[str]]:
    """``(symbols, excluded, missing)``: the selected union minus both exclusion
    scopes (``purpose="evidence"``, as ``basket.trade_universe``), restricted to
    symbols the export has; ``missing`` = kept names without bars."""
    kept, excluded = universe_exclusions.filter_symbols(list(manifest["universes"]["selected"]),
                                                        purpose="evidence")
    available = set(manifest["available"])
    symbols = [s for s in kept if s in available]
    missing = [s for s in kept if s not in available]
    return symbols, [{"symbol": e.symbol, "scope": e.scope, "reason": e.reason} for e in excluded], missing


def benchmark_bars(bars_dir, manifest: dict, scoring_horizon: str) -> list[dict] | None:
    """The horizon's relative-strength benchmark proxy bars (hash-verified), or
    None when the horizon has no proxy or the export has no file for it."""
    entry = (manifest.get("benchmarks") or {}).get(scoring_horizon) or {}
    proxy = entry.get("proxy")
    if not proxy or proxy not in manifest["files"]:
        return None
    return read_bars_verified(bars_dir, manifest, proxy)


# ------------------------------------------------------------------------- replay

def aligned_benchmark_fast(bench_days: list[str], bench_bars: list[dict] | None, last_day: str):
    """Same result as ``routers.stock_scan._aligned_benchmark(benchmark, window)``
    (bars on or before the window's last day; None if there are none or the last
    one is not that day) via bisect on the precomputed ascending ``bench_days``."""
    if not bench_bars:
        return None
    k = bisect.bisect_right(bench_days, last_day)
    if k == 0 or bench_days[k - 1] != last_day:
        return None
    return bench_bars[:k]


def forward_r(outcome: str, window_last_close: float, forward_last_close: float, direction: str,
              atr: float, mult_target: float, mult_stop: float) -> float | None:
    """Forward outcome in R (1 R = the stop distance), as the evidence harness's
    ``score_calibration.forward_r``: win +target/stop, loss -1, flat = the signed
    close-to-close move over the stop distance; None when the stop distance <= 0."""
    stop_dist = mult_stop * atr
    if stop_dist <= 0:
        return None
    if outcome == "win":
        return mult_target / mult_stop
    if outcome == "loss":
        return -1.0
    move = forward_last_close - window_last_close
    return (move if direction == "Bullish" else -move) / stop_dist


def outcome_metrics(outcome: str, direction: str, entry: float, exit_close: float, atr: float,
                    mult_target: float, mult_stop: float) -> dict:
    """Gross and net R and forward return in ATR (direction-signed, positive =
    favourable). Net subtracts a round trip, ``2 * COST_PER_LEG * entry``, over the
    stop distance (R) or over the ATR (forward return)."""
    r_gross = forward_r(outcome, entry, exit_close, direction, atr, mult_target, mult_stop)
    if r_gross is None:
        raise ValueError("stop distance must be positive")
    move = exit_close - entry
    fwd_gross = (move if direction == "Bullish" else -move) / atr
    cost = 2 * COST_PER_LEG * entry
    return {"r_gross": r_gross, "r_net": r_gross - cost / (mult_stop * atr),
            "fwd_atr_gross": fwd_gross, "fwd_atr_net": fwd_gross - cost / atr}


def live_weights(card) -> dict:
    """The stock-mode weights this card was scored with (trend, pullback, trigger,
    vol); the event weight must be exactly 0.0 in stock mode."""
    w = (card.explanation or {}).get("weights")
    if not w or w.get("event") != 0.0:
        raise ValueError("card is not a stock-mode card: the event weight must be exactly 0.0")
    return {k: w[k] for k in RULES}


@dataclass
class Counters:
    scored: int = 0
    unmeasured_trend: int = 0
    below_floor: int = 0
    atr_zero: int = 0
    signals: int = 0
    weights: dict | None = None
    weights_consistent: bool = True

    def __add__(self, other: "Counters") -> "Counters":
        consistent = self.weights_consistent and other.weights_consistent
        if self.weights is not None and other.weights is not None and self.weights != other.weights:
            consistent = False
        return Counters(
            self.scored + other.scored, self.unmeasured_trend + other.unmeasured_trend,
            self.below_floor + other.below_floor, self.atr_zero + other.atr_zero,
            self.signals + other.signals,
            self.weights if self.weights is not None else other.weights, consistent)

    def as_dict(self) -> dict:
        return {"scored": self.scored, "unmeasured_trend": self.unmeasured_trend,
                "below_floor": self.below_floor, "atr_zero": self.atr_zero, "signals": self.signals}


@dataclass(frozen=True)
class Signal:
    symbol: str
    horizon: str
    direction: str
    segment: str
    i: int
    date: str
    month: int
    trend: int
    pullback: int
    trigger: int
    vol: int
    live_score: int
    outcome: str
    r_gross: float
    r_net: float
    fwd_atr_gross: float
    fwd_atr_net: float
    entry: float
    atr: float


def _month(day: str) -> int:
    return int(day[:4]) * 12 + int(day[5:7]) - 1


def replay_symbol(symbol: str, bars: list[dict], benchmark: list[dict] | None, horizon: str,
                  direction: str, lo_date: dt.date, hi_date: dt.date, *, segment: str = "",
                  bench_days: list[str] | None = None) -> tuple[list[Signal], Counters]:
    """Signals of one symbol in ONE segment window ``[lo_date, hi_date]``.

    A bar i is a candidate only if ``i >= WARMUP_BARS``, it has a full forward
    window (``i + n_days <= len(bars) - 1``), its date is in the window and the
    date of bar ``i + n_days`` is still ``<= hi_date``. Greedy per symbol: the
    first candidate is scored; a floor-passing bar with ATR > 0 is a signal and
    occupies its window (the next one considered is ``i + n_days``); any other
    bar advances by one. Selection depends on bars up to i only.
    """
    cfg = load_backtest_cfg(horizon)
    n = int(cfg["n_days"])
    period = int(cfg["atr_period"])
    mult_t, mult_s = float(cfg["atr_mult_target"]), float(cfg["atr_mult_stop"])
    min_trend = load_direction_conviction_min_trend(direction, horizon)
    days = [_day(b) for b in bars]
    if benchmark and bench_days is None:
        bench_days = [_day(b) for b in benchmark]
    first = max(WARMUP_BARS, bisect.bisect_left(days, lo_date.isoformat()))
    last = min(len(bars) - 1 - n, bisect.bisect_right(days, hi_date.isoformat()) - 1 - n)
    out: list[Signal] = []
    c = Counters()
    i = first
    while i <= last:
        window = bars[i - WINDOW_BARS + 1:i + 1]
        card = score_stock(
            symbol=_SYMBOL, direction=direction, horizon=horizon, bars=window,
            scoring_mode=SCORING_MODE, regime_signal=None, regime_gate=None, fundamentals=None,
            fundamentals_gate=None, overrides=None,
            benchmark_candles=aligned_benchmark_fast(bench_days, benchmark, days[i]) if benchmark else None,
        )
        c.scored += 1
        w = live_weights(card)
        if c.weights is None:
            c.weights = w
        elif w != c.weights:
            c.weights_consistent = False
        drop = _direction_conviction_drop(_SYMBOL, card, min_trend, direction, horizon)
        if drop is not None:
            if drop["reason"].startswith("direction_conviction_unmeasured"):
                c.unmeasured_trend += 1
            else:
                c.below_floor += 1
            i += 1
            continue
        # _atr reads only the last `period` true ranges: the trailing slice is
        # the same numbers as bars[:i+1] without the quadratic copy.
        atr = _atr(bars[max(0, i - period):i + 1], period)
        if atr <= 0:
            c.atr_zero += 1
            i += 1
            continue
        entry = float(bars[i]["close"])
        outcome = evaluate_fire(bars[i:i + 1], bars[i + 1:i + 1 + n], direction=direction, atr=atr,
                                atr_mult_target=mult_t, atr_mult_stop=mult_s)
        m = outcome_metrics(outcome, direction, entry, float(bars[i + n]["close"]), atr, mult_t, mult_s)
        scores = {r.name: int(r.score) for r in card.rules}
        out.append(Signal(
            symbol=symbol, horizon=horizon, direction=direction, segment=segment, i=i, date=days[i],
            month=_month(days[i]), trend=scores["trend"], pullback=scores["pullback"],
            trigger=scores["trigger"], vol=scores["vol"], live_score=int(card.score), outcome=outcome,
            r_gross=m["r_gross"], r_net=m["r_net"], fwd_atr_gross=m["fwd_atr_gross"],
            fwd_atr_net=m["fwd_atr_net"], entry=entry, atr=float(atr)))
        c.signals += 1
        i += n
    return out, c


# ------------------------------------------------------------------- signal files

_FIELDS = tuple(f.name for f in dataclasses.fields(Signal))
_INT_COLS = ("month", "i", "trend", "pullback", "trigger", "vol", "live_score")
_FLOAT_COLS = ("r_gross", "r_net", "fwd_atr_gross", "fwd_atr_net", "entry", "atr")


def write_signal_file(path, signals: list[Signal]) -> str:
    """Gzip JSON lines (fixed key order, ``mtime=0``, no embedded file name), so
    the same signals always give the same bytes. Returns the file's sha256."""
    lines = [json.dumps({k: getattr(s, k) for k in _FIELDS}, separators=(",", ":"), allow_nan=False)
             for s in signals]
    data = ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0) as gz:
        gz.write(data)
    payload = buf.getvalue()
    Path(path).write_bytes(payload)
    return _sha256(payload)


def read_signal_file(path) -> dict[str, np.ndarray]:
    """Columnar view of a signal file."""
    rows = [json.loads(line) for line in gzip.decompress(Path(path).read_bytes()).decode("utf-8").splitlines()
            if line]
    cols: dict[str, np.ndarray] = {}
    for name in _FIELDS:
        values = [r[name] for r in rows]
        if name in _INT_COLS:
            cols[name] = np.array(values, dtype=np.int64)
        elif name in _FLOAT_COLS:
            cols[name] = np.array(values, dtype=np.float64)
        else:
            cols[name] = np.array(values, dtype=str)
    return cols


# ----------------------------------------------------------------- build_signals

# Per-process benchmark cache: (bars_dir, export manifest sha, horizon) -> (bars, days) | None.
_BENCH_CACHE: dict[tuple, tuple[list[dict], list[str]] | None] = {}


def _bench(bars_dir, manifest: dict, manifest_sha: str, horizon: str):
    key = (str(bars_dir), manifest_sha, horizon)
    if key not in _BENCH_CACHE:
        b = benchmark_bars(bars_dir, manifest, horizon)
        _BENCH_CACHE[key] = (b, [_day(x) for x in b]) if b else None
    return _BENCH_CACHE[key]


def _symbol_task(args):
    """One symbol across every requested segment, horizon and direction. Reads
    and hash-verifies its own bars file (and the benchmark proxies)."""
    bars_dir, manifest, manifest_sha, symbol, jobs = args
    bars = read_bars_verified(bars_dir, manifest, symbol)
    out = {}
    for horizon in SCORING_HORIZONS:
        bench = _bench(bars_dir, manifest, manifest_sha, horizon)
        for direction in DIRECTIONS:
            for segment, lo, hi in jobs:
                out[(segment, horizon, direction)] = replay_symbol(
                    symbol, bars, bench[0] if bench else None, horizon, direction, lo, hi,
                    segment=segment, bench_days=bench[1] if bench else None)
    return symbol, out


def _head(bars_dir, manifest: dict, symbol: str) -> str | None:
    """ISO date of bar index WARMUP_BARS (None when the symbol is too short)."""
    bars = read_bars_verified(bars_dir, manifest, symbol)
    return _day(bars[WARMUP_BARS]) if len(bars) > WARMUP_BARS else None


def build_signals(bars_dir, out_dir, *, segments=("TRAIN", "VALIDATION", "RECENT"),
                  include_holdout: bool = False, workers: int = 1, segment_overrides: dict | None = None,
                  provenance: dict | None = None, progress: Callable[[int, int], None] | None = None) -> dict:
    """Replay the whole universe and write the signal files plus
    ``signals_manifest.json`` into the NEW directory ``out_dir``. Returns the manifest.

    HOLDOUT is replayed and written (``<out_dir>/holdout/signals_holdout.jsonl.gz``)
    only when ``include_holdout`` is True; otherwise no HOLDOUT bar is scored and no
    holdout directory is created. ``segment_overrides`` ({name: (date, date)}) exists
    for tests with short synthetic histories.
    """
    out_dir = Path(out_dir)
    if out_dir.exists():
        raise FileExistsError(f"output directory must not exist: {out_dir}")
    wanted = list(dict.fromkeys(segments))
    for s in wanted:
        if s == "HOLDOUT":
            raise ValueError("HOLDOUT is built only with include_holdout=True, not through segments")
        if s not in SEGMENT_NAMES:
            raise ValueError(f"unknown segment {s!r}; expected one of {SEGMENT_NAMES[1:]}")
    overrides = dict(segment_overrides or {})
    for s in overrides:
        if s not in SEGMENT_NAMES:
            raise ValueError(f"unknown segment {s!r} in segment_overrides")
    run = [s for s in SEGMENT_NAMES if s in wanted or (s == "HOLDOUT" and include_holdout)]

    manifest, manifest_sha = load_manifest(bars_dir)
    symbols, excluded, missing = research_universe(manifest)
    symbols = sorted(set(symbols))
    heads = {s: _head(bars_dir, manifest, s) for s in symbols}
    short = [s for s in symbols if heads[s] is None]
    scorable = [s for s in symbols if heads[s] is not None]
    if not scorable:
        raise ExportIntegrityError(f"no universe symbol has more than {WARMUP_BARS} bars")
    first_scorable = dt.date.fromisoformat(min(heads[s] for s in scorable))
    data_end = dt.date.fromisoformat(str(manifest["bounds"]["end"])[:10])
    bounds = segment_bounds(first_scorable, data_end)
    bounds.update({k: (v[0], v[1]) for k, v in overrides.items()})

    jobs = [(s, bounds[s][0], bounds[s][1]) for s in run]
    _BENCH_CACHE.clear()
    tasks = [(bars_dir, manifest, manifest_sha, s, jobs) for s in scorable]
    results: dict[str, dict] = {}
    if workers > 1 and len(tasks) > 1:
        with concurrent.futures.ProcessPoolExecutor(max_workers=min(workers, len(tasks))) as pool:
            for done, (sym, res) in enumerate(pool.map(_symbol_task, tasks), 1):
                results[sym] = res
                if progress:
                    progress(done, len(tasks))
    else:
        for done, task in enumerate(tasks, 1):
            sym, res = _symbol_task(task)
            results[sym] = res
            if progress:
                progress(done, len(tasks))

    by_segment: dict[str, list[Signal]] = {s: [] for s in run}
    counters: dict[str, dict] = {}
    weights: dict[str, dict | None] = {h: None for h in SCORING_HORIZONS}
    for segment in run:
        for horizon in SCORING_HORIZONS:
            for direction in DIRECTIONS:
                total = Counters()
                for sym in scorable:
                    sigs, c = results[sym][(segment, horizon, direction)]
                    by_segment[segment].extend(sigs)
                    total = total + c
                if not total.weights_consistent:
                    raise RuntimeError(f"live weights differ between cards ({horizon} {direction} {segment})")
                if total.weights is not None:
                    if weights[horizon] is not None and weights[horizon] != total.weights:
                        raise RuntimeError(f"live weights differ between cards ({horizon})")
                    weights[horizon] = total.weights
                counters[f"{horizon}|{direction}|{segment}"] = total.as_dict()

    barriers, floors = {}, {}
    for horizon in SCORING_HORIZONS:
        cfg = load_backtest_cfg(horizon)
        barriers[horizon] = {k: cfg[k] for k in ("n_days", "atr_period", "atr_mult_target", "atr_mult_stop")}
        floors[horizon] = {d: load_direction_conviction_min_trend(d, horizon) for d in DIRECTIONS}

    out_dir.mkdir(parents=True, exist_ok=False)
    files: dict[str, dict] = {}
    holdout_file = None
    effective: dict[str, dict] = {}
    for segment in run:
        sigs = by_segment[segment]
        name = f"signals_{segment.lower()}.jsonl.gz"
        if segment == "HOLDOUT":
            (out_dir / "holdout").mkdir()
            rel = f"holdout/{name}"
            holdout_file = {"file": rel, "rows": len(sigs), "sha256": write_signal_file(out_dir / rel, sigs)}
        else:
            files[segment] = {"file": name, "rows": len(sigs), "sha256": write_signal_file(out_dir / name, sigs)}
        effective[segment] = {
            h: {"first": min((s.date for s in sigs if s.horizon == h), default=None),
                "last": max((s.date for s in sigs if s.horizon == h), default=None)}
            for h in SCORING_HORIZONS}

    result = {
        "schema": SCHEMA,
        "export_manifest_sha256": manifest_sha,
        "bounds": manifest["bounds"],
        "universe": {"symbols": symbols, "excluded": excluded, "missing": missing, "short_symbols": short},
        "first_scorable_date": first_scorable.isoformat(),
        "data_end": data_end.isoformat(),
        "segments": {k: [v[0].isoformat(), v[1].isoformat()] for k, v in bounds.items()},
        "effective_signal_dates": effective,
        "files": files,
        "counters": counters,
        "weights": weights,
        "barriers": barriers,
        "floors": floors,
        "cost_per_leg": COST_PER_LEG,
        "scoring_mode": SCORING_MODE,
        "warmup_bars": WARMUP_BARS,
        "window_bars": WINDOW_BARS,
        "rules": list(RULES),
        "provenance": provenance if provenance is not None else {},
        "python": sys.version.split()[0],
        "numpy": np.__version__,
    }
    if holdout_file is not None:
        result["holdout_file"] = holdout_file
    payload = (json.dumps(result, sort_keys=True, indent=1, ensure_ascii=False, allow_nan=False) + "\n")
    (out_dir / "signals_manifest.json").write_bytes(payload.encode("utf-8"))
    return result
