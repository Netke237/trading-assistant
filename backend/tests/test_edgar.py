import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.data import edgar
from app.data.edgar import _build_snapshot, _extract_concept, _pick_annual_values

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "edgar_aapl.json"
ACME_FIXTURE_PATH = Path(__file__).parent / "fixtures" / "edgar_quarterly_acme.json"


def _load_fixture() -> dict:
    with open(FIXTURE_PATH) as f:
        return json.load(f)


def test_pick_annual_values_returns_sorted_newest_first():
    vals = [
        {"end": "2022-09-24", "filed": "2022-10-28", "val": 394328000000, "form": "10-K", "fp": "FY"},
        {"end": "2023-09-30", "filed": "2023-11-03", "val": 383285000000, "form": "10-K", "fp": "FY"},
        {"end": "2022-09-24", "filed": "2023-01-01", "val": 394328000001, "form": "10-K/A", "fp": "FY"},
    ]
    result = _pick_annual_values(vals)
    assert result[0]["end"] == "2023-09-30"
    assert result[1]["end"] == "2022-09-24"
    # deduplication: latest filed wins for the same end date
    assert result[1]["filed"] == "2023-01-01"


def test_extract_concept_revenue_falls_back():
    # Fixture is the full EDGAR API response; _extract_concept unwraps facts["facts"]["us-gaap"]
    facts = _load_fixture()
    rows = _extract_concept(facts, "revenue")
    assert rows and rows[0]["val"] == 383285000000


def test_build_snapshot_derived_metrics():
    facts = _load_fixture()
    snap = _build_snapshot("AAPL", "0000320193", facts)
    assert snap is not None
    assert snap.symbol == "AAPL"
    assert snap.fiscal_period_end.isoformat() == "2023-09-30"
    # Revenue growth YoY: (383.3B - 394.3B) / 394.3B ~= -2.8%
    assert snap.revenue_growth_yoy is not None
    assert snap.revenue_growth_yoy < 0
    # Gross margin: 169.1B / 383.3B ~= 44%
    assert snap.gross_margin is not None
    assert 0.40 < snap.gross_margin < 0.50
    # FCF: 110.5B - 11.0B = 99.5B
    assert snap.fcf is not None
    assert snap.fcf > Decimal("90000000000")
    # Current ratio: 143.6B / 145.3B ~= 0.99 (AAPL famously < 1)
    assert snap.current_ratio is not None
    assert 0.8 < snap.current_ratio < 1.1


def test_build_snapshot_missing_symbol_returns_none():
    # Empty facts -> None
    snap = _build_snapshot("FAKE", "0000000001", {"facts": {"us-gaap": {}}})
    assert snap is None


def test_ticker_to_cik_returns_none_on_missing(monkeypatch):
    from app.data import edgar
    monkeypatch.setattr(edgar, "_load_cik_map", lambda: {"AAPL": "0000320193"})
    assert edgar.ticker_to_cik("AAPL") == "0000320193"
    assert edgar.ticker_to_cik("UNKN") is None


def test_extract_concept_falls_through_quarterly_and_stale_primary_tags():
    facts = {
        "facts": {
            "us-gaap": {
                "RevenueFromContractWithCustomerExcludingAssessedTax": {
                    "units": {
                        "USD": [
                            {
                                "start": "2023-01-01", "end": "2023-03-31",
                                "val": 100, "form": "10-Q", "fp": "Q1", "filed": "2023-05-01",
                            },
                            {
                                "start": "2021-01-01", "end": "2021-12-31",
                                "val": 900, "form": "10-K", "fp": "FY", "filed": "2022-02-15",
                            },
                        ]
                    }
                },
                "Revenues": {
                    "units": {
                        "USD": [
                            {
                                "start": "2023-01-01", "end": "2023-12-31",
                                "val": 1500, "form": "10-K", "fp": "FY", "filed": "2024-02-15",
                            },
                        ]
                    }
                },
            }
        }
    }
    rows = _extract_concept(facts, "revenue")
    assert rows and rows[0]["end"] == "2023-12-31" and rows[0]["val"] == 1500

    # Quarterly-only primary tag (no FY rows at all) falls through to fallback FY tag.
    q_only = {
        "facts": {
            "us-gaap": {
                "RevenueFromContractWithCustomerExcludingAssessedTax": {
                    "units": {
                        "USD": [
                            {
                                "start": "2023-01-01", "end": "2023-03-31",
                                "val": 100, "form": "10-Q", "fp": "Q1", "filed": "2023-05-01",
                            },
                        ]
                    }
                },
                "Revenues": {
                    "units": {
                        "USD": [
                            {
                                "start": "2023-01-01", "end": "2023-12-31",
                                "val": 1200, "form": "10-K", "fp": "FY", "filed": "2024-02-15",
                            },
                        ]
                    }
                },
            }
        }
    }
    rows_q = _extract_concept(q_only, "revenue")
    assert rows_q and rows_q[0]["val"] == 1200


