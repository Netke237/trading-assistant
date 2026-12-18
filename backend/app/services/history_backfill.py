"""Stage a whole retained symbol on a coherent adjusted basis, then commit atomically.

``update_history`` classifies the symbol once, inside its ``history_lock`` and its one
transaction, before anything is written (``history_incremental.classify_nightly_symbol``,
plan ``docs/superpowers/plans/2026-10-19-history-incremental-nightly-plan.md`` 2.2-2.6), and
takes the matching branch:

- ``SUFFIX_ONLY``: tonight's Alpaca bars only; the stored prefix stays byte-identical.
- ``RESCALE``: every prefix ``adj_factor`` times Alpaca's ratio ``r_A`` (8 dp, half-even),
  those rows' ``fetched_at`` = now, tonight's suffix; F (``floor_checked_at``) unchanged.
- ``CONFIRM`` / ``REVALIDATE`` / ``FULL``: the full prefix path (the code before this phase).
  ``CONFIRM`` / ``REVALIDATE`` with no usable provider reply are written ``SUFFIX_ONLY``.
- Single-provider symbols: ``SINGLE_PROVIDER_CURRENT`` (nothing), the anchored recent window
  (Tiingo basis only, 2.6 steps 3-5) or the full window (``_single_provider_locked``).

A single-provider symbol, or an Alpaca-basis symbol with no seam, first tries to rejoin the
normal group from its stored history (``history_incremental.reseam_from_stored``, live-fixes
plan 5.1; action ``RESEAM``, no provider request, whatever ``tiingo_allowed`` says); when it is
not eligible, or the write fails the ``stale_reasons`` gate, it takes its path below unchanged.

A single-provider symbol that is not eligible may be retried last in the nightly's second pass
(``rejoin_single_provider``, live-fixes plan 5.2): the full prefix path with Tiingo only; success
writes as above with the basis cleared, any refusal leaves rows and state untouched.

An Alpaca-basis symbol's reply first gets back the stored days it omits
(``history_incremental.carry_omitted_days``, live-fixes plan 4.3), so classification and every
write see them.

``tiingo_allowed=False`` (pass 1 of the nightly, 2.7) writes nothing and returns
``action="deferred"`` whenever the classification needs a Tiingo request.
"""
from __future__ import annotations

import asyncio
import logging
import math
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal

from sqlalchemy import bindparam, select, update

from app.database import AsyncSessionLocal
from app.models.ohlcv_daily import OhlcvDailyModel as M, OhlcvHistoryStateModel as State
from app.services import historical_store as hs
from app.services import history_incremental as hi
from app.services.bars_changed import notify_bars_changed
from app.services.history_basis import history_lock, seam_signature
from app.services.history_gap_detector import detect_history_gaps

logger = logging.getLogger(__name__)
K = hi.NightlyKind


class HistorySeamMismatch(ValueError):
    def __init__(self, message: str, ratio: float | None = None):
        super().__init__(message)
        self.ratio = ratio


class SingleProviderRefused(ValueError):
    """Every single-provider candidate was refused; rows and state are untouched."""


@dataclass(frozen=True)
class HistoryUpdateResult:
    stored: int
    backfilled: bool
    floor_reached: bool
    provider: str | None = None
    # The executed ``NightlyAction.kind`` value, or "deferred" (tiingo_allowed=False and the
    # classification needs Tiingo; nothing written). ``reason``: the classifier's reason;
    # "confirm_retry" / "revalidate_no_reply" for a CONFIRM / REVALIDATE written SUFFIX_ONLY;
    # for "deferred", the deferred kind's value.
    action: str | None = None
    reason: str | None = None
    # Copied from the executed ``NightlyAction`` on the kept-prefix (SUFFIX_ONLY / RESCALE)
    # path, so the nightly selects tonight's revalidations from its own pass-1 results.
    revalidation_due: bool = False
    prefix_age_days: int | None = None
    # Stored days the Alpaca reply omitted that this write carried over.
    omitted_days_carried: int = 0


@dataclass(frozen=True)
class RebuildResult:
    provider: str
    rows_before: int
    rows_after: int
    first_date_before: date | None
    first_date_after: date
    last_date_after: date
    backfilled: bool
    floor_reached: bool


_MAX_GAP = timedelta(days=7)
_IDENTITY_DATES = 5
_IDENTITY_TOLERANCE = Decimal("0.005")


_PRICE_FIELDS = ("open", "high", "low", "close")


def _unfinalized_latest_day(now) -> date:
    """The one date whose bar may still be unfinished at ``now``: the latest settled weekday
    (the ET date of ``last_settle_boundary``). The nightly runs at 20:00 ET, two hours after
    that day settles, and Yahoo has not finished its daily bar by then (#574)."""
    return hs.last_settle_boundary(now).astimezone(hs.MARKET_TZ).date()


