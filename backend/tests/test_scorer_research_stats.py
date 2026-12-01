"""STOCKS-HORIZON-T3 ticket 08a: pure statistics core of the scorer research script.

Synthetic arrays only. Every expected value below is computed by hand in the
comment next to it.
"""
from __future__ import annotations

import math

import numpy as np
import pytest

from app.services.scorer_research import stats


def _nan_eq(a, b):
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    assert a.shape == b.shape
    assert np.array_equal(np.isnan(a), np.isnan(b))
    m = ~np.isnan(a)
    assert np.allclose(a[m], b[m])


# --------------------------------------------------------------------------
# constants and month keys
# --------------------------------------------------------------------------

def test_constants_match_protocol():
    assert stats.MIN_MONTH_SIGNALS == 30
    assert stats.MIN_BAND_SIDE == 5
    assert stats.MIN_DECISIVE == 300
    assert stats.MIN_QUAL_MONTHS == 36
    assert stats.RESAMPLES == 2000
    assert stats.SEED == 7
    assert stats.N_QUINTILES == 5
    assert stats.PASS_MIN == 55
    assert stats.CAUTION_MIN == 35
    assert stats.ALPHA == 0.05


def test_month_key():
    assert stats.month_key(2020, 1) == 2020 * 12
    assert stats.month_key(2020, 12) == 2020 * 12 + 11
    assert stats.month_key(2021, 1) == stats.month_key(2020, 12) + 1
    assert stats.month_key_from_iso("2017-03-01") == 2017 * 12 + 2
    assert stats.month_key_from_iso("2024-12-31") == stats.month_key(2024, 12)


# --------------------------------------------------------------------------
# spearman
# --------------------------------------------------------------------------

def test_spearman_hand_computed_with_ties():
    # x=[1,2,2,3] -> ranks [1,2.5,2.5,4]; y=[1,3,2,4] -> ranks [1,3,2,4]
    # means 2.5/2.5; dx=[-1.5,0,0,1.5]; dy=[-1.5,.5,-.5,1.5]
    # cov=4.5; var_x=4.5; var_y=5; r=4.5/sqrt(22.5)=3/sqrt(10)
    r = stats.spearman(np.array([1.0, 2, 2, 3]), np.array([1.0, 3, 2, 4]))
    assert r == pytest.approx(3 / math.sqrt(10))


def test_spearman_perfect_monotone_is_one_and_minus_one():
    x = np.array([5.0, 1.0, 9.0, 3.0, 7.0])
    assert stats.spearman(x, x ** 3) == pytest.approx(1.0)
    assert stats.spearman(x, -x) == pytest.approx(-1.0)


def test_spearman_nan_cases():
    assert math.isnan(stats.spearman(np.array([1.0]), np.array([2.0])))
    assert math.isnan(stats.spearman(np.array([]), np.array([])))
    assert math.isnan(stats.spearman(np.array([2.0, 2, 2]), np.array([1.0, 2, 3])))
    assert math.isnan(stats.spearman(np.array([1.0, 2, 3]), np.array([4.0, 4, 4])))


# --------------------------------------------------------------------------
# monthly_ic
# --------------------------------------------------------------------------

def test_monthly_ic_qualifying_and_non_qualifying_month():
    m0 = stats.month_key(2020, 1)
    m1 = stats.month_key(2020, 2)
    m2 = stats.month_key(2020, 3)
    # month 0: 30 signals (qualifies), outcome perfectly monotone in score -> IC +1
    s0 = np.arange(30, dtype=float)
    o0 = s0 * 2.0
    # month 1: 29 signals (does not qualify)
    s1 = np.arange(29, dtype=float)
    o1 = -s1
    month = np.concatenate([np.full(30, m0), np.full(29, m1)]).astype(np.int64)
    score = np.concatenate([s0, s1])
    outcome = np.concatenate([o0, o1])
    all_months = np.array([m0, m1, m2], dtype=np.int64)
    ic = stats.monthly_ic(month, score, outcome, all_months)
    assert ic.shape == (3,)
    assert ic[0] == pytest.approx(1.0)
    assert math.isnan(ic[1])  # 29 < 30
    assert math.isnan(ic[2])  # month with no signals at all
    # lowering min_n makes month 1 qualify, and its IC is -1
    ic2 = stats.monthly_ic(month, score, outcome, all_months, min_n=29)
    assert ic2[1] == pytest.approx(-1.0)


