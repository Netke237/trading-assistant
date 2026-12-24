"""T2-B: verdict store, hashing, staleness on every read, fail-closed loader (plan 2.1, 9.1-9.3)."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from app.services import cell_adopt
from app.services import horizon_verdicts as hv
from tests.verdict_fixtures import (BACKEND, FINAL_PARAMS, git, import_run, make_repo, row, write_lock,
                                    write_run)

CELL = ("pullback_ema", "Bullish", "Swing")


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("verdict_template")
    repo, commit = make_repo(tmp_path)
    import_run(repo, write_run(tmp_path, commit))
    return repo / "backend"


@pytest.fixture()
def world(template, tmp_path):
    dst = tmp_path / "w" / "backend"
    shutil.copytree(template, dst)
    return dst


def verdict(root, cell=CELL):
    return hv.cell_verdict(*cell, root=root)


def edit(root, rel, old, new):
    p = root / rel
    text = p.read_bytes().decode("utf-8")
    assert old in text, (rel, old)
    p.write_bytes(text.replace(old, new).encode("utf-8"))


def adopt(root, *, evidence_sha=None, params_hash=None, active=None):
    """What Adopt (T2-C) will write: the sibling adopted block and the active params."""
    cells = hv.load_cells(root / hv.VERDICTS_RELPATH)
    cell = cells[CELL]
    p = root / hv.PARAMS_RELPATH
    doc = yaml.safe_load(p.read_text())
    s = doc["strategies"]["pullback_ema"]
    s["active"] = {"bullish": {"Swing": FINAL_PARAMS if active is None else active}}
    s["adopted"] = {"bullish": {"Swing": {"adopted_at": "2026-12-01T00:00:00+00:00",
                                          "evidence_sha256": evidence_sha or hv.evidence_sha256(cell),
                                          "params_hash": params_hash or cell["final_params_hash"],
                                          "report_path": cell["evidence"]["report_path"]}}}
    p.write_text(yaml.safe_dump(doc))


# ── primitives ───────────────────────────────────────────────────────────────

def test_final_params_hash_is_canonical():
    assert hv.final_params_hash({"b": 1, "a": [1, 2]}) == hv.final_params_hash({"a": [1, 2], "b": 1})
    assert hv.final_params_hash({"a": 1}) == "015abd7f5cc57a2dd94b7590f04ad8084273905ee33ec5cebeae62276a97f862"
    assert hv.final_params_hash({"a": 1}) != hv.final_params_hash({"a": 2})


def test_verdict_hash_ignores_crlf():
    assert hv.verdict_hash("a\nb\n") == hv.verdict_hash("a\r\nb\r\n") == hv.verdict_hash(b"a\r\nb\n")


SRC = "X = {\n    'a': 1,\n}\n\n\n@dec\ndef f(a):\n    # comment\n    return a\n\nasync def g():\n    pass\n"


def test_symbol_source_spans_decorators_and_statements_and_ignores_crlf():
    assert hv.symbol_source(SRC, "f") == "@dec\ndef f(a):\n    # comment\n    return a"
    assert hv.symbol_source(SRC, "X") == "X = {\n    'a': 1,\n}"
    assert hv.symbol_source(SRC.replace("\n", "\r\n"), "f") == hv.symbol_source(SRC, "f")
    with pytest.raises(KeyError):
        hv.symbol_source(SRC, "missing")


def test_symbol_source_on_a_real_stock_scan_blob_is_lf_crlf_and_checkout_independent():
    text = (BACKEND / "app/routers/stock_scan.py").read_bytes().decode("utf-8").replace("\r\n", "\n")
    lf, crlf = text, text.replace("\n", "\r\n")
    for name in ("_aligned_benchmark", "_bar_day", "_direction_conviction_drop"):
        assert hv.symbol_source(lf, name) == hv.symbol_source(crlf, name)
        assert hv.verdict_hash(hv.symbol_source(lf, name))
    try:
        blob = subprocess.run(["git", "show", "HEAD:backend/app/routers/stock_scan.py"], cwd=BACKEND,
                              capture_output=True, check=True).stdout.decode("utf-8")
    except Exception:  # noqa: BLE001 - no git: the CRLF/LF checks above stand
        return
    if blob.replace("\r\n", "\n") == text:       # unchanged since HEAD: blob and live checkout agree
        assert hv.symbol_source(blob, "_aligned_benchmark") == hv.symbol_source(text, "_aligned_benchmark")


def test_yaml_section_hash_ignores_active_and_adopted_only():
    base = {"tuning": {"a": 1}, "strategies": {"s": {"search": {"x": 1}, "exit": {"y": 1}, "baseline": {"z": 1},
                                                     "active": {"bullish": {}}, "adopted": {}}}}
    h = hv.canonical_yaml_section_hash(base)
    other = {"tuning": {"a": 1}, "strategies": {"s": {**base["strategies"]["s"], "active": {"bullish": {"Swing": 1}},
                                                       "adopted": {"bullish": {"Swing": {"k": 1}}}}}}
    assert hv.canonical_yaml_section_hash(other) == h
    for section in ("search", "exit", "baseline"):
        changed = {"tuning": {"a": 1}, "strategies": {"s": {**base["strategies"]["s"], section: {"q": 9}}}}
        assert hv.canonical_yaml_section_hash(changed) != h
    assert hv.canonical_yaml_section_hash({**base, "tuning": {"a": 2}}) != h


# ── cell states ──────────────────────────────────────────────────────────────

def test_an_empty_verdict_file_means_everything_unvalidated(tmp_path):
    empty = tmp_path / "horizon_verdicts.yaml"
    empty.write_text("schema_version: 1\ncells: []\n")
    assert hv.parse_verdict_doc(yaml.safe_load(empty.read_text())) == {}
    for h in hv.TUNED_HORIZONS:
        v = hv.cell_verdict("pullback_ema", "Bullish", h, verdicts_path=empty)
        assert (v.state, v.reason) == (hv.UNVALIDATED, hv.NO_EVIDENCE)


def test_the_shipped_file_holds_the_j1_run_as_imported():
    # Every shipped cell is the row of its own committed J1 report (IMPORT_RUNBOOK.md, #736), field by
    # field, and every report row has its cell: 60 cells, 19 Bullish passes, 11 Bullish fails, 30 Bearish
    # blocked by P0B. Stored fields only: whether a cell is stale is recomputed from live code and is not
    # pinned here.
    import hashlib
    import json
    repo = BACKEND.parent
    cells = hv.parse_verdict_doc(yaml.safe_load((BACKEND / hv.VERDICTS_RELPATH).read_text()))
    rows = {}
    for summary in sorted((repo / "docs/superpowers/measurements/2026-11-16-j1-run").glob("*/tuning_summary.json")):
        for row in json.loads(summary.read_bytes())["cells"]:
            key = hv.cell_key(row["strategy"], row["direction"], row["horizon"])
            assert key not in rows
            rows[key] = (summary, row)
    assert len(rows) == 12 * 5 and set(cells) == set(rows)
    for key, cell in cells.items():
        summary, row = rows[key]
        ev = cell["evidence"]
        assert repo / ev["report_path"] == summary
        assert ev["report_sha256"] == hashlib.sha256(summary.read_bytes()).hexdigest()
        assert ev["code_commit"] == "d15620d8bcf47d130d6341667441ad6ad22e7c15"
        assert [r["audit"] for r in ev["rebound"]] == ["j1-d15620d8-b25570c5"]
        assert cell["passes_bar"] is row["passes_bar"]
        assert cell["verdict_label"] == row["verdict"]
        assert cell["failed_criteria"] == list(row["failed_criteria"])
        assert cell["final_params"] == row["final_params"]
        assert cell["final_params_hash"] == (None if row["final_params"] is None
                                             else hv.final_params_hash(row["final_params"]))
        assert cell["research_only"] is bool(row.get("research_only", False))
    summary = {}
    for (_, direction, _), cell in cells.items():
        k = (direction, cell["passes_bar"], cell["verdict_label"])
        summary[k] = summary.get(k, 0) + 1
    assert summary == {("Bullish", True, "passes"): 19, ("Bullish", False, "fails"): 11,
                       ("Bearish", False, "blocked (P0B)"): 30}


def test_states_for_an_imported_run(world):
    passing = verdict(world)
    assert (passing.state, passing.reason) == (hv.UNVALIDATED, hv.PASSES_NOT_ADOPTED)
    assert passing.evidence_ref["evidence_sha256"] and passing.passes_bar is True
    failing = verdict(world, ("pullback_ema", "Bullish", "Position"))
    assert (failing.state, failing.reason) == (hv.UNVALIDATED, hv.FAILS_BAR)
    assert failing.failed_criteria == ("oos_ci_lower", "fire_rate")
    assert verdict(world, ("pullback_ema", "Bullish", "Annual")).reason == hv.NO_EVIDENCE
    assert verdict(world, ("ma_crossover", "Bullish", "Swing")).reason == hv.NO_EVIDENCE


def test_bearish_is_blocked_with_or_without_evidence(world):
    for horizon in ("Swing", "Annual"):
        v = verdict(world, ("pullback_ema", "Bearish", horizon))
        assert v.state == hv.BLOCKED_BEARISH
    assert hv.cell_verdict("pullback_ema", "bearish", "Swing", root=world).state == hv.BLOCKED_BEARISH


@pytest.mark.parametrize("strategy", ["breakout_setup", "fibonacci_pullback"])
def test_pre_breakout_cells_are_research_only(world, strategy):
    v = verdict(world, (strategy, "Bullish", "Swing"))
    assert (v.state, v.reason) == (hv.UNVALIDATED, hv.RESEARCH_ONLY)


def test_adopted_cell(world):
    adopt(world)
    v = verdict(world)
    assert (v.state, v.reason, v.adopted_at) == (hv.ADOPTED, None, "2026-12-01T00:00:00+00:00")


def test_adopted_with_another_evidence_sha_or_params_hash_is_stale(world):
    adopt(world, evidence_sha="0" * 64)
    assert verdict(world).reason == hv.STALE_EVIDENCE and verdict(world).state == hv.UNVALIDATED
    adopt(world, params_hash="0" * 64)
    assert verdict(world).reason == hv.STALE_EVIDENCE


def test_active_params_that_differ_from_the_adopted_ones_are_a_mismatch(world):
    adopt(world, active={"x": 2})
    assert (verdict(world).state, verdict(world).reason) == (hv.UNVALIDATED, hv.PARAMS_MISMATCH)


def test_unreadable_params_file_never_adopts(world):
    adopt(world)
    (world / hv.PARAMS_RELPATH).write_text("tuning: [unclosed\n")
    v = verdict(world)
    assert v.state == hv.UNVALIDATED          # the YAML section member cannot be hashed either: stale


# ── cells with no final parameters ───────────────────────────────────────────

def rewrite_cell(root, **changes):
    """Rewrite the stored Swing cell; a value of ``...`` removes the key."""
    path = root / hv.VERDICTS_RELPATH
    doc = yaml.safe_load(path.read_text())
    cell = next(c for c in doc["cells"] if (c["strategy"], c["direction"], c["horizon"]) == CELL)
    for key, value in changes.items():
        if value is ...:
            cell.pop(key)
        else:
            cell[key] = value
    path.write_text(yaml.safe_dump(doc))


NO_PARAMS = {"final_params": None, "final_params_hash": None, "passes_bar": False, "verdict_label": "fails",
             "failed_criteria": ["min_oos_trades"]}


def test_a_cell_with_no_final_params_loads_and_fails_the_bar(world):
    rewrite_cell(world, **NO_PARAMS)
    v = verdict(world)
    assert (v.state, v.reason, v.passes_bar) == (hv.UNVALIDATED, hv.FAILS_BAR, False)
    assert v.evidence_ref["params_hash"] is None and v.evidence_ref["evidence_sha256"]


def test_a_cell_with_no_final_params_is_never_adopted(world, monkeypatch):
    """Not even by a matching adopted block with no active params, and Adopt refuses it."""
    rewrite_cell(world, **NO_PARAMS)
    cell = hv.load_cells(world / hv.VERDICTS_RELPATH)[CELL]
    p = world / hv.PARAMS_RELPATH
    doc = yaml.safe_load(p.read_text())
    s = doc["strategies"]["pullback_ema"]
    s.pop("active")
    s["adopted"] = {"bullish": {"Swing": {"evidence_sha256": hv.evidence_sha256(cell), "params_hash": None}}}
    p.write_text(yaml.safe_dump(doc))
    assert verdict(world).state == hv.UNVALIDATED
    monkeypatch.setattr(cell_adopt, "ROOT", world)
    with pytest.raises(cell_adopt.AdoptError) as exc:
        cell_adopt.adopt(*CELL, evidence_sha256=hv.evidence_sha256(cell), expected_state_version="x")
    assert (exc.value.status, exc.value.code) == (409, "fails_bar")


@pytest.mark.parametrize("changes", [
    {**NO_PARAMS, "passes_bar": True},
    {**NO_PARAMS, "verdict_label": "passes"},
    {**NO_PARAMS, "final_params": ...},
    {**NO_PARAMS, "final_params_hash": ...},
    {**NO_PARAMS, "final_params": {"x": 1}},
    {**NO_PARAMS, "final_params_hash": hv.final_params_hash(None)},
    {"final_params": None},
    {"final_params_hash": None},
    {"final_params_hash": 7},
], ids=["passes_bar", "passes_label", "no_params_key", "no_hash_key", "params_without_hash", "hash_of_null",
        "null_params_with_hash", "null_hash_with_params", "hash_not_a_string"])
def test_inconsistent_no_params_cells_fail_the_whole_file_closed(world, changes):
    rewrite_cell(world, **changes)
    for cell in [CELL, ("pullback_ema", "Bullish", "Position")]:
        v = verdict(world, cell)
        assert (v.state, v.reason) == (hv.UNVALIDATED, hv.NO_EVIDENCE)


# ── fail closed ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("content", ["::: not yaml [", "schema_version: 2\ncells: []\n", "cells: notalist\n",
                                     "schema_version: 1\ncells:\n- {strategy: pullback_ema}\n", "- a\n- b\n"])
def test_corrupt_or_invalid_verdict_file_is_no_evidence_everywhere(world, content):
    (world / hv.VERDICTS_RELPATH).write_text(content)
    for cell in [CELL, ("pullback_ema", "Bullish", "Position")]:
        v = verdict(world, cell)
        assert (v.state, v.reason) == (hv.UNVALIDATED, hv.NO_EVIDENCE)


def test_duplicate_cell_in_the_file_fails_closed(world):
    doc = yaml.safe_load((world / hv.VERDICTS_RELPATH).read_text())
    doc["cells"].append(doc["cells"][0])
    (world / hv.VERDICTS_RELPATH).write_text(yaml.safe_dump(doc))
    assert verdict(world).reason == hv.NO_EVIDENCE


def test_unreadable_path_never_raises(world, monkeypatch):
    monkeypatch.setattr(hv, "load_cells", lambda p: (_ for _ in ()).throw(RuntimeError("boom")))
    assert verdict(world).reason == hv.NO_EVIDENCE


# ── staleness, computed on every read ────────────────────────────────────────

STALE_EDITS = [
    ("whole-file member", "app/helpers/util.py", "return 1", "return 22"),
    ("constant value", "app/helpers/util.py", "'Swing': 15", "'Swing': 16"),
    ("tuner script", "scripts/tune_horizons.py", "import core", "import core  # x!"),
    ("horizon_tuning module", "app/services/horizon_tuning/core.py", "= 3", "= 4"),
    ("cut symbol body", "app/routers/big.py", "return _helper()", "return _helper() + 1"),
    ("same-module helper of a cut symbol", "app/routers/big.py", "return _K", "return _K + 100"),
    ("module constant read by a cut symbol", "app/routers/big.py", "_K = 3", "_K = 4"),
    ("data file", "config/scoring.yaml", "a: 1", "a: 2"),
    ("yaml search section", "config/strategy_params.yaml", "- 2", "- 3"),
    ("yaml tuning block", "config/strategy_params.yaml", "held_out_months: 12", "held_out_months: 13"),
]


@pytest.mark.parametrize("label,rel,old,new", STALE_EDITS, ids=[e[0] for e in STALE_EDITS])
def test_each_member_category_going_stale_is_seen_on_the_next_read(world, label, rel, old, new):
    adopt(world)
    assert verdict(world).state == hv.ADOPTED
    edit(world, rel, old, new)
    v = verdict(world)
    assert (v.state, v.reason) == (hv.UNVALIDATED, hv.STALE_EVIDENCE)
    assert v.stale_members


def test_edits_outside_the_set_do_not_stale(world):
    adopt(world)
    edit(world, "app/routers/big.py", "return 99", "return 100")                 # _unrelated is not a member
    edit(world, "config/strategy_params.yaml", "x: 1", "x: 1\n          z: 5")   # active only (params mismatch aside)
    (world / "app/models/thing.py").write_text("X = 2\n")                         # a cut module with no symbols
    doc = yaml.safe_load((world / hv.PARAMS_RELPATH).read_text())
    doc["strategies"]["pullback_ema"]["active"]["bullish"]["Swing"] = FINAL_PARAMS
    (world / hv.PARAMS_RELPATH).write_text(yaml.safe_dump(doc))
    assert verdict(world).state == hv.ADOPTED


def test_only_active_and_adopted_edits_are_not_stale(world):
    before = verdict(world)
    adopt(world)
    assert verdict(world).state == hv.ADOPTED and before.reason == hv.PASSES_NOT_ADOPTED
    assert verdict(world, ("pullback_ema", "Bullish", "Position")).reason == hv.FAILS_BAR


def test_missing_live_member_missing_lock_missing_generator_are_stale(world):
    (world / "config/scoring.yaml").unlink()
    assert verdict(world).reason == hv.STALE_EVIDENCE


@pytest.mark.parametrize("rel", ["config/verdict_files.lock.json", "scripts/verdict_files.py"])
def test_missing_lock_or_generator_script_is_stale_never_skipped(world, rel):
    (world / rel).unlink()
    v = verdict(world)
    assert (v.state, v.reason) == (hv.UNVALIDATED, hv.STALE_EVIDENCE)
    assert verdict(world, ("pullback_ema", "Bullish", "Position")).reason == hv.STALE_EVIDENCE


def test_lock_listing_a_member_the_evidence_never_recorded_is_stale(world):
    (world / "app/helpers/extra.py").write_text("Y = 1\n")
    edit(world, "app/services/horizon_tuning/core.py", "SIGNAL_CACHE_VERSION", "from app.helpers import extra\nSIGNAL_CACHE_VERSION")
    write_lock(world)
    assert verdict(world).reason == hv.STALE_EVIDENCE


def test_a_missing_recorded_value_is_stale_not_no_difference(world):
    doc = yaml.safe_load((world / hv.VERDICTS_RELPATH).read_text())
    for cell in doc["cells"]:
        cell["evidence"]["members"].pop("file:app/helpers/util.py")
    (world / hv.VERDICTS_RELPATH).write_text(yaml.safe_dump(doc))
    assert verdict(world).reason == hv.STALE_EVIDENCE


def test_crlf_copy_of_every_member_hashes_identically(world, tmp_path):
    adopt(world)
    dst = tmp_path / "crlf" / "backend"
    shutil.copytree(world, dst, ignore=shutil.ignore_patterns("*.pyc", "__pycache__"))
    for p in dst.rglob("*"):
        if p.is_file() and p.suffix in {".py", ".yaml", ".json"} and p.name != "horizon_verdicts.yaml":
            p.write_bytes(p.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert hv.cell_verdict(*CELL, root=dst).state == hv.ADOPTED


def test_evaluation_in_a_tree_with_no_git_works(world, tmp_path, monkeypatch):
    adopt(world)
    dst = tmp_path / "image" / "backend"
    shutil.copytree(world, dst)
    assert not (tmp_path / "image" / ".git").exists()
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("subprocess used")))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("subprocess used")))
    assert hv.cell_verdict(*CELL, root=dst).state == hv.ADOPTED


def test_stale_cell_is_never_adopted_even_with_a_matching_adopted_block(world):
    adopt(world)
    edit(world, "app/helpers/util.py", "return 1", "return 3")
    assert verdict(world).state != hv.ADOPTED
