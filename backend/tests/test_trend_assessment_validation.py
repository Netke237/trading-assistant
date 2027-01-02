"""Unit tests for pure as-of validation, adjustment coherence, resampling,
benchmark/bundle builders, and cache/confidence guards (P02.2 T2 / #1131)."""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.data import market as market_data
from app.scoring.trend_assessment import (
    TRIAL_WARMUP_BARS,
    AsOfSeries,
    BenchmarkSet,
    SourceDiagnostic,
    TrendInputBundle,
    ValidatedBar,
    aggregate_settled_bars,
    bars_are_cache_safe,
    build_benchmark_set,
    build_trend_input_bundle,
    filter_settled_for_confidence,
    validate_as_of_series,
)
from app.services import historical_store as hs
from app.services import history_basis as hb
from app.services.history_gap_detector import get_nyse_trading_days

ET = ZoneInfo("America/New_York")
UTC = timezone.utc


def _daily_bar(
    d: date | str,
    *,
    open_: float = 100.0,
    high: float = 102.0,
    low: float = 99.0,
    close: float = 101.0,
    volume: float = 1_000_000.0,
    source: str | None = "alpaca",
    fetched_at: datetime | None = None,
    published_at: datetime | None = None,
    adj_factor: float | None = 1.0,
    split_factor: float | None = 1.0,
    div_cash: float | None = 0.0,
    include_provenance: bool = True,
) -> dict:
    bar: dict = {
        "time": d,
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
    }
    if include_provenance:
        if fetched_at is None and isinstance(d, date) and not isinstance(d, datetime):
            fetched_at = datetime.combine(d, datetime.min.time(), tzinfo=ET).replace(hour=19)
        elif fetched_at is None and isinstance(d, str) and len(d) == 10:
            pd = date.fromisoformat(d)
            fetched_at = datetime.combine(pd, datetime.min.time(), tzinfo=ET).replace(hour=19)
        bar["source"] = source
        bar["fetched_at"] = fetched_at
    if published_at is not None:
        bar["published_at"] = published_at
    if adj_factor is not None:
        bar["adj_factor"] = adj_factor
    if split_factor is not None:
        bar["split_factor"] = split_factor
    if div_cash is not None:
        bar["div_cash"] = div_cash
    return bar


def _daily_bars_for_days(
    days: list[date],
    *,
    base_close: float = 100.0,
    source: str | None = "alpaca",
    fetched_at_override: datetime | None = None,
    adj_factor: float | None = 1.0,
    include_provenance: bool = True,
) -> list[dict]:
    out = []
    for i, d in enumerate(days):
        c = base_close + i * 0.5
        out.append(
            _daily_bar(
                d,
                open_=c - 0.5,
                high=c + 1.0,
                low=c - 1.0,
                close=c,
                volume=1_000_000.0 + i * 1000.0,
                source=source,
                fetched_at=fetched_at_override,
                adj_factor=adj_factor,
                include_provenance=include_provenance,
            )
        )
    return out


def _intraday_bar(
    ts: int | datetime,
    *,
    open_: float = 100.0,
    high: float = 101.0,
    low: float = 99.5,
    close: float = 100.5,
    volume: float = 10_000.0,
    source: str | None = "tradier",
    fetched_at: datetime | None = None,
    published_at: datetime | None = None,
    adj_factor: float | None = None,
    include_provenance: bool = True,
) -> dict:
    bar: dict = {
        "time": ts,
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
    }
    if include_provenance:
        bar["source"] = source
        bar["fetched_at"] = fetched_at
    if published_at is not None:
        bar["published_at"] = published_at
    if adj_factor is not None:
        bar["adj_factor"] = adj_factor
    return bar


# ── Strict time field contract ───────────────────────────────────────────────

@pytest.mark.parametrize("tf", ["daily", "weekly", "monthly"])
@pytest.mark.parametrize("bad_time", [
    datetime(2026, 3, 10, 16, 0, tzinfo=ET),
    datetime(2026, 3, 10, 0, 0),
    "2026-03-10T16:00:00Z",
    "2026-03-10T16:00:00-04:00",
    "2026-03-10 16:00:00",
    "2026-03-10T00:00:00",
    "2026-3-10",
    "2026/03/10",
    1773180000,
    True,
    None,
    "",
])
def test_calendar_timeframes_reject_datetime_and_non_iso_date(tf, bad_time):
    as_of = datetime(2026, 3, 20, 20, 0, tzinfo=ET)
    bar = _daily_bar(
        bad_time,  # type: ignore[arg-type]
        fetched_at=datetime(2026, 3, 10, 19, 0, tzinfo=ET),
    )
    series = validate_as_of_series(
        "AAPL", [bar], as_of=as_of, prices_are_raw=True, timeframe=tf
    )
    assert series.bars == ()
    assert series.diagnostic.invalid_bar_count == 1
    assert "invalid_timestamp" in series.diagnostic.reasons
    assert series.freshness == "Unavailable"


def test_calendar_timeframes_accept_date_and_strict_iso_10_char():
    as_of = datetime(2026, 3, 12, 20, 0, tzinfo=ET)
    bars = [
        _daily_bar(date(2026, 3, 9)),
        _daily_bar("2026-03-10"),
    ]
    series = validate_as_of_series(
        "AAPL", bars, as_of=as_of, prices_are_raw=True, timeframe="daily"
    )
    assert [b.bar_date for b in series.bars] == [date(2026, 3, 9), date(2026, 3, 10)]
    assert series.diagnostic.invalid_bar_count == 0


@pytest.mark.parametrize("bad_time", [
    True,
    False,
    datetime(2026, 3, 10, 15, 0),  # naive datetime
    "2026-03-10T15:00:00Z",
    "2026-03-10",
    1773180000.5,
    date(2026, 3, 10),
    None,
])
def test_intraday_rejects_naive_bool_string_and_float_timestamps(bad_time):
    as_of = datetime(2026, 3, 10, 18, 0, tzinfo=ET)
    bar = _intraday_bar(bad_time, fetched_at=as_of)  # type: ignore[arg-type]
    series = validate_as_of_series(
        "AAPL", [bar], as_of=as_of, prices_are_raw=False, timeframe="5min"
    )
    assert series.bars == ()
    assert series.diagnostic.invalid_bar_count == 1
    assert "invalid_timestamp" in series.diagnostic.reasons


def test_intraday_accepts_unix_int_and_aware_datetime():
    t1 = datetime(2026, 3, 10, 14, 0, tzinfo=UTC)
    t2 = datetime(2026, 3, 10, 14, 5, tzinfo=UTC)
    as_of = datetime(2026, 3, 10, 14, 15, tzinfo=UTC)
    bars = [
        _intraday_bar(int(t1.timestamp()), fetched_at=as_of),
        _intraday_bar(t2, fetched_at=as_of),
    ]
    series = validate_as_of_series(
        "AAPL", bars, as_of=as_of, prices_are_raw=False, timeframe="5min"
    )
    assert [b.timestamp for b in series.bars] == [int(t1.timestamp()), int(t2.timestamp())]
    assert series.diagnostic.invalid_bar_count == 0


