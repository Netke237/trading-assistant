"""Views, weight grid, Stage A, Stage B selection and holdout evaluation (T3, ticket 08c).

Implements protocol sections 6-7 (docs/superpowers/plans/2026-12-01-stocks-horizon-t3-
protocol.md) on top of ``stats`` and ``signals``. Pure computation on the columnar
signal dicts returned by ``signals.read_signal_file``: no I/O, no database.

Choices from plan section 4 implemented here (item numbers):

* 4  month qualification: the USER-VISIBLE view (variant score >= 35) feeds IC and
  quintiles, the ALL view feeds the band spread; a month qualifies with >= 30 signals
  in the view (band spread also >= 5 PASS and >= 5 REJECT, in ``stats``).
* 5  quintile rules live in ``stats`` (average ranks, empty quintile skipped).
* 6  bootstrap clusters are all calendar months of the segment (``all_months``); the
  statistic is the equal-weight mean over drawn months that qualify; a resample with
  no valid month is dropped and counted; the symbol-cluster interval resamples
  symbols (duplicate rows kept) with the same statistic. Paired comparisons share ONE
  set of month draws (``stats.month_resample_counts`` is a pure function of its args).
* 7  one-sided bootstrap p and Holm step-down per tail; DISCRIMINATES/INVERTED need the
  95% CI bound and Holm-adjusted p < 0.025; INCONCLUSIVE overrides; Family 2 always has
  m = 2 (a horizon without a selected candidate contributes nan but counts).
* 8  minimum sample: decisive (win/loss) count over signals in qualifying months and
  qualifying months >= 36 (``stats.min_sample_ok``). A candidate with an INCONCLUSIVE
  TRAIN or VALIDATION cell-segment is ineligible; if the LIVE variant's VALIDATION
  cell is INCONCLUSIVE in either direction no candidate is selected for the horizon.
* 9  selection ties: largest J (compared after ``round(J, 12)``), then smallest sum of
  absolute weight differences from live (also rounded to 12), then the lexicographically
  smallest weight tuple.
* 10 forward return in ATR is secondary only: IC reported, never decision-bearing.

Documented here (the plan is silent): the selected variant's four-or-fewer cells form
their own Holm family (m = number of selected cells), and so does each baseline
(equal weights, trend only; m = 4 each, labelled ``baseline``). Only the live variant's
four cells are Family 1.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import math
from dataclasses import dataclass

import numpy as np

from app.services.scorer_research import stats
from app.services.scorer_research.signals import DIRECTIONS, RULES, SCORING_HORIZONS

HOLDOUT = "HOLDOUT"
DECISIVE_OUTCOMES = ("win", "loss")
GRID_STEPS = 10                    # weights in tenths (protocol section 7 step 3)
FAMILY_ALPHA_ONE_SIDED = 0.025     # one-sided level of a two-sided 95% interval
_DIR_TAG = {"Bullish": "bull", "Bearish": "bear"}


# ------------------------------------------------------------------------ json

def jsonable(obj):
    """Plain-JSON copy: numpy scalars to Python, nan/inf to None, tuples/arrays to lists,
    dataclasses to dicts, dict keys to str."""
    if obj is None or isinstance(obj, (bool, str)):
        return obj if not isinstance(obj, str) else str(obj)
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        f = float(obj)
        return f if math.isfinite(f) else None
    if isinstance(obj, np.ndarray):
        return [jsonable(x) for x in obj.tolist()]
    if isinstance(obj, dict):
        return {str(k): jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [jsonable(x) for x in obj]
    if isinstance(obj, (dt.date, dt.datetime)):
        return obj.isoformat()
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return jsonable(dataclasses.asdict(obj))
    raise TypeError(f"not JSON-serialisable: {type(obj).__name__}")


def _f(x):
    """float or None (nan/inf -> None)."""
    if x is None:
        return None
    x = float(x)
    return x if math.isfinite(x) else None


def _nan(x) -> float:
    return float("nan") if x is None else float(x)


def _ci(lo, hi):
    lo, hi = _f(lo), _f(hi)
    return None if lo is None or hi is None else [lo, hi]


# -------------------------------------------------------------------- variants

@dataclass(frozen=True)
class Variant:
    name: str
    weights: tuple[float, float, float, float]       # (trend, pullback, trigger, vol)


def live_variant(weights: dict) -> Variant:
    return Variant("live", tuple(float(weights[k]) for k in RULES))


def equal_variant() -> Variant:
    return Variant("equal", (0.25, 0.25, 0.25, 0.25))


def trend_variant() -> Variant:
    return Variant("trend_only", (1.0, 0.0, 0.0, 0.0))


def weight_grid() -> list[tuple[float, float, float, float]]:
    """Every (a, b, c, d)/10 with integer a+b+c+d = 10, in lexicographic order (286)."""
    out = []
    for a in range(GRID_STEPS + 1):
        for b in range(GRID_STEPS + 1 - a):
            for c in range(GRID_STEPS + 1 - a - b):
                d = GRID_STEPS - a - b - c
                out.append((a / GRID_STEPS, b / GRID_STEPS, c / GRID_STEPS, d / GRID_STEPS))
    return out


def variant_scores(cols, weights) -> np.ndarray:
    """``round(((t*wt + p*wp) + g*wg) + v*wv)`` in float64, left to right: the live
    accumulation (0 + t*wt + p*wp + g*wg + e*0.0 + v*wv; the event term is exactly 0.0).
    ``np.round`` is half-to-even like Python's ``round``."""
    t = np.asarray(cols["trend"], dtype=np.float64)
    p = np.asarray(cols["pullback"], dtype=np.float64)
    g = np.asarray(cols["trigger"], dtype=np.float64)
    v = np.asarray(cols["vol"], dtype=np.float64)
    wt, wp, wg, wv = (float(w) for w in weights)
    return np.round(((t * wt + p * wp) + g * wg) + v * wv)