def _validated(bars, start, end):
    """The reply's settled in-window bars by date; any invalid bar rejects the whole reply.

    One exception (#574): the reply's latest bar, dated ``_unfinalized_latest_day``, with
    only invalid price fields (``adj_factor`` and source valid), is not final yet. It is
    left out and logged, still counts for the duplicate and mixed-source checks, and is
    fetched again by a later run, where it is no longer the latest and so is strict again.
    """
    now = hs._utcnow()
    latest = _unfinalized_latest_day(now)
    out = {}
    unfinished = None          # (date, first invalid price field, bar)
    for bar in bars or []:
        d = hs._bar_date(bar)
        if not start <= d <= end or not hs.is_settled(d, now):
            continue
        if d in out or (unfinished is not None and unfinished[0] == d):
            raise HistorySeamMismatch("duplicate provider date")
        bad = None
        for field in ("open", "high", "low", "close", "adj_factor"):
            value = float(bar.get(field) or 0)
            if not math.isfinite(value) or value <= 0:
                if d != latest or field not in _PRICE_FIELDS:
                    raise HistorySeamMismatch(f"invalid {field} on {d}")
                bad = bad or field
        if bar.get("source") not in {"alpaca", "tiingo", "yfinance"}:
            raise HistorySeamMismatch("unknown adjustment basis")
        if bad is not None:
            unfinished = (d, bad, bar)
            continue
        out[d] = bar
    sources = {b["source"] for b in out.values()}
    if unfinished is not None:
        sources.add(unfinished[2]["source"])
    if len(sources) > 1:
        raise HistorySeamMismatch("provider reply mixes sources")
    if unfinished is not None:
        d, field, bar = unfinished
        if any(other > d for other in out):
            raise HistorySeamMismatch(f"invalid {field} on {d}")
        logger.warning("history: %s bar for %s is not final yet (invalid %s); "
                       "left out until a later run", bar["source"], d, field)
    return dict(sorted(out.items()))


def _carried_days(symbol, alpaca_bars, stored, start, end, params) -> list[dict]:
    """The bars to add to an Alpaca reply for the stored days it omits (logged)."""
    try:
        current = _validated(alpaca_bars, start, end)
    except (ValueError, KeyError, TypeError):   # the classifier rejects this reply
        return []
    if any(b["source"] != "alpaca" for b in current.values()):
        return []
    carried = hi.carry_omitted_days(stored, current, params)
    if carried:
        logger.warning("history: %s Alpaca reply omits %d stored day(s), carried over: %s",
                       symbol, len(carried), ", ".join(b["time"] for b in carried))
    return carried


async def _fetch_fallback(symbol, start, end, accept=None, providers=("tiingo", "yfinance")):
    """Skip Alpaca; a rejected Tiingo window proceeds to adjusted yfinance (``providers`` can
    leave the later ones out: the Tiingo-prefix retry asks Tiingo only)."""
    from app.data.tiingo import fetch_historical_candles
    last_error = None
    for provider in providers:
        try:
            if provider == "tiingo":
                bars = await fetch_historical_candles(symbol, start,
                                              end + timedelta(days=1), strict_adjustments=True)
            else:
                bars = await asyncio.to_thread(hs._yfinance_fetch, symbol, start,
                                              end + timedelta(days=1))
            candidate = _validated(bars, start, end)
            if not candidate:
                continue
            if accept is not None:
                accept(candidate)
            return list(candidate.values())
        except Exception as exc:
            last_error = exc
            logger.warning("history: %s window rejected for %s: %s", provider, symbol, exc)
    if isinstance(last_error, HistorySeamMismatch):
        raise last_error
    return []


def _dec(value) -> Decimal:
    return Decimal(str(value))


def _seam_check(current: dict, older_required: set):
    """The full prefix path's acceptance test for an older-prefix candidate (``date -> bar``)
    against tonight's Alpaca bars ``current``: five shared dates, each adjusted close within
    0.5 % of Alpaca's, and every stored older settled date present."""
    def accept(candidate):
        common = sorted(set(candidate) & set(current))
        if len(common) < 5:
            raise HistorySeamMismatch("fewer than five shared dates")
        for d in common:
            adjusted = Decimal(str(candidate[d]["close"])) * Decimal(str(candidate[d]["adj_factor"]))
            reference = Decimal(str(current[d]["close"])) * Decimal(str(current[d]["adj_factor"]))
            ratio = adjusted / reference
            if abs(ratio - 1) > Decimal("0.005"):
                raise HistorySeamMismatch(f"adjusted seam differs on {d}", float(ratio))
        if not older_required <= set(candidate):
            raise HistorySeamMismatch("fallback omits existing older dates")
    return accept