# ── Explicit parameter guards ────────────────────────────────────────────────

def test_validate_rejects_invalid_as_of_prices_are_raw_timeframe_and_lag():
    as_of = datetime(2026, 3, 10, 20, 0, tzinfo=ET)
    with pytest.raises(ValueError):
        validate_as_of_series("AAPL", [], as_of=datetime(2026, 3, 10, 20, 0), prices_are_raw=True)
    with pytest.raises(ValueError):
        validate_as_of_series("AAPL", [], as_of=as_of, prices_are_raw=None)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        validate_as_of_series("AAPL", [], as_of=as_of, prices_are_raw=1)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        validate_as_of_series("AAPL", [], as_of=as_of, prices_are_raw=True, timeframe="2h")
    with pytest.raises(ValueError):
        validate_as_of_series(
            "AAPL", [], as_of=as_of, prices_are_raw=False, timeframe="5min", feed_lag_seconds=-1
        )
    with pytest.raises(ValueError):
        validate_as_of_series(
            "AAPL", [], as_of=as_of, prices_are_raw=False, timeframe="5min", feed_lag_seconds=True
        )


def test_intraday_span_table_matches_market_py():
    start = datetime(2026, 3, 10, 14, 0, tzinfo=UTC)
    for tf in ("5min", "15min", "1h", "4h"):
        span = market_data._INTERVAL_COMPLETION_SECONDS[tf]
        # 1 second before end -> forming (no future fetched_at)
        bar_forming = _intraday_bar(start, include_provenance=False)
        s_before = validate_as_of_series(
            "AAPL",
            [bar_forming],
            as_of=start + timedelta(seconds=span - 1),
            prices_are_raw=False,
            timeframe=tf,
        )
        assert s_before.bars == ()
        assert s_before.forming_observation is not None
        assert s_before.forming_observation.is_forming is True
        # At exact end -> settled
        end_ts = start + timedelta(seconds=span)
        bar_settled = _intraday_bar(start, fetched_at=end_ts)
        s_at = validate_as_of_series(
            "AAPL",
            [bar_settled],
            as_of=end_ts,
            prices_are_raw=False,
            timeframe=tf,
        )
        assert len(s_at.bars) == 1
        assert s_at.forming_observation is None


# ── Data hygiene (F4) ────────────────────────────────────────────────────────

@pytest.mark.parametrize("overrides", [
    {"open_": math.nan},
    {"high": math.inf},
    {"low": -math.inf},
    {"close": None},
    {"close": True},
    {"open_": False},
    {"close": 0.0},
    {"low": -1.0},
    {"open_": 100.0, "high": 98.0, "low": 99.0, "close": 100.0},   # high < low
    {"open_": 100.0, "high": 100.5, "low": 99.0, "close": 101.0},  # high < close
    {"open_": 98.0, "high": 102.0, "low": 99.0, "close": 101.0},   # low > open
    {"volume": -1.0},
    {"volume": math.nan},
    {"volume": math.inf},
    {"volume": True},
    {"volume": None},
    {"adj_factor": 0.0},
    {"adj_factor": -0.5},
    {"adj_factor": math.nan},
    {"adj_factor": math.inf},
    {"adj_factor": True},
    {"split_factor": 0.0},
    {"split_factor": -2.0},
    {"split_factor": math.nan},
    {"split_factor": False},
    {"div_cash": -0.01},
    {"div_cash": math.nan},
    {"div_cash": math.inf},
    {"div_cash": True},
])
def test_data_hygiene_rejects_invalid_ohlcv_and_factors(overrides):
    d = date(2026, 3, 10)
    as_of = datetime(2026, 3, 10, 20, 0, tzinfo=ET)
    bar = _daily_bar(d, **overrides)
    series = validate_as_of_series("AAPL", [bar], as_of=as_of, prices_are_raw=True)
    assert series.bars == ()
    assert series.diagnostic.invalid_bar_count == 1
    assert series.cache_safe is False
    assert series.freshness == "Unavailable"


# ── prices_are_raw scaling parity & no double-scaling ────────────────────────

def test_prices_are_raw_true_scales_and_passes_raw_close_to_stale_reasons():
    d = date(2026, 3, 10)
    as_of = datetime(2026, 3, 10, 20, 0, tzinfo=ET)
    # 2-for-1 split: raw close 200, adj_factor 0.5 -> adjusted close 100
    bar = _daily_bar(
        d, open_=198.0, high=202.0, low=196.0, close=200.0, adj_factor=0.5
    )
    series = validate_as_of_series("AAPL", [bar], as_of=as_of, prices_are_raw=True)
    assert len(series.bars) == 1
    b = series.bars[0]
    assert b.open == round(198.0 * 0.5, 6)
    assert b.high == round(202.0 * 0.5, 6)
    assert b.low == round(196.0 * 0.5, 6)
    assert b.close == round(200.0 * 0.5, 6)

    # Pre-split raw 200 with adj_factor=0.5 (adj=100), post-split raw 102 with adj_factor=1.0 (adj=102)
    # If raw_close is passed correctly, there is NO jump.
    bars = [
        _daily_bar(date(2026, 3, 9), open_=198.0, high=202.0, low=196.0, close=200.0, adj_factor=0.5,
                   fetched_at=datetime(2026, 3, 10, 19, 0, tzinfo=ET)),
        _daily_bar(date(2026, 3, 10), open_=100.0, high=103.0, low=99.0, close=102.0, adj_factor=1.0,
                   fetched_at=datetime(2026, 3, 10, 19, 0, tzinfo=ET)),
    ]
    s2 = validate_as_of_series("AAPL", bars, as_of=as_of, prices_are_raw=True)
    assert s2.diagnostic.adjustment_issues == ()
    assert [x.close for x in s2.bars] == [100.0, 102.0]


def test_prices_are_raw_false_does_not_double_scale_and_divides_for_stale_reasons():
    as_of = datetime(2026, 3, 10, 20, 0, tzinfo=ET)
    # Pre-split ALREADY adjusted close=100 with adj_factor=0.5; post-split adjusted close=102 with adj_factor=1.0
    # If wrongly scaled again, close would be 50 -> 102 (+104% jump!).
    bars = [
        _daily_bar(date(2026, 3, 9), open_=99.0, high=101.0, low=98.0, close=100.0, adj_factor=0.5,
                   fetched_at=datetime(2026, 3, 10, 19, 0, tzinfo=ET)),
        _daily_bar(date(2026, 3, 10), open_=100.0, high=103.0, low=99.0, close=102.0, adj_factor=1.0,
                   fetched_at=datetime(2026, 3, 10, 19, 0, tzinfo=ET)),
    ]
    series = validate_as_of_series("AAPL", bars, as_of=as_of, prices_are_raw=False)
    assert series.diagnostic.adjustment_issues == ()
    assert series.diagnostic.basis_coherent is True
    assert [b.close for b in series.bars] == [100.0, 102.0]


# ── Non-trading days, weekly/monthly normalization, duplicates, sorting ──────

