"""One record file per `phases[]` / `already_shipped[]` entry (#1112).

The records live in `phases/` and `shipped/` next to the state file. These pin
that `load_state` assembles the same merged state from them, that a record the
loader cannot trust is STATE DRIFT rather than silently skipped, and that probes
on the state file itself still see the records' text.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("state_records_script", REPO / "scripts" / "state.py")
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)


def _phase(pid, *, pattern="NEEDLE_PRESENT", path="src.txt", **extra):
    return {"id": pid, "name": f"Phase {pid}", "status": "built", "audit_rounds": 1,
            "audit_clean": True, "verify": {"kind": "present", "path": path, "pattern": pattern},
            **extra}


def _item(name, *, pattern="NEEDLE_PRESENT", **extra):
    return {"name": name, "audit_rounds": 1, "audit_clean": True,
            "verify": {"kind": "present", "path": "src.txt", "pattern": pattern}, **extra}


def _tree(tmp_path, *, phases=(), shipped=(), archive=None, records=()):
    """A state tree. `records` is (relative path, entry dict or raw text)."""
    sp = tmp_path / "docs" / "superpowers"
    sp.mkdir(parents=True)
    (tmp_path / "src.txt").write_text("NEEDLE_PRESENT\n", encoding="utf-8")
    live = {"updated": "t", "updated_by": "t", "main": "m", "working_branch": None,
            "active_phase": None, "phases": list(phases), "already_shipped": list(shipped),
            "open_questions": [], "pending_kenneth": [], "authoritative_documents": []}
    if archive is not None:
        live["archive_files"] = ["archive/h.json"]
        (sp / "archive").mkdir()
        (sp / "archive" / "h.json").write_text(json.dumps(archive), encoding="utf-8")
    (sp / "PROJECT_STATE.json").write_text(json.dumps(live), encoding="utf-8")
    for rel, content in records:
        f = sp / rel
        f.parent.mkdir(exist_ok=True)
        f.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
    return sp / "PROJECT_STATE.json"


def _run(monkeypatch, capsys, state_path, *flags):
    monkeypatch.setattr(_mod, "STATE", state_path)
    monkeypatch.setattr(_mod, "ROOT", state_path.parents[2])
    monkeypatch.setattr(_mod, "audit_bookkeeping_drift", lambda s: None)
    monkeypatch.setattr(_mod.sys, "argv", ["state.py", *flags])
    try:
        code = _mod.main()
    except SystemExit as exc:
        code = exc.code
    return code, capsys.readouterr().out


# --- order and shape -------------------------------------------------------

def test_records_follow_inline_entries_in_seq_then_key_order(tmp_path):
    path = _tree(
        tmp_path, phases=[_phase("INLINE")], shipped=[_item("Inline item")],
        archive={"phases": [_phase("ARCH")]},
        records=[
            ("phases/A.json", _phase("A", seq=3)),
            ("phases/C.json", _phase("C", seq=1)),
            ("phases/B.json", _phase("B", seq=1)),
            ("shipped/Second.json", _item("Second", seq=2)),
            ("shipped/First-fix-89.json", _item("First: fix (#89)", seq=1)),
        ],
    )
    state = _mod.load_state(path)
    assert [p["id"] for p in state["phases"]] == ["ARCH", "INLINE", "B", "C", "A"]
    assert [i["name"] for i in state["already_shipped"]] == ["Inline item", "First: fix (#89)", "Second"]
    assert state["phases"][2] == _phase("B", seq=1)


def test_shipped_file_name_is_the_name_cut_to_100_characters(tmp_path):
    name = "(" + "x" * 120 + ")"
    path = _tree(tmp_path, records=[("shipped/" + "x" * 100 + ".json", _item(name, seq=1))])
    assert [i["name"] for i in _mod.load_state(path)["already_shipped"]] == [name]


def test_missing_or_empty_record_folders_change_nothing(tmp_path):
    path = _tree(tmp_path, phases=[_phase("INLINE")])
    before = _mod.load_state(path)
    (path.parent / "phases").mkdir()
    (path.parent / "shipped").mkdir()
    assert _mod.load_state(path) == before
    assert before["phases"] == [_phase("INLINE")] and before["already_shipped"] == []


# --- probes ----------------------------------------------------------------

@pytest.mark.parametrize("rel, entry, label", [
    ("phases/P.json", _phase("P", pattern="GONE", seq=1), "Phase P"),
    ("shipped/ITEM.json", _item("ITEM", pattern="GONE", seq=1), "ITEM"),
])
def test_a_record_whose_symbol_vanished_is_drift(tmp_path, monkeypatch, capsys, rel, entry, label):
    path = _tree(tmp_path, records=[(rel, entry)])
    code, out = _run(monkeypatch, capsys, path, "--quiet")
    assert code == 1 and label in out and "NOT BUILT" in out


@pytest.mark.parametrize("rel, entry", [
    ("phases/HIDDEN.json", _phase("HIDDEN", seq=1, archived=True)),
    ("shipped/HIDDEN.json", _item("HIDDEN", seq=1, archived=True)),
])
def test_archived_record_hides_the_row_and_keeps_the_probe(tmp_path, monkeypatch, capsys, rel, entry):
    path = _tree(tmp_path, records=[(rel, entry)])
    code, out = _run(monkeypatch, capsys, path)
    assert code == 0 and "HIDDEN" not in out
    code, out = _run(monkeypatch, capsys, path, "--all")
    assert code == 0 and "HIDDEN" in out
    (tmp_path / "src.txt").write_text("the symbol was deleted\n", encoding="utf-8")
    code, out = _run(monkeypatch, capsys, path, "--quiet")
    assert code == 1 and "HIDDEN" in out


@pytest.mark.parametrize("rel, entry", [
    ("phases/R.json", _phase("R", seq=1, note="ONLY_IN_A_RECORD")),
    ("shipped/R.json", _item("R", seq=1, note="ONLY_IN_A_RECORD")),
])
def test_a_probe_on_the_state_file_sees_record_text(tmp_path, monkeypatch, capsys, rel, entry):
    # `[D]`: the pattern must not match its own spelling inside the state file.
    ledger = _phase("LEDGER", path="docs/superpowers/PROJECT_STATE.json", pattern="ONLY_IN_A_RECOR[D]")
    path = _tree(tmp_path, phases=[ledger], records=[(rel, entry)])
    assert _run(monkeypatch, capsys, path, "--quiet")[0] == 0


# --- records that cannot be trusted ----------------------------------------

@pytest.mark.parametrize("rel, content", [
    ("phases/BAD.json", "{not json"),
    ("shipped/BAD.json", "{} {}"),
    ("phases/BAD.json", [_phase("BAD", seq=1)]),
    ("phases/BAD.json", {"name": "no id", "seq": 1}),
    ("shipped/BAD.json", {"id": "BAD", "seq": 1}),
    ("phases/BAD.json", _phase("OTHER", seq=1)),
    ("phases/bad.json", _phase("BAD", seq=1)),
    ("shipped/Two words.json", _item("Two words", seq=1)),
    ("phases/BAD.json", _phase("BAD")),
    ("phases/BAD.json", _phase("BAD", seq="1")),
])
def test_an_untrustworthy_record_is_state_drift(tmp_path, monkeypatch, capsys, rel, content):
    path = _tree(tmp_path, records=[(rel, content)])
    code, out = _run(monkeypatch, capsys, path, "--quiet")
    assert code == 1 and "STATE DRIFT" in out and rel in out


@pytest.mark.parametrize("kwargs", [
    {"phases": [_phase("DUP")], "records": [("phases/DUP.json", _phase("DUP", seq=1))]},
    {"shipped": [_item("DUP")], "records": [("shipped/DUP.json", _item("DUP", seq=1))]},
    {"archive": {"phases": [_phase("DUP")]}, "records": [("phases/DUP.json", _phase("DUP", seq=1))]},
    {"archive": {"already_shipped": [_item("DUP")]}, "records": [("shipped/DUP.json", _item("DUP", seq=1))]},
    {"archive": {"phases": [_phase("DUP")]}, "phases": [_phase("DUP")]},
], ids=["inline+record", "inline+record-shipped", "archive+record", "archive+record-shipped", "archive+inline"])
def test_the_same_key_twice_across_any_source_is_state_drift(tmp_path, monkeypatch, capsys, kwargs):
    path = _tree(tmp_path, **kwargs)
    code, out = _run(monkeypatch, capsys, path, "--quiet")
    assert code == 1 and "STATE DRIFT" in out and "DUP" in out


@pytest.mark.parametrize("folder", ["phases", "shipped"])
@pytest.mark.parametrize("name, is_dir", [
    ("X.JSON", False), ("X.jsn", False), ("sub", True), ("X.json", True),
])
def test_anything_but_a_json_file_in_a_record_folder_is_state_drift(
        tmp_path, monkeypatch, capsys, folder, name, is_dir):
    path = _tree(tmp_path)
    stray = path.parent / folder / name
    if is_dir:
        stray.mkdir(parents=True)
    else:
        stray.parent.mkdir()
        entry = _phase("X", seq=1) if folder == "phases" else _item("X", seq=1)
        stray.write_text(json.dumps(entry), encoding="utf-8")
    code, out = _run(monkeypatch, capsys, path, "--quiet")
    assert code == 1 and "STATE DRIFT" in out and f"{folder}/{name}" in out


@pytest.mark.parametrize("folder", ["phases", "shipped"])
def test_dot_names_in_a_record_folder_are_ignored(tmp_path, monkeypatch, capsys, folder):
    path = _tree(tmp_path, records=[(f"{folder}/.gitkeep", ""), (f"{folder}/.X.json", "{not json")])
    assert _run(monkeypatch, capsys, path, "--quiet")[0] == 0


@pytest.mark.parametrize("kwargs", [
    {"shipped": [_item("Two words")], "records": [("shipped/Two-words.json", _item("Two: words", seq=1))]},
    {"archive": {"already_shipped": [_item("Two words")]},
     "records": [("shipped/two-words.json", _item("two words", seq=1))]},
], ids=["inline+record", "archive+record-letter-case"])
def test_two_shipped_names_with_one_slug_are_state_drift(tmp_path, monkeypatch, capsys, kwargs):
    path = _tree(tmp_path, **kwargs)
    code, out = _run(monkeypatch, capsys, path, "--quiet")
    assert code == 1 and "STATE DRIFT" in out and "slug" in out
