"""Persistent OHLCV daily history store backed by the application database.

Design:
- get_bars(symbol, start, end)      : DB-first lookup; fetches the delta via Alpaca → Tiingo → yfinance.
- prefetch_universe(symbols, years) : Rate-limited background job that pre-fills the table.
- get_prefetch_status()             : Returns the current prefetch job state.

Bars are written with an upsert (INSERT OR REPLACE for SQLite) so re-running the prefetch
is always safe and idempotent.

Only SETTLED daily rows are ever stored (WATCH-RULE-BAR-PARITY plan 2.10, decisions
PARTIAL-ROW / Q-F): a row for day ``d`` is written only once ``now >= 16:00 ET on d + 2 h`` (18:00 ET).
During session D, Alpaca and Tiingo may return D's forming bar; before this rule it was
upserted and, because ``get_bars``' staleness test never looks at D again from D+1, stayed in
the store for good. Rows written before the rule (``fetched_at`` earlier than their own
settle instant, "provisional") are re-fetched once they have settled ("heal").
``get_bars``' fetch rule itself is unchanged (Q-H): a stale symbol first read before D's
settle stores through D-1 and D arrives with the nightly ingestion or the first call on D+1.
"""
from __future__ import annotations

import asyncio
import logging
import os as _os
import time
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Mapping

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

if TYPE_CHECKING:
    from app.scoring.trend_assessment import AsOfSeries, BenchmarkSet, TrendInputBundle


def _dialect_insert():
    """Return the correct dialect-specific insert for the current DATABASE_URL."""
    url = _os.environ.get("DATABASE_URL", "sqlite")
    if "postgresql" in url:
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    return insert

from app.database import AsyncSessionLocal
# scheduling_tz, not market_session: market_session imports strategy_watch_scheduler, which
# would make an import cycle with this module (plan 2.10, round 3).
from app.services.scheduling_tz import MARKET_TZ
from app.data.provider_symbols import dash_class_ticker
from app.data.tiingo import fetch_historical_candles
from app.models.ohlcv_daily import OhlcvDailyModel, OhlcvHistoryStateModel
from app.services.history_basis import (
    StaleReport,
    _FACTOR_STEP_TOL,
    _JUMP_THRESHOLD,
    _as_utc,
    _f,
    _fetch_date,
    stale_reasons,
    verified_boundary,
)
from app.scoring.signal_confidence import compute_confidence
from app.services.confidence_history import has_complete_history, widest_window_start
from app.data.confidence_cache import (
    cache_key as conf_cache_key, generation as conf_generation, get_cached,
    invalidate_symbol, set_cached,
)

logger = logging.getLogger(__name__)

# ── Prefetch progress state (module-level singleton) ─────────────────────────

_prefetch_state: dict[str, Any] = {
    "status":         "idle",   # idle | running | completed | error
    "total":          0,
    "done":           0,
    "failed":         0,
    "current_symbol": None,
    "elapsed_secs":   0,
    "started_at":     None,
}
_prefetch_task: asyncio.Task | None = None

# ── Clock + settle rule (plan 2.10) ─────────────────────────────────────────

# A daily row is stored only this long after its session's 16:00 ET close: 18:00 ET, late
# enough for Tiingo's end-of-day bar (published ~17:30 ET) when Alpaca is missing or fails
# (decision SETTLE-2H-2026-09-29; was 30 min). Half-days (13:00 close) settle at 18:00 too.
_SETTLE = timedelta(hours=2)
_SESSION_CLOSE = dtime(16, 0)

# One heal attempt per (symbol, provisional date) per this interval, so a halted,
# delisted or provider-missing day costs four attempts a day, not one per call.
_HEAL_RETRY = timedelta(hours=6)
_heal_next_attempt: dict[tuple[str, date], datetime] = {}


def _utcnow() -> datetime:
    """The one clock of this module (tests patch this alone)."""
    return datetime.now(timezone.utc)


def _host_today() -> date:
    """The host's calendar date, exactly what ``date.today()`` gave, read from ``_utcnow``."""
    return _utcnow().astimezone().date()


def _session_close(d: date) -> datetime:
    return datetime.combine(d, _SESSION_CLOSE, tzinfo=MARKET_TZ)


def is_settled(d: date, now: datetime) -> bool:
    """True once day ``d``'s daily bar is final: ``now >= 16:00 ET on d + _SETTLE``."""
    return now >= _session_close(d) + _SETTLE


def last_settle_boundary(now: datetime | None = None) -> datetime:
    """The latest ``close(d) + _SETTLE <= now`` over weekdays ``d`` (``now``
    defaults to ``_utcnow()``). A daily row can enter the store only at such a
    boundary, so a cache of get_bars rows keyed by it changes exactly when a
    new row can exist (WATCH-RULE-BAR-PARITY 2.3). No holiday calendar: a
    holiday's boundary simply adds no row."""
    now = _utcnow() if now is None else now
    d = now.astimezone(MARKET_TZ).date()
    while d.weekday() >= 5 or not is_settled(d, now):
        d -= timedelta(days=1)
    return _session_close(d) + _SETTLE


def _is_provisional(d: date, fetched_at: datetime) -> bool:
    """A row fetched before its own settle instant may hold a forming bar."""
    return _as_utc(fetched_at) < _session_close(d) + _SETTLE


# ── Trading-day helpers ───────────────────────────────────────────────────────

def most_recent_trading_day() -> date:
    """Return the most recent US market close date (Mon–Fri, no holiday check).

    On weekends returns the preceding Friday. During live market hours today
    is returned (data may still be updating).
    """
    today = _host_today()
    weekday = today.weekday()   # 0=Mon … 6=Sun
    if weekday == 5:             # Saturday → Friday
        return today - timedelta(days=1)
    if weekday == 6:             # Sunday → Friday
        return today - timedelta(days=2)
    return today


