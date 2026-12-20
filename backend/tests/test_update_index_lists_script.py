"""INDEX-LISTS-AUTO-UPDATE T5: backend/scripts/update_index_lists.py (plan 3.7 "Command line").

Same service and writer lock as the API; ``--force`` skips the change limit and the two-sightings rule;
``--dry-run`` writes nothing; membership and volume run, the follow-up does not (no app event loop).
The script is not a package, so it is loaded through importlib.
"""
from __future__ import annotations

import csv
import importlib.util
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from app.data import index_lists
from app.data.index_lists_lock import WriterLock
from app.services import fundamentals_store, index_lists_pipeline as pipeline
from app.services import index_membership_service as ims
from app.services import sp500_update_service as svc

_SCRIPT = Path(__file__).parent.parent / "scripts" / "update_index_lists.py"
FIELDS = ("symbol", "sector", "liquidity", "name", "industry")


def _load_script():
    spec = importlib.util.spec_from_file_location("update_index_lists", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(FIELDS), lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in FIELDS})


def _row(sym, sector="Technology", liquidity="100.0"):
    return {"symbol": sym, "sector": sector, "liquidity": liquidity, "name": sym + " Inc", "industry": "X"}


def _page(*syms):
    return [{"symbol": s, "name": s + " Inc", "sector": "Technology", "industry": "X"} for s in syms]


LIVE: dict[str, list[dict]] = {}


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    seed, runtime = tmp_path / "seed", tmp_path / "runtime"
    monkeypatch.setattr(index_lists, "SEED_DIR", seed)
    monkeypatch.setattr(index_lists, "RUNTIME_DIR", runtime)
    monkeypatch.setattr(index_lists, "FLOORS", {n: 1 for n in index_lists.LIST_NAMES})
    for n in index_lists.LIST_NAMES:
        _write_csv(seed / f"{n}.csv", [_row("AAPL"), _row("MSFT"), _row("KO", "Consumer Staples")])
    monkeypatch.setattr(ims, "ROW_RANGES", {n: (1, 20) for n in index_lists.LIST_NAMES})
    monkeypatch.setattr(ims, "CHANGE_LIMITS", {n: 1 for n in index_lists.LIST_NAMES})
    monkeypatch.setattr(ims, "fetch_page", lambda url: "")
    LIVE.clear()
    LIVE.update({n: _page("AAPL", "MSFT", "NVDA") for n in index_lists.LIST_NAMES})   # KO out, NVDA in: 2 changes
    monkeypatch.setattr(ims, "PARSERS", {n: (lambda html, n=n: [dict(r) for r in LIVE[n]])
                                         for n in index_lists.LIST_NAMES})
    monkeypatch.setattr(ims, "yfinance_sector", lambda symbol: None)
    with svc._lock:
        svc._state.update({"status": "idle", "in_progress": False, "error": None})
    started: list[object] = []
    monkeypatch.setattr(fundamentals_store, "prefetch_universe", lambda symbols, *a, **k: started.append(symbols))
    monkeypatch.setattr(pipeline, "_start_ingestion", lambda symbols, loop: started.append(symbols) or "started")
    volume: list[list[str]] = []
    monkeypatch.setattr(svc, "_fetch_liquidity", lambda symbols: volume.append(list(symbols)) or {s: 9.0 for s in symbols})

    async def no_channels(subject, plain, html):
        return False
    monkeypatch.setattr(pipeline, "_default_notify", no_channels)
    return {"volume": volume, "followup": started}


def _symbols(name="sp500"):
    return [r["symbol"] for r in index_lists.load_rows(name)]


def test_a_change_over_the_limit_is_held_and_says_so(env, capsys):
    rc = _load_script().main([])
    out = capsys.readouterr().out
    assert rc == 0
    assert _symbols() == ["AAPL", "MSFT", "KO"]
    assert "held" in out and "--force" in out
    assert env["volume"], "the volume step still runs after a held list"


def test_force_skips_the_change_limit(env, capsys):
    rc = _load_script().main(["--force"])
    assert rc == 0
    assert _symbols() == ["AAPL", "MSFT", "NVDA"]
    assert env["volume"][-1] == ["AAPL", "MSFT", "NVDA"]
    out = capsys.readouterr().out
    assert "NVDA" in out and "applied" in out


def test_the_follow_up_is_skipped_and_the_output_says_when_the_new_symbols_load(env, capsys):
    _load_script().main(["--force"])
    assert env["followup"] == []                       # no ingestion, no fundamentals prefetch from the command line
    assert "next nightly ingestion" in capsys.readouterr().out


def test_dry_run_writes_nothing_and_does_not_download_volume(env, capsys):
    index_lists.ensure_runtime_files()
    before = {p.name: p.read_bytes() for p in index_lists.RUNTIME_DIR.glob("*.csv")}
    rc = _load_script().main(["--dry-run", "--force"])
    out = capsys.readouterr().out
    assert rc == 0
    assert {p.name: p.read_bytes() for p in index_lists.RUNTIME_DIR.glob("*.csv")} == before
    assert env["volume"] == []
    assert "dry run" in out.lower() and "NVDA" in out and "KO" in out


def test_a_busy_lock_exits_1_naming_the_holder_and_changes_nothing(env, capsys):
    lock = WriterLock()
    lock.acquire("the Settings page Run now")
    try:
        rc = _load_script().main(["--force"])
    finally:
        lock.release()
    captured = capsys.readouterr()
    assert rc == 1
    assert "the Settings page Run now" in captured.err
    assert _symbols() == ["AAPL", "MSFT", "KO"] and env["volume"] == []


def test_a_rejected_list_exits_1(env, capsys):
    LIVE["dow30"] = _page("AAPL") * 2                  # duplicates: rule 1
    rc = _load_script().main(["--force"])
    assert rc == 1
    assert "rejected" in capsys.readouterr().out


def test_the_lock_is_free_again_after_the_script_ends(env):
    _load_script().main(["--force"])
    lock = WriterLock()
    lock.acquire("afterwards")
    lock.release()


def test_run_as_a_real_script_from_another_directory_prints_usage():
    done = subprocess.run([sys.executable, str(_SCRIPT), "--help"], capture_output=True, text=True,
                          cwd=str(Path(__file__).parent), timeout=120)
    assert done.returncode == 0 and "--dry-run" in done.stdout and "--force" in done.stdout
