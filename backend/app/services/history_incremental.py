"""Pure nightly classifier for incremental daily-bar ingestion (HISTORY-INCREMENTAL-NIGHTLY).

Plan ``docs/superpowers/plans/2026-10-19-history-incremental-nightly-plan.md`` sections 2.2-2.6.
No I/O: no database, no network, no file access. Callers read the stored rows and the state row
inside the symbol's ``history_lock`` and the writer's transaction, before anything is written,
and pass ``now = historical_store._utcnow()`` (``_validated`` reads that clock for its settle
filter, so the two must agree).

The split, as the fetched reply requires:

- ``classify_nightly_symbol(state, stored_rows, alpaca_bars, start, now, ...)`` decides from
  what is known before any Tiingo request. Alpaca-suffix symbols (``basis_provider`` NULL)
  get their final action: ``SUFFIX_ONLY``, ``RESCALE``, ``CONFIRM``, ``REVALIDATE`` or
  ``FULL``. Single-provider symbols get steps 1-2 of 2.6: ``SINGLE_PROVIDER_CURRENT``,
  ``SINGLE_PROVIDER_FULL`` (yfinance basis, no/old anchor), or ``SINGLE_PROVIDER_RECENT``
  meaning "fetch the window ``single_provider_window_start(state)`` .. end from Tiingo".
- ``classify_single_provider_window(state, stored_rows, reply, now, ...)`` decides steps 4-5
  of 2.6 from that fetched reply: ``SINGLE_PROVIDER_RECENT`` with ``ratio`` None (upsert the
  window only); a uniform ratio ``r != 1`` gives ``SINGLE_PROVIDER_FULL`` with ``ratio=r``
  under D1-a (full-window request; on refusal rescale the rows before the window by ``r``)
  or ``SINGLE_PROVIDER_RECENT`` with ``ratio=r`` under D1-b (rescale + window upsert);
  anything else ``SINGLE_PROVIDER_FULL`` with ``ratio`` None.

``carry_omitted_days`` (live-fixes plan 4.3) runs before the classifier: it gives back the
bars of stored days tonight's reply leaves out.

``reseam_from_stored`` (live-fixes plan 5.1) also runs before it, for a single-provider symbol
or an Alpaca-basis symbol with no seam: from what is stored and tonight's full-market (SIP)
bars alone it decides whether the symbol can rejoin the normal Alpaca-suffix group, with no
provider request. Its refusal reasons: not_applicable, not_verified, empty_alpaca,
invalid_alpaca, few_current_dates, reference_not_stored, no_prefix, bad_stored_row,
prefix_source, prefix_gap, prefix_short, settled_not_in_current, no_stored_overlap,
adjusted_close_differs, adjusted_close_median, stale_verification, lag_window,
event_after_verification.

Revalidation selection is ``select_revalidations`` (oldest first, capped); the budget check is
the caller's (B3). A symbol not selected stays ``SUFFIX_ONLY``.

Definitions (2.3): trading days are weekdays, no holiday calendar. ``current`` = tonight's
validated Alpaca bars, ``seam = min(current)``, ``R`` = the first five ``current`` dates. F =
the America/New_York date of ``state.floor_checked_at``; today = the America/New_York date of
``now``.

Rounding (plan ``2026-12-08-history-nightly-live-fixes-plan.md`` section 3): an Alpaca factor
is an adjusted close over a raw close, each rounded to about a cent, so one row's factor can be
off by ``rho = h / (raw close x factor)`` (``h`` = ``adj_close_half_tick``). An event E is a
``current`` date whose factor differs from the previous ``current`` row's by more than
``adj_tol + rho(P(E)) + rho(E)``; ``P(E)`` is that previous date; ``s(E) = f(P(E)) / f(E)``.

The adjustment rule of an Alpaca-suffix symbol, after T1-T4 and T6:

- The raw closes on R are within ``raw_close_tol`` of the stored ones (T5).
- ``common`` = the stored Alpaca rows at or after the seam that are also in ``current``;
  ``exact`` = every ``f_new / f_stored`` there is within ``adj_tol`` of 1.
- A new event is a consecutive ``current`` pair ``(p, d)``, ``p`` stored or later than the last
  ``common`` date, whose step differs from the stored step (1 when ``d`` is not stored) by more
  than ``adj_tol`` plus the rho of every row used.
- Unchanged = exact and no new event. Otherwise ``r`` = sum of tonight's adjusted closes over
  sum of (stored factor x tonight's raw close), over the ``common`` dates before the first new
  event. Every one of those rows must agree with ``r`` within rounding. With no new event,
  ``|r - 1| <= adj_event_floor`` is unchanged. With new events, their changes must multiply to
  ``r`` within the sum of their tolerances, each with ``F < P(E)``: then ``RESCALE`` by ``r``.

``reason`` strings: FULL - force_backfill, invalid_alpaca, empty_alpaca, no_state, T1,
few_alpaca_dates, T2, T3, T4, no_floor_check, T6_lag_window, raw_close_changed,
non_uniform_ratio, unexplained_adjustment, ratio_product_mismatch, event_before_fetch (2.4
condition iii); SUFFIX_ONLY - trusted; RESCALE - new_events; CONFIRM - confirm_due;
REVALIDATE - revalidate; SINGLE_PROVIDER_* - yfinance_basis, force_backfill, current, no_anchor,
anchor_too_old, anchor_usable, invalid_reply, empty_reply, wrong_source, gap, omits_stored,
identity, window_unchanged, non_uniform_ratio, window_event, window_event_rescale.

Imports: ``history_backfill`` is imported lazily inside functions because B2 makes
``history_backfill`` import this module (a top-level import both ways would be a cycle).
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, fields
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import Enum

from app.services import historical_store as hs
from app.services.history_basis import verified_boundary


class NightlyKind(str, Enum):
    SUFFIX_ONLY = "SUFFIX_ONLY"
    RESCALE = "RESCALE"
    CONFIRM = "CONFIRM"
    REVALIDATE = "REVALIDATE"
    FULL = "FULL"
    SINGLE_PROVIDER_CURRENT = "SINGLE_PROVIDER_CURRENT"
    SINGLE_PROVIDER_RECENT = "SINGLE_PROVIDER_RECENT"
    SINGLE_PROVIDER_FULL = "SINGLE_PROVIDER_FULL"


# ── Parameters ──────────────────────────────────────────────────────────────

class IncrementalConfigError(ValueError):
    """``history_incremental`` in settings is invalid; the message names the key."""


@dataclass(frozen=True)
class IncrementalParams:
    provider_lag_days: int = 5          # L, trading days
    revalidate_days: int = 90
    revalidate_per_night: int = 10
    rejoin_per_night: int = 3           # single-source symbols that retry the Tiingo prefix a night
    confirm: bool = True                # D1-a; False = D1-b
    adj_tol: float = 1e-6
    anchor_overlap_days: int = 21       # calendar days before window_verified_through
    anchor_max_age_days: int = 45       # calendar days
    adj_close_half_tick: float = 0.005  # h: half of the cent an Alpaca close is rounded to
    adj_event_floor: float = 1e-5       # |r - 1| at or under this with no new event: unchanged
    raw_close_tol: float = 0.005        # relative, on the reference dates (T5)


DEFAULT_PARAMS = IncrementalParams()
_SECTION = "history_incremental"
_NUMBER_KEYS = {"adj_tol", "adj_close_half_tick", "adj_event_floor", "raw_close_tol"}


def load_params(settings: dict | None) -> IncrementalParams:
    """Validated parameters from ``settings["history_incremental"]``; defaults when absent.

    A key left out of a present block keeps its default. An unknown key, a wrong type or a
    negative value raises ``IncrementalConfigError`` naming the key.
    """
    block = settings.get(_SECTION) if isinstance(settings, dict) else None
    if block is None:
        return DEFAULT_PARAMS
    if not isinstance(block, dict):
        raise IncrementalConfigError(f"{_SECTION} must be a mapping")
    known = {f.name for f in fields(IncrementalParams)}
    for key in block:
        if key not in known:
            raise IncrementalConfigError(f"{_SECTION}.{key} is not a known key")
    values = {}
    for key, value in block.items():
        path = f"{_SECTION}.{key}"
        if key == "confirm":
            if type(value) is not bool:
                raise IncrementalConfigError(f"{path} must be true or false, got {value!r}")
        elif key in _NUMBER_KEYS:
            if (type(value) not in (int, float) or not math.isfinite(value) or value < 0):
                raise IncrementalConfigError(f"{path} must be a finite number >= 0, got {value!r}")
            value = float(value)
        elif type(value) is not int or value < 0:
            raise IncrementalConfigError(f"{path} must be an integer >= 0, got {value!r}")
        values[key] = value
    return IncrementalParams(**values)


# ── Result ──────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class NightlyAction:
    kind: NightlyKind
    reason: str                          # short machine string (B3 counts on it)
    ratio: Decimal | None = None         # r_A for RESCALE; single-provider uniform r; else None
    revalidation_due: bool = False       # SUFFIX_ONLY / REVALIDATE with a prefix older than revalidate_days
    prefix_age_days: int | None = None   # today - F, for oldest-first ordering


@dataclass(frozen=True)
class AdjustmentEvent:
    date: date          # E: the row where the factor step is visible
    prev_date: date     # P(E): the row immediately before E
    ratio: Decimal      # s(E) = f(P(E)) / f(E); from ``new_events``, s(E) over the stored step


# ── Pure helpers ────────────────────────────────────────────────────────────

def _d(value) -> Decimal:
    return Decimal(str(value))


def _et_date(dt: datetime) -> date:
    return hs._as_utc(dt).astimezone(hs.MARKET_TZ).date()


def add_trading_days(d: date, n: int) -> date:
    """``d`` moved ``n`` weekdays forward (``n < 0``: backward). No holiday calendar."""
    step = 1 if n >= 0 else -1
    remaining = abs(n)
    while remaining:
        d += timedelta(days=step)
        if d.weekday() < 5:
            remaining -= 1
    return d


def _rounding(close, factor, half_tick: Decimal) -> Decimal:
    """``rho``: the relative error one factor can carry from cent-rounded closes."""
    return half_tick / (_d(close) * _d(factor))


def _steps(current: dict, params: IncrementalParams):
    """Each consecutive pair of ``current`` as ``(p, d, step, tolerance)``: the factor step
    ``f(p) / f(d)`` and what rounding alone can explain of it."""
    tol, half_tick = _d(params.adj_tol), _d(params.adj_close_half_tick)
    series = sorted(current.items())
    for (p, bp), (d, bd) in zip(series, series[1:]):
        yield (p, d, _d(bp["adj_factor"]) / _d(bd["adj_factor"]),
               tol + _rounding(bp["close"], bp["adj_factor"], half_tick)
               + _rounding(bd["close"], bd["adj_factor"], half_tick))


def alpaca_event_dates(current: dict,
                       params: IncrementalParams = DEFAULT_PARAMS) -> list[AdjustmentEvent]:
    """The Alpaca-visible events of ``current`` (date -> bar): every date whose factor differs
    from the previous row's by more than rounding."""
    return [AdjustmentEvent(date=d, prev_date=p, ratio=step)
            for p, d, step, limit in _steps(current, params) if abs(step - 1) > limit]


