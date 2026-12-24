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


def add_member_after_the_pinned_commit(repo):
    """The live lock lists a member whose file the pinned commit never had (as app/data/index_lists.py)."""
    (repo / "backend/app/helpers/new_member.py").write_text("Z = 1\n")
    core = repo / "backend/app/services/horizon_tuning/core.py"
    core.write_text(core.read_text() + "from app.helpers import new_member\n")
    from tests.verdict_fixtures import write_lock
    write_lock(repo / "backend")


def test_a_member_whose_file_is_absent_at_the_pinned_commit_is_recorded_absent_and_reads_stale(env):
    repo, commit, tmp = env
    add_member_after_the_pinned_commit(repo)
    out = import_run(repo, write_run(tmp, commit))
    cell = cells_of(out)[("pullback_ema", "Bullish", "Swing")]
    assert cell["evidence"]["members"]["file:app/helpers/new_member.py"] == importer().ABSENT
    others = {m: h for m, h in cell["evidence"]["members"].items() if h == importer().ABSENT}
    assert list(others) == ["file:app/helpers/new_member.py"]
    root = repo / "backend"
    assert hv.cell_verdict("pullback_ema", "Bullish", "Swing", root=root, verdicts_path=out).reason == hv.STALE_EVIDENCE
    assert "file:app/helpers/new_member.py" in hv.stale_members(cell, root)


def test_a_member_whose_file_exists_but_cannot_be_hashed_still_refuses(env):
    repo, commit, tmp = env
    lock_path = repo / "backend/config/verdict_files.lock.json"
    lock = json.loads(lock_path.read_text())
    lock["symbols"].setdefault("app/routers/big.py", []).append("_not_defined_anywhere")
    lock_path.write_text(json.dumps(lock, indent=1, sort_keys=True))
    assert "cannot hash verdict member sym:app/routers/big.py::_not_defined_anywhere" in attempt(repo, write_run(tmp, commit))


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


# ── the scoped rebind (#736 S1) ──────────────────────────────────────────────

REPORT = "docs/run/tuning_summary.json"


def commit_all(repo, msg):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg)
    return git(repo, "rev-parse", "HEAD")


def put_report(repo, paths):
    """The published summary, committed at the repo path the cells record."""
    dest = repo / REPORT
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(paths["summary"].read_bytes())


def audit_entry(repo, start, end, *, audit_id="a1", reports=None, member_ids=None, **over):
    lock = json.loads(git(repo, "show", f"{end}:backend/config/verdict_files.lock.json"))
    if reports is None:
        reports = [{"path": REPORT, "sha256": hashlib.sha256((repo / REPORT).read_bytes()).hexdigest()}]
    entry = {"id": audit_id, "start_commit": start, "end_commit": end, "audit_ref": "plan audit r4 clean",
             "plan": "docs/plan.md", "member_ids": hv.member_ids(lock) if member_ids is None else member_ids,
             "reports": reports}
    entry.update(over)
    return entry


def write_audits(repo, entries):
    path = repo / "backend/config/rebind_audits.yaml"
    path.write_text(yaml.safe_dump({"schema_version": 1, "audits": entries}, sort_keys=False))
    return path


@pytest.fixture()
def audited(env):
    """Run imported at the pinned commit; a no-behaviour edit committed as the audited end commit; the
    audit record committed after it (it cannot name the commit that adds it)."""
    repo, start, tmp = env
    paths = write_run(tmp, start)
    put_report(repo, paths)
    out = import_run(repo, paths)
    util = repo / "backend/app/helpers/util.py"
    util.write_text(util.read_text() + "# documented no-behaviour change\n")
    end = commit_all(repo, "audited end commit")
    write_audits(repo, [audit_entry(repo, start, end)])
    commit_all(repo, "audit record")
    return repo, start, end, tmp, out


def rebind(repo, out, audit_id="a1"):
    return importer().rebind(out, audit_id=audit_id, root=repo / "backend", repo=repo,
                             now="2026-12-24T00:00:00+00:00")


def refused_rebind(repo, out, audit_id="a1"):
    mod = importer()
    before = out.read_bytes()
    with pytest.raises(mod.ImportRefused) as exc:
        mod.rebind(out, audit_id=audit_id, root=repo / "backend", repo=repo)
    assert out.read_bytes() == before, "a refused rebind must write nothing"
    return str(exc.value)