def test_monthly_ic_ignores_months_outside_cluster_universe():
    month = np.array([5, 5, 5, 99, 99, 99], dtype=np.int64)
    score = np.array([1.0, 2, 3, 1, 2, 3])
    outcome = np.array([1.0, 2, 3, 3, 2, 1])
    ic = stats.monthly_ic(month, score, outcome, np.array([5], dtype=np.int64), min_n=3)
    assert ic.shape == (1,)
    assert ic[0] == pytest.approx(1.0)


# --------------------------------------------------------------------------
# monthly_quintiles
# --------------------------------------------------------------------------

def test_monthly_quintiles_with_ties_by_hand():
    # n=10, scores [1,1,2,...,9]: average ranks 1.5,1.5,3,4,...,10
    # q=floor(5*(r-0.5)/10): 0,0,1,1,2,2,3,3,4,4
    # outcomes 10..100 -> Q1=(10+20)/2=15, Q2=(30+40)/2=35, Q3=55, Q4=75, Q5=95
    score = np.array([1.0, 1, 2, 3, 4, 5, 6, 7, 8, 9])
    outcome = np.arange(10, 101, 10, dtype=float)
    month = np.zeros(10, dtype=np.int64)
    q = stats.monthly_quintiles(month, score, outcome, np.array([0], dtype=np.int64), min_n=10)
    assert q.shape == (1, 5)
    assert np.allclose(q[0], [15, 35, 55, 75, 95])


def test_monthly_quintiles_tie_block_leaves_empty_quintiles_nan():
    # n=5, scores [1,2,2,2,3] -> avg ranks [1,3,3,3,5]; q=floor(r-0.5)=[0,2,2,2,4]
    score = np.array([1.0, 2, 2, 2, 3])
    outcome = np.array([1.0, 2, 3, 4, 5])
    month = np.zeros(5, dtype=np.int64)
    q = stats.monthly_quintiles(month, score, outcome, np.array([0], dtype=np.int64), min_n=5)
    _nan_eq(q[0], [1.0, np.nan, 3.0, np.nan, 5.0])


def test_monthly_quintiles_non_qualifying_month_is_all_nan():
    score = np.arange(4, dtype=float)
    month = np.zeros(4, dtype=np.int64)
    q = stats.monthly_quintiles(month, score, score, np.array([0, 1], dtype=np.int64), min_n=5)
    assert q.shape == (2, 5)
    assert np.isnan(q).all()


# --------------------------------------------------------------------------
# monthly_band_spread
# --------------------------------------------------------------------------

def test_monthly_band_spread_side_counts():
    A, B, C = 0, 1, 2
    # month A: 6 signals; PASS (>=55): 60,70 -> mean(1,3)=2; REJECT (<35): 20,10 -> mean(-1,-3)=-2; spread 4
    sa = [60.0, 70, 20, 10, 40, 50]
    oa = [1.0, 3, -1, -3, 0, 0]
    # month B: 6 signals, one PASS (60) and one REJECT (20): fails min_side=2
    sb = [60.0, 20, 40, 40, 50, 45]
    ob = [9.0, 1, 0, 0, 0, 0]
    # month C: 3 signals: fails min_n=6
    sc = [60.0, 70, 10]
    oc = [1.0, 1, 1]
    month = np.array([A] * 6 + [B] * 6 + [C] * 3, dtype=np.int64)
    score = np.array(sa + sb + sc)
    outcome = np.array(oa + ob + oc)
    out = stats.monthly_band_spread(month, score, outcome, np.array([A, B, C], dtype=np.int64),
                                    min_n=6, min_side=2)
    assert out.shape == (3,)
    assert out[0] == pytest.approx(4.0)
    assert math.isnan(out[1])
    assert math.isnan(out[2])
    # with min_side=1 month B qualifies: PASS mean 9, REJECT mean 1 -> 8
    out1 = stats.monthly_band_spread(month, score, outcome, np.array([A, B, C], dtype=np.int64),
                                     min_n=6, min_side=1)
    assert out1[1] == pytest.approx(8.0)


def test_monthly_band_spread_thresholds_are_inclusive_exclusive():
    # score exactly 55 is PASS, exactly 35 is NOT reject (caution band)
    score = np.array([55.0, 55, 35, 35, 34, 34])
    outcome = np.array([2.0, 2, 100, 100, -2, -2])
    month = np.zeros(6, dtype=np.int64)
    out = stats.monthly_band_spread(month, score, outcome, np.array([0], dtype=np.int64),
                                    min_n=6, min_side=2)
    assert out[0] == pytest.approx(4.0)


# --------------------------------------------------------------------------
# equal_weight_mean
# --------------------------------------------------------------------------

