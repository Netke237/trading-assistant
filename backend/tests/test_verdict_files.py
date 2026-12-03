"""T2-B: the generated verdict-relevant file set (plan 9.1-9.3) and its committed lock."""
from __future__ import annotations

import json

from app.services import horizon_verdicts as hv
from tests.verdict_fixtures import BACKEND, CONSTANTS, CUT, TREE, fixture_lock, generator, make_repo


def test_committed_lock_equals_a_fresh_generation():
    committed = json.loads((BACKEND / hv.LOCK_RELPATH).read_bytes().decode("utf-8"))
    assert committed == generator().generate(BACKEND), "run: python backend/scripts/verdict_files.py"
    assert generator().main(["--check"]) == 0


def test_lock_contents_pin_the_plan_requirements():
    lock = json.loads((BACKEND / hv.LOCK_RELPATH).read_bytes().decode("utf-8"))
    # F1: same-module helper closure of a cut module
    assert "_bar_day" in lock["symbols"]["app/routers/stock_scan.py"]
    assert {"_aligned_benchmark", "_direction_conviction_drop", "_RS_BENCHMARK_PROXY"} <= set(
        lock["symbols"]["app/routers/stock_scan.py"])
    assert lock["symbols"]["app/services/historical_store.py"] == ["_read_bars"]
    # F2: data files (whole), cron-updated list excluded on purpose
    assert {"config/scoring_rules.yaml", "config/universe_exclusions.yaml"} <= set(lock["data_files"])
    assert "app/data/sp500.csv" not in lock["data_files"] and "app/data/sp500.csv" in lock["excluded_data"]
    assert hv.PARAMS_RELPATH not in lock["data_files"]
    # G1: the tuner modules and their direct inputs are whole-file members
    assert {"scripts/tune_horizons.py", "app/services/horizon_profiles.py", "app/services/strategy_backtest.py",
            "app/services/walk_forward.py", "app/services/strategy_basket.py", "app/data/confidence_cache.py",
            "app/data/universe_exclusions.py", "app/data/sector_map.py", "app/data/universe_presets.py",
            "app/scoring/stock_scorer.py", "app/services/strategy_param_store.py"} <= set(lock["files"])
    assert not any(f.startswith(("app/routers/", "app/services/notifications")) for f in lock["files"])
    assert set(lock["constants"]["app/services/horizon_profiles.py"]) == {"HOLD_MAX_DAYS", "TUNED_HORIZONS"}
    assert lock["constants"]["app/scoring/stock_scorer.py"] == ["DEFAULT_HOLD_MAX"]


def test_every_real_member_hashes_on_the_live_tree():
    lock = hv.load_lock(BACKEND)
    assert lock is not None
    live = hv.live_member_hashes(hv.member_ids(lock), BACKEND)
    assert [m for m, h in live.items() if h is None] == []


def test_fixture_tree_closure_cut_and_data(tmp_path):
    repo, _ = make_repo(tmp_path)
    lock = fixture_lock(repo / "backend")
    assert lock["files"] == sorted(["scripts/tune_horizons.py", "app/services/horizon_tuning/__init__.py",
                                    "app/services/horizon_tuning/core.py", "app/helpers/util.py"])
    # cut module: only the named symbol and the same-module names it references, to a fixed point
    assert lock["symbols"] == {"app/routers/big.py": ["_K", "_helper", "_used"]}
    assert "app/models/thing.py" not in lock["files"]
    assert lock["data_files"] == ["config/scoring.yaml"]
    assert lock["constants"] == {"app/helpers/util.py": ["HOLD_MAX_DAYS"],
                                 "app/services/horizon_tuning/core.py": ["SIGNAL_CACHE_VERSION"]}
    assert set(lock["cut"]) == set(CUT)


def test_new_import_in_a_tuning_module_changes_the_generated_set(tmp_path):
    repo, _ = make_repo(tmp_path)
    root = repo / "backend"
    before = fixture_lock(root)
    (root / "app/helpers/extra.py").write_text("Y = 2\n")
    core = root / "app/services/horizon_tuning/core.py"
    core.write_text(core.read_text() + "from app.helpers import extra\n")
    after = fixture_lock(root)
    assert "app/helpers/extra.py" in after["files"] and after != before


def test_crlf_checkout_generates_the_same_lock(tmp_path):
    lf, _ = make_repo(tmp_path / "a")
    crlf, _ = make_repo(tmp_path / "b", crlf=True)
    assert fixture_lock(lf / "backend") == fixture_lock(crlf / "backend")
    assert set(TREE) >= set(fixture_lock(crlf / "backend")["seeds"])
