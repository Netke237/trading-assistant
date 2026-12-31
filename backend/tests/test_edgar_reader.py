"""Snapshot reader coverage (#1050) on trimmed real CompanyFacts records. No network.

Known answers are hand-read from the fixture values (see fixtures/edgar_reader/README.md).
"""
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.data import edgar
from app.data.edgar import _build_snapshot

FIX = Path(__file__).parent / "fixtures" / "edgar_reader"


def _load(name: str) -> dict:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def _snap(name: str):
    facts = _load(name)
    return _build_snapshot("TEST", str(facts["cik"]).zfill(10), facts)


def test_anchor_is_the_newest_year_not_the_old_revenue_tags_year():
    # NEE: `Revenues` ends at FY2012, revenue moved to the incl.-assessed-tax tag.
    snap = _snap("nee_anchor.json")
    assert snap.fiscal_period_end == date(2025, 12, 31)
    assert snap.revenue == Decimal("25800000000")
    assert snap.net_income == Decimal("6835000000")
    assert snap.revenue_growth_yoy == pytest.approx((25800 - 23500) / 23500)


def test_net_income_anchors_when_no_revenue_tag_reaches_that_year():
    facts = _load("nee_anchor.json")
    del facts["facts"]["us-gaap"]["RevenueFromContractWithCustomerIncludingAssessedTax"]
    snap = _build_snapshot("TEST", "0000753308", facts)
    assert snap.fiscal_period_end == date(2025, 12, 31)
    assert snap.net_income == Decimal("6835000000")
    assert snap.revenue is None          # never the FY2012 `Revenues` figure
    assert snap.revenue_growth_yoy is None


def test_total_revenues_wins_over_contract_revenue():
    # URI: rental revenue sits outside the contract-revenue tag (3,695M of 16,099M).
    snap = _snap("uri_revenues.json")
    assert snap.fiscal_period_end == date(2025, 12, 31)
    assert snap.revenue == Decimal("16099000000")
    assert snap.prev_revenue == Decimal("15345000000")
    assert snap.gross_margin == pytest.approx(6144 / 16099)


@pytest.mark.parametrize("fixture, period_end, revenue, prev_revenue", [
    # RevenueFromContractWithCustomerIncludingAssessedTax
    ("crwd_including_tax.json", date(2026, 1, 31), "4812005000", "3953624000"),
    # RevenuesNetOfInterestExpense
    ("gs_net_of_interest.json", date(2025, 12, 31), "58283000000", "53512000000"),
    # SalesRevenueGoodsNet
    ("syy_goods_net.json", date(2016, 7, 2), "50366919000", "48680752000"),
])
def test_revenue_found_under_the_added_tags(fixture, period_end, revenue, prev_revenue):
    snap = _snap(fixture)
    assert snap.fiscal_period_end == period_end
    assert snap.revenue == Decimal(revenue)
    assert snap.prev_revenue == Decimal(prev_revenue)


def test_utility_revenue_from_the_regulated_tag_when_no_other_revenue_tag():
    # DTE (#1102): only `RegulatedAndUnregulatedOperatingRevenue`.
    snap = _snap("dte_regulated_revenue.json")
    assert snap.fiscal_period_end == date(2025, 12, 31)
    assert snap.revenue == Decimal("15814000000")
    assert snap.prev_revenue == Decimal("12457000000")
    assert snap.revenue_growth_yoy == pytest.approx(3357 / 12457)
    assert snap.operating_margin == pytest.approx(2374 / 15814)


def test_regulated_tag_that_is_only_a_part_loses_to_any_other_revenue_tag():
    # LNT: the tag holds 140M of 4,362M revenue.
    snap = _snap("lnt_partial_revenue.json")
    assert snap.revenue == Decimal("4362000000")
    assert snap.prev_revenue == Decimal("3981000000")


def test_quarterly_revenue_series_never_reads_the_regulated_tag():
    facts = _load("dte_regulated_revenue.json")

    def quarter(start, end, val):
        return {"units": {"USD": [{"start": start, "end": end, "val": val,
                                   "form": "10-Q", "filed": "2026-08-01"}]}}

    gaap = facts["facts"]["us-gaap"]
    gaap["RegulatedAndUnregulatedOperatingRevenue"]["units"]["USD"] += quarter(
        "2026-01-01", "2026-03-31", 1)["units"]["USD"]
    gaap["Revenues"] = quarter("2026-04-01", "2026-06-30", 2)

    revenue = edgar.parse_quarterly_fundamentals(facts)["revenue"]

    assert [(f.end, f.val) for f in revenue.quarters] == [(date(2026, 6, 30), Decimal("2"))]
    assert revenue.fiscal_years == []


