"""Tests for the option proxy, sweeps and VIX context of
backend/scripts/options_profiles_offline_study.py (OPTIONS-PROFILES-MEASURE, T2).

Synthetic, deterministic data only: no database, no network.
"""
from __future__ import annotations

import datetime as dt
import math
import sys
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(_SCRIPTS))

import options_profiles_offline_study as ops  # noqa: E402
from app.models.black_scholes import bs_delta, bs_price  # noqa: E402

R = 0.05


# ---------------------------------------------------------------------------
# Synthetic world
# ---------------------------------------------------------------------------

def weekdays(start: dt.date, n: int):
    d, out = start, []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def rows_for(n=90, start=dt.date(2023, 11, 27), price=100.0, amp=0.012, freq=0.9,
             future_from=None, future_amp=None, future_freq=None):
    out, prev = [], price
    for i, d in enumerate(weekdays(start, n)):
        a, f = amp, freq
        if future_from is not None and i > future_from:
            a, f = future_amp or amp, future_freq or freq
        c = price * (1 + a * math.sin(i * f))
        out.append({"date": d.isoformat(), "open": prev, "high": max(prev, c) * 1.001,
                    "low": min(prev, c) * 0.999, "close": c, "volume": 1000})
        prev = c
    return out


def vix_set(dates, fn):
    ords = [dt.date.fromisoformat(d).toordinal() for d in dates]
    return {
        "VIX": ops.IndexSeries("VIX", ords, [fn(i) for i in range(len(ords))]),
        "VIX9D": ops.IndexSeries("VIX9D", ords, [fn(i) * 1.1 for i in range(len(ords))]),
        "VIX3M": ops.IndexSeries("VIX3M", ords, [fn(i) * 0.9 for i in range(len(ords))]),
    }


def spec_of(horizon="Swing", direction="Bullish", hold_min=5, hold_max=15, tgt=3.0, stp=1.5,
            trend_floor=30.0):
    sh = ops.SCORING_HORIZON[horizon]
    return ops.GroupSpec(horizon=horizon, direction=direction, scoring_horizon=sh, stride=21,
                         hold_min=hold_min, hold_max=hold_max, target_mult=tgt, stop_mult=stp,
                         min_score=45.0, trend_floor=trend_floor, profiles=[])


def world(rows=None, spy_rows=None, vix_fn=lambda i: 20.0 + (i % 7), sym="AAA"):
    rows = rows or rows_for()
    spy_rows = spy_rows or rows_for(price=400.0, amp=0.006, freq=0.5)
    sb = ops.make_symbol_bars(sym, rows)
    spy = ops.make_symbol_bars("SPY", spy_rows)
    vix = vix_set(spy.dates, vix_fn)
    ctx = ops.ProxyContext({sym: sb}, spy, vix)
    return sb, spy, ctx


def mk_entry(sb, t, spec):
    atr = ops.wilder_atr(sb.high, sb.low, sb.close)[t]
    return ops.Entry(symbol=sb.symbol, horizon=spec.horizon, direction=spec.direction,
                     date=sb.dates[t], idx=t, composite=60.0, trend=60.0, renorm=60.0, atr=atr,
                     exit_date=sb.dates[min(t + 5, len(sb) - 1)], hold_bars=5, touch="none",
                     outcomes={})


# ---------------------------------------------------------------------------
# Black-Scholes building blocks
# ---------------------------------------------------------------------------

def test_put_call_parity_with_bs_price():
    for S, K, T, sig in [(100, 100, 0.25, 0.3), (50, 60, 0.5, 0.45), (200, 150, 1.0, 0.2)]:
        c = bs_price(S, K, T, R, sig, True)
        p = bs_price(S, K, T, R, sig, False)
        assert c - p == pytest.approx(S - K * math.exp(-R * T), abs=1e-9)


def test_known_bs_reference_price():
    # Hull textbook value: S=K=100, T=1, r=5%, sigma=20% -> call 10.4506, put 5.5735
    assert bs_price(100, 100, 1.0, 0.05, 0.2, True) == pytest.approx(10.4506, abs=1e-3)
    assert bs_price(100, 100, 1.0, 0.05, 0.2, False) == pytest.approx(5.5735, abs=1e-3)
    assert ops.RISK_FREE_RATE == 0.05


@pytest.mark.parametrize("is_call", [True, False])
@pytest.mark.parametrize("target", [0.2, 0.3, 0.5, 0.7, 0.8])
def test_delta_solve_round_trip(is_call, target):
    S, T, sig = 100.0, 36 / 365, 0.35
    K = ops.solve_strike(S, T, sig, target, is_call)
    assert abs(bs_delta(S, K, T, R, sig, is_call)) == pytest.approx(target, abs=1e-6)