def _prev_trading_day() -> date:
    """Return the last fully completed trading day (one session before today)."""
    d = most_recent_trading_day() - timedelta(days=1)
    while d.weekday() >= 5:  # skip Saturday (5) and Sunday (6)
        d -= timedelta(days=1)
    return d


# ── Internal helpers ──────────────────────────────────────────────────────────

def _bar_date(bar: dict) -> date:
    return date.fromisoformat(bar["time"][:10])


async def _store_bars(symbol: str, bars: list[dict], db: AsyncSession) -> set[date]:
    """Upsert a list of OHLCV bar dicts for `symbol` into the DB; return the dates stored.

    Bars may include multi-basis fields (adj_factor, split_factor, div_cash, source);
    if absent they default to None so legacy rows keep their tiingo_legacy backfill.

    Every bar whose day has not settled (``is_settled``) is dropped first, so no writer
    (``get_bars``, ``ingestion_job``) can store a forming daily bar.
    """
    if not bars:
        return set()
    now = _utcnow()
    settled = [b for b in bars if is_settled(_bar_date(b), now)]
    if len(settled) != len(bars):
        logger.debug(
            "historical_store: %s — dropped %d unsettled bar(s) before storing",
            symbol, len(bars) - len(settled),
        )
    bars = settled
    if not bars:
        return set()
    rows = [
        {
            "symbol":       symbol,
            "date":         _bar_date(b),
            "open":         b["open"],
            "high":         b["high"],
            "low":          b["low"],
            "close":        b["close"],
            "volume":       b["volume"],
            "adj_factor":   b.get("adj_factor"),
            "split_factor": b.get("split_factor"),
            "div_cash":     b.get("div_cash"),
            "source":       b.get("source"),
            "fetched_at":   now,
        }
        for b in bars
    ]
    insert = _dialect_insert()
    # Twelve binds per row: keep each statement below asyncpg's 32,767 limit.
    # No commits here: both provider segments and every chunk share the caller's transaction.
    for offset in range(0, len(rows), 500):
        stmt = insert(OhlcvDailyModel).values(rows[offset:offset + 500])
        stmt = stmt.on_conflict_do_update(
            index_elements=["symbol", "date"],
            set_={
                "open":         stmt.excluded.open,
                "high":         stmt.excluded.high,
                "low":          stmt.excluded.low,
                "close":        stmt.excluded.close,
                "volume":       stmt.excluded.volume,
                "adj_factor":   stmt.excluded.adj_factor,
                "split_factor": stmt.excluded.split_factor,
                "div_cash":     stmt.excluded.div_cash,
                "source":       stmt.excluded.source,
                "fetched_at":   stmt.excluded.fetched_at,
            },
        )
        await db.execute(stmt)
    return {r["date"] for r in rows}


async def _read_bars(
    symbol: str, start: date, end: date, db: AsyncSession
) -> list[dict]:
    """Read all stored bars for `symbol` between `start` and `end` (inclusive).

    Returns fully adjusted OHLC (each raw price × adj_factor; volume raw).
    If adj_factor is NULL (legacy tiingo_legacy rows), all four prices are returned as-is.
    """
    result = await db.execute(
        select(OhlcvDailyModel)
        .where(
            OhlcvDailyModel.symbol == symbol,
            OhlcvDailyModel.date >= start,
            OhlcvDailyModel.date <= end,
        )
        .order_by(OhlcvDailyModel.date)
    )
    rows = result.scalars().all()
    out = []
    for row in rows:
        adj = float(row.adj_factor) if row.adj_factor is not None else None

        def _px(raw) -> float:
            x = float(raw)
            return round(x * adj, 6) if adj is not None else x

        out.append({
            "time":   row.date.isoformat(),
            "open":   _px(row.open),
            "high":   _px(row.high),
            "low":    _px(row.low),
            "close":  _px(row.close),
            "volume": int(row.volume),
        })
    return out


async def _last_stored_date(symbol: str, db: AsyncSession) -> date | None:
    """Return the most recent date stored for `symbol`, or None if no data."""
    result = await db.execute(
        select(func.max(OhlcvDailyModel.date))
        .where(OhlcvDailyModel.symbol == symbol)
    )
    return result.scalar_one_or_none()


async def _heal_date(
    symbol: str, start: date, end: date, now: datetime, db: AsyncSession
) -> date | None:
    """Earliest provisional (legacy) row in ``[start, end]`` that has now settled, or None."""
    result = await db.execute(
        select(OhlcvDailyModel.date, OhlcvDailyModel.fetched_at)
        .where(
            OhlcvDailyModel.symbol == symbol,
            OhlcvDailyModel.date >= start,
            OhlcvDailyModel.date <= end,
        )
    )
    candidates = [
        d for d, fetched_at in result.all()
        if fetched_at is not None and _is_provisional(d, fetched_at) and is_settled(d, now)
    ]
    return min(candidates) if candidates else None


def _claim_heal_attempt(symbol: str, heal: date, now: datetime) -> bool:
    """True (and records the attempt) unless this pair was attempted within _HEAL_RETRY."""
    key = (symbol, heal)
    nxt = _heal_next_attempt.get(key)
    if nxt is not None and now < nxt:
        return False
    if len(_heal_next_attempt) > 4096:
        for k in [k for k, v in _heal_next_attempt.items() if v <= now]:
            del _heal_next_attempt[k]
    _heal_next_attempt[key] = now + _HEAL_RETRY
    return True