def test_rebind_restamps_the_audited_cells_and_records_the_audit(audited):
    repo, start, end, tmp, out = audited
    root = repo / "backend"
    assert hv.cell_verdict("pullback_ema", "Bullish", "Swing", root=root, verdicts_path=out).reason == hv.STALE_EVIDENCE
    sha_before = hv.evidence_sha256(cells_of(out)[("pullback_ema", "Bullish", "Swing")])
    n, left = rebind(repo, out)
    assert (n, left) == (3, [])
    cell = cells_of(out)[("pullback_ema", "Bullish", "Swing")]
    assert cell["evidence"]["rebound"] == [{"audit": "a1", "start_commit": start, "end_commit": end,
                                            "audit_ref": "plan audit r4 clean", "at": "2026-12-24T00:00:00+00:00"}]
    assert hv.cell_verdict("pullback_ema", "Bullish", "Swing", root=root, verdicts_path=out).reason == hv.PASSES_NOT_ADOPTED
    assert hv.evidence_sha256(cell) != sha_before          # an earlier adoption would need a fresh click


def test_rebind_leaves_a_cell_pinned_at_another_commit_byte_identical(audited):
    repo, start, end, tmp, out = audited
    doc = yaml.safe_load(out.read_text())
    doc["cells"][0]["evidence"]["code_commit"] = end              # a run pinned elsewhere
    out.write_text(importer().GENERATED_NOTE + yaml.safe_dump(doc, sort_keys=False))
    commit_all(repo, "another run's cell")
    other = copy.deepcopy(doc["cells"][0])
    n, left = rebind(repo, out)
    assert n == 2 and left == [(other["strategy"], other["direction"], other["horizon"])]
    after = yaml.safe_load(out.read_text())["cells"][0]
    assert after == other
    key = (other["strategy"], other["direction"], other["horizon"])
    assert hv.stale_members(cells_of(out)[key], repo / "backend")


def test_rebind_leaves_a_cell_from_an_unlisted_report_byte_identical(audited):
    repo, start, end, tmp, out = audited
    doc = yaml.safe_load(out.read_text())
    doc["cells"][1]["evidence"]["report_sha256"] = "0" * 64       # same commit, a run the audit never saw
    out.write_text(importer().GENERATED_NOTE + yaml.safe_dump(doc, sort_keys=False))
    commit_all(repo, "unlisted report cell")
    other = copy.deepcopy(doc["cells"][1])
    n, left = rebind(repo, out)
    assert n == 2 and left == [(other["strategy"], other["direction"], other["horizon"])]
    assert yaml.safe_load(out.read_text())["cells"][1] == other


def test_rebind_refuses_when_no_cell_matches(audited):
    repo, start, end, tmp, out = audited
    write_audits(repo, [audit_entry(repo, end, end)])             # start names a commit no cell carries
    commit_all(repo, "entry with the wrong start")
    assert "0 cells matched" in refused_rebind(repo, out)


def test_rebind_refuses_an_unknown_audit_id(audited):
    repo, start, end, tmp, out = audited
    assert "no audit entry" in refused_rebind(repo, out, audit_id="nope")


def test_rebind_refuses_a_dirty_tree(audited):
    repo, start, end, tmp, out = audited
    (repo / "notes.txt").write_text("uncommitted\n")
    assert "not clean" in refused_rebind(repo, out)


def test_rebind_refuses_a_live_member_that_differs_from_the_end_commit(audited):
    repo, start, end, tmp, out = audited
    util = repo / "backend/app/helpers/util.py"
    util.write_text(util.read_text() + "# a later change nobody audited\n")
    commit_all(repo, "after the audited range")
    assert "differs from the audited end commit" in refused_rebind(repo, out)


def test_rebind_refuses_a_live_lock_whose_member_set_changed(audited):
    repo, start, end, tmp, out = audited
    lock_path = repo / "backend/config/verdict_files.lock.json"
    lock = json.loads(lock_path.read_text())
    lock["data_files"] = sorted([*lock["data_files"], "config/strategy_params.yaml"])   # exists, unchanged since end
    lock_path.write_text(json.dumps(lock, indent=1, sort_keys=True))
    commit_all(repo, "lock lists one more member")
    assert "member set" in refused_rebind(repo, out)


