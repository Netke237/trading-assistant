"""STOCKS-HORIZON-T3 ticket 08b: scorer_research signals (export reader, replay,
floors, per-segment de-overlap, outcomes, signal files).

Synthetic and fixture bars only: seeded random walks with business-day dates, and
tests/fixtures/*_candles.json. No database, no real data.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import gzip
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pytest

from app.routers.stock_scan import _aligned_benchmark, _direction_conviction_drop
from app.scoring import stock_scorer
from app.scoring.signal_confidence import evaluate_fire, load_backtest_cfg
from app.scoring.stock_scorer import _atr, score_stock
from app.services import walk_forward
from app.services.config_loader import load_direction_conviction_min_trend
from app.services.scorer_research import signals as sg

REPO = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures"
SYM = "TUNE"


# --------------------------------------------------------------------------- data

def make_bars(seed: int, n: int, start: dt.date = dt.date(2020, 1, 1), *, sigma: float = 0.012,
              amp: float = 0.003, period: int = 170) -> list[dict]:
    """Seeded random walk with a slow drift cycle (so both directions get setups),
    business-day dates, fixture layout, values rounded so JSON round-trips exactly."""
    rng = np.random.default_rng(seed)
    days: list[dt.date] = []
    d = start
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d += dt.timedelta(days=1)
    t = np.arange(n)
    r = amp * np.sin(2 * np.pi * t / period + rng.uniform(0, 6.28)) + sigma * rng.standard_normal(n)
    c = 100 * np.exp(np.cumsum(r))
    o = np.concatenate([[100.0], c[:-1]]) * (1 + 0.002 * rng.standard_normal(n))
    hi = np.maximum(o, c) * (1 + np.abs(0.004 * rng.standard_normal(n)))
    lo = np.minimum(o, c) * (1 - np.abs(0.004 * rng.standard_normal(n)))
    vol = 1e6 * (1 + np.abs(rng.standard_normal(n)))
    return [{"time": days[i].isoformat(), "open": round(float(o[i]), 4), "high": round(float(hi[i]), 4),
             "low": round(float(lo[i]), 4), "close": round(float(c[i]), 4), "volume": int(vol[i])}
            for i in range(n)]


_CACHE: dict = {}


def cached_bars(seed: int, n: int, start: dt.date = dt.date(2020, 1, 1)) -> list[dict]:
    key = (seed, n, start)
    if key not in _CACHE:
        _CACHE[key] = make_bars(seed, n, start)
    return _CACHE[key]


def _day(bar: dict) -> str:
    return bar["time"][:10]


def _horizon_n(horizon: str) -> int:
    return int(load_backtest_cfg(horizon)["n_days"])


def _json_payload(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                       separators=(",", ":")) + "\n").encode("utf-8")


def write_export(root: Path, bars_by_symbol: dict[str, list[dict]], *, selected: list[str],
                 benchmarks: dict | None = None, end: str | None = None) -> Path:
    """The export_tuning_bars file layout: <SYM>_candles.json + manifest.json."""
    root.mkdir(parents=True)
    files = {}
    for symbol, series in sorted(bars_by_symbol.items()):
        payload = _json_payload(series)
        name = f"{symbol}_candles.json"
        (root / name).write_bytes(payload)
        files[symbol] = {"file": name, "sha256": hashlib.sha256(payload).hexdigest(),
                         "count": len(series), "first": series[0]["time"], "last": series[-1]["time"]}
    last = max(s[-1]["time"] for s in bars_by_symbol.values())
    manifest = {"schema": 1, "bounds": {"start": "2009-01-01", "end": end or last, "end_inclusive": True},
                "universes": {"selected": selected, "trade": selected, "fire": selected},
                "benchmarks": benchmarks if benchmarks is not None else {},
                "available": sorted(bars_by_symbol), "files": files, "provenance": {}}
    (root / "manifest.json").write_bytes(_json_payload(manifest))
    return root


BENCH_MAP = {"Swing": {"name": "NDX", "proxy": "QQQ"}, "Position": {"name": "SPX", "proxy": "SPY"}}


# ------------------------------------------------------------- constants / segments

def test_constants_and_warmup_pin():
    assert sg.WARMUP_BARS == walk_forward.WARMUP_BARS == 260
    assert sg.SCORING_HORIZONS == ("Swing", "Position")
    assert sg.DIRECTIONS == ("Bullish", "Bearish")
    assert sg.WINDOW_BARS == 120
    assert sg.COST_PER_LEG == 0.002
    assert sg.SCORING_MODE == "stock"
    assert sg.RULES == ("trend", "pullback", "trigger", "vol")
    assert sg.SEGMENT_NAMES == ("HOLDOUT", "TRAIN", "VALIDATION", "RECENT")


def test_segment_bounds_are_the_protocol_dates():
    b = sg.segment_bounds(dt.date(2010, 11, 3), dt.date(2026, 11, 13))
    assert b == {
        "HOLDOUT": (dt.date(2010, 11, 3), dt.date(2016, 12, 31)),
        "TRAIN": (dt.date(2017, 3, 1), dt.date(2020, 12, 31)),
        "VALIDATION": (dt.date(2021, 3, 1), dt.date(2024, 12, 31)),
        "RECENT": (dt.date(2025, 3, 1), dt.date(2026, 11, 13)),
    }


# ------------------------------------------------------------------ export reading

@pytest.fixture()
def export(tmp_path):
    a, b = cached_bars(11, 300), cached_bars(12, 300)
    spy = cached_bars(13, 300)
    root = write_export(tmp_path / "exp", {"AAA": a, "BBB": b, "SPY": spy},
                        selected=["AAA", "BBB", "AVB", "BIIB", "CCC", "SPY"],
                        benchmarks={"Swing": {"name": "NDX", "proxy": None},
                                    "Position": {"name": "SPX", "proxy": "SPY"}})
    return root


def test_manifest_sha_is_of_the_raw_bytes(export):
    manifest, digest = sg.load_manifest(export)
    assert digest == hashlib.sha256((export / "manifest.json").read_bytes()).hexdigest()
    assert manifest["schema"] == 1 and "AAA" in manifest["files"]


def test_verified_read_returns_the_bars(export):
    manifest, _ = sg.load_manifest(export)
    assert sg.read_bars_verified(export, manifest, "AAA") == cached_bars(11, 300)


def test_tampered_bars_file_is_a_hard_stop(export):
    manifest, _ = sg.load_manifest(export)
    path = export / manifest["files"]["AAA"]["file"]
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(sg.ExportIntegrityError, match="sha256"):
        sg.read_bars_verified(export, manifest, "AAA")
    # other files are unaffected
    assert sg.read_bars_verified(export, manifest, "BBB")


def test_symbol_not_in_manifest_raises(export):
    manifest, _ = sg.load_manifest(export)
    with pytest.raises(sg.ExportIntegrityError, match="not in"):
        sg.read_bars_verified(export, manifest, "ZZZ")


def test_missing_bars_file_raises_integrity_error(export):
    manifest, _ = sg.load_manifest(export)
    (export / manifest["files"]["BBB"]["file"]).unlink()
    with pytest.raises(sg.ExportIntegrityError):
        sg.read_bars_verified(export, manifest, "BBB")


def test_non_ascending_times_raise(tmp_path):
    bars = [dict(b) for b in cached_bars(11, 50)]
    bars[10], bars[11] = bars[11], bars[10]
    root = write_export(tmp_path / "bad", {"AAA": bars}, selected=["AAA"])
    manifest, _ = sg.load_manifest(root)
    with pytest.raises(sg.ExportIntegrityError, match="ascending"):
        sg.read_bars_verified(root, manifest, "AAA")


def test_duplicate_times_raise(tmp_path):
    bars = [dict(b) for b in cached_bars(11, 50)]
    bars[11] = dict(bars[10])
    root = write_export(tmp_path / "dup", {"AAA": bars}, selected=["AAA"])
    manifest, _ = sg.load_manifest(root)
    with pytest.raises(sg.ExportIntegrityError, match="ascending"):
        sg.read_bars_verified(root, manifest, "AAA")


def test_bar_after_manifest_end_raises(tmp_path):
    bars = cached_bars(11, 50)
    root = write_export(tmp_path / "late", {"AAA": bars}, selected=["AAA"], end=bars[-5]["time"])
    manifest, _ = sg.load_manifest(root)
    with pytest.raises(sg.ExportIntegrityError, match="end"):
        sg.read_bars_verified(root, manifest, "AAA")


def test_research_universe_applies_both_exclusion_scopes_and_lists_missing(export):
    manifest, _ = sg.load_manifest(export)
    symbols, excluded, missing = sg.research_universe(manifest)
    assert symbols == ["AAA", "BBB", "SPY"]
    assert {e["symbol"]: e["scope"] for e in excluded} == {"AVB": "scan", "BIIB": "evidence"}
    assert all(set(e) == {"symbol", "scope", "reason"} and e["reason"] for e in excluded)
    assert missing == ["CCC"]


def test_benchmark_bars_by_proxy_hash_verified(export):
    manifest, _ = sg.load_manifest(export)
    assert sg.benchmark_bars(export, manifest, "Position") == cached_bars(13, 300)
    assert sg.benchmark_bars(export, manifest, "Swing") is None          # no proxy
    manifest["benchmarks"]["Swing"]["proxy"] = "QQQ"                       # proxy not in the export
    assert sg.benchmark_bars(export, manifest, "Swing") is None
    path = export / manifest["files"]["SPY"]["file"]
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(sg.ExportIntegrityError):
        sg.benchmark_bars(export, manifest, "Position")


# --------------------------------------------------------- benchmark alignment parity

def test_aligned_benchmark_fast_equals_the_scan_helper_on_the_spy_fixture():
    spy = json.loads((FIXTURES / "SPY_candles.json").read_text(encoding="utf-8"))
    del spy[100]                                    # a day the benchmark lacks
    days = [_day(b) for b in spy]
    lacking = json.loads((FIXTURES / "SPY_candles.json").read_text(encoding="utf-8"))[100]["time"][:10]
    ends = ["2024-04-29", spy[0]["time"], spy[1]["time"], lacking, spy[99]["time"], spy[100]["time"],
            spy[-2]["time"], spy[-1]["time"], "2025-05-01", "2030-01-01", "2024-05-04", "1999-01-01"]
    for last in ends:
        window = [{"time": "2020-01-01"}, {"time": last}]
        want = _aligned_benchmark(spy, window)
        got = sg.aligned_benchmark_fast(days, spy, last[:10])
        assert got == want, last
    assert _aligned_benchmark(spy, [{"time": lacking}]) is None
    assert sg.aligned_benchmark_fast(days, spy, lacking) is None
    assert sg.aligned_benchmark_fast([], [], "2024-05-01") is None


# ------------------------------------------------------------------- R conversion

def _score_calibration():
    sys.path.insert(0, str(REPO / "scripts"))
    from evidence import score_calibration
    return score_calibration


def test_forward_r_matches_the_evidence_harness_on_a_grid():
    ref = _score_calibration().forward_r
    for direction in ("Bullish", "Bearish"):
        for outcome in ("win", "loss", "flat"):
            for close0, closen in ((100.0, 104.0), (100.0, 97.5), (100.0, 100.0)):
                for atr in (2.0, 0.75, 0.0):
                    for mt, ms in ((3.0, 1.5), (2.5, 1.5), (2.0, 2.0)):
                        want = ref(outcome, [{"close": close0}], [{"close": closen}], direction=direction,
                                   atr=atr, atr_mult_target=mt, atr_mult_stop=ms)
                        got = sg.forward_r(outcome, close0, closen, direction, atr, mt, ms)
                        assert got == want


def test_forward_r_hand_cases():
    assert sg.forward_r("win", 100, 110, "Bullish", 2.0, 3.0, 1.5) == 2.0
    assert sg.forward_r("loss", 100, 90, "Bullish", 2.0, 3.0, 1.5) == -1.0
    assert sg.forward_r("flat", 100, 103, "Bullish", 2.0, 3.0, 1.5) == 1.0
    assert sg.forward_r("flat", 100, 103, "Bearish", 2.0, 3.0, 1.5) == -1.0
    assert sg.forward_r("flat", 100, 97, "Bearish", 2.0, 3.0, 1.5) == 1.0
    assert sg.forward_r("win", 100, 90, "Bearish", 2.0, 2.5, 1.5) == pytest.approx(2.5 / 1.5)
    assert sg.forward_r("win", 100, 110, "Bullish", 0.0, 3.0, 1.5) is None


def test_outcome_metrics_costs_by_hand():
    # entry 100, ATR 2, stop 1.5 ATR (3.0): round trip 2 * 0.002 * 100 = 0.4 -> 0.4/3 R, 0.4/2 ATR
    cost_r, cost_atr = 0.4 / 3.0, 0.4 / 2.0
    m = sg.outcome_metrics("win", "Bullish", 100.0, 110.0, 2.0, 3.0, 1.5)
    assert m["r_gross"] == 2.0 and m["r_net"] == pytest.approx(2.0 - cost_r)
    assert m["fwd_atr_gross"] == 5.0 and m["fwd_atr_net"] == pytest.approx(5.0 - cost_atr)
    # Bearish flat, price fell 3: favourable +3 -> +1.0 R, +1.5 ATR
    m = sg.outcome_metrics("flat", "Bearish", 100.0, 97.0, 2.0, 3.0, 1.5)
    assert m["r_gross"] == 1.0 and m["r_net"] == pytest.approx(1.0 - cost_r)
    assert m["fwd_atr_gross"] == 1.5 and m["fwd_atr_net"] == pytest.approx(1.5 - cost_atr)
    # Bearish loss, price rose 10: -1 R, forward return negative
    m = sg.outcome_metrics("loss", "Bearish", 100.0, 110.0, 2.0, 3.0, 1.5)
    assert m["r_gross"] == -1.0 and m["r_net"] == pytest.approx(-1.0 - cost_r)
    assert m["fwd_atr_gross"] == -5.0 and m["fwd_atr_net"] == pytest.approx(-5.0 - cost_atr)


# ------------------------------------------------------------------------- replay

def _oracle(bars, bench, horizon, direction, lo, hi):
    """Independent greedy replay written from the brief, using the same live helpers."""
    cfg = load_backtest_cfg(horizon)
    n, period = int(cfg["n_days"]), int(cfg["atr_period"])
    floor = load_direction_conviction_min_trend(direction, horizon)
    days = [_day(b) for b in bars]
    cands = [i for i in range(len(bars))
             if i >= 260 and i + n <= len(bars) - 1 and lo.isoformat() <= days[i] <= hi.isoformat()
             and days[i + n] <= hi.isoformat()]
    out, c = [], dict(scored=0, unmeasured_trend=0, below_floor=0, atr_zero=0, signals=0)
    k = 0
    while k < len(cands):
        i = cands[k]
        window = bars[i - 119:i + 1]
        card = score_stock(symbol=SYM, direction=direction, horizon=horizon, bars=window,
                           scoring_mode="stock", regime_signal=None, regime_gate=None, fundamentals=None,
                           fundamentals_gate=None, overrides=None,
                           benchmark_candles=_aligned_benchmark(bench, window))
        c["scored"] += 1
        drop = _direction_conviction_drop(SYM, card, floor, direction, horizon)
        atr = _atr(bars[:i + 1], period)
        if drop is not None:
            c["unmeasured_trend" if drop["reason"].startswith("direction_conviction_unmeasured") else "below_floor"] += 1
            k += 1
        elif atr <= 0:
            c["atr_zero"] += 1
            k += 1
        else:
            c["signals"] += 1
            out.append((i, card, atr))
            while k < len(cands) and cands[k] < i + n:
                k += 1
    return out, c


@pytest.fixture(scope="module")
def series():
    bars = cached_bars(21, 700)
    bench = cached_bars(22, 700)
    return bars, bench


def _bounds(bars, a, b):
    return dt.date.fromisoformat(_day(bars[a])), dt.date.fromisoformat(_day(bars[b]))


@pytest.mark.parametrize("horizon", ["Swing", "Position"])
@pytest.mark.parametrize("direction", ["Bullish", "Bearish"])
def test_replay_matches_an_independent_oracle_and_the_live_scorer(series, horizon, direction):
    bars, bench = series
    lo, hi = _bounds(bars, 300, 470)
    sigs, counters = sg.replay_symbol(SYM, bars, bench, horizon, direction, lo, hi, segment="TRAIN")
    want, wc = _oracle(bars, bench, horizon, direction, lo, hi)
    assert sigs, "synthetic series must produce signals"
    assert [s.i for s in sigs] == [i for i, _, _ in want]
    assert (counters.scored, counters.unmeasured_trend, counters.below_floor, counters.atr_zero,
            counters.signals) == (wc["scored"], wc["unmeasured_trend"], wc["below_floor"],
                                  wc["atr_zero"], wc["signals"])
    cfg = load_backtest_cfg(horizon)
    n = int(cfg["n_days"])
    weights = stock_scorer._horizon_cfg(horizon)["weights"]
    norm = dict(weights)
    norm["event"] = 0.0
    total = sum(norm.values())
    norm = {k: v / total for k, v in norm.items()}
    for s, (i, card, atr) in zip(sigs, want):
        scores = {r.name: r.score for r in card.rules}
        assert (s.trend, s.pullback, s.trigger, s.vol) == (scores["trend"], scores["pullback"],
                                                           scores["trigger"], scores["vol"])
        assert s.live_score == card.score
        # stored rule scores x live stock-mode weights reproduce card.score exactly, live order
        raw = ((s.trend * norm["trend"] + s.pullback * norm["pullback"]) + s.trigger * norm["trigger"]) \
            + s.vol * norm["vol"]
        assert round(raw) == card.score
        assert s.atr == atr and s.entry == bars[i]["close"]
        assert (s.symbol, s.horizon, s.direction, s.segment) == (SYM, horizon, direction, "TRAIN")
        assert s.date == _day(bars[i])
        d = dt.date.fromisoformat(s.date)
        assert s.month == d.year * 12 + d.month - 1
        # the stored outcome is evaluate_fire on the next n bars
        outcome = evaluate_fire(bars[i:i + 1], bars[i + 1:i + 1 + n], direction=direction, atr=atr,
                                atr_mult_target=float(cfg["atr_mult_target"]),
                                atr_mult_stop=float(cfg["atr_mult_stop"]))
        assert s.outcome == outcome
        # floor parity: a signal's trend is at or above the live floor
        assert s.trend >= load_direction_conviction_min_trend(direction, horizon)
    for a, b in zip(sigs, sigs[1:]):
        assert b.i - a.i >= n                                    # de-overlap spacing


def test_atr_slice_equals_the_full_history_atr(series):
    bars, _ = series
    for i in (260, 300, 450, 699):
        assert _atr(bars[max(0, i - 14):i + 1], 14) == _atr(bars[:i + 1], 14)


def test_net_costs_and_forward_return_are_stored_per_signal(series):
    bars, bench = series
    lo, hi = _bounds(bars, 300, 470)
    for direction in sg.DIRECTIONS:
        sigs, _ = sg.replay_symbol(SYM, bars, bench, "Swing", direction, lo, hi)
        cfg = load_backtest_cfg("Swing")
        n, ms = int(cfg["n_days"]), float(cfg["atr_mult_stop"])
        sign = 1.0 if direction == "Bullish" else -1.0
        for s in sigs:
            move = bars[s.i + n]["close"] - bars[s.i]["close"]
            assert s.fwd_atr_gross == sign * move / s.atr
            assert s.fwd_atr_net == pytest.approx(s.fwd_atr_gross - 2 * 0.002 * s.entry / s.atr)
            assert s.r_net == pytest.approx(s.r_gross - 2 * 0.002 * s.entry / (ms * s.atr))
            assert s.r_net < s.r_gross


def test_signals_do_not_look_ahead(series):
    bars, bench = series
    lo, hi = _bounds(bars, 300, 560)
    for horizon in sg.SCORING_HORIZONS:
        n = _horizon_n(horizon)
        sigs, _ = sg.replay_symbol(SYM, bars, bench, horizon, "Bullish", lo, hi)
        assert len(sigs) >= 3
        # (a) truncating every bar after i+n leaves the signal at i and all earlier ones unchanged
        for s in (sigs[0], sigs[len(sigs) // 2], sigs[-1]):
            cut, _ = sg.replay_symbol(SYM, bars[:s.i + n + 1], bench, horizon, "Bullish", lo, hi)
            assert cut == [x for x in sigs if x.i <= s.i]
        # (b) changing every bar after i changes neither the selection up to i nor the rule scores at i
        s = sigs[len(sigs) // 2]
        mutated = bars[:s.i + 1] + [dict(b, close=b["close"] * 1.3, high=b["high"] * 1.3, low=b["low"] * 1.3,
                                         open=b["open"] * 1.3) for b in bars[s.i + 1:]]
        again, _ = sg.replay_symbol(SYM, mutated, bench, horizon, "Bullish", lo, hi)
        same = next(x for x in again if x.i == s.i)
        assert (same.trend, same.pullback, same.trigger, same.vol, same.live_score, same.atr, same.entry) == \
               (s.trend, s.pullback, s.trigger, s.vol, s.live_score, s.atr, s.entry)
        assert [x.i for x in again if x.i <= s.i] == [x.i for x in sigs if x.i <= s.i]


def test_segment_membership_and_the_outcome_window_rule(series):
    bars, bench = series
    horizon, direction = "Position", "Bullish"
    n = _horizon_n(horizon)
    lo, _ = _bounds(bars, 320, 320)
    for k in (470, 471, 500):                      # hi = the date of bar k
        hi = dt.date.fromisoformat(_day(bars[k]))
        sigs, c = sg.replay_symbol(SYM, bars, bench, horizon, direction, lo, hi)
        want, wc = _oracle(bars, bench, horizon, direction, lo, hi)
        assert [s.i for s in sigs] == [i for i, _, _ in want]
        assert sigs
        for s in sigs:
            assert lo.isoformat() <= s.date
            assert _day(bars[s.i + n]) <= hi.isoformat()           # the outcome window ends in the segment
            assert s.i + n <= k
        assert c.scored == wc["scored"]
    # moving hi forward one bar admits exactly the bar whose window now fits
    a, _ = sg.replay_symbol(SYM, bars, bench, "Swing", "Bearish", lo, dt.date.fromisoformat(_day(bars[430])))
    assert all(s.i + 10 <= 430 for s in a)


def test_de_overlap_restarts_at_the_segment_start(series):
    bars, bench = series
    horizon, direction = "Swing", "Bullish"
    lo0, hi0 = _bounds(bars, 300, 560)
    whole, _ = sg.replay_symbol(SYM, bars, bench, horizon, direction, lo0, hi0)
    first = next(s for s in whole if s.i > 330)
    # a segment that starts one bar after a signal: nothing carried over from before it
    lo = dt.date.fromisoformat(_day(bars[first.i - 3]))
    seg, _ = sg.replay_symbol(SYM, bars, bench, horizon, direction, lo, hi0)
    want, _ = _oracle(bars, bench, horizon, direction, lo, hi0)
    assert [s.i for s in seg] == [i for i, _, _ in want]
    assert min(s.i for s in seg) >= first.i - 3


def test_warmup_and_empty_windows(series):
    bars, bench = series
    lo, hi = _bounds(bars, 0, 258)                  # entirely inside the warm-up
    sigs, c = sg.replay_symbol(SYM, bars, bench, "Swing", "Bullish", lo, hi)
    assert sigs == [] and c.scored == 0
    sigs, c = sg.replay_symbol(SYM, bars, bench, "Swing", "Bullish", dt.date(2030, 1, 1), dt.date(2029, 1, 1))
    assert sigs == [] and c.scored == 0              # inverted bounds: no candidates
    sigs, c = sg.replay_symbol(SYM, bars[:200], bench, "Swing", "Bullish", dt.date(2000, 1, 1), dt.date(2100, 1, 1))
    assert sigs == [] and c.scored == 0              # fewer bars than the warm-up


def test_atr_zero_bars_are_not_signals_and_do_not_occupy_a_window():
    rng = np.random.default_rng(5)
    base = make_bars(31, 560, sigma=0.004, amp=0.0)
    price = 100.0
    for i, b in enumerate(base):                     # steady rise, then 30 flat bars, then rise again
        if 330 <= i < 360:
            o = h = l = c = price
        else:
            c = price * (1 + 0.004 + 0.002 * rng.standard_normal())
            o, h, l = price, max(price, c) * 1.002, min(price, c) * 0.998
        base[i] = dict(base[i], open=round(o, 4), high=round(h, 4), low=round(l, 4), close=round(c, 4))
        price = c
    lo, hi = _bounds(base, 262, 520)
    sigs, c = sg.replay_symbol(SYM, base, None, "Swing", "Bullish", lo, hi)
    want, wc = _oracle(base, None, "Swing", "Bullish", lo, hi)
    assert wc["atr_zero"] > 0, "scenario must hit ATR 0 on floor-passing bars"
    assert c.atr_zero == wc["atr_zero"]
    assert [s.i for s in sigs] == [i for i, _, _ in want]
    assert all(s.atr > 0 for s in sigs)
    assert not set(range(343, 360)) & {s.i for s in sigs}
    # an ATR-0 bar advances one bar (the oracle's rule), so it is scored again next, not skipped by n_days
    assert c.scored == wc["scored"]


def test_unmeasured_trend_is_counted_and_never_a_signal(series, monkeypatch):
    bars, bench = series

    def unmeasured(**kw):
        card = score_stock(**kw)
        rules = [dataclasses.replace(r, measured=False) if r.name == "trend" else r for r in card.rules]
        return dataclasses.replace(card, rules=rules)

    monkeypatch.setattr(sg, "score_stock", unmeasured)
    lo, hi = _bounds(bars, 300, 330)
    sigs, c = sg.replay_symbol(SYM, bars, bench, "Swing", "Bullish", lo, hi)
    assert sigs == [] and c.scored > 0 and c.unmeasured_trend == c.scored and c.below_floor == 0


def test_all_view_keeps_raw_reject_bars(series):
    bars, bench = series
    lo, hi = _bounds(bars, 262, 560)
    seen = set()
    for horizon in sg.SCORING_HORIZONS:
        for direction in sg.DIRECTIONS:
            sigs, _ = sg.replay_symbol(SYM, bars, bench, horizon, direction, lo, hi)
            seen |= {"REJECT" if s.live_score < 35 else "PASS" if s.live_score >= 55 else "CAUTION"
                     for s in sigs}
    assert "REJECT" in seen, "the ALL view must keep floor-passing raw-REJECT bars"


def test_live_weights_pinned_and_consistent(series):
    bars, bench = series
    lo, hi = _bounds(bars, 300, 360)
    for horizon in sg.SCORING_HORIZONS:
        card = score_stock(symbol=SYM, direction="Bullish", horizon=horizon, bars=bars[300 - 119:301],
                           scoring_mode="stock")
        w = sg.live_weights(card)
        cfg_w = dict(stock_scorer._horizon_cfg(horizon)["weights"])
        cfg_w["event"] = 0.0
        total = sum(cfg_w.values())
        assert w == {k: cfg_w[k] / total for k in ("trend", "pullback", "trigger", "vol")}
        assert set(w) == {"trend", "pullback", "trigger", "vol"}
        _, c = sg.replay_symbol(SYM, bars, bench, horizon, "Bearish", lo, hi)
        assert c.weights == w and c.weights_consistent is True
    options_card = score_stock(symbol=SYM, direction="Bullish", horizon="Swing", bars=bars[300 - 119:301],
                               scoring_mode="options")
    with pytest.raises(ValueError, match="event"):
        sg.live_weights(options_card)


def test_counters_are_additive_and_flag_weight_drift():
    a = sg.Counters(scored=3, signals=1, weights={"trend": 0.5})
    b = sg.Counters(scored=4, below_floor=2, atr_zero=1, unmeasured_trend=1, signals=2, weights={"trend": 0.5})
    s = a + b
    assert (s.scored, s.unmeasured_trend, s.below_floor, s.atr_zero, s.signals) == (7, 1, 2, 1, 3)
    assert s.weights == {"trend": 0.5} and s.weights_consistent
    d = a + sg.Counters(weights={"trend": 0.6})
    assert d.weights_consistent is False
    assert (sg.Counters() + a).weights == {"trend": 0.5}


# -------------------------------------------------------------------- signal files

def _sample_signals():
    out = []
    for k, (h, d) in enumerate((("Swing", "Bullish"), ("Position", "Bearish"), ("Swing", "Bearish"))):
        out.append(sg.Signal(symbol=f"S{k}", horizon=h, direction=d, segment="TRAIN", i=300 + k,
                             date=f"2018-0{k + 1}-15", month=2018 * 12 + k, trend=40 + k, pullback=10, trigger=55,
                             vol=70, live_score=48 + k, outcome=("win", "loss", "flat")[k],
                             r_gross=0.1 + 0.2, r_net=-1.0 / 3.0, fwd_atr_gross=1e-9 * (k + 1),
                             fwd_atr_net=-2.5, entry=123.456789, atr=2.0 / 3.0))
    return out


def test_signal_file_round_trip_and_deterministic_bytes(tmp_path):
    sigs = _sample_signals()
    p1, p2 = tmp_path / "a" / "x.jsonl.gz", tmp_path / "b" / "y.jsonl.gz"
    p1.parent.mkdir()
    p2.parent.mkdir()
    h1, h2 = sg.write_signal_file(p1, sigs), sg.write_signal_file(p2, sigs)
    assert h1 == h2 == hashlib.sha256(p1.read_bytes()).hexdigest()
    assert p1.read_bytes() == p2.read_bytes()
    assert p1.read_bytes()[4:8] == b"\x00\x00\x00\x00"           # gzip mtime pinned
    lines = gzip.decompress(p1.read_bytes()).decode().splitlines()
    assert len(lines) == 3 and list(json.loads(lines[0])) == [f.name for f in dataclasses.fields(sg.Signal)]
    cols = sg.read_signal_file(p1)
    for name in ("month", "i", "trend", "pullback", "trigger", "vol", "live_score"):
        assert cols[name].dtype == np.int64
    for name in ("r_gross", "r_net", "fwd_atr_gross", "fwd_atr_net", "entry", "atr"):
        assert cols[name].dtype == np.float64
    for f in dataclasses.fields(sg.Signal):
        assert list(cols[f.name]) == [getattr(s, f.name) for s in sigs], f.name
    assert cols["r_gross"][0] == 0.1 + 0.2                                 # exact float round trip
    assert cols["outcome"].dtype.kind == "U" and cols["symbol"].dtype.kind == "U"


def test_empty_signal_file(tmp_path):
    p = tmp_path / "e.jsonl.gz"
    sg.write_signal_file(p, [])
    cols = sg.read_signal_file(p)
    assert all(len(v) == 0 for v in cols.values()) and cols["month"].dtype == np.int64


# ---------------------------------------------------------------------- build_signals

SMALL = {"TRAIN": (dt.date(2020, 3, 2), dt.date(2020, 7, 31)),
         "VALIDATION": (dt.date(2020, 9, 1), dt.date(2020, 12, 31)),
         "RECENT": (dt.date(2021, 3, 1), dt.date(2021, 6, 30))}


@pytest.fixture(scope="module")
def big_export(tmp_path_factory):
    """Real protocol dates: 650 bars from 2015-06-01 (warm-up ends mid-2016, TRAIN data in 2017)."""
    start = dt.date(2015, 6, 1)
    bars = {"AAA": cached_bars(41, 650, start), "BBB": cached_bars(42, 650, start),
            "SHT": cached_bars(43, 100, start), "SPY": cached_bars(44, 650, start),
            "QQQ": cached_bars(45, 650, start)}
    root = tmp_path_factory.mktemp("big") / "exp"
    write_export(root, bars, selected=["AAA", "BBB", "SHT", "AVB", "BIIB", "CCC"], benchmarks=BENCH_MAP)
    return root


@pytest.fixture(scope="module")
def built(big_export, tmp_path_factory):
    out = tmp_path_factory.mktemp("out")
    scored: dict[str, list[str]] = {"nohold": [], "hold": []}
    runs = {}
    with pytest.MonkeyPatch.context() as mp:
        real = sg.score_stock
        for name, include in (("nohold", False), ("hold", True)):
            def rec(_name=name, **kw):
                scored[_name].append(kw["bars"][-1]["time"][:10])
                return real(**kw)
            mp.setattr(sg, "score_stock", rec)
            runs[name] = sg.build_signals(big_export, out / name, segments=("TRAIN",),
                                          include_holdout=include, workers=1,
                                          provenance={"code": "abc"})
    return {"out": out, "scored": scored, "runs": runs}


def _read_manifest(d: Path) -> dict:
    return json.loads((d / "signals_manifest.json").read_text(encoding="utf-8"))


def test_holdout_is_neither_created_nor_scored_unless_asked(built):
    out, scored = built["out"], built["scored"]
    assert not (out / "nohold" / "holdout").exists()
    assert scored["nohold"] and min(scored["nohold"]) >= "2017-03-01"
    m = _read_manifest(out / "nohold")
    assert "holdout_file" not in m and set(m["files"]) == {"TRAIN"}
    # with the flag, bars in the HOLDOUT window are scored and its file exists beside a hash in the manifest
    assert min(scored["hold"]) <= "2016-12-31"
    hold = out / "hold" / "holdout" / "signals_holdout.jsonl.gz"
    h = _read_manifest(out / "hold")["holdout_file"]
    assert hold.is_file() and h["sha256"] == hashlib.sha256(hold.read_bytes()).hexdigest()
    assert h["rows"] == len(sg.read_signal_file(hold)["i"]) > 0
    assert h["file"] == "holdout/signals_holdout.jsonl.gz"
    assert set(sg.read_signal_file(hold)["date"]) and max(sg.read_signal_file(hold)["date"]) <= "2016-12-31"
    # the holdout does not influence TRAIN: its file is byte-identical with and without it
    a = (out / "nohold" / "signals_train.jsonl.gz").read_bytes()
    assert a == (out / "hold" / "signals_train.jsonl.gz").read_bytes()


def test_holdout_segment_cannot_be_requested_through_segments(big_export, tmp_path):
    with pytest.raises(ValueError, match="include_holdout"):
        sg.build_signals(big_export, tmp_path / "o", segments=("HOLDOUT",))
    assert not (tmp_path / "o").exists()


def test_build_refuses_an_existing_output_dir(big_export, tmp_path):
    (tmp_path / "there").mkdir()
    with pytest.raises(FileExistsError):
        sg.build_signals(big_export, tmp_path / "there", segments=("TRAIN",))


def test_signals_manifest_content(built, big_export):
    m = _read_manifest(built["out"] / "hold")
    exp_manifest = json.loads((big_export / "manifest.json").read_text(encoding="utf-8"))
    assert m["export_manifest_sha256"] == hashlib.sha256((big_export / "manifest.json").read_bytes()).hexdigest()
    assert m["bounds"] == exp_manifest["bounds"]
    assert m["universe"]["symbols"] == ["AAA", "BBB", "SHT"]
    assert {e["symbol"] for e in m["universe"]["excluded"]} == {"AVB", "BIIB"}
    assert m["universe"]["missing"] == ["CCC"]
    assert m["universe"]["short_symbols"] == ["SHT"]
    aaa = cached_bars(41, 650, dt.date(2015, 6, 1))
    first = min(aaa[260]["time"], cached_bars(42, 650, dt.date(2015, 6, 1))[260]["time"])
    assert m["first_scorable_date"] == first == aaa[260]["time"]
    assert m["data_end"] == max(b["time"] for b in aaa)
    assert m["segments"]["TRAIN"] == ["2017-03-01", "2020-12-31"]
    assert m["segments"]["HOLDOUT"] == [first, "2016-12-31"]
    f = m["files"]["TRAIN"]
    path = built["out"] / "hold" / f["file"]
    assert f["file"] == "signals_train.jsonl.gz"
    assert f["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    cols = sg.read_signal_file(path)
    assert f["rows"] == len(cols["i"]) > 0
    assert set(cols["segment"]) == {"TRAIN"} and set(cols["symbol"]) <= {"AAA", "BBB"}
    # counters per (horizon, direction, segment), summing to the rows
    total = 0
    for h in sg.SCORING_HORIZONS:
        for d in sg.DIRECTIONS:
            for seg in ("TRAIN", "HOLDOUT"):
                c = m["counters"][f"{h}|{d}|{seg}"]
                assert set(c) >= {"scored", "unmeasured_trend", "below_floor", "atr_zero", "signals"}
                if seg == "TRAIN":
                    total += c["signals"]
    assert total == f["rows"]
    assert m["weights"].keys() == {"Swing", "Position"} and m["weights"]["Swing"].keys() == \
        {"trend", "pullback", "trigger", "vol"}
    assert m["barriers"]["Swing"]["n_days"] == 10 and m["barriers"]["Position"]["n_days"] == 40
    assert m["floors"]["Swing"] == {"Bullish": 30, "Bearish": 30}
    assert m["floors"]["Position"] == {"Bullish": 40, "Bearish": 40}
    assert m["cost_per_leg"] == 0.002 and m["scoring_mode"] == "stock" and m["warmup_bars"] == 260
    assert m["provenance"] == {"code": "abc"}
    assert m["python"] == sys.version.split()[0] and m["numpy"] == np.__version__
    assert set(m["effective_signal_dates"]["TRAIN"]) == {"Swing", "Position"}
    swing = m["effective_signal_dates"]["TRAIN"]["Swing"]
    assert swing["first"] == min(cols["date"][cols["horizon"] == "Swing"])
    assert swing["last"] == max(cols["date"][cols["horizon"] == "Swing"])
    assert (built["out"] / "hold" / "signals_manifest.json").read_text().startswith("{")
    assert str(big_export) not in (built["out"] / "hold" / "signals_manifest.json").read_text()


def test_two_workers_are_byte_identical_to_one(big_export, built, tmp_path):
    sg.build_signals(big_export, tmp_path / "w2", segments=("TRAIN",), workers=2, provenance={"code": "abc"})
    one, two = built["out"] / "nohold", tmp_path / "w2"
    assert sorted(p.name for p in one.iterdir()) == sorted(p.name for p in two.iterdir())
    for p in one.iterdir():
        assert p.read_bytes() == (two / p.name).read_bytes(), p.name


def test_override_segments_and_progress(tmp_path):
    start = dt.date(2019, 1, 2)
    root = write_export(tmp_path / "exp", {"AAA": cached_bars(51, 560, start), "SPY": cached_bars(52, 560, start)},
                        selected=["AAA"], benchmarks={"Swing": {"name": "NDX", "proxy": None},
                                                      "Position": {"name": "SPX", "proxy": "SPY"}})
    ticks = []
    m = sg.build_signals(root, tmp_path / "out", segments=("TRAIN", "VALIDATION"), segment_overrides=SMALL,
                         progress=lambda done, total: ticks.append((done, total)))
    assert ticks and ticks[-1][0] == ticks[-1][1]
    assert m["segments"]["TRAIN"] == ["2020-03-02", "2020-07-31"]
    cols = sg.read_signal_file(tmp_path / "out" / "signals_train.jsonl.gz")
    assert len(cols["i"]) > 0
    assert all("2020-03-02" <= d <= "2020-07-31" for d in cols["date"])
    val = sg.read_signal_file(tmp_path / "out" / "signals_validation.jsonl.gz")
    assert all("2020-09-01" <= d <= "2020-12-31" for d in val["date"])
    assert not (tmp_path / "out" / "signals_recent.jsonl.gz").exists()
    # per symbol, horizon, direction: spacing of consecutive signals >= n_days
    for h, n in (("Swing", 10), ("Position", 40)):
        for d in sg.DIRECTIONS:
            sel = (cols["horizon"] == h) & (cols["direction"] == d)
            idx = cols["i"][sel]
            assert np.all(np.diff(idx) >= n)
    with pytest.raises(ValueError, match="segment"):
        sg.build_signals(root, tmp_path / "out2", segments=("NOPE",))