def _yfinance_fetch(symbol: str, start: date, end: date) -> list[dict]:
    """yfinance daily bars — last-resort fallback. Returns adj prices (adj_factor=1.0)."""
    try:
        import io
        import contextlib
        import yfinance as yf
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            df = yf.download(
                dash_class_ticker(symbol),   # BRK.B -> BRK-B: yfinance's spelling
                start=start.isoformat(),
                end=end.isoformat(),
                progress=False,
                auto_adjust=True,
            )
        if df is None or df.empty:
            return []
        import pandas as pd
        if isinstance(df.columns, pd.MultiIndex):
            df = df.droplevel(1, axis=1)
        rows = []
        for ts, row in df.iterrows():
            rows.append({
                "time":         ts.strftime("%Y-%m-%d"),
                "open":         round(float(row["Open"]),  4),
                "high":         round(float(row["High"]),  4),
                "low":          round(float(row["Low"]),   4),
                "close":        round(float(row["Close"]), 4),
                "volume":       int(row["Volume"]),
                "adj_factor":   1.0,
                "split_factor": 1.0,
                "div_cash":     0.0,
                "source":       "yfinance",
            })
        return rows
    except Exception as exc:
        logger.debug("_yfinance_fetch: failed for %s — %s", symbol, exc)
        return []


async def _fetch_chain(
    symbol: str,
    start: date,
    end: date,
    accept: Callable[[str, list[dict]], Awaitable[bool]] | None = None,
    providers: tuple[str, ...] = ("alpaca", "tiingo", "yfinance"),
) -> list[dict] | None:
    """Provider chain Alpaca → Tiingo → yfinance; the first accepted result wins.

    ``accept(name, bars)`` decides success (and may store); by default any non-empty
    list is accepted. A provider error, including one raised by ``accept``, is logged
    and the next provider is tried. Only ``providers`` are tried, always in that fixed
    order. Returns the accepted bars, or None.
    """
    async def _ok(name: str, bars: list[dict]) -> bool:
        return await accept(name, bars) if accept is not None else bool(bars)

    # 1. Alpaca (primary)
    if "alpaca" in providers:
        try:
            from app.data.alpaca import fetch_daily_bars_single, get_alpaca_client
            alpaca_client = await get_alpaca_client()
            if alpaca_client is not None:
                new_bars = await fetch_daily_bars_single(
                    symbol, start, end, client=alpaca_client
                )
                if await _ok("Alpaca", new_bars):
                    return new_bars
        except Exception as exc:
            logger.warning("historical_store: Alpaca fetch failed for %s — %s", symbol, exc)

    # 2. Tiingo fallback
    if "tiingo" in providers:
        try:
            new_bars = await fetch_historical_candles(symbol, start, end)
            if await _ok("Tiingo", new_bars):
                return new_bars
        except Exception as exc:
            logger.warning("historical_store: Tiingo fetch failed for %s — %s", symbol, exc)

    # 3. yfinance last resort
    if "yfinance" in providers:
        try:
            new_bars = await asyncio.to_thread(_yfinance_fetch, symbol, start, end)
            if await _ok("yfinance", new_bars):
                return new_bars
        except Exception as exc:
            logger.warning(
                "historical_store: yfinance fetch failed for %s — %s", symbol, exc
            )
    return None


async def find_stale_adjustment(symbol: str, db: AsyncSession) -> StaleReport | None:
    """Apply ``stale_reasons`` to every stored row of ``symbol``."""
    result = await db.execute(
        select(
            OhlcvDailyModel.date,
            OhlcvDailyModel.close,
            OhlcvDailyModel.adj_factor,
            OhlcvDailyModel.split_factor,
            OhlcvDailyModel.div_cash,
            OhlcvDailyModel.source,
            OhlcvDailyModel.fetched_at,
        )
        .where(OhlcvDailyModel.symbol == symbol)
        .order_by(OhlcvDailyModel.date)
    )
    state = await db.get(OhlcvHistoryStateModel, symbol)
    return stale_reasons(result.all(), state.verified_seam() if state else None)


async def _fetch_window(symbol: str, start: date, end: date) -> list[dict]:
    """Default refresh fetch: the provider chain over ``[start, end]``. The ``+1`` day is
    request slack (as get_bars' heal) so each provider's ``end`` inclusivity is moot."""
    bars = await _fetch_chain(symbol, start, end + timedelta(days=1)) or []
    return [b for b in bars if _bar_date(b) <= end]


