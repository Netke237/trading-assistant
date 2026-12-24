"""INCOME-SCANNER-T3 (#921): pure tests for Ripster clouds, weekly bars, and NYSE session close."""
from __future__ import annotations

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest

from app.services import income_config, income_indicators

ET = ZoneInfo("America/New_York")


def _day(d: str, o: float, h: float, lo: float, c: float, v: int = 100) -> dict:
    return {"time": d, "open": o, "high": h, "low": lo, "close": c, "volume": v}


def _series(closes: list[float], start: date = date(2024, 1, 1)) -> list[dict]:
    from datetime import timedelta
    out = []
    cur = start
    for c in closes:
        while cur.weekday() >= 5:
            cur += timedelta(days=1)
        out.append(_day(cur.isoformat(), c, c + 1.0, c - 1.0, c, 1000))
        cur += timedelta(days=1)
    return out


# -- build_weekly_bars ----------------------------------------------------------

def test_build_weekly_bars_empty():
    assert income_indicators.build_weekly_bars([]) == []


def test_build_weekly_bars_aggregates_mon_to_fri_ohlcv():
    rows = [
        _day("2026-12-14", 100, 105, 99, 102, 10),
        _day("2026-12-15", 102, 108, 101, 107, 20),
        _day("2026-12-16", 107, 109, 98, 100, 30),
        _day("2026-12-17", 100, 104, 97, 103, 40),
        _day("2026-12-18", 103, 111, 102, 110, 50),
    ]
    weeks = income_indicators.build_weekly_bars(rows)
    assert weeks == [{"time": "2026-12-18", "open": 100.0, "high": 111.0, "low": 97.0, "close": 110.0, "volume": 150}]


def test_build_weekly_bars_handles_holiday_week_and_iso_year_boundary():
    # 2025-12-29 (Mon) .. 2026-01-02 (Fri) all belong to ISO week (2026, 1); Thu 2026-01-01 holiday.
    rows = [
        _day("2025-12-29", 50, 52, 49, 51, 5),
        _day("2025-12-30", 51, 53, 50, 52, 5),
        _day("2025-12-31", 52, 54, 51, 53, 5),
        _day("2026-01-02", 53, 55, 52, 54, 5),
    ]
    weeks = income_indicators.build_weekly_bars(rows)
    assert len(weeks) == 1
    assert weeks[0] == {"time": "2026-01-02", "open": 50.0, "high": 55.0, "low": 49.0, "close": 54.0, "volume": 20}


def test_build_weekly_bars_sorts_and_deduplicates_last_wins():
    rows = [
        _day("2026-12-18", 103, 111, 102, 110, 50),
        _day("2026-12-14", 100, 105, 99, 102, 10),
        _day("2026-12-18", 104, 112, 101, 111, 60),  # duplicate, last wins
    ]
    weeks = income_indicators.build_weekly_bars(rows)
    assert weeks == [{"time": "2026-12-18", "open": 100.0, "high": 112.0, "low": 99.0, "close": 111.0, "volume": 70}]


@pytest.mark.parametrize("bad_row", [
    "not-a-dict",
    {"time": "20261214", "open": 1, "high": 2, "low": 1, "close": 1},
    {"time": "2026-12-14T00:00", "open": 1, "high": 2, "low": 1, "close": 1},
    {"time": "2026-12-14", "open": float("nan"), "high": 2, "low": 1, "close": 1},
    {"time": "2026-12-14", "open": 1, "high": float("inf"), "low": 1, "close": 1},
    {"time": "2026-12-14", "open": True, "high": 2, "low": 1, "close": 1},
    {"time": "2026-12-14", "open": 1, "high": 2, "low": 1, "close": 1, "volume": -1},
    {"time": "2026-12-14", "open": 1, "high": 2, "low": 1, "close": 1, "volume": True},
])
def test_build_weekly_bars_rejects_corrupt_rows(bad_row):
    with pytest.raises(ValueError):
        income_indicators.build_weekly_bars([bad_row])


