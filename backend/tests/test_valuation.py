"""T2 (#903): valuation maths (pure). Split basis, Q4 implied after restatement,
TTM, P/E readings, cap, log-space bands, windows, percentile, reason codes.

Ratio convention (yfinance): new shares per old share, 4-for-1 = 4.0, 1-for-10 = 0.1.
"""
import copy
import math
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.data.edgar import ConceptSeries, PeriodFigure
from app.services import config_loader
from app.services import valuation as v
from app.services.valuation import RawBar, Split

TAG = "EarningsPerShareDiluted"


def D(s: str) -> date:
    return date.fromisoformat(s)


def fig(start: str, end: str, val: float, filed: str) -> PeriodFigure:
    return PeriodFigure(D(start), D(end), Decimal(str(val)), D(filed), TAG)


def qfig(end: str, val: float, filed: str) -> PeriodFigure:
    e = D(end)
    return PeriodFigure(e - timedelta(days=90), e, Decimal(str(val)), D(filed), TAG)


def cfg(**over) -> dict:
    config_loader.load_valuation_cfg.cache_clear()
    c = copy.deepcopy(config_loader.load_valuation_cfg())
    config_loader.load_valuation_cfg.cache_clear()
    c.update(over)
    return c


def daily(start: str, n: int, price) -> list[RawBar]:
    s = D(start)
    return [RawBar(s + timedelta(days=i), float(price(i, s + timedelta(days=i)))) for i in range(n)]


def quarter_ends(first: str, n: int) -> list[date]:
    """n consecutive calendar quarter ends starting at `first` (a month end)."""
    f, out = D(first), []
    for k in range(n):
        m = f.month - 1 + 3 * (k + 1)
        y, mo = f.year + m // 12, m % 12 + 1
        nxt = date(y + (mo == 12), mo % 12 + 1, 1)
        out.append(nxt - timedelta(days=1))
    return [f] + out[:-1] if n else []


def steady_series(eps_of=lambda i: 1.0 + 0.04 * i, n=13, first="2022-03-31", lag=35) -> ConceptSeries:
    ends = quarter_ends(first, n)
    return ConceptSeries(quarters=[qfig(str(e), eps_of(i), str(e + timedelta(days=lag)))
                                   for i, e in enumerate(ends)])


def good(**over) -> dict:
    """A fully healthy symbol; tests override one thing at a time."""
    kw = dict(cik="0000001", sector="Technology", series=steady_series(), splits=[],
              bars=daily("2022-07-01", 1095, lambda i, d: 25 + 3 * math.sin(i / 9)),
              non_raw_bars=0, cfg=cfg(windows_years=[1, 3]))
    kw.update(over)
    return kw


# --------------------------------------------------------------- share basis

def test_eps_dated_by_first_filing_not_quarter_end():
    # GOOGL-style: quarter ended 2022-06-30, first filed 2022-07-26, AFTER the
    # 2022-07-18 20-for-1: the figure is already post-split, must not be divided again.
    splits = [Split(D("2022-07-18"), 20.0)]
    post = qfig("2022-06-30", 1.21, "2022-07-26")
    pre = qfig("2022-03-31", 17.46, "2022-04-26")
    assert v.restate_eps(post, splits) == pytest.approx(1.21)
    assert v.restate_eps(pre, splits) == pytest.approx(17.46 / 20)


def test_filing_on_the_ex_date_is_not_divided():
    # strictly AFTER the first-filing date: a split whose ex-date equals the filing date
    # is already in the figure's basis.
    splits = [Split(D("2022-07-18"), 20.0)]
    assert v.restate_eps(qfig("2022-06-30", 1.21, "2022-07-18"), splits) == pytest.approx(1.21)
    assert v.restate_eps(qfig("2022-06-30", 1.21, "2022-07-17"), splits) == pytest.approx(1.21 / 20)