def test_strike_for_target_delta_ordering_and_sign():
    S, T, sig = 100.0, 36 / 365, 0.3
    calls = [ops.solve_strike(S, T, sig, d, True) for d in (0.2, 0.5, 0.8)]
    puts = [ops.solve_strike(S, T, sig, d, False) for d in (0.2, 0.5, 0.8)]
    assert calls[0] > calls[1] > calls[2]          # higher call delta = lower strike
    assert puts[0] < puts[1] < puts[2]             # higher |put delta| = higher strike
    assert calls[0] > S > calls[2] and puts[0] < S < puts[2]
    # put delta is negative: solving for |delta| must still land on it
    assert bs_delta(S, puts[0], T, R, sig, False) == pytest.approx(-0.2, abs=1e-6)


def test_realised_vol_hand_example():
    closes = [100.0]
    for i in range(20):
        closes.append(closes[-1] * math.exp(0.01 if i % 2 == 0 else -0.01))
    expect = 0.01 * math.sqrt(20 / 19) * math.sqrt(252)
    assert ops.realised_vol(closes, 20) == pytest.approx(expect)
    assert ops.realised_vol(closes, 19) is None            # fewer than 20 returns


def test_k_and_iv_clips():
    assert ops.vix_scale_k(20.0, 0.10) == 2.0              # ratio 2.0 on the bound
    assert ops.vix_scale_k(20.0, 0.05) == 2.0              # ratio 4 -> clipped
    assert ops.vix_scale_k(20.0, 0.50) == 0.8              # ratio 0.4 -> clipped
    assert ops.vix_scale_k(20.0, 0.16) == pytest.approx(1.25)
    assert ops.vix_scale_k(20.0, 0.0) is None
    assert ops.model_iv(0.01, 1.0) == 0.10
    assert ops.model_iv(5.0, 2.0) == 2.0
    assert ops.model_iv(0.3, 1.2) == pytest.approx(0.36)
    assert ops.exit_iv(0.3, 40.0, 10.0) == pytest.approx(0.6)     # ratio 4 -> clipped to 2
    assert ops.exit_iv(0.3, 2.0, 10.0) == pytest.approx(0.15)     # ratio 0.2 -> clipped to 0.5
    assert ops.exit_iv(0.3, 22.0, 20.0) == pytest.approx(0.33)


def test_default_dte_matches_repo_rule():
    assert ops.default_dte(spec_of("Intraday", hold_min=0, hold_max=2)) == 23
    assert ops.default_dte(spec_of("Swing")) == 36
    assert ops.default_dte(spec_of("SemiAnnual", hold_min=90, hold_max=105)) == 180


# ---------------------------------------------------------------------------
# VIX series: as-of and percentile
# ---------------------------------------------------------------------------

def test_pct_rank_uses_only_past_values():
    dates = [d.isoformat() for d in weekdays(dt.date(2023, 1, 2), 120)]
    ords = [dt.date.fromisoformat(d).toordinal() for d in dates]
    vals = [10.0 + (i % 10) for i in range(120)]
    s1 = ops.IndexSeries("VIX", ords, vals)
    mutated = vals[:100] + [99.0] * 20
    s2 = ops.IndexSeries("VIX", ords, mutated)
    d = dates[99]
    assert s1.pct_rank(d) == s2.pct_rank(d)
    assert 0.0 < s1.pct_rank(d) <= 100.0
    # the maximum of its own window ranks 100
    s3 = ops.IndexSeries("VIX", ords, [float(i) for i in range(120)])
    assert s3.pct_rank(dates[100]) == 100.0
    assert ops.IndexSeries("VIX", ords[:10], vals[:10]).pct_rank(dates[9]) is None  # too few obs


def test_asof_vix_never_after_entry():
    sb, spy, ctx = world()
    t = 40
    e = mk_entry(sb, t, spec_of())
    res = ops.price_entry(e, spec_of(), ctx, ops.ProxyParams())
    ds = list(spy.dates)
    # VIX used at entry is the value dated on the entry date, not a later one
    expected_vix = ctx.vix["VIX"].asof(e.date)
    assert res["vix_entry"] == expected_vix
    assert res["vix_entry"] == 20.0 + (ds.index(e.date) % 7)


# ---------------------------------------------------------------------------
# Pricing an entry
# ---------------------------------------------------------------------------

def test_no_lookahead_entry_iv_and_premium():
    spec = spec_of()
    t = 40
    sb_a, _, ctx_a = world()
    sb_b, _, ctx_b = world(
        rows=rows_for(future_from=t, future_amp=0.05, future_freq=2.1),
        spy_rows=rows_for(price=400.0, amp=0.006, freq=0.5, future_from=t, future_amp=0.04,
                          future_freq=1.7),
        vix_fn=lambda i: 20.0 + (i % 7) if i <= t else 55.0 + i,
    )
    # the two worlds agree up to and including t
    assert sb_a.dates[t] == sb_b.dates[t] and sb_a.close[t] == sb_b.close[t]
    ra = ops.price_entry(mk_entry(sb_a, t, spec), spec, ctx_a, ops.ProxyParams())
    rb = ops.price_entry(mk_entry(sb_b, t, spec), spec, ctx_b, ops.ProxyParams())
    for key in ("entry_iv", "premium", "strike", "k", "rv", "vix_entry", "vix_pct252",
                "vix9d_ratio", "vix3m_ratio"):
        assert ra[key] == rb[key], key
    # ... while the exit side is allowed to differ
    assert ra["opt_ret"] != rb["opt_ret"]


