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
