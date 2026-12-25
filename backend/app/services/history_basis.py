"""Pure verified-seam checks, stale-basis rules, and event-loop-local serialization of history writers."""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
from dataclasses import dataclass
from datetime import date, datetime, timezone
from weakref import WeakKeyDictionary, WeakValueDictionary

from app.services.scheduling_tz import MARKET_TZ

_locks = WeakKeyDictionary()


def history_lock(symbol: str) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    locks = _locks.setdefault(loop, WeakValueDictionary())
    lock = locks.get(symbol)
    if lock is None:
        lock = asyncio.Lock()
        locks[symbol] = lock
    return lock


def seam_signature(left, right) -> str:
    def values(row):
        fetched = row[6]
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=timezone.utc)
        return [row[0].isoformat(), float(row[1]), float(row[2]), row[5],
                fetched.astimezone(timezone.utc).isoformat()]
    return hashlib.sha256(json.dumps([values(left), values(right)], separators=(",", ":")).encode()).hexdigest()


def verified_boundary(rows, seam: dict | None) -> int | None:
    """Return the right-hand row index of the exact recorded source boundary."""
    if (not seam or not seam.get("seam_date") or not seam.get("seam_signature")
            or seam.get("old_source") not in {"tiingo", "yfinance"}):
        return None
    boundary = next((i for i, row in enumerate(rows) if row[0] == seam["seam_date"]), None)
    if boundary is None or boundary == 0:
        return None
    for i, row in enumerate(rows):
        expected = seam["old_source"] if i < boundary else "alpaca"
        if row[5] != expected or row[2] is None or row[6] is None:
            return None
        factor = float(row[2])
        if not math.isfinite(factor) or factor <= 0:
            return None
    if seam_signature(rows[boundary - 1], rows[boundary]) != seam["seam_signature"]:
        return None
    return boundary


# ── Stale adjustment factors (TRADING-REVIEW-PHASE-C T3) ─────────────────────
#
# ``adj_factor`` is the provider's adjClose/close AS OF THE FETCH DATE, so rows stored in
# earlier fetch batches keep the factor they had then. No single signature catches every
# stale series, so a symbol is flagged if any rule holds:
#   jump              adjusted close moves > _JUMP_THRESHOLD close-to-close (missed split,
#                     or a real crash — re-fetching a real crash is harmless)
#   pre_action_fetch  a row was fetched (ET date) before a later row's dividend/split date
#   batch_step        consecutive rows from different fetch dates differ in factor
#   mixed_basis       NULL-factor rows next to factored rows, or more than one source
# Residual (not detectable): a dividend-only staleness on a yfinance-only or Alpaca-sourced
# series between nightly refreshes; its effect is about one dividend.

_JUMP_THRESHOLD = 0.40
_FACTOR_STEP_TOL = 1e-4


@dataclass(frozen=True)
class StaleReport:
    reasons: list[str]   # subset of jump, pre_action_fetch, batch_step, mixed_basis
    earliest: date       # earliest stored date that may be on a stale basis


def _f(x) -> float | None:
    return float(x) if x is not None else None


def _as_utc(dt: datetime) -> datetime:
    """Normalise a stored ``fetched_at``: SQLite hands back the UTC wall clock naive,
    PostgreSQL an aware value."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _fetch_date(fetched_at: datetime) -> date:
    """The market (ET) date of a stored ``fetched_at``."""
    return _as_utc(fetched_at).astimezone(MARKET_TZ).date()


def stale_reasons(rows, verified_seam: dict | None = None) -> StaleReport | None:
    """Pure stale-basis rules over one symbol's stored rows, ordered by date.

    Each row is ``(date, close, adj_factor, split_factor, div_cash, source, fetched_at)``
    with raw ``close``. A verified seam exempts only its exact source partition
    and that boundary's batch step. Returns None when no rule holds.
    """
    rows = list(rows)
    if not rows:
        return None
    boundary = verified_boundary(rows, verified_seam)
    first = rows[0][0]
    flagged: dict[str, date] = {}

    def _flag(reason: str, d: date) -> None:
        if reason not in flagged or d < flagged[reason]:
            flagged[reason] = d

    # (b) the latest dividend/split date; any earlier row fetched before it is stale.
    action_dates = [
        r[0] for r in rows
        if (r[4] is not None and float(r[4]) != 0.0)
        or (r[3] is not None and float(r[3]) != 1.0)
    ]
    if action_dates:
        last_action = max(action_dates)
        for r in rows:
            if r[0] < last_action and r[6] is not None and _fetch_date(r[6]) < last_action:
                _flag("pre_action_fetch", r[0])
                break  # rows are date-ordered: the first hit is the earliest

    # (d) more than one source.
    if boundary is None and len({r[5] for r in rows if r[5] is not None}) > 1:
        _flag("mixed_basis", first)

    for index, (prev, nxt) in enumerate(zip(rows, rows[1:]), start=1):
        p_adj, n_adj = _f(prev[2]), _f(nxt[2])
        # (a) unexplained jump in the adjusted close.
        p_close = float(prev[1]) * (p_adj if p_adj is not None else 1.0)
        n_close = float(nxt[1]) * (n_adj if n_adj is not None else 1.0)
        if p_close > 0 and abs(n_close / p_close - 1.0) > _JUMP_THRESHOLD:
            _flag("jump", first)
        # (d) NULL-factor row next to a factored row.
        if (p_adj is None) != (n_adj is None):
            _flag("mixed_basis", first)
        # (c) factor step at a fetch-batch boundary.
        if (
            index != boundary
            and p_adj is not None and n_adj is not None and p_adj != 0
            and prev[6] is not None and nxt[6] is not None
            and _fetch_date(prev[6]) != _fetch_date(nxt[6])
            and abs(n_adj / p_adj - 1.0) > _FACTOR_STEP_TOL
        ):
            _flag("batch_step", first)

    if not flagged:
        return None
    order = ("jump", "pre_action_fetch", "batch_step", "mixed_basis")
    return StaleReport(
        reasons=[r for r in order if r in flagged],
        earliest=min(flagged.values()),
    )