def test_exit_repricing_uses_calendar_days_held_over_weekend():
    spec = spec_of("Intraday", hold_min=0, hold_max=2, tgt=50.0, stp=50.0)
    sb, _, ctx = world(vix_fn=lambda i: 20.0)
    t = next(i for i in range(30, 80) if dt.date.fromisoformat(sb.dates[i]).weekday() == 4)
    e = mk_entry(sb, t, spec)
    res = ops.price_entry(e, spec, ctx, ops.ProxyParams())
    assert res["exit_reason"] == "hold"
    assert res["days_held"] == 3                       # Friday -> Monday, calendar days
    assert res["exit_date"] == sb.dates[t + 1]
    assert res["rem_T"] == pytest.approx((23 - 3) / 365)
    exp = bs_price(sb.close[t + 1], res["strike"], (23 - 3) / 365, R, res["entry_iv"], True)
    assert res["exit_premium"] == pytest.approx(exp)
    assert res["opt_ret"] == pytest.approx(exp / res["premium"] - 1)


def test_price_entry_skips_when_contract_expires_before_exit():
    spec = spec_of("Swing", hold_min=5, hold_max=15, tgt=50.0, stp=50.0)
    sb, _, ctx = world(vix_fn=lambda i: 20.0)
    e = mk_entry(sb, 50, spec)
    # Force DTE shorter than days_held (15+ calendar days) without triggering a bar gap
    res = ops.price_entry(e, spec, ctx, ops.ProxyParams(dte=10))
    assert res == {"skipped": "no_data"}


def _inject(sb_rows, idx, **kw):
    sb_rows[idx] = {**sb_rows[idx], **kw}
    return sb_rows


def test_stop_first_tie_exit_at_stop_level():
    spec = spec_of()
    t = 40
    rows = rows_for()
    base = ops.make_symbol_bars("AAA", rows)
    atr = ops.wilder_atr(base.high, base.low, base.close)[t]
    S = base.close[t]
    # one bar that spans both the target (3 ATR) and the stop (1.5 ATR)
    rows = _inject(rows, t + 1, high=S + 10 * atr, low=S - 10 * atr)
    sb, _, ctx = world(rows=rows, vix_fn=lambda i: 20.0)
    res = ops.price_entry(mk_entry(sb, t, spec), spec, ctx, ops.ProxyParams())
    assert res["exit_reason"] == "stop"
    stop_px = S - 1.5 * atr
    days = 1 if True else 0
    held = sb.ords[t + 1] - sb.ords[t]
    exp = bs_price(stop_px, res["strike"], (36 - held) / 365, R, res["entry_iv"], True)
    assert res["exit_premium"] == pytest.approx(exp)
    assert res["opt_ret"] < 0
    assert days == 1


def test_target_touch_exit_at_target_level_and_bearish_put():
    spec = spec_of(direction="Bearish")
    t = 40
    rows = rows_for()
    base = ops.make_symbol_bars("AAA", rows)
    atr = ops.wilder_atr(base.high, base.low, base.close)[t]
    S = base.close[t]
    rows = _inject(rows, t + 2, low=S - 4 * atr, high=S - 0.5 * atr)
    rows = _inject(rows, t + 1, high=S + 0.1 * atr, low=S - 0.1 * atr)
    sb, _, ctx = world(rows=rows, vix_fn=lambda i: 20.0)
    res = ops.price_entry(mk_entry(sb, t, spec), spec, ctx, ops.ProxyParams())
    assert res["exit_reason"] == "target"
    held = sb.ords[t + 2] - sb.ords[t]
    exp = bs_price(S - 3 * atr, res["strike"], (36 - held) / 365, R, res["entry_iv"], False)
    assert res["exit_premium"] == pytest.approx(exp)
    assert res["opt_ret"] > 0


def test_stop_premium_fraction_matches_repo_convention():
    spec = spec_of()
    sb, _, ctx = world(vix_fn=lambda i: 20.0)
    t = 40
    e = mk_entry(sb, t, spec)
    res = ops.price_entry(e, spec, ctx, ops.ProxyParams())
    stop_px = sb.close[t] - 1.5 * e.atr
    v = bs_price(stop_px, res["strike"], 36 / 365, R, res["entry_iv"], True)   # same T, IV unchanged
    assert res["stop_premium_fraction"] == pytest.approx(
        min(max((res["premium"] - v) / res["premium"], 0.0), 1.0))
    assert 0.0 <= res["stop_premium_fraction"] <= 1.0


def test_stop_premium_thresholds_from_yaml():
    assert ops.stop_premium_thresholds() == {"Intraday": 0.8, "Swing": 0.7, "Position": 0.6}