def test_ticker_with_dot_maps_to_the_sec_dash_form(monkeypatch):
    monkeypatch.setattr(edgar, "_load_cik_map", lambda: {"BRK-B": "0001067983"})
    assert edgar.ticker_to_cik("BRK.B") == "0001067983"
    assert edgar.ticker_to_cik("brk.b") == "0001067983"
    assert edgar.ticker_to_cik("BF.B") is None


def test_exact_ticker_match_wins_over_the_dash_form(monkeypatch):
    monkeypatch.setattr(edgar, "_load_cik_map",
                        lambda: {"AB.C": "0000000001", "AB-C": "0000000002"})
    assert edgar.ticker_to_cik("AB.C") == "0000000001"


# ── gross profit, operating income and equity from the other tags ──────────


def test_gross_profit_is_revenue_minus_cost_when_no_gross_profit_line():
    # ZTS: no `GrossProfit`; 9,467M revenue - 2,666M cost of goods and services sold.
    snap = _snap("zts_cost_of_sales.json")
    assert snap.fiscal_period_end == date(2025, 12, 31)
    assert snap.gross_profit == Decimal("6801000000")
    assert snap.gross_margin == pytest.approx(6801 / 9467)
    assert snap.operating_income is None     # ZTS reports neither input


def test_operating_income_is_revenue_minus_costs_and_expenses():
    # BMY: no `OperatingIncomeLoss`; 48,194M revenue - 38,866M costs and expenses.
    snap = _snap("bmy_costs_and_expenses.json")
    assert snap.fiscal_period_end == date(2025, 12, 31)
    assert snap.operating_income == Decimal("9328000000")
    assert snap.operating_margin == pytest.approx(9328 / 48194)
    assert snap.gross_profit == Decimal("34258000000")     # 48,194M - 13,936M


def test_equity_from_the_noncontrolling_interest_tag_and_cost_tag_order():
    # CAT: only the incl.-noncontrolling-interest equity tag. `CostOfRevenue` (44,752M)
    # comes before `CostOfGoodsAndServicesSold` (a 49M side line).
    snap = _snap("cat_nci_equity.json")
    assert snap.stockholders_eq == Decimal("21318000000")
    assert snap.debt_to_equity is None       # the fixture carries no debt tag
    assert snap.gross_profit == Decimal("22837000000")     # 67,589M - 44,752M
    assert snap.operating_income == Decimal("11151000000")  # the reported line, as filed


def test_bank_still_has_no_gross_profit_operating_income_or_current_assets():
    snap = _snap("jpm_bank.json")
    assert snap.revenue == Decimal("182447000000")
    assert snap.stockholders_eq == Decimal("362438000000")
    assert snap.gross_profit is None
    assert snap.operating_income is None
    assert snap.current_assets is None
    assert snap.gross_margin is None
    assert snap.operating_margin is None
    assert snap.current_ratio is None


def _facts(**tags: list[tuple[str, int]]) -> dict:
    """Hand-made CompanyFacts: tag -> [(fiscal year end, value)], 10-K FY rows."""
    return {"facts": {"us-gaap": {
        tag: {"units": {"USD": [
            {"end": end, "val": val, "form": "10-K", "fp": "FY", "filed": "2026-02-01"}
            for end, val in rows
        ]}}
        for tag, rows in tags.items()
    }}}


FY25, FY24 = "2025-12-31", "2024-12-31"


def test_a_cost_at_another_year_end_gives_no_gross_profit():
    snap = _build_snapshot("TEST", "1", _facts(
        Revenues=[(FY25, 1000)], CostOfRevenue=[(FY24, 400)]))
    assert snap.gross_profit is None
    assert snap.gross_margin is None


def test_operating_expenses_alone_gives_no_operating_income():
    snap = _build_snapshot("TEST", "1", _facts(
        Revenues=[(FY25, 1000)], OperatingExpenses=[(FY25, 300)]))
    assert snap.operating_income is None


