"""STRATEGY-WATCHES-LOCAL -- strategy-watch runtime data lives in a gitignored file.

The app writes the watch list, the schedule and every watch's progress
(`last_state`) itself, so the tracked `backend/config/strategy_watches.yaml`
showed as modified in every live checkout and could block `git pull`. The
store now reads and writes `backend/config/strategy_watches.local.yaml`
(gitignored, like `scan_schedule.yaml`). On the first start after the update
it copies the old tracked file over once, so no watch and no armed state is
lost; the old file is never written again.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from app.services import strategy_watch_store as sws
from app.services.strategy_watch_store import StrategyWatchStore

_ARMED_MO = {
    "id": "wch_b579a9763023", "symbol": "MO", "strategy_key": "pullback_ema",
    "params_override": {}, "enabled": True,
    "created_at": "2026-06-16T20:35:58.750740+00:00",
    "last_state": {
        "phase": "armed", "direction": "Bullish", "entry_price": 76.25,
        "stop_price": 71.17, "target_price": 79.89, "last_event": "entry",
        "last_event_at": "2026-11-19T02:31:01.801345+00:00",
    },
    "watch_type": "strategy", "trigger_def": None, "interval": "1D", "direction": "Bullish",
}
_SCHEDULE = {"enabled": True, "mode": "eod", "eod_time": "21:30", "poll_hours": 4, "sustain_minutes": 0}


def _write(path: Path, watches: list[dict], schedule: dict = _SCHEDULE) -> bytes:
    path.write_text(yaml.dump({"schedule": schedule, "watches": watches},
                              default_flow_style=False, sort_keys=False))
    return path.read_bytes()


def _watch(wid: str, symbol: str) -> dict:
    return {**_ARMED_MO, "id": wid, "symbol": symbol,
            "last_state": {**_ARMED_MO["last_state"]}}


# -- first start after the update: copy the old file over once ---------------------

def test_first_start_carries_armed_watch_and_schedule_over(tmp_path):
    legacy, local = tmp_path / "strategy_watches.yaml", tmp_path / "strategy_watches.local.yaml"
    _write(legacy, [_ARMED_MO])

    store = StrategyWatchStore(path=local, legacy_path=legacy)

    [w] = store.list_watches()
    assert w["id"] == "wch_b579a9763023"
    assert w["last_state"] == _ARMED_MO["last_state"]     # still armed, same levels
    assert store.get_schedule() == _SCHEDULE
    on_disk = yaml.safe_load(local.read_text())
    assert on_disk["watches"][0]["last_state"]["phase"] == "armed"
    assert on_disk["watches"][0]["last_state"]["entry_price"] == 76.25
    assert on_disk["schedule"] == _SCHEDULE


def test_old_file_is_never_written_again(tmp_path):
    legacy, local = tmp_path / "strategy_watches.yaml", tmp_path / "strategy_watches.local.yaml"
    before = _write(legacy, [_ARMED_MO])

    store = StrategyWatchStore(path=local, legacy_path=legacy)
    store.add_watch("AAPL", "pullback_ema")
    store.update_state("wch_b579a9763023", {"phase": "idle", "last_event": "exit_target"})
    store.set_schedule({"enabled": False})

    assert legacy.read_bytes() == before
    on_disk = yaml.safe_load(local.read_text())
    assert {w["symbol"] for w in on_disk["watches"]} == {"MO", "AAPL"}
    mo = next(w for w in on_disk["watches"] if w["symbol"] == "MO")
    assert mo["last_state"]["last_event"] == "exit_target"
    assert on_disk["schedule"]["enabled"] is False


def test_existing_local_file_wins_and_is_not_overwritten(tmp_path):
    legacy, local = tmp_path / "strategy_watches.yaml", tmp_path / "strategy_watches.local.yaml"
    _write(legacy, [_watch("wch_old", "KO")])
    local_before = _write(local, [_ARMED_MO])

    store = StrategyWatchStore(path=local, legacy_path=legacy)

    assert [w["symbol"] for w in store.list_watches()] == ["MO"]
    assert local.read_bytes() == local_before


def test_unreadable_local_file_is_not_swapped_for_the_old_one_at_start(tmp_path):
    # A broken local file is the operator's data: never swap it for the old copy.
    legacy, local = tmp_path / "strategy_watches.yaml", tmp_path / "strategy_watches.local.yaml"
    _write(legacy, [_watch("wch_old", "KO")])
    local.write_text("watches: [unclosed\n")
    broken = local.read_bytes()

    store = StrategyWatchStore(path=local, legacy_path=legacy)

    assert store.list_watches() == []
    assert local.read_bytes() == broken


def test_no_old_file_and_no_local_file_starts_empty(tmp_path):
    legacy, local = tmp_path / "strategy_watches.yaml", tmp_path / "strategy_watches.local.yaml"

    store = StrategyWatchStore(path=local, legacy_path=legacy)

    assert store.list_watches() == []
    assert not local.exists()
    store.add_watch("AAPL", "pullback_ema")
    assert [w["symbol"] for w in yaml.safe_load(local.read_text())["watches"]] == ["AAPL"]
    assert not legacy.exists()


def test_failed_copy_still_keeps_every_old_watch(tmp_path, monkeypatch):
    # If the one-time copy cannot be written, the app must still run on the old
    # watches, and the next save must write all of them -- never only the new one.
    legacy, local = tmp_path / "strategy_watches.yaml", tmp_path / "strategy_watches.local.yaml"
    before = _write(legacy, [_ARMED_MO])

    def _boom(*_a, **_k):
        raise OSError("disk full")
    monkeypatch.setattr(sws.shutil, "copyfile", _boom)

    store = StrategyWatchStore(path=local, legacy_path=legacy)
    assert [w["symbol"] for w in store.list_watches()] == ["MO"]
    assert store.list_watches()[0]["last_state"]["phase"] == "armed"
    assert not local.exists()

    monkeypatch.setattr(sws.shutil, "copyfile", shutil.copyfile)
    store.add_watch("AAPL", "pullback_ema")
    on_disk = yaml.safe_load(local.read_text())
    assert {w["symbol"] for w in on_disk["watches"]} == {"MO", "AAPL"}
    assert next(w for w in on_disk["watches"] if w["symbol"] == "MO")["last_state"]["phase"] == "armed"
    assert legacy.read_bytes() == before


# -- which files the app uses ------------------------------------------------------

def test_default_store_uses_the_local_file_and_copies_from_the_tracked_one():
    path, legacy = sws._resolve_paths(None)
    assert path.name == "strategy_watches.local.yaml"
    assert legacy is not None and legacy.name == "strategy_watches.yaml"
    assert path.parent == legacy.parent


def test_a_path_from_the_environment_never_copies_from_the_tracked_file(tmp_path):
    # Tests and operators that point the store elsewhere must not import the
    # tracked file's watches.
    path, legacy = sws._resolve_paths(str(tmp_path / "w.yaml"))
    assert path == tmp_path / "w.yaml"
    assert legacy is None


def test_local_file_is_ignored_by_git():
    repo = Path(__file__).resolve().parents[2]
    if shutil.which("git") is None or not (repo / ".git").exists():
        pytest.skip("not inside a git checkout")
    for rel in ("backend/config/strategy_watches.local.yaml",
                "backend/config/strategy_watches.local.yaml.tmp"):
        result = subprocess.run(["git", "check-ignore", "-q", rel], cwd=repo)
        assert result.returncode == 0, f"{rel} is not gitignored"
