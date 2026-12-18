"""Valuation lines maths (Analysis page, Phase 1). Pure functions over lists: no I/O.

Method ported from MarketLab's VALUATION-BANDS / VALUATION-LINES notes:
trailing-twelve-month (TTM) EPS as a step keyed on first-filing dates, trailing P/E
per bar, a relative two-pass cap, then reference = median of ln(P/E) and
sigma = IQR(ln P/E) / 1.349, with cheap/fair/rich = reference * exp(-/0/+ k*sigma) * EPS.

Share basis (every line is tested): EVERYTHING is put on today's share basis.
Ratio convention (yfinance): new shares per old share, 4-for-1 = 4.0, 1-for-10 = 0.1.
  price:  close_today(t) = raw_close(t) / product of ratios with ex-date > t
  EPS:    eps_today = eps / product of ratios with ex-date STRICTLY AFTER the figure's
          first-filing date (a filing made after a split already reports post-split EPS;
          never keyed on the quarter end)
so a split alone never changes a P/E. `adj_factor` is never used (it includes
dividends). Q4 is implied only AFTER Q1-Q3 and the FY figure are on today's basis.

Missing or doubtful split data gives an unavailable result with a reason code, never
a number. Raw closes only: the caller passes raw bars (T4's reader).
"""
from __future__ import annotations

import math
import statistics
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import date, timedelta

from app.data.edgar import ConceptSeries, PeriodFigure

REASONS = (
    "no_cik", "too_few_quarters", "losing_money", "near_zero", "business_type",
    "no_reading_today", "stale_eps", "price_history_not_raw",
    "split_history_unknown", "split_history_inconsistent", "thin_window",
)

# Canonical sector names (sector_map.sector_for_symbol) where a trailing P/E does
# not describe the business: banks and insurers, REITs.
NOT_MEANINGFUL_SECTORS = frozenset({"Financials", "Real Estate"})

JUMP_RATIO = 1.8          # bar-to-bar raw close ratio that needs a listed split
JUMP_SPLIT_DAYS = 3       # ... within this many days of the move


@dataclass(frozen=True)
class Split:
    ex_date: date
    ratio: float          # new shares per old share: 4-for-1 = 4.0, 1-for-10 = 0.1


@dataclass(frozen=True)
class RawBar:
    day: date
    close: float          # RAW close (never adjusted)


@dataclass(frozen=True)
class Quarter:
    start: date
    end: date
    eps: float            # today's share basis
    first_filed: date
    implied: bool = False


@dataclass(frozen=True)
class EpsStep:
    effective: date       # first date the TTM figure was knowable
    end: date             # end of its newest quarter
    eps: float            # TTM EPS, today's share basis


@dataclass(frozen=True)
class BarPe:
    day: date
    close: float          # today's share basis
    eps: float | None     # TTM EPS in force (None = no figure known yet)
    pe: float | None      # None unless eps > 0


@dataclass(frozen=True)
class Point:
    day: date
    cheap: float
    fair: float
    rich: float
    pe: float


@dataclass
class WindowResult:
    years: float
    available: bool
    reason: str | None = None
    window_start: date | None = None
    sample_start: date | None = None
    sample_end: date | None = None
    readings: int = 0
    excluded_bars: int = 0          # window bars with an EPS figure but no reading, plus non-raw bars
    multiple_cap: float | None = None
    reference: float | None = None
    sigma: float | None = None
    k: float | None = None
    latest_reading_date: date | None = None
    current: bool = False
    no_reading_reason: str | None = None   # for the newest bar: no_eps | losing_money | near_zero
    points: list[Point] = field(default_factory=list)


@dataclass(frozen=True)
class PercentileResult:
    richer_than: float    # share of long-history readings strictly below today's P/E
    cheaper_than: float   # share strictly above
    years: float
    first: date
    last: date
    readings: int


@dataclass
class ValuationResult:
    available: bool
    reason: str | None = None
    windows: list[WindowResult] = field(default_factory=list)
    percentile: PercentileResult | None = None
    splits: list[tuple[date, float]] = field(default_factory=list)
    price_as_of: date | None = None
    eps_as_of: date | None = None
    stale_eps: bool = False
    latest_ttm_eps: float | None = None
    non_raw_bars: int = 0


# --------------------------------------------------------------------- basis

def _split_product_after(splits: list[Split], day: date) -> float:
    return math.prod(s.ratio for s in splits if s.ex_date > day)


def restate_eps(figure: PeriodFigure, splits: list[Split]) -> float:
    """EPS on today's share basis: divided by splits strictly after the FIRST filing."""
    return float(figure.val) / _split_product_after(splits, figure.first_filed)


def restate_closes(bars: list[RawBar], splits: list[Split]) -> list[tuple[date, float]]:
    """Raw close on today's share basis: divided by splits whose ex-date is after the bar."""
    return [(b.day, b.close / _split_product_after(splits, b.day)) for b in bars]


