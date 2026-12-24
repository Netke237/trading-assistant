"""Sector universes (SECTOR:XLK etc.) must be complete and consistent.

Sector comes from sector_map.sector_for_symbol (the list files, retired.csv, then
sector_overrides.csv); membership comes from the sp500 list only. Uses the real data files on purpose: the bug was
that the data was fine but the universe code ignored half of it.
"""
from __future__ import annotations

import csv
from pathlib import Path

import pytest

from app.data import index_lists, sector_map, universe_presets
from app.data.universe_presets import SECTOR_ETF_TO_NAME, expand_universe

DATA = Path(__file__).resolve().parents[1] / "app" / "data"   # the committed seeds


def _rows(name: str) -> list[dict]:
    with open(DATA / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


@pytest.mark.parametrize("etf", sorted(SECTOR_ETF_TO_NAME))
def test_every_sector_etf_expands_to_a_non_empty_list(etf):
    assert len(expand_universe([f"SECTOR:{etf}"])) >= 5


def test_technology_is_much_larger_than_the_old_24():
    tech = set(expand_universe(["SECTOR:XLK"]))
    assert len(tech) >= 55
    sp = {r["symbol"] for r in _rows("sp500.csv")}
    override_tech = {
        r["symbol"] for r in _rows("sector_overrides.csv") if r["sector"] == "Technology"
    }
    expected = override_tech & sp
    assert expected, "override file should list S&P 500 technology names"
    assert expected <= tech


def test_no_symbol_is_in_two_sectors():
    seen: dict[str, str] = {}
    for etf in SECTOR_ETF_TO_NAME:
        for sym in expand_universe([f"SECTOR:{etf}"]):
            assert sym not in seen, f"{sym} in both {seen[sym]} and {etf}"
            seen[sym] = etf


def test_non_sp500_override_names_never_enter_a_sector_universe():
    sp = {r["symbol"] for r in _rows("sp500.csv")}
    outside = {r["symbol"] for r in _rows("sector_overrides.csv")} - sp
    assert "ASML" in outside  # the file holds non-members; a Dutch company cannot join the S&P 500
    everything = {s for etf in SECTOR_ETF_TO_NAME for s in expand_universe([f"SECTOR:{etf}"])}
    assert not (everything & outside)


def test_sector_universes_agree_with_sector_map():
    for etf, name in SECTOR_ETF_TO_NAME.items():
        for sym in expand_universe([f"SECTOR:{etf}"]):
            assert sector_map.sector_for_symbol(sym)[0] == name


def test_unplaced_names_are_few_and_not_in_any_sector_universe():
    """Names neither file can place: S&P list entries no longer in the current index
    (acquired / removed), which the GICS list does not cover. Stay out of sector
    universes, still in SP500. Listed in the PR for review."""
    sp = [r["symbol"] for r in _rows("sp500.csv")]
    unplaced = [s for s in sp if sector_map.sector_for_symbol(s)[0] is None]
    assert len(unplaced) <= 60, unplaced  # was 309 before the override file was used
    placed = {s for etf in SECTOR_ETF_TO_NAME for s in expand_universe([f"SECTOR:{etf}"])}
    assert not (set(unplaced) & placed)
    assert len(placed) + len(unplaced) == len(set(sp))
    assert set(unplaced) <= set(expand_universe(["SP500"]))


def test_unknown_sector_key_still_raises():
    with pytest.raises(universe_presets.PresetUnavailableError):
        expand_universe(["SECTOR:XXXX"])


def test_sector_tile_counts_match_what_a_scan_will_run():
    from app.routers import sectors

    counts = sectors._build_sector_counts()
    for etf, name in SECTOR_ETF_TO_NAME.items():
        assert counts.get(name, 0) == len(expand_universe([f"SECTOR:{etf}"]))


def test_sector_map_picks_up_a_rewritten_sp500_csv(tmp_path, monkeypatch):
    seed = tmp_path / "seed"
    seed.mkdir()
    sp = seed / "sp500.csv"
    sp.write_text("symbol,sector,liquidity\nAAA,Energy,1\n", encoding="utf-8")
    monkeypatch.setattr(index_lists, "SEED_DIR", seed)
    monkeypatch.setattr(index_lists, "RUNTIME_DIR", tmp_path / "runtime")
    monkeypatch.setattr(index_lists, "FLOORS", {n: 1 for n in index_lists.LIST_NAMES})
    monkeypatch.setattr(sector_map, "_OVERRIDES_CSV", tmp_path / "none.csv")
    sector_map._symbol_to_raw_sector.cache_clear()
    sector_map._seen_mtimes = None
    try:
        assert sector_map.sector_for_symbol("AAA")[0] == "Energy"
        sp.write_text("symbol,sector,liquidity\nAAA,Utilities,1\n", encoding="utf-8")
        import os
        st = sp.stat()
        os.utime(sp, (st.st_atime, st.st_mtime + 5))
        assert sector_map.sector_for_symbol("AAA")[0] == "Utilities"
    finally:
        sector_map._symbol_to_raw_sector.cache_clear()
        sector_map._seen_mtimes = None
