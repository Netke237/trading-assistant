"""Analysis-page sections added by T5 (#906): earnings detail, reward/risk, quarterly trend.

Read-only. Every section is built AFTER the scan card and cannot alter the score,
`stock_status` or any gate flag. `earnings_detail` takes the date, the days and the
scan's own red/yellow zones from the one lookup `_analyze_core` already made; nothing
here looks the date up again. A missing input gives an explicit unavailable/None with a
reason, never zero.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date

from app.data.edgar import ConceptSeries, get_eps_series, get_splits
from app.schemas.stock_scan import (
    EarningsDetailOut, PastMovesOut, QuarterlyTrendOut, QuarterRowOut, RewardRiskOut,
)
from app.services.valuation import Quarter, build_quarters
from app.services.valuation_section import latest_raw_close, lookup_splits

_log = logging.getLogger(__name__)

FETCH_TIMEOUT_SECONDS = 30.0
TREND_QUARTERS = 8
PAST_MOVES_REASON = "no reliable source of past report dates"
GAAP_NOTE = ("EPS is GAAP as filed with the SEC (diluted, basic where diluted is missing), on today's "
             "share basis. Figures a company quotes as adjusted will differ. A blank is a quarter "
             "with no reported figure, never zero.")


def build_earnings_detail(earnings_date: date | None, earnings_days: int | None,
                          earnings_veto: bool, earnings_hold: bool) -> EarningsDetailOut:
    known = earnings_date is not None and earnings_days is not None
    return EarningsDetailOut(
        date=earnings_date if known else None,
        days_away=earnings_days if known else None,
        inside_window=(bool(earnings_veto or earnings_hold) if known else None),
        confirmed="not stated",
        past_moves=PastMovesOut(available=False, reason=PAST_MOVES_REASON))


def build_reward_risk(strategy) -> RewardRiskOut:
    """Distances from the scan's own strategy numbers (entry, stop, target, rr_ratio)."""
    if strategy is None:
        return RewardRiskOut(available=False, reason="no strategy setup")
    try:
        entry, stop, target = float(strategy.entry_price), float(strategy.stop_price), float(strategy.target_price)
        ratio = float(strategy.rr_ratio)
    except (TypeError, ValueError):
        return RewardRiskOut(available=False, reason="strategy numbers missing")
    if not entry > 0:
        return RewardRiskOut(available=False, reason="strategy numbers missing")
    return RewardRiskOut(
        available=True, target_distance_pct=round(abs(target - entry) / entry * 100, 2),
        stop_distance_pct=round(abs(entry - stop) / entry * 100, 2), ratio=round(ratio, 2))


# ------------------------------------------------------------ quarterly trend

def _unavailable_trend(reason: str) -> QuarterlyTrendOut:
    return QuarterlyTrendOut(available=False, reason=reason, note=GAAP_NOTE)


def _by_end(series: ConceptSeries | None, splits) -> dict[date, Quarter]:
    if series is None:
        return {}
    return {q.end: q for q in build_quarters(series, splits)}


def _year_ago(rows: dict[date, Quarter], end: date) -> Quarter | None:
    for e, q in rows.items():
        if 350 <= (end - e).days <= 380:
            return q
    return None


def _r(x: float | None, digits: int) -> float | None:
    return None if x is None else round(x, digits)


def assemble_trend(series: dict[str, ConceptSeries], splits) -> QuarterlyTrendOut:
    """Pure: the last eight quarters from parsed EDGAR series.

    `splits` None = unknown: EPS stays null (a mixed share basis would be a wrong number)
    while revenue and margins, which need no split basis, still show."""
    eps_series = series.get("eps")
    rev_series = series.get("revenue")
    parts = [s for s in (rev_series, eps_series) if s is not None]
    if not any(s.quarters for s in parts):
        return _unavailable_trend("annual_only" if any(s.fiscal_years for s in parts) else "too_few_quarters")

    rev = _by_end(rev_series, [])
    op = _by_end(series.get("operating_income"), [])
    gp = _by_end(series.get("gross_profit"), [])
    eps = _by_end(eps_series, splits if splits is not None else [])
    eps_note = None
    if splits is None:
        eps = {}
        eps_note = "EPS not shown: split history could not be confirmed, so the share basis is unknown."
        eps_ends = set(_by_end(eps_series, []))
    else:
        eps_ends = set(eps)

    ends = sorted(set(rev) | eps_ends)
    slots: list[date | None] = []
    for i, e in enumerate(ends):
        if i:
            missing = max(0, round((e - ends[i - 1]).days / 91.3) - 1)
            slots.extend([None] * missing)
        slots.append(e)

    rows: list[QuarterRowOut] = []
    for e in slots[-TREND_QUARTERS:]:
        if e is None:
            rows.append(QuarterRowOut())
            continue
        rq, oq, gq, eq = rev.get(e), op.get(e), gp.get(e), eps.get(e)
        prior = _year_ago(rev, e)
        growth = (rq.eps / prior.eps - 1) * 100 if rq and prior and prior.eps > 0 else None
        revenue = rq.eps if rq else None
        op_m = oq.eps / revenue * 100 if oq and revenue and revenue > 0 else None
        gp_m = gq.eps / revenue * 100 if gq and revenue and revenue > 0 else None
        rows.append(QuarterRowOut(
            end=e, revenue=_r(revenue, 2), revenue_growth_pct=_r(growth, 2),
            eps=_r(eq.eps if eq else None, 4), operating_margin_pct=_r(op_m, 2),
            gross_margin_pct=_r(gp_m, 2),
            implied=any(q is not None and q.implied for q in (rq, oq, gq, eq))))
    return QuarterlyTrendOut(available=True, note=GAAP_NOTE, eps_note=eps_note, quarters=rows)


async def build_quarterly_trend(symbol: str, *, is_index: bool, newest_bar_date: date | None,
                                live_price: float | None = None) -> QuarterlyTrendOut:
    """Never raises: any failure is an unavailable section with a reason."""
    if is_index:
        return _unavailable_trend("index")
    try:
        series, why = await asyncio.wait_for(
            asyncio.to_thread(get_eps_series, symbol), FETCH_TIMEOUT_SECONDS)
    except Exception as exc:  # noqa: BLE001 -- timeout or a raise: the SEC data is unavailable
        _log.warning("quarterly trend EPS lookup for %s failed: %s", symbol, exc)
        return _unavailable_trend("eps_fetch_failed")
    if series is None:
        return _unavailable_trend("no_cik" if why == "no_cik" else "eps_fetch_failed")
    last_close = await latest_raw_close(symbol) if live_price and newest_bar_date else None
    splits, inconsistent = await lookup_splits(get_splits, symbol, newest_bar_date, last_close, live_price)
    if inconsistent:        # an unexplained price jump: the share basis is unknown, same as a failed lookup
        splits = None
    try:
        return assemble_trend(series, splits)
    except Exception:  # noqa: BLE001
        _log.exception("quarterly trend for %s failed", symbol)
        return _unavailable_trend("trend_failed")
