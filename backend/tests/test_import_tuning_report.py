"""T2-B: the tuning-report importer (fixtures only; no real J1 result)."""
from __future__ import annotations

import copy
import hashlib
import json

import pytest
import yaml

from app.services import horizon_verdicts as hv
from tests.verdict_fixtures import (BACKEND, default_rows, git, import_run, importer, make_repo, row, write_run)


@pytest.fixture()
def env(tmp_path):
    repo, commit = make_repo(tmp_path)
    return repo, commit, tmp_path


def cells_of(out):
    return hv.parse_verdict_doc(yaml.safe_load(out.read_text()))


def attempt(repo, paths, out=None, **kw):
    mod = importer()
    out = out or repo / "backend/config/horizon_verdicts.yaml"
    before = out.read_bytes() if out.exists() else None
    with pytest.raises(mod.ImportRefused) as exc:
        cells = mod.build_cells(paths["summary"], paths["manifest"], pinned_commit_file=paths["pinned"], repo=repo,
                                report_path="r", root=repo / "backend", main_ref="main", **kw)
        mod.write_cells(out, cells)
    assert (out.read_bytes() if out.exists() else None) == before, "a refusal must write nothing"
    return str(exc.value)


def test_import_copies_the_published_verdict_and_records_provenance(env):
    repo, commit, tmp = env
    paths = write_run(tmp, commit)
    out = import_run(repo, paths)
    cells = cells_of(out)
    assert set(cells) == {("pullback_ema", "Bullish", "Swing"), ("pullback_ema", "Bullish", "Position"),
                          ("pullback_ema", "Bearish", "Swing")}
    c = cells[("pullback_ema", "Bullish", "Position")]
    assert (c["passes_bar"], c["failed_criteria"], c["verdict_label"]) == (False, ["oos_ci_lower", "fire_rate"], "fails")
    assert c["final_params_hash"] == hv.final_params_hash({"x": 1})
    ev = cells[("pullback_ema", "Bullish", "Swing")]["evidence"]
    assert ev["binding"] == "pinned_commit" and ev["code_commit"] == commit
    assert ev["report_sha256"] == hashlib.sha256(paths["summary"].read_bytes()).hexdigest()
    assert ev["manifest_sha256"] == hashlib.sha256(paths["manifest"].read_bytes()).hexdigest()
    assert ev["report_path"] == "docs/run/tuning_summary.json"
    lock = hv.load_lock(repo / "backend")
    assert set(ev["members"]) == set(hv.member_ids(lock))
    assert cells[("pullback_ema", "Bearish", "Swing")]["verdict_label"] == "blocked (P0B)"


def test_importer_never_writes_active_and_never_touches_strategy_params(env):
    repo, commit, tmp = env
    params = repo / "backend/config/strategy_params.yaml"
    before = params.read_bytes()
    out = import_run(repo, write_run(tmp, commit))
    assert params.read_bytes() == before
    text = out.read_text()
    assert "active" not in text and "adopted" not in text
    assert text.startswith("# GENERATED")


def test_importer_copies_never_recomputes(env):
    """A published 'fails' verdict stays 'fails'; params that would 'pass' on any recompute change nothing."""
    repo, commit, tmp = env
    rows = [row(passes=False, failed=["min_symbols"], params={"anything": [1, 2]})]
    c = cells_of(import_run(repo, write_run(tmp, commit, rows)))[("pullback_ema", "Bullish", "Swing")]
    assert (c["passes_bar"], c["failed_criteria"]) == (False, ["min_symbols"])


def test_members_come_from_the_pinned_commit_blob_not_the_working_tree(env):
    repo, commit, tmp = env
    util = repo / "backend/app/helpers/util.py"
    util.write_text(util.read_text() + "# edited after the pinned commit\n")
    out = import_run(repo, write_run(tmp, commit))
    assert hv.cell_verdict("pullback_ema", "Bullish", "Swing", root=repo / "backend", verdicts_path=out).reason == hv.STALE_EVIDENCE