def new_events(stored: dict, current: dict,
               params: IncrementalParams = DEFAULT_PARAMS
               ) -> list[tuple[AdjustmentEvent, Decimal]]:
    """The steps of ``current`` that the stored rows do not have, oldest first, each as
    ``(event, tolerance)`` with ``event.ratio`` = new step over stored step.

    ``stored``: date -> (raw close, adj_factor) of the stored rows also in ``current``. A pair
    is read when its earlier date is stored, or is later than the last stored date (a missed
    run); a later date not stored has stored step 1. An unstored earlier date inside the stored
    range is skipped.
    """
    half_tick = _d(params.adj_close_half_tick)
    last = max(stored, default=None)
    out = []
    for p, d, change, limit in _steps(current, params):
        if p not in stored and (last is None or p < last):
            continue
        if d in stored:
            change /= _d(stored[p][1]) / _d(stored[d][1])
            limit += _rounding(*stored[p], half_tick) + _rounding(*stored[d], half_tick)
        if abs(change - 1) > limit:
            out.append((AdjustmentEvent(date=d, prev_date=p, ratio=change), limit))
    return out


MAX_OMITTED_DAYS = 5      # more omitted stored dates than this: nothing is carried


def carry_omitted_days(stored_rows, current: dict,
                       params: IncrementalParams = DEFAULT_PARAMS) -> list[dict]:
    """Bars for stored days tonight's Alpaca reply leaves out (live-fixes plan 4.3).

    ``stored_rows``: the symbol's stored settled rows (``ohlcv_daily`` attributes).
    ``current``: the validated reply, date -> bar, ascending. Only a stored Alpaca row after
    the reply's fifth date and before its last is carried, and only while the stored/new factor
    ratios of the previous and next common dates agree within rounding. The bar keeps the
    stored prices, volume, split and dividend; its factor is the stored one times the next
    common date's ratio.
    """
    from app.services import history_backfill as hb   # lazy: see module docstring
    dates = list(current)
    if len(dates) < 5:
        return []
    omitted = sorted((r for r in stored_rows if r.date >= dates[0] and r.date not in current),
                     key=lambda r: r.date)
    if len(omitted) > MAX_OMITTED_DAYS:
        return []
    common = {r.date: (r.close, r.adj_factor) for r in stored_rows
              if r.date in current and r.source == "alpaca" and r.adj_factor is not None
              and _d(r.close) > 0 and _d(r.adj_factor) > 0}
    out = []
    for row in omitted:
        if row.source != "alpaca" or not dates[4] < row.date < dates[-1]:
            continue
        if any(v is None or not _d(v) > 0
               for v in (row.open, row.high, row.low, row.close, row.adj_factor)):
            continue
        before = max((d for d in common if d < row.date), default=None)
        after = min((d for d in common if d > row.date), default=None)
        if before is None or after is None:
            continue
        # The classifier's new-event test over this one pair: a step means they disagree.
        pair = (before, after)
        if new_events({d: common[d] for d in pair}, {d: current[d] for d in pair}, params):
            continue
        ratio = _d(current[after]["adj_factor"]) / _d(common[after][1])
        out.append({
            "time": row.date.isoformat(),
            "open": float(row.open), "high": float(row.high),
            "low": float(row.low), "close": float(row.close), "volume": int(row.volume),
            "adj_factor": float(hb._rescaled(row.adj_factor, ratio)),
            "split_factor": None if row.split_factor is None else float(row.split_factor),
            "div_cash": None if row.div_cash is None else float(row.div_cash),
            "source": "alpaca",
        })
    return out


