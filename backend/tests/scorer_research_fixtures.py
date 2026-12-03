"""Synthetic signals directories for the scorer_research tests (no test functions here).

``build_signals_dir`` writes what ``signals.build_signals`` would write, without running
the scorer: hand-built ``Signal`` objects go through ``signals.write_signal_file`` and the
manifest has exactly the keys ``build_signals`` produces (``files``, ``holdout_file``,
``segments``, ``weights``, ``provenance``, ...). A planted effect makes the live weights
discriminate: the outcome follows the trend rule score (times ``sign``), so reports are not
trivial; the HOLDOUT file can carry a different (e.g. opposite) effect, which makes it
distinguishable from the other segments.

Used by ``test_scorer_research_record.py`` and meant to be reused by the CLI tests.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

import numpy as np

from app.services.scorer_research import signals as sg

# The protocol's live stock-mode weights (event weight 0, renormalised).
LIVE_WEIGHTS = {
    "Swing": {"trend": 0.353, "pullback": 0.235, "trigger": 0.294, "vol": 0.118},
    "Position": {"trend": 0.375, "pullback": 0.25, "trigger": 0.25, "vol": 0.125},
}
CODE_SHA = "a" * 64
EXPORT_SHA = "e" * 64
HOLDOUT_REL = "holdout/signals_holdout.jsonl.gz"

# 46-month TRAIN and VALIDATION (protocol dates); short RECENT and HOLDOUT to keep tests quick.
SEGMENT_DATES = {
    "HOLDOUT": ("2013-07-01", "2016-12-31"),
    "TRAIN": ("2017-03-01", "2020-12-31"),
    "VALIDATION": ("2021-03-01", "2024-12-31"),
    "RECENT": ("2025-03-01", "2026-10-30"),
}


def _months(lo: str, hi: str) -> list[int]:
    a, b = dt.date.fromisoformat(lo), dt.date.fromisoformat(hi)
    return list(range(a.year * 12 + a.month - 1, b.year * 12 + b.month))


def make_rows(segment: str, horizons, *, lo: str, hi: str, seed: int, per_month: int = 48,
              sign: float = 1.0, strength: float = 0.8, noise: float = 0.6,
              n_symbols: int = 30) -> list[sg.Signal]:
    """Signals for every (horizon, direction, month) of the window; the outcome follows
    the trend rule score times ``sign * strength`` plus noise."""
    rng = np.random.default_rng(seed)
    rows: list[sg.Signal] = []
    for h in horizons:
        w = LIVE_WEIGHTS[h]
        for d in sg.DIRECTIONS:
            for mk in _months(lo, hi):
                year, mon = mk // 12, mk % 12 + 1
                scores = rng.integers(0, 101, size=(per_month, 4))
                r = sign * strength * (scores[:, 0] - 50) / 29.0 + noise * rng.standard_normal(per_month)
                syms = rng.integers(0, n_symbols, size=per_month)
                for j in range(per_month):
                    t, p, g, v = (int(x) for x in scores[j])
                    live = int(round(((t * w["trend"] + p * w["pullback"]) + g * w["trigger"]) + v * w["vol"]))
                    rg = float(r[j])
                    outcome = "win" if rg >= 0.5 else ("loss" if rg <= -0.5 else "flat")
                    rows.append(sg.Signal(
                        symbol="S%02d" % syms[j], horizon=h, direction=d, segment=segment, i=300 + j,
                        date="%04d-%02d-%02d" % (year, mon, 1 + (j % 27)), month=mk, trend=t, pullback=p,
                        trigger=g, vol=v, live_score=live, outcome=outcome, r_gross=rg, r_net=rg - 0.02,
                        fwd_atr_gross=1.5 * rg, fwd_atr_net=1.5 * rg - 0.03, entry=100.0, atr=2.0))
    return rows


def build_signals_dir(dest, *, segments=("TRAIN", "VALIDATION", "RECENT"), with_holdout: bool = True,
                      code_sha256: str | None = CODE_SHA, export_sha256: str = EXPORT_SHA,
                      horizons=("Swing", "Position"), per_month: int = 48, holdout_sign: float = 1.0,
                      holdout_strength: float = 0.8, extra_provenance: dict | None = None) -> dict:
    """Write a signals directory under the NEW directory ``dest`` and return its manifest.

    ``segments``: which non-holdout segments get a file (their manifest entry too);
    ``with_holdout``: write the holdout file and the manifest's ``holdout_file``;
    ``code_sha256``: stamped into ``provenance`` (None leaves it out); ``horizons``: which
    horizons carry rows (weights are always present, as ``build_signals`` writes them).
    """
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=False)
    files: dict = {}
    effective: dict = {}
    counters: dict = {}
    holdout_file = None
    plan = [s for s in ("HOLDOUT", "TRAIN", "VALIDATION", "RECENT")
            if s in segments or (s == "HOLDOUT" and with_holdout)]
    for k, seg in enumerate(plan):
        lo, hi = SEGMENT_DATES[seg]
        rows = make_rows(seg, horizons, lo=lo, hi=hi, seed=100 + k, per_month=per_month,
                         sign=holdout_sign if seg == "HOLDOUT" else 1.0,
                         strength=holdout_strength if seg == "HOLDOUT" else 0.8)
        name = f"signals_{seg.lower()}.jsonl.gz"
        if seg == "HOLDOUT":
            (dest / "holdout").mkdir()
            holdout_file = {"file": HOLDOUT_REL, "rows": len(rows),
                            "sha256": sg.write_signal_file(dest / HOLDOUT_REL, rows)}
        else:
            files[seg] = {"file": name, "rows": len(rows), "sha256": sg.write_signal_file(dest / name, rows)}
        effective[seg] = {h: {"first": min((s.date for s in rows if s.horizon == h), default=None),
                              "last": max((s.date for s in rows if s.horizon == h), default=None)}
                          for h in sg.SCORING_HORIZONS}
        for h in sg.SCORING_HORIZONS:
            for d in sg.DIRECTIONS:
                n = sum(1 for s in rows if s.horizon == h and s.direction == d)
                counters[f"{h}|{d}|{seg}"] = {"scored": n * 3, "unmeasured_trend": 0, "below_floor": n,
                                              "atr_zero": 0, "signals": n}
    provenance = dict(extra_provenance or {})
    if code_sha256 is not None:
        provenance["code_sha256"] = code_sha256
    manifest = {
        "schema": sg.SCHEMA,
        "export_manifest_sha256": export_sha256,
        "bounds": {"start": "2009-10-01", "end": "2026-10-30"},
        "universe": {"symbols": ["AAA", "BBB", "CCC"],
                     "excluded": [{"symbol": "BCB", "scope": "scan", "reason": "ended feed"},
                                  {"symbol": "ANSS", "scope": "evidence", "reason": "mixed basis"}],
                     "missing": ["ZZZ"], "short_symbols": ["NEW"]},
        "first_scorable_date": SEGMENT_DATES["HOLDOUT"][0],
        "data_end": "2026-10-30",
        "segments": {k: list(v) for k, v in SEGMENT_DATES.items()},
        "effective_signal_dates": effective,
        "files": files,
        "counters": counters,
        "weights": {h: dict(LIVE_WEIGHTS[h]) for h in sg.SCORING_HORIZONS},
        "barriers": {"Swing": {"n_days": 10, "atr_period": 14, "atr_mult_target": 3.0, "atr_mult_stop": 1.5},
                     "Position": {"n_days": 40, "atr_period": 14, "atr_mult_target": 2.5, "atr_mult_stop": 1.5}},
        "floors": {"Swing": {"Bullish": 30, "Bearish": 30}, "Position": {"Bullish": 40, "Bearish": 40}},
        "cost_per_leg": sg.COST_PER_LEG,
        "scoring_mode": sg.SCORING_MODE,
        "warmup_bars": sg.WARMUP_BARS,
        "window_bars": sg.WINDOW_BARS,
        "rules": list(sg.RULES),
        "provenance": provenance,
        "python": "3.11.9",
        "numpy": np.__version__,
    }
    if holdout_file is not None:
        manifest["holdout_file"] = holdout_file
    payload = json.dumps(manifest, sort_keys=True, indent=1, ensure_ascii=False, allow_nan=False) + "\n"
    (dest / "signals_manifest.json").write_bytes(payload.encode("utf-8"))
    return manifest


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def rewrite_manifest(signals_dir, mutate) -> str:
    """Apply ``mutate(manifest_dict)`` to the signals manifest, rewrite it in the same
    format and return its new sha256."""
    path = Path(signals_dir) / "signals_manifest.json"
    m = json.loads(path.read_bytes())
    mutate(m)
    raw = (json.dumps(m, sort_keys=True, indent=1, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    path.write_bytes(raw)
    return sha256_bytes(raw)


def rewrite_json(path, mutate) -> str:
    """Same for any JSON file written by the script (sorted keys, indent 1, LF)."""
    path = Path(path)
    obj = json.loads(path.read_bytes())
    mutate(obj)
    raw = (json.dumps(obj, sort_keys=True, indent=1, allow_nan=False) + "\n").encode("utf-8")
    path.write_bytes(raw)
    return sha256_bytes(raw)


__all__ = ["build_signals_dir", "make_rows", "rewrite_manifest", "rewrite_json", "sha256_bytes",
           "LIVE_WEIGHTS", "CODE_SHA", "EXPORT_SHA", "HOLDOUT_REL", "SEGMENT_DATES"]
