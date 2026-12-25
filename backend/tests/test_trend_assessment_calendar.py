"""Unit tests for pure timeframe specs, NYSE calendar/settle rules, frozen
dataclasses, and shared stale-basis re-exports (P02.2 T1 / #1130)."""
from __future__ import annotations

from dataclasses import FrozenInstanceError, fields
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.scoring.trend_assessment import (
    TIMEFRAME_SPECS,
    TRIAL_WARMUP_BARS,
    AsOfSeries,
    BenchmarkSet,
    FreshnessStatus,
    SourceDiagnostic,
    TimeframeSpec,
    TrendInputBundle,
    ValidatedBar,
    _require_aware,
    daily_settle_instant,
    first_trading_day_of_month,
    first_trading_day_of_week,
    is_daily_bar_settled,
    last_completed_period_end,
    last_expected_settled_date,
    last_trading_day_of_month,
    last_trading_day_of_week,
    nyse_early_close_dates,
    resolve_timeframe_spec,
    session_close_et,
)
from app.services import historical_store as hs
from app.services import history_basis as hb

ET = ZoneInfo("America/New_York")


# ── Timeframe specs & trial warm-ups (Q8 / ADR 0005) ─────────────────────────

def test_all_six_adr_0005_presets():
    assert set(TIMEFRAME_SPECS.keys()) == {
        "Intraday",
        "Swing",
        "Position",
        "Quarterly",
        "SemiAnnual",
        "Annual",
    }

    expected = {
        "Intraday": (("1h",), "15min", "5min"),
        "Swing": (("daily",), "4h", "1h"),
        "Position": (("weekly",), "daily", "4h"),
        "Quarterly": (("weekly",), "daily", "daily"),
        "SemiAnnual": (("weekly", "monthly"), "daily", "daily"),
        "Annual": (("monthly", "weekly"), "weekly", "daily"),
    }
    for preset, (primary, pullback, trigger) in expected.items():
        spec = resolve_timeframe_spec(preset)
        assert isinstance(spec, TimeframeSpec)
        assert spec.preset == preset
        assert spec.primary == primary
        assert spec.pullback == pullback
        assert spec.trigger == trigger

    # Dual primary frames and exact ordering
    assert resolve_timeframe_spec("SemiAnnual").primary == ("weekly", "monthly")
    assert resolve_timeframe_spec("Annual").primary == ("monthly", "weekly")

    # Shared bars between roles
    q_spec = resolve_timeframe_spec("Quarterly")
    assert q_spec.pullback == q_spec.trigger == "daily"
    sa_spec = resolve_timeframe_spec("SemiAnnual")
    assert sa_spec.pullback == sa_spec.trigger == "daily"


@pytest.mark.parametrize("bad_preset", ["", "Custom", "swing", "Daily", "Monthly", None])
def test_resolve_timeframe_spec_rejects_unknown_preset(bad_preset):
    with pytest.raises(ValueError):
        resolve_timeframe_spec(bad_preset)  # type: ignore[arg-type]


def test_trial_warmup_bars_matches_plan():
    assert TRIAL_WARMUP_BARS == {
        "5min": 60,
        "15min": 60,
        "1h": 60,
        "4h": 60,
        "daily": 200,
        "weekly": 52,
        "monthly": 24,
    }


# ── NYSE early closes (Rule 7.2) ──────────────────────────────────────────────

def test_nyse_early_close_dates_rule_7_2():
    # 2024: July 4 is Thu -> July 3 early close
    ec_2024 = nyse_early_close_dates(2024)
    assert date(2024, 7, 3) in ec_2024

    # 2026: July 4 is Sat -> July 3 is FULL observed holiday, NOT early close
    ec_2026 = nyse_early_close_dates(2026)
    assert date(2026, 7, 3) not in ec_2026
    assert date(2026, 11, 27) in ec_2026  # Black Friday 2026
    assert date(2026, 12, 24) in ec_2026  # Christmas Eve 2026 (Thu)
    assert ec_2026 == frozenset({date(2026, 11, 27), date(2026, 12, 24)})

    # 2027: July 4 is Sun -> July 5 observed holiday, July 2 full day, July 3 Sat
    # Dec 25 is Sat -> Dec 24 FULL observed holiday, NOT early close
    ec_2027 = nyse_early_close_dates(2027)
    assert date(2027, 7, 2) not in ec_2027
    assert date(2027, 7, 3) not in ec_2027
    assert date(2027, 12, 24) not in ec_2027
    assert date(2027, 11, 26) in ec_2027  # Black Friday 2027

    # 2028: Dec 24 is Sunday (weekend), NOT early close
    ec_2028 = nyse_early_close_dates(2028)
    assert date(2028, 12, 24) not in ec_2028