async def _single_provider_locked(db, symbol, start, end, providers) -> RebuildResult:
    """Replace the whole window from one provider; any refusal leaves rows and state untouched."""
    from app.data.tiingo import fetch_historical_candles
    existing = [(r.date, r.close, r.adj_factor, r.source) for r in (await db.execute(select(M).where(
        M.symbol == symbol, M.date >= start, M.date <= end).order_by(M.date))).scalars().all()]
    required = {d for d, *_ in existing if hs.is_settled(d, hs._utcnow())}
    reasons = []
    for provider in providers:
        try:
            if provider == "tiingo":
                bars = await fetch_historical_candles(symbol, start, end + timedelta(days=1),
                                                      strict_adjustments=True)
            else:
                bars = await asyncio.to_thread(hs._yfinance_fetch, symbol, start,
                                               end + timedelta(days=1))
            candidate = _validated(bars, start, end)
            if not candidate:
                raise ValueError("no settled bars in the window")
            if any(b["source"] != provider for b in candidate.values()):
                raise ValueError("reply is not from the requested provider")
            dates = list(candidate)
            for a, b in zip(dates, dates[1:]):
                if b - a > _MAX_GAP:
                    raise ValueError(f"internal gap {a} to {b}")
            cal_gaps = detect_history_gaps(symbol, set(dates), start=dates[0], end=dates[-1])
            if cal_gaps:
                logger.warning(
                    "history: %s candidate from %s has %d missing NYSE trading day(s) (sample: %s)",
                    symbol,
                    provider,
                    len(cal_gaps),
                    [d.isoformat() for d in cal_gaps[:5]],
                )
            shared = [row for row in existing if row[3] != provider and row[0] in candidate]
            for d, close, factor, source in shared[-_IDENTITY_DATES:]:
                bar = candidate[d]
                if provider == "tiingo" and source in {"alpaca", "tiingo"}:
                    ratio = _dec(bar["close"]) / _dec(close)
                else:
                    ratio = (_dec(bar["close"]) * _dec(bar["adj_factor"])) / (_dec(close) * _dec(factor or 1))
                if abs(ratio - 1) > _IDENTITY_TOLERANCE:
                    raise ValueError(f"close differs from stored {source} on {d} (ratio {float(ratio):.4f})")
            if not required <= set(candidate):
                raise ValueError("reply omits existing stored dates")
            stored = await hs._store_bars(symbol, list(candidate.values()), db)
            if stored != set(candidate):
                raise ValueError("not every candidate date was stored")
            state = await db.get(State, symbol)
            if state is None:
                state = State(symbol=symbol)
                db.add(state)
            now = hs._utcnow()
            state.basis_provider, state.basis_rebuilt_at = provider, now
            state.window_verified_through, state.window_verified_at = dates[-1], now
            state.seam_date = state.old_source = state.seam_signature = None
            state.floor_requested_start = start
            state.floor_date, state.floor_provider = dates[0], provider
            state.floor_checked_at = now
            await db.commit()
        except Exception as exc:
            await db.rollback()
            reasons.append(f"{provider}: {exc}")
            logger.warning("history: single-provider %s refused for %s: %s", provider, symbol, exc)
            continue
        notify_bars_changed(symbol)
        first_before = existing[0][0] if existing else None
        return RebuildResult(
            provider=provider, rows_before=len(existing), rows_after=len(candidate),
            first_date_before=first_before, first_date_after=dates[0], last_date_after=dates[-1],
            backfilled=first_before is None or dates[0] < first_before,
            floor_reached=dates[0] > start + timedelta(days=7),
        )
    raise SingleProviderRefused("; ".join(reasons))


async def rebuild_single_provider(symbol: str, start: date, end: date) -> RebuildResult:
    """Rebuild a symbol's window from Tiingo, or yfinance if Tiingo is refused."""
    async with history_lock(symbol):
        async with AsyncSessionLocal() as db:
            return await _single_provider_locked(db, symbol, start, end, ("tiingo", "yfinance"))


# ── Incremental branches (HISTORY-INCREMENTAL-NIGHTLY B2) ───────────────────

_Q8 = Decimal("0.00000001")                 # Numeric(12, 8): the stored adj_factor precision
_TIINGO_KINDS = {K.FULL, K.CONFIRM, K.REVALIDATE}
_RETRY_AS_SUFFIX = {K.CONFIRM: "confirm_retry", K.REVALIDATE: "revalidate_no_reply"}


def _rescaled(factor, ratio) -> Decimal:
    """``factor`` x ``ratio`` at the stored 8-dp precision, rounded half-even."""
    return (Decimal(str(factor)) * Decimal(str(ratio))).quantize(_Q8, rounding=ROUND_HALF_EVEN)