def test_reported_gross_profit_and_operating_income_win_over_the_computation():
    snap = _build_snapshot("TEST", "1", _facts(
        Revenues=[(FY25, 1000)],
        GrossProfit=[(FY25, 550)], CostOfRevenue=[(FY25, 400)],
        OperatingIncomeLoss=[(FY25, 120)], CostsAndExpenses=[(FY25, 800)]))
    assert snap.gross_profit == Decimal("550")
    assert snap.operating_income == Decimal("120")


def test_a_filer_with_only_noncontrolling_interest_equity_still_anchors():
    snap = _build_snapshot("TEST", "1", _facts(
        StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest=[(FY25, 700)]))
    assert snap.fiscal_period_end == date(2025, 12, 31)
    assert snap.stockholders_eq == Decimal("700")


# ── total debt: two long-term tag families, plus proven short-term debt ────


@pytest.mark.parametrize("fixture, period_end, total_debt", [
    # APD FY2026: no non-current part; lease aggregate 17,701.8M (its current part
    # 921.7M sits inside it). No `DebtCurrent`, so borrowings 77M are not proven
    # outside it and are not added.
    ("apd_lease_aggregate.json", date(2026, 9, 30), "17701800000"),
    # XOM FY2025: lease non-current 34,241M + lease current 6,234M (not the plain
    # current 6,200M), plus commercial paper 3,059M: 6,234M + 3,059M is `DebtCurrent`.
    ("xom_mixed_families.json", date(2025, 12, 31), "43534000000"),
    # CMI FY2025: lease non-current 6,792M + the plain current 94M (borrowed).
    ("cmi_borrowed_current.json", date(2025, 12, 31), "6886000000"),
    # CVX FY2025: lease aggregate 39,781M (non-current only; plain current 2,345M is
    # not added), plus short-term borrowings 977M.
    ("cvx_lease_aggregate.json", date(2025, 12, 31), "40758000000"),
    # TMO FY2025: plain aggregate 39,172M beats lease non-current 35,852M.
    ("tmo_plain_aggregate.json", date(2025, 12, 31), "39172000000"),
    # MAR FY2025: lease 14,995M + 1,209M beats the plain aggregate 23M.
    ("mar_lease_sum.json", date(2025, 12, 31), "16204000000"),
])
def test_total_debt_from_real_filing_shapes(fixture, period_end, total_debt):
    snap = _snap(fixture)
    assert snap.fiscal_period_end == period_end
    assert snap.total_debt == Decimal(total_debt)


@pytest.mark.parametrize("fixture, period_end, total_debt", [
    # borrowings are the current maturities already counted: nothing added
    ("dvn_st_debt.json", date(2025, 12, 31), "8389000000"),
    ("ice_st_debt.json", date(2024, 12, 31), "20368000000"),
    # paper already inside long-term debt
    ("leg_st_debt.json", date(2024, 12, 31), "1864100000"),
    ("bc_st_debt.json", date(2025, 12, 31), "2120800000"),
    # noncurrent only: borrowings 4,406M, below `DebtCurrent` 12,656M
    ("cvx_st_debt.json", date(2024, 12, 31), "24541000000"),
    # noncurrent only, no borrowings tag: `DebtCurrent` 946.229M
    ("acn_st_debt.json", date(2024, 8, 31), "1024857000"),
    # `DebtCurrent` 4,797M = current maturities 605M + paper 4,192M
    ("emr_st_debt.json", date(2025, 9, 30), "13116000000"),
    # noncurrent only (current 0): borrowings 468.282M
    ("dov_st_debt_2023.json", date(2023, 12, 31), "3460041000"),
    # borrowings are the current maturities already counted
    ("dov_st_debt_2025.json", date(2025, 12, 31), "3327972000"),
    # `DebtCurrent` 2,261M = current maturities 1,977M + bank loans 284M
    ("bmy_st_debt.json", date(2025, 12, 31), "45111000000"),
    # current maturities and notes in one line: nothing added
    ("ph_st_debt.json", date(2025, 6, 30), "9285000000"),
    # 169,045M already holds bank loans 10,100M, so paper 6,586M is all that fits
    ("att_st_debt.json", date(2021, 12, 31), "175631000000"),
])
def test_total_debt_with_short_term_debt_from_real_filings(fixture, period_end, total_debt):
    snap = _snap(fixture)
    assert snap.fiscal_period_end == period_end
    assert snap.total_debt == Decimal(total_debt)


