"""INCOME-SCANNER-T1 (#919): the Income rules file, its loader and its health check.

Spec #915: thresholds are in 0-100 units, Ripster cloud 2 is 5/12, clouds 3 and 4 are
34/50 and 72/89 (accepted by Kenneth on 2026-12-24), the credit assumption defaults to the bid, and the
existing long-premium rules stay exactly as they were.
"""
from __future__ import annotations

import copy
from pathlib import Path

import pytest
import yaml

from app.services import income_config

MODES = ("monthly_churn", "low_risk_weekly", "set_and_forget", "aggressive_assignment")


@pytest.fixture()
def doc() -> dict:
    return copy.deepcopy(income_config.load_income_rules())


def test_four_modes_with_their_bands(doc):
    assert tuple(doc["put_selection"]["modes"]) == MODES
    m = doc["put_selection"]["modes"]
    assert (m["monthly_churn"]["dte_min"], m["monthly_churn"]["dte_max"]) == (25, 35)
    assert m["monthly_churn"]["min_yield_pct"] == 5
    assert m["monthly_churn"]["min_chance_of_profit_pct"] == 70
    assert (m["low_risk_weekly"]["dte_min"], m["low_risk_weekly"]["dte_max"]) == (7, 15)
    assert m["low_risk_weekly"]["min_chance_of_profit_pct"] == 85
    assert (m["set_and_forget"]["dte_min"], m["set_and_forget"]["dte_max"]) == (60, 90)
    assert m["set_and_forget"]["dte_hard_max"] == 120
    assert (m["aggressive_assignment"]["dte_min"], m["aggressive_assignment"]["dte_max"]) == (7, 14)


def test_shipped_mode_rules_for_the_other_three_modes(doc):
    # T10 (#928): yield basis, breakeven ceiling and the optional ceilings.
    m = doc["put_selection"]["modes"]
    assert [m[k]["yield_basis"] for k in MODES] == ["period", "per_week", "period", "period"]
    assert [m[k]["breakeven_buffer_is_ceiling"] for k in MODES] == [False, False, True, True]
    assert m["set_and_forget"]["max_yield_pct"] == 30
    assert m["set_and_forget"]["max_chance_of_profit_pct"] == 65
    assert m["aggressive_assignment"]["max_chance_of_profit_pct"] == 60
    assert "max_yield_pct" not in m["aggressive_assignment"]


def test_ripster_periods_are_the_accepted_ones(doc):
    r = doc["ripster"]
    assert (r["cloud2"]["fast"], r["cloud2"]["slow"]) == (5, 12)
    assert r["cloud2"]["verified"] is True
    assert (r["cloud3"]["fast"], r["cloud3"]["slow"]) == (34, 50)
    assert (r["cloud4"]["fast"], r["cloud4"]["slow"]) == (72, 89)
    assert r["cloud3"]["verified"] is True and r["cloud4"]["verified"] is True
    assert "cloud1" not in r  # cloud 1 is off


def test_credit_assumption_defaults_to_the_bid(doc):
    assert doc["put_selection"]["credit_fill_pct_between_bid_and_ask"] == 0


def test_put_selection_contracts_and_reused_liquidity_limits(doc):
    from app.scoring.contract_validator import hard_reject_liquidity_limits
    assert doc["put_selection"]["contracts"] == 1
    # Open interest and spread are read from contract_rules.yaml, never copied here.
    assert hard_reject_liquidity_limits() == (200, 0.20)
    assert "min_open_interest" not in str(doc["put_selection"])


def test_thresholds_are_in_0_to_100_units(doc):
    # An IV of 0.5 (a fraction) would silently pass everything: pin the scale.
    assert doc["universe"]["min_iv_pct"] == 50
    assert doc["universe"]["min_market_cap_billion"] == 200
    for v in (doc["universe"]["min_iv_pct"], doc["entry_timing"]["day_drop_min_pct"],
              doc["rsi_tiers"]["wait_at_or_above"]):
        assert v > 1


def test_leveraged_mapping_and_fixed_lists(doc):
    assert doc["leveraged_mapping"]["NVDA"] == "NVDL"
    assert doc["leveraged_mapping"]["QQQ"] == "TQQQ"
    assert set(doc["universe"]["beginner_etfs"]) >= {"QQQ", "IWM", "SMH"}
    assert doc["universe"]["mega_caps"]


def test_macro_events_and_cash_reserve_present(doc):
    assert isinstance(doc["market_safety"]["macro_events"], list)
    assert doc["cash_reserve"]["healthy_max_pct"] == 20
    assert doc["cash_reserve"]["risky_pct"] == 40


def test_labels(doc):
    assert doc["labels"]["unvalidated"] == "Unvalidated"
    assert "nothing is sent anywhere" in doc["labels"]["nothing_sent"].lower()


# -- health check ---------------------------------------------------------------