def _row_tuples(rows) -> list[tuple]:
    """Stored rows in the ``stale_reasons`` tuple shape the classifier reads."""
    return [(r.date, r.close, r.adj_factor, r.split_factor, r.div_cash, r.source, r.fetched_at)
            for r in rows]


def _first_after_floor(rows, start: date) -> bool:
    """``floor_reached`` for a write that fetched no prefix: the stored series starts more
    than a week after ``start`` (what the full path reports from the same provider floor)."""
    return bool(rows) and rows[0][0] > start + timedelta(days=7)


def _deferred(action: hi.NightlyAction) -> HistoryUpdateResult:
    return HistoryUpdateResult(stored=0, backfilled=False, floor_reached=False,
                               action="deferred", reason=action.kind.value)


async def _rescale_rows(db, symbol: str, rows, ratio, now) -> None:
    """Multiply each ``(date, adj_factor)`` row's stored factor by ``ratio``; its
    ``fetched_at`` becomes ``now``. No commit: part of the caller's transaction."""
    if not rows:
        return
    if any(factor is None for _, factor in rows):
        raise ValueError("a row to rescale has no adj_factor")
    table = M.__table__
    stmt = (update(table)
            .where(table.c.symbol == bindparam("b_symbol"), table.c.date == bindparam("b_date"))
            .values(adj_factor=bindparam("b_factor"), fetched_at=bindparam("b_fetched")))
    await db.execute(stmt, [{"b_symbol": symbol, "b_date": d, "b_factor": _rescaled(factor, ratio),
                             "b_fetched": now} for d, factor in rows])


async def _seam_signature_now(db, symbol: str, last_prefix: date, seam: date) -> str:
    """The seam signature over the stored pair (last prefix row, seam row), read back after
    the write exactly as the full path reads it."""
    pair = (await db.execute(select(M.date, M.close, M.adj_factor, M.split_factor,
        M.div_cash, M.source, M.fetched_at).where(
        M.symbol == symbol, M.date.in_([last_prefix, seam])
    ).order_by(M.date))).all()
    return seam_signature(*pair)


async def _write_kept_prefix(db, symbol: str, start: date, end: date, state, rows, alpaca_bars, *,
                             ratio=None, action: str, reason: str, revalidation_due: bool = False,
                             prefix_age_days: int | None = None) -> HistoryUpdateResult:
    """``SUFFIX_ONLY`` (``ratio`` None) and ``RESCALE`` (plan 2.3, 2.4).

    The verified stored prefix is kept: untouched (raw, factor, ``fetched_at``), or every
    prefix factor times ``ratio`` with ``fetched_at`` = now. Tonight's Alpaca suffix is
    written, the seam signature recomputed; seam, old source and floor fields (F) stay.
    One commit, then ``notify_bars_changed``.
    """
    current = _validated(alpaca_bars, start, end)
    seam = min(current)
    if seam != state.seam_date:
        raise HistorySeamMismatch("seam moved since classification")
    prefix = [(r[0], r[2]) for r in rows if r[0] < seam]
    if not prefix:
        raise HistorySeamMismatch("no stored prefix to keep")
    now = hs._utcnow()
    retained = {r[0] for r in rows if r[0] >= seam and hs.is_settled(r[0], now)}
    if not retained <= set(current):
        raise HistorySeamMismatch("current suffix omits existing retained dates")
    if ratio is not None:
        await _rescale_rows(db, symbol, prefix, ratio, now)
    stored = await hs._store_bars(symbol, list(current.values()), db)
    if stored != set(current):
        raise HistorySeamMismatch("not every staged date was stored")
    state.seam_signature = await _seam_signature_now(db, symbol, prefix[-1][0], seam)
    await db.commit()
    notify_bars_changed(symbol)
    return HistoryUpdateResult(stored=len(stored), backfilled=False,
                               floor_reached=_first_after_floor(rows, start),
                               action=action, reason=reason, revalidation_due=revalidation_due,
                               prefix_age_days=prefix_age_days)


class SeamSeriesRefused(ValueError):
    """``_commit_seam_series`` rolled back: the written series failed ``stale_reasons``."""


# What a seam series must not show: the rows from one provider before the seam and Alpaca's
# from it on are one coherent basis only when none of these rules fires (``jump`` is a price
# rule that a real crash also trips, and is not part of the coherence gate).
_SEAM_BLOCKING = frozenset({"pre_action_fetch", "batch_step", "mixed_basis"})