def test_non_trading_day_rejected_on_daily():
    as_of = datetime(2026, 7, 10, 20, 0, tzinfo=ET)
    bars = [
        _daily_bar(date(2026, 7, 2)),
        _daily_bar(date(2026, 7, 3)),  # full holiday (July 4 is Sat)
        _daily_bar(date(2026, 7, 4)),  # Saturday
        _daily_bar(date(2025, 1, 9)),  # Jimmy Carter closure
    ]
    series = validate_as_of_series("AAPL", bars, as_of=as_of, prices_are_raw=True)
    assert [b.bar_date for b in series.bars] == [date(2026, 7, 2)]
    assert series.diagnostic.invalid_bar_count == 3
    assert "non_trading_day" in series.diagnostic.reasons


def test_duplicate_bars_all_dropped_regardless_of_order():
    as_of = datetime(2026, 3, 12, 20, 0, tzinfo=ET)
    # Daily duplicate
    bars = [
        _daily_bar(date(2026, 3, 10), close=101.0),
        _daily_bar(date(2026, 3, 9), close=99.0),
        _daily_bar(date(2026, 3, 10), close=102.0),
    ]
    s = validate_as_of_series("AAPL", bars, as_of=as_of, prices_are_raw=True)
    assert [b.bar_date for b in s.bars] == [date(2026, 3, 9)]
    assert s.diagnostic.invalid_bar_count == 2
    assert "duplicate_bar" in s.diagnostic.reasons

    # Weekly duplicate: Mon + Fri of same week normalize to same period_end (Thu Apr 2 Good Friday week)
    wk_bars = [
        _daily_bar(date(2026, 4, 3), open_=104.0, high=106.0, low=103.0, close=105.0),
        _daily_bar(date(2026, 3, 27), open_=97.0, high=99.0, low=96.0, close=98.0),
        _daily_bar(date(2026, 3, 30), open_=99.0, high=101.0, low=98.0, close=100.0),
    ]
    sw = validate_as_of_series(
        "AAPL", wk_bars, as_of=datetime(2026, 4, 10, 20, 0, tzinfo=ET),
        prices_are_raw=True, timeframe="weekly",
    )
    assert [b.bar_date for b in sw.bars] == [date(2026, 3, 27)]
    assert sw.diagnostic.invalid_bar_count == 2
    assert "duplicate_bar" in sw.diagnostic.reasons


def test_newest_first_input_sorted_ascending_before_checks():
    as_of = datetime(2026, 3, 12, 20, 0, tzinfo=ET)
    days = get_nyse_trading_days(date(2026, 3, 2), date(2026, 3, 12))
    bars = list(reversed(_daily_bars_for_days(days)))
    series = validate_as_of_series("AAPL", bars, as_of=as_of, prices_are_raw=True)
    assert [b.bar_date for b in series.bars] == days
    assert series.freshness == "Current"
    assert series.diagnostic.latest_bar_date == date(2026, 3, 12)


# ── Strict as-of / no look-ahead / late publication / provisional / forming ──

def test_daily_no_lookahead_late_pub_provisional_and_forming():
    as_of = datetime(2026, 3, 11, 15, 0, tzinfo=ET)  # Wed before close
    bars = [
        # Mon: settled
        _daily_bar(date(2026, 3, 9), fetched_at=datetime(2026, 3, 9, 19, 0, tzinfo=ET)),
        # Tue: unhealed provisional (fetched before 18:00 ET settle) -> dropped completely
        _daily_bar(date(2026, 3, 10), fetched_at=datetime(2026, 3, 10, 15, 0, tzinfo=ET)),
        # Wed: forming (not settled yet, fetched before settle) -> forming_observation
        _daily_bar(date(2026, 3, 11), fetched_at=datetime(2026, 3, 11, 14, 0, tzinfo=ET)),
        # Thu: future -> excluded completely (NOT in forming_observation)
        _daily_bar(date(2026, 3, 12), fetched_at=datetime(2026, 3, 11, 14, 0, tzinfo=ET)),
    ]
    s = validate_as_of_series("AAPL", bars, as_of=as_of, prices_are_raw=True)
    assert [b.bar_date for b in s.bars] == [date(2026, 3, 9)]
    assert s.diagnostic.excluded_provisional == 2  # Tue + Wed (both fetched < settle)
    assert s.diagnostic.excluded_future == 1
    assert s.forming_observation is not None
    assert s.forming_observation.bar_date == date(2026, 3, 11)
    assert s.forming_observation.is_forming is True
    assert s.cache_safe is False

    # Pure forming bar (no fetched_at so hits forming_bar branch directly)
    bars_forming = [
        _daily_bar(date(2026, 3, 10), fetched_at=datetime(2026, 3, 10, 19, 0, tzinfo=ET)),
        _daily_bar(date(2026, 3, 11), include_provenance=False),
    ]
    sf = validate_as_of_series("AAPL", bars_forming, as_of=as_of, prices_are_raw=True)
    assert [b.bar_date for b in sf.bars] == [date(2026, 3, 10)]
    assert sf.diagnostic.excluded_forming == 1
    assert "forming_bar" in sf.diagnostic.reasons
    assert sf.forming_observation is not None
    assert sf.forming_observation.bar_date == date(2026, 3, 11)
    assert sf.forming_observation.is_forming is True

    # Late published_at and fetched_at > as_of
    as_of_late = datetime(2026, 3, 11, 20, 0, tzinfo=ET)
    bars_late = [
        _daily_bar(date(2026, 3, 9), fetched_at=datetime(2026, 3, 9, 19, 0, tzinfo=ET)),
        _daily_bar(
            date(2026, 3, 10),
            fetched_at=datetime(2026, 3, 10, 19, 0, tzinfo=ET),
            published_at=datetime(2026, 3, 11, 21, 0, tzinfo=ET),
        ),
        _daily_bar(
            date(2026, 3, 11),
            fetched_at=datetime(2026, 3, 12, 2, 0, tzinfo=ET),
        ),
    ]
    sl_strict = validate_as_of_series("AAPL", bars_late, as_of=as_of_late, prices_are_raw=True)
    assert [b.bar_date for b in sl_strict.bars] == [date(2026, 3, 9)]
    assert sl_strict.diagnostic.excluded_late_publication == 2
    assert "late_publication" in sl_strict.diagnostic.reasons
    assert "fetched_after_as_of" in sl_strict.diagnostic.reasons
    assert sl_strict.diagnostic.is_point_in_time is True

    # allow_post_as_of_fetch=True admits Wed (fetched_at > as_of) but flags is_point_in_time=False
    sl_post = validate_as_of_series(
        "AAPL", bars_late, as_of=as_of_late, prices_are_raw=True, allow_post_as_of_fetch=True
    )
    assert [b.bar_date for b in sl_post.bars] == [date(2026, 3, 9), date(2026, 3, 11)]
    assert sl_post.diagnostic.excluded_late_publication == 1  # Tue published_at > as_of still excluded
    assert sl_post.diagnostic.is_point_in_time is False
    assert "fetched_after_as_of" in sl_post.diagnostic.reasons
    assert sl_post.cache_safe is False


