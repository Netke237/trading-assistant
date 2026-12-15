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
from datetime import date, timedelta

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