def test_equal_weight_mean():
    assert stats.equal_weight_mean(np.array([1.0, np.nan, 3.0])) == pytest.approx(2.0)
    assert math.isnan(stats.equal_weight_mean(np.array([np.nan, np.nan])))
    assert math.isnan(stats.equal_weight_mean(np.array([])))


def test_equal_weight_mean_emits_no_warning():
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert math.isnan(stats.equal_weight_mean(np.array([np.nan])))


# --------------------------------------------------------------------------
# month-cluster bootstrap
# --------------------------------------------------------------------------

def test_month_resample_counts_rows_sum_and_shape():
    c = stats.month_resample_counts(12, resamples=50, seed=3)
    assert c.shape == (50, 12)
    assert np.issubdtype(c.dtype, np.integer)
    assert (c.sum(axis=1) == 12).all()
    assert (c >= 0).all()


def test_month_resample_counts_deterministic_and_shared():
    a = stats.month_resample_counts(30)
    b = stats.month_resample_counts(30)
    assert a.shape == (stats.RESAMPLES, 30)
    assert np.array_equal(a, b)  # paired comparisons share indices
    c = stats.month_resample_counts(30, seed=8)
    assert not np.array_equal(a, c)
    d = stats.month_resample_counts(30, resamples=100)
    assert d.shape == (100, 30)


def test_month_resample_counts_matches_with_replacement_draw():
    n, B, seed = 6, 5, 11
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(B, n))
    expect = np.stack([np.bincount(r, minlength=n) for r in idx])
    assert np.array_equal(stats.month_resample_counts(n, resamples=B, seed=seed), expect)


def test_resampled_means_with_unit_counts_equals_nanmean():
    pm = np.array([0.1, np.nan, 0.5, -0.2, 0.3])
    counts = np.ones((3, 5), dtype=np.int64)
    out = stats.resampled_means(pm, counts)
    assert out.shape == (3,)
    assert np.allclose(out, np.nanmean(pm))


def test_resampled_means_weighted_by_multiplicity_and_skips_nan():
    pm = np.array([1.0, np.nan, 4.0])
    counts = np.array([
        [2, 5, 1],   # (2*1 + 1*4)/3 = 2 ; the nan month is not counted
        [0, 3, 0],   # only the nan month drawn -> nan
        [0, 0, 2],   # 4
    ])
    out = stats.resampled_means(pm, counts)
    _nan_eq(out, [2.0, np.nan, 4.0])


def test_resampled_means_2d():
    pm = np.array([[1.0, 10.0], [3.0, np.nan], [5.0, 30.0]])
    counts = np.array([[1, 1, 1], [0, 2, 1]])
    out = stats.resampled_means(pm, counts)
    assert out.shape == (2, 2)
    # row 0: col0 (1+3+5)/3=3 ; col1 (10+30)/2=20
    # row 1: col0 (2*3+5)/3=11/3 ; col1 only month 2 valid -> 30
    _nan_eq(out, [[3.0, 20.0], [11 / 3, 30.0]])


def test_bootstrap_end_to_end_determinism():
    rng = np.random.default_rng(0)
    pm = rng.normal(0.05, 0.1, size=40)
    r1 = stats.resampled_means(pm, stats.month_resample_counts(40))
    r2 = stats.resampled_means(pm, stats.month_resample_counts(40))
    assert np.array_equal(r1, r2)
    r3 = stats.resampled_means(pm, stats.month_resample_counts(40, seed=99))
    assert not np.array_equal(r1, r3)
    assert stats.percentile_ci(r1) == stats.percentile_ci(r2)


# --------------------------------------------------------------------------
# percentile_ci / one_sided_p / holm
# --------------------------------------------------------------------------

def test_percentile_ci_known_values():
    v = np.arange(0.0, 101.0)  # 0..100, linear percentiles are exact
    lo, hi, n_valid, n_dropped = stats.percentile_ci(v)
    assert (lo, hi, n_valid, n_dropped) == (pytest.approx(2.5), pytest.approx(97.5), 101, 0)


def test_percentile_ci_drops_nan_and_counts():
    v = np.concatenate([np.arange(0.0, 101.0), [np.nan, np.nan]])
    lo, hi, n_valid, n_dropped = stats.percentile_ci(v)
    assert lo == pytest.approx(2.5) and hi == pytest.approx(97.5)
    assert n_valid == 101 and n_dropped == 2