def test_weekly_and_monthly_direct_validation_settlement():
    # Wed 2026-03-11 12:00 ET
    as_of = datetime(2026, 3, 11, 12, 0, tzinfo=ET)
    # Current week Mon..Fri = Mar 9..Mar 13; last completed week ended Mar 6
    for stamp in (date(2026, 3, 9), date(2026, 3, 13)):
        bars = [
            _daily_bar(date(2026, 3, 6), fetched_at=datetime(2026, 3, 6, 19, 0, tzinfo=ET)),
            _daily_bar(stamp, fetched_at=None, include_provenance=False),
            # Next week -> future, excluded completely
            _daily_bar(date(2026, 3, 16), include_provenance=False),
        ]
        sw = validate_as_of_series(
            "AAPL", bars, as_of=as_of, prices_are_raw=True, timeframe="weekly"
        )
        assert [b.bar_date for b in sw.bars] == [date(2026, 3, 6)]
        assert sw.diagnostic.excluded_forming == 1
        assert sw.diagnostic.excluded_future == 1
        assert sw.forming_observation is not None
        assert sw.forming_observation.bar_date == date(2026, 3, 13)
        assert sw.forming_observation.is_forming is True

    # Provisional completed week (fetched before Fri 18:00 ET settle)
    prov_bars = [
        _daily_bar(date(2026, 3, 6), fetched_at=datetime(2026, 3, 6, 15, 0, tzinfo=ET)),
    ]
    sp = validate_as_of_series(
        "AAPL", prov_bars, as_of=as_of, prices_are_raw=True, timeframe="weekly"
    )
    assert sp.bars == ()
    assert sp.diagnostic.excluded_provisional == 1
    assert sp.forming_observation is None

    # Monthly: May 2026 (month-end trading day = Fri May 29)
    as_of_m = datetime(2026, 5, 29, 17, 0, tzinfo=ET)
    m_bars = [
        _daily_bar(date(2026, 4, 15), fetched_at=datetime(2026, 5, 1, 10, 0, tzinfo=ET)),
        _daily_bar(date(2026, 5, 1), include_provenance=False),
        _daily_bar(date(2026, 6, 1), include_provenance=False),
    ]
    sm = validate_as_of_series(
        "AAPL", m_bars, as_of=as_of_m, prices_are_raw=True, timeframe="monthly"
    )
    assert [b.bar_date for b in sm.bars] == [date(2026, 4, 30)]
    assert sm.forming_observation is not None
    assert sm.forming_observation.bar_date == date(2026, 5, 29)
    assert sm.forming_observation.is_forming is True
    assert sm.diagnostic.excluded_forming == 1
    assert sm.diagnostic.excluded_future == 1


def test_intraday_provisional_forming_feed_lag_and_post_as_of_fetch():
    start = datetime(2026, 3, 10, 14, 0, tzinfo=UTC)
    # 5min bar with 900s feed lag -> bar_end = 14:20 UTC
    as_of = datetime(2026, 3, 10, 14, 18, tzinfo=UTC)
    bar_prov = _intraday_bar(start, fetched_at=datetime(2026, 3, 10, 14, 10, tzinfo=UTC))
    s_prov = validate_as_of_series(
        "AAPL", [bar_prov], as_of=as_of, prices_are_raw=False, timeframe="5min", feed_lag_seconds=900
    )
    assert s_prov.bars == ()
    assert s_prov.diagnostic.excluded_provisional == 1
    assert "provisional_row" in s_prov.diagnostic.reasons
    assert s_prov.forming_observation is not None
    assert s_prov.forming_observation.is_forming is True

    # Fetched after as_of
    as_of_settled = datetime(2026, 3, 10, 14, 25, tzinfo=UTC)
    bar_post = _intraday_bar(start, fetched_at=datetime(2026, 3, 10, 14, 30, tzinfo=UTC))
    s_strict = validate_as_of_series(
        "AAPL",
        [bar_post],
        as_of=as_of_settled,
        prices_are_raw=False,
        timeframe="5min",
        feed_lag_seconds=900,
    )
    assert s_strict.bars == ()
    assert s_strict.diagnostic.excluded_late_publication == 1
    assert "fetched_after_as_of" in s_strict.diagnostic.reasons

    s_post = validate_as_of_series(
        "AAPL",
        [bar_post],
        as_of=as_of_settled,
        prices_are_raw=False,
        timeframe="5min",
        feed_lag_seconds=900,
        allow_post_as_of_fetch=True,
    )
    assert len(s_post.bars) == 1
    assert s_post.diagnostic.is_point_in_time is False
    assert "fetched_after_as_of" in s_post.diagnostic.reasons
    assert s_post.cache_safe is False


# ── Split / adjustment coherence via history_basis.stale_reasons ─────────────

def test_adjustment_coherence_parity_and_fail_closed():
    t0 = datetime(2026, 1, 5, 23, 0, tzinfo=UTC)
    t1 = datetime(2026, 1, 10, 23, 0, tzinfo=UTC)
    as_of = datetime(2026, 1, 15, 23, 0, tzinfo=UTC)

    cases = [
        (
            "jump",
            [
                _daily_bar(date(2026, 1, 2), open_=99, high=101, low=98, close=100, fetched_at=t0),
                _daily_bar(date(2026, 1, 5), open_=49, high=51, low=48, close=50, fetched_at=t0),
            ],
        ),
        (
            "pre_action_fetch",
            [
                _daily_bar(date(2026, 1, 2), fetched_at=t0, div_cash=0.0),
                _daily_bar(date(2026, 1, 8), fetched_at=t1, div_cash=0.5),
            ],
        ),
        (
            "batch_step",
            [
                _daily_bar(date(2026, 1, 2), adj_factor=1.0, fetched_at=t0),
                _daily_bar(date(2026, 1, 5), adj_factor=0.99, fetched_at=t1),
            ],
        ),
        (
            "mixed_basis",
            [
                _daily_bar(date(2026, 1, 2), source="tiingo", fetched_at=t0),
                _daily_bar(date(2026, 1, 5), source="alpaca", fetched_at=t0),
            ],
        ),
    ]

    for expected_reason, bars in cases:
        s_closed = validate_as_of_series("AAPL", bars, as_of=as_of, prices_are_raw=True)
        assert expected_reason in s_closed.diagnostic.adjustment_issues
        assert "adjustment_issue" in s_closed.diagnostic.reasons
        assert s_closed.diagnostic.basis_coherent is False
        assert s_closed.cache_safe is False
        assert s_closed.freshness == "Unavailable"
        assert s_closed.bars == ()

        # Compare against history_basis / historical_store stale_reasons directly
        raw_tuples = [
            (b["time"], b["close"], b.get("adj_factor"), b.get("split_factor"),
             b.get("div_cash"), b.get("source"), b.get("fetched_at"))
            for b in bars
        ]
        assert list(s_closed.diagnostic.adjustment_issues) == hb.stale_reasons(raw_tuples).reasons
        assert list(s_closed.diagnostic.adjustment_issues) == hs.stale_reasons(raw_tuples).reasons

        # Diagnostic mode require_coherent_basis=False exposes bars with cache_safe=False
        s_diag = validate_as_of_series(
            "AAPL", bars, as_of=as_of, prices_are_raw=True, require_coherent_basis=False
        )
        assert len(s_diag.bars) == 2
        assert s_diag.diagnostic.basis_coherent is False
        assert s_diag.cache_safe is False
        assert expected_reason in s_diag.diagnostic.adjustment_issues