async def _commit_seam_series(db, symbol: str, state, current: dict, *, last_prefix: date,
                              old_source: str, floor_date, floor_provider, floor_requested_start,
                              floor_checked_at, prefix_bars=()) -> set[date]:
    """Write Alpaca's ``current`` as the series from its seam on, put the symbol on the normal
    (basis-free) Alpaca-suffix footing, and commit (plan 5.1; the Tiingo-prefix retry reuses it).

    ``prefix_bars``: older bars to write first (none when the stored rows before the seam are
    kept byte-identical). The state row is set to: ``basis_provider`` / ``basis_rebuilt_at``
    cleared, ``seam_date`` = ``min(current)``, ``old_source``, ``seam_signature`` over the stored
    pair (``last_prefix``, seam) read back after the write, the floor fields and
    ``floor_checked_at`` as given, the window anchor cleared. Before the commit ``stale_reasons``
    runs over every stored row of the symbol with the new seam record; any of
    ``_SEAM_BLOCKING`` (or a partial write) rolls everything back and raises
    ``SeamSeriesRefused`` with rows and state as they were. Notifies after the commit.
    """
    seam = min(current)
    try:
        stored = await hs._store_bars(symbol, list(prefix_bars), db)
        stored |= await hs._store_bars(symbol, list(current.values()), db)
        if stored != set(current) | {hs._bar_date(b) for b in prefix_bars}:
            raise SeamSeriesRefused("not every staged date was stored")
        state.basis_provider = state.basis_rebuilt_at = None
        state.seam_date, state.old_source = seam, old_source
        state.floor_date, state.floor_provider = floor_date, floor_provider
        state.floor_requested_start, state.floor_checked_at = floor_requested_start, floor_checked_at
        state.window_verified_through = state.window_verified_at = None
        state.seam_signature = await _seam_signature_now(db, symbol, last_prefix, seam)
        report = hs.stale_reasons((await db.execute(select(
            M.date, M.close, M.adj_factor, M.split_factor, M.div_cash, M.source, M.fetched_at
        ).where(M.symbol == symbol).order_by(M.date))).all(), state.verified_seam())
        if report is not None and _SEAM_BLOCKING & set(report.reasons):
            raise SeamSeriesRefused("stale series: " + ", ".join(report.reasons))
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    notify_bars_changed(symbol)
    return stored


async def _reseam_from_stored(db, symbol: str, start: date, rows, alpaca_bars,
                              decision: hi.ReseamDecision, end: date) -> HistoryUpdateResult | None:
    """Plan 5.1: the symbol rejoins the normal group from its stored history, no provider
    request. The older rows stay byte-identical (raw, factor, ``fetched_at``); Alpaca's bars from
    the seam on replace the rest. None when the gate refused and rolled back: the caller reloads
    what the rollback expired and takes the symbol's own path."""
    current = _validated(alpaca_bars, start, end)
    seam = decision.seam
    if min(current) != seam:
        return None
    state = await db.get(State, symbol)
    last_prefix = max(r[0] for r in rows if r[0] < seam)
    try:
        stored = await _commit_seam_series(
            db, symbol, state, current, last_prefix=last_prefix, old_source=decision.old_source,
            floor_date=decision.floor_date, floor_provider=decision.floor_provider,
            floor_requested_start=decision.floor_requested_start,
            floor_checked_at=decision.verified_at)
    except SeamSeriesRefused as refused:
        logger.warning("history: %s not returned to the normal group from stored history: %s",
                       symbol, refused)
        return None
    return HistoryUpdateResult(stored=len(stored), backfilled=False,
                               floor_reached=_first_after_floor(rows, start), provider=None,
                               action=hi.RESEAM_ACTION, reason=hi.RESEAM_REASON)


class RejoinRefused(ValueError):
    """The Tiingo-prefix retry did not rejoin the symbol; rows and state are untouched."""


async def _rejoin_locked(db, symbol: str, start: date, end: date,
                         alpaca_bars) -> HistoryUpdateResult:
    """The body of ``rejoin_single_provider``, inside the lock and one session."""
    existing = (await db.execute(select(M).where(
        M.symbol == symbol, M.date >= start, M.date <= end).order_by(M.date))).scalars().all()
    state = await db.get(State, symbol)
    if state is None or state.basis_provider not in {"tiingo", "yfinance"}:
        raise RejoinRefused("not a single-provider symbol")
    try:
        current = _validated(alpaca_bars, start, end)
    except (ValueError, KeyError, TypeError) as exc:    # HistorySeamMismatch is a ValueError
        raise RejoinRefused(f"invalid Alpaca reply: {exc}") from exc
    if not current or any(b["source"] != "alpaca" for b in current.values()):
        raise RejoinRefused("no usable Alpaca reply")
    if len(current) < 5:
        raise RejoinRefused("fewer than five settled Alpaca overlap dates")
    now = hs._utcnow()
    seam = min(current)
    required = {r.date for r in existing if hs.is_settled(r.date, now)}
    # Settled stored dates from the seam on must all be in Alpaca's reply: checked before any
    # request, since it does not depend on the prefix.
    if not {d for d in required if d >= seam} <= set(current):
        raise RejoinRefused("current suffix omits existing retained dates")
    older_required = {d for d in required if d < seam}
    overlap_end = list(current)[4]
    reply = await _fetch_fallback(symbol, start, overlap_end, _seam_check(current, older_required),
                                  providers=("tiingo",))
    if not reply:
        raise RejoinRefused("no usable Tiingo prefix reply")
    fallback = _validated(reply, start, overlap_end)    # the reply passed the seam check in the fetch
    if any(b["source"] != "tiingo" for b in fallback.values()):
        raise RejoinRefused("prefix reply is not from Tiingo")
    old = {d: b for d, b in fallback.items() if d < seam}
    if not old:
        raise RejoinRefused("Tiingo has no bars before the seam")
    stored = await _commit_seam_series(
        db, symbol, state, current, last_prefix=max(old), old_source="tiingo",
        floor_date=min(fallback), floor_provider="tiingo", floor_requested_start=start,
        floor_checked_at=now, prefix_bars=list(old.values()))
    return HistoryUpdateResult(
        stored=len(stored), backfilled=bool(required and min(old) < min(required)),
        floor_reached=min(fallback) > start + timedelta(days=7), provider=None,
        action=hi.REJOIN_ACTION, reason=hi.REJOIN_REASON)