def test_fixed_k_differs_from_vix_scaled():
    spec = spec_of()
    sb, _, ctx = world(vix_fn=lambda i: 30.0)
    e = mk_entry(sb, 40, spec)
    scaled = ops.price_entry(e, spec, ctx, ops.ProxyParams())
    fixed = ops.price_entry(e, spec, ctx, ops.ProxyParams(k_fixed=1.0))
    assert fixed["k"] == 1.0
    assert fixed["entry_iv"] == pytest.approx(max(0.10, min(2.0, fixed["rv"])))
    assert scaled["k"] != 1.0
    assert scaled["entry_iv"] != pytest.approx(fixed["entry_iv"])
    assert scaled["premium"] != pytest.approx(fixed["premium"])


def test_low_premium_is_skipped_and_counted():
    spec = spec_of()
    sb, _, ctx = world(rows=rows_for(price=0.5), vix_fn=lambda i: 20.0)
    e = mk_entry(sb, 40, spec)
    assert ops.price_entry(e, spec, ctx, ops.ProxyParams())["skipped"] == "low_premium"
    c = ops.attach_proxy([e], spec, ctx)
    assert c["skipped_low_premium"] == 1 and "opt_ret" not in e.outcomes


def test_attach_proxy_fills_outcomes():
    spec = spec_of()
    sb, _, ctx = world(rows=rows_for(n=160), spy_rows=rows_for(n=160, price=400.0, amp=0.006,
                                                              freq=0.5))
    e = mk_entry(sb, 100, spec)
    c = ops.attach_proxy([e], spec, ctx)
    assert c["priced"] == 1
    for key in ("opt_ret", "stop_premium_fraction", "entry_iv", "rv", "k", "vix_pct252",
                "vix9d_ratio", "vix3m_ratio", "premium"):
        assert key in e.outcomes and math.isfinite(e.outcomes[key]), key


# ---------------------------------------------------------------------------
# Grids
# ---------------------------------------------------------------------------

def test_every_grid_contains_current_value_for_all_groups():
    profiles = ops.load_profiles()
    specs = ops.build_specs(profiles, ops.load_thresholds())
    assert len(specs) == 6
    for spec in specs:
        grids = ops.sweep_grids(spec)
        for name, g in grids.items():
            assert g["current"] in g["grid"], (spec.label, name)
        assert grids["target_delta"]["grid"] == [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8]
        assert grids["trend_floor"]["grid"] == [0, 20, 30, 40, 50, 60]
        assert grids["score_floor"]["grid"] == [35, 45, 55, 65]
        assert len(grids["atr"]["grid"]) == 12
        if spec.horizon == "SemiAnnual":
            assert "dte_multiplier" in grids and "dte" not in grids
            assert grids["dte_multiplier"]["grid"] == [1.5, 2.0, 3.0]
        else:
            assert "dte" in grids and "dte_multiplier" not in grids
    by = {s.label: ops.sweep_grids(s) for s in specs}
    assert by["Intraday|Bullish"]["dte"]["grid"] == [23, 30, 45, 58]
    assert by["Swing|Bearish"]["dte"]["grid"] == [36, 45, 60, 71]
    assert by["Intraday|Bullish"]["trend_floor"]["current"] == 0      # exempt == floor 0
    assert by["Swing|Bullish"]["trend_floor"]["current"] == 30.0


# ---------------------------------------------------------------------------
# Sweep statistics
# ---------------------------------------------------------------------------

def _meta(n_sel, n_held, n_months_sel=10, n_months_held=8):
    meta, ids_sel, ids_held = {}, [], []
    for i in range(n_sel):
        meta[("s", i)] = (f"2023-{(i % n_months_sel) + 1:02d}", "selection")
        ids_sel.append(("s", i))
    for i in range(n_held):
        meta[("h", i)] = (f"2025-{(i % n_months_held) + 1:02d}", "heldout")
        ids_held.append(("h", i))
    return meta, ids_sel, ids_held


def _noise(meta, i):
    return 1.0 if int(meta[i][0][-2:]) % 2 == 0 else -1.0


def _points(meta, levels, current):
    """levels: {point: level}; point value = level + month noise (so the diff vs current has
    a month-level spread); current = 0."""
    pv = {}
    for p, lvl in levels.items():
        pv[p] = {i: lvl + _noise(meta, i) for i in meta}
    pv[current] = {i: 0.0 for i in meta}
    return pv


def test_bonferroni_threshold_increases_with_k():
    assert ops.bonferroni_z(1) == pytest.approx(2.0, abs=1e-6)
    zs = [ops.bonferroni_z(k) for k in (1, 3, 6, 11, 20)]
    assert zs == sorted(zs) and len(set(zs)) == len(zs)
    assert ops.bonferroni_z(11) > 2.5


