from __future__ import annotations

import csv
import functools
import logging
from pathlib import Path

from app.data import index_lists
from app.data.sector_names import NORMALIZE

logger = logging.getLogger(__name__)

# Built by scripts/fill_sectors.py (Wikipedia GICS for S&P names, yfinance for
# NDX-only names). The last source: read only where no list file and no retired.csv
# row has a sector; the daily liquidity updater never writes this file.
_OVERRIDES_CSV = Path(__file__).parent / "sector_overrides.csv"

# Reverse of routers.sectors._ETF_NAME: canonical sector name → ETF symbol.
_NAME_TO_ETF: dict[str, str] = {
    "Technology": "XLK",
    "Comm. Services": "XLC",
    "Consumer Discretionary": "XLY",
    "Industrials": "XLI",
    "Financials": "XLF",
    "Consumer Staples": "XLP",
    "Health Care": "XLV",
    "Materials": "XLB",
    "Real Estate": "XLRE",
    "Utilities": "XLU",
    "Energy": "XLE",
}


def _rows_of(path: Path) -> list[dict]:
    try:
        with open(path, newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    except FileNotFoundError:
        return []


@functools.lru_cache(maxsize=1)
def _symbol_to_raw_sector() -> dict[str, str]:
    """symbol -> raw sector. First non-Unknown value wins, in this order: sp500, ndx100, dow30
    (the loader's files), retired.csv (symbols removed from a list keep their sector), then
    sector_overrides.csv."""
    sources: list[list[dict]] = []
    for name in index_lists.LIST_NAMES:
        try:
            sources.append(index_lists.load_rows(name))
        except index_lists.IndexListError as exc:
            logger.error("sector_map: list %s is unavailable: %s", name, exc)
    sources.append(index_lists.read_retired())
    sources.append(_rows_of(_OVERRIDES_CSV))
    out: dict[str, str] = {}
    for rows in sources:
        for row in rows:
            sym = (row.get("symbol") or "").strip().upper()
            sec = (row.get("sector") or "").strip()
            if sym and sec and sec != "Unknown":
                out.setdefault(sym, sec)
    return out


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def source_signature() -> tuple:
    """Changes when any file the resolver reads changes: the three lists (runtime and seed),
    retired.csv and sector_overrides.csv."""
    return (index_lists.signature(), _mtime(_OVERRIDES_CSV))


_seen_mtimes: tuple | None = None


def _drop_stale_cache() -> None:
    """The liquidity updater and the membership refresh rewrite the list files while the backend
    runs; drop the cache when any source changed so sector universes never serve a stale split."""
    global _seen_mtimes
    now = source_signature()
    if now != _seen_mtimes:
        _symbol_to_raw_sector.cache_clear()
        _seen_mtimes = now


def sector_for_symbol(symbol: str) -> tuple[str | None, str | None]:
    """Return (canonical_sector_name, sector_etf) or (None, None) if unknown."""
    _drop_stale_cache()
    raw = _symbol_to_raw_sector().get(symbol.strip().upper())
    if not raw:
        return None, None
    name = NORMALIZE.get(raw, raw)
    return name, _NAME_TO_ETF.get(name)