async def rejoin_single_provider(symbol: str, start: date, end: date,
                                 alpaca_bars) -> HistoryUpdateResult:
    """Plan 5.2: a single-provider symbol tries to rejoin the normal Alpaca-suffix group by
    fetching an older prefix from Tiingo only (never yfinance).

    The full prefix path of ``update_history``: Tiingo over ``start .. fifth SIP date``, the
    five-date seam check against tonight's SIP bars, every stored older date present; then the
    Tiingo prefix and the SIP bars are written, the basis cleared and the seam recorded by
    ``_commit_seam_series`` (floor fields from the observed prefix start, ``floor_checked_at`` =
    now), behind its ``stale_reasons`` gate. A refusal or any error raises ``RejoinRefused`` with
    rows and state exactly as they were: no rebuild, no state change.
    """
    async with history_lock(symbol):
        async with AsyncSessionLocal() as db:
            try:
                return await _rejoin_locked(db, symbol, start, end, alpaca_bars)
            except RejoinRefused:
                await db.rollback()
                raise
            except Exception as exc:
                await db.rollback()
                raise RejoinRefused(f"{type(exc).__name__}: {exc}") from exc


async def _write_window(db, symbol: str, start: date, end: date, window_start: date, reply, *,
                        ratio, rows, action: str, reason: str,
                        prior: str | None = None) -> HistoryUpdateResult:
    """2.6 step 5: upsert the recent window (and, with ``ratio``, rescale every row dated
    before it, ``fetched_at`` = now), then advance the window anchor. One transaction; any
    failure rolls it back and refuses with rows and state untouched."""
    try:
        candidate = _validated(reply, window_start, end)
        if not candidate:
            raise ValueError("no settled bars in the window")
        now = hs._utcnow()
        if ratio is not None:
            older = (await db.execute(select(M.date, M.adj_factor).where(
                M.symbol == symbol, M.date >= start, M.date < window_start
            ).order_by(M.date))).all()
            await _rescale_rows(db, symbol, older, ratio, now)
        stored = await hs._store_bars(symbol, list(candidate.values()), db)
        if stored != set(candidate):
            raise ValueError("not every candidate date was stored")
        state = await db.get(State, symbol)
        state.window_verified_through, state.window_verified_at = max(candidate), now
        await db.commit()
    except Exception as exc:
        await db.rollback()
        logger.warning("history: single-provider tiingo window refused for %s: %s", symbol, exc)
        detail = f"tiingo: {exc}" if prior is None else f"{prior}; rescale fallback: {exc}"
        raise SingleProviderRefused(detail) from exc
    notify_bars_changed(symbol)
    return HistoryUpdateResult(stored=len(stored), backfilled=False,
                               floor_reached=_first_after_floor(rows, start), provider="tiingo",
                               action=action, reason=reason)