def test_paired_diff_with_month_cluster_se_hand_example():
    meta = {(i,): (("2024-01" if i < 2 else "2024-02"), "selection") for i in range(4)}
    cur = {(i,): 1.0 for i in range(4)}
    alt = {(0,): 2.0, (1,): 2.0, (2,): 4.0, (3,): 4.0}          # diffs 1,1,3,3
    r = ops.analyse_sweep("x", True, [1, 2], 1, {1: cur, 2: alt}, meta)
    row = r["points"]["2"]["selection"]
    assert row["n"] == 4 and row["diff"] == pytest.approx(2.0)
    assert row["se"] == pytest.approx(1.0)
    assert r["k_comparisons"] == 1


def test_unpaired_arm_means_with_month_cluster_se_hand_example():
    meta = {1: ("A", "selection"), 2: ("A", "selection"), 3: ("A", "selection"),
            4: ("B", "selection"), 5: ("A", "selection"), 6: ("A", "selection"),
            7: ("B", "selection"), 8: ("B", "selection")}
    cur = {1: 1.0, 2: 1.0, 3: 1.0, 4: 5.0}
    alt = {5: 2.0, 6: 4.0, 7: 4.0, 8: 6.0}
    r = ops.analyse_sweep("x", False, [1, 2], 1, {1: cur, 2: alt}, meta)
    row = r["points"]["2"]["selection"]
    assert row["diff"] == pytest.approx(2.0)
    assert row["se"] == pytest.approx(0.5)                      # hand: contribs 0.25 / -0.25
    assert row["n"] == 4 and row["n_current"] == 4
    # the two modes are not the same calculation: paired needs shared ids
    rp = ops.analyse_sweep("x", True, [1, 2], 1, {1: cur, 2: alt}, meta)
    assert rp["points"]["2"]["selection"]["n"] == 0


def test_plateau_pass_gives_candidate_change():
    meta, _, _ = _meta(100, 80)
    pv = _points(meta, {10: -0.5, 30: 0.9, 40: 1.0, 50: 0.95}, current=20)
    r = ops.analyse_sweep("target_delta", True, [10, 20, 30, 40, 50], 20, pv, meta,
                          iv_modelled=False)
    assert r["k_comparisons"] == 4
    assert r["winner"] == "40"
    assert r["verdict"] == "candidate change, held-out confirmed"
    assert r["recommendation"] == {"value": "40"}
    assert r["iv_modelled"] is False


def test_single_peak_is_peak_no_recommendation():
    meta, _, _ = _meta(100, 80)
    pv = _points(meta, {10: 0.0, 30: 0.0, 40: 1.0, 50: 0.0}, current=20)
    r = ops.analyse_sweep("target_delta", True, [10, 20, 30, 40, 50], 20, pv, meta)
    assert r["winner"] == "40"
    assert r["verdict"] == "peak, no recommendation"
    assert r["recommendation"] is None
    assert r["plateau"]["ok"] is False


def test_adjacent_winner_with_good_outer_neighbour_passes():
    # the current-value side is the baseline and is exempt; only the OUTER side is checked
    meta, _, _ = _meta(100, 80)
    pv = _points(meta, {10: -0.5, 30: 1.0, 40: 0.95, 50: 0.9}, current=20)
    r = ops.analyse_sweep("x", True, [10, 20, 30, 40, 50], 20, pv, meta, iv_modelled=False)
    assert r["winner"] == "30"
    assert r["plateau"]["ok"] is True
    assert [n["point"] for n in r["plateau"]["neighbours"]] == ["40"]
    assert r["verdict"] == "candidate change, held-out confirmed"
    assert r["recommendation"] == {"value": "30"}


def test_adjacent_winner_with_poor_outer_neighbour_fails():
    meta, _, _ = _meta(100, 80)
    pv = _points(meta, {10: -0.5, 30: 1.0, 40: 0.0, 50: 0.0}, current=20)
    r = ops.analyse_sweep("x", True, [10, 20, 30, 40, 50], 20, pv, meta)
    assert r["winner"] == "30"
    assert r["plateau"]["ok"] is False
    assert r["verdict"] == "peak, no recommendation" and r["recommendation"] is None


def test_winner_below_current_uses_the_lower_outer_neighbour():
    meta, _, _ = _meta(100, 80)
    pv = _points(meta, {10: 0.95, 15: 1.0, 30: -0.5, 40: -0.5}, current=20)
    r = ops.analyse_sweep("x", True, [10, 15, 20, 30, 40], 20, pv, meta)
    assert r["winner"] == "15"
    assert [n["point"] for n in r["plateau"]["neighbours"]] == ["10"]
    assert r["plateau"]["ok"] is True


def test_edge_winner_has_no_outer_neighbour_and_fails():
    meta, _, _ = _meta(100, 80)
    pv = _points(meta, {10: -0.5, 30: 0.5, 40: 0.9, 50: 1.0}, current=20)
    r = ops.analyse_sweep("x", True, [10, 20, 30, 40, 50], 20, pv, meta)
    assert r["winner"] == "50"
    assert r["plateau"]["ok"] is False and r["plateau"]["edge"] is True
    assert r["verdict"] == "peak, no recommendation" and r["recommendation"] is None


