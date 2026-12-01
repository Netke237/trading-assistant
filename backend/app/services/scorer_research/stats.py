"""Pure statistics for the STOCKS-HORIZON-T3 research script.

Implements protocol section 6 (docs/superpowers/plans/
2026-12-01-stocks-horizon-t3-protocol.md) and the choices listed in section 4
of the research-script plan. numpy/scipy only: no I/O, no app scoring imports.

Conventions
-----------
* Month key = ``year * 12 + (month - 1)`` (int64).
* Inputs are equal-length 1-D arrays: ``month`` (int64 month key), ``score``
  (float), ``outcome`` (float, e.g. barrier R), ``symbol`` (int symbol code).
* ``all_months`` is the sorted int64 array of the segment's calendar months;
  it is the bootstrap cluster universe. Per-month outputs are aligned to it
  and are ``nan`` where a month does not qualify.
"""
from __future__ import annotations

import warnings
from typing import Callable

import numpy as np
from scipy.stats import rankdata

# --- protocol constants (section 6) ----------------------------------------
MIN_MONTH_SIGNALS = 30     # a month qualifies with at least this many signals
MIN_BAND_SIDE = 5          # band spread also needs this many PASS and REJECT
MIN_DECISIVE = 300         # minimum de-overlapped win-or-loss signals
MIN_QUAL_MONTHS = 36       # minimum qualifying months
RESAMPLES = 2000
SEED = 7
N_QUINTILES = 5
PASS_MIN = 55              # raw score >= 55 is PASS
CAUTION_MIN = 35           # raw score < 35 is REJECT
ALPHA = 0.05               # two-sided 95% interval


# --- month keys --------------------------------------------------------------

def month_key(year: int, month: int) -> int:
    return int(year) * 12 + (int(month) - 1)


def month_key_from_iso(date_str: str) -> int:
    """Month key of a ``YYYY-MM-DD`` string."""
    return month_key(int(date_str[0:4]), int(date_str[5:7]))


# --- rank correlation --------------------------------------------------------