# ----------------------------------------------------------------- months, cells

def _mkey(d: dt.date) -> int:
    return stats.month_key(d.year, d.month)


def segment_months(lo: dt.date, hi: dt.date) -> np.ndarray:
    """Every calendar month from lo's month to hi's month inclusive (sorted int64):
    the bootstrap cluster universe of a segment."""
    return np.arange(_mkey(lo), _mkey(hi) + 1, dtype=np.int64)


def cell_rows(cols, horizon: str, direction: str) -> np.ndarray:
    return (np.asarray(cols["horizon"]) == horizon) & (np.asarray(cols["direction"]) == direction)


def _qualifying(month_v, decisive_v, all_months) -> tuple[int, int]:
    """(months with >= MIN_MONTH_SIGNALS rows, decisive rows inside those months)."""
    m = len(all_months)
    if m == 0 or len(month_v) == 0:
        return 0, 0
    idx = np.searchsorted(all_months, month_v)
    ok = idx < m
    ok[ok] = all_months[idx[ok]] == month_v[ok]
    counts = np.bincount(idx[ok], minlength=m)
    q = counts >= stats.MIN_MONTH_SIGNALS
    row_q = np.zeros(len(month_v), dtype=bool)
    row_q[ok] = q[idx[ok]]
    return int(q.sum()), int(np.asarray(decisive_v)[row_q].sum())


def _user_view_core(month_v, score_v, r_v, decisive_v, all_months, ic_vec=None):
    """(per-month IC vector, mean IC or nan, qualifying months, decisive, inconclusive)
    of the already-filtered USER-VISIBLE rows."""
    if ic_vec is None:
        ic_vec = stats.monthly_ic(month_v, score_v, r_v, all_months)
    qual, decisive = _qualifying(month_v, decisive_v, all_months)
    return ic_vec, stats.equal_weight_mean(ic_vec), qual, decisive, not stats.min_sample_ok(decisive, qual)


def _vectors(month, score, r, all_months) -> dict:
    vis = score >= stats.CAUTION_MIN
    return {"ic": stats.monthly_ic(month[vis], score[vis], r[vis], all_months),
            "band_spread": stats.monthly_band_spread(month, score, r, all_months),
            "quintiles": stats.monthly_quintiles(month[vis], score[vis], r[vis], all_months)}