def test_crlf_checkout_of_the_pinned_files_is_not_stale(tmp_path):
    repo, commit = make_repo(tmp_path, crlf=True)
    out = import_run(repo, write_run(tmp_path, commit))
    v = hv.cell_verdict("pullback_ema", "Bullish", "Swing", root=repo / "backend", verdicts_path=out)
    assert v.reason == hv.PASSES_NOT_ADOPTED


# ── refusals ─────────────────────────────────────────────────────────────────

def test_refuses_malformed_summary(env):
    repo, commit, tmp = env
    paths = write_run(tmp, commit)
    paths["summary"].write_text("{not json")
    assert "unreadable" in attempt(repo, paths)
    paths["summary"].write_text(json.dumps([1, 2]))
    assert "not a JSON object" in attempt(repo, paths)
    paths["summary"].write_text(json.dumps({"header": {"git_commit": commit}}))
    assert "header object or a cells list" in attempt(repo, paths)


@pytest.mark.parametrize("mutate,needle", [
    (lambda r: r.pop("passes_bar"), "passes_bar"),
    (lambda r: r.pop("failed_criteria"), "failed_criteria"),
    (lambda r: r.pop("verdict"), "verdict"),
    (lambda r: r.pop("final_params"), "final_params"),
    (lambda r: r.update(horizon="Weekly"), "unknown horizon"),
    (lambda r: r.update(failed_criteria=["made_up"]), "failed_criteria"),
    (lambda r: r.update(verdict="passes", passes_bar=False), "disagrees"),
    (lambda r: r.update(direction="Bullish", verdict="blocked (P0B)", passes_bar=False), "blocked"),
])
def test_refuses_malformed_rows(env, mutate, needle):
    repo, commit, tmp = env
    rows = default_rows()
    mutate(rows[0])
    assert needle in attempt(repo, write_run(tmp, commit, rows))


def test_refuses_duplicate_cell_and_empty_summary(env):
    repo, commit, tmp = env
    rows = default_rows() + [copy.deepcopy(default_rows()[0])]
    assert "duplicate" in attempt(repo, write_run(tmp, commit, rows))
    assert "no cells" in attempt(repo, write_run(tmp, commit, []))


def test_refuses_unprovenanced_input(env):
    repo, commit, tmp = env
    paths = write_run(tmp, commit)
    summary = json.loads(paths["summary"].read_text())
    summary["header"].pop("git_commit")
    paths["summary"].write_text(json.dumps(summary))
    assert "pinned git_commit" in attempt(repo, paths)
    summary["header"]["git_commit"] = "unknown"
    paths["summary"].write_text(json.dumps(summary))
    assert "pinned git_commit" in attempt(repo, paths)
    paths = write_run(tmp, commit)
    paths["manifest"].write_text(json.dumps({"schema": 1}))
    assert "provenance.git_commit" in attempt(repo, paths)


def test_refuses_commit_mismatches(env):
    repo, commit, tmp = env
    assert "manifest git_commit differs" in attempt(repo, write_run(tmp, commit, prov_extra={"git_commit": "0" * 40}))
    assert "PINNED_COMMIT" in attempt(repo, write_run(tmp, commit, pinned="1" * 40))
    assert "PINNED_COMMIT" in attempt(repo, write_run(tmp, commit, pinned=None))


def test_refuses_a_commit_that_does_not_exist_or_is_not_an_ancestor(env):
    repo, commit, tmp = env
    ghost = "f" * 40
    paths = write_run(tmp, ghost, pinned=ghost)
    assert "does not exist" in attempt(repo, paths)
    git(repo, "checkout", "-q", "-b", "side")
    (repo / "backend/app/helpers/util.py").write_text("HOLD_MAX_DAYS = {'Swing': 15}\n")
    git(repo, "commit", "-q", "-a", "-m", "side commit")
    side = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    assert "not an ancestor" in attempt(repo, write_run(tmp, side, pinned=side))


def test_refuses_when_a_verdict_member_is_missing_at_the_pinned_commit(env):
    repo, commit, tmp = env
    (repo / "backend/app/helpers/new_member.py").write_text("Z = 1\n")
    core = repo / "backend/app/services/horizon_tuning/core.py"
    core.write_text(core.read_text() + "from app.helpers import new_member\n")
    from tests.verdict_fixtures import write_lock
    write_lock(repo / "backend")           # the live lock now lists a member the pinned commit never had
    assert "cannot hash verdict member" in attempt(repo, write_run(tmp, commit))