def test_extract_concept_tie_breaks_by_concept_map_priority():
    facts = {
        "facts": {
            "us-gaap": {
                "RevenueFromContractWithCustomerExcludingAssessedTax": {
                    "units": {
                        "USD": [
                            {
                                "start": "2023-01-01", "end": "2023-12-31",
                                "val": 1111, "form": "10-K", "fp": "FY", "filed": "2024-02-10",
                            },
                        ]
                    }
                },
                "Revenues": {
                    "units": {
                        "USD": [
                            {
                                "start": "2023-01-01", "end": "2023-12-31",
                                "val": 2222, "form": "10-K", "fp": "FY", "filed": "2024-02-20",
                            },
                        ]
                    }
                },
            }
        }
    }
    rows = _extract_concept(facts, "revenue")
    assert rows and rows[0]["val"] == 2222


def test_build_snapshot_acme_fixture_aligns_tags_and_withholds_stale_margins():
    facts = json.loads(ACME_FIXTURE_PATH.read_text(encoding="utf-8"))
    snap = _build_snapshot("ACME", "0001234567", facts)
    assert snap is not None
    assert snap.fiscal_period_end == date(2023, 12, 31)
    assert snap.revenue == Decimal("5800000000.0")
    assert snap.gross_margin is None
    assert snap.operating_margin is None
    assert snap.revenue_growth_yoy is None
    assert snap.eps_diluted == Decimal("3.1")
    assert snap.eps_growth_yoy == pytest.approx((3.1 - 2.3) / 2.3)


def test_build_snapshot_target_end_prevents_stray_instant_tag_hijack():
    # PLAN-T4B-F1 regression: CommonStockSharesOutstanding has a stray post-FY cover date.
    facts = {
        "facts": {
            "us-gaap": {
                "RevenueFromContractWithCustomerExcludingAssessedTax": {
                    "units": {
                        "USD": [
                            {"start": "2023-01-01", "end": "2023-12-31", "val": 1000, "form": "10-K", "fp": "FY", "filed": "2024-02-15"},
                        ]
                    }
                },
                "WeightedAverageNumberOfDilutedSharesOutstanding": {
                    "units": {
                        "shares": [
                            {"start": "2023-01-01", "end": "2023-12-31", "val": 100, "form": "10-K", "fp": "FY", "filed": "2024-02-15"},
                            {"start": "2022-01-01", "end": "2022-12-31", "val": 90, "form": "10-K", "fp": "FY", "filed": "2023-02-15"},
                        ]
                    }
                },
                "CommonStockSharesOutstanding": {
                    "units": {
                        "shares": [
                            {"end": "2024-02-01", "val": 105, "form": "10-K", "fp": "FY", "filed": "2024-02-15"},
                            {"end": "2023-12-31", "val": 104, "form": "10-K", "fp": "FY", "filed": "2024-02-15"},
                        ]
                    }
                },
            }
        }
    }
    snap = _build_snapshot("TEST", "0000000001", facts)
    assert snap is not None
    assert snap.fiscal_period_end == date(2023, 12, 31)
    assert snap.shares_diluted == Decimal("100")
    assert snap.prev_shares_diluted == Decimal("90")
    assert snap.share_growth_yoy == pytest.approx((100 - 90) / 90)

    # When primary stopped reporting before target_end, fall through to CommonStockSharesOutstanding at target_end.
    facts_stopped = {
        "facts": {
            "us-gaap": {
                "RevenueFromContractWithCustomerExcludingAssessedTax": {
                    "units": {
                        "USD": [
                            {"start": "2023-01-01", "end": "2023-12-31", "val": 1000, "form": "10-K", "fp": "FY", "filed": "2024-02-15"},
                        ]
                    }
                },
                "WeightedAverageNumberOfDilutedSharesOutstanding": {
                    "units": {
                        "shares": [
                            {"start": "2022-01-01", "end": "2022-12-31", "val": 90, "form": "10-K", "fp": "FY", "filed": "2023-02-15"},
                        ]
                    }
                },
                "CommonStockSharesOutstanding": {
                    "units": {
                        "shares": [
                            {"end": "2024-02-01", "val": 105, "form": "10-K", "fp": "FY", "filed": "2024-02-15"},
                            {"end": "2023-12-31", "val": 104, "form": "10-K", "fp": "FY", "filed": "2024-02-15"},
                        ]
                    }
                },
            }
        }
    }
    snap_fb = _build_snapshot("TEST", "0000000001", facts_stopped)
    assert snap_fb is not None
    assert snap_fb.shares_diluted == Decimal("104")
    assert snap_fb.prev_shares_diluted is None


