"""T1 (#902): pure quarterly parsing of a saved SEC companyfacts response. No network."""
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.data import edgar
from app.data.edgar import parse_quarterly_concept, parse_quarterly_fundamentals

FIX = Path(__file__).parent / "fixtures"


def _load(name: str) -> dict:
    return json.loads((FIX / name).read_text())


@pytest.fixture(scope="module")
def acme() -> dict:
    return _load("edgar_quarterly_acme.json")


def _by_end(rows):
    return {r.end: r for r in rows}


def test_eps_quarters_have_period_and_first_filing_date(acme):
    eps = parse_quarterly_concept(acme, "eps_diluted")
    q = _by_end(eps.quarters)
    r = q[date(2022, 6, 30)]
    assert (r.start, r.end, r.val, r.first_filed) == (
        date(2022, 4, 1), date(2022, 6, 30), Decimal("0.55"), date(2022, 8, 4))


def test_comparative_in_later_filing_does_not_redate_the_quarter(acme):
    eps = parse_quarterly_concept(acme, "eps_diluted")
    q1 = _by_end(eps.quarters)[date(2022, 3, 31)]
    # Q1 2022 is repeated as a comparative in the May-2023 10-Q: earliest filing wins
    assert q1.first_filed == date(2022, 5, 5)
    assert q1.val == Decimal("0.50")
    assert len([r for r in eps.quarters if r.end == date(2022, 3, 31)]) == 1


def test_year_to_date_figures_are_not_quarters(acme):
    eps = parse_quarterly_concept(acme, "eps_diluted")
    for r in eps.quarters:
        assert 80 <= (r.end - r.start).days <= 100
    ends = sorted(r.end for r in eps.quarters)
    assert ends == [date(2022, 3, 31), date(2022, 6, 30), date(2022, 9, 30),
                    date(2023, 3, 31), date(2023, 9, 30)]


def test_two_tags_for_one_period_diluted_wins(acme):
    eps = parse_quarterly_concept(acme, "eps_diluted")
    r = _by_end(eps.quarters)[date(2022, 9, 30)]
    assert r.val == Decimal("0.60") and r.tag == "EarningsPerShareDiluted"
    assert len([x for x in eps.quarters if x.end == date(2022, 9, 30)]) == 1


def test_basic_fills_a_period_diluted_does_not_report(acme):
    eps = parse_quarterly_concept(acme, "eps_diluted")
    r = _by_end(eps.quarters)[date(2023, 9, 30)]
    assert r.val == Decimal("0.82") and r.tag == "EarningsPerShareBasic"


def test_missing_quarter_is_a_gap_never_zero(acme):
    eps = parse_quarterly_concept(acme, "eps_diluted")
    assert date(2023, 6, 30) not in {r.end for r in eps.quarters}
    assert all(r.val != 0 for r in eps.quarters)


def test_fiscal_year_figure_is_reported_not_computed(acme):
    eps = parse_quarterly_concept(acme, "eps_diluted")
    fy = _by_end(eps.fiscal_years)
    assert set(fy) == {date(2022, 12, 31), date(2023, 12, 31)}
    # FY2022 is repeated as a comparative in the FY2023 10-K; first filing wins
    assert fy[date(2022, 12, 31)].first_filed == date(2023, 2, 16)
    assert fy[date(2023, 12, 31)].val == Decimal("3.10")
    # Q4 is NOT computed here (T2)
    assert date(2022, 12, 31) not in {r.end for r in eps.quarters}


def test_revenue_merges_tags_across_years(acme):
    rev = parse_quarterly_concept(acme, "revenue")
    q = _by_end(rev.quarters)
    assert q[date(2022, 3, 31)].tag == "RevenueFromContractWithCustomerExcludingAssessedTax"
    assert q[date(2023, 3, 31)].tag == "Revenues"
    assert q[date(2023, 3, 31)].val == Decimal("1300000000.0")


def test_margin_inputs_are_parsed(acme):
    allf = parse_quarterly_fundamentals(acme)
    assert set(allf) == {"eps", "revenue", "gross_profit", "operating_income"}
    assert _by_end(allf["gross_profit"].quarters)[date(2022, 3, 31)].val == Decimal("400000000.0")
    assert _by_end(allf["operating_income"].fiscal_years)[date(2022, 12, 31)].val == Decimal("700000000.0")


def test_annual_only_filer(acme):
    facts = _load("edgar_annual_only.json")
    eps = parse_quarterly_concept(facts, "eps_diluted")
    assert eps.quarters == [] and eps.annual_only is True
    fy = _by_end(eps.fiscal_years)
    assert fy[date(2021, 12, 31)].first_filed == date(2022, 2, 20)
    assert fy[date(2021, 12, 31)].tag == "EarningsPerShareBasic"
    assert parse_quarterly_concept(acme_ := _load("edgar_quarterly_acme.json"), "eps_diluted").annual_only is False


def test_no_data_for_concept_is_empty_not_error():
    s = parse_quarterly_concept({"facts": {"us-gaap": {}}}, "eps_diluted")
    assert s.quarters == [] and s.fiscal_years == [] and s.annual_only is False


def test_existing_annual_behaviour_unchanged(acme):
    # the annual helper still keeps the LATEST filing (documented, unchanged)
    rows = edgar._extract_concept(acme, "eps_diluted")
    assert rows[0]["end"] == "2023-12-31"
