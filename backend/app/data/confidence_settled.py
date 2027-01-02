"""The confidence-cache write that refuses unsettled bars.

It lives outside ``confidence_cache`` because that file is hashed whole by
``config/verdict_files.lock.json``. No lock member may import this module.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from app.data import confidence_cache

logger = logging.getLogger(__name__)


async def set_cached_if_settled(
    key: str,
    value: dict,
    *,
    bars: list[dict],
    as_of: datetime,
    prices_are_raw: bool,
    timeframe: str = "daily",
    bars_generation: int | None = None,
    settle_lag: timedelta = timedelta(hours=2),
    feed_lag_seconds: int = 0,
    require_provenance: bool = True,
    verified_seam: dict | None = None,
) -> bool:
    """Write ``value`` under ``key`` only when ``bars`` is strictly point-in-time
    and settled (no ``allow_post_as_of_fetch`` bypass). Returns ``True`` if written,
    ``False`` if refused (leaving both memory and SQLite untouched)."""
    from app.scoring.trend_assessment import bars_are_cache_safe

    safe, blockers = bars_are_cache_safe(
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
        logger.debug(
            "confidence_cache: refused write for key %s (blockers=%s)",
            key, blockers,
        )
        return False
    await confidence_cache.set_cached(key, value, bars_generation=bars_generation)
    return True