# -- expected_completed_week_key & nyse_session_close_time ----------------------

def test_nyse_session_close_time_early_close_half_days():
    assert income_indicators.nyse_session_close_time(date(2026, 11, 27)) == time(13, 0)  # Black Friday
    assert income_indicators.nyse_session_close_time(date(2026, 12, 24)) == time(13, 0)  # Christmas Eve (Thu)
    assert income_indicators.nyse_session_close_time(date(2025, 7, 3)) == time(13, 0)    # Jul 3 before Fri Jul 4
    assert income_indicators.nyse_session_close_time(date(2026, 12, 22)) == time(16, 0)  # regular Tuesday
    assert income_indicators.nyse_session_close_time(date(2026, 12, 31)) == time(16, 0)  # NYE full day


def test_expected_completed_week_key_boundaries():
    # Fri 15:59 ET -> previous week (W50); Fri 16:00 ET -> current week (W51).
    assert income_indicators.expected_completed_week_key(datetime(2026, 12, 18, 15, 59, tzinfo=ET)) == (2026, 50)
    assert income_indicators.expected_completed_week_key(datetime(2026, 12, 18, 16, 0, tzinfo=ET)) == (2026, 51)
    # Black Friday 2026-11-27 closes at 13:00 ET.
    assert income_indicators.expected_completed_week_key(datetime(2026, 11, 27, 12, 59, tzinfo=ET)) == (2026, 47)
    assert income_indicators.expected_completed_week_key(datetime(2026, 11, 27, 13, 0, tzinfo=ET)) == (2026, 48)
    # Weekend -> current week.
    assert income_indicators.expected_completed_week_key(datetime(2026, 12, 20, 15, 0, tzinfo=ET)) == (2026, 51)
    # Mid-week -> previous week.
    assert income_indicators.expected_completed_week_key(datetime(2026, 12, 23, 12, 0, tzinfo=ET)) == (2026, 51)
    # ISO week 53 year boundary: Mon 2027-01-04 is (2027, 1) -> previous is (2026, 53).
    assert income_indicators.expected_completed_week_key(datetime(2027, 1, 4, 10, 0, tzinfo=ET)) == (2026, 53)
    # Holiday Friday weeks (T3-CODE-F1): Christmas 2026 ends Thu 2026-12-24 13:00 ET; NYD 2027 ends Thu 2026-12-31 16:00 ET.
    assert income_indicators.expected_completed_week_key(datetime(2026, 12, 24, 12, 59, tzinfo=ET)) == (2026, 51)
    assert income_indicators.expected_completed_week_key(datetime(2026, 12, 24, 13, 0, tzinfo=ET)) == (2026, 52)
    assert income_indicators.expected_completed_week_key(datetime(2026, 12, 25, 10, 0, tzinfo=ET)) == (2026, 52)
    assert income_indicators.expected_completed_week_key(datetime(2026, 12, 31, 17, 0, tzinfo=ET)) == (2026, 53)
    assert income_indicators.expected_completed_week_key(datetime(2027, 1, 1, 10, 0, tzinfo=ET)) == (2026, 53)
    assert income_indicators.expected_completed_week_key(datetime(2026, 4, 3, 10, 0, tzinfo=ET)) == (2026, 14)  # Good Friday
    assert income_indicators.expected_completed_week_last_trading_day(datetime(2026, 12, 18, 15, 59, tzinfo=ET)) == date(2026, 12, 11)
    assert income_indicators.expected_completed_week_last_trading_day(datetime(2026, 12, 18, 16, 0, tzinfo=ET)) == date(2026, 12, 18)
    assert income_indicators.expected_completed_week_last_trading_day(datetime(2026, 12, 24, 13, 0, tzinfo=ET)) == date(2026, 12, 24)
    assert income_indicators.expected_completed_week_last_trading_day(datetime(2026, 12, 25, 10, 0, tzinfo=ET)) == date(2026, 12, 24)
    assert income_indicators.expected_completed_week_last_trading_day(datetime(2026, 12, 31, 17, 0, tzinfo=ET)) == date(2026, 12, 31)
    assert income_indicators.expected_completed_week_last_trading_day(datetime(2027, 1, 4, 10, 0, tzinfo=ET)) == date(2026, 12, 31)
    assert income_indicators.expected_completed_week_last_trading_day(datetime(2026, 4, 3, 10, 0, tzinfo=ET)) == date(2026, 4, 2)  # Good Friday
    with pytest.raises(ValueError):
        income_indicators.expected_completed_week_key(datetime(2026, 12, 20, 15, 0))
    with pytest.raises(ValueError):
        income_indicators.expected_completed_week_last_trading_day(datetime(2026, 12, 20, 15, 0))


