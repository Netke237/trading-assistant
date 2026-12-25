"""Pure, zero-I/O timeframe specs, NYSE calendar/settlement rules, and immutable
as-of trend input types (P02.2 / #939, Q8 / ADR 0005, Q10, Q12, Q76).

No database, network, filesystem, or router imports live in this module.
"""
from __future__ import annotations

import calendar
import math
import re
from collections import Counter
from dataclasses import dataclass, replace
from datetime import date, datetime, time as dtime, timedelta, timezone
from decimal import Decimal
from typing import Any, Iterable, Literal, Mapping

from app.services.history_basis import _as_utc, stale_reasons
from app.services.history_gap_detector import (
    detect_history_gaps,
    get_nyse_trading_days,
    is_nyse_trading_day,
)
from app.services.scheduling_tz import MARKET_TZ

FreshnessStatus = Literal["Current", "Delayed", "Stale", "Unavailable"]

_REGULAR_CLOSE = dtime(16, 0)
_EARLY_CLOSE = dtime(13, 0)
DEFAULT_SETTLE_LAG = timedelta(hours=2)

# Exact spans matching app.data.market._INTERVAL_COMPLETION_SECONDS without
# importing market.py, keeping this module pure with zero I/O imports.
_INTRADAY_COMPLETION_SECONDS: dict[str, int] = {
    "5min": 300,
    "15min": 900,
    "1h": 3600,
    "4h": 18000,  # 4h + 1h for yfinance :30-aligned 4h buckets
}
_CALENDAR_TIMEFRAMES = frozenset({"daily", "weekly", "monthly"})
_VALID_TIMEFRAMES = frozenset(_CALENDAR_TIMEFRAMES | _INTRADAY_COMPLETION_SECONDS.keys())
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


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


# ── Pure validation, coherence, resampling & cache guards (T2 / #1131) ───────

@dataclass(frozen=True)
class _ParsedCandidate:
    """Internal pre-settlement validated candidate bar paired with its raw dict."""

    canonical_key: date | int
    period_first: date | None
    start_ts: datetime | None
    bar: ValidatedBar
    raw_close: float
    original: dict[str, Any]


def _add_reason(reasons: list[str], reason: str) -> None:
    if reason not in reasons:
        reasons.append(reason)


def _validate_timeframe(timeframe: str) -> str:
    if not isinstance(timeframe, str) or timeframe not in _VALID_TIMEFRAMES:
        raise ValueError(f"Unsupported timeframe: {timeframe!r}")
    return timeframe


def _validate_prices_are_raw(prices_are_raw: bool) -> bool:
    if not isinstance(prices_are_raw, bool):
        raise ValueError(
            f"prices_are_raw must be an explicit bool, got {type(prices_are_raw).__name__}"
        )
    return prices_are_raw


def _validate_feed_lag_seconds(feed_lag_seconds: int) -> int:
    if isinstance(feed_lag_seconds, bool) or not isinstance(feed_lag_seconds, int):
        raise ValueError(
            f"feed_lag_seconds must be a non-negative int, got {feed_lag_seconds!r}"
        )
    if feed_lag_seconds < 0:
        raise ValueError(f"feed_lag_seconds must be >= 0, got {feed_lag_seconds!r}")
    return feed_lag_seconds


def _parse_finite_float(
    val: object,
    *,
    positive: bool = False,
    nonnegative: bool = False,
) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float, Decimal)):
        return None
    try:
        f = float(val)
    except (ValueError, OverflowError):
        return None
    if not math.isfinite(f):
        return None
    if positive and f <= 0.0:
        return None
    if nonnegative and f < 0.0:
        return None
    return f


def _parse_calendar_date(raw_time: object) -> date | None:
    """Strict calendar date parser for daily/weekly/monthly bars.

    Accepts plain ``date`` (rejecting ``datetime``) or exact 10-char ISO
    ``"YYYY-MM-DD"``.
    """
    if isinstance(raw_time, datetime):
        return None
    if isinstance(raw_time, date):
        return raw_time
    if isinstance(raw_time, str) and _ISO_DATE_RE.match(raw_time):
        try:
            return date.fromisoformat(raw_time)
        except ValueError:
            return None
    return None