def test_entry_timing_and_rsi_tiers(doc):
    assert doc["entry_timing"] == {"day_drop_min_pct": 5, "day_drop_max_pct": 10,
                                   "pullback_min_pct": 10, "pullback_max_pct": 20,
                                   "pullback_lookback_sessions": 63}
    assert doc["rsi_tiers"] == {"wait_at_or_above": 70, "otm_put": 60, "atm_put": 50,
                                "buy_shares": 40, "long_call": 30, "period": 14}


def test_shipped_file_has_no_errors():
    report = income_config.health()
    assert report["errors"] == []
    assert report["ok"] is True
    assert report["checked"]


def test_shipped_cloud_periods_raise_no_warning():
    assert not [w for w in income_config.health()["warnings"] if w["path"].startswith("ripster")]


def test_unverified_cloud_periods_are_reported_as_a_warning(doc):
    doc["ripster"]["cloud3"]["verified"] = False
    warned = [w for w in income_config.validate(doc)["warnings"] if w["path"].startswith("ripster")]
    assert [w["path"] for w in warned] == ["ripster.cloud3"]
    assert "34/50" in warned[0]["message"] and "unverified" in warned[0]["message"]


def test_empty_macro_list_is_reported_as_out_of_date(doc):
    doc["market_safety"].update(macro_events=[], macro_events_valid_through=None)
    msgs = " ".join(w["message"] for w in income_config.validate(doc)["warnings"])
    assert "macro" in msgs.lower()


def test_shipped_macro_calendar_is_the_2027_schedule(doc):
    # #1070. A wrong date silently misses an event day, so every date is pinned literally.
    ms = doc["market_safety"]
    by_name: dict[str, list[str]] = {}
    for event in ms["macro_events"]:
        by_name.setdefault(event["name"], []).append(event["date"])
    assert {name: sorted(dates) for name, dates in by_name.items()} == {
        # Second day of each meeting. October 2027 is a strategy meeting with no decision.
        "FOMC": ["2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09", "2027-07-28",
                 "2027-09-15", "2027-11-17"],
        "JOBS": ["2027-01-08", "2027-02-05", "2027-03-05", "2027-04-02", "2027-05-07", "2027-06-04",
                 "2027-07-02", "2027-08-06", "2027-09-03", "2027-10-08", "2027-11-05", "2027-12-03"],
        "CPI": ["2027-01-13", "2027-02-11", "2027-03-10", "2027-04-13", "2027-05-12", "2027-06-10",
                "2027-07-14", "2027-08-11", "2027-09-14", "2027-10-14", "2027-11-10", "2027-12-10"],
    }
    assert ms["macro_events_valid_through"] == "2027-12-31"


