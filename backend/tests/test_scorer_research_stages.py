"""STOCKS-HORIZON-T3 ticket 08c (part 1): scorer_research stages (views, weight grid,
Stage A, Stage B selection, holdout evaluation, result classes, ticket-09 inputs).

Synthetic data only: numpy-built signal columns, plus a small seeded random-walk bar
series replayed through ``signals.replay_symbol`` for the live-score parity test. No
database, no real data.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import time

import numpy as np
import pytest

from app.services.scorer_research import signals as sg
from app.services.scorer_research import stages, stats

RULES = ("trend", "pullback", "trigger", "vol")
LIVE_W = {"trend": 0.35, "pullback": 0.25, "trigger": 0.3, "vol": 0.1}
TRAIN_LO, TRAIN_HI = dt.date(2017, 3, 1), dt.date(2020, 12, 31)
VAL_LO, VAL_HI = dt.date(2021, 3, 1), dt.date(2024, 12, 31)
HOLD_LO, HOLD_HI = dt.date(2010, 11, 1), dt.date(2016, 12, 31)
WEIGHTS = {"Swing": dict(LIVE_W), "Position": dict(LIVE_W)}


# --------------------------------------------------------------------------- data

def mk(cells, *, n_months=46, per_month=60, seed=1, start=(2017, 3), n_symbols=40, segment="TRAIN"):
    """Columnar signals like ``signals.read_signal_file`` for the given cells.

    cell keys: horizon, direction, plant (None | rule name | "all"), sign, strength,
    noise, per_month, n_months. Rule scores are uniform 0..100; r_gross is the planted
    standardised rule score (times sign * strength) plus gaussian noise.
    """
    rng = np.random.default_rng(seed)
    k0 = stats.month_key(*start)
    parts = []
    for c in cells:
        pm = c.get("per_month", per_month)
        nm = c.get("n_months", n_months)
        n = pm * nm
        scores = rng.integers(0, 101, size=(n, 4))
        z = (scores - 50) / 29.0
        plant = c.get("plant")
        if plant is None:
            drive = np.zeros(n)
        elif plant == "all":
            drive = 2.0 * z.mean(axis=1)
        else:
            drive = z[:, RULES.index(plant)]
        r = c.get("sign", 1) * c.get("strength", 0.8) * drive + c.get("noise", 0.6) * rng.standard_normal(n)
        month = np.repeat(k0 + np.arange(nm, dtype=np.int64), pm)
        t, p, g, v = (scores[:, k].astype(float) for k in range(4))
        live = np.round(((t * LIVE_W["trend"] + p * LIVE_W["pullback"]) + g * LIVE_W["trigger"])
                        + v * LIVE_W["vol"])
        parts.append({
            "month": month, "trend": scores[:, 0], "pullback": scores[:, 1],
            "trigger": scores[:, 2], "vol": scores[:, 3], "live_score": live.astype(np.int64),
            "r_gross": r, "r_net": r - 0.02, "fwd_atr_gross": 1.5 * r, "fwd_atr_net": 1.5 * r - 0.03,
            "entry": np.full(n, 100.0), "atr": np.full(n, 2.0),
            "outcome": np.where(r >= 0.5, "win", np.where(r <= -0.5, "loss", "flat")),
            "symbol": np.array(["S%02d" % k for k in rng.integers(0, n_symbols, size=n)]),
            "date": np.array(["%d-%02d-15" % (m // 12, m % 12 + 1) for m in month]),
            "horizon": np.full(n, c["horizon"]), "direction": np.full(n, c["direction"]),
            "segment": np.full(n, segment),
        })
    cols = {k: np.concatenate([p_[k] for p_ in parts]) for k in parts[0]}
    cols["i"] = np.arange(len(cols["month"]), dtype=np.int64)
    return cols


def four_cells(**kw):
    return [dict(horizon=h, direction=d, **kw) for h in ("Swing", "Position") for d in ("Bullish", "Bearish")]


def months_of(lo, hi):
    return stages.segment_months(lo, hi)


# --------------------------------------------------------------------- jsonable

def test_jsonable_converts_numpy_nan_inf_tuples_arrays_and_variants():
    obj = {"a": np.float64(1.5), "b": np.int64(3), "c": float("nan"), "d": float("inf"), "e": (1, 2),
           "f": np.array([1.0, np.nan]), "g": np.bool_(True), "h": stages.equal_variant(),
           "i": {np.str_("k"): [np.float32(0.5), None]}}
    out = stages.jsonable(obj)
    assert out == {"a": 1.5, "b": 3, "c": None, "d": None, "e": [1, 2], "f": [1.0, None], "g": True,
                   "h": {"name": "equal", "weights": [0.25, 0.25, 0.25, 0.25]}, "i": {"k": [0.5, None]}}
    assert type(out["a"]) is float and type(out["b"]) is int and out["g"] is True
    json.dumps(out, allow_nan=False)


# --------------------------------------------------------------------- variants and grid

def test_variants():
    live = stages.live_variant(LIVE_W)
    assert live.name == "live" and live.weights == (0.35, 0.25, 0.3, 0.1)
    assert stages.equal_variant() == stages.Variant("equal", (0.25, 0.25, 0.25, 0.25))
    assert stages.trend_variant() == stages.Variant("trend_only", (1.0, 0.0, 0.0, 0.0))
    with pytest.raises(Exception):
        live.name = "x"  # frozen


def test_weight_grid_has_286_unique_lexicographic_tenths():
    g = stages.weight_grid()
    assert len(g) == 286 and len(set(g)) == 286
    ints = [tuple(round(x * 10) for x in w) for w in g]
    assert ints == sorted(ints)
    assert all(sum(i) == 10 for i in ints)
    assert ints[0] == (0, 0, 0, 10) and ints[-1] == (10, 0, 0, 0)
    for w, i in zip(g, ints):
        assert w == tuple(k / 10 for k in i)


def test_variant_scores_corner_cases_and_half_even_rounding():
    cols = {"trend": np.array([0, 50, 100, 2, 3, 1]), "pullback": np.array([0, 10, 20, 0, 0, 0]),
            "trigger": np.array([0, 20, 30, 0, 0, 0]), "vol": np.array([0, 30, 40, 0, 0, 0])}
    assert np.array_equal(stages.variant_scores(cols, (1.0, 0.0, 0.0, 0.0)), [0, 50, 100, 2, 3, 1])
    assert np.array_equal(stages.variant_scores(cols, (0.0, 1.0, 0.0, 0.0)), [0, 10, 20, 0, 0, 0])
    assert np.array_equal(stages.variant_scores(cols, (0.0, 0.0, 1.0, 0.0)), [0, 20, 30, 0, 0, 0])
    assert np.array_equal(stages.variant_scores(cols, (0.0, 0.0, 0.0, 1.0)), [0, 30, 40, 0, 0, 0])
    s = stages.variant_scores(cols, (0.25, 0.25, 0.25, 0.25))
    assert s.dtype == np.float64
    # rows 3,4,5: 0.5 -> 0 and 0.75 -> 1 and 0.25 -> 0 (half to even, like Python round)
    assert list(s[3:]) == [0.0, 1.0, 0.0]
    rng = np.random.default_rng(5)
    cols = {k: rng.integers(0, 101, size=500) for k in RULES}
    w = (0.35, 0.25, 0.3, 0.1)
    expect = [round(((int(cols["trend"][k]) * w[0] + int(cols["pullback"][k]) * w[1])
                     + int(cols["trigger"][k]) * w[2]) + int(cols["vol"][k]) * w[3]) for k in range(500)]
    assert list(stages.variant_scores(cols, w)) == expect


def _walk(seed, n=640, start=dt.date(2019, 1, 1), sigma=0.012, amp=0.003, period=170):
    rng = np.random.default_rng(seed)
    days, d = [], start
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


def test_variant_scores_with_live_weights_equal_live_score_from_replay(tmp_path):
    total = 0
    for horizon in sg.SCORING_HORIZONS:
        for direction in sg.DIRECTIONS:
            sigs, counters = [], None
            for seed in (11, 12):
                s, c = sg.replay_symbol("SYN%d" % seed, _walk(seed), None, horizon, direction,
                                        dt.date(2000, 1, 1), dt.date(2100, 1, 1), segment="TRAIN")
                sigs.extend(s)
                counters = c
            if not sigs:
                continue
            path = tmp_path / ("sig_%s_%s.jsonl.gz" % (horizon, direction))
            sg.write_signal_file(path, sigs)
            cols = sg.read_signal_file(path)
            w = stages.live_variant(counters.weights)
            got = stages.variant_scores(cols, w.weights)
            assert np.array_equal(got, cols["live_score"].astype(np.float64)), (horizon, direction)
            total += len(sigs)
    assert total >= 20  # the parity claim is not vacuous


# ------------------------------------------------------------------ months and cells

def test_segment_months_train_is_46_consecutive_months():
    m = stages.segment_months(TRAIN_LO, TRAIN_HI)
    assert m.dtype == np.int64 and len(m) == 46
    assert m[0] == stats.month_key(2017, 3) and m[-1] == stats.month_key(2020, 12)
    assert np.array_equal(np.diff(m), np.ones(45, dtype=np.int64))
    assert len(stages.segment_months(VAL_LO, VAL_HI)) == 46
    assert list(stages.segment_months(dt.date(2016, 11, 5), dt.date(2017, 2, 1))) == [
        stats.month_key(2016, 11), stats.month_key(2016, 12), stats.month_key(2017, 1), stats.month_key(2017, 2)]


def test_cell_rows_selects_one_horizon_and_direction():
    cols = mk([dict(horizon="Swing", direction="Bullish"), dict(horizon="Swing", direction="Bearish"),
               dict(horizon="Position", direction="Bullish")], n_months=2, per_month=3)
    m = stages.cell_rows(cols, "Swing", "Bearish")
    assert m.dtype == bool and m.sum() == 6
    assert set(cols["horizon"][m]) == {"Swing"} and set(cols["direction"][m]) == {"Bearish"}
    assert stages.cell_rows(cols, "Position", "Bearish").sum() == 0


# -------------------------------------------------------------------- cell_report

def _hand_cols():
    """Months 0..2: 30 visible rows each with score 35..64 and r = score (IC +1), month 0
    also holds 5 invisible rows (score 10, r = +100). Month 3: 29 visible rows (not qualifying)."""
    k0 = stats.month_key(2018, 1)
    score, r, month = [], [], []
    for m in range(3):
        score += list(range(35, 65)); r += [float(x) for x in range(35, 65)]; month += [k0 + m] * 30
    score += [10] * 5; r += [100.0] * 5; month += [k0] * 5
    score += list(range(35, 64)); r += [float(x) for x in range(35, 64)]; month += [k0 + 3] * 29
    n = len(score)
    r = np.array(r)
    cols = {"month": np.array(month, dtype=np.int64), "r_gross": r, "r_net": r - 1.0,
            "fwd_atr_gross": r * 2, "fwd_atr_net": r * 2 - 1.0,
            "outcome": np.full(n, "win"), "symbol": np.array(["S%d" % (k % 7) for k in range(n)]),
            "horizon": np.full(n, "Swing"), "direction": np.full(n, "Bullish")}
    return cols, np.array(score, dtype=float), k0 + np.arange(4, dtype=np.int64)


def test_cell_report_hand_case_views_bands_and_counts():
    cols, scores, all_m = _hand_cols()
    mask = np.ones(len(scores), dtype=bool)
    rep = stages.cell_report(cols, mask, scores, all_m, with_ci=False)
    assert rep["n_all"] == 124 and rep["n_visible"] == 119
    uv = rep["user_view"]
    assert uv["qualifying_months"] == 3
    assert uv["decisive"] == 90            # the 29-row month does not qualify
    assert uv["inconclusive"] is True      # 3 months < 36
    assert uv["ic"] == pytest.approx(1.0)
    assert uv["pooled_ic"] == pytest.approx(1.0)
    assert uv["quintiles"]["nondecreasing_steps"] == 4
    assert "ic_ci" not in uv and "spread_ci" not in uv["quintiles"]
    av = rep["all_view"]
    assert av["ic"] is not None and av["ic"] < 1.0   # the 5 invisible high-R rows drag it down
    # month 0: PASS rows 55..64 -> mean 59.5, REJECT 5 rows at r=100 -> -40.5; other months lack REJECT rows
    assert av["band_spread"]["qualifying_months"] == 1
    assert av["band_spread"]["mean"] == pytest.approx(-40.5)
    assert "ci" not in av["band_spread"]
    assert av["bands"]["PASS"]["n"] == 39 and av["bands"]["CAUTION"]["n"] == 80
    assert av["bands"]["REJECT"] == {"n": 5, "mean_r_gross": pytest.approx(100.0)}
    sec = rep["secondary"]
    assert sec["ic_r_net"] == pytest.approx(1.0) and sec["ic_fwd_atr_gross"] == pytest.approx(1.0)
    assert sec["ic_fwd_atr_net"] == pytest.approx(1.0)
    vis = scores >= 35
    assert sec["mean_r_gross"] == pytest.approx(float(cols["r_gross"][vis].mean()))
    assert sec["mean_r_net"] == pytest.approx(float(cols["r_net"][vis].mean()))
    json.dumps(stages.jsonable(rep), allow_nan=False)


def test_cell_report_empty_cell_does_not_raise():
    cols = mk([dict(horizon="Swing", direction="Bullish")], n_months=3, per_month=5)
    scores = stages.variant_scores(cols, (1.0, 0.0, 0.0, 0.0))
    mask = stages.cell_rows(cols, "Position", "Bearish")
    all_m = months_of(TRAIN_LO, TRAIN_HI)
    for with_ci in (False, True):
        rep = stages.cell_report(cols, mask, scores, all_m, with_ci=with_ci, resamples=20)
        assert rep["n_all"] == 0 and rep["n_visible"] == 0
        uv = rep["user_view"]
        assert uv["qualifying_months"] == 0 and uv["decisive"] == 0 and uv["inconclusive"] is True
        assert uv["ic"] is None and uv["pooled_ic"] is None
        assert rep["all_view"]["band_spread"]["mean"] is None
        assert rep["all_view"]["bands"]["PASS"] == {"n": 0, "mean_r_gross": None}
        json.dumps(stages.jsonable(rep), allow_nan=False)
    assert uv["ic_ci"] is None and uv["p_pos"] is None


def test_cell_report_with_ci_is_deterministic_and_brackets_the_point_estimate():
    cols = mk([dict(horizon="Swing", direction="Bullish", plant="trend")], seed=2)
    scores = stages.variant_scores(cols, (1.0, 0.0, 0.0, 0.0))
    all_m = months_of(TRAIN_LO, TRAIN_HI)
    mask = stages.cell_rows(cols, "Swing", "Bullish")
    a = stages.cell_report(cols, mask, scores, all_m, with_ci=True, resamples=80)
    b = stages.cell_report(cols, mask, scores, all_m, with_ci=True, resamples=80)
    assert a == b
    uv = a["user_view"]
    lo, hi = uv["ic_ci"]
    assert lo < uv["ic"] < hi and lo > 0
    assert uv["ic_ci_n_valid"] + uv["ic_ci_n_dropped"] == 80
    assert uv["p_pos"] == pytest.approx(1 / 81) and uv["p_neg"] > 0.9
    slo, shi = uv["ic_ci_symbol"]
    assert slo < uv["ic"] < shi
    q = uv["quintiles"]
    assert q["spread_ci"][0] > 0 and q["spread"] > 0 and q["nondecreasing_steps"] >= 3
    bs = a["all_view"]["band_spread"]
    assert bs["ci"][0] > 0 and bs["p_pos"] == pytest.approx(1 / 81)
    assert uv["qualifying_months"] == 46 and uv["inconclusive"] is False
    json.dumps(stages.jsonable(a), allow_nan=False)
    # the primary outcome is r_gross: the IC equals the stats-module IC of the visible rows
    vis = mask & (scores >= 35)
    ref = stats.equal_weight_mean(stats.monthly_ic(cols["month"][vis], scores[vis], cols["r_gross"][vis], all_m))
    assert uv["ic"] == pytest.approx(ref)


def test_cell_month_vectors_match_report():
    cols = mk([dict(horizon="Swing", direction="Bullish", plant="trend")], n_months=40, seed=3)
    scores = stages.variant_scores(cols, (0.5, 0.5, 0.0, 0.0))
    mask = stages.cell_rows(cols, "Swing", "Bullish")
    all_m = months_of(TRAIN_LO, TRAIN_HI)
    vec = stages.cell_month_vectors(cols, mask, scores, all_m)
    rep = stages.cell_report(cols, mask, scores, all_m, with_ci=False)
    assert set(vec) >= {"ic", "band_spread", "quintiles"}
    assert vec["ic"].shape == (46,) and vec["band_spread"].shape == (46,) and vec["quintiles"].shape == (46, 5)
    assert np.isnan(vec["ic"][40:]).all()          # months without rows
    assert stats.equal_weight_mean(vec["ic"]) == pytest.approx(rep["user_view"]["ic"])
    assert stats.equal_weight_mean(vec["band_spread"]) == pytest.approx(rep["all_view"]["band_spread"]["mean"])
    assert stats.quintile_summary(vec["quintiles"])["spread"] == pytest.approx(rep["user_view"]["quintiles"]["spread"])


# ----------------------------------------------------------------------- apply_family

def _fake(p_pos, p_neg, ci, inconclusive=False):
    return {"user_view": {"p_pos": p_pos, "p_neg": p_neg, "ic_ci": ci, "inconclusive": inconclusive}}


def test_apply_family_holm_each_tail_separately_and_classes():
    items = [_fake(0.001, 0.9, [0.01, 0.2]),      # adj 0.004 -> DISCRIMINATES
             _fake(0.01, 0.9, [0.01, 0.2]),       # adj 0.03 -> not < 0.025 -> NO EVIDENCE
             _fake(0.2, 0.001, [-0.3, -0.05]),    # p_neg 0.001*4 = 0.004 -> INVERTED
             _fake(None, None, None, True)]       # nan counts in m=4, INCONCLUSIVE
    stages.apply_family(items)
    uv = [it["user_view"] for it in items]
    assert uv[0]["p_adj_pos"] == pytest.approx(0.004)
    assert uv[1]["p_adj_pos"] == pytest.approx(0.03)
    assert uv[2]["p_adj_pos"] == pytest.approx(0.4)
    assert uv[3]["p_adj_pos"] is None and uv[3]["p_adj_neg"] is None
    assert uv[2]["p_adj_neg"] == pytest.approx(0.004)
    assert [u["class"] for u in uv] == ["DISCRIMINATES", "NO EVIDENCE", "INVERTED", "INCONCLUSIVE"]
    assert all(u["family_size"] == 4 for u in uv)
    # a CI that includes 0 cannot discriminate however small p is
    items = [_fake(0.0001, 0.9, [-0.01, 0.2])]
    stages.apply_family(items)
    assert items[0]["user_view"]["class"] == "NO EVIDENCE"
    with pytest.raises(ValueError):
        stages.apply_family([{"user_view": {"inconclusive": False}}])


# ----------------------------------------------------------------------------- stage_a

def test_stage_a_refuses_holdout_and_reports_family_one_per_segment():
    train = mk(four_cells(plant="trend"), n_months=46, per_month=40, seed=5)
    recent = mk(four_cells(), n_months=10, per_month=40, seed=6, start=(2025, 3), segment="RECENT")
    months = {"TRAIN": months_of(TRAIN_LO, TRAIN_HI), "RECENT": months_of(dt.date(2025, 3, 1), dt.date(2025, 12, 31))}
    with pytest.raises(ValueError, match="HOLDOUT is sealed"):
        stages.stage_a({"HOLDOUT": train}, {"HOLDOUT": months["TRAIN"]}, WEIGHTS)
    with pytest.raises(ValueError, match="HOLDOUT is sealed"):
        stages.stage_a({"TRAIN": train, "HOLDOUT": train}, {**months, "HOLDOUT": months["TRAIN"]}, WEIGHTS)
    res = stages.stage_a({"TRAIN": train, "RECENT": recent}, months, WEIGHTS, resamples=40)
    assert set(res) == {"TRAIN", "RECENT"}
    for seg in res:
        assert set(res[seg]) == {"Swing", "Position"}
        fam = [res[seg][h][d] for h in ("Swing", "Position") for d in ("Bullish", "Bearish")]
        adj = stats.holm_adjust([c["user_view"]["p_pos"] if c["user_view"]["p_pos"] is not None else float("nan")
                                 for c in fam])
        for c, a in zip(fam, adj):
            assert c["user_view"]["class"] in {"DISCRIMINATES", "NO EVIDENCE", "INVERTED", "INCONCLUSIVE"}
            assert c["user_view"]["family_size"] == 4
            if not math.isnan(a):
                assert c["user_view"]["p_adj_pos"] == pytest.approx(a)
    assert res["RECENT"]["Swing"]["Bullish"]["user_view"]["class"] == "INCONCLUSIVE"  # 10 months
    assert res["TRAIN"]["Swing"]["Bullish"]["n_all"] == 46 * 40
    json.dumps(stages.jsonable(res), allow_nan=False)


# ----------------------------------------------------------------------------- stage_b

TRAIN_M = months_of(TRAIN_LO, TRAIN_HI)
VAL_M = months_of(VAL_LO, VAL_HI)


@pytest.fixture(scope="module")
def planted_b():
    cells = [dict(horizon="Swing", direction="Bullish", plant="pullback"),
             dict(horizon="Swing", direction="Bearish", plant="pullback")]
    train = mk(cells, seed=3, per_month=60)
    val = mk(cells, seed=4, per_month=60, start=(2021, 3), segment="VALIDATION")
    t0 = time.perf_counter()
    res = stages.stage_b(train, val, TRAIN_M, VAL_M, WEIGHTS)
    return {"train": train, "val": val, "res": res, "seconds": time.perf_counter() - t0}


def test_stage_b_planted_signal_selects_weight_on_the_driving_rule(planted_b):
    res = planted_b["res"]
    assert set(res) == {"Swing", "Position"}
    sw = res["Swing"]
    assert sw["reason"] == "selected"
    assert sw["selected"]["weights"]["pullback"] >= 0.7
    assert sw["selected"]["J"] > sw["live"]["J"]
    assert set(sw["selected"]["ic"]) == {"TRAIN", "VALIDATION"}
    # Position has no rows at all: nothing is selected and the live cells are inconclusive
    assert res["Position"]["selected"] is None
    assert res["Position"]["reason"] == "live VALIDATION inconclusive (Bullish, Bearish)"
    json.dumps(stages.jsonable(res), allow_nan=False)


def test_stage_b_planted_signal_in_position_horizon_selects_trend_weight():
    cells = [dict(horizon="Position", direction=d, plant="trend") for d in ("Bullish", "Bearish")]
    train = mk(cells, seed=13, per_month=60)
    val = mk(cells, seed=14, per_month=60, start=(2021, 3), segment="VALIDATION")
    grid = [(0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0), (0.7, 0.1, 0.1, 0.1), (0.25, 0.25, 0.25, 0.25)]
    res = stages.stage_b(train, val, TRAIN_M, VAL_M, WEIGHTS, grid=grid)["Position"]
    assert res["reason"] == "selected" and res["selected"]["weights"]["trend"] == 0.7
    assert res["selected"]["J"] > res["live"]["J"]


def test_stage_b_lists_each_of_the_286_candidates_once_and_matches_the_rule(planted_b):
    sw = planted_b["res"]["Swing"]
    assert sw["candidates_tried"] == 286 and len(sw["candidates"]) == 286
    keys = [tuple(c["weights"][k] for k in RULES) for c in sw["candidates"]]
    assert sorted(keys) == stages.weight_grid() and len(set(keys)) == 286
    row = sw["candidates"][0]
    assert set(row) >= {"weights", "ic_train_bull", "ic_train_bear", "ic_val_bull", "ic_val_bear", "J",
                        "eligible", "inconclusive"}
    # J definition, eligibility and the documented tie-break, recomputed independently
    eligible = []
    for c in sw["candidates"]:
        if c["J"] is not None:
            assert c["J"] == pytest.approx((c["ic_val_bull"] + c["ic_val_bear"]) / 2)
        ok = (c["ic_train_bull"] or 0) > 0 and (c["ic_train_bear"] or 0) > 0 and not any(c["inconclusive"].values())
        assert c["eligible"] == ok
        if ok:
            eligible.append(c)
    assert eligible
    live = tuple(WEIGHTS["Swing"][k] for k in RULES)

    def key(c):
        w = tuple(c["weights"][k] for k in RULES)
        return (-round(c["J"], 12), round(sum(abs(a - b) for a, b in zip(w, live)), 12), w)

    best = min(eligible, key=key)
    assert sw["selected"]["weights"] == best["weights"] and sw["selected"]["J"] == best["J"]


def test_stage_b_candidate_numbers_equal_cell_report(planted_b):
    train, val = planted_b["train"], planted_b["val"]
    sw = planted_b["res"]["Swing"]
    cand = sw["candidates"][137]
    w = tuple(cand["weights"][k] for k in RULES)
    for seg, cols, months, tag in (("TRAIN", train, TRAIN_M, "train"), ("VALIDATION", val, VAL_M, "val")):
        scores = stages.variant_scores(cols, w)
        for d, short in (("Bullish", "bull"), ("Bearish", "bear")):
            rep = stages.cell_report(cols, stages.cell_rows(cols, "Swing", d), scores, months, with_ci=False)
            ic = rep["user_view"]["ic"]
            got = cand["ic_%s_%s" % (tag, short)]
            assert (got is None and ic is None) or got == pytest.approx(ic)
            assert cand["inconclusive"]["%s_%s" % (tag, short)] == rep["user_view"]["inconclusive"]


def test_stage_b_is_deterministic_and_reports_live():
    cells = [dict(horizon=h, direction=d, plant="trend") for h in ("Swing", "Position") for d in ("Bullish", "Bearish")]
    train = mk(cells, seed=8, per_month=40)
    val = mk(cells, seed=9, per_month=40, start=(2021, 3), segment="VALIDATION")
    grid = [(1.0, 0.0, 0.0, 0.0), (0.5, 0.5, 0.0, 0.0), (0.25, 0.25, 0.25, 0.25), (0.0, 0.0, 0.5, 0.5)]
    a = stages.stage_b(train, val, TRAIN_M, VAL_M, WEIGHTS, grid=grid)
    b = stages.stage_b(train, val, TRAIN_M, VAL_M, WEIGHTS, grid=grid)
    assert a == b
    assert a["Swing"]["candidates_tried"] == 4 and len(a["Swing"]["candidates"]) == 4
    live = a["Swing"]["live"]
    assert live["weights"] == WEIGHTS["Swing"]
    scores = stages.variant_scores(val, tuple(LIVE_W[k] for k in RULES))
    rep_b = stages.cell_report(val, stages.cell_rows(val, "Swing", "Bullish"), scores, VAL_M, with_ci=False)
    assert live["ic"]["VALIDATION"]["Bullish"] == pytest.approx(rep_b["user_view"]["ic"])
    assert live["J"] == pytest.approx((live["ic"]["VALIDATION"]["Bullish"] + live["ic"]["VALIDATION"]["Bearish"]) / 2)


def _tie_data():
    """Trigger and vol are always 0, so weight on them never changes the score."""
    cells = [dict(horizon="Swing", direction=d, plant="trend") for d in ("Bullish", "Bearish")]
    train = mk(cells, seed=21, per_month=50)
    val = mk(cells, seed=22, per_month=50, start=(2021, 3), segment="VALIDATION")
    for c in (train, val):
        c["trigger"] = np.zeros_like(c["trigger"])
        c["vol"] = np.zeros_like(c["vol"])
        c["trend"] = np.maximum(c["trend"], 40)       # keep scores visible
        c["pullback"] = np.maximum(c["pullback"], 40)
    return train, val


def test_stage_b_tie_break_smaller_distance_from_live_then_lexicographic():
    train, val = _tie_data()
    live = {"trend": 0.6, "pullback": 0.4, "trigger": 0.0, "vol": 0.0}
    w = {"Swing": live, "Position": live}
    # identical scores, identical J: the candidate closest to live wins, whatever the grid order
    far, near = (0.6, 0.4, 0.3, 0.0), (0.6, 0.4, 0.0, 0.0)
    for grid in ([far, near], [near, far]):
        res = stages.stage_b(train, val, TRAIN_M, VAL_M, w, grid=grid)["Swing"]
        assert res["reason"] == "selected"
        assert tuple(res["selected"]["weights"][k] for k in RULES) == near
    # same distance (0.2) and same J: the lexicographically smaller weight tuple wins
    a, b = (0.6, 0.4, 0.0, 0.2), (0.6, 0.4, 0.2, 0.0)
    for grid in ([a, b], [b, a]):
        res = stages.stage_b(train, val, TRAIN_M, VAL_M, w, grid=grid)["Swing"]
        assert tuple(res["selected"]["weights"][k] for k in RULES) == a
    rows = res["candidates"]
    assert rows[0]["J"] == rows[1]["J"]


def test_stage_b_no_eligible_candidate_when_train_ic_is_not_positive():
    cells = [dict(horizon="Swing", direction=d, plant="all", sign=-1, strength=1.2) for d in ("Bullish", "Bearish")]
    train = mk(cells, seed=31, per_month=50)
    val = mk([dict(horizon="Swing", direction=d, plant="all", strength=1.2) for d in ("Bullish", "Bearish")],
             seed=32, per_month=50, start=(2021, 3), segment="VALIDATION")
    grid = [(1.0, 0.0, 0.0, 0.0), (0.5, 0.5, 0.0, 0.0), (0.25, 0.25, 0.25, 0.25), (0.0, 0.0, 0.5, 0.5)]
    res = stages.stage_b(train, val, TRAIN_M, VAL_M, WEIGHTS, grid=grid)["Swing"]
    assert res["selected"] is None and res["reason"] == "no eligible candidate"
    assert res["candidates_tried"] == 4 and not any(c["eligible"] for c in res["candidates"])
    assert all(c["J"] is not None and c["J"] > 0 for c in res["candidates"])  # VALIDATION looks great, TRAIN vetoes


def test_stage_b_live_validation_inconclusive_blocks_selection_and_names_the_direction():
    train = mk([dict(horizon="Swing", direction=d, plant="trend") for d in ("Bullish", "Bearish")],
               seed=41, per_month=50)
    val = mk([dict(horizon="Swing", direction="Bullish", plant="trend", per_month=2),     # tiny: inconclusive
              dict(horizon="Swing", direction="Bearish", plant="trend", per_month=50)],
             seed=42, per_month=50, start=(2021, 3), segment="VALIDATION")
    grid = [(1.0, 0.0, 0.0, 0.0), (0.5, 0.5, 0.0, 0.0)]
    res = stages.stage_b(train, val, TRAIN_M, VAL_M, WEIGHTS, grid=grid)["Swing"]
    assert res["selected"] is None
    assert res["reason"] == "live VALIDATION inconclusive (Bullish)"
    assert res["live"]["inconclusive"]["VALIDATION"]["Bullish"] is True
    assert res["live"]["inconclusive"]["VALIDATION"]["Bearish"] is False
    assert len(res["candidates"]) == 2          # the table is still written in full
    assert all(c["inconclusive"]["val_bull"] for c in res["candidates"])
    assert not any(c["eligible"] for c in res["candidates"])


def test_stage_b_candidate_with_inconclusive_cell_is_ineligible_despite_good_numbers():
    cells = [dict(horizon="Swing", direction=d, plant="trend") for d in ("Bullish", "Bearish")]
    train = mk(cells, seed=51, per_month=80)
    val = mk(cells, seed=52, per_month=80, start=(2021, 3), segment="VALIDATION")
    rng = np.random.default_rng(1)
    for c in (train, val):
        c["vol"] = rng.integers(0, 30, size=len(c["vol"]))      # vol alone is always below the CAUTION line
    grid = [(0.0, 0.0, 0.0, 1.0), (1.0, 0.0, 0.0, 0.0)]
    res = stages.stage_b(train, val, TRAIN_M, VAL_M, WEIGHTS, grid=grid)["Swing"]
    vol_only, trend_only = res["candidates"]
    assert vol_only["inconclusive"]["val_bull"] and vol_only["inconclusive"]["train_bear"]
    assert vol_only["eligible"] is False and vol_only["J"] is None
    assert trend_only["eligible"] is True
    assert res["selected"]["weights"]["trend"] == 1.0


def test_stage_b_speed_note_20k_rows_per_cell():
    # a measurement, not a limit: 20k rows per cell, 8-candidate grid, both horizons
    cells = four_cells(plant="trend", n_months=46, per_month=435)
    train = mk(cells, seed=61)
    val = mk(cells, seed=62, start=(2021, 3), segment="VALIDATION")
    grid = stages.weight_grid()[::36]
    t0 = time.perf_counter()
    stages.stage_b(train, val, TRAIN_M, VAL_M, WEIGHTS, grid=grid)
    per_candidate = (time.perf_counter() - t0) / (len(grid) * 2)
    assert per_candidate * 286 * 2 < 600   # full grid, both horizons, well under 10 minutes


# ------------------------------------------------------------------- evaluate_holdout

HOLD_M = months_of(dt.date(2017, 3, 1), dt.date(2020, 4, 30))     # 38 months: enough to qualify, cheaper to bootstrap
RES = 170        # 4 * (1 / 171) = 0.0234 < 0.025: the smallest p a Family-1 cell can reach still classifies


@pytest.fixture(scope="module")
def classes_fixture():
    cells = [dict(horizon="Swing", direction="Bullish", plant="trend", sign=1, strength=1.0),
             dict(horizon="Swing", direction="Bearish", plant="trend", sign=-1, strength=1.0),
             dict(horizon="Position", direction="Bullish"),
             dict(horizon="Position", direction="Bearish", per_month=2, n_months=8)]
    cols = mk(cells, seed=71, per_month=60, n_months=38, segment="HOLDOUT")
    selection = {"Swing": {"selected": None, "reason": "no eligible candidate"},
                 "Position": {"selected": None, "reason": "no eligible candidate"}}
    t0 = time.perf_counter()
    res = stages.evaluate_holdout(cols, HOLD_M, WEIGHTS, selection, resamples=RES)
    return {"cols": cols, "res": res, "seconds": time.perf_counter() - t0}


def test_holdout_classes_discriminates_inverted_no_evidence_inconclusive(classes_fixture):
    cells = classes_fixture["res"]["cells"]["live"]
    assert cells["Swing"]["Bullish"]["user_view"]["class"] == "DISCRIMINATES"
    assert cells["Swing"]["Bearish"]["user_view"]["class"] == "INVERTED"
    assert cells["Position"]["Bullish"]["user_view"]["class"] == "NO EVIDENCE"
    assert cells["Position"]["Bearish"]["user_view"]["class"] == "INCONCLUSIVE"
    assert all(cells[h][d]["user_view"]["family_size"] == 4 for h in cells for d in cells[h])


def test_holdout_without_selection_has_only_live_and_baselines(classes_fixture):
    res = classes_fixture["res"]
    assert set(res["cells"]) == {"live", "equal", "trend_only"}
    assert res["roles"] == {"live": "decision", "equal": "baseline", "trend_only": "baseline"}
    assert res["worth_taking_to_ticket_09"] == {"Swing": False, "Position": False}
    assert res["paired"] == {"Swing": None, "Position": None}
    assert res["family2"]["m"] == 2 and res["family2"]["p_adj"] == {"Swing": None, "Position": None}
    assert res["variants"]["Swing"]["live"] == [0.35, 0.25, 0.3, 0.1]
    assert res["variants"]["Swing"]["equal"] == [0.25] * 4 and res["variants"]["Swing"]["trend_only"] == [1.0, 0, 0, 0]
    # baselines are classified within their own families
    eq = res["cells"]["equal"]["Swing"]["Bullish"]["user_view"]
    assert eq["class"] in {"DISCRIMINATES", "NO EVIDENCE"} and eq["family_size"] == 4
    assert res["cells"]["trend_only"]["Swing"]["Bullish"]["user_view"]["class"] == "DISCRIMINATES"


def test_holdout_ticket09_inputs_for_live_only(classes_fixture):
    t9 = classes_fixture["res"]["ticket09_inputs"]
    assert set(t9["Swing"]["Bullish"]) == {"live"}
    disc = t9["Swing"]["Bullish"]["live"]
    assert disc["class"] == "DISCRIMINATES" and disc["ranking_supported"] is True and disc["filter_supported"] is True
    inv = t9["Swing"]["Bearish"]["live"]
    assert inv["class"] == "INVERTED" and inv["ranking_supported"] is False and inv["filter_supported"] is False
    assert t9["Position"]["Bearish"]["live"]["ranking_supported"] is False
    assert {"ic", "ic_ci", "quintile_spread", "quintile_steps", "band_spread", "band_spread_ci"} <= set(disc)


def test_holdout_result_is_json_serialisable_and_records_resample_settings(classes_fixture):
    res = classes_fixture["res"]
    text = json.dumps(stages.jsonable(res), allow_nan=False)
    assert "NaN" not in text
    assert res["bootstrap"] == {"resamples": RES, "seed": stats.SEED}


@pytest.fixture(scope="module")
def paired_fixture():
    cells = [dict(horizon="Swing", direction=d, plant="trend", strength=1.0) for d in ("Bullish", "Bearish")]
    cols = mk(cells, seed=81, per_month=60, n_months=38, segment="HOLDOUT")
    live = {"trend": 0.1, "pullback": 0.2, "trigger": 0.6, "vol": 0.1}     # little weight on the driving rule
    weights = {"Swing": live, "Position": dict(live)}
    selection = {"Swing": {"selected": {"weights": {"trend": 0.8, "pullback": 0.1, "trigger": 0.0, "vol": 0.1}}},
                 "Position": {"selected": None}}
    return {"cols": cols, "res": stages.evaluate_holdout(cols, HOLD_M, weights, selection, resamples=RES),
            "weights": weights, "selection": selection}


def test_holdout_selected_variant_beats_live_in_paired_comparison(paired_fixture):
    res = paired_fixture["res"]
    assert set(res["cells"]) == {"live", "selected", "equal", "trend_only"}
    assert res["roles"]["selected"] == "candidate"
    pr = res["paired"]["Swing"]
    assert res["paired"]["Position"] is None
    assert pr["J_selected"] > pr["J_live"] and pr["diff"] == pytest.approx(pr["J_selected"] - pr["J_live"])
    assert pr["diff_ci"][0] > 0 and pr["p_pos"] == pytest.approx(1 / (RES + 1))
    assert pr["diff_n_valid"] + pr["diff_n_dropped"] == RES
    for d in ("Bullish", "Bearish"):
        bd = pr["by_direction"][d]
        assert bd["diff"] > 0 and bd["diff_ci"][0] > 0
    # Family 2 always has m = 2: Position contributes nan but counts
    assert res["family2"]["m"] == 2
    assert res["family2"]["p_adj"]["Swing"] == pytest.approx(2 / (RES + 1))
    assert res["family2"]["p_adj"]["Position"] is None
    assert res["worth_taking_to_ticket_09"] == {"Swing": True, "Position": False}


def test_holdout_selected_cells_are_their_own_family_and_feed_ticket09(paired_fixture):
    res = paired_fixture["res"]
    sel = res["cells"]["selected"]
    assert sel["Swing"]["Bullish"]["user_view"]["class"] == "DISCRIMINATES"
    assert sel["Swing"]["Bullish"]["user_view"]["family_size"] == 2   # Holm over just the selected variant's cells
    assert "Position" not in sel
    t9 = res["ticket09_inputs"]
    assert set(t9["Swing"]["Bullish"]) == {"live", "selected"}
    assert set(t9["Position"]["Bullish"]) == {"live"}
    assert t9["Swing"]["Bullish"]["selected"]["ranking_supported"] is True


def test_holdout_paired_numbers_are_those_of_the_cell_vectors(paired_fixture):
    cols, weights = paired_fixture["cols"], paired_fixture["weights"]
    sel_w = tuple(paired_fixture["selection"]["Swing"]["selected"]["weights"][k] for k in RULES)
    live_w = tuple(weights["Swing"][k] for k in RULES)
    vec = {}
    for name, w in (("live", live_w), ("selected", sel_w)):
        s = stages.variant_scores(cols, w)
        vec[name] = {d: stages.cell_month_vectors(cols, stages.cell_rows(cols, "Swing", d), s, HOLD_M)["ic"]
                     for d in ("Bullish", "Bearish")}
    ref = stages.paired_comparison(vec["live"], vec["selected"], resamples=RES, seed=stats.SEED)
    assert stages.jsonable(ref) == stages.jsonable(paired_fixture["res"]["paired"]["Swing"])


# ------------------------------------------------------------ paired comparison units

def test_paired_comparison_shares_resample_counts_and_is_deterministic():
    rng = np.random.default_rng(0)
    base = {d: 0.1 + 0.2 * rng.standard_normal(46) for d in ("Bullish", "Bearish")}
    same = stages.paired_comparison(base, {d: v.copy() for d, v in base.items()}, resamples=300, seed=7)
    # identical vectors, one shared set of month draws -> every resampled difference is exactly 0
    assert same["diff"] == 0.0 and same["diff_ci"] == [0.0, 0.0] and same["p_pos"] == 1.0
    assert same["by_direction"]["Bullish"]["diff_ci"] == [0.0, 0.0]
    shifted = {d: v + 0.3 for d, v in base.items()}
    a = stages.paired_comparison(base, shifted, resamples=300, seed=7)
    b = stages.paired_comparison(base, shifted, resamples=300, seed=7)
    assert a == b
    assert a["diff"] == pytest.approx(0.3)
    assert a["diff_ci"][0] == pytest.approx(0.3) and a["diff_ci"][1] == pytest.approx(0.3)  # constant shift: no spread
    assert a["p_pos"] == pytest.approx(1 / 301)


def test_paired_comparison_drops_resamples_where_a_direction_has_no_valid_month():
    live = {"Bullish": np.array([0.1, np.nan, np.nan, 0.2]), "Bearish": np.array([0.3, 0.1, np.nan, np.nan])}
    sel = {"Bullish": np.array([0.2, np.nan, np.nan, 0.3]), "Bearish": np.array([0.4, 0.2, np.nan, np.nan])}
    out = stages.paired_comparison(live, sel, resamples=400, seed=7)
    assert out["diff_n_dropped"] > 0 and out["diff_n_valid"] + out["diff_n_dropped"] == 400
    assert out["diff"] == pytest.approx(0.1)   # point: J_live = (0.15+0.2)/2, J_sel = (0.25+0.3)/2


def test_worth_taking_vetoes():
    def paired(lo, up_bull=0.1, up_bear=0.1):
        return {"diff_ci": [lo, 0.5], "by_direction": {"Bullish": {"diff_ci": [-0.2, up_bull]},
                                                      "Bearish": {"diff_ci": [-0.2, up_bear]}}}
    ok = {"Bullish": False, "Bearish": False}
    assert stages.worth_taking(paired(0.05), 0.01, ok) is True
    assert stages.worth_taking(None, 0.01, ok) is False
    assert stages.worth_taking(paired(0.0), 0.01, ok) is False                      # CI lower must be > 0
    assert stages.worth_taking(paired(0.05), 0.03, ok) is False                     # Holm-adjusted p < 0.025
    assert stages.worth_taking(paired(0.05), None, ok) is False
    assert stages.worth_taking(paired(0.05, up_bear=-0.01), 0.01, ok) is False      # significant harm in one direction
    assert stages.worth_taking(paired(0.05), 0.01, {"Bullish": False, "Bearish": True}) is False   # inconclusive
