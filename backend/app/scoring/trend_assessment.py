"""Pure, zero-I/O timeframe specs, NYSE calendar/settlement rules, and immutable
as-of trend input types (P02.2 / #939, Q8 / ADR 0005, Q10, Q12, Q76).

No database, network, filesystem, or router imports live in this module.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime, time as dtime, timedelta
from typing import Literal

from app.services.history_gap_detector import get_nyse_trading_days, is_nyse_trading_day
from app.services.scheduling_tz import MARKET_TZ

FreshnessStatus = Literal["Current", "Delayed", "Stale", "Unavailable"]

_REGULAR_CLOSE = dtime(16, 0)
_EARLY_CLOSE = dtime(13, 0)
DEFAULT_SETTLE_LAG = timedelta(hours=2)


# ── Output datatypes (all frozen, tuple-backed) ──────────────────────────────

@dataclass(frozen=True)
class TimeframeSpec:
    """Primary, pullback, and trigger timeframes for one ADR 0005 holding preset."""

    preset: str
    primary: tuple[str, ...]
    pullback: str
    trigger: str


@dataclass(frozen=True)
class ValidatedBar:
    """Immutable validated OHLCV bar (settled or isolated forming observation)."""

    bar_date: date
    timestamp: int | None
    open: float
    high: float
    low: float
    close: float
    volume: float
    source: str | None = None
    fetched_at: datetime | None = None
    published_at: datetime | None = None
    adj_factor: float | None = None
    split_factor: float | None = None
    div_cash: float | None = None
    is_forming: bool = False


@dataclass(frozen=True)
class SourceDiagnostic:
    """Per-source coverage, freshness, and isolation diagnostic (Q76)."""

    symbol: str
    timeframe: str
    role: str
    freshness: FreshnessStatus
    as_of: datetime
    session_basis: str
    latest_bar_date: date | None
    latest_bar_timestamp: int | None
    expected_latest_date: date | None
    coverage_bars: int
    required_warmup_bars: int
    warmup_complete: bool
    excluded_future: int = 0
    excluded_late_publication: int = 0
    excluded_provisional: int = 0
    excluded_forming: int = 0
    excluded_incomplete_periods: int = 0
    invalid_bar_count: int = 0
    gap_dates: tuple[date, ...] = ()
    adjustment_issues: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()
    sources: tuple[str, ...] = ()
    is_point_in_time: bool = True
    missing_provenance: bool = False
    basis_coherent: bool = True
    cache_safe: bool = False


@dataclass(frozen=True)
class AsOfSeries:
    """Settled OHLCV series isolated from any forming observation."""

    symbol: str
    timeframe: str
    role: str
    bars: tuple[ValidatedBar, ...]
    forming_observation: ValidatedBar | None
    diagnostic: SourceDiagnostic

    @property
    def freshness(self) -> FreshnessStatus:
        return self.diagnostic.freshness

    @property
    def cache_safe(self) -> bool:
        return self.diagnostic.cache_safe


@dataclass(frozen=True)
class BenchmarkSet:
    """Broad market, sector, and self-history reference series (Q12)."""

    market_symbol: str
    market_series: AsOfSeries
    sector_name: str | None
    sector_etf: str | None
    sector_series: AsOfSeries | None
    self_series: AsOfSeries
    market_available: bool
    sector_available: bool
    self_available: bool


@dataclass(frozen=True)
class TrendInputBundle:
    """Complete as-of multi-timeframe input bundle for one symbol and preset."""

    symbol: str
    horizon_preset: str
    as_of: datetime
    spec: TimeframeSpec
    primary_series: tuple[AsOfSeries, ...]
    pullback_series: AsOfSeries
    trigger_series: AsOfSeries
    benchmarks: BenchmarkSet
    cache_safe: bool


# ── Timeframe map & trial warm-up defaults (Q8 / ADR 0005) ───────────────────

TIMEFRAME_SPECS: dict[str, TimeframeSpec] = {
    "Intraday": TimeframeSpec(
        preset="Intraday",
        primary=("1h",),
        pullback="15min",
        trigger="5min",
    ),
    "Swing": TimeframeSpec(
        preset="Swing",
        primary=("daily",),
        pullback="4h",
        trigger="1h",
    ),
    "Position": TimeframeSpec(
        preset="Position",
        primary=("weekly",),
        pullback="daily",
        trigger="4h",
    ),
    "Quarterly": TimeframeSpec(
        preset="Quarterly",
        primary=("weekly",),
        pullback="daily",
        trigger="daily",
    ),
    "SemiAnnual": TimeframeSpec(
        preset="SemiAnnual",
        primary=("weekly", "monthly"),
        pullback="daily",
        trigger="daily",
    ),
    "Annual": TimeframeSpec(
        preset="Annual",
        primary=("monthly", "weekly"),
        pullback="weekly",
        trigger="daily",
    ),
}

# Uncalibrated trial warm-up defaults; callers may override explicitly.
TRIAL_WARMUP_BARS: dict[str, int] = {
    "5min": 60,
    "15min": 60,
    "1h": 60,
    "4h": 60,
    "daily": 200,
    "weekly": 52,
    "monthly": 24,
}


def resolve_timeframe_spec(horizon_preset: str) -> TimeframeSpec:
    """Return the ``TimeframeSpec`` for an ADR 0005 holding preset.

    Raises ``ValueError`` for unknown presets rather than falling back.
    """
    if not isinstance(horizon_preset, str) or horizon_preset not in TIMEFRAME_SPECS:
        raise ValueError(f"Unknown horizon preset: {horizon_preset!r}")
    return TIMEFRAME_SPECS[horizon_preset]


# ── Timezone-awareness guard ─────────────────────────────────────────────────

def _require_aware(dt: datetime, name: str = "as_of") -> datetime:
    """Require a timezone-aware ``datetime``; never guess the host timezone."""
    if not isinstance(dt, datetime):
        raise ValueError(
            f"{name} must be a timezone-aware datetime, got {type(dt).__name__}"
        )
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware, got naive datetime {dt!r}")
    return dt


# ── NYSE early close, session close, settle & period-end helpers ─────────────

def nyse_early_close_dates(year: int) -> frozenset[date]:
    """Return the NYSE 13:00 ET early-close dates occurring in ``year``.

    Only dates that are canonical NYSE trading days are included:
    - July 3 when July 4 falls Tue-Fri (if Sat, July 3 is already a full
      holiday; if Sun, July 5 is observed and July 2 is a full trading day).
    - Friday after Thanksgiving (4th Thursday of November + 1 day).
    - December 24 when it is a trading day (if Dec 25 is Sat, Dec 24 is
      already a full holiday; if Dec 24 is a weekend, market is closed).
    """
    candidates: list[date] = []
    july4 = date(year, 7, 4)
    if 1 <= july4.weekday() <= 4:  # Tue-Fri
        candidates.append(date(year, 7, 3))
    first_thu_nov = 1 + (3 - date(year, 11, 1).weekday()) % 7
    thanksgiving = date(year, 11, first_thu_nov + 21)
    candidates.append(thanksgiving + timedelta(days=1))
    candidates.append(date(year, 12, 24))
    return frozenset(d for d in candidates if is_nyse_trading_day(d))


def session_close_et(d: date) -> datetime | None:
    """Return the NYSE session close as an ``America/New_York`` aware datetime,
    or ``None`` if ``d`` is not a NYSE trading day."""
    if not is_nyse_trading_day(d):
        return None
    close_time = _EARLY_CLOSE if d in nyse_early_close_dates(d.year) else _REGULAR_CLOSE
    return datetime.combine(d, close_time, tzinfo=MARKET_TZ)


def daily_settle_instant(
    d: date,
    settle_lag: timedelta = DEFAULT_SETTLE_LAG,
) -> datetime | None:
    """Return the ET settle instant for daily bar ``d``, or ``None`` if closed.

    Uses ``16:00 ET + settle_lag`` (18:00 ET default) on both regular and
    early-close days to match ``historical_store._SETTLE`` exactly.
    """
    if not is_nyse_trading_day(d):
        return None
    return datetime.combine(d, _REGULAR_CLOSE, tzinfo=MARKET_TZ) + settle_lag


def is_daily_bar_settled(
    d: date,
    as_of: datetime,
    settle_lag: timedelta = DEFAULT_SETTLE_LAG,
) -> bool:
    """Return True iff ``d`` is a NYSE trading day and ``as_of`` >= settle instant."""
    as_of_dt = _require_aware(as_of, "as_of")
    settle = daily_settle_instant(d, settle_lag)
    return settle is not None and as_of_dt >= settle


def last_expected_settled_date(
    as_of: datetime,
    settle_lag: timedelta = DEFAULT_SETTLE_LAG,
) -> date:
    """Return the most recent NYSE trading day settled at or before ``as_of``."""
    as_of_dt = _require_aware(as_of, "as_of")
    d = as_of_dt.astimezone(MARKET_TZ).date()
    while not is_daily_bar_settled(d, as_of_dt, settle_lag):
        d -= timedelta(days=1)
    return d


def first_trading_day_of_week(d: date) -> date:
    """Return the first NYSE trading day in ``d``'s Mon-Fri calendar week."""
    monday = d - timedelta(days=d.weekday())
    friday = monday + timedelta(days=4)
    days = get_nyse_trading_days(monday, friday)
    if not days:
        raise ValueError(f"No NYSE trading days in week of {d.isoformat()}")
    return days[0]