async def refresh_adjustments(
    symbols: list[str],
    fetch: Callable[[str, date, date], Awaitable[list[dict]]] | None = None,
    on_refreshed: Callable[[str], None] | None = None,
) -> dict:
    """Re-fetch and upsert the whole stored window of every stale symbol. Never deletes.

    An empty ``symbols`` list means every symbol in ``ohlcv_daily``. ``fetch`` exists for
    tests; production uses the same coherent prefix/suffix writer as ingestion.
    ``on_refreshed`` is called once per refreshed symbol, right after its confidence
    eviction; the endpoint passes the stock-scan backtest-cache eviction (a service
    must not import a router; TRADING-REVIEW-PHASE-C-HYGIENE T6).
    """
    stale: list[dict] = []
    refreshed: list[str] = []
    failed: list[str] = []
    async with AsyncSessionLocal() as db:
        if not symbols:
            res = await db.execute(
                select(OhlcvDailyModel.symbol).distinct().order_by(OhlcvDailyModel.symbol)
            )
            symbols = [s for (s,) in res.all()]
        for symbol in symbols:
            report = await find_stale_adjustment(symbol, db)
            if report is None:
                continue
            stale.append({
                "symbol":   symbol,
                "reasons":  report.reasons,
                "earliest": report.earliest.isoformat(),
            })
            span = await db.execute(
                select(func.min(OhlcvDailyModel.date), func.max(OhlcvDailyModel.date))
                .where(OhlcvDailyModel.symbol == symbol)
            )
            first, last = span.one()
            try:
                if fetch is None:
                    from app.services.history_backfill import update_history
                    # Release the read transaction before the coherent writer opens its own.
                    await db.rollback()
                    result = await update_history(symbol, first, last, force_backfill=True)
                    stored = result.stored
                else:
                    from app.services.history_basis import history_lock
                    from app.services.history_backfill import _validated, HistorySeamMismatch
                    from app.services.bars_changed import notify_bars_changed
                    from app.models.ohlcv_daily import OhlcvHistoryStateModel
                    async with history_lock(symbol):
                        required = set((await db.execute(select(OhlcvDailyModel.date).where(
                            OhlcvDailyModel.symbol == symbol,
                            OhlcvDailyModel.date >= first, OhlcvDailyModel.date <= last
                        ))).scalars().all())
                        required = {d for d in required if is_settled(d, _utcnow())}
                        bars = await fetch(symbol, first, last)
                        candidate = _validated(bars, first, last)
                        if not candidate or not required <= set(candidate):
                            raise HistorySeamMismatch("refresh omits stored settled dates")
                        stored = await _store_bars(symbol, list(candidate.values()), db)
                        state = await db.get(OhlcvHistoryStateModel, symbol)
                        if state is not None:
                            state.seam_date = state.old_source = state.seam_signature = None
                            state.floor_requested_start = state.floor_date = None
                            state.floor_provider = state.floor_checked_at = None
                            state.window_verified_through = state.window_verified_at = None
                        await db.commit()
                        notify_bars_changed(symbol)
            except Exception as exc:
                await db.rollback()
                logger.warning(
                    "historical_store: adjustment refresh failed for %s — %s", symbol, exc
                )
                failed.append(symbol)
                continue
            if not stored:
                logger.warning(
                    "historical_store: adjustment refresh for %s stored no bars", symbol
                )
                failed.append(symbol)
                continue
            logger.info(
                "historical_store: refreshed adjustment factors for %s (%s..%s, %d bars, %s)",
                symbol, first, last, len(stored) if isinstance(stored, set) else stored, ",".join(report.reasons),
            )
            # The coherent writer already notified cache owners after commit.
            if on_refreshed is not None:
                on_refreshed(symbol)
            refreshed.append(symbol)
    return {
        "checked":   len(symbols),
        "stale":     stale,
        "refreshed": refreshed,
        "failed":    failed,
    }


# ── Public API ────────────────────────────────────────────────────────────────

async def get_bars(
    symbol: str, start: date, end: date, *, require_through: date | None = None,
) -> list[dict]:
    """``require_through`` (BG-SCHEDULE-MAINT): also treat the symbol as stale
    when its last stored bar is older than this date (capped at ``end``). The
    default staleness reference, ``_prev_trading_day()``, follows the HOST date;
    a caller running in the ET evening on a host already past midnight (Friday
    21:30 ET = Saturday in Berlin) would otherwise never fetch that evening's
    settled bar. Pass the ET date of ``last_settle_boundary()``. None keeps the
    old behaviour for every other caller."""
    from app.services.history_basis import history_lock
    async with history_lock(symbol):
        return await _get_bars_locked(symbol, start, end, require_through)


async def _get_bars_locked(
    symbol: str, start: date, end: date, require_through: date | None = None,
) -> list[dict]:
    """Return OHLCV bars for `symbol` from `start` to `end`.

    Algorithm:
    1. Check the DB for the last stored date (fetch rule unchanged, Q-H).
    2. Find the earliest legacy provisional row in range that has settled (heal).
    3. Stale: fetch ``min(last+1, heal) .. end``. Not stale but healing: fetch
       ``heal .. end + 1 day`` (the ``+1`` makes the request independent of each
       provider's ``end`` inclusivity). Providers Alpaca → Tiingo → yfinance: first
       success wins, where success is any non-empty list, or — when healing — the heal
       date actually stored with a new ``fetched_at``. A single-provider symbol
       (``basis_provider`` tiingo/yfinance) asks only its own provider, so no other
       provider's rows are appended to its series between nightly runs.
    4. Return all bars from the DB in the requested range.
    Only settled rows are stored (``_store_bars``). Falls back gracefully: if all
    providers fail and DB has partial data, returns what's there.
    """
    async with AsyncSessionLocal() as db:
        last = await _last_stored_date(symbol, db)
        now = _utcnow()

        stale = (last is None) or (last < min(end, _prev_trading_day()))
        if not stale and require_through is not None:
            stale = last < min(end, require_through)
        heal = await _heal_date(symbol, start, end, now, db)
        if heal is not None and not _claim_heal_attempt(symbol, heal, now):
            heal = None

        fetch_start: date | None = None
        fetch_end = end
        if stale:
            fetch_start = (last + timedelta(days=1)) if last else start
            if heal is not None:
                fetch_start = min(fetch_start, heal)
        elif heal is not None:
            fetch_start, fetch_end = heal, end + timedelta(days=1)

        if fetch_start is not None:
            if heal is not None:
                logger.info(
                    "historical_store: healing provisional row %s for %s (fetch %s..%s)",
                    heal, symbol, fetch_start, fetch_end,
                )

            async def _try(name: str, new_bars: list[dict]) -> bool:
                if not new_bars:
                    return False
                # Nothing past the caller's `end` (the heal-only `+1` day is request slack).
                in_range = [b for b in new_bars if _bar_date(b) <= end]
                try:
                    stored_dates = await _store_bars(symbol, in_range, db)
                    await db.commit()
                except Exception:
                    # Discard earlier chunks before the provider chain retries this session.
                    await db.rollback()
                    raise
                if stored_dates:
                    from app.services.bars_changed import notify_bars_changed
                    notify_bars_changed(symbol)
                logger.debug(
                    "historical_store: %s stored %d bars for %s",
                    name, len(stored_dates), symbol,
                )
                if heal is not None:
                    return heal in stored_dates
                return True

            state = await db.get(OhlcvHistoryStateModel, symbol)
            basis = state.basis_provider if state is not None else None
            providers = (basis,) if basis in ("tiingo", "yfinance") else ("alpaca", "tiingo", "yfinance")
            stored = (await _fetch_chain(
                symbol, fetch_start, fetch_end, accept=_try, providers=providers
            )) is not None
            if heal is not None and not stored:
                logger.warning(
                    "historical_store: no provider returned provisional row %s for %s; "
                    "next attempt after %s", heal, symbol, now + _HEAL_RETRY,
                )

        return await _read_bars(symbol, start, end, db)