def lag_exposed(f: date, event: AdjustmentEvent, lag_days: int) -> bool:
    """T6: a prefix fetched on ET date ``f`` with ``P(E) <= f < E + L`` is lag-exposed."""
    return event.prev_date <= f < add_trading_days(event.date, lag_days)


def uniform_ratio(ratios: list[Decimal], tol: Decimal) -> Decimal | None:
    """The common ratio when every pair agrees within ``tol`` (their mean), else None."""
    if not ratios:
        return None
    lo, hi = min(ratios), max(ratios)
    if lo <= 0 or hi / lo - 1 > tol:
        return None
    return sum(ratios, Decimal(0)) / len(ratios)


def select_revalidations(due: list[tuple[str, int]], per_night: int) -> list[str]:
    """Tonight's ``REVALIDATE`` symbols: oldest prefix first (ties by symbol), at most
    ``per_night``. ``due`` = (symbol, prefix_age_days) of the revalidation-due symbols."""
    if per_night < 0:
        raise ValueError("per_night must be >= 0")
    ordered = sorted(due, key=lambda item: (-item[1], item[0]))
    return [symbol for symbol, _ in ordered[:per_night]]


def select_rejoins(candidates, night: date, per_night: int) -> list[str]:
    """Tonight's Tiingo-prefix retries (live-fixes plan 5.2): at most ``per_night`` symbols,
    rotating by date through the sorted candidates so every one is tried over time.

    The sorted, de-duplicated list is read as a ring. Tonight's window starts at
    ``night.toordinal() * per_night`` modulo its length and takes ``per_night`` consecutive
    symbols, wrapping at the end. The start moves on by ``per_night`` for each calendar day, so
    consecutive nights take consecutive windows and ``ceil(len / per_night)`` consecutive
    nights reach every candidate. With ``per_night`` or fewer candidates, all are taken.
    """
    if per_night < 0:
        raise ValueError("per_night must be >= 0")
    ring = sorted(set(candidates))
    if per_night == 0 or not ring:
        return []
    if len(ring) <= per_night:
        return ring
    first = (night.toordinal() * per_night) % len(ring)
    return [ring[(first + i) % len(ring)] for i in range(per_night)]