# -- evaluate_ripster_clouds ----------------------------------------------------

def test_ripster_polarity_uptrend_green_downtrend_red_flat_neutral():
    cfg = income_config.load_income_rules()["ripster"]
    up = income_indicators.evaluate_ripster_clouds(_series([100.0 + i for i in range(120)]), cfg, min_green=2)
    assert up["complete"] is True
    assert up["green_count"] == 3
    assert up["passed"] is True
    assert up["unverified_clouds"] == []
    unconfirmed = {**cfg, "cloud4": {**cfg["cloud4"], "verified": False}}
    flagged = income_indicators.evaluate_ripster_clouds(
        _series([100.0 + i for i in range(120)]), unconfirmed, min_green=2)
    assert flagged["unverified_clouds"] == ["cloud4"]
    assert all(up["clouds"][c]["state"] == "green" and up["clouds"][c]["green"] is True for c in ("cloud2", "cloud3", "cloud4"))

    down = income_indicators.evaluate_ripster_clouds(_series([250.0 - i for i in range(120)]), cfg, min_green=2)
    assert down["complete"] is True
    assert down["green_count"] == 0
    assert down["passed"] is False
    assert all(down["clouds"][c]["state"] == "red" and down["clouds"][c]["green"] is False for c in ("cloud2", "cloud3", "cloud4"))

    flat = income_indicators.evaluate_ripster_clouds(_series([100.0] * 120), cfg, min_green=2)
    assert flat["complete"] is True
    assert flat["green_count"] == 0
    assert flat["passed"] is False
    assert all(flat["clouds"][c]["state"] == "neutral" and flat["clouds"][c]["green"] is False for c in ("cloud2", "cloud3", "cloud4"))


def test_ripster_short_series_fails_closed():
    cfg = income_config.load_income_rules()["ripster"]
    # 60 bars covers cloud2 (5/12) and cloud3 (34/50), NOT cloud4 (72/89).
    res = income_indicators.evaluate_ripster_clouds(_series([100.0 + i for i in range(60)]), cfg, min_green=2)
    assert res["clouds"]["cloud2"]["state"] == "green"
    assert res["clouds"]["cloud3"]["state"] == "green"
    assert res["clouds"]["cloud4"]["state"] == "unavailable"
    assert res["clouds"]["cloud4"]["green"] is None
    assert res["available_count"] == 2
    assert res["complete"] is False
    assert res["passed"] is False


def test_ripster_rejects_unsorted_or_duplicate_or_non_finite():
    cfg = income_config.load_income_rules()["ripster"]
    with pytest.raises(ValueError):
        income_indicators.evaluate_ripster_clouds([_day("2026-12-15", 1, 2, 1, 1), _day("2026-12-14", 1, 2, 1, 1)], cfg, min_green=2)
    with pytest.raises(ValueError):
        income_indicators.evaluate_ripster_clouds([_day("2026-12-14", 1, 2, 1, 1), _day("2026-12-14", 1, 2, 1, 1)], cfg, min_green=2)
    with pytest.raises(ValueError):
        income_indicators.evaluate_ripster_clouds([_day("2026-12-14", 1, 2, 1, float("nan"))], cfg, min_green=2)