def _parse_intraday_timestamp(raw_time: object) -> tuple[int, datetime] | None:
    """Strict timestamp parser for intraday bars.

    Accepts unix int seconds (rejecting ``bool``) or timezone-aware ``datetime``.
    """
    if isinstance(raw_time, bool):
        return None
    if isinstance(raw_time, int):
        try:
            dt_utc = datetime.fromtimestamp(raw_time, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
        return raw_time, dt_utc
    if isinstance(raw_time, datetime):
        if raw_time.tzinfo is None or raw_time.utcoffset() is None:
            return None
        dt_utc = raw_time.astimezone(timezone.utc)
        return int(dt_utc.timestamp()), dt_utc
    return None


def _normalize_fetched_at(raw: object) -> datetime | None:
    if raw is None:
        return None
    if not isinstance(raw, datetime):
        raise ValueError(f"fetched_at must be a datetime, got {type(raw).__name__}")
    return _as_utc(raw)


def _normalize_published_at(raw: object) -> datetime | None:
    if raw is None:
        return None
    return _require_aware(raw, "published_at")  # type: ignore[arg-type]


def _format_calendar_session_basis(anchor_date: date, settle_lag: timedelta) -> str:
    lag_h = settle_lag.total_seconds() / 3600.0
    if anchor_date in nyse_early_close_dates(anchor_date.year):
        return f"NYSE/early-close-13:00ET/16:00ET+{lag_h:g}h-settle"
    return f"NYSE/close-16:00ET/16:00ET+{lag_h:g}h-settle"


def _format_intraday_session_basis(timeframe: str, feed_lag_seconds: int) -> str:
    if feed_lag_seconds:
        return f"intraday:{timeframe}+lag{feed_lag_seconds}s"
    return f"intraday:{timeframe}"


def _calendar_freshness(
    latest_date: date | None,
    expected_latest: date,
    max_delay_sessions: int,
) -> FreshnessStatus:
    if latest_date is None:
        return "Unavailable"
    if latest_date == expected_latest:
        return "Current"
    if latest_date < expected_latest:
        behind = len(get_nyse_trading_days(latest_date + timedelta(days=1), expected_latest))
        return "Delayed" if behind <= max_delay_sessions else "Stale"
    return "Current"


def _intraday_freshness(
    latest_ts: int | None,
    as_of_dt: datetime,
    span: int,
    feed_lag_seconds: int,
    max_delay_sessions: int,
) -> FreshnessStatus:
    if latest_ts is None:
        return "Unavailable"
    latest_end = datetime.fromtimestamp(latest_ts, tz=timezone.utc) + timedelta(
        seconds=span + feed_lag_seconds
    )
    age = (as_of_dt - latest_end).total_seconds()
    current_window = span
    if age <= current_window:
        return "Current"
    if age <= current_window + max_delay_sessions * span:
        return "Delayed"
    return "Stale"


def _validate_core(
    symbol: str,
    bars: Iterable[Mapping[str, Any]],
    *,
    as_of: datetime,
    prices_are_raw: bool,
    timeframe: str = "daily",
    role: str = "primary",
    required_warmup_bars: int | None = None,
    settle_lag: timedelta = DEFAULT_SETTLE_LAG,
    feed_lag_seconds: int = 0,
    max_delay_sessions: int = 1,
    requested_start: date | None = None,
    requested_end: date | None = None,
    allow_post_as_of_fetch: bool = False,
    require_coherent_basis: bool = True,
    verified_seam: dict | None = None,
) -> tuple[AsOfSeries, list[dict[str, Any]]]:
    """Core pure validation returning ``(AsOfSeries, surviving_original_dicts)``."""
    as_of_dt = _require_aware(as_of, "as_of")
    _validate_prices_are_raw(prices_are_raw)
    tf = _validate_timeframe(timeframe)
    lag_s = _validate_feed_lag_seconds(feed_lag_seconds)
    eff_warmup = (
        TRIAL_WARMUP_BARS[tf]
        if required_warmup_bars is None
        else required_warmup_bars
    )
    is_intraday = tf in _INTRADAY_COMPLETION_SECONDS
    as_of_et = as_of_dt.astimezone(MARKET_TZ)
    as_of_et_date = as_of_et.date()

    reasons: list[str] = []
    invalid_bar_count = 0
    excluded_future = 0
    excluded_late_publication = 0
    excluded_provisional = 0
    excluded_forming = 0
    is_point_in_time = True

    parsed: list[_ParsedCandidate] = []

    for raw in bars:
        if not isinstance(raw, Mapping):
            invalid_bar_count += 1
            _add_reason(reasons, "invalid_bar")
            continue

        raw_time = raw.get("time")
        period_first: date | None = None
        start_ts: datetime | None = None
        ts_int: int | None = None
        canonical_key: date | int

        if is_intraday:
            parsed_ts = _parse_intraday_timestamp(raw_time)
            if parsed_ts is None:
                invalid_bar_count += 1
                _add_reason(reasons, "invalid_timestamp")
                continue
            ts_int, start_ts = parsed_ts
            bar_date = start_ts.astimezone(MARKET_TZ).date()
            canonical_key = ts_int
        else:
            cal_date = _parse_calendar_date(raw_time)
            if cal_date is None:
                invalid_bar_count += 1
                _add_reason(reasons, "invalid_timestamp")
                continue
            if tf == "daily":
                if not is_nyse_trading_day(cal_date):
                    invalid_bar_count += 1
                    _add_reason(reasons, "non_trading_day")
                    continue
                bar_date = cal_date
                canonical_key = cal_date
            elif tf == "weekly":
                period_first = first_trading_day_of_week(cal_date)
                bar_date = last_trading_day_of_week(cal_date)
                canonical_key = bar_date
            else:  # monthly
                period_first = first_trading_day_of_month(cal_date.year, cal_date.month)
                bar_date = last_trading_day_of_month(cal_date.year, cal_date.month)
                canonical_key = bar_date

        o = _parse_finite_float(raw.get("open"), positive=True)
        h = _parse_finite_float(raw.get("high"), positive=True)
        low_ = _parse_finite_float(raw.get("low"), positive=True)
        c = _parse_finite_float(raw.get("close"), positive=True)
        v = _parse_finite_float(raw.get("volume"), nonnegative=True)
        if o is None or h is None or low_ is None or c is None or v is None:
            invalid_bar_count += 1
            _add_reason(reasons, "invalid_bar")
            continue
        if h < max(o, c, low_) or low_ > min(o, c, h):
            invalid_bar_count += 1
            _add_reason(reasons, "invalid_bar")
            continue

        raw_adj = raw.get("adj_factor")
        adj_factor: float | None = None
        if raw_adj is not None:
            adj_factor = _parse_finite_float(raw_adj, positive=True)
            if adj_factor is None:
                invalid_bar_count += 1
                _add_reason(reasons, "invalid_bar")
                continue

        raw_split = raw.get("split_factor")
        split_factor: float | None = None
        if raw_split is not None:
            split_factor = _parse_finite_float(raw_split, positive=True)
            if split_factor is None:
                invalid_bar_count += 1
                _add_reason(reasons, "invalid_bar")
                continue

        raw_div = raw.get("div_cash")
        div_cash: float | None = None
        if raw_div is not None:
            div_cash = _parse_finite_float(raw_div, nonnegative=True)
            if div_cash is None:
                invalid_bar_count += 1
                _add_reason(reasons, "invalid_bar")
                continue

        if prices_are_raw and adj_factor is not None:
            out_o = round(o * adj_factor, 6)
            out_h = round(h * adj_factor, 6)
            out_l = round(low_ * adj_factor, 6)
            out_c = round(c * adj_factor, 6)
            raw_close = c
        elif not prices_are_raw and adj_factor is not None:
            out_o, out_h, out_l, out_c = o, h, low_, c
            raw_close = c / adj_factor
        else:
            out_o, out_h, out_l, out_c = o, h, low_, c
            raw_close = c

        if (
            not all(math.isfinite(x) and x > 0.0 for x in (out_o, out_h, out_l, out_c, raw_close))
            or out_h < max(out_o, out_c, out_l)
            or out_l > min(out_o, out_c, out_h)
        ):
            invalid_bar_count += 1
            _add_reason(reasons, "invalid_bar")
            continue

        src_raw = raw.get("source")
        source = src_raw if isinstance(src_raw, str) and src_raw.strip() else None

        vbar = ValidatedBar(
            bar_date=bar_date,
            timestamp=ts_int,
            open=out_o,
            high=out_h,
            low=out_l,
            close=out_c,
            volume=v,
            source=source,
            fetched_at=raw.get("fetched_at"),
            published_at=raw.get("published_at"),
            adj_factor=adj_factor,
            split_factor=split_factor,
            div_cash=div_cash,
            is_forming=False,
        )
        parsed.append(
            _ParsedCandidate(
                canonical_key=canonical_key,
                period_first=period_first,
                start_ts=start_ts,
                bar=vbar,
                raw_close=raw_close,
                original=raw,  # type: ignore[arg-type]
            )
        )

    # Step 4: drop ALL occurrences of any duplicate canonical key, then sort ascending
    key_counts = Counter(p.canonical_key for p in parsed)
    dup_keys = {k for k, cnt in key_counts.items() if cnt > 1}
    if dup_keys:
        unique_candidates: list[_ParsedCandidate] = []
        for p in parsed:
            if p.canonical_key in dup_keys:
                invalid_bar_count += 1
                _add_reason(reasons, "duplicate_bar")
            else:
                unique_candidates.append(p)
        parsed = unique_candidates

    parsed.sort(key=lambda p: p.canonical_key)

    # Step 5: strict as-of / no look-ahead / late publication / provisional / forming
    settled_candidates: list[_ParsedCandidate] = []
    forming_observation: ValidatedBar | None = None
    forming_key: date | int | None = None

    last_completed = None if is_intraday else last_completed_period_end(tf, as_of_dt, settle_lag)
    intraday_span = _INTRADAY_COMPLETION_SECONDS[tf] if is_intraday else 0

    for p in parsed:
        try:
            fetched_utc = _normalize_fetched_at(p.bar.fetched_at)
        except ValueError:
            invalid_bar_count += 1
            _add_reason(reasons, "invalid_timestamp")
            continue
        published_aware = _normalize_published_at(p.bar.published_at)
        vbar = replace(p.bar, fetched_at=fetched_utc, published_at=published_aware)

        if is_intraday:
            assert p.start_ts is not None
            bar_end = p.start_ts + timedelta(seconds=intraday_span + lag_s)
            if p.start_ts > as_of_dt:
                excluded_future += 1
                _add_reason(reasons, "future_bar")
                continue
            if published_aware is not None and published_aware > as_of_dt:
                excluded_late_publication += 1
                _add_reason(reasons, "late_publication")
                continue
            if fetched_utc is not None and fetched_utc > as_of_dt:
                if not allow_post_as_of_fetch:
                    excluded_late_publication += 1
                    _add_reason(reasons, "fetched_after_as_of")
                    continue
                is_point_in_time = False
                _add_reason(reasons, "fetched_after_as_of")
            if fetched_utc is not None and fetched_utc < bar_end:
                excluded_provisional += 1
                _add_reason(reasons, "provisional_row")
                if as_of_dt < bar_end:
                    if forming_key is None or p.canonical_key >= forming_key:
                        forming_observation = replace(vbar, is_forming=True)
                        forming_key = p.canonical_key
                continue
            if as_of_dt < bar_end:
                excluded_forming += 1
                _add_reason(reasons, "forming_bar")
                if forming_key is None or p.canonical_key >= forming_key:
                    forming_observation = replace(vbar, is_forming=True)
                    forming_key = p.canonical_key
                continue
        elif tf == "daily":
            bar_date = vbar.bar_date
            settle_inst = daily_settle_instant(bar_date, settle_lag)
            if bar_date > as_of_et_date:
                excluded_future += 1
                _add_reason(reasons, "future_bar")
                continue
            if published_aware is not None and published_aware > as_of_dt:
                excluded_late_publication += 1
                _add_reason(reasons, "late_publication")
                continue
            if fetched_utc is not None and fetched_utc > as_of_dt:
                if not allow_post_as_of_fetch:
                    excluded_late_publication += 1
                    _add_reason(reasons, "fetched_after_as_of")
                    continue
                is_point_in_time = False
                _add_reason(reasons, "fetched_after_as_of")
            if fetched_utc is not None and settle_inst is not None and fetched_utc < settle_inst:
                excluded_provisional += 1
                _add_reason(reasons, "provisional_row")
                if bar_date == as_of_et_date and (
                    forming_key is None or p.canonical_key >= forming_key
                ):
                    forming_observation = replace(vbar, is_forming=True)
                    forming_key = p.canonical_key
                continue
            if not is_daily_bar_settled(bar_date, as_of_dt, settle_lag):
                excluded_forming += 1
                _add_reason(reasons, "forming_bar")
                if forming_key is None or p.canonical_key >= forming_key:
                    forming_observation = replace(vbar, is_forming=True)
                    forming_key = p.canonical_key
                continue
        else:  # weekly / monthly
            assert p.period_first is not None and last_completed is not None
            period_end = vbar.bar_date
            settle_inst = daily_settle_instant(period_end, settle_lag)
            if p.period_first > as_of_et_date:
                excluded_future += 1
                _add_reason(reasons, "future_bar")
                continue
            if published_aware is not None and published_aware > as_of_dt:
                excluded_late_publication += 1
                _add_reason(reasons, "late_publication")
                continue
            if fetched_utc is not None and fetched_utc > as_of_dt:
                if not allow_post_as_of_fetch:
                    excluded_late_publication += 1
                    _add_reason(reasons, "fetched_after_as_of")
                    continue
                is_point_in_time = False
                _add_reason(reasons, "fetched_after_as_of")
            if fetched_utc is not None and settle_inst is not None and fetched_utc < settle_inst:
                excluded_provisional += 1
                _add_reason(reasons, "provisional_row")
                if period_end > last_completed and (
                    forming_key is None or p.canonical_key >= forming_key
                ):
                    forming_observation = replace(vbar, is_forming=True)
                    forming_key = p.canonical_key
                continue
            if period_end > last_completed:
                excluded_forming += 1
                _add_reason(reasons, "forming_bar")
                if forming_key is None or p.canonical_key >= forming_key:
                    forming_observation = replace(vbar, is_forming=True)
                    forming_key = p.canonical_key
                continue

        settled_candidates.append(
            _ParsedCandidate(
                canonical_key=p.canonical_key,
                period_first=p.period_first,
                start_ts=p.start_ts,
                bar=vbar,
                raw_close=p.raw_close,
                original=p.original,
            )
        )

    # Step 6: provenance completeness
    missing_provenance = any(
        c.bar.fetched_at is None or c.bar.source is None for c in settled_candidates
    )
    sources = tuple(sorted({c.bar.source for c in settled_candidates if c.bar.source}))

    # Step 7: split / adjustment / mixed-basis check over surviving settled rows only
    raw_tuples = [
        (
            c.bar.bar_date,
            c.raw_close,
            c.bar.adj_factor,
            c.bar.split_factor,
            c.bar.div_cash,
            c.bar.source,
            c.bar.fetched_at,
        )
        for c in settled_candidates
    ]
    stale_report = stale_reasons(raw_tuples, verified_seam=verified_seam)
    adjustment_issues: tuple[str, ...] = ()
    basis_coherent = True
    if stale_report is not None:
        adjustment_issues = tuple(stale_report.reasons)
        basis_coherent = False
        _add_reason(reasons, "adjustment_issue")

    # Apply fail-closed output clearing when basis is compromised and required
    if not basis_coherent and require_coherent_basis:
        output_bars: tuple[ValidatedBar, ...] = ()
        surviving_dicts: list[dict[str, Any]] = []
    else:
        output_bars = tuple(c.bar for c in settled_candidates)
        surviving_dicts = [c.original for c in settled_candidates]

    # Step 8: gap detection (daily only)
    expected_latest: date = (
        as_of_et_date if is_intraday else last_completed  # type: ignore[assignment]
    )
    gap_dates: tuple[date, ...] = ()
    if tf == "daily" and settled_candidates:
        gap_start = requested_start if requested_start is not None else settled_candidates[0].bar.bar_date
        gap_end = min(requested_end, expected_latest) if requested_end is not None else expected_latest
        detected = detect_history_gaps(
            symbol,
            [c.bar.bar_date for c in settled_candidates],
            start=gap_start,
            end=gap_end,
        )
        if detected:
            gap_dates = tuple(detected)
            _add_reason(reasons, "history_gap")

    # Step 9: warm-up check
    warmup_complete = len(output_bars) >= eff_warmup
    if not warmup_complete:
        _add_reason(reasons, "incomplete_warmup")

    # Step 10: Q76 freshness & session_basis
    latest_bar_date = output_bars[-1].bar_date if output_bars else None
    latest_bar_timestamp = output_bars[-1].timestamp if output_bars else None

    if is_intraday:
        session_basis = _format_intraday_session_basis(tf, lag_s)
        if not output_bars or (not basis_coherent and require_coherent_basis):
            freshness: FreshnessStatus = "Unavailable"
        else:
            freshness = _intraday_freshness(
                latest_bar_timestamp, as_of_dt, intraday_span, lag_s, max_delay_sessions
            )
    else:
        basis_anchor = latest_bar_date if latest_bar_date is not None else expected_latest
        session_basis = _format_calendar_session_basis(basis_anchor, settle_lag)
        if not output_bars or (not basis_coherent and require_coherent_basis):
            freshness = "Unavailable"
        else:
            freshness = _calendar_freshness(latest_bar_date, expected_latest, max_delay_sessions)

    cache_safe = (
        len(output_bars) > 0
        and basis_coherent
        and is_point_in_time
        and not missing_provenance
        and excluded_future == 0
        and excluded_late_publication == 0
        and excluded_provisional == 0
        and excluded_forming == 0
        and invalid_bar_count == 0
        and freshness != "Unavailable"
    )

    diag = SourceDiagnostic(
        symbol=symbol,
        timeframe=tf,
        role=role,
        freshness=freshness,
        as_of=as_of_dt,
        session_basis=session_basis,
        latest_bar_date=latest_bar_date,
        latest_bar_timestamp=latest_bar_timestamp,
        expected_latest_date=expected_latest,
        coverage_bars=len(output_bars),
        required_warmup_bars=eff_warmup,
        warmup_complete=warmup_complete,
        excluded_future=excluded_future,
        excluded_late_publication=excluded_late_publication,
        excluded_provisional=excluded_provisional,
        excluded_forming=excluded_forming,
        excluded_incomplete_periods=0,
        invalid_bar_count=invalid_bar_count,
        gap_dates=gap_dates,
        adjustment_issues=adjustment_issues,
        reasons=tuple(reasons),
        sources=sources,
        is_point_in_time=is_point_in_time,
        missing_provenance=missing_provenance,
        basis_coherent=basis_coherent,
        cache_safe=cache_safe,
    )
    return (
        AsOfSeries(
            symbol=symbol,
            timeframe=tf,
            role=role,
            bars=output_bars,
            forming_observation=forming_observation,
            diagnostic=diag,
        ),
        surviving_dicts,
    )


def validate_as_of_series(
    symbol: str,
    bars: Iterable[Mapping[str, Any]],
    *,
    as_of: datetime,
    prices_are_raw: bool,
    timeframe: str = "daily",
    role: str = "primary",
    required_warmup_bars: int | None = None,
    settle_lag: timedelta = DEFAULT_SETTLE_LAG,
    feed_lag_seconds: int = 0,
    max_delay_sessions: int = 1,
    requested_start: date | None = None,
    requested_end: date | None = None,
    allow_post_as_of_fetch: bool = False,
    require_coherent_basis: bool = True,
    verified_seam: dict | None = None,
) -> AsOfSeries:
    """Validate raw bars as-of ``as_of`` and isolate any forming observation."""
    series, _ = _validate_core(
        symbol,
        bars,
        as_of=as_of,
        prices_are_raw=prices_are_raw,
        timeframe=timeframe,
        role=role,
        required_warmup_bars=required_warmup_bars,
        settle_lag=settle_lag,
        feed_lag_seconds=feed_lag_seconds,
        max_delay_sessions=max_delay_sessions,
        requested_start=requested_start,
        requested_end=requested_end,
        allow_post_as_of_fetch=allow_post_as_of_fetch,
        require_coherent_basis=require_coherent_basis,
        verified_seam=verified_seam,
    )
    return series


# ── Weekly / monthly resampling ──────────────────────────────────────────────

def _aggregate_bar_group(
    group: list[ValidatedBar],
    period_last_td: date,
    *,
    is_forming: bool,
) -> ValidatedBar:
    src_set = {b.source for b in group if b.source}
    if len(src_set) == 1:
        source: str | None = next(iter(src_set))
    elif len(src_set) > 1:
        source = "mixed"
    else:
        source = None
    fetched_ats = [b.fetched_at for b in group if b.fetched_at is not None]
    published_ats = [b.published_at for b in group if b.published_at is not None]
    return ValidatedBar(
        bar_date=period_last_td,
        timestamp=None,
        open=group[0].open,
        high=max(b.high for b in group),
        low=min(b.low for b in group),
        close=group[-1].close,
        volume=sum(b.volume for b in group),
        source=source,
        fetched_at=max(fetched_ats) if fetched_ats else None,
        published_at=max(published_ats) if published_ats else None,
        is_forming=is_forming,
    )


def aggregate_settled_bars(
    daily_series: AsOfSeries,
    target_timeframe: str,
    *,
    as_of: datetime | None = None,
    role: str | None = None,
    required_warmup_bars: int | None = None,
    settle_lag: timedelta = DEFAULT_SETTLE_LAG,
    max_delay_sessions: int = 1,
) -> AsOfSeries:
    """Resample a settled daily ``AsOfSeries`` to ``'weekly'`` or ``'monthly'``.

    Requires every canonical NYSE trading day in ``[period_first_td, period_last_td]``
    to settle a period. A trailing unclosed or closing-day-delayed period is
    isolated in ``forming_observation``; any other incomplete period is dropped
    with reason ``"incomplete_period"``.
    """
    if daily_series.timeframe != "daily":
        raise ValueError(
            f"aggregate_settled_bars requires a 'daily' series, got {daily_series.timeframe!r}"
        )
    if target_timeframe not in ("weekly", "monthly"):
        raise ValueError(
            f"target_timeframe must be 'weekly' or 'monthly', got {target_timeframe!r}"
        )

    parent_diag = daily_series.diagnostic
    as_of_dt = _require_aware(as_of if as_of is not None else parent_diag.as_of, "as_of")
    if as_of_dt < parent_diag.as_of:
        raise ValueError(
            "aggregate_settled_bars cannot back-evaluate to an earlier as_of than its daily series"
        )
    eff_role = role if role is not None else daily_series.role
    eff_warmup = (
        TRIAL_WARMUP_BARS[target_timeframe]
        if required_warmup_bars is None
        else required_warmup_bars
    )
    last_completed = last_completed_period_end(target_timeframe, as_of_dt, settle_lag)

    sorted_bars = sorted(daily_series.bars, key=lambda b: b.bar_date)
    grouped: dict[tuple[int, int], list[ValidatedBar]] = {}
    for b in sorted_bars:
        if target_timeframe == "weekly":
            iso = b.bar_date.isocalendar()
            key = (iso[0], iso[1])
        else:
            key = (b.bar_date.year, b.bar_date.month)
        grouped.setdefault(key, []).append(b)

    group_keys = sorted(grouped.keys())
    settled_bars: list[ValidatedBar] = []
    forming_observation: ValidatedBar | None = None
    reasons = list(parent_diag.reasons)
    # Remove daily-only warm-up/gap flags before recomputing on aggregated bars
    reasons = [r for r in reasons if r not in ("incomplete_warmup",)]
    excluded_incomplete = parent_diag.excluded_incomplete_periods
    excluded_forming = parent_diag.excluded_forming

    for idx, gkey in enumerate(group_keys):
        group = grouped[gkey]
        sample = group[0].bar_date
        if target_timeframe == "weekly":
            first_td = first_trading_day_of_week(sample)
            last_td = last_trading_day_of_week(sample)
        else:
            first_td = first_trading_day_of_month(sample.year, sample.month)
            last_td = last_trading_day_of_month(sample.year, sample.month)

        expected_days = get_nyse_trading_days(first_td, last_td)
        group_dates = [b.bar_date for b in group]
        is_trailing = idx == len(group_keys) - 1

        if last_td <= last_completed and group_dates == expected_days:
            settled_bars.append(_aggregate_bar_group(group, last_td, is_forming=False))
        elif is_trailing and (last_td > last_completed or last_td not in group_dates):
            forming_observation = _aggregate_bar_group(group, last_td, is_forming=True)
            excluded_forming += 1
            _add_reason(reasons, "forming_bar")
        else:
            excluded_incomplete += 1
            _add_reason(reasons, "incomplete_period")

    output_bars = tuple(settled_bars)
    warmup_complete = len(output_bars) >= eff_warmup
    if not warmup_complete:
        _add_reason(reasons, "incomplete_warmup")

    latest_bar_date = output_bars[-1].bar_date if output_bars else None
    basis_anchor = latest_bar_date if latest_bar_date is not None else last_completed
    session_basis = _format_calendar_session_basis(basis_anchor, settle_lag)

    if not output_bars:
        freshness: FreshnessStatus = "Unavailable"
    else:
        freshness = _calendar_freshness(latest_bar_date, last_completed, max_delay_sessions)

    sources = tuple(sorted({b.source for b in output_bars if b.source})) or parent_diag.sources
    cache_safe = (
        len(output_bars) > 0
        and parent_diag.basis_coherent
        and parent_diag.is_point_in_time
        and not parent_diag.missing_provenance
        and parent_diag.excluded_future == 0
        and parent_diag.excluded_late_publication == 0
        and parent_diag.excluded_provisional == 0
        and excluded_forming == 0
        and excluded_incomplete == 0
        and parent_diag.invalid_bar_count == 0
        and freshness != "Unavailable"
    )

    diag = SourceDiagnostic(
        symbol=daily_series.symbol,
        timeframe=target_timeframe,
        role=eff_role,
        freshness=freshness,
        as_of=as_of_dt,
        session_basis=session_basis,
        latest_bar_date=latest_bar_date,
        latest_bar_timestamp=None,
        expected_latest_date=last_completed,
        coverage_bars=len(output_bars),
        required_warmup_bars=eff_warmup,
        warmup_complete=warmup_complete,
        excluded_future=parent_diag.excluded_future,
        excluded_late_publication=parent_diag.excluded_late_publication,
        excluded_provisional=parent_diag.excluded_provisional,
        excluded_forming=excluded_forming,
        excluded_incomplete_periods=excluded_incomplete,
        invalid_bar_count=parent_diag.invalid_bar_count,
        gap_dates=parent_diag.gap_dates,
        adjustment_issues=parent_diag.adjustment_issues,
        reasons=tuple(reasons),
        sources=sources,
        is_point_in_time=parent_diag.is_point_in_time,
        missing_provenance=parent_diag.missing_provenance,
        basis_coherent=parent_diag.basis_coherent,
        cache_safe=cache_safe,
    )
    return AsOfSeries(
        symbol=daily_series.symbol,
        timeframe=target_timeframe,
        role=eff_role,
        bars=output_bars,
        forming_observation=forming_observation,
        diagnostic=diag,
    )


# ── Benchmark & bundle builders ──────────────────────────────────────────────

def build_benchmark_set(
    market_series: AsOfSeries,
    sector_series: AsOfSeries | None,
    self_series: AsOfSeries,
    sector_name: str | None = None,
    sector_etf: str | None = None,
) -> BenchmarkSet:
    """Build a ``BenchmarkSet`` distinguishing relative weakness from unavailable refs."""
    return BenchmarkSet(
        market_symbol=market_series.symbol,
        market_series=market_series,
        sector_name=sector_name,
        sector_etf=sector_etf,
        sector_series=sector_series,
        self_series=self_series,
        market_available=market_series.freshness != "Unavailable",
        sector_available=(
            sector_series is not None and sector_series.freshness != "Unavailable"
        ),
        self_available=self_series.freshness != "Unavailable",
    )


def build_trend_input_bundle(
    *,
    symbol: str,
    horizon_preset: str,
    as_of: datetime,
    primary_series: tuple[AsOfSeries, ...] | list[AsOfSeries],
    pullback_series: AsOfSeries,
    trigger_series: AsOfSeries,
    benchmarks: BenchmarkSet,
    spec: TimeframeSpec | None = None,
) -> TrendInputBundle:
    """Build a ``TrendInputBundle``; ``cache_safe`` is False if any constituent is unsafe."""
    as_of_dt = _require_aware(as_of, "as_of")
    eff_spec = spec if spec is not None else resolve_timeframe_spec(horizon_preset)
    prim = tuple(primary_series)
    all_series: list[AsOfSeries | None] = [
        *prim,
        pullback_series,
        trigger_series,
        benchmarks.market_series,
        benchmarks.sector_series,
        benchmarks.self_series,
    ]
    return TrendInputBundle(
        symbol=symbol,
        horizon_preset=horizon_preset,
        as_of=as_of_dt,
        spec=eff_spec,
        primary_series=prim,
        pullback_series=pullback_series,
        trigger_series=trigger_series,
        benchmarks=benchmarks,
        cache_safe=all(s.cache_safe for s in all_series if s is not None),
    )


# ── Strict point-in-time cache-safety & confidence-history guards ────────────

def bars_are_cache_safe(
    bars: Iterable[Mapping[str, Any]],
    *,
    as_of: datetime,
    prices_are_raw: bool,
    timeframe: str = "daily",
    settle_lag: timedelta = DEFAULT_SETTLE_LAG,
    feed_lag_seconds: int = 0,
    require_provenance: bool = True,
    verified_seam: dict | None = None,
) -> tuple[bool, tuple[str, ...]]:
    """Strict point-in-time cache-safety predicate (no post-as-of fetch bypass)."""
    series, _ = _validate_core(
        "",
        bars,
        as_of=as_of,
        prices_are_raw=prices_are_raw,
        timeframe=timeframe,
        role="cache_guard",
        settle_lag=settle_lag,
        feed_lag_seconds=feed_lag_seconds,
        allow_post_as_of_fetch=False,
        require_coherent_basis=True,
        verified_seam=verified_seam,
    )
    d = series.diagnostic
    blockers: list[str] = []
    if len(series.bars) == 0:
        _add_reason(blockers, "empty_series")
    if d.excluded_forming > 0:
        _add_reason(blockers, "forming_bar")
    if d.excluded_provisional > 0:
        _add_reason(blockers, "provisional_row")
    if d.excluded_future > 0:
        _add_reason(blockers, "future_bar")
    for r in d.reasons:
        if r in (
            "late_publication",
            "fetched_after_as_of",
            "invalid_timestamp",
            "invalid_bar",
            "non_trading_day",
            "duplicate_bar",
            "adjustment_issue",
        ):
            _add_reason(blockers, r)
    if not d.basis_coherent:
        _add_reason(blockers, "adjustment_issue")
        for issue in d.adjustment_issues:
            _add_reason(blockers, issue)
    if not d.is_point_in_time:
        _add_reason(blockers, "not_point_in_time")
    if require_provenance and d.missing_provenance:
        _add_reason(blockers, "missing_provenance")
    return (len(blockers) == 0, tuple(blockers))


def filter_settled_for_confidence(
    bars: Iterable[Mapping[str, Any]],
    *,
    as_of: datetime,
    prices_are_raw: bool,
    timeframe: str = "daily",
    settle_lag: timedelta = DEFAULT_SETTLE_LAG,
    feed_lag_seconds: int = 0,
    require_provenance: bool = True,
    verified_seam: dict | None = None,
) -> list[dict]:
    """Return unmutated original bar dicts safe for confidence history.

    Always strict point-in-time (no ``allow_post_as_of_fetch`` bypass).
    Returns surviving bars sorted ascending by canonical key, or ``[]`` when
    adjustment coherence fails or (with ``require_provenance=True``) any
    surviving bar lacks provenance.
    """
    series, surviving_dicts = _validate_core(
        "",
        bars,
        as_of=as_of,
        prices_are_raw=prices_are_raw,
        timeframe=timeframe,
        role="confidence_guard",
        settle_lag=settle_lag,
        feed_lag_seconds=feed_lag_seconds,
        allow_post_as_of_fetch=False,
        require_coherent_basis=True,
        verified_seam=verified_seam,
    )
    d = series.diagnostic
    if not d.basis_coherent or d.adjustment_issues:
        return []
    if require_provenance and d.missing_provenance:
        return []
    return surviving_dicts