def single_provider_window_start(state, params: IncrementalParams = DEFAULT_PARAMS) -> date:
    """2.6 step 3: the recent window starts ``anchor_overlap_days`` before the anchor."""
    return state.window_verified_through - timedelta(days=params.anchor_overlap_days)


def _rows_in(stored_rows, start: date, end: date) -> list[tuple]:
    return sorted((r for r in stored_rows if start <= r[0] <= end), key=lambda r: r[0])


def _full(reason: str, **kw) -> NightlyAction:
    return NightlyAction(NightlyKind.FULL, reason, **kw)


def _sp_full(reason: str, **kw) -> NightlyAction:
    return NightlyAction(NightlyKind.SINGLE_PROVIDER_FULL, reason, **kw)


# ── Classification ──────────────────────────────────────────────────────────

def classify_nightly_symbol(state, stored_rows, alpaca_bars, start: date, now: datetime, *,
                            end: date | None = None,
                            params: IncrementalParams = DEFAULT_PARAMS,
                            force_backfill: bool = False,
                            revalidate: bool = False) -> NightlyAction:
    """The nightly action the stored history allows tonight (plan 2.2).

    ``state``: the ``ohlcv_history_state`` row or None. ``stored_rows``: the symbol's stored
    rows as ``(date, close, adj_factor, split_factor, div_cash, source, fetched_at)``.
    ``alpaca_bars``: tonight's Alpaca reply as provider dicts (None = no reply). ``end``
    defaults to the ET date of ``now``. ``revalidate`` is True only for the symbols the
    caller selected for revalidation tonight.
    """
    today = now.astimezone(hs.MARKET_TZ).date()
    end = today if end is None else end
    if state is not None and state.basis_provider in {"tiingo", "yfinance"}:
        return _classify_single_provider(state, now, today, params, force_backfill)
    if force_backfill:
        return _full("force_backfill")

    from app.services import history_backfill as hb   # lazy: see module docstring
    try:
        current = hb._validated(alpaca_bars, start, end)
    except (ValueError, KeyError, TypeError):   # HistorySeamMismatch is a ValueError
        return _full("invalid_alpaca")
    if any(b["source"] != "alpaca" for b in current.values()):
        return _full("invalid_alpaca")
    if not current:
        return _full("empty_alpaca")
    if state is None:
        return _full("no_state")

    seam = min(current)
    # T1 — state matches.
    if (state.basis_provider is not None or state.seam_date != seam
            or state.old_source not in {"tiingo", "yfinance"} or not state.seam_signature):
        return _full("T1")
    if len(current) < 5:
        return _full("few_alpaca_dates")
    rows = _rows_in(stored_rows, start, end)
    # T2 — the stored prefix is the validated one.
    seam_record = {"seam_date": state.seam_date, "old_source": state.old_source,
                   "seam_signature": state.seam_signature}
    if verified_boundary(rows, seam_record) is None:
        return _full("T2")
    # T3 — prefix complete.
    head = [r[0] for r in rows if r[0] <= seam]
    if any(b - a > hb._MAX_GAP for a, b in zip(head, head[1:])):
        return _full("T3")
    first = rows[0][0]
    if not (first <= start + timedelta(days=7)
            or (first == state.floor_date and state.floor_provider)):
        return _full("T3")
    # T4 — every reference date stored as Alpaca; Alpaca kept every stored settled date.
    reference = list(current)[:5]
    stored_by_date = {r[0]: r for r in rows}
    if any(d not in stored_by_date or stored_by_date[d][5] != "alpaca" for d in reference):
        return _full("T4")
    if any(r[5] == "alpaca" and hs.is_settled(r[0], now) and r[0] not in current for r in rows):
        return _full("T4")
    if state.floor_checked_at is None:
        return _full("no_floor_check")

    tol = _d(params.adj_tol)
    lag = params.provider_lag_days
    F = _et_date(state.floor_checked_at)
    age = (today - F).days
    events = alpaca_event_dates(current, params)
    # T6 — prefix not fetched inside a provider-lag window.
    if any(lag_exposed(F, e, lag) for e in events):
        return _full("T6_lag_window", prefix_age_days=age)
    # T5 — raw closes on R unchanged (to within a feed's cents).
    raw_tol = _d(params.raw_close_tol)
    for d in reference:
        close = _d(stored_by_date[d][1])
        if not close > 0 or abs(_d(current[d]["close"]) / close - 1) > raw_tol:
            return _full("raw_close_changed", prefix_age_days=age)

    # Section 3 of the live-fixes plan: has the adjustment changed beyond rounding?
    # T2: every row from the seam on is Alpaca. A row without a positive close cannot be
    # compared; tonight's write replaces it.
    common = {r[0]: (r[1], r[2]) for r in rows
              if r[0] >= seam and r[0] in current and _d(r[1]) > 0}
    ratios = {d: _d(current[d]["adj_factor"]) / _d(factor) for d, (_, factor) in common.items()}
    fresh = new_events(common, current, params)
    if fresh or not all(abs(x - 1) <= tol for x in ratios.values()):
        before = [d for d in common if not fresh or d < fresh[0][0].date]
        r = (sum(_d(current[d]["close"]) * _d(current[d]["adj_factor"]) for d in before)
             / sum(_d(common[d][1]) * _d(current[d]["close"]) for d in before))
        half_tick = _d(params.adj_close_half_tick)
        if any(abs(ratios[d] / r - 1)
               > tol + _rounding(current[d]["close"], current[d]["adj_factor"], half_tick)
               + _rounding(*common[d], half_tick) for d in before):
            return _full("non_uniform_ratio", prefix_age_days=age)
        if fresh:
            product, limit = Decimal(1), Decimal(0)
            for event, event_limit in fresh:
                product *= event.ratio
                limit += event_limit
            if abs(product / r - 1) > limit:
                return _full("ratio_product_mismatch", prefix_age_days=age)
            if not all(F < event.prev_date for event, _ in fresh):
                return _full("event_before_fetch", prefix_age_days=age)
            return NightlyAction(NightlyKind.RESCALE, "new_events", ratio=r, prefix_age_days=age)
        if abs(r - 1) > _d(params.adj_event_floor):
            return _full("unexplained_adjustment", prefix_age_days=age)

    # Unchanged.
    if params.confirm and any(F < e.prev_date and today >= add_trading_days(e.date, lag)
                              for e in events):
        return NightlyAction(NightlyKind.CONFIRM, "confirm_due", prefix_age_days=age)
    due = age > params.revalidate_days
    if due and revalidate:
        return NightlyAction(NightlyKind.REVALIDATE, "revalidate", revalidation_due=True,
                             prefix_age_days=age)
    return NightlyAction(NightlyKind.SUFFIX_ONLY, "trusted", revalidation_due=due,
                         prefix_age_days=age)