NONCURRENT, CURRENT, AGGREGATE = (
    "LongTermDebtNoncurrent", "LongTermDebtCurrent", "LongTermDebt")
LEASE_NONCURRENT, LEASE_CURRENT, LEASE_AGGREGATE = (
    "LongTermDebtAndCapitalLeaseObligations",
    "LongTermDebtAndCapitalLeaseObligationsCurrent",
    "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities")
SHORT = "ShortTermBorrowings"
PAPER, DEBT_CURRENT, BANK = (
    "CommercialPaper", "DebtCurrent", "ShortTermBankLoansAndNotesPayable")
COMBINED = "DebtLongtermAndShorttermCombinedAmount"


def _debt(**values: int) -> Decimal | None:
    """Total debt of a filer whose tags all carry one value at the FY2025 end."""
    facts = _facts(Revenues=[(FY25, 1000)], **{t: [(FY25, v)] for t, v in values.items()})
    return _build_snapshot("TEST", "1", facts).total_debt


@pytest.mark.parametrize("tags, total_debt", [
    # current maturities counted: `DebtCurrent` 190 = 100 + borrowings 50 + paper 40
    ({NONCURRENT: 700, CURRENT: 100, SHORT: 50, PAPER: 40, DEBT_CURRENT: 190}, 890),
    # no current maturities found inside an aggregate alone: nothing is proven
    ({LEASE_AGGREGATE: 900, SHORT: 50, PAPER: 40, DEBT_CURRENT: 190}, 900),
    # no `DebtCurrent` beside counted current maturities: nothing is proven
    ({NONCURRENT: 700, CURRENT: 100, SHORT: 50, PAPER: 40}, 800),
    # each other short-term reading that can explain `DebtCurrent`
    ({NONCURRENT: 700, CURRENT: 100, SHORT: 50, PAPER: 40, DEBT_CURRENT: 140}, 840),
    ({NONCURRENT: 700, CURRENT: 100, SHORT: 50, PAPER: 40, DEBT_CURRENT: 150}, 850),
    ({NONCURRENT: 700, CURRENT: 100, BANK: 30, PAPER: 40, DEBT_CURRENT: 170}, 870),
    ({NONCURRENT: 700, CURRENT: 100, BANK: 30, DEBT_CURRENT: 130}, 830),
    # current maturities as the aggregate less the non-current part (200)
    ({AGGREGATE: 900, NONCURRENT: 700, SHORT: 50, DEBT_CURRENT: 250}, 950),
    # current maturities from the current tag beside an aggregate alone
    ({LEASE_AGGREGATE: 900, LEASE_CURRENT: 100, SHORT: 50, DEBT_CURRENT: 150}, 950),
    # tolerance 0.5% of `DebtCurrent` 1000: off by 5 matches, off by 6 does not
    ({NONCURRENT: 700, CURRENT: 100, SHORT: 895, DEBT_CURRENT: 1000}, 1695),
    ({NONCURRENT: 700, CURRENT: 100, SHORT: 894, DEBT_CURRENT: 1000}, 800),
    # tolerance 10% of the amount 10: off by 1 matches, off by 2 does not
    ({NONCURRENT: 700, CURRENT: 9989, SHORT: 10, DEBT_CURRENT: 10000}, 10699),
    ({NONCURRENT: 700, CURRENT: 9988, SHORT: 10, DEBT_CURRENT: 10000}, 10688),
    # cap: the aggregate 850 already holds 50 of the 100 beside `DebtCurrent`
    ({NONCURRENT: 700, CURRENT: 100, AGGREGATE: 850, SHORT: 100, DEBT_CURRENT: 200}, 900),
    # cap down to nothing
    ({NONCURRENT: 700, CURRENT: 100, AGGREGATE: 950, SHORT: 100, DEBT_CURRENT: 200}, 950),
    # no current maturities: borrowings, else `DebtCurrent`, else nothing
    ({NONCURRENT: 700, SHORT: 50}, 750),
    ({LEASE_NONCURRENT: 700, DEBT_CURRENT: 60}, 760),
    ({NONCURRENT: 700, CURRENT: 0, SHORT: 50}, 750),
    ({NONCURRENT: 700, SHORT: 50, DEBT_CURRENT: 80}, 750),
    ({NONCURRENT: 700, SHORT: 50, DEBT_CURRENT: 30}, 730),
    ({NONCURRENT: 700, PAPER: 40}, 700),
    ({NONCURRENT: 700, BANK: 30}, 700),
    # a negative value adds nothing
    ({NONCURRENT: 700, SHORT: -50}, 700),
    ({NONCURRENT: 700, DEBT_CURRENT: -60}, 700),
    ({NONCURRENT: 700, SHORT: 50, DEBT_CURRENT: -60}, 700),
    # a non-current tag equal to another pair's sum (within 0.5%) holds maturities
    ({NONCURRENT: 700, AGGREGATE: 700, LEASE_NONCURRENT: 580, LEASE_CURRENT: 120,
      SHORT: 50}, 700),
    ({NONCURRENT: 1000, AGGREGATE: 1000, LEASE_NONCURRENT: 875, LEASE_CURRENT: 120,
      SHORT: 50}, 1000),
    ({NONCURRENT: 1000, AGGREGATE: 1000, LEASE_NONCURRENT: 874, LEASE_CURRENT: 120,
      SHORT: 50}, 1050),
    # one short-term line alone is never total debt; the combined tag is the fallback
    ({SHORT: 50}, None),
    ({"CommercialPaper": 40}, None),
    ({"DebtCurrent": 190}, None),
    ({SHORT: 50, COMBINED: 1200}, 1200),
    # a long-term part wins over the combined tag
    ({LEASE_NONCURRENT: 700, COMBINED: 1200}, 700),
    # one part alone plus the aggregate of its family
    ({LEASE_NONCURRENT: 700, LEASE_AGGREGATE: 850}, 850),
    ({LEASE_CURRENT: 100, LEASE_AGGREGATE: 850}, 850),
    # a current part alone never qualifies, in either family or both
    ({CURRENT: 100, SHORT: 50}, None),
    ({LEASE_CURRENT: 100, SHORT: 50}, None),
    ({CURRENT: 100, LEASE_CURRENT: 120, SHORT: 50}, None),
    ({CURRENT: 100, SHORT: 50, COMBINED: 1200}, 1200),
    ({LEASE_CURRENT: 100, SHORT: 50, COMBINED: 1200}, 1200),
    # both current parts are never summed: each family takes its own
    ({NONCURRENT: 600, CURRENT: 100, LEASE_NONCURRENT: 700, LEASE_CURRENT: 120}, 820),
    ({LEASE_NONCURRENT: 700, LEASE_CURRENT: 120, CURRENT: 100}, 820),
    # a plain non-current part with no current part borrows the lease one
    ({NONCURRENT: 700, LEASE_CURRENT: 120}, 820),
    # a family with an aggregate never borrows
    ({AGGREGATE: 900, LEASE_CURRENT: 120}, 900),
    # operating leases are not debt
    ({"OperatingLeaseLiabilityNoncurrent": 500, "OperatingLeaseLiability": 600}, None),
    # current maturities unknown: nothing is added
    ({AGGREGATE: 900, SHORT: 100, DEBT_CURRENT: 100}, 900),
    # the cap uses the largest non-current tag
    ({NONCURRENT: 700, LEASE_NONCURRENT: 720, LEASE_CURRENT: 130, PAPER: 50,
      DEBT_CURRENT: 180}, 900),
    # current maturities: the plain family is tried before the lease family
    ({NONCURRENT: 700, CURRENT: 100, LEASE_NONCURRENT: 720, LEASE_CURRENT: 105,
      PAPER: 50, DEBT_CURRENT: 150}, 870),
])
def test_total_debt_rule(tags, total_debt):
    assert _debt(**tags) == (None if total_debt is None else Decimal(total_debt))


