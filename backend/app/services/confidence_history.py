"""Which bars the Options confidence input uses (OPTIONS-CONFIDENCE-NIGHTLY, #852).

The one place that says it, for every writer of an Options confidence value.
``compute_confidence`` cuts its input to the last ``max_bars`` rows, so every
caller that loads at least that many gets the same result.

Complete-history rule: an Options confidence is cached only when its input has at
least that horizon's ``max_bars`` rows. With fewer it is still computed and shown,
but recomputed next time: ``historical_store.get_bars`` never backfills before the
first stored row, so a short stored history must not be pinned for the cache TTL.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta

from app.scoring.signal_confidence import load_backtest_cfg

_HORIZONS = ("intraday", "swing", "position")


def _max_bars(horizon: str) -> int:
    bt = load_backtest_cfg(horizon)
    # The same expression compute_confidence truncates with.
    return int(float(bt["history_years"]) * 252) + int(bt["n_days"])


def window_start(horizon: str, end: date) -> date:
    """The first date to load so that ``horizon`` gets ``max_bars`` rows up to ``end``."""
    # Trading days to calendar days, plus a month of slack.
    return end - timedelta(days=math.ceil(_max_bars(horizon) * 365 / 252) + 30)


def widest_window_start(end: date) -> date:
    """``window_start`` for whichever horizon reaches furthest back."""
    return min(window_start(h, end) for h in _HORIZONS)


def has_complete_history(horizon: str, bars: list[dict]) -> bool:
    return len(bars) >= _max_bars(horizon)


def has_complete_settled_history(
    horizon: str,
    bars: list[dict],
    *,
    as_of: datetime,
    prices_are_raw: bool,
    timeframe: str = "daily",
    settle_lag: timedelta = timedelta(hours=2),
    feed_lag_seconds: int = 0,
    require_provenance: bool = True,
    verified_seam: dict | None = None,
) -> bool:
    """Strict point-in-time complete-history check for settled bars only.

    Returns True iff ``bars_are_cache_safe`` passes (no forming, provisional,
    future, late, invalid, incoherent, or — when ``require_provenance=True`` —
    provenance-missing bars) AND at least ``_max_bars(horizon)`` settled bars
    survive ``filter_settled_for_confidence``.
    """
    from app.scoring.trend_assessment import (
        bars_are_cache_safe,
        filter_settled_for_confidence,
    )

    safe, _ = bars_are_cache_safe(
        bars,
        as_of=as_of,
        prices_are_raw=prices_are_raw,
        timeframe=timeframe,
        settle_lag=settle_lag,
        feed_lag_seconds=feed_lag_seconds,
        require_provenance=require_provenance,
        verified_seam=verified_seam,
    )
    if not safe:
        return False
    settled = filter_settled_for_confidence(
        bars,
        as_of=as_of,
        prices_are_raw=prices_are_raw,
        timeframe=timeframe,
        settle_lag=settle_lag,
        feed_lag_seconds=feed_lag_seconds,
        require_provenance=require_provenance,
        verified_seam=verified_seam,
    )
    return len(settled) >= _max_bars(horizon)