def _classify_single_provider(state, now, today, params, force_backfill) -> NightlyAction:
    """2.6 steps 1-2 (no reply needed)."""
    if state.basis_provider != "tiingo":
        return _sp_full("yfinance_basis")
    if force_backfill:
        return _sp_full("force_backfill")
    if (state.window_verified_at is not None
            and hs._as_utc(state.window_verified_at) >= hs.last_settle_boundary(now)):
        return NightlyAction(NightlyKind.SINGLE_PROVIDER_CURRENT, "current")
    if state.window_verified_through is None:
        return _sp_full("no_anchor")
    if today - state.window_verified_through > timedelta(days=params.anchor_max_age_days):
        return _sp_full("anchor_too_old")
    return NightlyAction(NightlyKind.SINGLE_PROVIDER_RECENT, "anchor_usable")


def classify_single_provider_window(state, stored_rows, reply, now: datetime, *,
                                    end: date | None = None,
                                    params: IncrementalParams = DEFAULT_PARAMS) -> NightlyAction:
    """2.6 steps 4-5: judge tonight's recent-window reply against the anchor rows.

    ``reply``: the provider dicts Tiingo returned for ``single_provider_window_start(state)``
    .. ``end`` (default: the ET date of ``now``). ``stored_rows`` as for
    ``classify_nightly_symbol``; rows outside the window are ignored.
    """
    from app.services import history_backfill as hb   # lazy: see module docstring
    end = now.astimezone(hs.MARKET_TZ).date() if end is None else end
    anchor = state.window_verified_through
    window_start = single_provider_window_start(state, params)
    try:
        candidate = hb._validated(reply, window_start, end)
    except (ValueError, KeyError, TypeError):   # HistorySeamMismatch is a ValueError
        return _sp_full("invalid_reply")
    if not candidate:
        return _sp_full("empty_reply")
    if any(b["source"] != state.basis_provider for b in candidate.values()):
        return _sp_full("wrong_source")
    dates = list(candidate)
    if any(b - a > hb._MAX_GAP for a, b in zip(dates, dates[1:])):
        return _sp_full("gap")
    window_rows = _rows_in(stored_rows, window_start, end)
    if any(hs.is_settled(r[0], now) and r[0] not in candidate for r in window_rows):
        return _sp_full("omits_stored")
    anchor_rows = [r for r in window_rows if r[0] <= anchor]
    if not anchor_rows:
        return _sp_full("identity")
    ratios = []
    for d, close, factor, *_ in anchor_rows:
        if (d not in candidate or close is None or factor is None
                or not _d(close) > 0 or not _d(factor) > 0):
            return _sp_full("identity")
        if abs(_d(candidate[d]["close"]) / _d(close) - 1) > hb._IDENTITY_TOLERANCE:
            return _sp_full("identity")
        ratios.append(_d(candidate[d]["adj_factor"]) / _d(factor))
    tol = _d(params.adj_tol)
    if all(abs(r - 1) <= tol for r in ratios):
        return NightlyAction(NightlyKind.SINGLE_PROVIDER_RECENT, "window_unchanged")
    r = uniform_ratio(ratios, tol)
    if r is None:
        return _sp_full("non_uniform_ratio")
    if params.confirm:
        return _sp_full("window_event", ratio=r)
    return NightlyAction(NightlyKind.SINGLE_PROVIDER_RECENT, "window_event_rescale", ratio=r)