def test_future_split_outside_as_of_does_not_leak_backward():
    t0 = datetime(2026, 1, 5, 23, 0, tzinfo=UTC)
    t_future = datetime(2026, 2, 10, 23, 0, tzinfo=UTC)
    as_of = datetime(2026, 1, 10, 23, 0, tzinfo=UTC)
    bars = [
        _daily_bar(date(2026, 1, 2), fetched_at=t0),
        _daily_bar(date(2026, 1, 5), fetched_at=t0),
        _daily_bar(date(2026, 2, 9), fetched_at=t_future, split_factor=2.0),
    ]
    series = validate_as_of_series("AAPL", bars, as_of=as_of, prices_are_raw=True)
    assert series.diagnostic.adjustment_issues == ()
    assert series.diagnostic.basis_coherent is True
    assert [b.bar_date for b in series.bars] == [date(2026, 1, 2), date(2026, 1, 5)]
    assert series.diagnostic.excluded_future == 1


def test_verified_seam_passes_coherence():
    t0 = datetime(2026, 1, 5, 23, 0, tzinfo=UTC)
    t1 = datetime(2026, 1, 7, 23, 0, tzinfo=UTC)
    as_of = datetime(2026, 1, 10, 23, 0, tzinfo=UTC)
    left = (date(2026, 1, 2), 100.0, 1.0, 1.0, 0.0, "tiingo", t0)
    right = (date(2026, 1, 5), 101.0, 0.99, 1.0, 0.0, "alpaca", t1)
    seam = {
        "old_source": "tiingo",
        "seam_date": date(2026, 1, 5),
        "seam_signature": hb.seam_signature(left, right),
    }
    bars = [
        _daily_bar(date(2026, 1, 2), close=100.0, adj_factor=1.0, source="tiingo", fetched_at=t0),
        _daily_bar(date(2026, 1, 5), close=101.0, adj_factor=0.99, source="alpaca", fetched_at=t1),
    ]
    series = validate_as_of_series(
        "AAPL", bars, as_of=as_of, prices_are_raw=True, verified_seam=seam
    )
    assert series.diagnostic.adjustment_issues == ()
    assert series.diagnostic.basis_coherent is True
    assert len(series.bars) == 2


# ── Gaps, warm-up, Q76 freshness, session_basis ──────────────────────────────

def test_gaps_ignore_weekends_and_holidays_and_flag_missing_trading_day():
    # Around Good Friday 2026-04-03; drop Tuesday 2026-03-31
    days = get_nyse_trading_days(date(2026, 3, 30), date(2026, 4, 6))
    missing = date(2026, 3, 31)
    present = [d for d in days if d != missing]
    as_of = datetime(2026, 4, 6, 20, 0, tzinfo=ET)
    series = validate_as_of_series(
        "AAPL", _daily_bars_for_days(present), as_of=as_of, prices_are_raw=True
    )
    assert series.diagnostic.gap_dates == (missing,)
    assert "history_gap" in series.diagnostic.reasons
    # Never interpolated
    assert [b.bar_date for b in series.bars] == present


def test_warmup_check_and_default_trial_warmup():
    days = get_nyse_trading_days(date(2026, 3, 2), date(2026, 3, 10))
    as_of = datetime(2026, 3, 10, 20, 0, tzinfo=ET)
    s_short = validate_as_of_series(
        "AAPL", _daily_bars_for_days(days), as_of=as_of, prices_are_raw=True
    )
    assert s_short.diagnostic.required_warmup_bars == TRIAL_WARMUP_BARS["daily"]
    assert s_short.diagnostic.warmup_complete is False
    assert "incomplete_warmup" in s_short.diagnostic.reasons

    s_ok = validate_as_of_series(
        "AAPL",
        _daily_bars_for_days(days),
        as_of=as_of,
        prices_are_raw=True,
        required_warmup_bars=len(days),
    )
    assert s_ok.diagnostic.warmup_complete is True
    assert "incomplete_warmup" not in s_ok.diagnostic.reasons


def test_q76_freshness_and_exact_session_basis_strings():
    days = get_nyse_trading_days(date(2026, 3, 2), date(2026, 3, 10))
    bars = _daily_bars_for_days(days)

    # Current (latest == Mar 10)
    s_cur = validate_as_of_series(
        "AAPL", bars, as_of=datetime(2026, 3, 10, 20, 0, tzinfo=ET), prices_are_raw=True
    )
    assert s_cur.freshness == "Current"
    assert s_cur.diagnostic.session_basis == "NYSE/close-16:00ET/16:00ET+2h-settle"

    # Delayed (1 NYSE session behind: expected Mar 11, latest Mar 10)
    s_del = validate_as_of_series(
        "AAPL", bars, as_of=datetime(2026, 3, 11, 20, 0, tzinfo=ET), prices_are_raw=True
    )
    assert s_del.freshness == "Delayed"

    # Stale (2 NYSE sessions behind: expected Mar 12, latest Mar 10)
    s_stale = validate_as_of_series(
        "AAPL", bars, as_of=datetime(2026, 3, 12, 20, 0, tzinfo=ET), prices_are_raw=True
    )
    assert s_stale.freshness == "Stale"

    # Unavailable (empty)
    s_unav = validate_as_of_series(
        "AAPL", [], as_of=datetime(2026, 3, 10, 20, 0, tzinfo=ET), prices_are_raw=True
    )
    assert s_unav.freshness == "Unavailable"

    # Early close (Black Friday 2026-11-27) + parameterized lag
    bf_bar = [_daily_bar(date(2026, 11, 27), fetched_at=datetime(2026, 11, 27, 19, 0, tzinfo=ET))]
    s_ec = validate_as_of_series(
        "AAPL",
        bf_bar,
        as_of=datetime(2026, 11, 27, 20, 0, tzinfo=ET),
        prices_are_raw=True,
    )
    assert s_ec.diagnostic.session_basis == "NYSE/early-close-13:00ET/16:00ET+2h-settle"

    s_lag = validate_as_of_series(
        "AAPL",
        bf_bar,
        as_of=datetime(2026, 11, 27, 20, 0, tzinfo=ET),
        prices_are_raw=True,
        settle_lag=timedelta(hours=1.5),
    )
    assert s_lag.diagnostic.session_basis == "NYSE/early-close-13:00ET/16:00ET+1.5h-settle"

    # Intraday session_basis
    t = datetime(2026, 3, 10, 14, 0, tzinfo=UTC)
    i_bar = [_intraday_bar(t, fetched_at=t + timedelta(minutes=25))]
    s_i0 = validate_as_of_series(
        "AAPL", i_bar, as_of=t + timedelta(minutes=25), prices_are_raw=False, timeframe="5min"
    )
    assert s_i0.diagnostic.session_basis == "intraday:5min"

    s_il = validate_as_of_series(
        "AAPL",
        i_bar,
        as_of=t + timedelta(minutes=25),
        prices_are_raw=False,
        timeframe="5min",
        feed_lag_seconds=900,
    )
    assert s_il.diagnostic.session_basis == "intraday:5min+lag900s"