@pytest.mark.parametrize("mutate,needle", [
    (lambda d: d["universe"].update(min_iv_pct=0.5), "min_iv_pct"),
    (lambda d: d["universe"].update(min_iv_pct=150), "min_iv_pct"),
    (lambda d: d["put_selection"]["modes"].pop("set_and_forget"), "modes"),
    (lambda d: d["put_selection"]["modes"]["monthly_churn"].update(dte_min=40), "monthly_churn"),
    (lambda d: d["ripster"]["cloud2"].update(fast=12, slow=5), "cloud2"),
    (lambda d: d["put_selection"].update(credit_fill_pct_between_bid_and_ask=-1), "credit_fill"),
    (lambda d: d["leveraged_mapping"].update(NVDA=""), "leveraged_mapping"),
    (lambda d: d.pop("ripster"), "ripster"),
    (lambda d: d["market_safety"].update(macro_events_valid_through="20261220"), "macro_events_valid_through"),
    (lambda d: d["market_safety"].update(macro_events_valid_through="2026-W51-7"), "macro_events_valid_through"),
    (lambda d: d["market_safety"].update(macro_events_valid_through=""), "macro_events_valid_through"),
    (lambda d: d["market_safety"].update(macro_events_valid_through=False), "macro_events_valid_through"),
    (lambda d: d["market_safety"].update(macro_events_valid_through=0), "macro_events_valid_through"),
    (lambda d: d["market_safety"].update(macro_events_valid_through=[]), "macro_events_valid_through"),
    (lambda d: d["market_safety"].update(macro_events=[{"name": "", "date": "2027-01-27"}]), "macro_events"),
    (lambda d: d["market_safety"].update(macro_events=[{"name": "FOMC", "date": "20270127"}]), "macro_events"),
    (lambda d: d["market_safety"].update(macro_events=["FOMC"]), "macro_events"),
    # T8 (#926): entry-timing and RSI keys.
    (lambda d: d["entry_timing"].update(pullback_lookback_sessions=0), "pullback_lookback_sessions"),
    (lambda d: d["entry_timing"].update(pullback_lookback_sessions=1.5), "pullback_lookback_sessions"),
    (lambda d: d["entry_timing"].update(pullback_lookback_sessions=True), "pullback_lookback_sessions"),
    (lambda d: d["entry_timing"].update(pullback_lookback_sessions=651), "pullback_lookback_sessions"),
    (lambda d: d["entry_timing"].pop("pullback_lookback_sessions"), "pullback_lookback_sessions"),
    (lambda d: d["rsi_tiers"].update(period=1), "rsi_tiers.period"),
    (lambda d: d["rsi_tiers"].update(period=14.0), "rsi_tiers.period"),
    (lambda d: d["rsi_tiers"].update(period=False), "rsi_tiers.period"),
    (lambda d: d["rsi_tiers"].update(period=51), "rsi_tiers.period"),
    (lambda d: d["entry_timing"].update(day_drop_min_pct=10), "day_drop_min_pct"),
    (lambda d: d["entry_timing"].update(pullback_min_pct=25), "pullback_min_pct"),
    # T9 (#927): contracts for the card's collateral.
    (lambda d: d["put_selection"].update(contracts=0), "put_selection.contracts"),
    (lambda d: d["put_selection"].update(contracts=1.5), "put_selection.contracts"),
    (lambda d: d["put_selection"].update(contracts=True), "put_selection.contracts"),
    (lambda d: d["put_selection"].update(contracts=101), "put_selection.contracts"),
    (lambda d: d["put_selection"].pop("contracts"), "put_selection.contracts"),
    # T10 (#928): per-mode yield basis, ceilings and the hard maximum.
    (lambda d: d["put_selection"]["modes"]["monthly_churn"].pop("yield_basis"), "yield_basis"),
    (lambda d: d["put_selection"]["modes"]["low_risk_weekly"].update(yield_basis="weekly"), "yield_basis"),
    (lambda d: d["put_selection"]["modes"]["monthly_churn"].pop("breakeven_buffer_is_ceiling"),
     "breakeven_buffer_is_ceiling"),
    (lambda d: d["put_selection"]["modes"]["set_and_forget"].update(breakeven_buffer_is_ceiling="yes"),
     "breakeven_buffer_is_ceiling"),
    (lambda d: d["put_selection"]["modes"]["set_and_forget"].update(max_yield_pct=9), "max_yield_pct"),
    (lambda d: d["put_selection"]["modes"]["set_and_forget"].update(max_yield_pct=101), "max_yield_pct"),
    (lambda d: d["put_selection"]["modes"]["aggressive_assignment"].update(max_chance_of_profit_pct=49),
     "max_chance_of_profit_pct"),
    (lambda d: d["put_selection"]["modes"]["set_and_forget"].update(dte_hard_max=89), "dte_hard_max"),
    (lambda d: d["put_selection"]["modes"]["set_and_forget"].update(dte_hard_max=120.5), "dte_hard_max"),
    (lambda d: d["put_selection"]["modes"]["set_and_forget"].update(dte_hard_max=True), "dte_hard_max"),
])
def test_bad_values_are_errors(doc, mutate, needle):
    mutate(doc)
    errors = income_config.validate(doc)["errors"]
    assert errors, "a bad file must not validate"
    assert any(needle in e["message"] or needle in e["path"] for e in errors)


def test_macro_validation_runs_even_with_unrelated_error(doc):
    doc["universe"]["min_iv_pct"] = 150
    doc["market_safety"]["macro_events_valid_through"] = "20261220"
    errors = income_config.validate(doc)["errors"]
    assert any("min_iv_pct" in e["path"] for e in errors)
    assert any("macro_events_valid_through" in e["path"] for e in errors)


def test_parse_strict_date_accepts_iso_and_yaml_date_only():
    import datetime as dt
    assert income_config.parse_strict_date(None) is None
    assert income_config.parse_strict_date("2027-01-27") == dt.date(2027, 1, 27)
    assert income_config.parse_strict_date(dt.date(2027, 1, 27)) == dt.date(2027, 1, 27)
    for bad in ("", "20261220", "2026-W51-7", False, 0, [], dt.datetime(2027, 1, 27, 0, 0)):
        with pytest.raises(ValueError):
            income_config.parse_strict_date(bad)


def test_unreadable_doc_is_an_error_not_a_crash():
    assert income_config.validate(None)["errors"]
    assert income_config.validate([1, 2])["errors"]


# -- existing rules untouched -----------------------------------------------------

def test_long_premium_rules_are_untouched():
    cfg = Path(income_config.CONFIG_PATH).parent
    contract = yaml.safe_load((cfg / "contract_rules.yaml").read_text())
    assert contract["hard_reject"]["min_dte"] == 21
    assert contract["hard_reject"]["max_dte"] == 90
    assert contract["hard_reject"]["max_iv_abs"] == 70
    assert contract["hard_reject"]["min_open_interest"] == 200
    assert contract["hard_reject"]["max_bid_ask_spread_pct"] == 0.20
    assert "income" not in contract


def test_existing_health_report_does_not_list_the_income_file():
    from app.services import config_health
    assert config_health.FILES == ("scoring_rules.yaml", "risk_rules.yaml", "contract_rules.yaml", "valuation.yaml",
                                   "edgar_predecessor_ciks.yaml")
