"""Pure helpers over a stored scan result (MOBILE-P2-SCAN-JOBS T1).

They read the unmodified `persisted_result(...)` dict a job stores and compute
nothing new: counts of the statuses already on the candidates, the regime label
already on them, and whether the result is from an earlier New York trading day.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

_NY = ZoneInfo("America/New_York")
STATUS_KEYS = ("PASS", "CAUTION", "REJECT")
# The status a candidate card carries per scan mode: the options trade card's
# final (post-gate) verdict, the stock position card's stock_status.
_STATUS_FIELD = {"options": "finalStatus", "stocks": "stock_status"}


def _candidates(result) -> list:
    cands = result.get("candidates") if isinstance(result, dict) else None
    return [c for c in cands if isinstance(c, dict)] if isinstance(cands, list) else []


def candidate_status_counts(result, mode: str) -> dict[str, int]:
    """PASS/CAUTION/REJECT counts; an unknown or missing status counts nowhere."""
    field = _STATUS_FIELD.get(mode, "finalStatus")
    counts = {k: 0 for k in STATUS_KEYS}
    for card in _candidates(result):
        status = card.get(field)
        if status in counts:
            counts[status] += 1
    return counts


def derive_regime(result) -> str | None:
    """The most common `sentiment.state` among candidates (ties: alphabetical), else None."""
    states = Counter()
    for card in _candidates(result):
        sentiment = card.get("sentiment")
        state = sentiment.get("state") if isinstance(sentiment, dict) else None
        if isinstance(state, str) and state:
            states[state] += 1
    if not states:
        return None
    top = max(states.values())
    return sorted(s for s, n in states.items() if n == top)[0]


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)   # SQLite returns naive UTC


def is_stale(finished_at: datetime | None, *, now: datetime | None = None) -> bool:
    """True when the result finished on an earlier New York calendar date than `now`."""
    if finished_at is None:
        return False
    now = _aware(now) if now is not None else datetime.now(timezone.utc)
    return _aware(finished_at).astimezone(_NY).date() < now.astimezone(_NY).date()