def cell_month_vectors(cols, mask, scores, all_months) -> dict:
    """Per-month vectors aligned to ``all_months``: user-view IC, ALL-view band spread,
    user-view quintile matrix (M, 5). Used by the paired comparison."""
    all_months = np.asarray(all_months, dtype=np.int64)
    mask = np.asarray(mask, dtype=bool)
    return _vectors(np.asarray(cols["month"])[mask], np.asarray(scores, dtype=np.float64)[mask],
                    np.asarray(cols["r_gross"], dtype=np.float64)[mask], all_months)


# ------------------------------------------------------------------ cell report

def _boot_block(per_month, counts) -> dict:
    boot = stats.resampled_means(per_month, counts)
    lo, hi, n_valid, n_dropped = stats.percentile_ci(boot)
    return {"ci": _ci(lo, hi), "n_valid": n_valid, "n_dropped": n_dropped,
            "p_pos": _f(stats.one_sided_p(boot, "pos")), "p_neg": _f(stats.one_sided_p(boot, "neg"))}


def _symbol_ci(month_v, score_v, r_v, symbol_v, all_months, resamples, seed):
    if len(month_v) == 0:
        return None
    uniq, codes = np.unique(symbol_v, return_inverse=True)
    counts = stats.symbol_resample_counts(len(uniq), resamples=resamples, seed=seed)

    def stat_fn(m, s, o):
        return stats.equal_weight_mean(stats.monthly_ic(m, s, o, all_months))

    boot = stats.symbol_bootstrap_stat(month_v, score_v, r_v, codes.reshape(-1), all_months, stat_fn, counts)
    lo, hi, _, _ = stats.percentile_ci(boot)
    return _ci(lo, hi)


def _band_n_mean(score, r, lo, hi):
    sel = (score >= lo) if hi is None else ((score >= lo) & (score < hi))
    n = int(sel.sum())
    return {"n": n, "mean_r_gross": _f(r[sel].mean()) if n else None}


def cell_report(cols, mask, scores, all_months, *, with_ci: bool, resamples: int = stats.RESAMPLES,
                seed: int = stats.SEED) -> dict:
    """Everything the protocol reports for one cell and one score vector.

    The primary outcome is ``r_gross``. USER-VISIBLE view = rows with score >= 35, ALL view
    = every cell row. Statistics that cannot be computed are None; nothing raises on an
    empty cell. The result is plain JSON types.
    """
    all_months = np.asarray(all_months, dtype=np.int64)
    mask = np.asarray(mask, dtype=bool)
    month = np.asarray(cols["month"])[mask]
    score = np.asarray(scores, dtype=np.float64)[mask]
    r = np.asarray(cols["r_gross"], dtype=np.float64)[mask]
    outcome = np.asarray(cols["outcome"])[mask]
    symbol = np.asarray(cols["symbol"])[mask]
    vis = score >= stats.CAUTION_MIN
    month_v, score_v, r_v, sym_v = month[vis], score[vis], r[vis], symbol[vis]
    decisive_v = np.isin(outcome[vis], DECISIVE_OUTCOMES)

    vec = _vectors(month, score, r, all_months)
    ic_vec, ic, qual, decisive, inconclusive = _user_view_core(month_v, score_v, r_v, decisive_v, all_months,
                                                               ic_vec=vec["ic"])
    quint = stats.quintile_summary(vec["quintiles"])
    quint_out = {"means": quint["means"], "spread": quint["spread"],
                 "nondecreasing_steps": quint["nondecreasing_steps"]}
    band = vec["band_spread"]
    band_out = {"mean": stats.equal_weight_mean(band), "qualifying_months": int((~np.isnan(band)).sum())}
    user = {"qualifying_months": qual, "decisive": decisive, "inconclusive": bool(inconclusive),
            "ic": ic, "pooled_ic": stats.spearman(score_v, r_v) if len(score_v) else float("nan"),
            "quintiles": quint_out}
    all_view = {
        "ic": stats.equal_weight_mean(stats.monthly_ic(month, score, r, all_months)),
        "band_spread": band_out,
        "bands": {"PASS": _band_n_mean(score, r, stats.PASS_MIN, None),
                  "CAUTION": _band_n_mean(score, r, stats.CAUTION_MIN, stats.PASS_MIN),
                  "REJECT": {"n": int((score < stats.CAUTION_MIN).sum()),
                             "mean_r_gross": _f(r[score < stats.CAUTION_MIN].mean())
                             if (score < stats.CAUTION_MIN).any() else None}},
    }

    def user_ic(name):
        return stats.equal_weight_mean(stats.monthly_ic(
            month_v, score_v, np.asarray(cols[name], dtype=np.float64)[mask][vis], all_months))

    secondary = {
        "ic_r_net": user_ic("r_net"), "ic_fwd_atr_gross": user_ic("fwd_atr_gross"),
        "ic_fwd_atr_net": user_ic("fwd_atr_net"),
        "mean_r_gross": float(r_v.mean()) if len(r_v) else None,
        "mean_r_net": float(np.asarray(cols["r_net"], dtype=np.float64)[mask][vis].mean()) if len(r_v) else None,
    }

    if with_ci:
        counts = stats.month_resample_counts(len(all_months), resamples=resamples, seed=seed)
        blk = _boot_block(ic_vec, counts)
        user.update({"ic_ci": blk["ci"], "ic_ci_n_valid": blk["n_valid"], "ic_ci_n_dropped": blk["n_dropped"],
                     "p_pos": blk["p_pos"], "p_neg": blk["p_neg"],
                     "ic_ci_symbol": _symbol_ci(month_v, score_v, r_v, sym_v, all_months, resamples, seed)})
        sp = vec["quintiles"][:, stats.N_QUINTILES - 1] - vec["quintiles"][:, 0] if len(all_months) else np.array([])
        quint_out["spread_ci"] = _boot_block(sp, counts)["ci"]
        band_out.update(_boot_block(band, counts))

    return jsonable({"n_all": int(mask.sum()), "n_visible": int(vis.sum()), "user_view": user,
                     "all_view": all_view, "secondary": secondary})