def test_ratio_convention_forward_and_reverse():
    assert v.restate_eps(qfig("2024-03-31", 0.5, "2024-04-30"), [Split(D("2024-06-03"), 0.1)]) == pytest.approx(5.0)
    assert v.restate_eps(qfig("2024-03-31", 8.0, "2024-04-30"), [Split(D("2024-06-03"), 4.0)]) == pytest.approx(2.0)
    two = [Split(D("2024-06-03"), 4.0), Split(D("2025-01-02"), 2.0)]
    assert v.restate_eps(qfig("2024-03-31", 8.0, "2024-04-30"), two) == pytest.approx(1.0)


def test_close_restated_by_later_splits_only():
    splits = [Split(D("2024-06-03"), 4.0)]
    bars = [RawBar(D("2024-05-31"), 200.0), RawBar(D("2024-06-03"), 50.0)]
    out = v.restate_closes(bars, splits)
    assert out[0][1] == pytest.approx(50.0)     # before the ex-date: divided
    assert out[1][1] == pytest.approx(50.0)     # on the ex-date: already post-split


def test_no_splits_close_is_the_raw_close():
    # basis comes from the split list alone; dividends and adj_factor never enter
    bars = [RawBar(D("2024-05-31"), 100.0), RawBar(D("2024-06-03"), 99.0)]
    assert [c for _, c in v.restate_closes(bars, [])] == [100.0, 99.0]


@pytest.mark.parametrize("ratio", [4.0, 0.1, 1.5])
def test_split_alone_never_changes_pe(ratio):
    # An unchanged business: quarterly EPS 1.0 pre-split (1.0/ratio as reported after).
    split_day = D("2024-06-03")
    ends = quarter_ends("2023-06-30", 6)
    qs = []
    for e in ends:
        filed = e + timedelta(days=30)
        eps = 1.0 if filed < split_day else 1.0 / ratio
        qs.append(qfig(str(e), eps, str(filed)))
    splits = [Split(split_day, ratio)]
    steps = v.build_eps_steps(ConceptSeries(quarters=qs), splits, max_span_days=370)
    bars = [RawBar(D("2024-05-31"), 100.0), RawBar(D("2024-06-01"), 100.0),
            RawBar(D("2024-06-03"), 100.0 / ratio), RawBar(D("2024-06-04"), 100.0 / ratio)]
    pes = [r.pe for r in v.pe_per_bar(bars, steps, splits)]
    assert all(p is not None for p in pes)
    assert pes == pytest.approx([pes[0]] * 4)
    # price 100 (pre) over TTM EPS 4.0 (pre-split basis) = 25 whatever the ratio
    assert pes[0] == pytest.approx(25.0)


def test_split_across_the_eps_window_mixed_basis_ttm():
    # Q1,Q2 filed pre-split (basis 1), Q3,Q4 filed post-split (basis /4): TTM on today's basis
    splits = [Split(D("2024-06-03"), 4.0)]
    series = ConceptSeries(quarters=[qfig("2023-12-31", 4.0, "2024-02-01"), qfig("2024-03-31", 4.0, "2024-05-01"),
                                     qfig("2024-06-30", 1.0, "2024-08-01"), qfig("2024-09-30", 1.0, "2024-11-01")])
    steps = v.build_eps_steps(series, splits, max_span_days=370)
    assert len(steps) == 1 and steps[0].eps == pytest.approx(4.0)   # 1+1+1+1


# ---------------------------------------------------------------- implied Q4

def test_q4_implied_after_restating_to_todays_basis():
    # AAPL FY2020: Q1-Q3 filed before the 2020-08-31 4-for-1, the FY figure after it.
    splits = [Split(D("2020-08-31"), 4.0)]
    series = ConceptSeries(
        quarters=[fig("2019-09-29", "2019-12-28", 4.99, "2020-01-29"),
                  fig("2019-12-29", "2020-03-28", 2.55, "2020-04-30"),
                  fig("2020-03-29", "2020-06-27", 2.58, "2020-07-31")],
        fiscal_years=[fig("2019-09-29", "2020-09-26", 3.26, "2020-10-30")])
    qs = v.build_quarters(series, splits)
    assert [round(q.eps, 4) for q in qs] == [1.2475, 0.6375, 0.645, 0.73]
    q4 = qs[-1]
    assert q4.implied and q4.eps == pytest.approx(0.73, abs=1e-9)
    assert q4.end == D("2020-09-26") and q4.first_filed == D("2020-10-30")
    assert q4.eps > 0   # the unrestated arithmetic would give 3.26 - 10.12 = -6.86