async def _single_provider_recent_locked(db, symbol: str, start: date, end: date, state, rows,
                                         params: hi.IncrementalParams, now) -> HistoryUpdateResult:
    """2.6 steps 3-5 for a Tiingo-basis symbol whose window anchor is usable.

    One Tiingo request for ``window_verified_through - anchor_overlap_days .. end`` (through
    the same ``fetch_historical_candles(..., strict_adjustments=True)`` call as the full path,
    so the usage ledger counts it). Unchanged anchor rows: the window is upserted. A uniform
    ratio under D1-a: the full-window ``_single_provider_locked``; if that is refused, the
    rows before the window are rescaled by the ratio with the window upsert (the fallback).
    Under D1-b the rescale directly. Anything else: the full-window path. A refused request
    or write leaves rows and state untouched (``SingleProviderRefused``).
    """
    from app.data.tiingo import fetch_historical_candles
    window_start = hi.single_provider_window_start(state, params)
    try:
        reply = await fetch_historical_candles(symbol, window_start, end + timedelta(days=1),
                                               strict_adjustments=True)
    except Exception as exc:
        await db.rollback()
        logger.warning("history: single-provider tiingo window refused for %s: %s", symbol, exc)
        raise SingleProviderRefused(f"tiingo: {exc}") from exc
    verdict = hi.classify_single_provider_window(state, rows, reply, now, end=end, params=params)
    if verdict.kind is K.SINGLE_PROVIDER_FULL:
        # Nothing is written before this call; its own rollback on refusal leaves the
        # session clean, and the fallback below re-reads what it rescales.
        try:
            r = await _single_provider_locked(db, symbol, start, end, ("tiingo",))
        except SingleProviderRefused as refused:
            if verdict.ratio is None:
                raise
            return await _write_window(db, symbol, start, end, window_start, reply,
                                       ratio=verdict.ratio, rows=rows,
                                       action=K.SINGLE_PROVIDER_RECENT.value,
                                       reason="window_event_fallback", prior=str(refused))
        return HistoryUpdateResult(stored=r.rows_after, backfilled=r.backfilled,
                                   floor_reached=r.floor_reached, provider=r.provider,
                                   action=verdict.kind.value, reason=verdict.reason)
    return await _write_window(db, symbol, start, end, window_start, reply, ratio=verdict.ratio,
                               rows=rows, action=verdict.kind.value, reason=verdict.reason)


