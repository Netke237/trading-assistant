"""The `valuation` section of the analyze response (Analysis page, Phase 1, T4).

Read-only. Gathers the inputs for `valuation.assess` and maps the outcome to the
response model. It never touches the score, `stock_status` or any gate flag.

Raw closes come ONLY from `ohlcv_daily` rows whose `source` is 'alpaca' or
'tiingo' (the two providers that store raw OHLC). yfinance rows hold closes
already adjusted for splits and dividends, `tiingo_legacy` rows are used as-is,
and a row with no source is unknown: none of those are readings, they are only
counted. `split_factor` and `adj_factor` are never read. No provider fetch.

Safety rule: whenever split data is missing, unknown or doubtful the section says
"valuation unavailable" with a plain reason and carries no number.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date

from sqlalchemy import select

from app.data.edgar import get_eps_series, get_splits
from app.data.sector_map import sector_for_symbol
from app.database import AsyncSessionLocal
from app.models.ohlcv_daily import OhlcvDailyModel
from app.schemas.stock_scan import (
    ValuationOut, ValuationPercentileOut, ValuationPointOut, ValuationSplitOut,
    ValuationWindowOut,
)
from app.services.config_loader import load_valuation_cfg
from app.services.valuation import NOT_MEANINGFUL_SECTORS, RawBar, Split, ValuationResult, assess

_log = logging.getLogger(__name__)

RAW_SOURCES = ("alpaca", "tiingo")
FETCH_TIMEOUT_SECONDS = 30.0
PRICE_JUMP = 1.3              # live price vs last raw close: this far off = a split may have gone ex today
JUMP_EXPLAINED_TOLERANCE = 0.15
_CIK_RESOLVED = "resolved-by-eps-fetch"   # get_eps_series only returns a series for a symbol with a CIK

REASON_TEXT = {
    "no_cik": "No company filings on record for this symbol (a fund, an index or a non-US company), so there are no earnings to value.",
    "index": "An index has no earnings, so there is no valuation.",
    "eps_fetch_failed": "Earnings data could not be fetched from the SEC just now.",
    "too_few_quarters": "Fewer than four reported quarters of earnings per share are available.",
    "losing_money": "The company lost money over the last twelve months, so a price-to-earnings reading means nothing.",
    "near_zero": "Earnings over the last twelve months are close to zero, which makes the price-to-earnings reading meaningless.",
    "business_type": "A price-to-earnings valuation does not describe this kind of business (banks, insurers, real estate trusts).",
    "no_reading_today": "There is no valid price-to-earnings reading for the latest price.",
    "stale_eps": "The latest earnings report is too old to value against.",
    "price_history_not_raw": "The stored price history is not in raw (unadjusted) form, so it cannot be compared with reported earnings.",
    "split_history_unknown": "The stock split history could not be confirmed, so no valuation is shown.",
    "split_history_inconsistent": "A price jump looks like a stock split that is missing from the split list, so no valuation is shown.",
    "thin_window": "Too few priced days with a valid reading to draw valuation lines.",
    "valuation_failed": "The valuation could not be worked out just now.",
}

_NOTE_OK = ("A display convention built from the stock's own past price-to-earnings readings: "
            "not a price target, not intrinsic value and not a backtest. It does not change the score.")
_NOTE_NO = "Valuation unavailable. This does not change the score or the status."


def unavailable(reason: str, **kw) -> ValuationOut:
    return ValuationOut(available=False, reason=reason,
                        reason_text=REASON_TEXT.get(reason, REASON_TEXT["valuation_failed"]),
                        note=_NOTE_NO, **kw)


async def read_raw_bars(symbol: str) -> tuple[list[RawBar], int]:
    """(raw closes oldest first, count of stored bars that are not raw).

    Only rows with source in RAW_SOURCES and a positive close are raw."""
    async with AsyncSessionLocal() as db:
        res = await db.execute(
            select(OhlcvDailyModel.date, OhlcvDailyModel.close, OhlcvDailyModel.source)
            .where(OhlcvDailyModel.symbol == symbol.upper())
            .order_by(OhlcvDailyModel.date))
        rows = res.all()
    bars: list[RawBar] = []
    non_raw = 0
    for day, close, source in rows:
        if source in RAW_SOURCES and close is not None and float(close) > 0:
            bars.append(RawBar(day=day, close=float(close)))
        else:
            non_raw += 1
    return bars, non_raw


def _to_out(res: ValuationResult) -> ValuationOut:
    if not res.available:
        return unavailable(
            res.reason or "valuation_failed", price_as_of=res.price_as_of, eps_as_of=res.eps_as_of,
            stale_eps=res.stale_eps, splits=[ValuationSplitOut(ex_date=d, ratio=r) for d, r in res.splits])
    pct = res.percentile
    return ValuationOut(
        available=True, note=_NOTE_OK, price_as_of=res.price_as_of, eps_as_of=res.eps_as_of,
        stale_eps=res.stale_eps, latest_ttm_eps=res.latest_ttm_eps, non_raw_bars=res.non_raw_bars,
        splits=[ValuationSplitOut(ex_date=d, ratio=r) for d, r in res.splits],
        percentile=ValuationPercentileOut(
            richer_than=pct.richer_than, cheaper_than=pct.cheaper_than, years=pct.years,
            first=pct.first, last=pct.last, readings=pct.readings) if pct else None,
        windows=[ValuationWindowOut(
            years=w.years, available=w.available, reason=w.reason, window_start=w.window_start,
            sample_start=w.sample_start, sample_end=w.sample_end, readings=w.readings,
            excluded_bars=w.excluded_bars, multiple_cap=w.multiple_cap, reference=w.reference,
            sigma=w.sigma, k=w.k, latest_reading_date=w.latest_reading_date, current=w.current,
            no_reading_reason=w.no_reading_reason,
            points=[ValuationPointOut(day=p.day, cheap=p.cheap, fair=p.fair, rich=p.rich, pe=p.pe)
                    for p in w.points]) for w in res.windows])


async def latest_raw_close(symbol: str) -> float | None:
    """Newest raw close, or None (no raw bar, or the read failed)."""
    try:
        async with AsyncSessionLocal() as db:
            res = await db.execute(
                select(OhlcvDailyModel.close)
                .where(OhlcvDailyModel.symbol == symbol.upper(), OhlcvDailyModel.source.in_(RAW_SOURCES),
                       OhlcvDailyModel.close > 0)
                .order_by(OhlcvDailyModel.date.desc()).limit(1))
            row = res.first()
        return float(row[0]) if row else None
    except Exception as exc:  # noqa: BLE001 -- unreadable: the jump check is skipped, not guessed
        _log.warning("latest raw close for %s unreadable: %s", symbol, exc)
        return None


def _jumped(live_price: float | None, last_close: float | None) -> bool:
    if not live_price or not last_close or live_price <= 0 or last_close <= 0:
        return False
    r = live_price / last_close
    return r >= PRICE_JUMP or r <= 1 / PRICE_JUMP


def _jump_explained(splits: list[Split], newest: date, live_price: float, last_close: float) -> bool:
    """A split with an ex-date after the last raw bar whose ratio accounts for the move."""
    r = live_price / last_close
    return any(s.ex_date > newest and abs(r * s.ratio - 1.0) <= JUMP_EXPLAINED_TOLERANCE for s in splits)


async def lookup_splits(getter, symbol: str, newest: date | None, last_close: float | None,
                        live_price: float | None) -> tuple[list[Split] | None, bool]:
    """`getter` is the module's own `get_splits` (so each section's tests can patch it).
    (splits, inconsistent). splits None = unknown, never an empty list.

    The cached list can pre-date a split that goes ex today (the ex-date bar only arrives after
    the close). When the live price is >= 1.3x or <= 1/1.3 of the last raw close the cache is
    bypassed once; if no listed split with an ex-date after the last raw bar explains the move,
    `inconsistent` is True and the caller must show no numbers."""
    async def _get(**kw):
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(getter, symbol, newest, **kw), FETCH_TIMEOUT_SECONDS)
        except Exception as exc:        # timeout or a raise: unknown, never an empty list
            _log.warning("split lookup for %s failed: %s", symbol, exc)
            return None

    splits = await _get()
    if splits is None or newest is None or not _jumped(live_price, last_close):
        return splits, False
    splits = await _get(force_refresh=True)
    if splits is None:
        return None, False
    return splits, not _jump_explained(splits, newest, live_price, last_close)


async def build_valuation(symbol: str, *, is_index: bool, live_price: float | None = None) -> ValuationOut:
    """Never raises: any failure is an unavailable section with a reason."""
    try:
        return await _build(symbol.upper(), is_index, live_price)
    except Exception:
        _log.exception("valuation for %s failed", symbol)
        return unavailable("valuation_failed")


async def _build(symbol: str, is_index: bool, live_price: float | None = None) -> ValuationOut:
    if is_index:
        return unavailable("index")
    sector, _etf = sector_for_symbol(symbol)
    if sector in NOT_MEANINGFUL_SECTORS:
        return unavailable("business_type")

    try:
        series, why = await asyncio.wait_for(
            asyncio.to_thread(get_eps_series, symbol), FETCH_TIMEOUT_SECONDS)
    except Exception as exc:        # timeout or a raise: the SEC data is unavailable
        _log.warning("EPS lookup for %s failed: %s", symbol, exc)
        return unavailable("eps_fetch_failed")
    if series is None:
        return unavailable("no_cik" if why == "no_cik" else "eps_fetch_failed")

    cfg = load_valuation_cfg()
    bars, non_raw = await read_raw_bars(symbol)
    if len(bars) < cfg["min_bars"]:
        # non-raw rows were excluded: say so; otherwise there are simply too few bars (a new listing)
        return unavailable("price_history_not_raw" if non_raw > 0 else "thin_window",
                           price_as_of=bars[-1].day if bars else None)

    newest: date = bars[-1].day
    splits, inconsistent = await lookup_splits(get_splits, symbol, newest, bars[-1].close, live_price)
    if inconsistent:
        return unavailable("split_history_inconsistent", price_as_of=newest,
                           splits=[ValuationSplitOut(ex_date=x.ex_date, ratio=x.ratio) for x in splits])

    res = assess(cik=_CIK_RESOLVED, sector=sector, series=series.get("eps"), splits=splits,
                 bars=bars, non_raw_bars=non_raw, cfg=cfg)
    return _to_out(res)