def test_pick_annual_values_filters_duration_and_dedupes_by_iso_end():
    vals = [
        # Q4 90-day stub labeled 10-K / FY -> must be dropped
        {"start": "2023-10-01", "end": "2023-12-31", "val": 250, "form": "10-K", "fp": "FY", "filed": "2024-02-15"},
        # Too-long 420-day row -> must be dropped
        {"start": "2022-11-01", "end": "2023-12-26", "val": 999, "form": "10-K", "fp": "FY", "filed": "2024-02-15"},
        # Valid 365-day row (older filing)
        {"start": "2023-01-01", "end": "2023-12-31", "val": 1000, "form": "10-K", "fp": "FY", "filed": "2024-02-15"},
        # Valid 365-day amendment (newer filing) -> wins dedupe
        {"start": "2023-01-01", "end": "2023-12-31", "val": 1005, "form": "10-K/A", "fp": "FY", "filed": "2024-03-01"},
        # Unparseable filed date on another duplicate -> must NOT beat valid filed date
        {"start": "2023-01-01", "end": "2023-12-31", "val": 777, "form": "10-K", "fp": "FY", "filed": "not-a-date"},
        # Instant balance-sheet fact omitting start -> kept
        {"end": "2022-12-31", "val": 500, "form": "10-K", "fp": "FY", "filed": "2023-02-15"},
    ]
    result = _pick_annual_values(vals)
    assert [r["end"] for r in result] == ["2023-12-31", "2022-12-31"]
    assert result[0]["val"] == 1005
    assert result[1]["val"] == 500


def test_build_snapshot_rejects_two_year_yoy_and_cross_period_ratios():
    facts = {
        "facts": {
            "us-gaap": {
                "RevenueFromContractWithCustomerExcludingAssessedTax": {
                    "units": {
                        "USD": [
                            {"start": "2023-01-01", "end": "2023-12-31", "val": 2000, "form": "10-K", "fp": "FY", "filed": "2024-02-15"},
                            # 2-year-old prior (730 days) -> must NOT be used for YoY
                            {"start": "2021-01-01", "end": "2021-12-31", "val": 1000, "form": "10-K", "fp": "FY", "filed": "2022-02-15"},
                        ]
                    }
                },
                "GrossProfit": {
                    "units": {
                        "USD": [
                            {"start": "2022-01-01", "end": "2022-12-31", "val": 800, "form": "10-K", "fp": "FY", "filed": "2023-02-15"},
                        ]
                    }
                },
                "AssetsCurrent": {
                    "units": {
                        "USD": [
                            {"end": "2023-12-31", "val": 500, "form": "10-K", "fp": "FY", "filed": "2024-02-15"},
                        ]
                    }
                },
                "LiabilitiesCurrent": {
                    "units": {
                        "USD": [
                            {"end": "2022-12-31", "val": 250, "form": "10-K", "fp": "FY", "filed": "2023-02-15"},
                        ]
                    }
                },
                "StockholdersEquity": {
                    "units": {
                        "USD": [
                            {"end": "2022-12-31", "val": 1000, "form": "10-K", "fp": "FY", "filed": "2023-02-15"},
                        ]
                    }
                },
                "LongTermDebtNoncurrent": {
                    "units": {
                        "USD": [
                            {"end": "2023-12-31", "val": 300, "form": "10-K", "fp": "FY", "filed": "2024-02-15"},
                        ]
                    }
                },
            }
        }
    }
    snap = _build_snapshot("LAG", "0000000002", facts)
    assert snap is not None
    assert snap.revenue_growth_yoy is None
    assert snap.gross_margin is None
    assert snap.current_ratio is None
    assert snap.debt_to_equity is None