def test_two_dimensional_grid_uses_outer_manhattan_neighbours():
    meta, _, _ = _meta(100, 80)
    pts = [(s, t) for s in (1.0, 1.5, 2.0) for t in (2.0, 2.5, 3.0, 4.0)]
    cur = (1.5, 3.0)
    levels = {p: -0.5 for p in pts}
    levels.update({(1.5, 4.0): 1.0, (1.0, 4.0): 0.95, (2.0, 4.0): 0.95})
    pv = _points(meta, {p: v for p, v in levels.items() if p != cur}, current=cur)
    nb = ops._grid_neighbours(pts)
    r = ops.analyse_sweep("atr", True, pts, cur, pv, meta, neighbours=nb,
                          coords=ops._grid_coords(pts))
    assert r["winner"] == "1.5/4"
    shown = {n["point"] for n in r["plateau"]["neighbours"]}
    # (1.5, 3) is the current cell (closer to it), so it is not an outer neighbour
    assert shown == {"1/4", "2/4"}
    assert r["plateau"]["ok"] is True
    # the target-axis edge at 4.0 has no outer neighbour along the target axis
    levels[(1.0, 4.0)] = -0.5
    pv2 = _points(meta, {p: v for p, v in levels.items() if p != cur}, current=cur)
    r2 = ops.analyse_sweep("atr", True, pts, cur, pv2, meta, neighbours=nb,
                           coords=ops._grid_coords(pts))
    assert r2["plateau"]["ok"] is False


def test_heldout_requirements_block_recommendation():
    meta, _, _ = _meta(100, 59)                    # n_held < 60
    pv = _points(meta, {10: -0.5, 30: 0.9, 40: 1.0, 50: 0.95}, current=20)
    r = ops.analyse_sweep("x", True, [10, 20, 30, 40, 50], 20, pv, meta)
    assert r["verdict"] == "no evidence to change" and r["recommendation"] is None
    # held-out going the wrong way also blocks
    meta2, _, held = _meta(100, 80)
    pv2 = _points(meta2, {10: -0.5, 30: 0.9, 40: 1.0, 50: 0.95}, current=20)
    for i in held:
        pv2[40][i] = pv2[20][i] - 1.0
    r2 = ops.analyse_sweep("x", True, [10, 20, 30, 40, 50], 20, pv2, meta2)
    assert r2["verdict"] != "candidate change, held-out confirmed"


def test_more_comparisons_raise_the_selection_bar():
    meta, _, _ = _meta(100, 80)
    # a modest but significant-at-2SE effect at k=1 fails once k is large
    pv1 = _points(meta, {2: 0.45}, current=1)
    r1 = ops.analyse_sweep("x", True, [1, 2], 1, pv1, meta)
    levels = {p: 0.45 if p == 2 else 0.0 for p in range(2, 30)}
    pv2 = _points(meta, levels, current=1)
    r2 = ops.analyse_sweep("x", True, [1] + list(range(2, 30)), 1, pv2, meta)
    assert r2["z_threshold"] > r1["z_threshold"]
    assert r2["k_comparisons"] == 28 and r1["k_comparisons"] == 1


def test_no_effect_sweep_cannot_recommend():
    meta, _, _ = _meta(100, 80)
    base = {i: _noise(meta, i) + 0.3 for i in meta}
    pv = {p: dict(base) for p in (23, 30, 45)}
    r = ops.analyse_sweep("dte_multiplier", True, [23, 30, 45], 23, pv, meta)
    assert r["no_effect"] is True
    assert r["verdict"] == "no evidence to change" and r["recommendation"] is None


def test_multiplier_sweep_on_intraday_is_a_priced_no_effect():
    spec = spec_of("Intraday", hold_min=0, hold_max=2, tgt=2.0, stp=1.5)
    sb, _, ctx = world(vix_fn=lambda i: 20.0 + (i % 5))
    ents = [mk_entry(sb, t, spec) for t in range(30, 70, 3)]
    pts = [(m, ops.ProxyParams(dte=ops.dte_window(0, 2, m)[0])) for m in (1.5, 2.0, 3.0)]
    assert {p.dte for _, p in pts} == {23}
    r = ops.paired_sweep("dte_multiplier", ents, spec, ctx, pts, 2.0)
    assert r["no_effect"] is True and r["recommendation"] is None


def test_selection_excludes_purged_and_other_entries():
    meta = {1: ("2024-12", "purged"), 2: ("2024-12", "selection"), 3: ("2025-01", "heldout"),
            4: ("2026-01", "other"), 5: ("2024-11", "selection")}
    cur = {i: 0.0 for i in meta}
    alt = {i: 1.0 for i in meta}
    r = ops.analyse_sweep("x", True, [1, 2], 1, {1: cur, 2: alt}, meta)
    assert r["points"]["2"]["selection"]["n"] == 2
    assert r["points"]["2"]["heldout"]["n"] == 1