async def update_history(symbol: str, start: date, end: date, *,
                         alpaca_bars: list[dict] | None = None,
                         force_backfill: bool = False,
                         params: hi.IncrementalParams | None = None,
                         revalidate: bool = False,
                         tiingo_allowed: bool = True) -> HistoryUpdateResult:
    """No bar or proof changes become visible until both provider segments validate.

    ``params``: the incremental parameters (default: ``load_params`` defaults). ``revalidate``:
    the caller selected this symbol for revalidation tonight. ``tiingo_allowed=False``: a
    classification that needs a Tiingo request writes nothing and returns ``"deferred"``.
    """
    params = hi.load_params(None) if params is None else params
    async with history_lock(symbol):
        async with AsyncSessionLocal() as db:
            existing = (await db.execute(select(M).where(
                M.symbol == symbol, M.date >= start, M.date <= end
            ).order_by(M.date))).scalars().all()
            required = {r.date for r in existing if hs.is_settled(r.date, hs._utcnow())}
            state = await db.get(State, symbol)
            rows = _row_tuples(existing)
            now = hs._utcnow()
            if alpaca_bars is not None and not force_backfill:
                # Plan 5.1: a single-provider or seam-less symbol whose stored history agrees
                # with tonight's full-market bars rejoins the normal group, whatever
                # ``tiingo_allowed`` says. Not eligible: its own path, below.
                decision = hi.reseam_from_stored(state, rows, alpaca_bars, start, now, end=end,
                                                 params=params)
                if decision.eligible:
                    reseamed = await _reseam_from_stored(db, symbol, start, rows, alpaca_bars,
                                                         decision, end)
                    if reseamed is not None:
                        return reseamed
                    # The rollback expired what this session loaded: read it again.
                    existing = (await db.execute(select(M).where(
                        M.symbol == symbol, M.date >= start, M.date <= end
                    ).order_by(M.date))).scalars().all()
                    state = await db.get(State, symbol)
            if state is not None and state.basis_provider in {"tiingo", "yfinance"}:
                action = hi.classify_nightly_symbol(state, rows, None, start, now, end=end,
                                                    params=params, force_backfill=force_backfill)
                if action.kind is K.SINGLE_PROVIDER_CURRENT:
                    return HistoryUpdateResult(stored=0, backfilled=False,
                                               floor_reached=_first_after_floor(rows, start),
                                               provider=state.basis_provider,
                                               action=action.kind.value, reason=action.reason)
                if not tiingo_allowed and state.basis_provider == "tiingo":
                    return _deferred(action)
                if action.kind is K.SINGLE_PROVIDER_RECENT:
                    return await _single_provider_recent_locked(db, symbol, start, end, state,
                                                                rows, params, now)
                r = await _single_provider_locked(db, symbol, start, end, (state.basis_provider,))
                return HistoryUpdateResult(stored=r.rows_after, backfilled=r.backfilled,
                                           floor_reached=r.floor_reached, provider=r.provider,
                                           action=action.kind.value, reason=action.reason)
            if alpaca_bars is None:
                from app.data.alpaca import fetch_daily_bars_single, get_alpaca_client
                client = await get_alpaca_client()
                try:
                    alpaca_bars = (await fetch_daily_bars_single(
                        symbol, start, end + timedelta(days=1), client=client,
                        strict_adjustments=True)) if client is not None else []
                except Exception:
                    alpaca_bars = []
            carried = _carried_days(symbol, alpaca_bars,
                                    [r for r in existing if r.date in required],
                                    start, end, params)
            if carried:
                alpaca_bars = [*alpaca_bars, *carried]
            action = hi.classify_nightly_symbol(state, rows, alpaca_bars, start, now, end=end,
                                                params=params, force_backfill=force_backfill,
                                                revalidate=revalidate)
            if action.kind in _TIINGO_KINDS and not tiingo_allowed:
                return _deferred(action)
            if action.kind in (K.SUFFIX_ONLY, K.RESCALE):
                written = await _write_kept_prefix(
                    db, symbol, start, end, state, rows, alpaca_bars, ratio=action.ratio,
                    action=action.kind.value, reason=action.reason,
                    revalidation_due=action.revalidation_due,
                    prefix_age_days=action.prefix_age_days)
                return replace(written, omitted_days_carried=len(carried))
            # FULL, CONFIRM, REVALIDATE: the full prefix path below.
            current = _validated(alpaca_bars, start, end)
            if current and any(b["source"] != "alpaca" for b in current.values()):
                raise HistorySeamMismatch("current reply is not Alpaca")
            old = {}
            observed = None
            reused_floor = False
            seam = min(current) if current else None
            if current:
                older_required = {d for d in required if d < seam}
                missing_prefix = seam > start + timedelta(days=7)
                if state and missing_prefix and not older_required and not force_backfill:
                    reused_floor = bool(
                        state.floor_requested_start and start >= state.floor_requested_start
                        and state.floor_date == (min(required) if required else None) == seam
                        and state.floor_checked_at
                        and timedelta(0) <= hs._utcnow() - hs._as_utc(state.floor_checked_at)
                        <= timedelta(days=30))
                if older_required or (missing_prefix and not reused_floor):
                    if len(current) < 5:
                        raise HistorySeamMismatch("fewer than five settled Alpaca overlap dates")
                    overlap_end = list(current)[4]
                    accept = _seam_check(current, older_required)

                    reply = await _fetch_fallback(symbol, start, overlap_end, accept)
                    if not reply and action.kind in _RETRY_AS_SUFFIX:
                        # No usable reply (both providers refused or empty): the prefix
                        # is still trusted, so tonight is SUFFIX_ONLY; retried next night.
                        written = await _write_kept_prefix(
                            db, symbol, start, end, state, rows, alpaca_bars,
                            action=K.SUFFIX_ONLY.value, reason=_RETRY_AS_SUFFIX[action.kind])
                        return replace(written, omitted_days_carried=len(carried))
                    fallback = _validated(reply, start, overlap_end)
                    accept(fallback)
                    old = {d: b for d, b in fallback.items() if d < seam}
                    observed = (min(fallback), next(iter(fallback.values()))["source"])
            else:
                def accept(candidate):
                    if not required <= set(candidate):
                        raise HistorySeamMismatch("full-window fallback omits existing dates")
                old = _validated(await _fetch_fallback(symbol, start, end, accept), start, end)
                if not old:
                    raise ValueError("no usable full-window history")
                accept(old)
                observed = (min(old), next(iter(old.values()))["source"])
            candidate_dates = set(old) | set(current)
            if not candidate_dates or not required <= candidate_dates:
                raise HistorySeamMismatch("current suffix omits existing retained dates")
            stored = await hs._store_bars(symbol, list(old.values()), db)
            stored |= await hs._store_bars(symbol, list(current.values()), db)
            if stored != candidate_dates:
                raise HistorySeamMismatch("not every staged date was stored")
            if state is None:
                state = State(symbol=symbol)
                db.add(state)
            state.seam_date = state.old_source = state.seam_signature = None
            if old and current:
                pair = (await db.execute(select(M.date, M.close, M.adj_factor, M.split_factor,
                    M.div_cash, M.source, M.fetched_at).where(
                    M.symbol == symbol, M.date.in_([max(old), seam])
                ).order_by(M.date))).all()
                state.seam_date = seam
                state.old_source = next(iter(old.values()))["source"]
                state.seam_signature = seam_signature(*pair)
            if observed:
                state.floor_requested_start = start
                state.floor_date, state.floor_provider = observed
                state.floor_checked_at = hs._utcnow()
            await db.commit()
            notify_bars_changed(symbol)
            return HistoryUpdateResult(
                stored=len(stored),
                backfilled=bool(required and min(candidate_dates) < min(required)),
                floor_reached=reused_floor or bool(observed and observed[0] > start + timedelta(days=7)),
                action=action.kind.value, reason=action.reason,
                omitted_days_carried=len(carried),
            )
