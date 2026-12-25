from app.data import index_lists
from app.data.sector_map import _NAME_TO_ETF, sector_for_symbol


def _a_committed_sp500_row() -> dict:
    """Not a named company: the quarterly seed refresh may remove or reclassify any one."""
    return index_lists.seed_rows("sp500")[0]


def test_known_sp500_symbol_maps_to_sector_and_etf():
    row = _a_committed_sp500_row()
    assert sector_for_symbol(row["symbol"]) == (row["sector"], _NAME_TO_ETF[row["sector"]])


def test_unknown_symbol_returns_none():
    name, etf = sector_for_symbol("ZZZZ_NOT_A_TICKER")
    assert name is None
    assert etf is None


def test_case_insensitive():
    row = _a_committed_sp500_row()
    assert sector_for_symbol(row["symbol"].lower())[1] == _NAME_TO_ETF[row["sector"]]


# ── H0a (STOCKS-HORIZON-T1): the lists first, then sector_overrides.csv ─────

import pytest

from app.data import sector_map


@pytest.fixture
def sector_files(tmp_path, monkeypatch):
    seed = tmp_path / "seed"
    seed.mkdir()
    monkeypatch.setattr(index_lists, "SEED_DIR", seed)
    monkeypatch.setattr(index_lists, "RUNTIME_DIR", tmp_path / "runtime")
    monkeypatch.setattr(index_lists, "FLOORS", {n: 1 for n in index_lists.LIST_NAMES})   # tiny fixture lists
    sp500 = seed / "sp500.csv"
    sp500.write_text(
        "symbol,sector,liquidity\n"
        "KNOWN,Industrials,10.0\n"
        "BOTH,Healthcare,10.0\n"
        "FILLD,Unknown,10.0\n"
        "NEITR,Unknown,10.0\n",
        encoding="utf-8",
    )
    overrides = tmp_path / "sector_overrides.csv"
    overrides.write_text(
        "symbol,sector,source,as_of\n"
        "BOTH,Energy,wikipedia-gics,2026-10-09\n"
        "FILLD,Comm. Services,wikipedia-gics,2026-10-09\n"
        "NDXON,Technology,yfinance,2026-10-09\n",
        encoding="utf-8",
    )
    for other in ("ndx100", "dow30"):       # lists with no member of interest to these tests
        (seed / f"{other}.csv").write_text("symbol,sector,liquidity\nFILL,Unknown,\n", encoding="utf-8")
    monkeypatch.setattr(sector_map, "_OVERRIDES_CSV", overrides)
    sector_map._symbol_to_raw_sector.cache_clear()
    yield
    sector_map._symbol_to_raw_sector.cache_clear()


def test_known_sp500_sector_wins_over_the_override(sector_files):
    assert sector_for_symbol("KNOWN") == ("Industrials", "XLI")
    assert sector_for_symbol("BOTH") == ("Health Care", "XLV")


def test_unknown_sp500_sector_falls_back_to_the_override(sector_files):
    assert sector_for_symbol("FILLD") == ("Comm. Services", "XLC")
    assert sector_for_symbol("ndxon") == ("Technology", "XLK")


def test_neither_file_knows_the_sector_returns_none(sector_files):
    assert sector_for_symbol("NEITR") == (None, None)
    assert sector_for_symbol("ABSENT") == (None, None)


def test_missing_overrides_file_is_not_an_error(sector_files, tmp_path, monkeypatch):
    monkeypatch.setattr(sector_map, "_OVERRIDES_CSV", tmp_path / "gone.csv")
    sector_map._symbol_to_raw_sector.cache_clear()
    assert sector_for_symbol("KNOWN") == ("Industrials", "XLI")
    assert sector_for_symbol("FILLD") == (None, None)