def test_q4_not_implied_when_a_quarter_is_missing():
    series = ConceptSeries(
        quarters=[fig("2019-09-29", "2019-12-28", 1.0, "2020-01-29"),
                  fig("2020-03-29", "2020-06-27", 1.0, "2020-07-31")],
        fiscal_years=[fig("2019-09-29", "2020-09-26", 4.0, "2020-10-30")])
    qs = v.build_quarters(series, [])
    assert len(qs) == 2 and not any(q.implied for q in qs)   # a gap stays a gap


def test_annual_only_filer_uses_fiscal_years():
    series = ConceptSeries(fiscal_years=[fig("2022-01-01", "2022-12-31", 5.0, "2023-02-20"),
                                         fig("2023-01-01", "2023-12-31", 6.0, "2024-02-20")])
    steps = v.build_eps_steps(series, [], max_span_days=370)
    assert [(s.effective, s.eps) for s in steps] == [(D("2023-02-20"), 5.0), (D("2024-02-20"), 6.0)]


def test_ttm_is_four_quarters_and_dated_by_the_newest_filing():
    series = steady_series(eps_of=lambda i: 1.0, n=5)
    steps = v.build_eps_steps(series, [], max_span_days=370)
    assert [s.eps for s in steps] == [4.0, 4.0]
    assert steps[0].effective == series.quarters[3].first_filed


def test_ttm_skipped_when_a_quarter_is_missing():
    ends = quarter_ends("2023-03-31", 6)
    del_idx = 2
    qs = [qfig(str(e), 1.0, str(e + timedelta(days=30))) for i, e in enumerate(ends) if i != del_idx]
    assert v.build_eps_steps(ConceptSeries(quarters=qs), [], max_span_days=370) == []


def test_value_at_forward_fills_never_looks_ahead():
    steps = [v.EpsStep(D("2024-02-01"), D("2023-12-31"), 4.0), v.EpsStep(D("2024-05-01"), D("2024-03-31"), 5.0)]
    assert v.value_at(steps, D("2024-01-31")) is None
    assert v.value_at(steps, D("2024-02-01")).eps == 4.0
    assert v.value_at(steps, D("2024-04-30")).eps == 4.0
    assert v.value_at(steps, D("2024-05-01")).eps == 5.0


# ------------------------------------------------------ safety net (jumps)

def test_unexplained_price_jump_is_flagged():
    bars = [RawBar(D("2024-05-30"), 100.0), RawBar(D("2024-05-31"), 100.0), RawBar(D("2024-06-03"), 25.0)]
    assert v.unexplained_jumps(bars, []) == [D("2024-06-03")]
    assert v.unexplained_jumps(bars, [Split(D("2024-06-03"), 4.0)]) == []
    assert v.unexplained_jumps(bars, [Split(D("2024-06-05"), 4.0)]) == []       # within 3 days
    assert v.unexplained_jumps(bars, [Split(D("2024-06-10"), 4.0)]) == [D("2024-06-03")]


def test_jump_check_both_directions_and_below_threshold():
    up = [RawBar(D("2024-05-31"), 5.0), RawBar(D("2024-06-03"), 50.0)]
    assert v.unexplained_jumps(up, []) == [D("2024-06-03")]
    small = [RawBar(D("2024-05-31"), 100.0), RawBar(D("2024-06-03"), 150.0)]   # 1.5x: not caught
    assert v.unexplained_jumps(small, []) == []


# --------------------------------------------------- readings, cap, bands