def test_percentile_ci_alpha_and_all_nan():
    lo, hi, _, _ = stats.percentile_ci(np.arange(0.0, 101.0), alpha=0.10)
    assert lo == pytest.approx(5.0) and hi == pytest.approx(95.0)
    lo, hi, n_valid, n_dropped = stats.percentile_ci(np.array([np.nan, np.nan]))
    assert math.isnan(lo) and math.isnan(hi)
    assert n_valid == 0 and n_dropped == 2


def test_one_sided_p_known_values():
    v = np.array([-1.0, 0.0, 1.0, 2.0, 3.0, np.nan])
    # pos: #(v<=0) = 2 (-1, 0); n_valid 5 -> (1+2)/6
    assert stats.one_sided_p(v, "pos") == pytest.approx(3 / 6)
    # neg: #(v>=0) = 4 -> (1+4)/6
    assert stats.one_sided_p(v, "neg") == pytest.approx(5 / 6)
    # all positive: smallest attainable p is 1/(n+1)
    assert stats.one_sided_p(np.array([1.0, 2, 3, 4]), "pos") == pytest.approx(1 / 5)
    assert math.isnan(stats.one_sided_p(np.array([np.nan]), "pos"))
    assert math.isnan(stats.one_sided_p(np.array([]), "neg"))


def test_one_sided_p_rejects_bad_side():
    with pytest.raises(ValueError):
        stats.one_sided_p(np.array([1.0]), "both")


def test_holm_known_values():
    assert stats.holm_adjust([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])


def test_holm_caps_at_one_and_preserves_order():
    out = stats.holm_adjust([0.5, 0.6])
    assert out == pytest.approx([1.0, 1.0])
    out = stats.holm_adjust([0.2, 0.001, 0.4, 0.01])
    # sorted: .001*4=.004, .01*3=.03, .2*2=.4, .4*1=.4
    assert out == pytest.approx([0.4, 0.004, 0.4, 0.03])


def test_holm_nan_stays_nan_and_counts_in_family_size():
    out = stats.holm_adjust([0.01, float("nan")])
    # m = 2: adjusted = 2 * 0.01
    assert out[0] == pytest.approx(0.02)
    assert math.isnan(out[1])
    assert stats.holm_adjust([]) == []


# --------------------------------------------------------------------------
# symbol-cluster bootstrap
# --------------------------------------------------------------------------

def _symbol_data():
    rng = np.random.default_rng(5)
    n_sym, n_month, per = 4, 3, 12
    rows = []
    for s in range(n_sym):
        for mth in range(n_month):
            for _ in range(per):
                rows.append((mth, rng.normal(), s))
    month = np.array([r[0] for r in rows], dtype=np.int64)
    score = np.array([r[1] for r in rows])
    symbol = np.array([r[2] for r in rows], dtype=np.int64)
    outcome = score * 0.5 + rng.normal(size=len(rows))
    return month, score, outcome, symbol


def _ic_stat(all_months, min_n):
    def fn(m, s, o):
        return stats.equal_weight_mean(stats.monthly_ic(m, s, o, all_months, min_n=min_n))
    return fn


def test_symbol_resample_counts_shape_and_determinism():
    a = stats.symbol_resample_counts(7, resamples=20, seed=1)
    assert a.shape == (20, 7)
    assert (a.sum(axis=1) == 7).all()
    assert np.array_equal(a, stats.symbol_resample_counts(7, resamples=20, seed=1))
    assert not np.array_equal(a, stats.symbol_resample_counts(7, resamples=20, seed=2))


def test_symbol_bootstrap_unit_counts_reproduces_point_statistic():
    month, score, outcome, symbol = _symbol_data()
    all_months = np.array([0, 1, 2], dtype=np.int64)
    fn = _ic_stat(all_months, 30)
    point = fn(month, score, outcome)
    counts = np.ones((1, 4), dtype=np.int64)
    out = stats.symbol_bootstrap_stat(month, score, outcome, symbol, all_months, fn, counts, 30)
    assert out.shape == (1,)
    assert out[0] == pytest.approx(point)


def test_symbol_bootstrap_duplicates_rows_by_multiplicity():
    month, score, outcome, symbol = _symbol_data()
    all_months = np.array([0, 1, 2], dtype=np.int64)
    seen = []

    def fn(m, s, o):
        seen.append(len(m))
        return 0.0

    counts = np.array([[2, 0, 1, 1]], dtype=np.int64)  # symbol codes 0..3 sorted
    stats.symbol_bootstrap_stat(month, score, outcome, symbol, all_months, fn, counts, 30)
    per_symbol = 3 * 12
    assert seen == [4 * per_symbol]  # (2+0+1+1) symbols worth of rows


