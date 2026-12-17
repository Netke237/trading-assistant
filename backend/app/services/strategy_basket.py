"""Stratified basket builder for walk-forward optimization."""

from __future__ import annotations
import logging
from collections import defaultdict

from app.data import index_lists

logger = logging.getLogger(__name__)


def build_basket(rows: list[dict], *, per_sector: int) -> list[str]:
    """Pick top-N symbols per sector, sorted by liquidity desc then symbol asc.

    Args:
        rows: List of dicts with keys: symbol, sector, liquidity
        per_sector: Number of symbols to select per sector

    Returns:
        Sorted list of selected symbols (deterministic order)

    Raises:
        ValueError: If per_sector < 1
    """
    if per_sector < 1:
        raise ValueError(f"per_sector must be >= 1, got {per_sector}")

    seen: set[str] = set()
    deduped = [r for r in rows if r["symbol"] not in seen and not seen.add(r["symbol"])]

    by_sector: dict[str, list[dict]] = defaultdict(list)
    for r in deduped:
        by_sector[r.get("sector") or "Unknown"].append(r)

    chosen: list[str] = []
    for sector, items in by_sector.items():
        items.sort(key=lambda x: (-x.get("liquidity", 0), x.get("symbol", "")))
        chosen.extend(i["symbol"] for i in items[:per_sector])

    return sorted(chosen)


def propose_basket(per_sector: int) -> list[str]:
    """Build a stratified basket from the sp500 list (index_lists loader).

    Reads the 'liquidity' column when present (a missing or non-numeric value counts as 1.0
    so selection is alphabetical when the column is empty). Returns [] if no sp500 list file
    is usable — does not raise.

    Args:
        per_sector: Number of symbols to select per sector

    Returns:
        Sorted list of selected symbols, or [] on error
    """
    try:
        source = index_lists.load_rows("sp500")
    except index_lists.IndexListError as exc:
        logger.error("sp500 list unavailable for the strategy basket: %s", exc)
        return []

    rows: list[dict] = []
    for row in source:
        try:
            liq = float(row["liquidity"])
        except (ValueError, KeyError):
            liq = 1.0
        rows.append({"symbol": row["symbol"], "sector": row.get("sector") or "Unknown", "liquidity": liq})

    return build_basket(rows, per_sector=per_sector)