def test_sweep_meta_uses_outcome_purge():
    spec = spec_of()
    sb, _, ctx = world()
    a = mk_entry(sb, 40, spec)
    a.date, a.exit_date = "2024-12-30", "2025-01-10"           # purged
    b = mk_entry(sb, 41, spec)
    b.date, b.exit_date = "2025-03-03", "2025-03-10"           # held-out
    meta = ops.entry_meta([a, b])
    assert meta[ops.entry_id(a)][1] == "purged" and meta[ops.entry_id(b)][1] == "heldout"


# ---------------------------------------------------------------------------
# VIX context
# ---------------------------------------------------------------------------

def _ctx_entry(date, exit_date, pct, iv, ret, r9=1.0, r3=0.9, fwd=0.1):
    return ops.Entry(symbol="X", horizon="Swing", direction="Bullish", date=date, idx=0,
                     composite=60.0, trend=60.0, renorm=60.0, atr=1.0, exit_date=exit_date,
                     hold_bars=5, touch="none",
                     outcomes={"opt_ret": ret, "vix_pct252": pct, "entry_iv": iv,
                               "vix9d_ratio": r9, "vix3m_ratio": r3, "fwd_atr": fwd})


def test_vix_terciles_come_from_selection_only():
    sel = [_ctx_entry("2023-01-02", "2023-01-20", p, 0.3, 0.1) for p in
           (5, 10, 20, 40, 50, 60, 80, 90, 95)]
    held = [_ctx_entry("2025-02-03", "2025-02-20", p, 0.3, 0.1) for p in (1, 2, 3, 99, 98, 97)]
    r1 = ops.vix_context(sel + held, spec_of(), {"max_iv_abs": 70.0})
    r2 = ops.vix_context(sel + [_ctx_entry("2025-02-03", "2025-02-20", 50, 0.3, 0.1)],
                         spec_of(), {"max_iv_abs": 70.0})
    assert r1["terciles"]["cuts"] == r2["terciles"]["cuts"]
    lo, hi = r1["terciles"]["cuts"]
    assert 20 < lo < 50 < hi < 90
    assert sum(b["n"] for b in r1["terciles"]["buckets"].values()) == 15
    assert r1["iv_modelled"] is True


def test_vix_context_term_structure_and_iv_gate_buckets():
    es = [
        _ctx_entry("2023-01-02", "2023-01-20", 10, 0.30, 0.2, r9=1.10, r3=1.05),   # pass
        _ctx_entry("2023-02-02", "2023-02-20", 50, 0.45, -0.1, r9=0.90, r3=0.90),  # caution
        _ctx_entry("2023-03-02", "2023-03-20", 90, 0.60, -0.4, r9=0.95, r3=0.95),  # reject
        _ctx_entry("2023-04-03", "2023-04-20", 90, 0.75, -0.6, r9=1.20, r3=1.10),  # reject, >70
    ]
    r = ops.vix_context(es, spec_of(), {"max_iv_abs": 70.0})
    ts = r["term_structure"]
    assert ts["vix9d_over_vix"]["backwardation"]["opt_ret"]["n"] == 2
    assert ts["vix9d_over_vix"]["contango"]["opt_ret"]["n"] == 2
    assert ts["vix_over_vix3m"]["backwardation"]["opt_ret"]["n"] == 2
    g = r["iv_gate"]
    assert g["thresholds"] == {"pass_max": 34, "caution_max": 55, "max_iv_abs": 70.0}
    assert g["buckets"]["pass"]["opt_ret"]["n"] == 1
    assert g["buckets"]["caution"]["opt_ret"]["n"] == 1
    assert g["buckets"]["reject"]["opt_ret"]["n"] == 2
    assert g["share"]["pass"] == pytest.approx(0.25)
    assert g["share_over_max_iv_abs"] == pytest.approx(0.25)
    assert g["iv_modelled"] is True


def test_intraday_iv_gate_is_null():
    es = [_ctx_entry("2023-01-02", "2023-01-20", 10, 0.30, 0.2)]
    r = ops.vix_context(es, spec_of("Intraday", hold_min=0, hold_max=2), {"max_iv_abs": 70.0})
    assert r["iv_gate"]["thresholds"]["pass_max"] is None
    assert r["iv_gate"]["buckets"]["none"]["opt_ret"]["n"] == 1


def test_stop_premium_report_buckets():
    es = []
    for frac, ret in ((0.50, 0.3), (0.65, 0.2), (0.75, -0.2), (0.90, -0.5)):
        e = _ctx_entry("2023-01-02", "2023-01-20", 10, 0.3, ret)
        e.outcomes["stop_premium_fraction"] = frac
        es.append(e)
    r = ops.stop_premium_report(es, spec_of())            # Swing threshold 0.7
    assert r["threshold"] == 0.7
    assert r["share_passing"]["0.6"] == pytest.approx(0.25)
    assert r["share_passing"]["0.7"] == pytest.approx(0.5)
    assert r["share_passing"]["0.8"] == pytest.approx(0.75)
    assert r["pass"]["opt_ret"]["n"] == 2 and r["caution"]["opt_ret"]["n"] == 2
    assert r["pass"]["opt_ret"]["mean"] == pytest.approx(0.25)
    assert r["distribution"]["n"] == 4 and r["iv_modelled"] is True


