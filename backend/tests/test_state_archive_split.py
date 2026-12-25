"""The state file is split into a small live file plus a read-only archive.

These tests pin what the split must never lose: drift detection on archived
entries, the audit rule and active target in the live file, the size limits,
and a merged view identical to the pre-split file.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("state_split_script", REPO / "scripts" / "state.py")
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

_asp = importlib.util.spec_from_file_location("state_archive_script", REPO / "scripts" / "state_archive.py")
_arch = importlib.util.module_from_spec(_asp)
_asp.loader.exec_module(_arch)

LIVE = REPO / "docs" / "superpowers" / "PROJECT_STATE.json"


def _phase(pid, *, status="shipped", clean=True, pattern="NEEDLE_PRESENT", path="src.txt"):
    return {"id": pid, "name": f"Phase {pid}", "status": status, "audit_rounds": 1,
            "audit_clean": clean, "verify": {"kind": "present", "path": path, "pattern": pattern}}


def _write_tree(tmp_path, live, archive=None, source="NEEDLE_PRESENT\n"):
    sp = tmp_path / "docs" / "superpowers"
    (sp / "archive").mkdir(parents=True)
    (tmp_path / "src.txt").write_text(source, encoding="utf-8")
    (sp / "PROJECT_STATE.json").write_text(json.dumps(live), encoding="utf-8")
    if archive is not None:
        (sp / "archive" / "h.json").write_text(json.dumps(archive), encoding="utf-8")
    return sp / "PROJECT_STATE.json"


def _base_live(**extra):
    live = {"updated": "t", "updated_by": "t", "main": "m", "working_branch": None,
            "active_phase": None, "phases": [_phase("LIVE1", status="built")],
            "already_shipped": [], "open_questions": [], "pending_kenneth": [],
            "authoritative_documents": [{"path": "a.md"}], "archive_files": ["archive/h.json"]}
    live.update(extra)
    return live


def _run(monkeypatch, capsys, state_path, *flags):
    monkeypatch.setattr(_mod, "STATE", state_path)
    monkeypatch.setattr(_mod, "ROOT", state_path.parents[2])
    monkeypatch.setattr(_mod, "audit_bookkeeping_drift", lambda s: None)
    monkeypatch.setattr(_mod.sys, "argv", ["state.py", *flags])
    code = _mod.main()
    return code, capsys.readouterr().out


def test_archived_phase_whose_symbol_vanished_is_still_drift(tmp_path, monkeypatch, capsys):
    path = _write_tree(tmp_path, _base_live(), {"phases": [_phase("OLD1")]})
    assert _run(monkeypatch, capsys, path, "--quiet")[0] == 0
    (tmp_path / "src.txt").write_text("the symbol was deleted\n", encoding="utf-8")
    code, out = _run(monkeypatch, capsys, path, "--quiet")
    assert code == 1 and "OLD1" in out and "NOT BUILT" in out


def test_archived_already_shipped_probe_is_still_checked(tmp_path, monkeypatch, capsys):
    item = {"name": "OLD-SHIPPED", "audit_clean": True, "audit_rounds": 1,
            "verify": {"kind": "present", "path": "src.txt", "pattern": "GONE"}}
    path = _write_tree(tmp_path, _base_live(), {"already_shipped": [item]})
    code, out = _run(monkeypatch, capsys, path, "--quiet")
    assert code == 1 and "OLD-SHIPPED" in out


def test_drift_exit_code_is_the_same_in_every_mode(tmp_path, monkeypatch, capsys):
    path = _write_tree(tmp_path, _base_live(), {"phases": [_phase("OLD1", pattern="GONE")]})
    for flags in ((), ("--quiet",), ("--brief",), ("--all",)):
        assert _run(monkeypatch, capsys, path, *flags)[0] == 1, flags


def test_missing_archive_file_is_an_error_not_a_clean_bill(tmp_path, monkeypatch, capsys):
    path = _write_tree(tmp_path, _base_live(), None)
    monkeypatch.setattr(_mod, "STATE", path)
    with pytest.raises(SystemExit) as exc:
        _mod.load_state()
    assert exc.value.code == 1


def test_brief_stays_under_2kb_even_with_a_lot_of_drift(tmp_path, monkeypatch, capsys):
    many = [_phase(f"OLD{i}", pattern="GONE") for i in range(60)]
    path = _write_tree(tmp_path, _base_live(), {"phases": many})
    code, out = _run(monkeypatch, capsys, path, "--brief")
    assert code == 1 and len(out.encode("utf-8")) < 2000 and "more" in out


def test_archive_text_counts_for_probes_on_the_state_file_itself(tmp_path, monkeypatch, capsys):
    ledger = _phase("LEDGER", path="docs/superpowers/PROJECT_STATE.json", pattern="ONLY_IN_ARCHIVE_TEXT")
    path = _write_tree(tmp_path, _base_live(phases=[ledger]), {"decisions": [{"id": "D", "q": "ONLY_IN_ARCHIVE_TEXT"}]})
    assert _run(monkeypatch, capsys, path, "--quiet")[0] == 0


def test_split_moves_history_but_never_an_entry(tmp_path):
    original = _base_live(
        active_phase="ACTIVE", archive_files=[],
        phases=[_phase("ACTIVE"), _phase("OLD1"), _phase("LIVE1", status="built", clean=True)],
        already_shipped=[{"name": "DONE", "audit_clean": True, "audit_rounds": 1}],
        decisions=[{"id": "D1", "q": "q", "a": "a"}], open_questions=["oq"], pending_kenneth=["pk"],
        main="short || long history", closed_questions={"items": ["c1"]}, some_round_dump="text",
    )
    original["phases"][2]["audit_history"] = [{"round": 1}]
    original["phases"][2]["note"] = "long note"
    new_live, moved = _arch.split(original, "archive/h.json")
    assert [p["id"] for p in new_live["phases"]] == ["ACTIVE", "OLD1", "LIVE1"]
    assert new_live["already_shipped"] == original["already_shipped"]
    assert "phases" not in moved and "already_shipped" not in moved
    assert "audit_history" not in new_live["phases"][2]
    path = _write_tree(tmp_path, new_live, moved)
    merged = _mod.load_state(path)
    merged.pop("_archived")
    for key in ("archive_files", "main"):
        merged.pop(key); original.pop(key)
    assert merged == original


@pytest.mark.parametrize("folder", ["phases", "shipped", None])
def test_with_record_files_it_says_how_to_finish_an_entry(tmp_path, monkeypatch, capsys, folder):
    path = _write_tree(tmp_path, _base_live(archive_files=[], decisions=[{"id": "D"}]))
    if folder:
        (path.parent / folder).mkdir()
        (path.parent / folder / "R.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(_arch, "LIVE", path)
    monkeypatch.setattr(_arch, "ARCHIVE_DIR", path.parent / "archive")
    monkeypatch.setattr(_arch.sys, "argv", ["state_archive.py", "h2.json"])
    assert _arch.main() == 0
    assert ('"archived": true' in capsys.readouterr().out) is (folder is not None)


# --- stage records of clean live entries (STATE-ARCHIVE-STAGE-DETAILS) -------

MOVED_PROSE = {"summary": "s", "code_stage": {"rounds": 1, "clean": True, "reviewer": "r"},
               "code_stages": [{"rounds": 1, "closed_by": "clean"}]}
KEPT_STAGE = {"plan_stage": {"rounds": 1, "closed_by": "clean"},
              "plan_stages": [{"rounds": 1, "closed_by": "clean"}]}


def _with_stage_fields(entry):
    entry = dict(entry)
    entry.update(json.loads(json.dumps({**MOVED_PROSE, **KEPT_STAGE})))
    return entry


def test_split_moves_prose_stage_records_of_clean_entries_only():
    shipped_item = _with_stage_fields({"name": "ITEM", "audit_clean": True, "audit_rounds": 1})
    live = _base_live(
        active_phase="ACTIVE", archive_files=[],
        phases=[_with_stage_fields(_phase("ACTIVE", status="built")),
                _with_stage_fields(_phase("CLEAN", status="built")),
                _with_stage_fields(_phase("DIRTY", status="built", clean=False))],
        already_shipped=[shipped_item],
    )
    new_live, moved = _arch.split(live, "archive/h.json")
    by_id = {p["id"]: p for p in new_live["phases"]}
    for field in MOVED_PROSE:
        assert field not in by_id["CLEAN"], field
        assert moved["entry_details"]["phases"]["CLEAN"][field] == MOVED_PROSE[field]
        assert by_id["DIRTY"][field] == MOVED_PROSE[field]
        assert by_id["ACTIVE"][field] == MOVED_PROSE[field]  # the active target keeps them live
    (item,) = new_live["already_shipped"]  # the entry itself stays
    assert "code_stage" not in item
    assert moved["entry_details"]["already_shipped"]["ITEM"]["code_stage"] == MOVED_PROSE["code_stage"]
    for field in KEPT_STAGE:  # the hard cap reads these: never moved
        assert by_id["CLEAN"][field] == KEPT_STAGE[field], field
        assert field not in moved["entry_details"]["phases"].get("CLEAN", {})


def test_split_keeps_prose_stage_records_of_active_or_unclean_already_shipped_entries():
    live = _base_live(active_phase="X", archive_files=[], phases=[],
                      already_shipped=[_with_stage_fields({"name": "ITEM", "audit_clean": True, "audit_rounds": 1,
                                                           "status": "shipped"})])
    live["already_shipped"][0]["name"] = "X"  # the active target
    new_live, moved = _arch.split(live, "archive/h.json")
    assert new_live["already_shipped"][0]["summary"] == "s"  # active: kept
    live2 = _base_live(active_phase="X", archive_files=[], phases=[_with_stage_fields(_phase("CLEAN", status="built"))],
                       already_shipped=[_with_stage_fields({"name": "ITEM", "audit_clean": False, "audit_rounds": 1})])
    new2, moved2 = _arch.split(live2, "archive/h.json")
    assert new2["already_shipped"][0]["code_stage"] == MOVED_PROSE["code_stage"]  # not clean: kept
    assert "ITEM" not in moved2.get("entry_details", {}).get("already_shipped", {})


def test_split_with_stage_records_then_load_gives_back_the_original(tmp_path):
    original = _base_live(active_phase="ACTIVE", archive_files=[], decisions=[],
                          phases=[_phase("ACTIVE"), _with_stage_fields(_phase("LIVE1", status="built"))])
    new_live, moved = _arch.split(original, "archive/h.json")
    assert "code_stage" not in new_live["phases"][1] and "plan_stage" in new_live["phases"][1]
    path = _write_tree(tmp_path, new_live, moved)
    merged = _mod.load_state(path)
    merged.pop("_archived")
    merged.pop("archive_files"); original.pop("archive_files")
    assert merged == original


def _two_archives(tmp_path, first, second, live_entry):
    live = _base_live(phases=[live_entry], archive_files=["archive/a.json", "archive/b.json"])
    sp = tmp_path / "docs" / "superpowers"
    (sp / "archive").mkdir(parents=True)
    (tmp_path / "src.txt").write_text("NEEDLE_PRESENT\n", encoding="utf-8")
    (sp / "PROJECT_STATE.json").write_text(json.dumps(live), encoding="utf-8")
    (sp / "archive" / "a.json").write_text(json.dumps({"entry_details": {"phases": {"P": first}}}), encoding="utf-8")
    (sp / "archive" / "b.json").write_text(json.dumps({"entry_details": {"phases": {"P": second}}}), encoding="utf-8")
    return _mod.load_state(sp / "PROJECT_STATE.json")


def test_two_archives_with_different_fields_for_one_entry_both_come_back(tmp_path):
    merged = _two_archives(tmp_path, {"note": "old note"}, {"code_stage": {"rounds": 1}}, _phase("P", status="built"))
    entry = merged["phases"][0]
    assert entry["note"] == "old note" and entry["code_stage"] == {"rounds": 1}


def test_two_archives_with_the_same_field_the_later_one_wins(tmp_path):
    merged = _two_archives(tmp_path, {"audit_history": [{"round": 1}]},
                           {"audit_history": [{"round": 1}, {"round": 2}]}, _phase("P", status="built"))
    assert merged["phases"][0]["audit_history"] == [{"round": 1}, {"round": 2}]


def test_reactivated_entry_reads_its_live_values(tmp_path):
    entry = _phase("P", status="built")
    entry["code_stage"] = {"rounds": 2, "reviewer": "new"}
    entry["plan_stage"] = {"rounds": 1, "closed_by": "clean"}
    merged = _two_archives(tmp_path, {"code_stage": {"rounds": 1, "reviewer": "old"}}, {"summary": "s"}, entry)
    got = merged["phases"][0]
    assert got["code_stage"] == {"rounds": 2, "reviewer": "new"}  # a live value wins
    assert got["plan_stage"] == {"rounds": 1, "closed_by": "clean"} and got["summary"] == "s"


# --- the real files ---------------------------------------------------------

def test_real_live_file_is_small_and_keeps_what_the_gate_needs():
    live = json.loads(LIVE.read_text(encoding="utf-8"))
    assert LIVE.stat().st_size < 100_000
    assert live["audit_rule"].startswith("NOTHING counts as done")
    assert live["archive_files"]
    merged = _mod.load_state()
    # the entry may be inline or a record file, so look in the merged state
    active = [e.get(ident) for pool, ident in (("phases", "id"), ("already_shipped", "name"))
              for e in merged[pool] if e.get(ident) not in merged["_archived"][pool]]
    assert merged["active_phase"] in active


def test_real_archive_is_read_only_history_and_probes_cover_it():
    merged = _mod.load_state()
    archived = merged["_archived"]
    assert len(archived["phases"]) > 200
    assert archived["phases"] <= {p["id"] for p in merged["phases"]}
    assert all("verify" in p for p in merged["phases"])
    # per-round audit records of entries that stayed live are put back on them
    live_ids = {p["id"] for p in merged["phases"]} - archived["phases"]
    assert any(p.get("audit_history") for p in merged["phases"] if p["id"] in live_ids)


def test_real_brief_is_under_2kb(monkeypatch, capsys):
    monkeypatch.setattr(_mod.sys, "argv", ["state.py", "--brief"])
    _mod.main()
    assert len(capsys.readouterr().out.encode("utf-8")) < 2000


def test_mutating_an_archived_probe_in_a_copy_of_the_real_files_is_drift(tmp_path, monkeypatch, capsys):
    sp = tmp_path / "docs" / "superpowers"
    shutil.copytree(LIVE.parent / "archive", sp / "archive")
    shutil.copy(LIVE, sp / "PROJECT_STATE.json")
    for folder in ("phases", "shipped"):
        if (LIVE.parent / folder).is_dir():
            shutil.copytree(LIVE.parent / folder, sp / folder)
    arch_file = sp / "archive" / "PROJECT_STATE-history-2026-12.json"
    arch = json.loads(arch_file.read_text(encoding="utf-8"))
    victim = next(p for p in arch["phases"] if p["verify"]["path"] != "docs/superpowers/PROJECT_STATE.json"
                  and p["verify"]["kind"] == "present")
    victim["verify"]["pattern"] = "THIS_SYMBOL_DOES_NOT_EXIST_ANYWHERE_9f3a"
    arch_file.write_text(json.dumps(arch), encoding="utf-8")
    monkeypatch.setattr(_mod, "STATE", sp / "PROJECT_STATE.json")
    monkeypatch.setattr(_mod, "audit_bookkeeping_drift", lambda s: None)
    monkeypatch.setattr(_mod.sys, "argv", ["state.py", "--quiet"])
    assert _mod.main() == 1
    assert victim["id"] in capsys.readouterr().out