def last_trading_day_of_week(d: date) -> date:
    """Return the last NYSE trading day in ``d``'s Mon-Fri calendar week."""
    monday = d - timedelta(days=d.weekday())
    friday = monday + timedelta(days=4)
    days = get_nyse_trading_days(monday, friday)
    if not days:
        raise ValueError(f"No NYSE trading days in week of {d.isoformat()}")
    return days[-1]


def first_trading_day_of_month(year: int, month: int) -> date:
    """Return the first NYSE trading day in ``(year, month)``."""
    first = date(year, month, 1)
    last = date(year, month, calendar.monthrange(year, month)[1])
    days = get_nyse_trading_days(first, last)
    if not days:
        raise ValueError(f"No NYSE trading days in {year:04d}-{month:02d}")
    return days[0]


def last_trading_day_of_month(year: int, month: int) -> date:
    """Return the last NYSE trading day in ``(year, month)``."""
    first = date(year, month, 1)
    last = date(year, month, calendar.monthrange(year, month)[1])
    days = get_nyse_trading_days(first, last)
    if not days:
        raise ValueError(f"No NYSE trading days in {year:04d}-{month:02d}")
    return days[-1]


def last_completed_period_end(
    timeframe: str,
    as_of: datetime,
    settle_lag: timedelta = DEFAULT_SETTLE_LAG,
) -> date:
    """Return the closing trading day of the latest completed period at ``as_of``."""
    as_of_dt = _require_aware(as_of, "as_of")
    if timeframe == "daily":
        return last_expected_settled_date(as_of_dt, settle_lag)
    anchor = as_of_dt.astimezone(MARKET_TZ).date()
    if timeframe == "weekly":
        while True:
            end_d = last_trading_day_of_week(anchor)
            if is_daily_bar_settled(end_d, as_of_dt, settle_lag):
                return end_d
            anchor -= timedelta(days=7)
    if timeframe == "monthly":
        y, m = anchor.year, anchor.month
        while True:
            end_d = last_trading_day_of_month(y, m)
            if is_daily_bar_settled(end_d, as_of_dt, settle_lag):
                return end_d
            if m == 1:
                y -= 1
                m = 12
            else:
                m -= 1
    raise ValueError(
        f"last_completed_period_end supports 'daily', 'weekly', 'monthly'; got {timeframe!r}"
    )
