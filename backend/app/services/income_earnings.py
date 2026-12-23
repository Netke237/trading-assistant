"""INCOME-SCANNER-T11 (#929): Gate 7, earnings inside the put's life.

Runs on the candidates Gate 6 ranked (they have a put). Whose earnings: a leveraged single-stock
fund (a value in `leveraged_mapping`) is judged on its company's date (NVDL -> NVDA); an ETF
subject (TQQQ -> QQQ) has none. The date comes from the scan's two sources in order, Tradier then
the yfinance calendar, both in `app.data.market`. A report from today to the expiry day (both
inclusive) is `inside`; `earnings.action` flags it or drops the stock. A failed or empty lookup
is `unknown`: shown, never treated as clear, never dropped.

SAFETY: Income code never imports an order, broker, exposure, daily-risk or auto-trade module
(tests/test_income_never_reaches_orders.py).
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date, datetime

from app.data import market
from app.data.etfs import is_etf
from app.schemas.income import DroppedStock, IncomeCandidate

logger = logging.getLogger(__name__)


def earnings_subject(cfg: dict, symbol: str) -> str:
    """The symbol whose report moves `symbol`'s price (the first mapping entry wins)."""
    for company, partner in cfg["leveraged_mapping"].items():
        if partner == symbol:
            return company
    return symbol


def lookup_next_earnings(symbol: str) -> tuple[date | None, bool]:
    """(next earnings date or None, whether a source failed while no date was found)."""
    failed = False
    for source in (market.tradier_next_earnings_date, market.yfinance_next_earnings_date):
        try:
            found = source(symbol)
        except Exception as exc:
            logger.warning("income earnings lookup failed for %s: %s", symbol, exc)
            failed = True
            continue
        if found is not None:
            return (found.date() if isinstance(found, datetime) else found), False
    return None, failed


def _parse_expiry(expiry: str | None) -> date | None:
    try:
        return date.fromisoformat(expiry) if expiry else None
    except ValueError:
        return None


def apply_earnings_gate(
    cfg: dict,
    candidates: list[IncomeCandidate],
    *,
    lookup_fn: Callable[[str], tuple[date | None, bool]],
    today_et: date,
) -> tuple[list[IncomeCandidate], list[DroppedStock]]:
    """Gate 7. Returns (candidates in their incoming order, dropped); put ranks stay contiguous."""
    drop = cfg["earnings"]["action"] == "drop"
    answers: dict[str, tuple[date | None, bool]] = {}
    kept: list[IncomeCandidate] = []
    dropped: list[DroppedStock] = []
    rank = 0

    for cand in candidates:
        if cand.put is None:
            kept.append(cand)
            continue
        subject = earnings_subject(cfg, cand.symbol)
        expiry = _parse_expiry(cand.put.expiry)
        found: date | None = None
        if is_etf(subject):
            status, text = "not_applicable", "none (ETF)"
        elif expiry is None:
            status, text = "unknown", "unknown: no expiry to compare"
        else:
            if subject not in answers:
                answers[subject] = lookup_fn(subject)
            found, failed = answers[subject]
            # A date already past in ET is not the next report: never read it as clear.
            if found is not None and found < today_et:
                found = None
            if found is None:
                why = "lookup failed" if failed else "no date on file"
                status, text = "unknown", f"unknown: {why} for {subject}"
            elif found <= expiry:
                status = "inside"
                text = (f"{subject} reports {found.isoformat()}, inside the put's life "
                        f"(expires {expiry.isoformat()})")
            else:
                status = "clear"
                text = f"next report {found.isoformat()} ({subject}), after the {expiry.isoformat()} expiry"

        if status == "inside" and drop:
            tail = f"; mapped from {cand.mapped_from}" if cand.mapped_from else ""
            dropped.append(DroppedStock(
                symbol=cand.symbol, gate="earnings",
                reason=(f"Earnings inside the put's life: {subject} reports {found.isoformat()}, "
                        f"the {expiry.isoformat()} put expires after it{tail}")))
            continue
        rank += 1
        kept.append(cand.model_copy(update={
            "put_rank": rank,
            "earnings_status": status,
            "earnings_date": found.isoformat() if found else None,
            "earnings_symbol": subject,
            "earnings_text": text,
        }))
    return kept, dropped