# ------------------------------------------------------------------ Holm family

def apply_family(items: list[dict]) -> None:
    """Holm-adjust ``p_pos`` and ``p_neg`` (each tail separately, m = len(items), nan
    counted) and set ``p_adj_pos``, ``p_adj_neg``, ``class`` and ``family_size`` in each
    report's ``user_view``. Reports must have been built with ``with_ci=True``."""
    for it in items:
        if "p_pos" not in it["user_view"]:
            raise ValueError("apply_family needs cell reports built with with_ci=True")
    adj_pos = stats.holm_adjust([_nan(it["user_view"]["p_pos"]) for it in items])
    adj_neg = stats.holm_adjust([_nan(it["user_view"]["p_neg"]) for it in items])
    for it, ap, an in zip(items, adj_pos, adj_neg):
        uv = it["user_view"]
        ci = uv.get("ic_ci")
        lo, hi = (float("nan"), float("nan")) if ci is None else (ci[0], ci[1])
        uv["p_adj_pos"], uv["p_adj_neg"] = _f(ap), _f(an)
        uv["family_size"] = len(items)
        uv["class"] = stats.classify_ic(lo, hi, ap, an, bool(uv["inconclusive"]))


# ------------------------------------------------------------------------ Stage A

def stage_a(signals: dict, months: dict, weights: dict, *, resamples: int = stats.RESAMPLES) -> dict:
    """Live-weights measurement per segment: ``{segment: {horizon: {direction: report}}}``,
    Family 1 (the 4 cells) applied within each segment. HOLDOUT is refused."""
    if HOLDOUT in signals:
        raise ValueError("HOLDOUT is sealed")
    out: dict = {}
    for segment, cols in signals.items():
        all_months = np.asarray(months[segment], dtype=np.int64)
        seg: dict = {}
        family = []
        for h in SCORING_HORIZONS:
            scores = variant_scores(cols, live_variant(weights[h]).weights)
            seg[h] = {}
            for d in DIRECTIONS:
                rep = cell_report(cols, cell_rows(cols, h, d), scores, all_months, with_ci=True,
                                  resamples=resamples)
                seg[h][d] = rep
                family.append(rep)
        apply_family(family)
        out[segment] = seg
    return out


# ------------------------------------------------------------------------ Stage B