def test_known_answer_bands_in_log_space():
    # 41 bars with ln(P/E) = 0.05*i for i in -20..20, TTM EPS exactly 1.0:
    # median 0 -> reference 1.0; quartiles -0.5/+0.5 -> sigma = 1/1.349.
    series = steady_series(eps_of=lambda i: 0.25, n=6, first="2024-03-31")
    bars = [RawBar(D("2025-06-01") + timedelta(days=i + 20), math.exp(0.05 * i)) for i in range(-20, 21)]
    res = v.assess(**good(series=series, bars=bars, cfg=cfg(windows_years=[1], min_bars=40)))
    assert res.available, res.reason
    w = res.windows[0]
    assert w.readings == 41 and w.excluded_bars == 0
    sigma = 1 / 1.349
    assert w.reference == pytest.approx(1.0)
    assert w.sigma == pytest.approx(sigma)
    last = w.points[-1]
    assert last.fair == pytest.approx(1.0)
    assert last.cheap == pytest.approx(math.exp(-sigma))
    assert last.rich == pytest.approx(math.exp(sigma))
    assert last.pe == pytest.approx(math.exp(1.0))


def test_amzn_style_near_zero_eps_bars_are_absent_not_huge():
    # TTM EPS collapses to a cent for a stretch: P/E in the thousands -> no reading.
    ends = quarter_ends("2021-03-31", 17)
    eps = [1.0] * 17
    for i in (5, 6, 7, 8):          # four quarters of 0.0025 -> TTM 0.01 for one quarter
        eps[i] = 0.0025
    series = ConceptSeries(quarters=[qfig(str(e), eps[i], str(e + timedelta(days=35))) for i, e in enumerate(ends)])
    bars = daily("2022-07-01", 1095, lambda i, d: 100.0)
    res = v.assess(**good(series=series, bars=bars, cfg=cfg(windows_years=[3])))
    assert res.available, res.reason
    w = res.windows[0]
    assert 85 <= w.excluded_bars <= 95                      # the ~91 days at 10,000x
    assert w.multiple_cap == pytest.approx(6 * 100 / 3.0025, rel=1e-6)   # 6 x the median multiple
    assert max(p.pe for p in w.points) < 100.0 and all(p.pe <= w.multiple_cap for p in w.points)
    assert w.points[-1].day == bars[-1].day


def test_hims_style_loss_quarters_are_gaps_and_today_has_no_valuation():
    series = steady_series(eps_of=lambda i: 1.0 if i < 10 else -1.5)
    res = v.assess(**good(series=series))
    assert not res.available and res.reason == "losing_money"
    pes = v.pe_per_bar(good(series=series)["bars"], v.build_eps_steps(series, [], 370), [])
    assert pes[-1].pe is None and pes[-1].eps is not None and pes[-1].eps <= 0


def _five_quarters(eps: list[float], filed: list[str]) -> ConceptSeries:
    ends = quarter_ends("2024-03-31", 5)
    return ConceptSeries(quarters=[qfig(str(e), eps[i], filed[i]) for i, e in enumerate(ends)])


def test_two_pass_cap_resolves_after_dropping_contamination():
    # Price flat at 100. TTM EPS is 0.05 for 30 days (P/E 2000, a vanished denominator),
    # then 5.0 for 40 days (P/E 20). The first median already sits in the good group;
    # the cap must land near 6 x 20, not near 6 x 2000.
    series = _five_quarters([0.0125, 0.0125, 0.0125, 0.0125, 4.9625],
                            ["2024-05-01", "2024-08-01", "2024-11-01", "2025-04-01", "2025-05-01"])
    bars = daily("2025-04-01", 70, lambda i, d: 100.0)
    res = v.assess(**good(series=series, bars=bars, cfg=cfg(windows_years=[1], min_bars=40)))
    assert res.available, res.reason
    w = res.windows[0]
    assert w.readings == 40 and w.excluded_bars == 30
    assert w.multiple_cap == pytest.approx(120.0)