def test_refuses_when_the_lock_or_generator_is_unusable(env):
    repo, commit, tmp = env
    (repo / "backend/scripts/verdict_files.py").unlink()
    assert "lock" in attempt(repo, write_run(tmp, commit))


# ── cells the run found no final parameters for ──────────────────────────────

def null_row(**kw) -> dict:
    """A published row with no fold winner: ``final_params: null`` (the J1 run has one such cell)."""
    return {**row(passes=False, failed=["min_oos_trades"], **kw), "final_params": None}


@pytest.mark.parametrize("direction,label", [("Bearish", "blocked (P0B)"), ("Bullish", "fails")])
def test_a_cell_with_no_final_params_is_imported_as_two_nulls(env, direction, label):
    repo, commit, tmp = env
    rows = [row(), null_row(direction=direction, horizon="Annual")]
    out = import_run(repo, write_run(tmp, commit, rows))
    c = cells_of(out)[("pullback_ema", direction, "Annual")]
    assert "final_params" in c and c["final_params"] is None
    assert "final_params_hash" in c and c["final_params_hash"] is None
    assert (c["passes_bar"], c["verdict_label"], c["failed_criteria"]) == (False, label, ["min_oos_trades"])
    v = hv.cell_verdict("pullback_ema", direction, "Annual", root=repo / "backend", verdicts_path=out)
    assert v.state == (hv.BLOCKED_BEARISH if direction == "Bearish" else hv.UNVALIDATED)
    # the other cell of the same group is imported as before
    assert cells_of(out)[("pullback_ema", "Bullish", "Swing")]["final_params_hash"] == hv.final_params_hash({"x": 1})


def test_refuses_a_passing_cell_with_no_final_params(env):
    repo, commit, tmp = env
    rows = [{**row(), "final_params": None}]
    assert "cannot pass the bar" in attempt(repo, write_run(tmp, commit, rows))


@pytest.mark.parametrize("bad", [[], "none", 0, False])
def test_refuses_final_params_that_is_neither_a_dict_nor_null(env, bad):
    repo, commit, tmp = env
    rows = [{**null_row(), "final_params": bad}]
    assert "final_params" in attempt(repo, write_run(tmp, commit, rows))


# ── recorded binding (T2-A headers) ──────────────────────────────────────────

def recorded_run(tmp, commit, **overrides):
    paths = write_run(tmp, commit, header_extra={"signal_sources": {"m": "h"}, "gate_sources": {"g": "h"},
                                                 "SIGNAL_CACHE_VERSION": 3, **overrides}, pinned=None)
    summary = json.loads(paths["summary"].read_text())
    if "bars_manifest_sha256" not in overrides:
        summary["header"]["bars_manifest_sha256"] = hashlib.sha256(paths["manifest"].read_bytes()).hexdigest()
    paths["summary"].write_text(json.dumps(summary))
    return paths


def test_recorded_binding_needs_no_pinned_file(env):
    repo, commit, tmp = env
    out = import_run(repo, recorded_run(tmp, commit))
    assert cells_of(out)[("pullback_ema", "Bullish", "Swing")]["evidence"]["binding"] == "recorded"


def test_recorded_binding_refuses_mismatches(env):
    repo, commit, tmp = env
    paths = recorded_run(tmp, commit, signal_sources={"m": "other"})
    assert "signal_sources differ" in attempt(repo, paths)
    paths = recorded_run(tmp, commit, gate_sources={"g": "other"})
    assert "gate_sources differ" in attempt(repo, paths)
    assert "bars_manifest_sha256" in attempt(repo, recorded_run(tmp, commit, bars_manifest_sha256="0" * 64))
    paths = write_run(tmp, commit, header_extra={"signal_sources": {"m": "h"}})
    assert "only part" in attempt(repo, paths)


# ── merge, replace, rebind ───────────────────────────────────────────────────