class _CellCache:
    """One (segment, horizon, direction) cell, rows stably sorted by month once."""

    def __init__(self, cols, all_months, horizon, direction):
        idx = np.flatnonzero(cell_rows(cols, horizon, direction))
        idx = idx[np.argsort(np.asarray(cols["month"])[idx], kind="stable")]
        self.all_months = all_months
        self.month = np.asarray(cols["month"])[idx]
        self.r = np.asarray(cols["r_gross"], dtype=np.float64)[idx]
        self.decisive = np.isin(np.asarray(cols["outcome"])[idx], DECISIVE_OUTCOMES)
        self.rules = tuple(np.asarray(cols[k], dtype=np.float64)[idx] for k in RULES)

    def stats_for(self, weights):
        t, p, g, v = self.rules
        wt, wp, wg, wv = weights
        score = np.round(((t * wt + p * wp) + g * wg) + v * wv)
        vis = score >= stats.CAUTION_MIN
        _, ic, qual, decisive, incon = _user_view_core(self.month[vis], score[vis], self.r[vis],
                                                       self.decisive[vis], self.all_months)
        return ic, qual, decisive, incon


def _mean2(a, b) -> float:
    return float("nan") if math.isnan(a) or math.isnan(b) else (a + b) / 2.0


def stage_b(train: dict, val: dict, train_months, val_months, weights: dict, *, grid=None) -> dict:
    """Candidate re-weighting per horizon (point estimates, no bootstrap); see the module
    docstring and protocol section 7. Returns plain JSON types."""
    train_months = np.asarray(train_months, dtype=np.int64)
    val_months = np.asarray(val_months, dtype=np.int64)
    grid = [tuple(float(x) for x in g) for g in (weight_grid() if grid is None else grid)]
    result: dict = {}
    for h in SCORING_HORIZONS:
        live_w = live_variant(weights[h]).weights
        caches = {(seg, d): _CellCache(cols, months, h, d)
                  for seg, cols, months in (("TRAIN", train, train_months), ("VALIDATION", val, val_months))
                  for d in DIRECTIONS}

        def evaluate(w):
            return {k: c.stats_for(w) for k, c in caches.items()}

        def row(w, ev):
            ic = {k: v[0] for k, v in ev.items()}
            J = _mean2(ic[("VALIDATION", "Bullish")], ic[("VALIDATION", "Bearish")])
            incon = {f"{'train' if seg == 'TRAIN' else 'val'}_{_DIR_TAG[d]}": bool(v[3])
                     for (seg, d), v in ev.items()}
            eligible = (ic[("TRAIN", "Bullish")] > 0 and ic[("TRAIN", "Bearish")] > 0 and not any(incon.values()))
            return {"weights": dict(zip(RULES, w)),
                    "ic_train_bull": ic[("TRAIN", "Bullish")], "ic_train_bear": ic[("TRAIN", "Bearish")],
                    "ic_val_bull": ic[("VALIDATION", "Bullish")], "ic_val_bear": ic[("VALIDATION", "Bearish")],
                    "J": J, "eligible": bool(eligible), "inconclusive": incon}, J

        live_ev = evaluate(live_w)
        live_ic: dict = {"TRAIN": {}, "VALIDATION": {}}
        live_q: dict = {"TRAIN": {}, "VALIDATION": {}}
        live_dec: dict = {"TRAIN": {}, "VALIDATION": {}}
        live_inc: dict = {"TRAIN": {}, "VALIDATION": {}}
        for (seg, d), (ic, qual, dec, incon) in live_ev.items():
            live_ic[seg][d], live_q[seg][d], live_dec[seg][d], live_inc[seg][d] = ic, qual, dec, bool(incon)
        live_J = _mean2(live_ic["VALIDATION"]["Bullish"], live_ic["VALIDATION"]["Bearish"])

        rows = []
        best = None
        best_key = None
        for w in grid:
            r_, J = row(w, evaluate(w))
            rows.append(r_)
            if r_["eligible"] and not math.isnan(J):
                key = (-round(J, 12), round(sum(abs(a - b) for a, b in zip(w, live_w)), 12), w)
                if best_key is None or key < best_key:
                    best_key, best = key, r_

        blocked = [d for d in DIRECTIONS if live_inc["VALIDATION"][d]]
        if blocked:
            selected, reason = None, f"live VALIDATION inconclusive ({', '.join(blocked)})"
        elif best is None:
            selected, reason = None, "no eligible candidate"
        else:
            selected = {"weights": dict(best["weights"]), "J": best["J"],
                        "ic": {"TRAIN": {"Bullish": best["ic_train_bull"], "Bearish": best["ic_train_bear"]},
                               "VALIDATION": {"Bullish": best["ic_val_bull"], "Bearish": best["ic_val_bear"]}}}
            reason = "selected"
        result[h] = {"selected": selected, "reason": reason, "candidates_tried": len(grid),
                     "live": {"weights": dict(zip(RULES, live_w)), "J": live_J, "ic": live_ic,
                              "qualifying_months": live_q, "decisive": live_dec, "inconclusive": live_inc},
                     "candidates": rows}
    return jsonable(result)