# ── Background prefetch ───────────────────────────────────────────────────────

async def _run_prefetch(symbols: list[str], years: int, delay_secs: float) -> None:
    """Background coroutine: sequentially fetch full history for each symbol."""
    global _prefetch_state
    start_time = time.monotonic()
    fetch_end   = date.today()
    fetch_start = fetch_end - timedelta(days=years * 365)
    # Options confidence needs its configured history even when `years` is shorter.
    load_start = min(fetch_start, widest_window_start(fetch_end))

    _prefetch_state.update({
        "status":         "running",
        "total":          len(symbols),
        "done":           0,
        "failed":         0,
        "current_symbol": None,
        "started_at":     datetime.now(timezone.utc).isoformat(),
    })

    try:
        for symbol in symbols:
            _prefetch_state["current_symbol"] = symbol
            _prefetch_state["elapsed_secs"]   = round(time.monotonic() - start_time, 1)
            try:
                # Captured before the read: a refresh evicting this symbol after it
                # makes set_cached drop the confidence computed below (audit R2-F1).
                _bars_gen = conf_generation()
                long_bars = await get_bars(symbol, load_start, fetch_end)
                bars = [b for b in long_bars if b["time"] >= fetch_start.isoformat()]
                _prefetch_state["done"] += 1
                if long_bars:
                    # Warm both live paths' "no override" cache-key shape: the
                    # options path (routers/scan.py) and the stocks path
                    # (routers/stock_scan.py) both key/compute confidence with
                    # atr_mult_target=atr_mult_stop=None ("default" sentinel) unless
                    # the caller supplies a per-scan ATR override (Settings' per-
                    # horizon confidenceGate.atrMult, or a Step-3 panel override) —
                    # the prefetch has no way to know those ahead of a request, so
                    # it only warms the no-override baseline. The only distinction
                    # between the two live paths' baseline keys is scoring_mode
                    # ("stock" vs "options"), which still applies materially
                    # different scoring rules and must stay separate.
                    # Input per mode: "stock" gets the requested `years`,
                    # "options" the longer list (services/confidence_history.py).
                    _inputs = {"stock": bars, "options": long_bars}
                    _variants = ("stock", "options")
                    _combos = [
                        (conf_cache_key(symbol, _d, _h, scoring_mode=_mode), _d, _h, _mode)
                        for _d in ("Bullish", "Bearish")
                        for _h in ("Intraday", "Swing", "Position")
                        for _mode in _variants
                        if _inputs[_mode]
                        and get_cached(conf_cache_key(symbol, _d, _h, scoring_mode=_mode)) is None
                    ]
                    if _combos:
                        _conf_tasks = [
                            asyncio.to_thread(
                                compute_confidence, _inputs[_mode],
                                direction=_d, horizon=_h, scoring_mode=_mode,
                            )
                            for _, _d, _h, _mode in _combos
                        ]
                        _conf_results = await asyncio.gather(
                            *_conf_tasks, return_exceptions=True
                        )
                        for (_ck, _d, _h, _mode), _res in zip(_combos, _conf_results):
                            if isinstance(_res, BaseException):
                                logger.debug(
                                    "prefetch: confidence pre-warm failed %s/%s/%s/%s — %s",
                                    symbol, _d, _h, _mode, _res,
                                )
                            elif _mode == "stock" or has_complete_history(_h, long_bars):
                                await set_cached(_ck, {
                                    "confidence": _res.confidence,
                                    "sample_size": _res.sample_size,
                                }, bars_generation=_bars_gen)
            except Exception as exc:
                logger.warning("historical_store prefetch: %s failed — %s", symbol, exc)
                _prefetch_state["failed"] += 1
            # Rate-limit: respect Tiingo's free-tier daily quota.
            await asyncio.sleep(delay_secs)

        _prefetch_state.update({
            "status":         "completed",
            "current_symbol": None,
            "elapsed_secs":   round(time.monotonic() - start_time, 1),
        })
        logger.info(
            "historical_store prefetch complete: %d done, %d failed in %.0fs",
            _prefetch_state["done"], _prefetch_state["failed"], _prefetch_state["elapsed_secs"],
        )
    except Exception as exc:
        _prefetch_state.update({
            "status":         "error",
            "current_symbol": None,
            "elapsed_secs":   round(time.monotonic() - start_time, 1),
        })
        logger.error("historical_store prefetch crashed: %s", exc, exc_info=True)


def prefetch_universe(symbols: list[str], years: int = 5, delay_secs: float = 0.5) -> None:
    """Start (or restart) the background prefetch job.

    delay_secs=0.5 → ~2 req/s.  For Tiingo free tier (500 req/day), pre-fetching
    250 symbols per session stays within quota.  Set delay_secs=0.1 for paid plans.
    """
    global _prefetch_task, _prefetch_state
    if _prefetch_state.get("status") == "running":
        logger.warning("historical_store: prefetch already running — ignoring new request")
        return
    _prefetch_task = asyncio.create_task(
        _run_prefetch(symbols, years, delay_secs)
    )