# ── Session close & settle instants ───────────────────────────────────────────

def test_session_close_and_settle_regular_early_holiday_weekend():
    # Regular trading day: 16:00 ET close, 18:00 ET settle
    reg = date(2026, 3, 10)
    assert session_close_et(reg) == datetime(2026, 3, 10, 16, 0, tzinfo=ET)
    assert daily_settle_instant(reg) == datetime(2026, 3, 10, 18, 0, tzinfo=ET)

    # Early close days: 13:00 ET close, 18:00 ET settle (matches historical_store._SETTLE)
    for half_day in (date(2024, 7, 3), date(2026, 11, 27), date(2026, 12, 24)):
        assert session_close_et(half_day) == datetime(
            half_day.year, half_day.month, half_day.day, 13, 0, tzinfo=ET
        )
        assert daily_settle_instant(half_day) == datetime(
            half_day.year, half_day.month, half_day.day, 18, 0, tzinfo=ET
        )

    # Closed days: weekends, standard holidays, special closures
    closed_days = (
        date(2026, 3, 7),   # Saturday
        date(2026, 3, 8),   # Sunday
        date(2026, 7, 3),   # July 4 Sat -> July 3 full holiday
        date(2027, 7, 5),   # July 4 Sun -> July 5 observed holiday
        date(2027, 12, 24), # Dec 25 Sat -> Dec 24 full holiday
        date(2026, 4, 3),   # Good Friday
        date(2026, 6, 19),  # Juneteenth
        date(2025, 1, 9),   # Jimmy Carter National Day of Mourning
    )
    for d in closed_days:
        assert session_close_et(d) is None
        assert daily_settle_instant(d) is None


# ── Settlement boundary & DST transitions ─────────────────────────────────────

def test_is_daily_bar_settled_exact_boundary():
    d = date(2026, 3, 10)
    assert is_daily_bar_settled(d, datetime(2026, 3, 10, 17, 59, 59, tzinfo=ET)) is False
    assert is_daily_bar_settled(d, datetime(2026, 3, 10, 18, 0, 0, tzinfo=ET)) is True
    # Non-trading day is never settled
    assert is_daily_bar_settled(date(2025, 1, 9), datetime(2025, 1, 10, 18, 0, tzinfo=ET)) is False
    assert is_daily_bar_settled(date(2026, 7, 3), datetime(2026, 7, 6, 18, 0, tzinfo=ET)) is False


def test_dst_spring_forward_and_fall_back():
    # Spring forward: Sunday 2026-03-08 -> Monday 2026-03-09 is EDT (UTC-4)
    d_spring = date(2026, 3, 9)
    assert session_close_et(d_spring).astimezone(timezone.utc) == datetime(
        2026, 3, 9, 20, 0, tzinfo=timezone.utc
    )
    assert daily_settle_instant(d_spring).astimezone(timezone.utc) == datetime(
        2026, 3, 9, 22, 0, tzinfo=timezone.utc
    )
    assert is_daily_bar_settled(d_spring, datetime(2026, 3, 9, 21, 59, 59, tzinfo=timezone.utc)) is False
    assert is_daily_bar_settled(d_spring, datetime(2026, 3, 9, 22, 0, 0, tzinfo=timezone.utc)) is True

    # Fall back: Sunday 2026-11-01 -> Monday 2026-11-02 is EST (UTC-5)
    d_fall = date(2026, 11, 2)
    assert session_close_et(d_fall).astimezone(timezone.utc) == datetime(
        2026, 11, 2, 21, 0, tzinfo=timezone.utc
    )
    assert daily_settle_instant(d_fall).astimezone(timezone.utc) == datetime(
        2026, 11, 2, 23, 0, tzinfo=timezone.utc
    )
    assert is_daily_bar_settled(d_fall, datetime(2026, 11, 2, 22, 59, 59, tzinfo=timezone.utc)) is False
    assert is_daily_bar_settled(d_fall, datetime(2026, 11, 2, 23, 0, 0, tzinfo=timezone.utc)) is True