def test_second_import_of_the_same_cell_is_refused_unless_replace(env):
    repo, commit, tmp = env
    out = import_run(repo, write_run(tmp, commit))
    assert "already imported" in attempt(repo, write_run(tmp, commit), out=out)
    mod = importer()
    more = [row(strategy="ma_crossover")]
    cells = mod.build_cells(write_run(tmp, commit, more)["summary"], tmp / "run/export-manifest.json",
                            pinned_commit_file=tmp / "run/PINNED_COMMIT.txt", repo=repo, report_path="r",
                            root=repo / "backend", main_ref="main")
    mod.write_cells(out, cells)                     # a different cell merges (the later multi cells)
    assert len(cells_of(out)) == 4
    mod.write_cells(out, cells, replace=True)
    assert len(cells_of(out)) == 4


def test_refuses_to_merge_into_an_invalid_existing_file(env):
    repo, commit, tmp = env
    out = repo / "backend/config/horizon_verdicts.yaml"
    out.write_text("cells: oops\n")
    assert "invalid" in attempt(repo, write_run(tmp, commit), out=out)


def test_rebind_is_refused_without_an_audit_ref(env):
    repo, commit, tmp = env
    out = import_run(repo, write_run(tmp, commit))
    before = out.read_bytes()
    mod = importer()
    assert mod.main(["--rebind", "--out", str(out)]) == 2
    with pytest.raises(mod.ImportRefused):
        mod.rebind(out, root=repo / "backend", audit_ref="  ")
    assert out.read_bytes() == before


def test_rebind_rerecords_members_from_the_live_tree_with_an_audit_ref(env):
    repo, commit, tmp = env
    out = import_run(repo, write_run(tmp, commit))
    util = repo / "backend/app/helpers/util.py"
    util.write_text(util.read_text() + "# documented no-behaviour change\n")
    root = repo / "backend"
    assert hv.cell_verdict("pullback_ema", "Bullish", "Swing", root=root, verdicts_path=out).reason == hv.STALE_EVIDENCE
    sha_before = hv.evidence_sha256(cells_of(out)[("pullback_ema", "Bullish", "Swing")])
    mod = importer()
    assert mod.rebind(out, root=root, audit_ref="audit s5 r1 diff abc", now="2026-12-02T00:00:00+00:00") == 3
    cell = cells_of(out)[("pullback_ema", "Bullish", "Swing")]
    assert cell["evidence"]["rebound"] == [{"audit_ref": "audit s5 r1 diff abc", "at": "2026-12-02T00:00:00+00:00"}]
    assert hv.cell_verdict("pullback_ema", "Bullish", "Swing", root=root, verdicts_path=out).reason == hv.PASSES_NOT_ADOPTED
    assert hv.evidence_sha256(cell) != sha_before          # an earlier adoption would need a fresh click


def test_cli_exit_codes(env):
    repo, commit, tmp = env
    paths = write_run(tmp, commit)
    root = repo / "backend"
    out = root / "config/horizon_verdicts.yaml"
    mod = importer()
    argv = ["--summary", str(paths["summary"]), "--manifest", str(paths["manifest"]), "--pinned-commit",
            str(paths["pinned"]), "--repo", str(repo), "--main-ref", "main", "--report-path", "r", "--root", str(root)]
    assert mod.main(["--root", str(root)]) == 2                      # missing inputs
    assert mod.main(argv + ["--pinned-commit", str(tmp / "nope.txt")]) == 2 and not out.exists()
    assert mod.main(argv) == 0 and len(cells_of(out)) == 3
    assert mod.main(argv) == 2                                      # repeat import without --replace
    assert mod.main(argv + ["--replace"]) == 0


def test_shipped_verdict_file_is_empty_and_no_script_writes_active():
    doc = yaml.safe_load((BACKEND / hv.VERDICTS_RELPATH).read_text())
    assert doc == {"schema_version": 1, "cells": []}
    import ast
    tree = ast.parse((BACKEND / "scripts/import_tuning_report.py").read_text())
    strings = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    code_strings = {v for v in strings if len(v) < 80}
    assert not any("strategy_params" in v or v == "active" for v in code_strings)
    assert not any(isinstance(n, (ast.Import, ast.ImportFrom)) and "strategy_param_store" in ast.dump(n)
                   for n in ast.walk(tree))