def get_prefetch_status() -> dict:
    """Return a copy of the current prefetch state."""
    return dict(_prefetch_state)


# ── Read-only as-of trend input adapter (P02.2 / #939, T3 / #1132) ───────────

def _with_role(series: AsOfSeries, role: str) -> AsOfSeries:
    from dataclasses import replace

    return replace(
        series,
        role=role,
        diagnostic=replace(series.diagnostic, role=role),
    )


def _unavailable_series(
    symbol: str,
    timeframe: str,
    role: str,
    *,
    as_of_dt: datetime,
    reason: str,
    required_warmup_bars: int | None = None,
    settle_lag: timedelta = _SETTLE,
) -> AsOfSeries:
    from app.scoring.trend_assessment import (
        AsOfSeries,
        SourceDiagnostic,
        TRIAL_WARMUP_BARS,
        _INTRADAY_COMPLETION_SECONDS,
        _format_calendar_session_basis,
        last_completed_period_end,
    )

    eff_warmup = (
        TRIAL_WARMUP_BARS[timeframe]
        if required_warmup_bars is None
        else required_warmup_bars
    )
    if timeframe in _INTRADAY_COMPLETION_SECONDS:
        expected_latest = as_of_dt.astimezone(MARKET_TZ).date()
        session_basis = f"intraday:{timeframe}"
    else:
        expected_latest = last_completed_period_end(timeframe, as_of_dt, settle_lag)
        session_basis = _format_calendar_session_basis(expected_latest, settle_lag)
    return AsOfSeries(
        symbol=symbol,
        timeframe=timeframe,
        role=role,
        bars=(),
        forming_observation=None,
        diagnostic=SourceDiagnostic(
            symbol=symbol,
            timeframe=timeframe,
            role=role,
            freshness="Unavailable",
            as_of=as_of_dt,
            session_basis=session_basis,
            latest_bar_date=None,
            latest_bar_timestamp=None,
            expected_latest_date=expected_latest,
            coverage_bars=0,
            required_warmup_bars=eff_warmup,
            warmup_complete=False,
            reasons=(reason,),
            cache_safe=False,
        ),
    )


async def read_as_of_raw_rows(
    symbol: str,
    start: date,
    end: date,
    *,
    as_of: datetime,
    db: AsyncSession | None = None,
) -> tuple[list[dict], dict | None]:
    """Read raw (unscaled) ``ohlcv_daily`` rows plus provenance and ``verified_seam``.

    Caps ``end`` at ``as_of``'s ET calendar date. Strictly read-only: never calls
    a provider fetcher, never writes, and never commits.
    """
    from app.scoring.trend_assessment import _require_aware

    as_of_dt = _require_aware(as_of, "as_of")
    effective_end = min(end, as_of_dt.astimezone(MARKET_TZ).date())

    async def _query(session: AsyncSession) -> tuple[list[dict], dict | None]:
        result = await session.execute(
            select(OhlcvDailyModel)
            .where(
                OhlcvDailyModel.symbol == symbol,
                OhlcvDailyModel.date >= start,
                OhlcvDailyModel.date <= effective_end,
            )
            .order_by(OhlcvDailyModel.date)
        )
        rows = result.scalars().all()
        state = await session.get(OhlcvHistoryStateModel, symbol)
        out = [
            {
                "time": row.date.isoformat(),
                "open": float(row.open),
                "high": float(row.high),
                "low": float(row.low),
                "close": float(row.close),
                "volume": int(row.volume),
                "adj_factor": float(row.adj_factor) if row.adj_factor is not None else None,
                "split_factor": float(row.split_factor) if row.split_factor is not None else None,
                "div_cash": float(row.div_cash) if row.div_cash is not None else None,
                "source": row.source,
                "fetched_at": _as_utc(row.fetched_at) if row.fetched_at is not None else None,
            }
            for row in rows
        ]
        verified_seam = state.verified_seam() if state is not None else None
        return out, verified_seam

    if db is not None:
        return await _query(db)
    async with AsyncSessionLocal() as session:
        return await _query(session)