# ------------------------------------------------------------------ EPS steps

def build_quarters(series: ConceptSeries, splits: list[Split]) -> list[Quarter]:
    """Q1-Q3 and the implied Q4, all on today's basis.

    Q4 = FY - (Q1+Q2+Q3), computed AFTER each figure is restated by its own first
    filing date. Q4 is implied only when exactly Q1-Q3 of that fiscal year are
    present; otherwise it stays a gap."""
    qs = [Quarter(f.start, f.end, restate_eps(f, splits), f.first_filed) for f in series.quarters]
    have_end = {q.end for q in qs}
    for fy in series.fiscal_years:
        if fy.end in have_end:
            continue
        inside = sorted((q for q in qs if not q.implied
                         and q.start >= fy.start - timedelta(days=7)
                         and q.end <= fy.end - timedelta(days=60)), key=lambda q: q.end)
        if len(inside) != 3:
            continue
        gap = (fy.end - inside[-1].end).days
        if not 60 <= gap <= 120:
            continue
        q4 = restate_eps(fy, splits) - sum(q.eps for q in inside)
        qs.append(Quarter(inside[-1].end + timedelta(days=1), fy.end, q4, fy.first_filed, implied=True))
    qs.sort(key=lambda q: q.end)
    return qs


def build_eps_steps(series: ConceptSeries, splits: list[Split], max_span_days: float) -> list[EpsStep]:
    """TTM EPS steps. Four consecutive quarters (first start to last end within
    `max_span_days`, else a quarter is missing and the window is skipped). A filer
    that reports only annually uses its fiscal-year figures."""
    steps: list[EpsStep] = []
    if series.annual_only:
        for fy in series.fiscal_years:
            steps.append(EpsStep(fy.first_filed, fy.end, restate_eps(fy, splits)))
    else:
        qs = build_quarters(series, splits)
        for i in range(3, len(qs)):
            four = qs[i - 3:i + 1]
            if (four[-1].end - four[0].start).days > max_span_days:
                continue
            steps.append(EpsStep(max(q.first_filed for q in four), four[-1].end, sum(q.eps for q in four)))
    steps.sort(key=lambda s: (s.effective, s.end))
    return steps


def value_at(steps: list[EpsStep], day: date) -> EpsStep | None:
    """Forward fill: the newest step known on `day`; never a look-ahead."""
    i = bisect_right([s.effective for s in steps], day) - 1
    return steps[i] if i >= 0 else None


# ------------------------------------------------------------- price / P/E

def unexplained_jumps(bars: list[RawBar], splits: list[Split]) -> list[date]:
    """Days where the raw close moved by >= 1.8x (either way) with no listed split within
    3 days. A backstop only: it cannot see splits smaller than 1.8x."""
    out: list[date] = []
    ordered = sorted(bars, key=lambda b: b.day)
    for a, b in zip(ordered, ordered[1:]):
        if a.close <= 0 or b.close <= 0:
            continue
        r = b.close / a.close
        if r >= JUMP_RATIO or r <= 1 / JUMP_RATIO:
            if not any(abs((s.ex_date - b.day).days) <= JUMP_SPLIT_DAYS for s in splits):
                out.append(b.day)
    return out


def pe_per_bar(bars: list[RawBar], steps: list[EpsStep], splits: list[Split]) -> list[BarPe]:
    ordered = sorted(bars, key=lambda b: b.day)
    rows: list[BarPe] = []
    for (day, close), _ in zip(restate_closes(ordered, splits), ordered):
        st = value_at(steps, day)
        eps = st.eps if st else None
        rows.append(BarPe(day, close, eps, close / eps if eps is not None and eps > 0 else None))
    return rows


# ------------------------------------------------------------- statistics