def spearman(x: np.ndarray, y: np.ndarray) -> float:
    """Spearman rank correlation, average ranks for ties.

    nan if n < 2 or either input is constant.
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if x.size < 2 or x.size != y.size:
        return float("nan")
    if x.min() == x.max() or y.min() == y.max():
        return float("nan")
    rx = rankdata(x, method="average")
    ry = rankdata(y, method="average")
    dx = rx - rx.mean()
    dy = ry - ry.mean()
    denom = float(np.sqrt((dx * dx).sum() * (dy * dy).sum()))
    if denom == 0.0:
        return float("nan")
    return float((dx * dy).sum() / denom)


# --- per-month tables --------------------------------------------------------

def _month_slices(month: np.ndarray, all_months: np.ndarray):
    """Yield (index into all_months, row indices) for every month with rows."""
    month = np.asarray(month)
    order = np.argsort(month, kind="stable")
    sorted_m = month[order]
    lo = np.searchsorted(sorted_m, all_months, side="left")
    hi = np.searchsorted(sorted_m, all_months, side="right")
    for i in range(len(all_months)):
        if hi[i] > lo[i]:
            yield i, order[lo[i]:hi[i]]


def monthly_ic(month, score, outcome, all_months, min_n: int = MIN_MONTH_SIGNALS) -> np.ndarray:
    """Per-month Spearman IC (score vs outcome); nan if < min_n signals."""
    score = np.asarray(score, dtype=float)
    outcome = np.asarray(outcome, dtype=float)
    all_months = np.asarray(all_months)
    out = np.full(len(all_months), np.nan)
    for i, rows in _month_slices(month, all_months):
        if rows.size >= min_n:
            out[i] = spearman(score[rows], outcome[rows])
    return out


def monthly_quintiles(month, score, outcome, all_months, min_n: int = MIN_MONTH_SIGNALS) -> np.ndarray:
    """Per-month mean outcome by score quintile, shape (M, 5).

    Within a qualifying month the average rank r (1..n) gives
    ``q = floor(5 * (r - 0.5) / n)`` clipped to 0..4. An empty quintile or a
    non-qualifying month is nan.
    """
    score = np.asarray(score, dtype=float)
    outcome = np.asarray(outcome, dtype=float)
    all_months = np.asarray(all_months)
    out = np.full((len(all_months), N_QUINTILES), np.nan)
    for i, rows in _month_slices(month, all_months):
        n = rows.size
        if n < min_n:
            continue
        r = rankdata(score[rows], method="average")
        q = np.clip(np.floor(N_QUINTILES * (r - 0.5) / n).astype(np.int64), 0, N_QUINTILES - 1)
        o = outcome[rows]
        for k in range(N_QUINTILES):
            sel = q == k
            if sel.any():
                out[i, k] = float(o[sel].mean())
    return out


def monthly_band_spread(month, score, outcome, all_months,
                        min_n: int = MIN_MONTH_SIGNALS, min_side: int = MIN_BAND_SIDE,
                        pass_min: float = PASS_MIN, caution_min: float = CAUTION_MIN) -> np.ndarray:
    """Per-month mean outcome of score >= pass_min minus that of score < caution_min.

    nan unless the month has >= min_n signals and >= min_side on each side.
    """
    score = np.asarray(score, dtype=float)
    outcome = np.asarray(outcome, dtype=float)
    all_months = np.asarray(all_months)
    out = np.full(len(all_months), np.nan)
    for i, rows in _month_slices(month, all_months):
        if rows.size < min_n:
            continue
        s = score[rows]
        o = outcome[rows]
        top = s >= pass_min
        bottom = s < caution_min
        if top.sum() >= min_side and bottom.sum() >= min_side:
            out[i] = float(o[top].mean() - o[bottom].mean())
    return out


def equal_weight_mean(per_month) -> float:
    """Equal-weight mean over non-nan months (nan if none), warning-free."""
    a = np.asarray(per_month, dtype=float)
    valid = ~np.isnan(a)
    if not valid.any():
        return float("nan")
    return float(a[valid].mean())


# --- month-cluster bootstrap -------------------------------------------------

def month_resample_counts(n_months: int, resamples: int = RESAMPLES, seed: int = SEED) -> np.ndarray:
    """Multiplicities of a with-replacement draw of n_months clusters, shape (B, n).

    A fresh ``default_rng(seed)`` per call, so the result is a pure function of
    (n_months, resamples, seed): two calls share the same indices, which is what
    paired comparisons need.
    """
    n = int(n_months)
    b = int(resamples)
    if n <= 0:
        return np.zeros((b, 0), dtype=np.int64)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(b, n))
    flat = (idx + (np.arange(b, dtype=np.int64) * n)[:, None]).ravel()
    return np.bincount(flat, minlength=b * n).reshape(b, n).astype(np.int64)


def resampled_means(per_month, counts) -> np.ndarray:
    """Equal-weight mean over the drawn, non-nan months, per resample.

    ``per_month`` is (M,) or (M, k); ``counts`` is (B, M). Months are weighted
    by multiplicity; nan months are skipped; nan if no drawn month is valid.
    Result is (B,) or (B, k).
    """
    pm = np.asarray(per_month, dtype=float)
    counts = np.asarray(counts, dtype=float)
    one_d = pm.ndim == 1
    if one_d:
        pm = pm[:, None]
    valid = ~np.isnan(pm)
    vals = np.where(valid, pm, 0.0)
    num = counts @ vals
    den = counts @ valid.astype(float)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = np.where(den > 0, num / np.where(den > 0, den, 1.0), np.nan)
    return out[:, 0] if one_d else out


def percentile_ci(values, alpha: float = ALPHA):
    """(lo, hi, n_valid, n_dropped) from the non-nan values (numpy 'linear')."""
    v = np.asarray(values, dtype=float)
    ok = ~np.isnan(v)
    n_valid = int(ok.sum())
    n_dropped = int(v.size - n_valid)
    if n_valid == 0:
        return float("nan"), float("nan"), 0, n_dropped
    lo, hi = np.percentile(v[ok], [100.0 * alpha / 2.0, 100.0 * (1.0 - alpha / 2.0)])
    return float(lo), float(hi), n_valid, n_dropped


def one_sided_p(values, side: str) -> float:
    """One-sided bootstrap p over non-nan values.

    'pos' (claim: statistic > 0): (1 + #(v <= 0)) / (n_valid + 1).
    'neg' (claim: statistic < 0): (1 + #(v >= 0)) / (n_valid + 1).
    """
    if side not in ("pos", "neg"):
        raise ValueError("side must be 'pos' or 'neg'")
    v = np.asarray(values, dtype=float)
    v = v[~np.isnan(v)]
    if v.size == 0:
        return float("nan")
    against = int((v <= 0).sum()) if side == "pos" else int((v >= 0).sum())
    return (1.0 + against) / (v.size + 1.0)


def holm_adjust(p_values: list[float]) -> list[float]:
    """Holm step-down adjusted p-values, input order preserved.

    Monotone and capped at 1. A nan stays nan and still counts in the family
    size m = len(p_values).
    """
    m = len(p_values)
    out = [float("nan")] * m
    ranked = sorted((p, i) for i, p in enumerate(p_values) if not np.isnan(p))
    running = 0.0
    for j, (p, i) in enumerate(ranked):
        running = max(running, (m - j) * p)
        out[i] = min(1.0, running)
    return out


# --- symbol-cluster bootstrap ------------------------------------------------

def symbol_resample_counts(n_symbols: int, resamples: int = RESAMPLES, seed: int = SEED) -> np.ndarray:
    """Multiplicities of a with-replacement draw of symbols, shape (B, n_symbols)."""
    return month_resample_counts(n_symbols, resamples=resamples, seed=seed)


def symbol_bootstrap_stat(month, score, outcome, symbol, all_months,
                          stat_fn: Callable[[np.ndarray, np.ndarray, np.ndarray], float],
                          counts, min_n: int = MIN_MONTH_SIGNALS) -> np.ndarray:
    """Recompute ``stat_fn(month, score, outcome)`` on symbol-resampled rows.

    ``counts`` is (B, n_symbols) over the sorted unique symbol codes; a symbol
    drawn k times contributes its rows k times (duplicates kept). ``all_months``
    and ``min_n`` are part of the call contract so call sites read the same as
    the month bootstrap; ``stat_fn`` is expected to close over them, and this
    function does not use them itself.
    """
    month = np.asarray(month)
    score = np.asarray(score)
    outcome = np.asarray(outcome)
    symbol = np.asarray(symbol)
    counts = np.asarray(counts)
    uniq, inv = np.unique(symbol, return_inverse=True)
    if counts.shape[1] != uniq.size:
        raise ValueError("counts has %d columns but there are %d symbols" % (counts.shape[1], uniq.size))
    rows = np.arange(symbol.size)
    out = np.full(counts.shape[0], np.nan)
    for b in range(counts.shape[0]):
        idx = np.repeat(rows, counts[b][inv])
        if idx.size == 0:
            continue
        out[b] = float(stat_fn(month[idx], score[idx], outcome[idx]))
    return out


# --- summaries and decisions -------------------------------------------------

def quintile_summary(per_month_quintiles) -> dict:
    """Month-averaged quintile means, Q5-Q1 spread and monotonic step count."""
    q = np.asarray(per_month_quintiles, dtype=float)
    means = []
    for k in range(N_QUINTILES):
        col = q[:, k] if q.size else np.array([])
        means.append(equal_weight_mean(col))
    if q.size:
        both = ~np.isnan(q[:, 0]) & ~np.isnan(q[:, N_QUINTILES - 1])
        spread = float((q[both, N_QUINTILES - 1] - q[both, 0]).mean()) if both.any() else float("nan")
    else:
        spread = float("nan")
    steps = 0
    for k in range(N_QUINTILES - 1):
        a, b = means[k], means[k + 1]
        if not (np.isnan(a) or np.isnan(b)) and b >= a:
            steps += 1
    return {"means": means, "spread": spread, "nondecreasing_steps": steps}


def min_sample_ok(decisive_count: int, qualifying_months: int) -> bool:
    return decisive_count >= MIN_DECISIVE and qualifying_months >= MIN_QUAL_MONTHS


def classify_ic(lo: float, hi: float, p_adj_pos: float, p_adj_neg: float, inconclusive: bool) -> str:
    """Pre-registered result class for one cell's holdout IC (nan never satisfies a test)."""
    if inconclusive:
        return "INCONCLUSIVE"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if lo > 0 and p_adj_pos < 0.025:
            return "DISCRIMINATES"
        if hi < 0 and p_adj_neg < 0.025:
            return "INVERTED"
    return "NO EVIDENCE"