def test_symbol_bootstrap_determinism_and_seed_sensitivity():
    month, score, outcome, symbol = _symbol_data()
    all_months = np.array([0, 1, 2], dtype=np.int64)
    fn = _ic_stat(all_months, 30)
    c1 = stats.symbol_resample_counts(4, resamples=40, seed=7)
    a = stats.symbol_bootstrap_stat(month, score, outcome, symbol, all_months, fn, c1, 30)
    b = stats.symbol_bootstrap_stat(month, score, outcome, symbol, all_months, fn, c1, 30)
    assert a.shape == (40,)
    _nan_eq(a, b)
    c2 = stats.symbol_resample_counts(4, resamples=40, seed=8)
    c = stats.symbol_bootstrap_stat(month, score, outcome, symbol, all_months, fn, c2, 30)
    assert not np.allclose(np.nan_to_num(a), np.nan_to_num(c))


# --------------------------------------------------------------------------
# quintile_summary
# --------------------------------------------------------------------------

def test_quintile_summary_values():
    q = np.array([
        [1.0, 2.0, 2.0, 3.0, 5.0],
        [3.0, 2.0, 4.0, 4.0, 7.0],
        [np.nan, np.nan, np.nan, np.nan, np.nan],
    ])
    s = stats.quintile_summary(q)
    assert s["means"] == pytest.approx([2.0, 2.0, 3.0, 3.5, 6.0])
    # spread: mean(5-1, 7-3) = 4
    assert s["spread"] == pytest.approx(4.0)
    # steps: 2>=2 yes, 3>=2 yes, 3.5>=3 yes, 6>=3.5 yes
    assert s["nondecreasing_steps"] == 4


def test_quintile_summary_decreasing_and_nan_pairs():
    q = np.array([[5.0, 4.0, np.nan, 2.0, 1.0]])
    s = stats.quintile_summary(q)
    # pairs: 4>=5 no, nan no, nan no, 1>=2 no
    assert s["nondecreasing_steps"] == 0
    assert s["spread"] == pytest.approx(-4.0)
    assert math.isnan(s["means"][2])


def test_quintile_summary_spread_needs_both_ends_in_same_month():
    q = np.array([
        [1.0, 1, 1, 1, np.nan],   # Q5 missing
        [np.nan, 1, 1, 1, 9.0],   # Q1 missing
    ])
    assert math.isnan(stats.quintile_summary(q)["spread"])


# --------------------------------------------------------------------------
# min_sample_ok and classify_ic
# --------------------------------------------------------------------------

@pytest.mark.parametrize("decisive,months,ok", [
    (300, 36, True),
    (299, 36, False),
    (300, 35, False),
    (10_000, 100, True),
    (0, 0, False),
])
def test_min_sample_ok_boundaries(decisive, months, ok):
    assert stats.min_sample_ok(decisive, months) is ok


def test_classify_ic_boundaries():
    nan = float("nan")
    assert stats.classify_ic(0.01, 0.05, 0.02, 0.9, False) == "DISCRIMINATES"
    assert stats.classify_ic(0.01, 0.05, 0.025, 0.9, False) == "NO EVIDENCE"  # p must be < 0.025
    assert stats.classify_ic(0.0, 0.05, 0.001, 0.9, False) == "NO EVIDENCE"   # lo must be > 0
    assert stats.classify_ic(-0.05, -0.01, 0.9, 0.02, False) == "INVERTED"
    assert stats.classify_ic(-0.05, -0.01, 0.9, 0.025, False) == "NO EVIDENCE"
    assert stats.classify_ic(-0.05, 0.0, 0.9, 0.001, False) == "NO EVIDENCE"  # hi must be < 0
    assert stats.classify_ic(-0.05, 0.05, 0.001, 0.001, False) == "NO EVIDENCE"
    # INCONCLUSIVE overrides everything
    assert stats.classify_ic(0.01, 0.05, 0.001, 0.9, True) == "INCONCLUSIVE"


def test_classify_ic_nan_safe():
    nan = float("nan")
    assert stats.classify_ic(nan, nan, nan, nan, False) == "NO EVIDENCE"
    assert stats.classify_ic(0.01, 0.05, nan, 0.9, False) == "NO EVIDENCE"
    assert stats.classify_ic(nan, 0.05, 0.001, 0.9, False) == "NO EVIDENCE"
    assert stats.classify_ic(-0.05, nan, 0.9, 0.001, False) == "NO EVIDENCE"
    assert stats.classify_ic(nan, nan, nan, nan, True) == "INCONCLUSIVE"