@pytest.mark.parametrize("field", ["member_ids", "reports"])
def test_rebind_refuses_an_entry_that_does_not_match_git(audited, field):
    repo, start, end, tmp, out = audited
    bad = {"member_ids": ["file:app/helpers/util.py"],
           "reports": [{"path": REPORT, "sha256": "1" * 64}]}[field]
    write_audits(repo, [audit_entry(repo, start, end, **{field: bad})])
    commit_all(repo, "mistyped entry")
    assert field in refused_rebind(repo, out)


def test_rebind_refuses_an_entry_that_lists_only_some_of_the_runs_reports(audited):
    repo, start, end, tmp, out = audited
    second = repo / "docs/run2/tuning_summary.json"
    second.parent.mkdir(parents=True)
    second.write_text("{}")
    sub = repo / "docs/run/b/tuning_summary.json"         # a second report of the same run
    sub.parent.mkdir(parents=True)
    sub.write_text("{}")
    end2 = commit_all(repo, "the run publishes a second report")
    entry = audit_entry(repo, start, end2)
    entry["reports"] = [{"path": "docs/run/b/tuning_summary.json",
                         "sha256": hashlib.sha256(b"{}").hexdigest()}]
    write_audits(repo, [entry])
    commit_all(repo, "entry lists one of two reports")
    assert "do not list every tuning_summary.json" in refused_rebind(repo, out)


@pytest.mark.parametrize("mutate,needle", [
    (lambda e: e.update(extra=1), "unknown key"),
    (lambda e: e.pop("plan"), "missing key"),
    (lambda e: e.update(start_commit=e["start_commit"][:8]), "full 40-character sha"),
    (lambda e: e.update(reports=[]), "reports"),
])
def test_rebind_refuses_a_malformed_audit_record(audited, mutate, needle):
    repo, start, end, tmp, out = audited
    entry = audit_entry(repo, start, end)
    mutate(entry)
    write_audits(repo, [entry])
    commit_all(repo, "malformed entry")
    assert needle in refused_rebind(repo, out)


def test_rebind_refuses_a_duplicate_audit_id(audited):
    repo, start, end, tmp, out = audited
    write_audits(repo, [audit_entry(repo, start, end), audit_entry(repo, start, end)])
    commit_all(repo, "duplicate id")
    assert "duplicate audit id" in refused_rebind(repo, out)


def test_rebind_cli_needs_an_audit_id_and_drops_the_free_text_form(audited):
    repo, start, end, tmp, out = audited
    mod = importer()
    before = out.read_bytes()
    assert mod.main(["--rebind", "--out", str(out), "--root", str(repo / "backend"), "--repo", str(repo)]) == 2
    with pytest.raises(SystemExit):
        mod.main(["--rebind", "--audit-ref", "audit s5 r1 diff abc", "--out", str(out)])
    assert out.read_bytes() == before
    assert mod.main(["--rebind", "--audit", "a1", "--out", str(out), "--root", str(repo / "backend"),
                     "--repo", str(repo)]) == 0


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


def test_shipped_verdict_file_holds_no_adoption_and_no_script_writes_active():
    # The verdict file records evidence only; adopting a cell is Adopt's job in strategy_params.yaml.
    doc = yaml.safe_load((BACKEND / hv.VERDICTS_RELPATH).read_text())
    assert set(doc) == {"schema_version", "cells"} and doc["schema_version"] == 1
    assert len(hv.parse_verdict_doc(doc)) == len(doc["cells"])
    assert not any({"active", "adopted"} & set(cell) for cell in doc["cells"])
    import ast
    tree = ast.parse((BACKEND / "scripts/import_tuning_report.py").read_text())
    strings = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    code_strings = {v for v in strings if len(v) < 80}
    assert not any("strategy_params" in v or v == "active" for v in code_strings)
    assert not any(isinstance(n, (ast.Import, ast.ImportFrom)) and "strategy_param_store" in ast.dump(n)
                   for n in ast.walk(tree))
