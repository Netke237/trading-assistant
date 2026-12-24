"""INDEX-LISTS-AUTO-UPDATE T1: one loader for the three index lists.

Runtime files live in backend/data/index_lists/ (git-ignored); the committed seeds in
app/data/ are the fallback. Plan 3.1.
"""
from __future__ import annotations

import csv
import logging
import shutil
from collections import Counter
from pathlib import Path

import pytest

from app.data import index_lists, sector_map, universe_presets
from app.data.universe_presets import SECTOR_ETF_TO_NAME, expand_universe
from app.services.index_membership_service import CANONICAL_SECTORS, ROW_RANGES

REAL_SEED_DIR = Path(__file__).resolve().parents[1] / "app" / "data"


def _write(path: Path, rows: list[tuple], header: str = "symbol,sector,liquidity,name,industry") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(",".join(str(c) for c in r) + "\n" for r in rows)
    path.write_text(header + "\n" + body, encoding="utf-8")


def _tickers(n: int, prefix: str = "") -> list[str]:
    out = []
    for i in range(n):
        out.append(prefix + chr(65 + i // 26 // 26 % 26) + chr(65 + i // 26 % 26) + chr(65 + i % 26))
    return out


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    seed, runtime = tmp_path / "seed", tmp_path / "runtime"
    seed.mkdir()
    monkeypatch.setattr(index_lists, "SEED_DIR", seed)
    monkeypatch.setattr(index_lists, "RUNTIME_DIR", runtime)
    monkeypatch.setattr(sector_map, "_OVERRIDES_CSV", tmp_path / "sector_overrides.csv")
    sector_map._symbol_to_raw_sector.cache_clear()
    sector_map._seen_mtimes = None
    yield seed, runtime
    sector_map._symbol_to_raw_sector.cache_clear()
    sector_map._seen_mtimes = None


def _seed_all(seed: Path) -> None:
    _write(seed / "sp500.csv", [(s, "Energy", "1.0", "", "") for s in _tickers(410)])
    _write(seed / "ndx100.csv", [(s, "Technology", "", "", "") for s in _tickers(85, "N")])
    _write(seed / "dow30.csv", [(s, "Financials", "", "", "") for s in _tickers(30, "D")])


# ── the real files ───────────────────────────────────────────────────────────
# The quarterly job (.github/workflows/index-seed-refresh.yml) rewrites these files, so nothing here
# pins a member or a count: only what must hold after any refresh.

def _file_rows(path: Path) -> list[dict]:
    """The file read without the loader, to compare the loader against."""
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_the_committed_sp500_file_loads_as_the_runtime_file(dirs):
    seed, runtime = dirs
    runtime.mkdir()
    shutil.copyfile(REAL_SEED_DIR / "sp500.csv", runtime / "sp500.csv")
    # seed dir is empty: only the runtime file can answer
    rows = index_lists.load_rows("sp500")
    assert index_lists.source_path("sp500") == runtime / "sp500.csv"
    on_disk = _file_rows(REAL_SEED_DIR / "sp500.csv")
    assert [(r["symbol"], r["sector"], r["liquidity"]) for r in rows] == \
        [(r["symbol"], r["sector"], r["liquidity"]) for r in on_disk]
    assert sum(float(r["liquidity"] or 0) > 0 for r in rows) > len(rows) // 2
    assert set(index_lists.COLUMNS) <= set(rows[0])   # name and industry exist, even if empty


@pytest.mark.parametrize("name", index_lists.LIST_NAMES)
def test_committed_seeds_load_and_are_well_formed(name):
    rows = index_lists.seed_rows(name)      # raises on a bad ticker or a duplicate
    lo, hi = ROW_RANGES[name]
    assert lo <= len(rows) <= hi
    assert len(rows) == len(_file_rows(REAL_SEED_DIR / f"{name}.csv"))
    assert {r["sector"] for r in rows} <= CANONICAL_SECTORS | {"Unknown"}
    assert index_lists.symbols(name) == [r["symbol"] for r in rows]


# ── read rule and read validation ────────────────────────────────────────────

def test_seed_is_used_when_the_runtime_file_is_missing(dirs):
    seed, runtime = dirs
    _seed_all(seed)
    assert index_lists.source_path("sp500") == seed / "sp500.csv"
    assert len(index_lists.load_rows("sp500")) == 410


def test_runtime_file_wins_over_the_seed_when_valid(dirs):
    seed, runtime = dirs
    _seed_all(seed)
    _write(runtime / "sp500.csv", [(s, "Utilities", "2.0", "", "") for s in _tickers(450)])
    rows = index_lists.load_rows("sp500")
    assert len(rows) == 450 and rows[0]["sector"] == "Utilities"


@pytest.mark.parametrize("what", ["no_symbol_column", "bad_ticker", "duplicate", "below_floor", "empty_ticker"])
def test_corrupt_runtime_file_is_logged_and_the_seed_is_used(dirs, caplog, what):
    seed, runtime = dirs
    _seed_all(seed)
    good = [(s, "Utilities", "2.0", "", "") for s in _tickers(450)]
    if what == "no_symbol_column":
        runtime.mkdir()
        (runtime / "sp500.csv").write_text("ticker,sector\nAAA,Energy\n", encoding="utf-8")
    elif what == "bad_ticker":
        _write(runtime / "sp500.csv", good + [("bad ticker!", "Utilities", "2.0", "", "")])
    elif what == "duplicate":
        _write(runtime / "sp500.csv", good + [good[0]])
    elif what == "below_floor":
        _write(runtime / "sp500.csv", good[:399])
    else:
        _write(runtime / "sp500.csv", good + [("", "Utilities", "2.0", "", "")])
    with caplog.at_level(logging.ERROR, logger=index_lists.logger.name):
        rows = index_lists.load_rows("sp500")
    assert len(rows) == 410 and rows[0]["sector"] == "Energy"        # the whole seed, never a half-read
    assert index_lists.source_path("sp500") == seed / "sp500.csv"
    assert any(r.levelno == logging.ERROR and "sp500" in r.getMessage() for r in caplog.records)


def test_missing_runtime_file_is_not_an_error_message(dirs, caplog):
    seed, _ = dirs
    _seed_all(seed)
    with caplog.at_level(logging.ERROR, logger=index_lists.logger.name):
        index_lists.load_rows("sp500")
    assert not caplog.records


@pytest.mark.parametrize("name,floor,ok_n", [("sp500", 400, 400), ("ndx100", 80, 80), ("dow30", 25, 25)])
def test_floors_are_loose_and_per_list(dirs, name, floor, ok_n):
    assert index_lists.FLOORS[name] == floor
    seed, runtime = dirs
    _seed_all(seed)
    _write(runtime / f"{name}.csv", [(s, "Energy", "", "", "") for s in _tickers(ok_n)])
    assert len(index_lists.load_rows(name)) == ok_n


def test_neither_file_usable_raises(dirs):
    with pytest.raises(index_lists.IndexListError):
        index_lists.load_rows("sp500")


def test_class_share_tickers_with_a_dot_are_valid(dirs):
    seed, _ = dirs
    _seed_all(seed)
    rows = [(s, "Energy", "1", "", "") for s in _tickers(409, "S")] + [("BRK.B", "Financials", "9", "", "")]
    _write(seed / "sp500.csv", rows)
    assert "BRK.B" in index_lists.symbols("sp500")


# ── writing, first start, extra columns ──────────────────────────────────────

def test_first_start_copies_the_current_file_keeping_volumes(dirs):
    seed, runtime = dirs
    shutil.copyfile(REAL_SEED_DIR / "sp500.csv", seed / "sp500.csv")
    shutil.copyfile(REAL_SEED_DIR / "ndx100.csv", seed / "ndx100.csv")
    shutil.copyfile(REAL_SEED_DIR / "dow30.csv", seed / "dow30.csv")
    copied = index_lists.ensure_runtime_files()
    assert sorted(copied) == ["dow30", "ndx100", "sp500"]
    assert (runtime / "sp500.csv").read_bytes() == (seed / "sp500.csv").read_bytes()
    assert index_lists.source_path("sp500") == runtime / "sp500.csv"
    first = next(r for r in _file_rows(REAL_SEED_DIR / "sp500.csv") if r["liquidity"])
    vols = {r["symbol"]: r["liquidity"] for r in _file_rows(runtime / "sp500.csv")}
    assert vols[first["symbol"]] == first["liquidity"]
    # a second start copies nothing and never overwrites a runtime file
    edited = (runtime / "sp500.csv").read_text(encoding="utf-8").replace(first["liquidity"], "1.5", 1).encode("utf-8")
    assert edited != (seed / "sp500.csv").read_bytes()
    (runtime / "sp500.csv").write_bytes(edited)
    assert index_lists.ensure_runtime_files() == []
    assert (runtime / "sp500.csv").read_bytes() == edited


def test_write_rows_round_trips_and_keeps_extra_columns(dirs):
    seed, runtime = dirs
    _seed_all(seed)
    rows = index_lists.load_rows("sp500")
    rows[0]["liquidity"] = "77.5"
    rows[0]["note"] = "extra"        # a column this version does not know about
    index_lists.write_rows("sp500", rows)
    again = index_lists.load_rows("sp500")
    assert again[0]["liquidity"] == "77.5" and again[0]["note"] == "extra"
    assert index_lists.source_path("sp500") == runtime / "sp500.csv"
    head = (runtime / "sp500.csv").read_text(encoding="utf-8").splitlines()[0]
    assert head == "symbol,sector,liquidity,name,industry,note"
    assert not list(runtime.glob("*.tmp"))


def test_write_rows_refuses_a_structurally_bad_list(dirs):
    seed, runtime = dirs
    _seed_all(seed)
    with pytest.raises(index_lists.IndexListError):
        index_lists.write_rows("sp500", [{"symbol": "AAA", "sector": "x"}])
    assert not (runtime / "sp500.csv").exists()


# ── retired.csv ──────────────────────────────────────────────────────────────

def test_retire_symbols_keeps_only_known_sectors_and_upserts(dirs):
    _, runtime = dirs
    n = index_lists.retire_symbols(
        [{"symbol": "CAG", "sector": "Consumer Staples", "industry": "Packaged Foods"},
         {"symbol": "XYZ", "sector": "Unknown", "industry": ""},
         {"symbol": "NOS", "sector": "", "industry": ""}],
        removed_on="2026-12-11")
    assert n == 1
    assert index_lists.read_retired() == [
        {"symbol": "CAG", "sector": "Consumer Staples", "industry": "Packaged Foods", "removed_on": "2026-12-11"}]
    index_lists.retire_symbols([{"symbol": "CAG", "sector": "Consumer Staples", "industry": "Foods"}],
                               removed_on="2026-12-20")
    got = index_lists.read_retired()
    assert len(got) == 1 and got[0]["removed_on"] == "2026-12-20" and got[0]["industry"] == "Foods"
    assert (runtime / "retired.csv").read_text(encoding="utf-8").splitlines()[0] == \
        "symbol,sector,industry,removed_on"


def test_read_retired_without_a_file_is_empty(dirs):
    assert index_lists.read_retired() == []


# ── sector resolution (plan 3.1) ─────────────────────────────────────────────

def _sector_world(dirs, tmp_path):
    seed, runtime = dirs
    sp = [("AAA", "Industrials", "1", "", ""), ("UNK", "Unknown", "1", "", ""), ("TWO", "Energy", "1", "", "")]
    _write(seed / "sp500.csv", sp + [(s, "Energy", "1", "", "") for s in _tickers(410, "S")])
    _write(seed / "ndx100.csv", [("NDXO", "Technology", "", "", ""), ("UNK", "Utilities", "", "", ""),
                                 ("TWO", "Materials", "", "", "")] + [(s, "Energy", "", "", "") for s in _tickers(85, "N")])
    _write(seed / "dow30.csv", [("DOWO", "Financials", "", "", ""), ("DUP", "Unknown", "", "", "")]
           + [(s, "Energy", "", "", "") for s in _tickers(30, "D")])
    return seed, runtime


def test_resolution_order_is_sp500_ndx100_dow30_retired_overrides(dirs, tmp_path):
    seed, runtime = _sector_world(dirs, tmp_path)
    _write(runtime / "retired.csv", [("RET", "Health Care", "", "2026-12-01"), ("DUP", "Real Estate", "", "2026-12-01")],
           header="symbol,sector,industry,removed_on")
    (tmp_path / "sector_overrides.csv").write_text(
        "symbol,sector,source,as_of\nRET,Energy,x,x\nDUP,Energy,x,x\nONLYOV,Materials,x,x\nNDXO,Energy,x,x\n",
        encoding="utf-8")
    assert sector_map.sector_for_symbol("AAA")[0] == "Industrials"      # sp500
    assert sector_map.sector_for_symbol("TWO")[0] == "Energy"           # sp500 beats ndx100 (Materials)
    assert sector_map.sector_for_symbol("UNK")[0] == "Utilities"        # sp500 Unknown, ndx100 answers
    assert sector_map.sector_for_symbol("NDXO")[0] == "Technology"      # Nasdaq-only member, ndx100 beats overrides
    assert sector_map.sector_for_symbol("DOWO")[0] == "Financials"      # dow30
    assert sector_map.sector_for_symbol("DUP")[0] == "Real Estate"      # dow30 Unknown, retired beats overrides
    assert sector_map.sector_for_symbol("RET")[0] == "Health Care"      # retired beats overrides
    assert sector_map.sector_for_symbol("ONLYOV")[0] == "Materials"     # overrides last


@pytest.mark.parametrize("which", ["sp500", "ndx100", "dow30", "retired", "overrides"])
def test_each_source_is_part_of_the_mtime_check(dirs, tmp_path, which):
    seed, runtime = _sector_world(dirs, tmp_path)
    _write(runtime / "retired.csv", [("RET", "Health Care", "", "2026-12-01")], header="symbol,sector,industry,removed_on")
    ov = tmp_path / "sector_overrides.csv"
    ov.write_text("symbol,sector,source,as_of\nOV,Materials,x,x\n", encoding="utf-8")
    probe = {"sp500": "AAA", "ndx100": "NDXO", "dow30": "DOWO", "retired": "RET", "overrides": "OV"}[which]
    before = sector_map.sector_for_symbol(probe)[0]
    assert before is not None
    import os

    def rewrite(path: Path, text: str) -> None:
        old = path.stat().st_mtime_ns
        path.write_text(text, encoding="utf-8")
        os.utime(path, ns=(old + 5_000_000_000, old + 5_000_000_000))   # a later mtime, as a real rewrite has

    if which == "overrides":
        rewrite(ov, "symbol,sector,source,as_of\nOV,Energy,x,x\n")
    elif which == "retired":
        rewrite(runtime / "retired.csv", "symbol,sector,industry,removed_on\nRET,Energy,,2026-12-02\n")
    else:
        rows = index_lists.load_rows(which)
        for r in rows:
            if r["symbol"] == probe:
                r["sector"] = "Energy"
        index_lists.write_rows(which, rows)
        os.utime(runtime / f"{which}.csv", ns=(10**18, 10**18))
    assert sector_map.sector_for_symbol(probe)[0] == "Energy"


def test_a_removed_symbol_keeps_its_sector_through_retired_csv(dirs, tmp_path):
    seed, runtime = dirs
    sp = [("CAG", "Consumer Staples", "5.0", "ConAgra", "Packaged Foods"),
          ("STP", "Consumer Staples", "5.0", "", "")] + [(s, "Energy", "1", "", "") for s in _tickers(408, "S")]
    _write(seed / "sp500.csv", sp)
    _write(seed / "ndx100.csv", [(s, "Energy", "", "", "") for s in _tickers(85, "N")])
    _write(seed / "dow30.csv", [(s, "Energy", "", "", "") for s in _tickers(30, "D")])
    assert sector_map.sector_for_symbol("CAG")[0] == "Consumer Staples"
    # the symbol is removed from the list; the writer first records it in retired.csv
    rows = index_lists.load_rows("sp500")
    gone = [r for r in rows if r["symbol"] == "CAG"]
    index_lists.retire_symbols(gone, removed_on="2026-12-11")
    index_lists.write_rows("sp500", [r for r in rows if r["symbol"] != "CAG"])
    assert "CAG" not in index_lists.symbols("sp500")
    assert sector_map.sector_for_symbol("CAG") == ("Consumer Staples", "XLP")
    # retired.csv never adds anything to a scan universe
    assert "CAG" not in expand_universe(["SP500"])
    assert "CAG" not in expand_universe(["SECTOR:XLP"])
    # and when it returns to a list, the list is read again (list files come first)
    rows = index_lists.load_rows("sp500")
    rows.append({"symbol": "CAG", "sector": "Health Care", "liquidity": "1", "name": "", "industry": ""})
    index_lists.write_rows("sp500", rows)
    import os
    os.utime(runtime / "sp500.csv", ns=(10**18 + 1, 10**18 + 1))
    assert sector_map.sector_for_symbol("CAG")[0] == "Health Care"


def test_a_nasdaq_only_member_has_its_sector_on_real_data():
    sp = set(index_lists.symbols("sp500"))
    only = {r["symbol"]: r["sector"] for r in index_lists.seed_rows("ndx100")
            if r["symbol"] not in sp and r["sector"] != "Unknown"}
    assert only
    assert {s: sector_map.sector_for_symbol(s)[0] for s in only} == only


# ── presets read at use time; counts consistent ──────────────────────────────

def test_ndx100_and_dow30_are_no_longer_constants():
    assert not hasattr(universe_presets, "NDX100")
    assert not hasattr(universe_presets, "DOW30")


def test_presets_resolve_ndx100_and_dow30_at_use_time(dirs):
    seed, runtime = dirs
    _seed_all(seed)
    assert len(expand_universe(["NDX100"])) == 85
    assert len(expand_universe(["DOW30"])) == 30
    _write(runtime / "ndx100.csv", [(s, "Energy", "", "", "") for s in _tickers(90, "Q")])
    assert len(expand_universe(["NDX100"])) == 90          # no restart, no reimport
    assert expand_universe(["NDX100"])[0] == "QAAA"


def test_preset_unavailable_when_no_list_file_is_usable(dirs):
    with pytest.raises(universe_presets.PresetUnavailableError):
        expand_universe(["SP500"])
    with pytest.raises(universe_presets.PresetUnavailableError):
        expand_universe(["NDX100"])


def test_sector_universe_sizes_add_up_to_the_committed_sp500():
    rows = index_lists.seed_rows("sp500")
    per_sector = Counter(r["sector"] for r in rows)
    sizes = {name: len(expand_universe([f"SECTOR:{e}"])) for e, name in SECTOR_ETF_TO_NAME.items()}
    assert sizes == dict(per_sector)          # every S&P 500 row is in exactly its own sector
    assert sum(sizes.values()) == len(rows)
    for preset, name in (("SP500", "sp500"), ("NDX100", "ndx100"), ("DOW30", "dow30")):
        assert expand_universe([preset]) == [r["symbol"] for r in index_lists.seed_rows(name)]
    from app.routers import sectors
    assert sectors._build_sector_counts() == sizes


def test_sector_counts_cache_follows_a_rewritten_list(dirs):
    seed, runtime = dirs
    _seed_all(seed)
    from app.routers import sectors
    sectors._counts_sig = None
    assert sectors._get_sector_counts() == {"Energy": 410}
    rows = index_lists.load_rows("sp500")
    for r in rows[:10]:
        r["sector"] = "Utilities"
    index_lists.write_rows("sp500", rows)
    assert sectors._get_sector_counts() == {"Energy": 400, "Utilities": 10}