async def get_as_of_series(
    symbol: str,
    start: date,
    end: date,
    *,
    as_of: datetime,
    timeframe: str = "daily",
    role: str = "primary",
    required_warmup_bars: int | None = None,
    settle_lag: timedelta = _SETTLE,
    allow_post_as_of_fetch: bool = False,
    require_coherent_basis: bool = True,
    db: AsyncSession | None = None,
) -> AsOfSeries:
    """Read-only as-of validated ``AsOfSeries`` for ``symbol``.

    - ``"daily"``: reads raw rows via ``read_as_of_raw_rows`` and validates them.
    - ``"weekly"`` / ``"monthly"``: widens the internal DB ``start`` back to the
      first NYSE trading day of ``start``'s week/month without ever widening
      ``end``, then resamples via ``aggregate_settled_bars``.
    - intraday (``"5min"``, ``"15min"``, ``"1h"``, ``"4h"``): returns an
      ``Unavailable`` series with reason ``"intraday_history_unavailable"``.
    """
    from app.scoring.trend_assessment import (
        _INTRADAY_COMPLETION_SECONDS,
        _require_aware,
        _validate_timeframe,
        aggregate_settled_bars,
        first_trading_day_of_month,
        first_trading_day_of_week,
        validate_as_of_series,
    )

    as_of_dt = _require_aware(as_of, "as_of")
    tf = _validate_timeframe(timeframe)
    if tf in _INTRADAY_COMPLETION_SECONDS:
        return _unavailable_series(
            symbol,
            tf,
            role,
            as_of_dt=as_of_dt,
            reason="intraday_history_unavailable",
            required_warmup_bars=required_warmup_bars,
            settle_lag=settle_lag,
        )

    if tf == "daily":
        raw_rows, seam = await read_as_of_raw_rows(
            symbol, start, end, as_of=as_of_dt, db=db
        )
        return validate_as_of_series(
            symbol,
            raw_rows,
            as_of=as_of_dt,
            prices_are_raw=True,
            timeframe="daily",
            role=role,
            required_warmup_bars=required_warmup_bars,
            settle_lag=settle_lag,
            requested_start=start,
            requested_end=end,
            allow_post_as_of_fetch=allow_post_as_of_fetch,
            require_coherent_basis=require_coherent_basis,
            verified_seam=seam,
        )

    # weekly / monthly: widen start to period start, never widen end past caller's end.
    read_start = (
        first_trading_day_of_week(start)
        if tf == "weekly"
        else first_trading_day_of_month(start.year, start.month)
    )
    raw_rows, seam = await read_as_of_raw_rows(
        symbol, read_start, end, as_of=as_of_dt, db=db
    )
    daily_series = validate_as_of_series(
        symbol,
        raw_rows,
        as_of=as_of_dt,
        prices_are_raw=True,
        timeframe="daily",
        role=role,
        required_warmup_bars=0,
        settle_lag=settle_lag,
        requested_start=read_start,
        requested_end=end,
        allow_post_as_of_fetch=allow_post_as_of_fetch,
        require_coherent_basis=require_coherent_basis,
        verified_seam=seam,
    )
    return aggregate_settled_bars(
        daily_series,
        tf,
        as_of=as_of_dt,
        role=role,
        required_warmup_bars=required_warmup_bars,
        settle_lag=settle_lag,
    )


async def get_as_of_benchmarks(
    symbol: str,
    start: date,
    end: date,
    *,
    as_of: datetime,
    market_symbol: str = "SPY",
    timeframe: str = "daily",
    required_warmup_bars: int | None = None,
    allow_post_as_of_fetch: bool = False,
    db: AsyncSession | None = None,
) -> BenchmarkSet:
    """Resolve broad market, sector (via ``sector_map``), and self-history series.

    Unknown sectors return an ``Unavailable`` sector series with reason
    ``"sector_benchmark_unknown"`` (never neutral).
    """
    from app.data.sector_map import sector_for_symbol
    from app.scoring.trend_assessment import _require_aware, _validate_timeframe, build_benchmark_set

    as_of_dt = _require_aware(as_of, "as_of")
    tf = _validate_timeframe(timeframe)
    sector_name, sector_etf = sector_for_symbol(symbol)

    market_series = await get_as_of_series(
        market_symbol,
        start,
        end,
        as_of=as_of_dt,
        timeframe=tf,
        role="market_benchmark",
        required_warmup_bars=required_warmup_bars,
        allow_post_as_of_fetch=allow_post_as_of_fetch,
        db=db,
    )
    if sector_etf is None:
        sector_series = _unavailable_series(
            "",
            tf,
            "sector_benchmark",
            as_of_dt=as_of_dt,
            reason="sector_benchmark_unknown",
            required_warmup_bars=required_warmup_bars,
            settle_lag=_SETTLE,
        )
    else:
        sector_series = await get_as_of_series(
            sector_etf,
            start,
            end,
            as_of=as_of_dt,
            timeframe=tf,
            role="sector_benchmark",
            required_warmup_bars=required_warmup_bars,
            allow_post_as_of_fetch=allow_post_as_of_fetch,
            db=db,
        )
    self_series = await get_as_of_series(
        symbol,
        start,
        end,
        as_of=as_of_dt,
        timeframe=tf,
        role="self_benchmark",
        required_warmup_bars=required_warmup_bars,
        allow_post_as_of_fetch=allow_post_as_of_fetch,
        db=db,
    )
    return build_benchmark_set(
        market_series,
        sector_series,
        self_series,
        sector_name=sector_name,
        sector_etf=sector_etf,
    )