@pytest.mark.parametrize("tag", [
    NONCURRENT, AGGREGATE, LEASE_NONCURRENT, LEASE_AGGREGATE, COMBINED])
def test_debt_at_another_year_end_is_ignored(tag):
    facts = _facts(Revenues=[(FY25, 1000)], **{tag: [(FY24, 700)]})
    assert _build_snapshot("TEST", "1", facts).total_debt is None


@pytest.mark.parametrize("tag", [SHORT, DEBT_CURRENT])
def test_short_term_debt_at_another_year_end_is_not_added(tag):
    facts = _facts(Revenues=[(FY25, 1000)], **{
        NONCURRENT: [(FY25, 700)], tag: [(FY24, 50)]})
    assert _build_snapshot("TEST", "1", facts).total_debt == Decimal("700")


def test_a_current_part_at_another_year_end_is_not_added():
    facts = _facts(Revenues=[(FY25, 1000)], **{
        LEASE_NONCURRENT: [(FY25, 700)], LEASE_CURRENT: [(FY24, 120)]})
    assert _build_snapshot("TEST", "1", facts).total_debt == Decimal("700")


@pytest.mark.parametrize("tag", [NONCURRENT, LEASE_NONCURRENT, LEASE_AGGREGATE, COMBINED])
def test_compute_total_debt_without_an_end_finds_the_newest_end_of_any_read_tag(tag):
    facts = _facts(**{tag: [(FY24, 500), (FY25, 700)]})
    assert edgar._compute_total_debt(facts) == Decimal("700")