def test_intraday_freshness_does_not_double_count_feed_lag():
    """Code review fix: 5min bar with 900s feed lag settles at 14:20 UTC.
    At 14:24:59 UTC it is Current; at 14:25:01 UTC (1 bar behind) it is Delayed;
    at 14:30:01 UTC (2 bars behind) it is Stale."""
    start = datetime(2026, 3, 10, 14, 0, tzinfo=UTC)
    bar = {
        "time": int(start.timestamp()),
        "open": 100.0,
        "high": 101.0,
        "low": 99.0,
        "close": 100.5,
        "volume": 1000,
        "source": "tradier",
        "fetched_at": datetime(2026, 3, 10, 14, 21, tzinfo=UTC),
    }
    s_cur = validate_as_of_series(
        "AAPL", [bar],
        as_of=datetime(2026, 3, 10, 14, 24, 59, tzinfo=UTC),
        prices_are_raw=False, timeframe="5min", feed_lag_seconds=900,
    )
    assert s_cur.diagnostic.freshness == "Current"

    s_del = validate_as_of_series(
        "AAPL", [bar],
        as_of=datetime(2026, 3, 10, 14, 25, 1, tzinfo=UTC),
        prices_are_raw=False, timeframe="5min", feed_lag_seconds=900,
    )
    assert s_del.diagnostic.freshness == "Delayed"

    s_stale = validate_as_of_series(
        "AAPL", [bar],
        as_of=datetime(2026, 3, 10, 14, 30, 1, tzinfo=UTC),
        prices_are_raw=False, timeframe="5min", feed_lag_seconds=900,
    )
    assert s_stale.diagnostic.freshness == "Stale"


def test_non_datetime_fetched_at_excludes_bar_as_invalid_timestamp():
    """Code review fix: non-datetime fetched_at drops only that bar with invalid_timestamp."""
    good = _daily_bar(date(2026, 3, 9), close=100.0)
    bad = _daily_bar(date(2026, 3, 10), close=101.0, fetched_at="2026-03-10T23:00:00Z")
    s = validate_as_of_series(
        "AAPL", [good, bad],
        as_of=datetime(2026, 3, 10, 19, 0, tzinfo=ET),
        prices_are_raw=False,
    )
    assert [b.bar_date for b in s.bars] == [date(2026, 3, 9)]
    assert s.diagnostic.invalid_bar_count == 1
    assert "invalid_timestamp" in s.diagnostic.reasons


def test_post_scaling_underflow_overflow_and_raw_close_inf_rejected():
    """Code audit F1: post-scaling 0.0 / inf / inf raw_close must be rejected as invalid_bar."""
    as_of = datetime(2026, 3, 10, 19, 0, tzinfo=ET)
    # 1. Underflow via Numeric(12, 8) adj_factor -> round(x * 1e-4, 6) == 0.0
    under = _daily_bar(
        date(2026, 3, 10),
        open_=0.001, high=0.002, low=0.0005, close=0.001,
        adj_factor=1e-4,
    )
    s_under = validate_as_of_series("TEST", [under], as_of=as_of, prices_are_raw=True)
    assert s_under.bars == ()
    assert s_under.diagnostic.invalid_bar_count == 1
    assert "invalid_bar" in s_under.diagnostic.reasons

    # 2. Overflow on raw scaling -> inf
    over = _daily_bar(
        date(2026, 3, 10),
        open_=100.0, high=102.0, low=99.0, close=100.0,
        adj_factor=1e308,
    )
    s_over = validate_as_of_series("TEST", [over], as_of=as_of, prices_are_raw=True)
    assert s_over.bars == ()
    assert s_over.diagnostic.invalid_bar_count == 1
    assert "invalid_bar" in s_over.diagnostic.reasons

    # 3. prices_are_raw=False where c / adj_factor overflows to inf (would turn stale_reasons into nan)
    b1 = _daily_bar(date(2026, 3, 9), open_=100.0, high=102.0, low=99.0, close=100.0, adj_factor=1e-320)
    b2 = _daily_bar(date(2026, 3, 10), open_=500.0, high=505.0, low=495.0, close=500.0, adj_factor=1e-320)
    s_inf = validate_as_of_series("TEST", [b1, b2], as_of=as_of, prices_are_raw=False)
    assert s_inf.bars == ()
    assert s_inf.diagnostic.invalid_bar_count == 2
    assert "invalid_bar" in s_inf.diagnostic.reasons


def test_aggregate_settled_bars_rejects_earlier_as_of_than_parent():
    """Code audit F2: cannot back-evaluate a daily series to an earlier as_of (Q10)."""
    b1 = _daily_bar(date(2026, 1, 5), open_=100.0, high=101.0, low=99.0, close=100.0)
    b2 = _daily_bar(date(2026, 1, 6), open_=100.0, high=130.0, low=80.0, close=125.0)
    parent = validate_as_of_series(
        "TEST", [b1, b2],
        as_of=datetime(2026, 1, 6, 19, 0, tzinfo=ET),
        prices_are_raw=True,
        required_warmup_bars=0,
    )
    with pytest.raises(ValueError, match="earlier as_of"):
        aggregate_settled_bars(
            parent, "weekly",
            as_of=datetime(2026, 1, 5, 19, 0, tzinfo=ET),
        )


# ── Weekly / monthly resampling (aggregate_settled_bars) ─────────────────────

def test_aggregate_settled_bars_weekly_complete_and_delayed_friday():
    # Week 1: Mon Mar 2 .. Fri Mar 6 (complete)
    # Week 2: Mon Mar 9 .. Thu Mar 12 (Friday Mar 13 missing/delayed at Fri 20:00 ET)
    days_w1 = get_nyse_trading_days(date(2026, 3, 2), date(2026, 3, 6))
    days_w2_partial = get_nyse_trading_days(date(2026, 3, 9), date(2026, 3, 12))
    bars = _daily_bars_for_days(days_w1 + days_w2_partial)
    as_of = datetime(2026, 3, 13, 20, 0, tzinfo=ET)
    daily = validate_as_of_series("AAPL", bars, as_of=as_of, prices_are_raw=True)
    weekly = aggregate_settled_bars(daily, "weekly")

    assert [b.bar_date for b in weekly.bars] == [date(2026, 3, 6)]
    w1 = weekly.bars[0]
    assert w1.open == daily.bars[0].open
    assert w1.high == max(b.high for b in daily.bars[:5])
    assert w1.low == min(b.low for b in daily.bars[:5])
    assert w1.close == daily.bars[4].close
    assert w1.volume == sum(b.volume for b in daily.bars[:5])
    assert w1.is_forming is False

    # Mon-Thu isolated in forming_observation
    assert weekly.forming_observation is not None
    assert weekly.forming_observation.is_forming is True
    assert weekly.forming_observation.bar_date == date(2026, 3, 13)
    assert weekly.forming_observation.open == daily.bars[5].open
    assert weekly.forming_observation.close == daily.bars[-1].close
    assert weekly.cache_safe is False


