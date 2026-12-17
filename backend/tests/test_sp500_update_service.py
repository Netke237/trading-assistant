# backend/tests/test_sp500_update_service.py
"""Tests for the safety nets added to sp500_update_service._run() (#27):
pre-write backup + a sanity threshold that refuses to overwrite sp500.csv
with a mostly-empty ("bad") fetch. This is the actual unattended nightly
cron path (sp500_scheduler.py -> start_update_task() -> _run()), so these
are the tests that matter most for this fix per PLAN_TIER3_CLEANUP.md #7.
"""
from __future__ import annotations

import csv
from unittest.mock import patch

import pytest

from app.data import index_lists
from app.services import sp500_update_service as svc


def _write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["symbol", "sector", "liquidity"])
        writer.writeheader()
        for r in rows:
            writer.writerow(r)


def _read_csv(path):
    return list(csv.DictReader(path.open(encoding="utf-8")))


def _lists(tmp_path, monkeypatch, rows):
    """Seed list with `rows`, an empty runtime dir. Returns (seed file, runtime file, backup file)."""
    seed = tmp_path / "seed"
    seed.mkdir()
    runtime = tmp_path / "runtime"
    monkeypatch.setattr(index_lists, "SEED_DIR", seed)
    monkeypatch.setattr(index_lists, "RUNTIME_DIR", runtime)
    monkeypatch.setattr(index_lists, "FLOORS", {n: 1 for n in index_lists.LIST_NAMES})   # tiny fixture list
    _write_csv(seed / "sp500.csv", rows)
    return seed / "sp500.csv", runtime / "sp500.csv", runtime / "sp500.csv.bak"


@pytest.fixture(autouse=True)
def _reset_state():
    with svc._lock:
        svc._state.update({
            "status": "idle", "last_updated": None, "symbols_updated": 0,
            "error": None, "in_progress": False,
        })
    yield


def test_run_aborts_write_when_liquidity_data_is_mostly_empty(tmp_path, monkeypatch):
    """Simulates a 'yfinance returns mostly-empty data' night: the CSV must
    NOT be overwritten, and the failure must be loudly observable via
    get_update_state() since nobody watches this path run in real time."""
    original_rows = [
        {"symbol": "AAPL", "sector": "Technology", "liquidity": "500.0"},
        {"symbol": "MSFT", "sector": "Technology", "liquidity": "480.0"},
        {"symbol": "KO",   "sector": "Consumer Staples", "liquidity": "120.0"},
        {"symbol": "JPM",  "sector": "Financials", "liquidity": "300.0"},
    ]
    seed_path, csv_path, backup_path = _lists(tmp_path, monkeypatch, original_rows)

    # 3 of 4 symbols come back zero — well over the abort threshold.
    bad_liquidity = {"AAPL": 0.0, "MSFT": 0.0, "KO": 0.0, "JPM": 300.0}

    with patch.object(svc, "_fetch_liquidity", return_value=bad_liquidity):
        svc._run()

    # Nothing written: no runtime file, the seed untouched.
    assert _read_csv(seed_path) == original_rows
    assert not csv_path.exists()
    # No backup should have been made — nothing was written.
    assert not backup_path.exists()

    state = svc.get_update_state()
    assert state["status"] == "failed"
    assert state["error"] is not None
    assert "liquidity=0" in state["error"] or "0%" in state["error"] or "%" in state["error"]
    assert state["in_progress"] is False


def test_run_writes_and_backs_up_when_liquidity_data_looks_healthy(tmp_path, monkeypatch):
    original_rows = [
        {"symbol": "AAPL", "sector": "Technology", "liquidity": "500.0"},
        {"symbol": "MSFT", "sector": "Technology", "liquidity": "480.0"},
        {"symbol": "KO",   "sector": "Consumer Staples", "liquidity": "120.0"},
        {"symbol": "JPM",  "sector": "Financials", "liquidity": "300.0"},
    ]
    seed_path, csv_path, backup_path = _lists(tmp_path, monkeypatch, original_rows)

    # Only 1 of 4 symbols zero — under the abort threshold, a normal fetch.
    good_liquidity = {"AAPL": 510.0, "MSFT": 490.0, "KO": 0.0, "JPM": 305.0}

    with patch.object(svc, "_fetch_liquidity", return_value=good_liquidity):
        svc._run()

    updated_rows = _read_csv(csv_path)
    assert {r["symbol"]: float(r["liquidity"]) for r in updated_rows} == good_liquidity

    # Pre-write backup was made of the ORIGINAL content before overwriting.
    assert backup_path.exists()
    assert _read_csv(backup_path) == original_rows

    # The committed seed is never rewritten: the runtime file took the update.
    assert _read_csv(seed_path) == original_rows

    state = svc.get_update_state()
    assert state["status"] == "done"
    assert state["error"] is None
    assert state["symbols_updated"] == 3  # AAPL, MSFT, JPM > 0


def test_run_records_failure_state_on_unexpected_exception(tmp_path, monkeypatch):
    _lists(tmp_path, monkeypatch, [{"symbol": "AAPL", "sector": "Technology", "liquidity": "500.0"}])

    with patch.object(svc, "_fetch_liquidity", side_effect=RuntimeError("yfinance down")):
        svc._run()

    state = svc.get_update_state()
    assert state["status"] == "failed"
    assert "yfinance down" in state["error"]


def test_run_keeps_name_and_industry_columns(tmp_path, monkeypatch):
    """The volume writer no longer strips columns it does not own (plan 3.1)."""
    seed = tmp_path / "seed"
    seed.mkdir()
    monkeypatch.setattr(index_lists, "SEED_DIR", seed)
    monkeypatch.setattr(index_lists, "RUNTIME_DIR", tmp_path / "runtime")
    monkeypatch.setattr(index_lists, "FLOORS", {n: 1 for n in index_lists.LIST_NAMES})
    (seed / "sp500.csv").write_text(
        "symbol,sector,liquidity,name,industry\nAAPL,Technology,500.0,Apple Inc,Consumer Electronics\n"
        "KO,Consumer Staples,120.0,Coca-Cola Co,Soft Drinks\n", encoding="utf-8")
    with patch.object(svc, "_fetch_liquidity", return_value={"AAPL": 510.0, "KO": 121.0}):
        svc._run()
    rows = _read_csv(tmp_path / "runtime" / "sp500.csv")
    assert rows[0] == {"symbol": "AAPL", "sector": "Technology", "liquidity": "510.0",
                       "name": "Apple Inc", "industry": "Consumer Electronics"}
    assert rows[1]["name"] == "Coca-Cola Co" and rows[1]["industry"] == "Soft Drinks"
