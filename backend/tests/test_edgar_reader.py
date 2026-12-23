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