def _quantile(sorted_vals: list[float], q: float) -> float:
    pos = q * (len(sorted_vals) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def share_below(values: list[float], x: float) -> float:
    return sum(1 for y in values if y < x) / len(values)


def share_above(values: list[float], x: float) -> float:
    return sum(1 for y in values if y > x) / len(values)


def _resolve_cap(pes: list[float], factor: float) -> float | None:
    """Relative cap in two passes (the first median includes the bars about to go)."""
    if factor <= 0 or not pes:
        return None
    cap1 = factor * statistics.median(pes)
    kept = [p for p in pes if p <= cap1]
    return factor * statistics.median(kept)


def _sample(rows: list[BarPe], start: int, min_bars: int, factor: float):
    """Readings from rows[start:], walking `start` backwards until `min_bars`."""
    while True:
        cand = [r for r in rows[start:] if r.pe is not None]
        cap = _resolve_cap([r.pe for r in cand], factor)
        reads = [r for r in cand if cap is None or r.pe <= cap]
        if len(reads) >= min_bars or start == 0:
            return start, cap, reads
        start = max(0, start - max(1, min_bars - len(reads)))


def _window(rows: list[BarPe], years: float, cfg: dict, non_raw_bars: int) -> WindowResult:
    as_of = rows[-1].day
    window_start = as_of - timedelta(days=round(years * 365.25))
    w_idx = next((i for i, r in enumerate(rows) if r.day >= window_start), len(rows))
    start, cap, reads = _sample(rows, w_idx, cfg["min_bars"], cfg["max_multiple_factor"])
    out = WindowResult(years=years, available=False, window_start=window_start, multiple_cap=cap,
                       sample_start=rows[start].day, sample_end=as_of, readings=len(reads), k=cfg["k"])
    if len(reads) < cfg["min_bars"]:
        out.reason = "thin_window"
        return out
    lns = sorted(math.log(r.pe) for r in reads)
    reference = math.exp(statistics.median(lns))
    sigma = (_quantile(lns, 0.75) - _quantile(lns, 0.25)) / cfg["iqr_divisor"]
    lo, hi = math.exp(-cfg["k"] * sigma), math.exp(cfg["k"] * sigma)
    win = rows[w_idx:]
    out.points = [Point(r.day, reference * lo * r.eps, reference * r.eps, reference * hi * r.eps, r.pe)
                  for r in win if r.pe is not None and (cap is None or r.pe <= cap)]
    out.excluded_bars = (sum(1 for r in win if r.eps is not None) - len(out.points)) + non_raw_bars
    out.available, out.reference, out.sigma = True, reference, sigma
    newest = rows[-1]
    if out.points and out.points[-1].day == newest.day:
        out.current = True
    else:
        out.no_reading_reason = _newest_reason(newest, cap)
    out.latest_reading_date = out.points[-1].day if out.points else None
    return out


def _newest_reason(newest: BarPe, cap: float | None) -> str:
    if newest.eps is None:
        return "no_eps"
    if newest.eps <= 0:
        return "losing_money"
    return "near_zero"


# ------------------------------------------------------------------- entry

def assess(*, cik: str | None, sector: str | None, series: ConceptSeries | None,
           splits: list[Split] | None, bars: list[RawBar], non_raw_bars: int, cfg: dict) -> ValuationResult:
    """The whole valuation for one symbol from plain inputs.

    `splits` None means the split fetch failed (unknown), [] a genuine empty list.
    `bars` are RAW closes only; `non_raw_bars` counts bars the caller dropped because
    their close is not raw (they are never readings)."""
    def no(reason: str, **kw) -> ValuationResult:
        return ValuationResult(available=False, reason=reason, non_raw_bars=non_raw_bars, **kw)

    if not cik:
        return no("no_cik")
    if sector in NOT_MEANINGFUL_SECTORS:
        return no("business_type")
    if splits is None:
        return no("split_history_unknown")
    split_list = sorted(splits, key=lambda s: s.ex_date)
    split_pub = [(s.ex_date, s.ratio) for s in split_list]
    steps = build_eps_steps(series, split_list, cfg["max_ttm_span_days"]) if series else []
    if not steps:
        return no("too_few_quarters", splits=split_pub)
    ordered = sorted(bars, key=lambda b: b.day)
    if len(ordered) < cfg["min_bars"] and non_raw_bars > 0:
        return no("price_history_not_raw", splits=split_pub)
    if not ordered:
        return no("thin_window", splits=split_pub)
    if unexplained_jumps(ordered, split_list):
        return no("split_history_inconsistent", splits=split_pub)

    rows = pe_per_bar(ordered, steps, split_list)
    newest = rows[-1]
    base = dict(splits=split_pub, price_as_of=newest.day)
    st = value_at(steps, newest.day)
    if st is None:
        return no("no_reading_today", **base)
    stale = (newest.day - st.effective).days > cfg["max_eps_stale_days"]
    base.update(eps_as_of=st.effective, stale_eps=stale, latest_ttm_eps=st.eps)
    if stale:
        return no("stale_eps", **base)
    if st.eps <= 0:
        return no("losing_money", **base)
    cand = [r.pe for r in rows if r.pe is not None]
    cap = _resolve_cap(cand, cfg["max_multiple_factor"])
    if cap is not None and newest.pe > cap:
        return no("near_zero", **base)

    windows = [_window(rows, y, cfg, non_raw_bars) for y in cfg["windows_years"]]
    if not any(w.available for w in windows):
        return no("thin_window", windows=windows, **base)
    long_reads = [p for p in cand if cap is None or p <= cap]
    read_days = [r.day for r in rows if r.pe is not None and (cap is None or r.pe <= cap)]
    pct = PercentileResult(
        richer_than=share_below(long_reads, newest.pe), cheaper_than=share_above(long_reads, newest.pe),
        years=(read_days[-1] - read_days[0]).days / 365.25, first=read_days[0], last=read_days[-1],
        readings=len(long_reads))
    return ValuationResult(available=True, windows=windows, percentile=pct, non_raw_bars=non_raw_bars, **base)