# ── Return from stored history (live-fixes plan 5.1) ────────────────────────

RESEAM_ACTION = "RESEAM"             # the ``HistoryUpdateResult.action`` of this write
RESEAM_REASON = "stored_history"
REJOIN_ACTION = "REJOIN"             # the ``HistoryUpdateResult.action`` of the Tiingo-prefix retry
REJOIN_REASON = "tiingo_prefix"
RESEAM_MIN_CURRENT_DATES = 5         # condition 1: current dates stored (the first five)
RESEAM_PREFIX_SLACK_DAYS = 7         # condition 2: the prefix reaches ``start`` + this
RESEAM_MAX_ADJ_DEVIATION = Decimal("0.005")     # condition 4: every date, |stored / SIP - 1|
RESEAM_MEDIAN_ADJ_DEVIATION = Decimal("0.001")  # condition 4: the median over those dates
RESEAM_MAX_VERIFIED_AGE_DAYS = 7     # condition 5: calendar days since the series was verified


@dataclass(frozen=True)
class ReseamDecision:
    """``reseam_from_stored``'s verdict. When ``eligible`` the other fields are what the writer
    records: the seam, the source P of the older rows, V (the stored datetime the series was
    last verified, which becomes ``floor_checked_at``) and the floor to keep."""
    eligible: bool
    reason: str
    seam: date | None = None
    old_source: str | None = None
    verified_at: datetime | None = None
    floor_date: date | None = None
    floor_provider: str | None = None
    floor_requested_start: date | None = None


