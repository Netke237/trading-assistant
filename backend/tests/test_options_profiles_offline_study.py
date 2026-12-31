"""Tests for backend/scripts/options_profiles_offline_study.py (OPTIONS-PROFILES-MEASURE, T1).

Synthetic bars only: no database, no network.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import random
import re
import sys
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(_SCRIPTS))

import options_profiles_offline_study as ops  # noqa: E402


# ---------------------------------------------------------------------------
# Synthetic data helpers
# ---------------------------------------------------------------------------

def weekdays(start: dt.date, n: int):
    d, out = start, []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def gen_rows(seed: int, n: int = 700, start: dt.date = dt.date(2019, 1, 1), drift: float = 0.0004):
    rng = random.Random(seed)
    px, rows = 100.0, []
    for d in weekdays(start, n):
        ret = rng.gauss(drift, 0.012)
        o = px
        c = px * (1 + ret)
        h = max(o, c) * (1 + abs(rng.gauss(0, 0.004)))
        l = min(o, c) * (1 - abs(rng.gauss(0, 0.004)))
        rows.append({"date": d.isoformat(), "open": o, "high": h, "low": l, "close": c,
                     "volume": 1_000_000 + rng.randint(0, 200_000)})
        px = c
    return rows


def sb_from(symbol, rows):
    return ops.make_symbol_bars(symbol, rows)


@pytest.fixture(scope="module")
def profiles():
    return ops.load_profiles()


@pytest.fixture(scope="module")
def thresholds():
    return ops.load_thresholds()


def small_universe(n_symbols=3, n=700):
    raw = {"SPY": gen_rows(1, n)}
    for i in range(n_symbols):
        raw[f"S{i}"] = gen_rows(10 + i, n)
    return ops.build_universe(raw, max_symbols=0, min_bars=500)


# ---------------------------------------------------------------------------
# Profiles / tier identity
# ---------------------------------------------------------------------------

def test_real_export_has_18_profiles(profiles):
    assert len(profiles) == 18
    assert {ops.tier_of(p) for p in profiles} == set(ops.TIERS)


def test_tier_identity_on_real_export(profiles):
    rep = ops.tier_identity_check(profiles)
    assert len(rep["groups"]) == 6
    assert rep["unexpected_differences"] == []
    assert rep["tiers_identical_on_underlying"] is True
    for label, g in rep["groups"].items():
        assert ops.SHORTLIST_KEY in g["differing_keys"], label
        assert g["shortlist_by_tier"] == {"Baseline": 10, "Loose": 20, "Restrictive": 10}, label
        assert all(ops.is_allowed_tier_key(k) for k in g["differing_keys"]), label
        # SemiAnnual event windows are equal across tiers (never a differing key)
        assert not any("event_" in k for k in g["differing_keys"]), label
        # hold bounds, atrMult and gates never differ
        assert not any(k in ("holdMin", "holdMax") or "atrMult" in k or "Gate" in k
                       for k in g["differing_keys"]), label


def test_tier_identity_flags_unexpected_difference(profiles):
    mutated = json.loads(json.dumps(profiles))
    target = next(p for p in mutated
                  if p["horizonPreset"] == "Swing" and p["direction"] == "Bullish"
                  and ops.tier_of(p) == "Loose")
    target["holdMax"] += 1
    rep = ops.tier_identity_check(mutated)
    assert rep["tiers_identical_on_underlying"] is False
    assert "Swing|Bullish:holdMax" in rep["unexpected_differences"]


# ---------------------------------------------------------------------------
# ATR and outcomes
# ---------------------------------------------------------------------------

def test_wilder_atr_hand_computed():
    n = 15
    close = [100.0] * n
    high = [101.0] * n
    low = [99.0] * n
    # bar 15: high 104, low 100, close 102, previous close 100 -> TR = 4
    close.append(102.0)
    high.append(104.0)
    low.append(100.0)
    atr = ops.wilder_atr(high, low, close)
    assert atr[13] is None
    assert atr[14] == pytest.approx(2.0)
    assert atr[15] == pytest.approx((2.0 * 13 + 4.0) / 14)


def _hand_bars(rows):
    """rows: list of (date, o, h, l, c)."""
    return sb_from("X", [{"date": d, "open": o, "high": h, "low": l, "close": c, "volume": 1}
                         for d, o, h, l, c in rows])


def test_atr_unit_math_and_excursions():
    # Monday 2024-01-01 .. entry on bar 0; ATR given as 2.0
    sb = _hand_bars([
        ("2024-01-01", 100, 100, 100, 100),
        ("2024-01-02", 100, 103, 99, 101),
        ("2024-01-03", 101, 104, 98.5, 102),
        ("2024-01-04", 102, 103, 101, 104),
    ])
    out = ops.compute_outcome(sb, 0, 2.0, "Bullish", 3, target_mult=10, stop_mult=10)
    assert out["exit_date"] == "2024-01-04"
    o = out["outcomes"]
    assert o["fwd_atr"] == pytest.approx((104 - 100) / 2.0)
    assert o["mfe_atr"] == pytest.approx((104 - 100) / 2.0)
    assert o["mae_atr"] == pytest.approx((100 - 98.5) / 2.0)
    assert out["touch"] == "none"


def test_bearish_sign_flip():
    sb = _hand_bars([
        ("2024-01-01", 100, 100, 100, 100),
        ("2024-01-02", 100, 103, 99, 101),
        ("2024-01-03", 101, 104, 98.5, 102),
        ("2024-01-04", 102, 103, 101, 104),
    ])
    bull = ops.compute_outcome(sb, 0, 2.0, "Bullish", 3, 10, 10)["outcomes"]
    bear = ops.compute_outcome(sb, 0, 2.0, "Bearish", 3, 10, 10)["outcomes"]
    assert bear["fwd_atr"] == pytest.approx(-bull["fwd_atr"])
    assert bear["mfe_atr"] == pytest.approx((100 - 98.5) / 2.0)
    assert bear["mae_atr"] == pytest.approx((104 - 100) / 2.0)


def test_weekend_entry_exit_mapping():
    rows = [{"date": d.isoformat(), "open": 100, "high": 101, "low": 99, "close": 100,
             "volume": 1} for d in weekdays(dt.date(2024, 1, 1), 15)]
    sb = sb_from("X", rows)
    fri = sb.index["2024-01-05"]
    # Friday + 2 calendar days = Sunday -> the Monday bar
    assert sb.dates[ops.exit_index(sb.ords, fri, 2)] == "2024-01-08"
    mon = sb.index["2024-01-08"]
    assert sb.dates[ops.exit_index(sb.ords, mon, 2)] == "2024-01-10"
    thu = sb.index["2024-01-04"]
    assert sb.dates[ops.exit_index(sb.ords, thu, 2)] == "2024-01-08"
    # hold 0 maps to the minimum of one trading bar
    assert ops.exit_index(sb.ords, fri, 0) == fri + 1
    # never earlier than entry + hold: Friday + 7 -> Friday next week
    assert sb.dates[ops.exit_index(sb.ords, fri, 7)] == "2024-01-12"
    # past the end of the series -> None
    assert ops.exit_index(sb.ords, len(sb) - 1, 3) is None


def test_compute_outcome_skips_bar_gap_past_hold_window():
    # Models a delisting/acquisition gap (e.g. ANSS 2025-07-17 -> 2026-02-06 = 204d)
    gapped = _hand_bars([("2025-07-17", 100, 101, 99, 100),
                         ("2026-02-06", 100, 100, 100, 100)])
    assert ops.compute_outcome(gapped, 0, 2.0, "Bearish", 2, 2.0, 1.5) is None
    # A normal 3-day weekend gap stays intact
    wknd = _hand_bars([("2024-01-05", 100, 101, 99, 100),
                       ("2024-01-08", 100, 101, 99, 101)])
    assert ops.compute_outcome(wknd, 0, 2.0, "Bullish", 2, 2.0, 1.5) is not None


def test_first_touch_and_same_bar_stop_first():
    base = [("2024-01-01", 100, 100, 100, 100)]
    # target = 100 + 3*2 = 106, stop = 100 - 1.5*2 = 97
    tgt_first = _hand_bars(base + [("2024-01-02", 100, 107, 99, 105),
                                   ("2024-01-03", 105, 106, 96, 100)])
    assert ops.compute_outcome(tgt_first, 0, 2.0, "Bullish", 2, 3, 1.5)["touch"] == "target"
    stop_first = _hand_bars(base + [("2024-01-02", 100, 101, 96, 98),
                                    ("2024-01-03", 98, 110, 98, 108)])
    assert ops.compute_outcome(stop_first, 0, 2.0, "Bullish", 2, 3, 1.5)["touch"] == "stop"
    both = _hand_bars(base + [("2024-01-02", 100, 107, 96, 100),
                              ("2024-01-03", 100, 101, 99, 100)])
    out = ops.compute_outcome(both, 0, 2.0, "Bullish", 2, 3, 1.5)
    assert out["touch"] == "stop" and out["touch_bar"] == 1
    # bearish mirror: target 94, stop 103
    bear_both = _hand_bars(base + [("2024-01-02", 100, 104, 93, 100),
                                   ("2024-01-03", 100, 101, 99, 100)])
    assert ops.compute_outcome(bear_both, 0, 2.0, "Bearish", 2, 3, 1.5)["touch"] == "stop"
    # touches use bars after entry only: the entry bar's own range is ignored
    entry_wide = _hand_bars([("2024-01-01", 100, 120, 80, 100),
                             ("2024-01-02", 100, 101, 99, 100),
                             ("2024-01-03", 100, 101, 99, 100)])
    assert ops.compute_outcome(entry_wide, 0, 2.0, "Bullish", 2, 3, 1.5)["touch"] == "none"


def test_make_symbol_bars_applies_adj_factor_to_all_four():
    rows = [{"date": "2024-01-02", "open": 10, "high": 12, "low": 9, "close": 11,
             "volume": 5, "adj_factor": 0.5},
            {"date": "2024-01-03", "open": 10, "high": 12, "low": 9, "close": 11, "volume": 5},
            {"date": "2024-01-04", "open": "bad", "high": 12, "low": 9, "close": 11, "volume": 5}]
    sb = sb_from("X", rows)
    assert len(sb) == 2
    assert (sb.open[0], sb.high[0], sb.low[0], sb.close[0]) == (5.0, 6.0, 4.5, 5.5)
    assert sb.close[1] == 11.0


# ---------------------------------------------------------------------------
# Symbol subset, calendar grid
# ---------------------------------------------------------------------------

def test_select_symbols_deterministic_and_full():
    syms = [f"T{i:03d}" for i in range(300)] + ["SPY"]
    a = ops.select_symbols(syms, 150)
    b = ops.select_symbols(list(reversed(syms)), 150)
    assert a == b and len(a) == 150 and "SPY" not in a
    assert len(ops.select_symbols(syms, 0)) == 300
    assert set(ops.select_symbols(syms, 10)) <= set(ops.select_symbols(syms, 20))


def test_build_universe_requires_min_bars():
    raw = {"SPY": gen_rows(1, 600), "LONG": gen_rows(2, 600), "SHORT": gen_rows(3, 100)}
    uni, spy, meta = ops.build_universe(raw, max_symbols=0, min_bars=500)
    assert list(uni) == ["LONG"] and meta["symbols_eligible"] == 1
    with pytest.raises(ValueError):
        ops.build_universe({"LONG": gen_rows(2, 600)})


def test_grid_is_global_and_strided():
    spy = sb_from("SPY", gen_rows(1, 700))
    grid = ops.build_grid(spy.dates, 21)
    assert grid[0] == spy.dates[ops.WARMUP_BARS]
    idx = [spy.index[d] for d in grid]
    assert all(b - a == 21 for a, b in zip(idx, idx[1:]))
    assert ops.DEFAULT_STRIDE == {"Intraday": 5, "Swing": 21, "SemiAnnual": 63}


# ---------------------------------------------------------------------------
# VIX
# ---------------------------------------------------------------------------

def test_vix_asof_never_uses_future_value():
    s = ops.parse_index_csv("VIX", "DATE,OPEN,HIGH,LOW,CLOSE\n"
                                   "01/02/2024,1,1,1,10\n01/04/2024,1,1,1,12\nbad,row\n"
                                   "01/05/2024,1,1,1,nan\n")
    assert s.asof("2024-01-02") == 10
    assert s.asof("2024-01-03") == 10          # value dated 01-04 is in the future
    assert s.asof("2024-01-04") == 12
    assert s.asof("2024-01-01") is None        # before the first value
    assert s.asof("2024-02-01") is None        # too stale
    assert len(s.values) == 2


def test_real_vix_files_match_manifest_and_load():
    assert ops.verify_manifest() == []
    vix = ops.load_vix()
    assert set(vix) == {"VIX", "VIX9D", "VIX3M"}
    assert vix["VIX"].ords[0] >= dt.date(2009, 1, 1).toordinal()
    assert vix["VIX"].asof("2020-03-16") is not None
    man = json.loads((ops.DEFAULT_VIX_DIR / "MANIFEST.json").read_text())
    for meta in man["files"].values():
        assert meta["source_url"].startswith("https://cdn.cboe.com/")
        assert re.fullmatch(r"[0-9a-f]{64}", meta["sha256"])


def test_manifest_detects_tampering(tmp_path):
    (tmp_path / "VIX.csv").write_text("DATE,CLOSE\n")
    (tmp_path / "MANIFEST.json").write_text(json.dumps({"files": {"VIX.csv": {"sha256": "0" * 64}}}))
    assert ops.verify_manifest(tmp_path) == ["VIX.csv sha256 differs"]


# ---------------------------------------------------------------------------
# Entry walker
# ---------------------------------------------------------------------------

def test_renorm_weights_sum_to_one():
    for h in ("Intraday", "Swing", "Position"):
        w = ops.renorm_weights(h)
        assert set(w) == {"trend", "pullback", "trigger"}
        assert sum(w.values()) == pytest.approx(1.0)


def test_walk_entries_no_lookahead():
    uni, spy, _ = small_universe(1)
    spec = _swing_spec("Bullish")
    t = 400
    grid = [spy.dates[t]]
    entries, _c = ops.walk_entries(uni, grid, spec)
    # Change every bar after the entry's exit window. Scores and ATR at t must not move.
    raw2 = {"SPY": gen_rows(1, 700)}
    rows = gen_rows(10, 700)
    for r in rows[t + 1:]:
        r["close"] *= 3.0
        r["high"] *= 3.2
        r["low"] *= 2.8
        r["open"] *= 3.0
    raw2["S0"] = rows
    uni2, _spy2, _ = ops.build_universe(raw2, max_symbols=0, min_bars=500)
    entries2, _c2 = ops.walk_entries(uni2, grid, spec)
    assert len(entries) == len(entries2) == 1
    a, b = entries[0], entries2[0]
    assert (a.composite, a.trend, a.renorm, a.atr) == (b.composite, b.trend, b.renorm, b.atr)
    assert a.outcomes["fwd_atr"] != b.outcomes["fwd_atr"]


def _swing_spec(direction, trend_floor=30.0):
    return ops.GroupSpec(horizon="Swing", direction=direction, scoring_horizon="Swing",
                         stride=21, hold_min=5, hold_max=15, target_mult=3.0, stop_mult=1.5,
                         min_score=45.0, trend_floor=trend_floor, profiles=[])


def test_walk_entries_fields_and_counts():
    uni, spy, _ = small_universe(2)
    spec = _swing_spec("Bearish")
    grid = ops.build_grid(spy.dates, 21)
    entries, counters = ops.walk_entries(uni, grid, spec)
    assert counters["slots"] == 2 * len(grid)
    assert entries and all(0 <= e.composite <= 100 and 0 <= e.renorm <= 100 for e in entries)
    assert all(e.hold_bars >= 1 and e.exit_date > e.date for e in entries)
    assert {e.symbol for e in entries} <= {"S0", "S1"}


# ---------------------------------------------------------------------------
# Gates, ablation, split, shortlist
# ---------------------------------------------------------------------------

def _entry(sym, date, score, trend=50.0, renorm=None, fwd=0.0, exit_date=None):
    return ops.Entry(symbol=sym, horizon="Swing", direction="Bullish", date=date, idx=0,
                     composite=score, trend=trend, renorm=score if renorm is None else renorm,
                     atr=1.0, exit_date=exit_date or date, hold_bars=1, touch="none",
                     outcomes={"fwd_atr": fwd})


def test_funnel_and_ablation_counts():
    spec = _swing_spec("Bullish", trend_floor=30.0)
    es = [_entry("A", "2020-01-01", 60, trend=50), _entry("B", "2020-01-02", 40, trend=50),
          _entry("C", "2020-01-03", 60, trend=10), _entry("D", "2020-01-04", 40, trend=10)]
    r = ops.funnel_and_ablation(es, spec, "composite")
    assert r["funnel"] == {"bars_ok": 4, "pass_score": 2, "pass_trend": 2, "candidates": 1}
    ab = r["ablation"]
    assert ab["all_gates"]["candidates"] == 1
    assert ab["no_score_gate"]["candidates"] == 2
    assert ab["no_trend_gate"]["candidates"] == 2
    assert ab["no_gates"]["candidates"] == 4
    exempt = _swing_spec("Bullish", trend_floor=None)
    assert ops.funnel_and_ablation(es, exempt, "composite")["funnel"]["pass_trend"] == 4


def test_outcome_stats_and_cluster_se():
    es = [_entry("A", "2020-01-01", 60, fwd=1.0), _entry("B", "2020-01-02", 60, fwd=-1.0),
          _entry("C", "2020-02-01", 60, fwd=3.0), _entry("D", "2020-03-01", 60, fwd=1.0)]
    s = ops.outcome_stats(es)
    assert s["n"] == 4 and s["mean"] == pytest.approx(1.0) and s["median"] == pytest.approx(1.0)
    assert s["hit_rate"] == pytest.approx(0.75)
    # deviations 0,-2,2,0; Jan (A,B) -> -2/4, Feb 2/4, Mar 0 -> sqrt(3/2 * (0.25 + 0.25))
    assert s["se_month"] == pytest.approx((1.5 * 0.5) ** 0.5)
    assert ops.outcome_stats([])["n"] == 0
    diff, se = ops.cluster_diff_se([(2.0, "a"), (4.0, "b")], [(1.0, "a"), (1.0, "b")])
    assert diff == pytest.approx(2.0) and se == pytest.approx(1.0)


def test_purge_split():
    es = [
        _entry("A", "2024-06-03", 60, exit_date="2024-06-10"),   # selection
        _entry("B", "2024-12-30", 60, exit_date="2025-01-10"),   # purged: exit crosses the edge
        _entry("C", "2024-12-31", 60, exit_date="2024-12-31"),   # selection (exit on the edge)
        _entry("D", "2025-03-03", 60, exit_date="2025-03-10"),   # held-out
        _entry("E", "2026-01-05", 60, exit_date="2026-01-12"),   # other
    ]
    parts = ops.split_selection_heldout(es)
    assert [e.symbol for e in parts["selection"]] == ["A", "C"]
    assert [e.symbol for e in parts["purged"]] == ["B"]
    assert [e.symbol for e in parts["heldout"]] == ["D"]
    assert [e.symbol for e in parts["other"]] == ["E"]


def test_shortlist_study_unpaired_and_thin():
    spec = _swing_spec("Bullish", trend_floor=None)
    es = []
    base = dt.date(2020, 1, 6)
    for k in range(3):
        d = (base + dt.timedelta(days=7 * k)).isoformat()
        for i in range(25):            # 25 candidates; rank by score descending
            es.append(_entry(f"S{i:02d}", d, 90 - i, fwd=1.0 if i < 10 else 0.0,
                             exit_date=d))
    # a thin date with only 5 candidates is ignored
    d2 = "2020-06-01"
    es += [_entry(f"Z{i}", d2, 80, fwd=9.0, exit_date=d2) for i in range(5)]
    r = ops.shortlist_study(es, spec)
    assert r["candidate_dates"] == 4 and r["dates_ge_20"] == 3
    c = r["selection"]["comparisons"]["top10_vs_rank11_20"]
    assert (c["n_a"], c["n_b"]) == (30, 30)
    assert c["diff_of_means"] == pytest.approx(1.0)
    assert r["selection"]["thin"] is True and r["selection"]["thin_reason"]
    assert r["heldout"]["comparisons"]["top10_vs_rank11_20"]["n_a"] == 0


# ---------------------------------------------------------------------------
# Study driver, per-tier table, determinism
# ---------------------------------------------------------------------------

def _run(profiles, thresholds):
    uni, spy, _ = small_universe(2, 650)
    return ops.run_study(uni, spy, profiles, thresholds, vix=ops.load_vix(),
                         strides={"Intraday": 40, "Swing": 21, "SemiAnnual": 63})


def test_run_study_tier_table_and_determinism(profiles, thresholds):
    r1 = _run(profiles, thresholds)
    r2 = _run(profiles, thresholds)
    t1, t2 = ops.dumps_canonical(r1), ops.dumps_canonical(r2)
    assert t1 == t2 and t1.endswith("\n")
    assert set(r1["groups"]) == {f"{h}|{d}" for h in ("Intraday", "Swing", "SemiAnnual")
                                 for d in ops.DIRECTIONS}
    table = r1["per_tier_table"]
    assert len(table) == 18
    assert all(row["bars_measurable_tier_effect"] == ops.TIER_EFFECT_TEXT for row in table)
    # underlying columns identical across tiers of one horizon + direction
    by = {}
    for row in table:
        by.setdefault((row["horizon"], row["direction"]), set()).add(
            (row["underlying_candidates_renormalised"], row["underlying_candidates_composite"],
             row["underlying_mean_fwd_atr"]))
    assert all(len(v) == 1 for v in by.values())
    assert r1["tier_identity"]["tiers_identical_on_underlying"] is True
    g = r1["groups"]["Swing|Bullish"]
    assert g["spec"]["target_atr"] == 3.0 and g["spec"]["stop_atr"] == 1.5
    assert g["spec"]["trend_floor"] == 30.0 and g["spec"]["min_score"] == 45.0
    assert r1["groups"]["Intraday|Bullish"]["spec"]["trend_floor"] is None
    assert r1["groups"]["SemiAnnual|Bearish"]["spec"]["scoring_horizon"] == "Position"
    assert r1["groups"]["SemiAnnual|Bullish"]["spec"]["target_atr"] == 2.5
    assert r1["groups"]["Intraday|Bullish"]["counters"]["one_bar_holds"] >= 0
    assert "timestamp" not in t1.lower()


def test_round_floats_and_canonical_json():
    s = ops.dumps_canonical({"b": 1.23456789, "a": [float("nan"), 2, True]})
    assert s == ops.dumps_canonical({"a": [float("nan"), 2, True], "b": 1.23456789})
    assert json.loads(s) == {"a": [None, 2, True], "b": 1.234568}


# ---------------------------------------------------------------------------
# Read-only guarantees
# ---------------------------------------------------------------------------

def test_script_source_has_no_write_sql():
    src = (_SCRIPTS / "options_profiles_offline_study.py").read_text(encoding="utf-8")
    assert re.search(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|TRUNCATE)\b", src,
                     re.IGNORECASE) is None
    assert "default_transaction_read_only" in src
    assert "readonly=True" in src


def test_db_reader_is_read_only_and_select_only():
    seen = {"sql": [], "connect": None, "readonly": None, "closed": False}

    class Tx:
        def __init__(self, readonly):
            seen["readonly"] = readonly

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    class Conn:
        def transaction(self, readonly=False):
            return Tx(readonly)

        async def fetch(self, sql, *args):
            seen["sql"].append(sql)
            if sql == ops.SQL_COUNTS:
                return [{"symbol": "SPY", "n": 2000}, {"symbol": "AAA", "n": 2000},
                        {"symbol": "BBB", "n": 10}]
            assert "AAA" in args[0] and "BBB" not in args[0] and "SPY" in args[0]
            return [{"symbol": "AAA", "date": dt.date(2020, 1, 2), "open": 10, "high": 11,
                     "low": 9, "close": 10, "volume": 5, "adj_factor": 0.5}]

        async def close(self):
            seen["closed"] = True

    async def fake_connect(dsn, **kw):
        seen["connect"] = kw
        return Conn()

    out = ops.read_bars_db("postgresql://u:secret@h/db", min_bars=1000, max_symbols=0,
                           connect=fake_connect)
    assert seen["connect"] == {"server_settings": {"default_transaction_read_only": "on"}}
    assert seen["readonly"] is True and seen["closed"] is True
    assert all(s.lstrip().upper().startswith("SELECT") for s in seen["sql"])
    sb = ops.make_symbol_bars("AAA", out["AAA"])
    assert sb.close[0] == 5.0


def test_main_without_source_does_not_leak_url(monkeypatch, capsys):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert ops.main([]) == 2
    assert "postgres" not in capsys.readouterr().err


def test_cli_fixture_run(tmp_path, monkeypatch, profiles):
    raw = [{"symbol": "SPY", "bars": gen_rows(1, 650)},
           {"symbol": "S0", "bars": gen_rows(10, 650)}]
    f = tmp_path / "bars.json"
    f.write_text(json.dumps(raw))
    out = tmp_path / "out"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    rc = ops.main(["--bars-json", str(f), "--min-bars", "500", "--max-symbols", "0",
                   "--stride", "Intraday=60", "--out", str(out)])
    assert rc == 0
    doc = json.loads((out / "results.json").read_text())
    assert len(doc["per_tier_table"]) == 18


@pytest.mark.parametrize("given,expected", [
    ("postgresql+asyncpg://u:p@h:5433/db", "postgresql://u:p@h:5433/db"),
    ("postgresql+psycopg2://u:p@h/db", "postgresql://u:p@h/db"),
    ("postgres+asyncpg://u:p@h/db", "postgresql://u:p@h/db"),
    ("postgresql://u:p@h/db", "postgresql://u:p@h/db"),
    ("postgres://u:p@h/db", "postgres://u:p@h/db"),
])
def test_dsn_driver_suffix_is_normalised_before_connect(given, expected, capsys):
    assert ops.normalise_dsn(given) == expected
    seen = {}

    class Tx:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    class Conn:
        def transaction(self, readonly=False):
            return Tx()

        async def fetch(self, sql, *args):
            return []

        async def close(self):
            pass

    async def fake_connect(dsn, **kw):
        seen["dsn"] = dsn
        return Conn()

    ops.read_bars_db(given, min_bars=10, max_symbols=0, connect=fake_connect)
    assert seen["dsn"] == expected
    cap = capsys.readouterr()
    assert "secret" not in cap.out + cap.err and given not in cap.out + cap.err