async def get_as_of_trend_inputs(
    symbol: str,
    horizon_preset: str,
    *,
    as_of: datetime,
    start: date | None = None,
    market_symbol: str = "SPY",
    intraday_bars: Mapping[str, list[dict]] | None = None,
    intraday_prices_are_raw: bool | None = None,
    feed_lag_seconds: Mapping[str, int] | int = 0,
    allow_post_as_of_fetch: bool = False,
    db: AsyncSession | None = None,
) -> TrendInputBundle:
    """Build a read-only ``TrendInputBundle`` for one symbol and ADR 0005 preset.

    - Loads daily bars for ``symbol`` once (read-only) and derives daily, weekly,
      monthly, and ``self_benchmark`` series from that single snapshot.
    - When ``intraday_bars`` is provided, ``intraday_prices_are_raw`` MUST be an
      explicit ``bool`` (otherwise raises ``ValueError``).
    - ``feed_lag_seconds`` accepts either a per-timeframe ``Mapping[str, int]``
      or a scalar ``int`` gated strictly to ``_TRADIER_INTRADAY_INTERVALS``
      (``0`` for ``"1h"``/``"4h"``). Negative or ``bool`` values raise
      ``ValueError``.
    - Omitted intraday timeframes yield ``Unavailable`` with reason
      ``"intraday_history_unavailable"``; daily bars are never substituted.
    """
    from app.data.market import _TRADIER_INTRADAY_INTERVALS
    from app.data.sector_map import sector_for_symbol
    from app.scoring.trend_assessment import (
        _INTRADAY_COMPLETION_SECONDS,
        _require_aware,
        _validate_feed_lag_seconds,
        aggregate_settled_bars,
        build_benchmark_set,
        build_trend_input_bundle,
        first_trading_day_of_month,
        first_trading_day_of_week,
        resolve_timeframe_spec,
        validate_as_of_series,
    )

    as_of_dt = _require_aware(as_of, "as_of")
    spec = resolve_timeframe_spec(horizon_preset)

    if intraday_bars is not None and not isinstance(intraday_prices_are_raw, bool):
        raise ValueError(
            "intraday_prices_are_raw must be an explicit bool when intraday_bars is provided"
        )

    if isinstance(feed_lag_seconds, Mapping):
        for raw_lag in feed_lag_seconds.values():
            _validate_feed_lag_seconds(raw_lag)
    else:
        _validate_feed_lag_seconds(feed_lag_seconds)

    def _lag_for_tf(tf: str) -> int:
        if isinstance(feed_lag_seconds, Mapping):
            return _validate_feed_lag_seconds(feed_lag_seconds.get(tf, 0))
        return feed_lag_seconds if tf in _TRADIER_INTRADAY_INTERVALS else 0

    all_tfs = (*spec.primary, spec.pullback, spec.trigger)
    end = as_of_dt.astimezone(MARKET_TZ).date()
    if start is not None:
        eff_start = start
    elif "monthly" in all_tfs:
        eff_start = end - timedelta(days=900)
    elif "weekly" in all_tfs:
        eff_start = end - timedelta(days=450)
    else:
        eff_start = end - timedelta(days=365)

    daily_read_start = eff_start
    if "monthly" in all_tfs:
        daily_read_start = min(
            daily_read_start, first_trading_day_of_month(eff_start.year, eff_start.month)
        )
    if "weekly" in all_tfs:
        daily_read_start = min(daily_read_start, first_trading_day_of_week(eff_start))

    raw_rows, seam = await read_as_of_raw_rows(
        symbol, daily_read_start, end, as_of=as_of_dt, db=db
    )
    wide_daily = validate_as_of_series(
        symbol,
        raw_rows,
        as_of=as_of_dt,
        prices_are_raw=True,
        timeframe="daily",
        role="daily_base",
        settle_lag=_SETTLE,
        requested_start=daily_read_start,
        requested_end=end,
        allow_post_as_of_fetch=allow_post_as_of_fetch,
        verified_seam=seam,
    )
    if daily_read_start < eff_start:
        eff_start_iso = eff_start.isoformat()
        narrow_rows = [r for r in raw_rows if r["time"] >= eff_start_iso]
        narrow_daily = validate_as_of_series(
            symbol,
            narrow_rows,
            as_of=as_of_dt,
            prices_are_raw=True,
            timeframe="daily",
            role="daily_base",
            settle_lag=_SETTLE,
            requested_start=eff_start,
            requested_end=end,
            allow_post_as_of_fetch=allow_post_as_of_fetch,
            verified_seam=seam,
        )
    else:
        narrow_daily = wide_daily

    agg_cache: dict[str, AsOfSeries] = {}

    def _resolve_role_series(tf: str, role: str) -> AsOfSeries:
        if tf in _INTRADAY_COMPLETION_SECONDS:
            if intraday_bars is None or tf not in intraday_bars:
                return _unavailable_series(
                    symbol,
                    tf,
                    role,
                    as_of_dt=as_of_dt,
                    reason="intraday_history_unavailable",
                    settle_lag=_SETTLE,
                )
            assert isinstance(intraday_prices_are_raw, bool)
            return validate_as_of_series(
                symbol,
                intraday_bars[tf],
                as_of=as_of_dt,
                prices_are_raw=intraday_prices_are_raw,
                timeframe=tf,
                role=role,
                settle_lag=_SETTLE,
                feed_lag_seconds=_lag_for_tf(tf),
                allow_post_as_of_fetch=allow_post_as_of_fetch,
            )
        if tf == "daily":
            return _with_role(narrow_daily, role)
        if tf not in agg_cache:
            agg_cache[tf] = aggregate_settled_bars(
                wide_daily,
                tf,
                as_of=as_of_dt,
                role=role,
                settle_lag=_SETTLE,
            )
        return _with_role(agg_cache[tf], role)

    primary_series = tuple(_resolve_role_series(tf, "primary") for tf in spec.primary)
    pullback_series = _resolve_role_series(spec.pullback, "pullback")
    trigger_series = _resolve_role_series(spec.trigger, "trigger")

    sector_name, sector_etf = sector_for_symbol(symbol)
    market_series = await get_as_of_series(
        market_symbol,
        eff_start,
        end,
        as_of=as_of_dt,
        timeframe="daily",
        role="market_benchmark",
        allow_post_as_of_fetch=allow_post_as_of_fetch,
        db=db,
    )
    if sector_etf is None:
        sector_series = _unavailable_series(
            "",
            "daily",
            "sector_benchmark",
            as_of_dt=as_of_dt,
            reason="sector_benchmark_unknown",
            settle_lag=_SETTLE,
        )
    else:
        sector_series = await get_as_of_series(
            sector_etf,
            eff_start,
            end,
            as_of=as_of_dt,
            timeframe="daily",
            role="sector_benchmark",
            allow_post_as_of_fetch=allow_post_as_of_fetch,
            db=db,
        )
    self_series = _with_role(narrow_daily, "self_benchmark")
    benchmarks = build_benchmark_set(
        market_series,
        sector_series,
        self_series,
        sector_name=sector_name,
        sector_etf=sector_etf,
    )
    return build_trend_input_bundle(
        symbol=symbol,
        horizon_preset=horizon_preset,
        as_of=as_of_dt,
        primary_series=primary_series,
        pullback_series=pullback_series,
        trigger_series=trigger_series,
        benchmarks=benchmarks,
        spec=spec,
    )
