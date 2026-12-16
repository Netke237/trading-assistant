# backend/tests/test_update_sp500_liquidity_script.py
"""Tests for the manual update_sp500_liquidity.py script's --dry-run/--force
flags, pre-write backup, and zero-liquidity sanity threshold (#27). The
script is not a package (backend/scripts/ has no __init__.py), so it's
loaded via importlib rather than a normal import.
"""
from __future__ import annotations

import csv
import importlib.util
from pathlib import Path
from unittest.mock import patch

import pytest

_SCRIPT_PATH = Path(__file__).parent.parent / "scripts" / "update_sp500_liquidity.py"
_spec = importlib.util.spec_from_file_location("update_sp500_liquidity", _SCRIPT_PATH)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)  # type: ignore[union-attr]


def _write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["symbol", "sector", "liquidity"])
        writer.writeheader()
        for r in rows:
            writer.writerow(r)


def _read_csv(path):
    return list(csv.DictReader(path.open(encoding="utf-8")))


ROWS = [
    {"symbol": "AAPL", "sector": "Technology", "liquidity": "500.0"},
    {"symbol": "MSFT", "sector": "Technology", "liquidity": "480.0"},
    {"symbol": "KO",   "sector": "Consumer Staples", "liquidity": "120.0"},
    {"symbol": "JPM",  "sector": "Financials", "liquidity": "300.0"},
]


@pytest.fixture()
def lists(tmp_path, monkeypatch):
    """The committed seed holds ROWS; the runtime dir is empty. Returns (seed file, runtime file, backup file)."""
    from app.data import index_lists
    seed = tmp_path / "seed"
    seed.mkdir()
    runtime = tmp_path / "runtime"
    monkeypatch.setattr(index_lists, "SEED_DIR", seed)
    monkeypatch.setattr(index_lists, "RUNTIME_DIR", runtime)
    monkeypatch.setattr(index_lists, "FLOORS", {n: 1 for n in index_lists.LIST_NAMES})   # tiny fixture list
    _write_csv(seed / "sp500.csv", ROWS)
    return seed / "sp500.csv", runtime / "sp500.csv", runtime / "sp500.csv.bak"


def test_dry_run_does_not_write(lists):
    seed_path, csv_path, backup_path = lists
    good_liquidity = {"AAPL": 510.0, "MSFT": 490.0, "KO": 130.0, "JPM": 305.0}
    with patch.multiple(
        _mod,
        fetch_liquidity=lambda symbols: good_liquidity,
        fetch_sectors_for_unknowns=lambda symbols: {},
    ):
        rc = _mod.main(["--dry-run"])
    assert rc == 0
    assert _read_csv(seed_path) == ROWS  # untouched
    assert not csv_path.exists()
    assert not backup_path.exists()


def test_sanity_threshold_aborts_without_force(lists):
    seed_path, csv_path, backup_path = lists
    bad_liquidity = {"AAPL": 0.0, "MSFT": 0.0, "KO": 0.0, "JPM": 300.0}
    with patch.multiple(
        _mod,
        fetch_liquidity=lambda symbols: bad_liquidity,
        fetch_sectors_for_unknowns=lambda symbols: {},
    ):
        rc = _mod.main([])
    assert rc == 1  # non-zero exit
    assert _read_csv(seed_path) == ROWS  # untouched
    assert not csv_path.exists()
    assert not backup_path.exists()


def test_sanity_threshold_overridden_by_force(lists):
    seed_path, csv_path, backup_path = lists
    bad_liquidity = {"AAPL": 0.0, "MSFT": 0.0, "KO": 0.0, "JPM": 300.0}
    with patch.multiple(
        _mod,
        fetch_liquidity=lambda symbols: bad_liquidity,
        fetch_sectors_for_unknowns=lambda symbols: {},
    ):
        rc = _mod.main(["--force"])
    assert rc == 0
    updated = _read_csv(csv_path)
    assert {r["symbol"]: float(r["liquidity"]) for r in updated} == bad_liquidity
    assert backup_path.exists()
    assert _read_csv(backup_path) == ROWS


def test_healthy_fetch_writes_and_backs_up(lists):
    seed_path, csv_path, backup_path = lists
    good_liquidity = {"AAPL": 510.0, "MSFT": 490.0, "KO": 0.0, "JPM": 305.0}
    with patch.multiple(
        _mod,
        fetch_liquidity=lambda symbols: good_liquidity,
        fetch_sectors_for_unknowns=lambda symbols: {},
    ):
        rc = _mod.main([])
    assert rc == 0
    updated = _read_csv(csv_path)
    assert {r["symbol"]: float(r["liquidity"]) for r in updated} == good_liquidity
    assert backup_path.exists()
    assert _read_csv(backup_path) == ROWS
    assert _read_csv(seed_path) == ROWS   # the committed seed is never rewritten


def test_name_and_industry_columns_survive(lists):
    seed_path, csv_path, _ = lists
    seed_path.write_text(
        "symbol,sector,liquidity,name,industry\n"
        "AAPL,Technology,500.0,Apple Inc,Consumer Electronics\nKO,Consumer Staples,120.0,Coca-Cola Co,Soft Drinks\n",
        encoding="utf-8")
    with patch.multiple(
        _mod,
        fetch_liquidity=lambda symbols: {"AAPL": 510.0, "KO": 130.0},
        fetch_sectors_for_unknowns=lambda symbols: {},
    ):
        assert _mod.main([]) == 0
    rows = _read_csv(csv_path)
    assert rows[0] == {"symbol": "AAPL", "sector": "Technology", "liquidity": "510.0",
                       "name": "Apple Inc", "industry": "Consumer Electronics"}


def test_script_refuses_while_another_writer_holds_the_lock(lists, capsys):
    """INDEX-LISTS-AUTO-UPDATE T3: the script takes the same writer lock as Run, Apply and the CLI."""
    from app.data.index_lists_lock import WriterLock
    holder = WriterLock()
    holder.acquire("Run now")
    try:
        with patch.object(_mod, "fetch_liquidity") as fetch:
            assert _mod.main([]) == 1
        fetch.assert_not_called()
    finally:
        holder.release()
    assert "Run now" in capsys.readouterr().err


def test_script_releases_the_lock_when_it_ends(lists):
    from app.data.index_lists_lock import WriterLock
    with patch.object(_mod, "fetch_liquidity", return_value={r["symbol"]: 1.0 for r in ROWS}):
        assert _mod.main([]) == 0
    again = WriterLock()
    again.acquire("next")
    again.release()