# ---------------------------------------------------------------------------
# Whole-study integration
# ---------------------------------------------------------------------------

def test_proxy_section_end_to_end_and_deterministic():
    spec = spec_of()
    sb, _, ctx = world(rows=rows_for(n=200), spy_rows=rows_for(n=200, price=400.0, amp=0.006,
                                                              freq=0.5),
                       vix_fn=lambda i: 15.0 + (i % 11))
    def build():
        es = [mk_entry(sb, t, spec) for t in range(30, 150, 2)]
        for e in es:
            e.exit_date = sb.dates[e.idx + 10]
        return es
    out1 = ops.proxy_section(build(), spec, ctx)
    out2 = ops.proxy_section(build(), spec, ctx)
    assert ops.dumps_canonical(out1) == ops.dumps_canonical(out2)
    assert out1["iv_modelled"] is True
    sw = out1["sweeps"]
    assert {"target_delta", "dte", "trend_floor", "trend_floor_underlying", "atr",
            "score_floor_composite", "score_floor_renormalised"} <= set(sw)
    for name, s in sw.items():
        assert s["iv_modelled"] is (name != "trend_floor_underlying"), name
        assert "k_comparisons" in s and "z_threshold" in s
    assert sw["target_delta"]["selection_score"] == "renormalised"
    assert sw["score_floor_composite"]["verdict_cap"] == "thin"
    assert sw["score_floor_renormalised"]["verdict_cap"] == "thin"
    assert set(out1["fixed_k_sensitivity"]) == {"vix_scaled", "k=1.0", "k=1.2", "k=1.4"}
    assert "band_edges" in sw["target_delta"]
    assert set(sw["target_delta"]["band_edges"]) == {"0.3", "0.7"}


def test_proxy_section_without_vix_is_labelled_skipped():
    spec = spec_of()
    sb, spy, _ = world()
    ctx = ops.ProxyContext({"AAA": sb}, spy, None)
    out = ops.proxy_section([mk_entry(sb, 40, spec)], spec, ctx)
    assert out["skipped"] and out["iv_modelled"] is True


def test_run_study_carries_proxy_blocks(monkeypatch):
    profiles = ops.load_profiles()
    thresholds = ops.load_thresholds()
    raw = {"SPY": rows_for(n=700, start=dt.date(2019, 1, 1), price=300.0, amp=0.01, freq=0.3),
           "S0": rows_for(n=700, start=dt.date(2019, 1, 1), amp=0.02, freq=0.7),
           "S1": rows_for(n=700, start=dt.date(2019, 1, 1), amp=0.02, freq=0.4)}
    uni, spy, _ = ops.build_universe(raw, max_symbols=0, min_bars=500)
    kwargs = dict(vix=ops.load_vix(), strides={"Intraday": 40, "Swing": 21, "SemiAnnual": 63})
    r1 = ops.run_study(uni, spy, profiles, thresholds, **kwargs)
    r2 = ops.run_study(uni, spy, profiles, thresholds, **kwargs)
    assert ops.dumps_canonical(r1) == ops.dumps_canonical(r2)
    for label, g in r1["groups"].items():
        assert "proxy" in g and g["proxy"]["iv_modelled"] is True, label
    assert "dte_multiplier" in r1["groups"]["SemiAnnual|Bullish"]["proxy"]["sweeps"]
    assert "dte" in r1["groups"]["Swing|Bearish"]["proxy"]["sweeps"]


def test_modelled_iv_or_capped_sweep_never_recommends():
    meta, _, _ = _meta(100, 80)
    pv = _points(meta, {10: -0.5, 30: 0.9, 40: 1.0, 50: 0.95}, current=20)
    pts = [10, 20, 30, 40, 50]
    ok = ops.analyse_sweep("x", True, pts, 20, pv, meta, iv_modelled=False)
    assert ok["verdict"] == "candidate change, held-out confirmed"
    for kw in ({"iv_modelled": True}, {"iv_modelled": False, "verdict_cap": "thin"},
               {"iv_modelled": True, "verdict_cap": "thin"}):
        r = ops.analyse_sweep("x", True, pts, 20, pv, meta, **kw)
        assert r["verdict"] == "capped: modelled-IV evidence, no recommendation"
        assert r["recommendation"] is None
        assert r["winner"] == "40" and r["plateau"]["ok"] is True       # numbers kept
        assert r["points"]["40"]["selection"]["diff"] == pytest.approx(ok["points"]["40"]["selection"]["diff"])