# ── last_expected_settled_date ────────────────────────────────────────────────

def test_last_expected_settled_date():
    # Regular weekday before & after 18:00 ET
    assert last_expected_settled_date(datetime(2026, 3, 10, 17, 59, 59, tzinfo=ET)) == date(2026, 3, 9)
    assert last_expected_settled_date(datetime(2026, 3, 10, 18, 0, 0, tzinfo=ET)) == date(2026, 3, 10)

    # Weekend -> preceding Friday
    assert last_expected_settled_date(datetime(2026, 3, 14, 12, 0, tzinfo=ET)) == date(2026, 3, 13)
    assert last_expected_settled_date(datetime(2026, 3, 15, 22, 0, tzinfo=ET)) == date(2026, 3, 13)

    # Holiday (Good Friday 2026-04-03) -> Thursday 2026-04-02
    assert last_expected_settled_date(datetime(2026, 4, 3, 20, 0, tzinfo=ET)) == date(2026, 4, 2)

    # Special closure (Jimmy Carter Jan 9, 2025) -> Wed Jan 8, 2025
    assert last_expected_settled_date(datetime(2025, 1, 9, 20, 0, tzinfo=ET)) == date(2025, 1, 8)

    # July 3 2026 full holiday -> Thu July 2 2026
    assert last_expected_settled_date(datetime(2026, 7, 3, 20, 0, tzinfo=ET)) == date(2026, 7, 2)


# ── Weekly and monthly trading-day boundaries ─────────────────────────────────

def test_week_and_month_trading_day_boundaries():
    # Good Friday week 2026 (Mon Mar 30 .. Fri Apr 3 Good Friday)
    assert first_trading_day_of_week(date(2026, 4, 1)) == date(2026, 3, 30)
    assert last_trading_day_of_week(date(2026, 3, 30)) == date(2026, 4, 2)
    assert last_trading_day_of_week(date(2026, 4, 3)) == date(2026, 4, 2)

    # Memorial Day week 2026 (Mon May 25 holiday)
    assert first_trading_day_of_week(date(2026, 5, 27)) == date(2026, 5, 26)
    assert last_trading_day_of_week(date(2026, 5, 27)) == date(2026, 5, 29)

    # Month boundaries with weekend / holiday endpoints
    # May 2026: May 31 is Sunday, May 30 is Saturday -> Fri May 29
    assert first_trading_day_of_month(2026, 5) == date(2026, 5, 1)
    assert last_trading_day_of_month(2026, 5) == date(2026, 5, 29)

    # January 2026: Jan 1 is Thursday holiday -> Fri Jan 2
    assert first_trading_day_of_month(2026, 1) == date(2026, 1, 2)
    # January 2026: Jan 31 is Saturday -> Fri Jan 30
    assert last_trading_day_of_month(2026, 1) == date(2026, 1, 30)

    # November 2026: Nov 1 is Sunday -> Mon Nov 2; Nov 30 is Monday
    assert first_trading_day_of_month(2026, 11) == date(2026, 11, 2)
    assert last_trading_day_of_month(2026, 11) == date(2026, 11, 30)


