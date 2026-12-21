"""Income / Wheel scanner Gate 2: core universe qualification (INCOME-SCANNER-T4, #922).

Core slice (Kenneth approved splitting EDGAR XBRL parsing into follow-up T4b #1009):
- Fixed universe (`mega_caps` + `beginner_etfs`) or beginner ETF-only list.
- Leveraged ETFs (from `leveraged_mapping.values()`) and beginner ETFs qualify without a
  corporate market-cap lookup.
- Every other stock requires a live USD market cap >= `min_market_cap_billion` (exact
  `Decimal` comparison). Missing, non-USD, non-finite, non-positive, or below-threshold
  caps drop with `gate="universe"`.
- `fundamentals_score` is left `None` (shown as `—`, never `0`) until T4b (#1009).

Never imports `app.data.market._market_cap_cache` (caches transient `None` forever) or any
order, broker, exposure, daily-risk, or auto-trade module
(tests/test_income_never_reaches_orders.py).
"""
from __future__ import annotations

import logging
import math
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
from typing import Any, Callable

from app.schemas.income import DroppedStock, IncomeCandidate

logger = logging.getLogger(__name__)

_BILLION = Decimal("1000000000")
_CENT = Decimal("0.01")


def _normalize_dedupe(symbols: list[Any]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in symbols:
        if not isinstance(raw, str):
            continue
        sym = raw.strip().upper()
        if not sym or sym in seen:
            continue
        seen.add(sym)
        out.append(sym)
    return out


def _parse_positive_cap(val: Any) -> Decimal | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(f) or f <= 0:
        return None
    try:
        d = Decimal(str(val))
    except Exception:
        return None
    if not d.is_finite() or d <= 0:
        return None
    return d


def _format_min_billion(min_b: Decimal) -> str:
    if min_b == min_b.to_integral_value():
        return f"${int(min_b)}B"
    return f"${min_b}B"


def select_universe(cfg: dict, *, beginner_only: bool = False) -> list[str]:
    """Return normalized, order-preserving deduplicated symbols for Gate 2."""
    u = cfg["universe"]
    if beginner_only:
        return _normalize_dedupe(list(u["beginner_etfs"]))
    return _normalize_dedupe(list(u["mega_caps"]) + list(u["beginner_etfs"]))


def fetch_market_cap(symbol: str) -> float | None:
    """Fetch uncached USD market cap from yfinance `.info`.

    Requires exact case-sensitive `currency == "USD"` (T4-CORE-P1-F1) so non-USD listings
    are never compared to the USD threshold or displayed as `$X.XXB`.
    Returns `None` on any exception, non-dict payload, non-USD/missing currency, or invalid cap.
    """
    try:
        import yfinance as yf  # lazy import: keeps module import lightweight and isolated
        info = yf.Ticker(symbol).info
    except Exception as exc:
        logger.warning("income market cap fetch failed for %s: %s", symbol, exc)
        return None
    if not isinstance(info, dict):
        return None
    if info.get("currency") != "USD":
        return None
    parsed = _parse_positive_cap(info.get("marketCap"))
    if parsed is None:
        return None
    return float(parsed)


def qualify_universe(
    cfg: dict,
    *,
    beginner_only: bool = False,
    symbols: list[str] | None = None,
    market_cap_fn: Callable[[str], Any] | None = None,
) -> tuple[list[IncomeCandidate], list[DroppedStock]]:
    """Apply Gate 2 universe qualification and record every drop with `gate="universe"`."""
    target = select_universe(cfg, beginner_only=beginner_only) if symbols is None else _normalize_dedupe(symbols)
    leveraged_etfs = set(_normalize_dedupe(list(cfg["leveraged_mapping"].values())))
    beginner_etfs = set(_normalize_dedupe(list(cfg["universe"]["beginner_etfs"])))

    min_b_d = Decimal(str(cfg["universe"]["min_market_cap_billion"]))
    min_cap_usd = min_b_d * _BILLION
    min_label = _format_min_billion(min_b_d)
    cap_fn = fetch_market_cap if market_cap_fn is None else market_cap_fn

    qualified: list[IncomeCandidate] = []
    dropped: list[DroppedStock] = []

    for sym in target:
        if beginner_only and sym not in beginner_etfs:
            dropped.append(DroppedStock(
                symbol=sym,
                gate="universe",
                reason="not in beginner ETF-only list",
            ))
            continue
        if sym in leveraged_etfs:
            qualified.append(IncomeCandidate(
                symbol=sym,
                mapped_from=None,
                qualification="leveraged_etf",
                market_cap_billion=None,
                fundamentals_score=None,
            ))
            continue
        if sym in beginner_etfs:
            qualified.append(IncomeCandidate(
                symbol=sym,
                mapped_from=None,
                qualification="beginner_etf",
                market_cap_billion=None,
                fundamentals_score=None,
            ))
            continue

        try:
            raw_cap = cap_fn(sym)
        except Exception as exc:
            logger.warning("income market cap callback failed for %s: %s", sym, exc)
            raw_cap = None
        cap_d = _parse_positive_cap(raw_cap)
        if cap_d is None:
            dropped.append(DroppedStock(
                symbol=sym,
                gate="universe",
                reason="market cap unavailable",
            ))
            continue
        if cap_d < min_cap_usd:
            cap_b_down = (cap_d / _BILLION).quantize(_CENT, rounding=ROUND_DOWN)
            disp = "< $0.01B" if cap_b_down == Decimal("0.00") else f"${cap_b_down:.2f}B"
            dropped.append(DroppedStock(
                symbol=sym,
                gate="universe",
                reason=f"market cap {disp} below {min_label} minimum",
            ))
            continue

        cap_b_disp = float((cap_d / _BILLION).quantize(_CENT, rounding=ROUND_HALF_UP))
        qualified.append(IncomeCandidate(
            symbol=sym,
            mapped_from=None,
            qualification="market_cap",
            market_cap_billion=cap_b_disp,
            fundamentals_score=None,
        ))

    return qualified, dropped