def test_total_debt_at_end_combines_and_compares_at_exact_target_end():
    target = date(2023, 12, 31)
    both = {
        "facts": {
            "us-gaap": {
                "LongTermDebtNoncurrent": {"units": {"USD": [{"end": "2023-12-31", "val": 700, "form": "10-K", "fp": "FY", "filed": "2024-02-15"}]}},
                "LongTermDebtCurrent": {"units": {"USD": [{"end": "2023-12-31", "val": 300, "form": "10-K", "fp": "FY", "filed": "2024-02-15"}]}},
                "LongTermDebt": {"units": {"USD": [{"end": "2023-12-31", "val": 950, "form": "10-K", "fp": "FY", "filed": "2024-02-15"}]}},
            }
        }
    }
    assert edgar._total_debt_at_end(both, target) == Decimal("1000")

    agg_larger = {
        "facts": {
            "us-gaap": {
                "LongTermDebtNoncurrent": {"units": {"USD": [{"end": "2023-12-31", "val": 700, "form": "10-K", "fp": "FY", "filed": "2024-02-15"}]}},
                "LongTermDebt": {"units": {"USD": [{"end": "2023-12-31", "val": 950, "form": "10-K", "fp": "FY", "filed": "2024-02-15"}]}},
            }
        }
    }
    assert edgar._total_debt_at_end(agg_larger, target) == Decimal("950")

    agg_smaller = {
        "facts": {
            "us-gaap": {
                "LongTermDebtNoncurrent": {"units": {"USD": [{"end": "2023-12-31", "val": 700, "form": "10-K", "fp": "FY", "filed": "2024-02-15"}]}},
                "LongTermDebt": {"units": {"USD": [{"end": "2023-12-31", "val": 500, "form": "10-K", "fp": "FY", "filed": "2024-02-15"}]}},
            }
        }
    }
    assert edgar._total_debt_at_end(agg_smaller, target) == Decimal("700")

    wrong_date = {
        "facts": {
            "us-gaap": {
                "LongTermDebtNoncurrent": {"units": {"USD": [{"end": "2022-12-31", "val": 700, "form": "10-K", "fp": "FY", "filed": "2023-02-15"}]}},
                "LongTermDebtCurrent": {"units": {"USD": [{"end": "2023-12-31", "val": 300, "form": "10-K", "fp": "FY", "filed": "2024-02-15"}]}},
            }
        }
    }
    # the non-current part is from another year and a current part alone is not total debt
    assert edgar._total_debt_at_end(wrong_date, target) is None


@pytest.mark.parametrize("bad_val", [float("nan"), float("inf"), float("-inf"), True, False, None, "NaN", "Infinity"])
def test_non_finite_and_bool_values_rejected(bad_val):
    assert edgar._to_decimal(bad_val) is None
    if bad_val is not None:
        rows = _pick_annual_values([
            {"start": "2023-01-01", "end": "2023-12-31", "val": bad_val, "form": "10-K", "fp": "FY", "filed": "2024-02-15"}
        ])
        assert rows == []


def test_safe_div_and_yoy_growth_reject_non_finite():
    assert edgar._safe_div(Decimal("NaN"), Decimal("1")) is None
    assert edgar._safe_div(Decimal("1"), Decimal("Infinity")) is None
    assert edgar._yoy_growth(Decimal("Infinity"), Decimal("1")) is None
    assert edgar._yoy_growth(Decimal("1"), Decimal("NaN")) is None