def test_last_completed_period_end_daily_weekly_monthly():
    # Daily
    assert last_completed_period_end("daily", datetime(2026, 3, 10, 17, 59, 59, tzinfo=ET)) == date(2026, 3, 9)
    assert last_completed_period_end("daily", datetime(2026, 3, 10, 18, 0, 0, tzinfo=ET)) == date(2026, 3, 10)

    # Weekly across Good Friday (final trading day of week is Thu Apr 2 2026)
    assert last_completed_period_end("weekly", datetime(2026, 4, 2, 17, 59, 59, tzinfo=ET)) == date(2026, 3, 27)
    assert last_completed_period_end("weekly", datetime(2026, 4, 2, 18, 0, 0, tzinfo=ET)) == date(2026, 4, 2)
    assert last_completed_period_end("weekly", datetime(2026, 4, 3, 12, 0, tzinfo=ET)) == date(2026, 4, 2)

    # Monthly across May 2026 month-end weekend (final trading day is Fri May 29)
    assert last_completed_period_end("monthly", datetime(2026, 5, 29, 17, 59, 59, tzinfo=ET)) == date(2026, 4, 30)
    assert last_completed_period_end("monthly", datetime(2026, 5, 29, 18, 0, 0, tzinfo=ET)) == date(2026, 5, 29)
    assert last_completed_period_end("monthly", datetime(2026, 5, 31, 20, 0, tzinfo=ET)) == date(2026, 5, 29)

    with pytest.raises(ValueError):
        last_completed_period_end("1h", datetime(2026, 5, 29, 18, 0, tzinfo=ET))


# ── Timezone-awareness guard ──────────────────────────────────────────────────

@pytest.mark.parametrize("bad_dt", [
    datetime(2026, 3, 10, 18, 0),  # naive datetime
    "2026-03-10T18:00:00Z",
    date(2026, 3, 10),
    None,
    1773180000,
])
def test_require_aware_rejects_naive_and_non_datetime(bad_dt):
    with pytest.raises(ValueError):
        _require_aware(bad_dt, "as_of")  # type: ignore[arg-type]


def test_calendar_functions_reject_naive_as_of():
    naive = datetime(2026, 3, 10, 18, 0)
    with pytest.raises(ValueError):
        is_daily_bar_settled(date(2026, 3, 10), naive)
    with pytest.raises(ValueError):
        last_expected_settled_date(naive)
    with pytest.raises(ValueError):
        last_completed_period_end("daily", naive)
    with pytest.raises(ValueError):
        last_completed_period_end("weekly", naive)
    with pytest.raises(ValueError):
        last_completed_period_end("monthly", naive)


# ── Frozen dataclasses & required fields ──────────────────────────────────────

def test_frozen_dataclasses_and_source_diagnostic_fields():
    as_of = datetime(2026, 3, 10, 18, 0, tzinfo=ET)
    spec = resolve_timeframe_spec("Swing")
    with pytest.raises(FrozenInstanceError):
        spec.pullback = "15min"  # type: ignore[misc]

    bar = ValidatedBar(
        bar_date=date(2026, 3, 10),
        timestamp=None,
        open=100.0,
        high=102.0,
        low=99.0,
        close=101.0,
        volume=1_000_000,
        source="alpaca",
        fetched_at=as_of,
    )
    with pytest.raises(FrozenInstanceError):
        bar.close = 105.0  # type: ignore[misc]

    diag_field_names = {f.name for f in fields(SourceDiagnostic)}
    assert {
        "excluded_incomplete_periods",
        "is_point_in_time",
        "missing_provenance",
        "basis_coherent",
    }.issubset(diag_field_names)

    diag = SourceDiagnostic(
        symbol="AAPL",
        timeframe="daily",
        role="primary",
        freshness="Current",
        as_of=as_of,
        session_basis="NYSE/close-16:00ET/16:00ET+2h-settle",
        latest_bar_date=date(2026, 3, 10),
        latest_bar_timestamp=None,
        expected_latest_date=date(2026, 3, 10),
        coverage_bars=1,
        required_warmup_bars=200,
        warmup_complete=False,
    )
    with pytest.raises(FrozenInstanceError):
        diag.freshness = "Stale"  # type: ignore[misc]

    series = AsOfSeries(
        symbol="AAPL",
        timeframe="daily",
        role="primary",
        bars=(bar,),
        forming_observation=None,
        diagnostic=diag,
    )
    with pytest.raises(FrozenInstanceError):
        series.bars = ()  # type: ignore[misc]

    bset = BenchmarkSet(
        market_symbol="SPY",
        market_series=series,
        sector_name="Technology",
        sector_etf="XLK",
        sector_series=series,
        self_series=series,
        market_available=True,
        sector_available=True,
        self_available=True,
    )
    with pytest.raises(FrozenInstanceError):
        bset.market_available = False  # type: ignore[misc]

    bundle = TrendInputBundle(
        symbol="AAPL",
        horizon_preset="Swing",
        as_of=as_of,
        spec=spec,
        primary_series=(series,),
        pullback_series=series,
        trigger_series=series,
        benchmarks=bset,
        cache_safe=False,
    )
    with pytest.raises(FrozenInstanceError):
        bundle.cache_safe = True  # type: ignore[misc]

    # FreshnessStatus alias exposes the four Q76 literals
    assert "Current" in str(FreshnessStatus)
    assert "Delayed" in str(FreshnessStatus)
    assert "Stale" in str(FreshnessStatus)
    assert "Unavailable" in str(FreshnessStatus)