def test_cap_factor_zero_switches_cap_off():
    series = _five_quarters([1.25, 1.25, 1.25, 1.25, -3.7],
                            ["2024-05-01", "2024-08-01", "2024-11-01", "2025-05-01", "2025-06-15"])
    bars = daily("2025-05-01", 60, lambda i, d: 100.0)
    capped = v.assess(**good(series=series, bars=bars, cfg=cfg(windows_years=[1], min_bars=40)))
    assert (capped.available, capped.reason) == (False, "near_zero")     # newest P/E is 2000x
    off = v.assess(**good(series=series, bars=bars,
                          cfg=cfg(windows_years=[1], min_bars=40, max_multiple_factor=0)))
    assert off.available and off.windows[0].readings == 60 and off.windows[0].multiple_cap is None


def test_thin_window_is_extended_backwards_and_says_so():
    # dense history, then a sparse year: the 1Y window holds ~30 bars (< min_bars 40),
    # so the sample walks back; only the window itself is drawn.
    bars = daily("2023-01-01", 181, lambda i, d: 25 + 3 * math.sin(d.toordinal() / 9))
    bars += [RawBar(D("2023-07-01") + timedelta(days=15 * k), 25 + 3 * math.sin((D("2023-07-01") + timedelta(days=15 * k)).toordinal() / 9))
             for k in range(25)]
    series = steady_series(eps_of=lambda i: 1.0, n=9)
    res = v.assess(**good(series=series, bars=bars, cfg=cfg(windows_years=[1], min_bars=40)))
    assert res.available, res.reason
    w = res.windows[0]
    assert sum(1 for b in bars if b.day >= w.window_start) < 40
    assert w.sample_start < w.window_start
    assert w.readings >= 40
    assert min(p.day for p in w.points) >= w.window_start


def test_window_unavailable_when_history_too_short_even_after_extension():
    bars = daily("2025-05-20", 20, lambda i, d: 25.0)
    series = steady_series(eps_of=lambda i: 1.0, n=6, first="2024-03-31")
    res = v.assess(**good(series=series, bars=bars))
    assert not res.available and res.reason == "thin_window"


def test_published_metadata():
    last = good()["bars"][-1].day
    res = v.assess(**good(splits=[Split(D("2022-09-01"), 2.0)]))
    assert res.available
    w = res.windows[0]
    assert w.years == 1 and w.sample_end == last
    assert w.current is True and w.no_reading_reason is None
    assert w.latest_reading_date == last
    assert w.points[0].day >= w.window_start
    assert res.splits == [(D("2022-09-01"), 2.0)]
    assert res.price_as_of == last
    assert res.eps_as_of == steady_series().quarters[-1].first_filed
    assert res.stale_eps is False


def test_split_list_and_raw_prices_alone_drive_the_basis_alpaca_style():
    # raw prices halve at the ex-date, the list says 2-for-1: bands continuous across it
    splits = [Split(D("2024-06-01"), 2.0)]
    series = steady_series(eps_of=lambda i: 1.0, n=13, first="2022-03-31")
    # business unchanged: EPS reported after the split is half
    qs = []
    for q in series.quarters:
        qs.append(PeriodFigure(q.start, q.end, q.val / 2 if q.first_filed >= D("2024-06-01") else q.val,
                               q.first_filed, q.tag))
    bars = daily("2022-07-01", 1095, lambda i, d: 100.0 if d < D("2024-06-01") else 50.0)
    res = v.assess(**good(series=ConceptSeries(quarters=qs), splits=splits, bars=bars,
                          cfg=cfg(windows_years=[3])))
    assert res.available, res.reason
    pes = {round(p.pe, 6) for p in res.windows[0].points}
    assert pes == {25.0}


def test_missing_split_makes_valuation_unavailable_not_wrong():
    bars = daily("2022-07-01", 1095, lambda i, d: 100.0 if d < D("2024-06-01") else 25.0)
    res = v.assess(**good(bars=bars, splits=[]))
    assert not res.available and res.reason == "split_history_inconsistent"


# ------------------------------------------------------------ percentile

