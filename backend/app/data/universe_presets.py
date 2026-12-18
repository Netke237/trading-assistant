from __future__ import annotations
from typing import Callable

from app.data import index_lists
from app.data.sector_map import sector_for_symbol

class PresetUnavailableError(ValueError):
    """Raised when a requested preset is not embedded in this deployment."""
    pass

# Maps sector ETF keys to the canonical sector names used in the sp500 list.
# Keys arrive as "SECTOR:XLK" from the frontend to avoid collision with real tickers.
SECTOR_ETF_TO_NAME: dict[str, str] = {
    "XLK":  "Technology",
    "XLC":  "Comm. Services",
    "XLY":  "Consumer Discretionary",
    "XLI":  "Industrials",
    "XLF":  "Financials",
    "XLP":  "Consumer Staples",
    "XLV":  "Health Care",
    "XLB":  "Materials",
    "XLRE": "Real Estate",
    "XLU":  "Utilities",
    "XLE":  "Energy",
}

def _load_list(name: str) -> list[str]:
    """Members of an index list as the loader reads them right now (runtime file, else the seed)."""
    try:
        return index_lists.symbols(name)
    except index_lists.IndexListError as exc:
        raise PresetUnavailableError(
            f"{name} list not available: {exc}. Seed: backend/app/data/{name}.csv"
        ) from exc


def _load_sp500() -> list[str]:
    return _load_list("sp500")


def _load_ndx100() -> list[str]:
    return _load_list("ndx100")


def _load_dow30() -> list[str]:
    return _load_list("dow30")


def _load_sp500_by_sector(sector_name: str) -> list[str]:
    """S&P 500 members (rows of the sp500 list) whose sector is `sector_name`.

    Membership comes only from the sp500 list, so NDX-only names that sector_overrides.csv
    also covers (ASML, DDOG, ...) never enter an "S&P 500 sector" universe, and neither does a
    symbol that only retired.csv remembers. The sector comes from sector_map.sector_for_symbol,
    the same resolver the rest of the backend uses: the list files first, then retired.csv, then
    the GICS fill in sector_overrides.csv. A name none of them can place stays out of every
    sector universe (never guessed).
    """
    symbols = [s for s in _load_sp500() if sector_for_symbol(s)[0] == sector_name]
    if not symbols:
        raise PresetUnavailableError(
            f"No symbols found for sector '{sector_name}' in the sp500 list. "
            "Run backend/scripts/update_sp500_liquidity.py to populate sector data."
        )
    return symbols


# Preset key -> loader, called at use time so a refreshed list is picked up without a restart.
PRESET_UNIVERSES: dict[str, Callable[[], list[str]] | None] = {
    "SP500": _load_sp500,
    "NDX100": _load_ndx100,
    "DOW30": _load_dow30,
    "RUSSELL2000": None,  # not available — raise error
    "STOXX600": None,     # not available — raise error
    "DAX40": None,        # not available — raise error
}

_UNAVAILABLE = {"RUSSELL2000", "STOXX600", "DAX40"}


def expand_universe(universe: list[str]) -> list[str]:
    """
    Expand any preset keys in `universe` to constituent ticker lists.
    Non-preset strings (individual tickers, custom symbols) pass through unchanged.
    Raises PresetUnavailableError if a preset is flagged as unavailable.
    """
    result: list[str] = []
    seen: set[str] = set()

    for item in universe:
        if item in _UNAVAILABLE:
            raise PresetUnavailableError(
                f"Preset {item} not available in this deployment. "
                f"Available presets: SP500, NDX100, DOW30."
            )
        if item.startswith("SECTOR:"):
            etf_key = item[7:]  # "SECTOR:XLK" → "XLK"
            sector_name = SECTOR_ETF_TO_NAME.get(etf_key)
            if sector_name is None:
                raise PresetUnavailableError(f"Unknown sector ETF key: {etf_key}")
            tickers = _load_sp500_by_sector(sector_name)
        elif PRESET_UNIVERSES.get(item) is not None:
            tickers = PRESET_UNIVERSES[item]()  # type: ignore[misc]
        else:
            tickers = [item]  # individual ticker — pass through

        for t in tickers:
            if t not in seen:
                seen.add(t)
                result.append(t)

    return result
