"""DB-first cache for SEC EDGAR fundamentals data.

Public API:
- get_fundamentals(symbol, staleness_days)  : DB-first lookup; fetches from EDGAR on miss/stale.
- prefetch_universe(symbols, staleness_days): Rate-limited background job; call from a thread.
- get_prefetch_status()                     : Returns current prefetch job state dict.

Only rows written by the current EDGAR reader (`source` == READER_VERSION) count as
cached; older rows are kept and returned only when a refetch yields nothing.

Rows are upserted on composite PK (symbol, fiscal_period_end) via session.merge(), so
re-running prefetch is always safe and idempotent.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models.fundamentals import FundamentalsModel

logger = logging.getLogger(__name__)

# ── Prefetch progress state (module-level singleton) ─────────────────────────

_prefetch_status: dict[str, Any] = {
    "total":       0,
    "done":        0,
    "failed":      0,
    "in_progress": False,
}

# ── Helper: DB row → FundamentalsSnapshot ────────────────────────────────────

def _row_to_snapshot(row: FundamentalsModel):
    """Convert a FundamentalsModel DB row back to a FundamentalsSnapshot.

    Growth rates (revenue_growth_yoy, eps_growth_yoy, share_growth_yoy) are read
    directly from the DB columns where they were persisted at EDGAR fetch time.
    Margins, ratios, and FCF are recomputed from the stored raw fields because they
    are not stored as columns (they are always derivable from raw values).
    `not_applicable` is rebuilt from the stored industry code.
    Prior-year raw values are not stored in the DB and remain None on cache hits.
    """
    from app.data.edgar import FundamentalsSnapshot, _safe_div, not_applicable_for_sic

    def _d(val) -> Decimal | None:
        """Cast a Numeric/Decimal column value to Decimal, or None."""
        if val is None:
            return None
        return Decimal(str(val))

    rev        = _d(row.revenue)
    gross      = _d(row.gross_profit)
    op_income  = _d(row.operating_income)
    ocf        = _d(row.op_cash_flow)
    capex      = _d(row.capex)
    total_debt = _d(row.total_debt)
    eq         = _d(row.stockholders_eq)
    ca         = _d(row.current_assets)
    cl         = _d(row.current_liab)

    fcf = (ocf - capex) if (ocf is not None and capex is not None) else ocf

    return FundamentalsSnapshot(
        symbol            = row.symbol,
        fiscal_period_end = row.fiscal_period_end,
        filed_date        = row.filed_date,
        cik               = row.cik or "",
        revenue           = rev,
        net_income        = _d(row.net_income),
        eps_diluted       = _d(row.eps_diluted),
        gross_profit      = gross,
        operating_income  = op_income,
        op_cash_flow      = ocf,
        capex             = capex,
        total_debt        = total_debt,
        stockholders_eq   = eq,
        current_assets    = ca,
        current_liab      = cl,
        shares_diluted    = _d(row.shares_diluted),
        # Derived — recomputed from raw fields
        gross_margin      = _safe_div(gross, rev),
        operating_margin  = _safe_div(op_income, rev),
        fcf               = fcf,
        debt_to_equity    = _safe_div(total_debt, eq),
        current_ratio     = _safe_div(ca, cl),
        # Growth rates stored in DB and read back here
        revenue_growth_yoy  = float(row.revenue_growth_yoy) if row.revenue_growth_yoy is not None else None,
        eps_growth_yoy      = float(row.eps_growth_yoy)     if row.eps_growth_yoy     is not None else None,
        share_growth_yoy    = float(row.share_growth_yoy)   if row.share_growth_yoy   is not None else None,
        # Prior-year raw — not stored in DB
        prev_revenue        = None,
        prev_eps_diluted    = None,
        prev_shares_diluted = None,
        sic               = row.sic,
        not_applicable    = not_applicable_for_sic(row.sic),
    )


# ── Helper: FundamentalsSnapshot → FundamentalsModel (for upsert) ─────────────

def _snapshot_to_model(snap) -> FundamentalsModel:
    """Build a FundamentalsModel instance from a FundamentalsSnapshot for upsert."""
    from app.data.edgar import READER_VERSION

    return FundamentalsModel(
        symbol            = snap.symbol,
        fiscal_period_end = snap.fiscal_period_end,
        filed_date        = snap.filed_date,
        cik               = snap.cik,
        revenue           = snap.revenue,
        net_income        = snap.net_income,
        eps_diluted       = snap.eps_diluted,
        gross_profit      = snap.gross_profit,
        operating_income  = snap.operating_income,
        op_cash_flow      = snap.op_cash_flow,
        capex             = snap.capex,
        total_debt        = snap.total_debt,
        stockholders_eq   = snap.stockholders_eq,
        current_assets    = snap.current_assets,
        current_liab      = snap.current_liab,
        shares_diluted      = snap.shares_diluted,
        revenue_growth_yoy  = snap.revenue_growth_yoy,
        eps_growth_yoy      = snap.eps_growth_yoy,
        share_growth_yoy    = snap.share_growth_yoy,
        sic                 = snap.sic,
        source              = READER_VERSION,
        fetched_at          = datetime.now(timezone.utc),
    )


# ── Public API ─────────────────────────────────────────────────────────────────

async def get_fundamentals(symbol: str, staleness_days: int = 90, _session_maker=None):
    """Return a FundamentalsSnapshot for `symbol`, using the DB as a cache.

    Algorithm:
    1. Query the DB rows written by the current reader version (fiscal_period_end DESC).
    2. The first one fetched within staleness_days → return it.
    3. Otherwise fetch fresh data via edgar.get_snapshot(); upsert and return it.
    4. If that returns nothing → the newest stored row of any version (possibly old).
    5. Return None on any error, or when there is neither EDGAR data nor a row.

    _session_maker: pass a thread-local async_sessionmaker when calling from a
    background thread to avoid asyncpg "Future attached to different loop" errors.
    Defaults to the main app's AsyncSessionLocal.
    """
    from app.data.edgar import READER_VERSION, get_snapshot

    session_maker = _session_maker if _session_maker is not None else AsyncSessionLocal
    try:
        async with session_maker() as db:
            newest_first = (
                select(FundamentalsModel)
                .where(FundamentalsModel.symbol == symbol)
                .order_by(FundamentalsModel.fiscal_period_end.desc())
            )

            # 1-2. Fresh row from the current reader. Not only the latest period: a
            # refetch may land on an earlier one than a stale row holds.
            result = await db.execute(
                newest_first.where(FundamentalsModel.source == READER_VERSION)
            )
            cutoff = datetime.now(timezone.utc) - timedelta(days=staleness_days)
            for row in result.scalars():
                fetched_at = row.fetched_at
                # Ensure tz-aware for comparison
                if fetched_at is not None:
                    if fetched_at.tzinfo is None:
                        fetched_at = fetched_at.replace(tzinfo=timezone.utc)
                    if fetched_at >= cutoff:
                        logger.debug(
                            "fundamentals_store: cache hit for %s (fetched %s)",
                            symbol, fetched_at.date(),
                        )
                        return _row_to_snapshot(row)

            # 3. Fetch fresh from EDGAR (blocking I/O → run in thread)
            logger.debug("fundamentals_store: fetching EDGAR snapshot for %s", symbol)
            snap = await asyncio.to_thread(get_snapshot, symbol)
            if snap is None:
                logger.debug("fundamentals_store: no EDGAR data for %s", symbol)
                # 4. Keep an old row readable rather than blanking the company.
                old = (await db.execute(newest_first.limit(1))).scalar_one_or_none()
                return _row_to_snapshot(old) if old is not None else None

            # Upsert via merge (handles composite PK naturally)
            model = _snapshot_to_model(snap)
            await db.merge(model)
            await db.commit()
            logger.debug(
                "fundamentals_store: upserted fundamentals for %s (period %s)",
                symbol, snap.fiscal_period_end,
            )
            return snap

    except Exception as exc:
        logger.error(
            "fundamentals_store: error fetching %s — %s", symbol, exc, exc_info=True
        )
        return None


def prefetch_universe(symbols: list[str], staleness_days: int = 90) -> None:
    """Prefetch fundamentals for all symbols (blocking; call from a background thread).

    Runs all fetches in a single event loop with a semaphore to cap concurrent
    EDGAR requests at 4.  A 150 ms sleep runs outside the semaphore after each task
    completes — this does not hold the slot, so DB cache-hit tasks release
    immediately and the next waiter can proceed.  EDGAR calls are still rate-limited
    because each coroutine sleeps before re-competing for the semaphore.

    Updates _prefetch_status in-place so callers can poll get_prefetch_status().
    """
    global _prefetch_status

    _prefetch_status.update({
        "total":       len(symbols),
        "done":        0,
        "failed":      0,
        "in_progress": True,
    })

    async def _run_all() -> None:
        # Create a dedicated engine for this thread's event loop.
        # asyncio.run() creates a new loop; re-using the main app's asyncpg engine
        # from a different loop causes "Future attached to different loop" errors.
        from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession as _AS
        from app.config import get_settings
        _engine = create_async_engine(get_settings().DATABASE_URL, future=True)
        _sfactory = async_sessionmaker(
            _engine, class_=_AS, expire_on_commit=False, autoflush=False, autocommit=False,
        )
        sem = asyncio.Semaphore(4)

        async def _fetch_one(symbol: str) -> None:
            async with sem:
                try:
                    snap = await get_fundamentals(symbol, staleness_days, _session_maker=_sfactory)
                    if snap is not None:
                        _prefetch_status["done"] += 1
                    else:
                        _prefetch_status["failed"] += 1
                except Exception as exc:
                    logger.warning("fundamentals_store prefetch: %s failed — %s", symbol, exc)
                    _prefetch_status["failed"] += 1
                # Warm the valuation caches (quarterly EPS, split list) so the
                # Analysis page never waits on the SEC. Best effort: it never
                # changes the fundamentals counts above.
                try:
                    from app.data import edgar
                    await asyncio.to_thread(edgar.prefetch_valuation_inputs, symbol)
                except Exception as exc:
                    logger.warning("fundamentals_store prefetch: valuation inputs for %s failed — %s", symbol, exc)
            # Sleep AFTER releasing the semaphore so DB cache-hit tasks do not hold
            # a slot while idle.  This still rate-limits EDGAR when a fetch occurred
            # because the next acquire on this coroutine is delayed by 150 ms.
            await asyncio.sleep(0.15)

        try:
            await asyncio.gather(*[_fetch_one(s) for s in symbols])
        finally:
            await _engine.dispose()

    try:
        asyncio.run(_run_all())
    except Exception as exc:
        logger.error("fundamentals_store prefetch: run failed — %s", exc)

    _prefetch_status["in_progress"] = False
    logger.info(
        "fundamentals_store prefetch complete: %d done, %d failed",
        _prefetch_status["done"],
        _prefetch_status["failed"],
    )


def get_prefetch_status() -> dict:
    """Return a copy of the current prefetch status dict."""
    return dict(_prefetch_status)