# ── Re-export parity & stale_reasons rules ────────────────────────────────────

def test_stale_basis_reexport_parity():
    for name in (
        "StaleReport",
        "_JUMP_THRESHOLD",
        "_FACTOR_STEP_TOL",
        "_f",
        "_as_utc",
        "_fetch_date",
        "stale_reasons",
    ):
        assert hasattr(hb, name), f"history_basis missing {name}"
        assert hasattr(hs, name), f"historical_store missing {name}"
        assert getattr(hb, name) is getattr(hs, name), f"re-export mismatch for {name}"


def test_stale_reasons_catches_all_four_rules_identically():
    t0 = datetime(2026, 1, 5, 23, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 1, 10, 23, 0, tzinfo=timezone.utc)

    # 1. jump
    jump_rows = [
        (date(2026, 1, 2), 100.0, 1.0, 1.0, 0.0, "alpaca", t0),
        (date(2026, 1, 5), 50.0, 1.0, 1.0, 0.0, "alpaca", t0),
    ]
    assert hb.stale_reasons(jump_rows) == hs.stale_reasons(jump_rows)
    assert "jump" in hb.stale_reasons(jump_rows).reasons

    # 2. pre_action_fetch
    action_rows = [
        (date(2026, 1, 2), 100.0, 1.0, 1.0, 0.0, "alpaca", t0),
        (date(2026, 1, 8), 100.0, 1.0, 1.0, 0.50, "alpaca", t1),
    ]
    assert hb.stale_reasons(action_rows) == hs.stale_reasons(action_rows)
    assert "pre_action_fetch" in hb.stale_reasons(action_rows).reasons

    # 3. batch_step
    step_rows = [
        (date(2026, 1, 2), 100.0, 1.0, 1.0, 0.0, "alpaca", t0),
        (date(2026, 1, 5), 100.0, 0.99, 1.0, 0.0, "alpaca", t1),
    ]
    assert hb.stale_reasons(step_rows) == hs.stale_reasons(step_rows)
    assert "batch_step" in hb.stale_reasons(step_rows).reasons

    # 4. mixed_basis (mixed source and NULL-vs-factored)
    mixed_source_rows = [
        (date(2026, 1, 2), 100.0, 1.0, 1.0, 0.0, "tiingo", t0),
        (date(2026, 1, 5), 100.0, 1.0, 1.0, 0.0, "alpaca", t0),
    ]
    assert hb.stale_reasons(mixed_source_rows) == hs.stale_reasons(mixed_source_rows)
    assert "mixed_basis" in hb.stale_reasons(mixed_source_rows).reasons

    mixed_null_rows = [
        (date(2026, 1, 2), 100.0, None, 1.0, 0.0, "alpaca", t0),
        (date(2026, 1, 5), 100.0, 1.0, 1.0, 0.0, "alpaca", t0),
    ]
    assert hb.stale_reasons(mixed_null_rows) == hs.stale_reasons(mixed_null_rows)
    assert "mixed_basis" in hb.stale_reasons(mixed_null_rows).reasons