def test_percentile_known_answer():
    # readings 10..29 (20 values); today's value 24: 14 of 20 strictly lower -> richer than 70%
    pes = [float(x) for x in range(10, 30)]
    assert v.share_below(pes, 24.0) == pytest.approx(0.70)
    assert v.share_above(pes, 24.0) == pytest.approx(5 / 20)
    assert v.share_below(pes, 10.0) == 0.0 and v.share_above(pes, 29.0) == 0.0


def test_long_history_percentile_and_years_covered():
    series = steady_series(eps_of=lambda i: 1.0, n=13)
    # TTM EPS 4.0; price drifts up so today's P/E is the richest of the history
    bars = daily("2023-03-01", 800, lambda i, d: 40 + i * 0.1)
    res = v.assess(**good(series=series, bars=bars, cfg=cfg(windows_years=[1], min_bars=40)))
    assert res.available, res.reason
    p = res.percentile
    assert p.richer_than > 0.99 and p.cheaper_than == 0.0
    assert p.years == pytest.approx((p.last - p.first).days / 365.25)
    assert p.years > 1.5


# ----------------------------------------------------------- reason codes

def test_reason_no_cik():
    res = v.assess(**good(cik=None))
    assert (res.available, res.reason) == (False, "no_cik")


@pytest.mark.parametrize("sector", ["Financials", "Real Estate"])
def test_reason_business_type_not_meaningful(sector):
    res = v.assess(**good(sector=sector))
    assert (res.available, res.reason) == (False, "business_type")


def test_reason_too_few_quarters():
    res = v.assess(**good(series=steady_series(n=3)))
    assert (res.available, res.reason) == (False, "too_few_quarters")
    res = v.assess(**good(series=None))
    assert (res.available, res.reason) == (False, "too_few_quarters")


def test_reason_split_history_unknown_when_list_is_none():
    # None = the fetch failed; [] = a genuine empty list. Never the same thing.
    res = v.assess(**good(splits=None))
    assert (res.available, res.reason) == (False, "split_history_unknown")
    assert v.assess(**good(splits=[])).available


def test_reason_stale_eps():
    res = v.assess(**good(series=steady_series(n=9, first="2022-03-31"),
                          bars=daily("2023-01-01", 1000, lambda i, d: 25.0)))
    assert (res.available, res.reason) == (False, "stale_eps")
    assert res.stale_eps is True


def test_reason_price_history_not_raw():
    res = v.assess(**good(bars=daily("2025-06-01", 10, lambda i, d: 25.0), non_raw_bars=900))
    assert (res.available, res.reason) == (False, "price_history_not_raw")


def test_non_raw_bars_are_counted_as_excluded():
    res = v.assess(**good(non_raw_bars=7))
    assert res.available and res.non_raw_bars == 7
    assert res.windows[0].excluded_bars >= 7


def test_reason_near_zero_today():
    ends = quarter_ends("2022-03-31", 13)
    eps = [1.0] * 13
    for i in (9, 10, 11, 12):
        eps[i] = 0.001
    series = ConceptSeries(quarters=[qfig(str(e), eps[i], str(e + timedelta(days=35))) for i, e in enumerate(ends)])
    res = v.assess(**good(series=series, bars=daily("2022-07-01", 1095, lambda i, d: 100.0)))
    assert (res.available, res.reason) == (False, "near_zero")


def test_reason_no_reading_today_when_eps_not_known_yet():
    series = steady_series(n=5, first="2025-03-31", lag=200)    # first TTM only known after the last bar
    bars = daily("2025-06-01", 60, lambda i, d: 25.0)
    res = v.assess(**good(series=series, bars=bars, cfg=cfg(windows_years=[1], min_bars=10)))
    assert (res.available, res.reason) == (False, "no_reading_today")


def test_reason_codes_are_closed_set():
    assert set(v.REASONS) == {"no_cik", "too_few_quarters", "losing_money", "near_zero", "business_type",
                              "no_reading_today", "stale_eps", "price_history_not_raw",
                              "split_history_unknown", "split_history_inconsistent", "thin_window"}