def test_aggregate_settled_bars_drops_internal_gap_and_leading_partial_week():
    # Week 0 (leading mid-period start): Thu Feb 26 .. Fri Feb 27 (incomplete)
    # Week 1: Mon Mar 2 .. Fri Mar 6, drop Tue Mar 3 (internal gap!)
    # Week 2: Mon Mar 9 .. Fri Mar 13 (complete)
    w0 = [date(2026, 2, 26), date(2026, 2, 27)]
    w1 = [d for d in get_nyse_trading_days(date(2026, 3, 2), date(2026, 3, 6)) if d != date(2026, 3, 3)]
    w2 = get_nyse_trading_days(date(2026, 3, 9), date(2026, 3, 13))
    as_of = datetime(2026, 3, 13, 20, 0, tzinfo=ET)
    daily = validate_as_of_series("AAPL", _daily_bars_for_days(w0 + w1 + w2), as_of=as_of, prices_are_raw=True)
    weekly = aggregate_settled_bars(daily, "weekly")

    assert [b.bar_date for b in weekly.bars] == [date(2026, 3, 13)]
    assert weekly.diagnostic.excluded_incomplete_periods == 2
    assert "incomplete_period" in weekly.diagnostic.reasons
    assert weekly.forming_observation is None
    assert weekly.cache_safe is False


def test_aggregate_settled_bars_monthly_and_propagates_parent_diagnostics():
    # Complete April 2026 + partial May 2026
    apr = get_nyse_trading_days(date(2026, 4, 1), date(2026, 4, 30))
    may_partial = get_nyse_trading_days(date(2026, 5, 1), date(2026, 5, 15))
    as_of = datetime(2026, 5, 15, 20, 0, tzinfo=ET)
    # Include a post-as-of fetch so parent has is_point_in_time=False
    bars = _daily_bars_for_days(apr + may_partial)
    bars[0]["fetched_at"] = datetime(2026, 5, 16, 10, 0, tzinfo=ET)
    daily = validate_as_of_series(
        "AAPL", bars, as_of=as_of, prices_are_raw=True, allow_post_as_of_fetch=True
    )
    monthly = aggregate_settled_bars(daily, "monthly")
    assert [b.bar_date for b in monthly.bars] == [date(2026, 4, 30)]
    assert monthly.forming_observation is not None
    assert monthly.forming_observation.bar_date == date(2026, 5, 29)
    assert monthly.forming_observation.is_forming is True
    assert monthly.diagnostic.is_point_in_time is False
    assert monthly.cache_safe is False

    # Propagates adjustment_issues from parent
    bad_bars = [
        _daily_bar(date(2026, 4, 1), source="tiingo", fetched_at=datetime(2026, 4, 1, 19, 0, tzinfo=ET)),
        _daily_bar(date(2026, 4, 2), source="alpaca", fetched_at=datetime(2026, 4, 2, 19, 0, tzinfo=ET)),
    ]
    bad_daily = validate_as_of_series(
        "AAPL", bad_bars, as_of=as_of, prices_are_raw=True, require_coherent_basis=False
    )
    bad_monthly = aggregate_settled_bars(bad_daily, "monthly")
    assert "mixed_basis" in bad_monthly.diagnostic.adjustment_issues
    assert bad_monthly.diagnostic.basis_coherent is False
    assert bad_monthly.cache_safe is False


# ── Benchmark & bundle builders ──────────────────────────────────────────────

def test_build_benchmark_set_and_trend_input_bundle():
    as_of = datetime(2026, 3, 10, 20, 0, tzinfo=ET)
    bar = [_daily_bar(date(2026, 3, 10))]
    ok_spy = validate_as_of_series("SPY", bar, as_of=as_of, prices_are_raw=True)
    ok_aapl = validate_as_of_series("AAPL", bar, as_of=as_of, prices_are_raw=True)
    unav_sector = validate_as_of_series("UNKNOWN", [], as_of=as_of, prices_are_raw=True)

    bset = build_benchmark_set(ok_spy, unav_sector, ok_aapl, sector_name=None, sector_etf=None)
    assert isinstance(bset, BenchmarkSet)
    assert bset.market_available is True
    assert bset.sector_available is False
    assert bset.self_available is True

    bundle = build_trend_input_bundle(
        symbol="AAPL",
        horizon_preset="Quarterly",
        as_of=as_of,
        primary_series=(ok_aapl,),
        pullback_series=ok_aapl,
        trigger_series=ok_aapl,
        benchmarks=bset,
    )
    assert isinstance(bundle, TrendInputBundle)
    assert bundle.cache_safe is False  # sector benchmark unavailable

    ok_xlk = validate_as_of_series("XLK", bar, as_of=as_of, prices_are_raw=True)
    bset_all_ok = build_benchmark_set(ok_spy, ok_xlk, ok_aapl, sector_name="Technology", sector_etf="XLK")
    bundle_ok = build_trend_input_bundle(
        symbol="AAPL",
        horizon_preset="Quarterly",
        as_of=as_of,
        primary_series=(ok_aapl,),
        pullback_series=ok_aapl,
        trigger_series=ok_aapl,
        benchmarks=bset_all_ok,
    )
    assert bundle_ok.cache_safe is True


# ── bars_are_cache_safe & filter_settled_for_confidence ──────────────────────

