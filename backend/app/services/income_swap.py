"""INCOME-SCANNER-T6 (#924): leveraged-partner swap after the Gate 2 IV check.

A candidate whose absolute ATM IV is under `universe.min_iv_pct` (`iv_status == "below_min"`)
is replaced by its `leveraged_mapping` partner. The partner's own chain supplies the IV (same
mode expiry band), so the card carries the partner's numbers only; the original survives as
`mapped_from`. A stock with no IV is never swapped, and a partner with no IV is listed as
"no IV", never treated as under the minimum. One swap only: the partner is never swapped again.
Scan and display only: no order path (tests/test_income_never_reaches_orders.py).
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import date
from decimal import Decimal

from app.schemas.income import DroppedStock, IncomeCandidate
from app.services import income_chain


def _norm(symbol: object) -> str:
    return str(symbol).strip().upper() if symbol is not None else ""


def apply_leveraged_swap(
    cfg: dict,
    candidates: list[IncomeCandidate],
    *,
    mode: str,
    beginner_only: bool = False,
    chain_fn: Callable[..., dict] | None = None,
    spot_fn: Callable[[str], float | None] | None = None,
    today_et: date | None = None,
) -> tuple[list[IncomeCandidate], list[DroppedStock]]:
    """Swap `below_min` candidates for their leveraged partner; return (candidates, new drops)."""
    min_pct = income_chain._fmt_pct(Decimal(str(cfg["universe"]["min_iv_pct"])))
    mapping = {_norm(k): _norm(v) for k, v in (cfg.get("leveraged_mapping") or {}).items()}
    beginner = {_norm(s) for s in cfg["universe"]["beginner_etfs"]}
    by_symbol = {_norm(c.symbol): c for c in candidates}

    dropped: list[DroppedStock] = []
    replaced: dict[int, IncomeCandidate | None] = {}   # input index -> partner row, or None = removed
    mapped_from_existing: dict[str, str] = {}          # in-scan partner symbol -> first original
    swapped_partner: dict[str, str] = {}               # fetched partner symbol -> first original

    def _drop(orig: IncomeCandidate, tail: str) -> None:
        dropped.append(DroppedStock(
            symbol=orig.symbol, gate="universe",
            reason=f"IV {orig.atm_iv_display} below {min_pct}% minimum; {tail}"))

    for idx, orig in enumerate(candidates):
        if orig.iv_status != "below_min":
            continue
        replaced[idx] = None
        osym = _norm(orig.symbol)
        partner = mapping.get(osym, "")
        if not partner or partner == osym:
            _drop(orig, "no leveraged partner")
            continue
        if beginner_only and partner not in beginner:
            _drop(orig, f"leveraged partner {partner} is not in the beginner ETF-only list")
            continue
        existing = by_symbol.get(partner)
        if existing is not None:
            if existing.iv_status == "below_min":
                _drop(orig, f"leveraged partner {partner} is also below {min_pct}% minimum")
            elif partner in mapped_from_existing:
                _drop(orig, f"leveraged partner {partner} is already listed "
                            f"(mapped from {mapped_from_existing[partner]})")
            else:
                mapped_from_existing[partner] = orig.symbol
            continue
        if partner in swapped_partner:
            _drop(orig, f"leveraged partner {partner} is already listed "
                        f"(mapped from {swapped_partner[partner]})")
            continue
        fresh = IncomeCandidate(symbol=partner, mapped_from=None, qualification="leveraged_etf")
        enriched = income_chain.enrich_candidates_with_iv(
            cfg, [fresh], mode=mode, chain_fn=chain_fn, spot_fn=spot_fn, today_et=today_et)[0]
        if enriched.iv_status == "below_min":
            _drop(orig, f"leveraged partner {partner} IV {enriched.atm_iv_display} "
                        f"also below {min_pct}% minimum")
            continue
        swapped_partner[partner] = orig.symbol
        replaced[idx] = enriched.model_copy(update={"mapped_from": orig.symbol})

    out: list[IncomeCandidate] = []
    for idx, cand in enumerate(candidates):
        if idx in replaced:
            if replaced[idx] is not None:
                out.append(replaced[idx])
        elif _norm(cand.symbol) in mapped_from_existing:
            out.append(cand.model_copy(update={"mapped_from": mapped_from_existing[_norm(cand.symbol)]}))
        else:
            out.append(cand)
    return out, dropped
