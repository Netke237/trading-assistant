"""Income / Wheel scanner Gate 2: universe qualification (INCOME-SCANNER-T4/T4b, #922/#1009).

- Fixed universe (`mega_caps` + `beginner_etfs`) or beginner ETF-only list.
- Leveraged ETFs (from `leveraged_mapping.values()`) and beginner ETFs qualify without a
  corporate market-cap lookup or EDGAR fundamentals fetch.
- Every other stock requires a live USD market cap >= `min_market_cap_billion` (exact
  `Decimal` comparison). Missing, non-USD, non-finite, non-positive, or below-threshold
  caps drop with `gate="universe"`.
- Passing corporate stocks attach display-only EDGAR fundamentals summary
  (`fundamentals_score`, `fundamentals_quality`, `fundamentals_risk`, `fundamentals_flags`).
  Missing or negative-equity data is withheld (`None`, never `0`) and flagged.

Never imports `app.data.market._market_cap_cache` (caches transient `None` forever),
`app.services.fundamentals_store`, `app.database`, or any order, broker, exposure,
daily-risk, or auto-trade module (tests/test_income_never_reaches_orders.py).
"""
from __future__ import annotations

import logging
import math
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
from typing import Any, Callable

from app.data import edgar
from app.data.edgar import FundamentalsSnapshot
from app.schemas.income import DroppedStock, IncomeCandidate
from app.scoring.fundamentals_scorer import score_fundamentals

logger = logging.getLogger(__name__)

_BILLION = Decimal("1000000000")
_CENT = Decimal("0.01")
_SCORED_FUNDAMENTAL_FIELDS = (
    "revenue_growth_yoy",
    "eps_growth_yoy",
    "gross_margin",
    "operating_margin",
    "debt_to_equity",
    "current_ratio",
    "share_growth_yoy",
)


def _is_finite_num(v: Any) -> bool:
    if v is None or isinstance(v, bool):
        return False
    try:
        return math.isfinite(float(v))
    except (TypeError, ValueError, OverflowError):
        return False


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


def fetch_fundamentals_snapshot(symbol: str) -> FundamentalsSnapshot | None:
    """Fetch EDGAR fundamentals snapshot for one corporate stock; None on any error."""
    try:
        return edgar.get_snapshot(symbol)
    except Exception as exc:
        logger.warning("income fundamentals fetch failed for %s: %s", symbol, exc)
        return None


def summarize_fundamentals_snapshot(
    snap: FundamentalsSnapshot | None,
    *,
    cfg: dict | None = None,
) -> tuple[int | None, str | None, str | None, list[str]]:
    """Return display-only `(score, quality_label, risk_label, flags)` with strict withholding.

    Withholds `score` unless all 7 scored metrics are finite and equity is non-negative.
    Withholds `quality_label` unless both margins are finite.
    Withholds `risk_label` unless `debt_to_equity` is finite and equity is non-negative.
    """
    if snap is None:
        return None, None, None, []
    try:
        fh = score_fundamentals(snap, "Bullish", cfg=cfg)
    except Exception as exc:
        logger.warning("income fundamentals scoring failed for %s: %s", snap.symbol, exc)
        return None, None, None, []

    all_7_present = all(_is_finite_num(getattr(snap, f)) for f in _SCORED_FUNDAMENTAL_FIELDS)
    both_margins_present = (
        _is_finite_num(snap.gross_margin) and _is_finite_num(snap.operating_margin)
    )
    has_de = _is_finite_num(snap.debt_to_equity)
    eq = snap.stockholders_eq
    eq_negative = (
        (eq.is_finite() and eq < 0)
        if isinstance(eq, Decimal)
        else (_is_finite_num(eq) and float(eq) < 0)
    )
    has_negative_equity = (
        ("negative_equity" in fh.safety_flags)
        or eq_negative
        or (has_de and float(snap.debt_to_equity) < 0)
    )

    score = fh.score if (all_7_present and not has_negative_equity) else None
    quality_label = fh.quality_label if both_margins_present else None
    risk_label = fh.risk_label if (has_de and not has_negative_equity) else None

    flags = list(fh.safety_flags)
    if has_negative_equity and "negative_equity" not in flags:
        flags.append("negative_equity")
    if not all_7_present and "incomplete_fundamentals" not in flags:
        flags.append("incomplete_fundamentals")

    return score, quality_label, risk_label, flags


def qualify_universe(
    cfg: dict,
    *,
    beginner_only: bool = False,
    symbols: list[str] | None = None,
    market_cap_fn: Callable[[str], Any] | None = None,
    fundamentals_fn: Callable[[str], FundamentalsSnapshot | None] | None = None,
) -> tuple[list[IncomeCandidate], list[DroppedStock]]:
    """Apply Gate 2 universe qualification and record every drop with `gate="universe"`."""
    target = select_universe(cfg, beginner_only=beginner_only) if symbols is None else _normalize_dedupe(symbols)
    leveraged_etfs = set(_normalize_dedupe(list(cfg["leveraged_mapping"].values())))
    beginner_etfs = set(_normalize_dedupe(list(cfg["universe"]["beginner_etfs"])))

    min_b_d = Decimal(str(cfg["universe"]["min_market_cap_billion"]))
    min_cap_usd = min_b_d * _BILLION
    min_label = _format_min_billion(min_b_d)
    cap_fn = fetch_market_cap if market_cap_fn is None else market_cap_fn
    fund_fn = fetch_fundamentals_snapshot if fundamentals_fn is None else fundamentals_fn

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
                fundamentals_quality=None,
                fundamentals_risk=None,
                fundamentals_flags=[],
            ))
            continue
        if sym in beginner_etfs:
            qualified.append(IncomeCandidate(
                symbol=sym,
                mapped_from=None,
                qualification="beginner_etf",
                market_cap_billion=None,
                fundamentals_score=None,
                fundamentals_quality=None,
                fundamentals_risk=None,
                fundamentals_flags=[],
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

        try:
            snap = fund_fn(sym)
        except Exception as exc:
            logger.warning("income fundamentals callback failed for %s: %s", sym, exc)
            snap = None
        f_score, f_quality, f_risk, f_flags = summarize_fundamentals_snapshot(snap)

        cap_b_disp = float((cap_d / _BILLION).quantize(_CENT, rounding=ROUND_HALF_UP))
        qualified.append(IncomeCandidate(
            symbol=sym,
            mapped_from=None,
            qualification="market_cap",
            market_cap_billion=cap_b_disp,
            fundamentals_score=f_score,
            fundamentals_quality=f_quality,
            fundamentals_risk=f_risk,
            fundamentals_flags=f_flags,
        ))

    return qualified, dropped