def test_bars_are_cache_safe_strict_point_in_time_and_no_bypass():
    import inspect

    assert "allow_post_as_of_fetch" not in inspect.signature(bars_are_cache_safe).parameters
    assert "allow_post_as_of_fetch" not in inspect.signature(filter_settled_for_confidence).parameters

    as_of = datetime(2026, 3, 11, 15, 0, tzinfo=ET)
    clean_bars = [
        _daily_bar(date(2026, 3, 9)),
        _daily_bar(date(2026, 3, 10)),
    ]
    safe, reasons = bars_are_cache_safe(clean_bars, as_of=as_of, prices_are_raw=True)
    assert safe is True
    assert reasons == ()

    # Empty
    safe_e, reasons_e = bars_are_cache_safe([], as_of=as_of, prices_are_raw=True)
    assert safe_e is False
    assert reasons_e

    # Missing provenance
    no_prov = [_daily_bar(date(2026, 3, 10), include_provenance=False)]
    safe_np, reasons_np = bars_are_cache_safe(no_prov, as_of=as_of, prices_are_raw=True)
    assert safe_np is False
    assert "missing_provenance" in reasons_np

    safe_np_allowed, reasons_np_allowed = bars_are_cache_safe(
        no_prov, as_of=as_of, prices_are_raw=True, require_provenance=False
    )
    assert safe_np_allowed is True
    assert reasons_np_allowed == ()

    # Forming bar
    with_forming = clean_bars + [_daily_bar(date(2026, 3, 11), include_provenance=False)]
    safe_f, reasons_f = bars_are_cache_safe(with_forming, as_of=as_of, prices_are_raw=True)
    assert safe_f is False
    assert "forming_bar" in reasons_f

    # Standalone provisional row (no duplicate)
    with_prov = [_daily_bar(date(2026, 3, 10), fetched_at=datetime(2026, 3, 10, 15, 0, tzinfo=ET))]
    safe_p, reasons_p = bars_are_cache_safe(with_prov, as_of=as_of, prices_are_raw=True)
    assert safe_p is False
    assert "provisional_row" in reasons_p

    # Future bar
    with_fut = clean_bars + [_daily_bar(date(2026, 3, 12), fetched_at=datetime(2026, 3, 11, 14, 0, tzinfo=ET))]
    safe_fut, reasons_fut = bars_are_cache_safe(with_fut, as_of=as_of, prices_are_raw=True)
    assert safe_fut is False
    assert "future_bar" in reasons_fut

    # Late publication
    with_late = [
        _daily_bar(
            date(2026, 3, 10),
            fetched_at=datetime(2026, 3, 10, 19, 0, tzinfo=ET),
            published_at=datetime(2026, 3, 11, 16, 0, tzinfo=ET),
        )
    ]
    safe_late, reasons_late = bars_are_cache_safe(with_late, as_of=as_of, prices_are_raw=True)
    assert safe_late is False
    assert "late_publication" in reasons_late

    # Non-trading day
    with_ntd = clean_bars + [_daily_bar(date(2026, 3, 7))]
    safe_ntd, reasons_ntd = bars_are_cache_safe(with_ntd, as_of=as_of, prices_are_raw=True)
    assert safe_ntd is False
    assert "non_trading_day" in reasons_ntd

    # Duplicate bar
    with_dup = [_daily_bar(date(2026, 3, 10)), _daily_bar(date(2026, 3, 10))]
    safe_dup, reasons_dup = bars_are_cache_safe(with_dup, as_of=as_of, prices_are_raw=True)
    assert safe_dup is False
    assert "duplicate_bar" in reasons_dup

    # Adjustment issue
    with_adj = [
        _daily_bar(date(2026, 3, 9), source="tiingo"),
        _daily_bar(date(2026, 3, 10), source="alpaca"),
    ]
    safe_adj, reasons_adj = bars_are_cache_safe(with_adj, as_of=as_of, prices_are_raw=True)
    assert safe_adj is False
    assert "adjustment_issue" in reasons_adj
    assert "mixed_basis" in reasons_adj

    # Forming weekly bar stamped Monday or Friday
    for stamp in (date(2026, 3, 9), date(2026, 3, 13)):
        safe_wk, reasons_wk = bars_are_cache_safe(
            [_daily_bar(stamp, include_provenance=False)],
            as_of=as_of,
            prices_are_raw=True,
            timeframe="weekly",
        )
        assert safe_wk is False
        assert "forming_bar" in reasons_wk

    # Post-as-of fetch
    with_post = [_daily_bar(date(2026, 3, 10), fetched_at=datetime(2026, 3, 12, 10, 0, tzinfo=ET))]
    safe_post, reasons_post = bars_are_cache_safe(with_post, as_of=as_of, prices_are_raw=True)
    assert safe_post is False
    assert "fetched_after_as_of" in reasons_post

    # Rejects datetime for daily time
    with_dt = [_daily_bar(datetime(2026, 3, 10, 16, 0, tzinfo=ET))]  # type: ignore[arg-type]
    safe_dt, reasons_dt = bars_are_cache_safe(with_dt, as_of=as_of, prices_are_raw=True)
    assert safe_dt is False
    assert "invalid_timestamp" in reasons_dt


def test_filter_settled_for_confidence_sorts_preserves_dicts_and_blocks_bad_series():
    as_of = datetime(2026, 3, 11, 15, 0, tzinfo=ET)
    b_tue = _daily_bar(date(2026, 3, 10), close=101.0)
    b_mon = _daily_bar(date(2026, 3, 9), close=100.0)
    b_forming = _daily_bar(date(2026, 3, 11), include_provenance=False)
    b_future = _daily_bar(date(2026, 3, 12), include_provenance=False)
    raw_input = [b_tue, b_future, b_forming, b_mon]

    out = filter_settled_for_confidence(raw_input, as_of=as_of, prices_are_raw=True)
    assert len(out) == 2
    assert out[0] is b_mon
    assert out[1] is b_tue
    # Input untouched
    assert len(raw_input) == 4

    # Missing provenance returns [] when require_provenance=True
    np_input = [_daily_bar(date(2026, 3, 9), include_provenance=False)]
    assert filter_settled_for_confidence(np_input, as_of=as_of, prices_are_raw=True) == []
    assert len(
        filter_settled_for_confidence(
            np_input, as_of=as_of, prices_are_raw=True, require_provenance=False
        )
    ) == 1

    # Adjustment issue returns []
    bad_adj = [
        _daily_bar(date(2026, 3, 9), source="tiingo"),
        _daily_bar(date(2026, 3, 10), source="alpaca"),
    ]
    assert filter_settled_for_confidence(bad_adj, as_of=as_of, prices_are_raw=True) == []

    # Intraday ascending canonical sort by unix second
    t1 = datetime(2026, 3, 10, 14, 0, tzinfo=UTC)
    t2 = datetime(2026, 3, 10, 14, 5, tzinfo=UTC)
    i_as_of = datetime(2026, 3, 10, 14, 20, tzinfo=UTC)
    ib1 = _intraday_bar(int(t1.timestamp()), fetched_at=i_as_of)
    ib2 = _intraday_bar(t2, fetched_at=i_as_of)
    i_out = filter_settled_for_confidence(
        [ib2, ib1], as_of=i_as_of, prices_are_raw=False, timeframe="5min"
    )
    assert i_out == [ib1, ib2]
    assert i_out[0] is ib1 and i_out[1] is ib2

    # SQLite naive UTC fetched_at accepted; naive published_at rejected with ValueError
    naive_fetched = _daily_bar(date(2026, 3, 9), fetched_at=datetime(2026, 3, 9, 23, 0))
    s_sqlite = validate_as_of_series("AAPL", [naive_fetched], as_of=as_of, prices_are_raw=True)
    assert len(s_sqlite.bars) == 1
    assert s_sqlite.bars[0].fetched_at == datetime(2026, 3, 9, 23, 0, tzinfo=UTC)

    naive_pub = _daily_bar(
        date(2026, 3, 9),
        fetched_at=datetime(2026, 3, 9, 23, 0, tzinfo=UTC),
        published_at=datetime(2026, 3, 9, 22, 0),
    )
    with pytest.raises(ValueError):
        validate_as_of_series("AAPL", [naive_pub], as_of=as_of, prices_are_raw=True)