# ── industry code, not-applicable flags, predecessor CIK ───────────────────

BOTH = frozenset({"gross_margin", "current_ratio"})
GROSS = frozenset({"gross_margin"})
NONE: frozenset = frozenset()

XOM_NEW, XOM_OLD = "0002115436", "0000034088"
SYY_NEW, SYY_OLD = "0002134688", "0000096021"


@pytest.mark.parametrize("sic, flags", [
    (6021, BOTH), (5999, NONE), (6000, BOTH), (6499, BOTH), (6500, BOTH), (6599, BOTH),
    (6600, NONE), (6798, BOTH), (4899, NONE), (4900, GROSS), (4911, GROSS), (4949, GROSS),
    (4950, NONE), (4991, GROSS), (7374, NONE), (None, NONE),
])
def test_not_applicable_metrics_by_industry_code(sic, flags):
    assert edgar.not_applicable_for_sic(sic) == flags


@pytest.fixture
def sec(monkeypatch):
    """Fake SEC behind the ticker map and both fetches: {cik: record}, missing = failed fetch."""
    facts: dict[str, dict] = {}
    submissions: dict[str, dict] = {}
    tickers: dict[str, str] = {}
    monkeypatch.setattr(edgar, "_load_cik_map", lambda: tickers)
    monkeypatch.setattr(edgar, "fetch_company_facts", lambda cik, timeout=30: facts.get(cik))
    monkeypatch.setattr(edgar, "fetch_company_submissions",
                        lambda cik, timeout=30: submissions.get(cik))
    return tickers, facts, submissions


def test_snapshot_of_a_bank_is_flagged_by_its_industry_code(sec):
    tickers, facts, submissions = sec
    tickers["JPM"] = "0000019617"
    facts["0000019617"] = _load("jpm_bank.json")
    submissions["0000019617"] = _load("submissions_jpm.json")
    snap = edgar.get_snapshot("JPM")
    assert snap.sic == 6021
    assert snap.not_applicable == BOTH


def test_a_utility_is_flagged_but_keeps_its_computed_gross_margin(sec):
    tickers, facts, submissions = sec
    tickers["NEE"] = "0000753308"
    facts["0000753308"] = _facts(Revenues=[(FY25, 100)], GrossProfit=[(FY25, 40)])
    submissions["0000753308"] = _load("submissions_nee.json")
    snap = edgar.get_snapshot("NEE")
    assert snap.sic == 4911
    assert snap.not_applicable == GROSS
    assert snap.gross_margin == pytest.approx(0.4)


@pytest.mark.parametrize("record", [
    None, {}, {"sic": ""}, {"sic": "n/a"}, {"sic": None}, {"sic": 6021.5}, {"sic": True},
    ["6021"],
])
def test_an_unusable_industry_record_leaves_the_rest_of_the_snapshot(sec, record):
    tickers, facts, submissions = sec
    tickers["URI"] = "0001067701"
    facts["0001067701"] = _load("uri_revenues.json")
    submissions["0001067701"] = record
    snap = edgar.get_snapshot("URI")
    assert snap.sic is None
    assert snap.not_applicable == NONE
    assert snap.revenue == Decimal("16099000000")
    assert snap.gross_margin == pytest.approx(6144 / 16099)


