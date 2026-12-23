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


# ── total debt: long-term only, two tag families, the larger one ───────────


@pytest.mark.parametrize("fixture, period_end, total_debt", [
    # APD FY2026: no non-current part; lease aggregate 17,701.8M (its current part
    # 921.7M sits inside it; short-term borrowings 77M are not read).
    ("apd_lease_aggregate.json", date(2026, 9, 30), "17701800000"),
    # XOM FY2025: lease non-current 34,241M + lease current 6,234M. Not the plain
    # current 6,200M, not commercial paper 3,059M.
    ("xom_mixed_families.json", date(2025, 12, 31), "40475000000"),
    # CMI FY2025: lease non-current 6,792M + the plain current 94M (borrowed).
    ("cmi_borrowed_current.json", date(2025, 12, 31), "6886000000"),
    # CVX FY2025: lease aggregate 39,781M; plain current 2,345M is not added.
    ("cvx_lease_aggregate.json", date(2025, 12, 31), "39781000000"),
    # TMO FY2025: plain aggregate 39,172M beats lease non-current 35,852M.
    ("tmo_plain_aggregate.json", date(2025, 12, 31), "39172000000"),
    # MAR FY2025: lease 14,995M + 1,209M beats the plain aggregate 23M.
    ("mar_lease_sum.json", date(2025, 12, 31), "16204000000"),
])
def test_total_debt_from_real_filing_shapes(fixture, period_end, total_debt):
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
COMBINED = "DebtLongtermAndShorttermCombinedAmount"


def _debt(**values: int) -> Decimal | None:
    """Total debt of a filer whose tags all carry one value at the FY2025 end."""
    facts = _facts(Revenues=[(FY25, 1000)], **{t: [(FY25, v)] for t, v in values.items()})
    return _build_snapshot("TEST", "1", facts).total_debt


@pytest.mark.parametrize("tags, total_debt", [
    # short-term tags never change a long-term part
    ({NONCURRENT: 700, CURRENT: 100, SHORT: 50, "CommercialPaper": 40,
      "DebtCurrent": 190}, 800),
    ({LEASE_AGGREGATE: 900, SHORT: 50, "CommercialPaper": 40, "DebtCurrent": 190}, 900),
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
])
def test_total_debt_rule(tags, total_debt):
    assert _debt(**tags) == (None if total_debt is None else Decimal(total_debt))


@pytest.mark.parametrize("tag", [
    NONCURRENT, AGGREGATE, LEASE_NONCURRENT, LEASE_AGGREGATE, COMBINED])
def test_debt_at_another_year_end_is_ignored(tag):
    facts = _facts(Revenues=[(FY25, 1000)], **{tag: [(FY24, 700)]})
    assert _build_snapshot("TEST", "1", facts).total_debt is None


def test_a_current_part_at_another_year_end_is_not_added():
    facts = _facts(Revenues=[(FY25, 1000)], **{
        LEASE_NONCURRENT: [(FY25, 700)], LEASE_CURRENT: [(FY24, 120)]})
    assert _build_snapshot("TEST", "1", facts).total_debt == Decimal("700")


@pytest.mark.parametrize("tag", [NONCURRENT, LEASE_NONCURRENT, LEASE_AGGREGATE, COMBINED])
def test_compute_total_debt_without_an_end_finds_the_newest_end_of_any_read_tag(tag):
    facts = _facts(**{tag: [(FY24, 500), (FY25, 700)]})
    assert edgar._compute_total_debt(facts) == Decimal("700")