# --------------------------------------------------------------- paired comparison

def paired_comparison(live_ic: dict, selected_ic: dict, *, resamples: int = stats.RESAMPLES,
                      seed: int = stats.SEED) -> dict:
    """Paired month-cluster bootstrap of the selected variant against the live one.

    ``live_ic`` / ``selected_ic``: ``{direction: per-month IC vector}`` aligned to the
    segment's months. ONE set of month draws is used for both variants and both
    directions. Each direction's resample mean is the equal-weight mean over the drawn
    months that qualify for THAT variant; ``J_b`` = mean of the two directions; a
    resample in which any direction of either variant has no valid month is dropped
    and counted. ``diff = J_selected - J_live``.
    """
    n_months = len(next(iter(live_ic.values())))
    counts = stats.month_resample_counts(n_months, resamples=resamples, seed=seed)
    boots = {name: {d: stats.resampled_means(vec[d], counts) for d in DIRECTIONS}
             for name, vec in (("live", live_ic), ("selected", selected_ic))}
    points = {name: {d: stats.equal_weight_mean(vec[d]) for d in DIRECTIONS}
              for name, vec in (("live", live_ic), ("selected", selected_ic))}
    j_boot = {n: (boots[n]["Bullish"] + boots[n]["Bearish"]) / 2.0 for n in boots}   # nan propagates
    diff_b = j_boot["selected"] - j_boot["live"]
    lo, hi, n_valid, n_dropped = stats.percentile_ci(diff_b)
    j_live = _mean2(points["live"]["Bullish"], points["live"]["Bearish"])
    j_sel = _mean2(points["selected"]["Bullish"], points["selected"]["Bearish"])
    by_dir = {}
    for d in DIRECTIONS:
        db = boots["selected"][d] - boots["live"][d]
        dlo, dhi, dv, dd = stats.percentile_ci(db)
        by_dir[d] = {"ic_live": points["live"][d], "ic_selected": points["selected"][d],
                     "diff": points["selected"][d] - points["live"][d], "diff_ci": _ci(dlo, dhi),
                     "diff_n_valid": dv, "diff_n_dropped": dd}
    return jsonable({"J_live": j_live, "J_selected": j_sel, "diff": j_sel - j_live, "diff_ci": _ci(lo, hi),
                     "diff_n_valid": n_valid, "diff_n_dropped": n_dropped,
                     "p_pos": stats.one_sided_p(diff_b, "pos"), "by_direction": by_dir})


def worth_taking(paired, p_adj, selected_inconclusive: dict) -> bool:
    """Protocol section 7: a candidate was selected, its holdout user-view is not
    INCONCLUSIVE in either direction, the paired J difference has CI lower > 0 with
    Holm-adjusted (Family 2) p < 0.025, and no direction's paired IC difference has a
    CI upper bound < 0 (no significant harm)."""
    if paired is None or p_adj is None or any(selected_inconclusive.get(d, True) for d in DIRECTIONS):
        return False
    ci = paired.get("diff_ci")
    if ci is None or not ci[0] > 0:
        return False
    if not p_adj < FAMILY_ALPHA_ONE_SIDED:
        return False
    for d in DIRECTIONS:
        dci = paired["by_direction"][d]["diff_ci"]
        if dci is not None and dci[1] < 0:
            return False
    return True


# ---------------------------------------------------------------- holdout evaluation