def reseam_from_stored(state, stored_rows, alpaca_bars, start: date, now: datetime, *,
                       end: date | None = None,
                       params: IncrementalParams = DEFAULT_PARAMS) -> ReseamDecision:
    """Can this symbol rejoin the normal Alpaca-suffix group from what is stored (plan 5.1)?

    Applies to (a) a single-provider symbol (``basis_provider`` tiingo / yfinance) and (b) an
    Alpaca-basis symbol with no seam (``basis_provider`` NULL, ``seam_date`` NULL). With
    ``current`` = tonight's validated SIP bars and ``seam = min(current)`` it is eligible when
    all hold:

    1. at least five ``current`` dates are stored, including the first five;
    2. every stored row before the seam has one source P in {tiingo, yfinance}, no gap over
       seven days (the seam counts as the last row of the chain, as in T3), and reaches
       ``start`` + 7 days or the recorded provider floor;
    3. every stored settled date from the seam on is in ``current``;
    4. on every stored non-Alpaca date also in ``current``, stored adjusted close over SIP
       adjusted close is within ``RESEAM_MAX_ADJ_DEVIATION`` of 1 and the median deviation
       within ``RESEAM_MEDIAN_ADJ_DEVIATION`` (at least one such date);
    5. the stored series was verified within ``RESEAM_MAX_VERIFIED_AGE_DAYS`` calendar days:
       V = ``window_verified_at``, else ``floor_checked_at`` (compared by New York date);
    6. no SIP event E has ``P(E) <= V < E + L`` (``lag_exposed``) or lies after V.

    ``stored_rows``: ``(date, close, adj_factor, split_factor, div_cash, source, fetched_at)``
    of the symbol's stored rows in the window. ``alpaca_bars``: tonight's reply. A refusal
    names the condition; nothing here reads or writes anything.
    """
    def refuse(reason: str) -> ReseamDecision:
        return ReseamDecision(False, reason)

    single = state is not None and state.basis_provider in {"tiingo", "yfinance"}
    seamless = state is None or (state.basis_provider is None and state.seam_date is None)
    if not (single or seamless):
        return refuse("not_applicable")
    if state is None:
        return refuse("not_verified")        # condition 5: nothing recorded to verify against

    from app.services import history_backfill as hb   # lazy: see module docstring
    today = now.astimezone(hs.MARKET_TZ).date()
    end = today if end is None else end
    try:
        current = hb._validated(alpaca_bars, start, end)
    except (ValueError, KeyError, TypeError):   # HistorySeamMismatch is a ValueError
        return refuse("invalid_alpaca")
    if any(b["source"] != "alpaca" for b in current.values()):
        return refuse("invalid_alpaca")
    if not current:
        return refuse("empty_alpaca")

    seam = min(current)
    rows = sorted(stored_rows, key=lambda r: r[0])
    stored_by_date = {r[0]: r for r in rows}
    # 1 — five current dates stored, the first five among them.
    if len(current) < RESEAM_MIN_CURRENT_DATES:
        return refuse("few_current_dates")
    if any(d not in stored_by_date for d in list(current)[:RESEAM_MIN_CURRENT_DATES]):
        return refuse("reference_not_stored")
    # 2 — one older source, no gap, complete back to start or the recorded floor.
    prefix = [r for r in rows if r[0] < seam]
    if not prefix:
        return refuse("no_prefix")
    sources = {r[5] for r in prefix}
    if len(sources) != 1 or not sources <= {"tiingo", "yfinance"}:
        return refuse("prefix_source")
    old_source = prefix[0][5]
    if any(r[1] is None or r[2] is None or not _d(r[1]) > 0 or not _d(r[2]) > 0 for r in prefix):
        return refuse("bad_stored_row")      # the seam signature and the factors need them
    chain = [r[0] for r in prefix] + [seam]
    if any(b - a > hb._MAX_GAP for a, b in zip(chain, chain[1:])):
        return refuse("prefix_gap")
    first = prefix[0][0]
    recorded = state.floor_date is not None and bool(state.floor_provider)
    if not (first <= start + timedelta(days=RESEAM_PREFIX_SLACK_DAYS)
            or (recorded and first == state.floor_date)):
        return refuse("prefix_short")
    # 3 — Alpaca kept every stored settled date from the seam on.
    if any(r[0] >= seam and hs.is_settled(r[0], now) and r[0] not in current for r in rows):
        return refuse("settled_not_in_current")
    # 4 — the stored adjusted closes are the SIP's, to within a feed's differences.
    deviations = []
    for r in rows:
        if r[0] not in current or r[5] == "alpaca":
            continue
        if r[1] is None or r[2] is None or not _d(r[1]) > 0 or not _d(r[2]) > 0:
            return refuse("bad_stored_row")
        bar = current[r[0]]
        deviations.append(abs(_d(r[1]) * _d(r[2]) / (_d(bar["close"]) * _d(bar["adj_factor"])) - 1))
    if not deviations:
        return refuse("no_stored_overlap")
    if max(deviations) > RESEAM_MAX_ADJ_DEVIATION:
        return refuse("adjusted_close_differs")
    if statistics.median(deviations) > RESEAM_MEDIAN_ADJ_DEVIATION:
        return refuse("adjusted_close_median")
    # 5 — the stored series was verified recently.
    verified_at = state.window_verified_at if state.window_verified_at is not None \
        else state.floor_checked_at
    if verified_at is None:
        return refuse("not_verified")
    verified = _et_date(verified_at)
    if (today - verified).days > RESEAM_MAX_VERIFIED_AGE_DAYS:
        return refuse("stale_verification")
    # 6 — no event the stored series could have missed.
    for event in alpaca_event_dates(current, params):
        if lag_exposed(verified, event, params.provider_lag_days):
            return refuse("lag_window")
        if event.date > verified:
            return refuse("event_after_verification")
    return ReseamDecision(
        True, RESEAM_REASON, seam=seam, old_source=old_source, verified_at=verified_at,
        floor_date=state.floor_date if recorded else first,
        floor_provider=state.floor_provider if recorded else old_source,
        floor_requested_start=(state.floor_requested_start or start) if recorded else start)