@pytest.mark.parametrize("status, body, expected", [
    (200, {"sic": "6021"}, {"sic": "6021"}),
    (404, {"sic": "6021"}, None),
    (200, ValueError("not JSON"), None),
])
def test_submissions_fetch(monkeypatch, status, body, expected):
    calls = []

    class Response:
        def raise_for_status(self):
            if status != 200:
                raise edgar.requests.HTTPError(str(status))

        def json(self):
            if isinstance(body, Exception):
                raise body
            return body

    def fake_get(url, headers, timeout):
        calls.append((url, headers, timeout))
        return Response()

    monkeypatch.setattr(edgar.requests, "get", fake_get)
    assert edgar.fetch_company_submissions("0000019617") == expected
    assert calls == [("https://data.sec.gov/submissions/CIK0000019617.json",
                      edgar._SEC_HEADERS, 30)]


@pytest.mark.parametrize("symbol, new, old, new_fixture, old_fixture, sic, revenue", [
    ("XOM", XOM_NEW, XOM_OLD, "xom_new_no_annual.json", "xom_mixed_families.json",
     2911, None),
    ("SYY", SYY_NEW, SYY_OLD, "syy_new_no_annual.json", "syy_goods_net.json",
     5140, "50366919000"),
])
def test_new_holding_company_without_annual_report_reads_the_predecessor(
        sec, symbol, new, old, new_fixture, old_fixture, sic, revenue):
    tickers, facts, submissions = sec
    tickers[symbol] = new
    facts[new] = _load(new_fixture)
    facts[old] = _load(old_fixture)
    submissions[new] = {"sic": "6021"}      # must not be the record read
    submissions[old] = _load(f"submissions_{symbol.lower()}_old.json")
    snap = edgar.get_snapshot(symbol)
    assert snap.symbol == symbol
    assert snap.cik == old
    assert snap.sic == sic
    assert snap.fiscal_period_end == _build_snapshot(symbol, old, facts[old]).fiscal_period_end
    if revenue:
        assert snap.revenue == Decimal(revenue)


def test_predecessor_is_dropped_once_the_new_company_has_an_annual_report(sec):
    tickers, facts, submissions = sec
    tickers["XOM"] = XOM_NEW
    facts[XOM_NEW] = _facts(Revenues=[(FY25, 7)])
    facts[XOM_OLD] = _facts(Revenues=[(FY25, 9)])
    snap = edgar.get_snapshot("XOM")
    assert snap.cik == XOM_NEW
    assert snap.revenue == Decimal("7")


def test_a_failed_fetch_of_the_mapped_company_does_not_fall_back(sec):
    # Unknown is not "no annual report": old figures must not replace the stored row.
    tickers, facts, _ = sec
    tickers["XOM"] = XOM_NEW
    facts[XOM_OLD] = _load("xom_mixed_families.json")
    assert edgar.get_snapshot("XOM") is None


def test_a_symbol_without_an_override_and_without_an_annual_report_is_none(sec):
    tickers, facts, _ = sec
    tickers["NEWCO"] = XOM_NEW
    facts[XOM_NEW] = _load("xom_new_no_annual.json")
    facts[XOM_OLD] = _load("xom_mixed_families.json")
    assert edgar.get_snapshot("NEWCO") is None


@pytest.mark.parametrize("content", [
    None,                                  # missing
    "XOM: [unclosed",                      # not YAML
    "- XOM\n- SYY\n",                      # not a mapping
    "XOM: 34088\n",                        # entry not a mapping
    "XOM: {cik: 34088}\n",                 # a number: leading zeros are only kept quoted
])
def test_an_unusable_override_file_means_no_override_and_one_warning(
        sec, monkeypatch, tmp_path, caplog, content):
    path = tmp_path / "predecessors.yaml"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    monkeypatch.setattr(edgar, "PREDECESSOR_CIKS_PATH", path)
    tickers, facts, _ = sec
    tickers["XOM"] = XOM_NEW
    facts[XOM_NEW] = _load("xom_new_no_annual.json")
    facts[XOM_OLD] = _load("xom_mixed_families.json")
    edgar._load_predecessor_ciks.cache_clear()
    try:
        assert edgar.get_snapshot("XOM") is None
        assert edgar.get_snapshot("XOM") is None
    finally:
        edgar._load_predecessor_ciks.cache_clear()     # later tests read the shipped file
    assert len([r for r in caplog.records if "predecessor" in r.getMessage().lower()]) == 1


def test_snapshot_defaults_to_no_industry_code():
    snap = edgar.FundamentalsSnapshot(
        symbol="X", fiscal_period_end=date(2025, 12, 31), filed_date=None, cik="1")
    assert snap.sic is None
    assert snap.not_applicable == NONE