def _t9_figures(rep: dict) -> dict:
    uv, q = rep["user_view"], rep["user_view"]["quintiles"]
    bs = rep["all_view"]["band_spread"]
    bs_ci = bs.get("ci")
    return {"class": uv["class"],
            "ranking_supported": bool(uv["class"] == "DISCRIMINATES" and q["nondecreasing_steps"] >= 3),
            "filter_supported": bool(bs_ci is not None and bs_ci[0] > 0),
            "ic": uv["ic"], "ic_ci": uv.get("ic_ci"), "n_visible": rep["n_visible"],
            "quintile_means": q["means"], "quintile_spread": q["spread"],
            "quintile_spread_ci": q.get("spread_ci"), "quintile_steps": q["nondecreasing_steps"],
            "band_spread": bs["mean"], "band_spread_ci": bs_ci}


def evaluate_holdout(cols, all_months, weights: dict, selection: dict, *,
                     resamples: int = stats.RESAMPLES) -> dict:
    """The single holdout look: live, selected (where one exists), equal and trend-only
    variants per horizon and direction, all with CIs; Family 1 = the live cells; the
    paired comparison selected vs live; Family 2; ticket-09 inputs."""
    all_months = np.asarray(all_months, dtype=np.int64)
    variants: dict[str, dict[str, Variant]] = {}
    for h in SCORING_HORIZONS:
        vs = {"live": live_variant(weights[h])}
        sel = (selection.get(h) or {}).get("selected")
        if sel is not None:
            vs["selected"] = Variant("selected", tuple(float(sel["weights"][k]) for k in RULES))
        vs["equal"] = equal_variant()
        vs["trend_only"] = trend_variant()
        variants[h] = vs
    names = [n for n in ("live", "selected", "equal", "trend_only") if any(n in variants[h] for h in variants)]

    cells: dict = {n: {} for n in names}
    scores: dict = {}
    for h in SCORING_HORIZONS:
        for n, v in variants[h].items():
            scores[(h, n)] = variant_scores(cols, v.weights)
            cells[n][h] = {d: cell_report(cols, cell_rows(cols, h, d), scores[(h, n)], all_months,
                                          with_ci=True, resamples=resamples) for d in DIRECTIONS}
    for n in names:   # one Holm family per variant: live = Family 1
        apply_family([cells[n][h][d] for h in cells[n] for d in DIRECTIONS])

    paired: dict = {}
    for h in SCORING_HORIZONS:
        if "selected" not in variants[h]:
            paired[h] = None
            continue
        vec = {n: {d: cell_month_vectors(cols, cell_rows(cols, h, d), scores[(h, n)], all_months)["ic"]
                   for d in DIRECTIONS} for n in ("live", "selected")}
        paired[h] = paired_comparison(vec["live"], vec["selected"], resamples=resamples)
    p2 = [_nan(paired[h]["p_pos"]) if paired[h] is not None else float("nan") for h in SCORING_HORIZONS]
    adj2 = stats.holm_adjust(p2)
    family2 = {"m": len(SCORING_HORIZONS),
               "p_pos": {h: (_f(p) if paired[h] is not None else None) for h, p in zip(SCORING_HORIZONS, p2)},
               "p_adj": {h: _f(a) for h, a in zip(SCORING_HORIZONS, adj2)}}

    worth = {}
    for h, a in zip(SCORING_HORIZONS, adj2):
        if paired[h] is None:
            worth[h] = False
            continue
        incon = {d: bool(cells["selected"][h][d]["user_view"]["inconclusive"]) for d in DIRECTIONS}
        worth[h] = worth_taking(paired[h], _f(a), incon)

    t9: dict = {}
    for h in SCORING_HORIZONS:
        t9[h] = {}
        for d in DIRECTIONS:
            t9[h][d] = {"live": _t9_figures(cells["live"][h][d])}
            if worth[h]:
                t9[h][d]["selected"] = _t9_figures(cells["selected"][h][d])

    roles = {"live": "decision", "selected": "candidate", "equal": "baseline", "trend_only": "baseline"}
    return jsonable({
        "cells": cells, "roles": {n: roles[n] for n in names},
        "variants": {h: {n: list(v.weights) for n, v in variants[h].items()} for h in variants},
        "paired": paired, "family2": family2, "worth_taking_to_ticket_09": worth,
        "ticket09_inputs": t9, "bootstrap": {"resamples": int(resamples), "seed": stats.SEED},
    })
