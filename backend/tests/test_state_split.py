"""`scripts/state_split.py` moves inline ledger entries into record files (#1114).

Every test drives the real scripts, copied into a throwaway tree, the way an
agent runs them. The merge tests run the procedures written in
`docs/superpowers/STATE_TRACKING.md` ("Merging when the ledger moved") step by
step on real temporary git repositories.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SP = "docs/superpowers"
STATE_REL = f"{SP}/PROJECT_STATE.json"


def _module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_state = _module("state_for_split_tests", REPO / "scripts" / "state.py")


def _phase(pid, **extra):
    return {"id": pid, "name": f"Phase {pid}", "status": "built", "audit_rounds": 1,
            "audit_clean": True, "verify": {"kind": "present", "path": "src.txt", "pattern": "NEEDLE"},
            **extra}


def _item(name, **extra):
    return {"name": name, "audit_rounds": 1, "audit_clean": True, **extra}


def _dump(obj) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


def _write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_dump(obj), encoding="utf-8", newline="\n")


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _ledger(*, phases=(), shipped=(), **extra):
    live = {"updated": "t", "updated_by": "t", "main": "m", "working_branch": None,
            "active_phase": None, "phases": list(phases), "already_shipped": list(shipped),
            "decisions": [], "open_questions": [], "pending_kenneth": [],
            "authoritative_documents": []}
    live.update(extra)
    return live


def _tree(root: Path, live: dict, *, records=(), archive=None) -> Path:
    (root / "scripts").mkdir(parents=True, exist_ok=True)
    for script in ("state.py", "state_split.py"):
        shutil.copy(REPO / "scripts" / script, root / "scripts" / script)
    (root / "src.txt").write_text("NEEDLE\n", encoding="utf-8")
    if archive is not None:
        live = dict(live, archive_files=["archive/h.json"])
        _write(root / SP / "archive" / "h.json", archive)
    _write(root / STATE_REL, live)
    for rel, entry in records:
        _write(root / SP / rel, entry)
    return root


def _py(root: Path, script: str, *args: str) -> tuple[int, str]:
    proc = subprocess.run([sys.executable, str(root / "scripts" / script), *args],
                          cwd=root, capture_output=True, encoding="utf-8",
                          env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert "Traceback" not in proc.stderr, proc.stderr
    return proc.returncode, proc.stdout


def _split(root: Path, *args: str) -> tuple[int, str]:
    return _py(root, "state_split.py", *args)


def _load(root: Path) -> dict:
    return _state.load_state(root / STATE_REL)


def _merged(root: Path) -> dict:
    """The merged ledger as key -> entry, with `seq` and list order ignored."""
    state = _load(root)
    state.pop("_archived")
    for pool, ident in (("phases", "id"), ("already_shipped", "name")):
        state[pool] = {e[ident]: {k: v for k, v in e.items() if k != "seq"} for e in state[pool]}
    return state


def _files(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in sorted((root / SP).rglob("*")) if p.is_file()}


# --- what it moves ---------------------------------------------------------

def test_a_dry_run_names_the_entries_and_writes_nothing(tmp_path):
    root = _tree(tmp_path, _ledger(phases=[_phase("A")], shipped=[_item("Gate fix (#89)")]))
    before = _files(root)
    code, out = _split(root)
    assert code == 0 and "phases/A.json" in out and "shipped/Gate-fix-89.json" in out
    assert _files(root) == before


def test_write_moves_every_inline_entry_and_changes_nothing_else(tmp_path):
    live = _ledger(phases=[_phase("B"), _phase("A", note="é")], shipped=[_item("Gate fix (#89)")],
                   decisions=[{"id": "D"}])
    root = _tree(tmp_path, live)
    before = _merged(root)

    assert _split(root, "--write")[0] == 0

    assert _read(root / STATE_REL) == dict(live, phases=[], already_shipped=[])
    assert _read(root / SP / "phases" / "B.json") == dict(_phase("B"), seq=1)
    assert _read(root / SP / "phases" / "A.json") == dict(_phase("A", note="é"), seq=2)
    assert _read(root / SP / "shipped" / "Gate-fix-89.json") == dict(_item("Gate fix (#89)"), seq=1)
    assert [p["id"] for p in _load(root)["phases"]] == ["B", "A"]
    assert _merged(root) == before


def test_a_later_run_moves_one_entry_although_its_position_changes(tmp_path):
    root = _tree(tmp_path, _ledger(phases=[_phase("NEW")]),
                 records=[("phases/OLD.json", _phase("OLD", seq=7))])
    assert [p["id"] for p in _load(root)["phases"]] == ["NEW", "OLD"]

    assert _split(root, "--write")[0] == 0

    assert _read(root / SP / "phases" / "NEW.json")["seq"] == 8
    assert [p["id"] for p in _load(root)["phases"]] == ["OLD", "NEW"]


def test_no_inline_entry_is_a_no_op(tmp_path):
    root = _tree(tmp_path, _ledger(), records=[("phases/A.json", _phase("A", seq=1))])
    before = _files(root)
    code, out = _split(root, "--write")
    assert code == 0 and "nothing to move" in out.lower()
    assert _files(root) == before


def test_an_unknown_argument_writes_nothing(tmp_path):
    root = _tree(tmp_path, _ledger(phases=[_phase("A")]))
    before = _files(root)
    assert _split(root, "--write", "--force")[0] == 2
    assert _files(root) == before


# --- refusals --------------------------------------------------------------

@pytest.mark.parametrize("kwargs, named", [
    ({"live": _ledger(phases=[_phase("DUP"), _phase("OK")]),
      "records": [("phases/DUP.json", _phase("DUP", seq=1))]}, ["DUP"]),
    ({"live": _ledger(shipped=[_item("DUP item")]),
      "records": [("shipped/DUP-item.json", _item("DUP item", seq=1))]}, ["DUP item"]),
    ({"live": _ledger(phases=[_phase("DUP")]), "archive": {"phases": [_phase("DUP")]}}, ["DUP"]),
    ({"live": _ledger(shipped=[_item("DUP")]), "archive": {"already_shipped": [_item("DUP")]}}, ["DUP"]),
    ({"live": _ledger(phases=[{"name": "keyless"}])}, ["keyless"]),
    ({"live": _ledger(shipped=[{"audit_rounds": 3}])}, ["audit_rounds"]),
    ({"live": _ledger(phases=[_phase("Abc"), _phase("abc")])}, ["Abc", "abc"]),
    ({"live": _ledger(shipped=[_item("Gate fix"), _item("Gate: fix")])}, ["Gate fix", "Gate: fix"]),
    ({"live": _ledger(phases=[_phase("abc")]),
      "records": [("phases/ABC.json", _phase("ABC", seq=1))]}, ["abc", "ABC.json"]),
    ({"live": _ledger(phases=[_phase("../escape")])}, ["../escape"]),
    ({"live": _ledger(shipped=[_item("((()))")])}, ["((()))"]),
], ids=["in-record", "in-record-shipped", "in-archive", "in-archive-shipped", "no-id", "no-name",
        "letter-case", "same-slug", "letter-case-of-a-record", "path-in-id", "empty-slug"])
def test_a_refusal_names_the_entries_and_writes_nothing(tmp_path, kwargs, named):
    root = _tree(tmp_path / "t", kwargs.pop("live"), **kwargs)
    before = _files(root)
    for args in ((), ("--write",)):
        code, out = _split(root, *args)
        assert code == 1 and "REFUSED" in out
        for text in named:
            assert text in out
    assert _files(root) == before
    assert not (tmp_path / "escape.json").exists()


# --- the check before writing ----------------------------------------------

def test_a_first_run_that_would_change_the_rendered_output_writes_nothing(tmp_path):
    # The probe matches the entry's indentation inside the shared file, which a
    # record file does not have, so moving the entry would turn it into drift.
    ledger = _phase("LEDGER", verify={"kind": "present", "path": STATE_REL,
                                      "pattern": '^      "marker": "HERE"'})
    root = _tree(tmp_path, _ledger(phases=[ledger, _phase("A", marker="HERE")]))
    assert _py(root, "state.py", "--quiet")[0] == 0
    before = _files(root)
    code, out = _split(root, "--write")
    assert code == 1 and "REFUSED" in out and "--all" in out
    assert _files(root) == before


def test_a_ledger_that_does_not_load_writes_nothing(tmp_path):
    root = _tree(tmp_path, _ledger(phases=[_phase("A")]),
                 records=[("phases/BAD.json", _phase("OTHER", seq=1))])
    before = _files(root)
    code, out = _split(root, "--write")
    assert code == 1 and "STATE DRIFT" in out
    assert _files(root) == before


# --- the migration of the real ledger --------------------------------------

def _copy_of_the_real_ledger(root: Path) -> None:
    """The real docs/superpowers with every record entry put back inline, so
    this stays a real migration after the live one has run."""
    shutil.copytree(REPO / SP, root / SP)
    live = _read(root / STATE_REL)
    for pool, folder in (("phases", "phases"), ("already_shipped", "shipped")):
        records = [_read(p) for p in (root / SP / folder).glob("*.json")]
        records.sort(key=lambda e: (e["seq"], e.get("id") or e.get("name")))
        live[pool] += [{k: v for k, v in e.items() if k != "seq"} for e in records]
        if (root / SP / folder).exists():
            shutil.rmtree(root / SP / folder)
    _write(root / STATE_REL, live)
    (root / "scripts").mkdir()
    for script in ("state.py", "state_split.py"):
        shutil.copy(REPO / "scripts" / script, root / "scripts" / script)
    merged = _state.load_state(root / STATE_REL)
    probes = [e["verify"] for e in merged["phases"] + merged["already_shipped"] if e.get("verify")]
    for rel in {v["path"] for v in probes}:
        if not rel.startswith(f"{SP}/") and (REPO / rel).is_file():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO / rel, root / rel)


def test_migrating_a_copy_of_the_real_ledger_changes_nothing_that_is_read(tmp_path):
    _copy_of_the_real_ledger(tmp_path)
    before_state = _load(tmp_path)
    inline = _read(tmp_path / STATE_REL)
    count = len(inline["phases"]) + len(inline["already_shipped"])
    assert count, "nothing left to migrate, so this proves nothing"
    before = _py(tmp_path, "state.py", "--all")

    code, out = _split(tmp_path, "--write")

    assert code == 0, out
    assert _py(tmp_path, "state.py", "--all") == before
    after_state = _load(tmp_path)
    for pool in ("phases", "already_shipped"):
        after_state[pool] = [{k: v for k, v in e.items() if k != "seq"} for e in after_state[pool]]
    assert after_state == before_state
    assert _read(tmp_path / STATE_REL) == dict(inline, phases=[], already_shipped=[])
    assert len(list((tmp_path / SP).glob("phases/*.json"))) == len(inline["phases"])

    files = _files(tmp_path)
    assert _split(tmp_path, "--write")[0] == 0
    assert _files(tmp_path) == files


# --- merges ----------------------------------------------------------------

class Git:
    """A throwaway repository holding the scripts and a small ledger."""

    def __init__(self, path: Path, live: dict):
        self.path = _tree(path, live)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.git("config", "core.autocrlf", "false")
        (path / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
        self.commit("base commit")
        self.publish()

    def git(self, *args: str, check: bool = True) -> str:
        proc = subprocess.run(["git", *args], cwd=self.path, capture_output=True,
                              encoding="utf-8", check=check)
        return proc.stdout

    def commit(self, subject: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", subject)

    def publish(self) -> None:
        """origin/main := the current commit of main."""
        self.git("update-ref", "refs/remotes/origin/main", "main")

    def branch(self, name: str, start: str = "main") -> None:
        self.git("checkout", "-q", "-b", name, start)

    def checkout(self, name: str) -> None:
        self.git("checkout", "-q", name)

    def live(self) -> dict:
        return _read(self.path / STATE_REL)

    def edit_live(self, change) -> None:
        self.edit(STATE_REL, change)

    def edit(self, rel: str, change) -> None:
        obj = _read(self.path / rel)
        change(obj)
        _write(self.path / rel, obj)

    def entry(self, pool: str, key: str) -> dict:
        ident = "id" if pool == "phases" else "name"
        return next(e for e in _load(self.path)[pool] if e[ident] == key)

    def drift(self) -> list[str]:
        out = _py(self.path, "state.py", "--quiet")[1]
        return [line for line in out.splitlines() if "  \033[31mx\033[0m " in line]

    def merge_no_commit(self) -> list[str]:
        """`git merge --no-commit origin/main`; returns the conflicted paths."""
        self.git("merge", "--no-commit", "origin/main", check=False)
        assert (self.path / ".git" / "MERGE_HEAD").exists()
        return self.git("diff", "--name-only", "--diff-filter=U").split()


def _edit_inline(pool: str, key: str, change):
    ident = "id" if pool == "phases" else "name"

    def apply(live):
        change(next(e for e in live[pool] if e[ident] == key))

    return apply


def _set(**values):
    return lambda obj: obj.update(values)


def test_case_1_the_migration_branch_redoes_the_migration(tmp_path):
    repo = Git(tmp_path / "repo", _ledger(phases=[_phase("W"), _phase("Y")],
                                          shipped=[_item("Shipped fix")]))

    # The migration branch: its own entry, a pointer, a decision, the migration.
    repo.branch("board/migrate")
    repo.edit_live(lambda live: (live["phases"].append(_phase("OWN", audit_rounds=1, audit_clean=False)),
                                 live["decisions"].append({"id": "BRANCH-DECISION"}),
                                 live.update(active_phase="OWN", working_branch="board/migrate")))
    repo.commit("open OWN")
    repo.commit("round 2: OWN")
    assert _split(repo.path, "--write")[0] == 0
    repo.commit("migrate the ledger")
    undercount = repo.drift()
    assert len(undercount) == 1 and "round 2" in undercount[0]

    # main changes the ledger afterwards: updates Y, adds Z, archives W.
    repo.checkout("main")
    repo.edit_live(_edit_inline("phases", "Y", _set(audit_rounds=2)))
    repo.edit_live(lambda live: live["phases"].append(_phase("Z")))

    def archive_w(live):
        w = live["phases"].pop(0)
        _write(repo.path / SP / "archive" / "main.json", {"phases": [w]})
        live["archive_files"] = ["archive/main.json"]

    repo.edit_live(archive_w)
    repo.commit("main updates Y, adds Z, archives W")
    repo.publish()
    main_state = _merged(repo.path)

    # Step 1
    repo.checkout("board/migrate")
    base = repo.git("merge-base", "HEAD", "origin/main").strip()
    listed = repo.git("diff", base, "HEAD", "--", STATE_REL)
    assert "BRANCH-DECISION" in listed and "board/migrate" in listed
    # Step 2
    repo.merge_no_commit()
    own_copy = tmp_path / "OWN.json"
    shutil.copy(repo.path / SP / "phases" / "OWN.json", own_copy)
    repo.git("checkout", "origin/main", "--", STATE_REL)
    # Step 3
    repo.git("rm", "-r", f"{SP}/phases", f"{SP}/shipped")
    own = {k: v for k, v in _read(own_copy).items() if k != "seq"}
    repo.edit_live(lambda live: (live["phases"].append(own),
                                 live["decisions"].append({"id": "BRANCH-DECISION"}),
                                 live.update(active_phase="OWN", working_branch="board/migrate")))
    # Step 4
    code, out = _split(repo.path, "--write")
    assert code == 0, out
    assert repo.drift() == undercount
    repo.git("add", SP)
    repo.git("commit", "-q", "--no-edit")

    expected = dict(main_state, active_phase="OWN", working_branch="board/migrate",
                    decisions=[{"id": "BRANCH-DECISION"}],
                    phases=dict(main_state["phases"], OWN=own))
    assert _merged(repo.path) == expected
    assert repo.live()["phases"] == []
    assert set(expected["phases"]) == {"W", "Y", "Z", "OWN"}
    assert set(expected["already_shipped"]) == {"Shipped fix"}
    assert expected["phases"]["Y"]["audit_rounds"] == 2
    assert "W" in _load(repo.path)["_archived"]["phases"]
    assert repo.drift() == undercount


def test_case_2_an_older_branch_merges_main_after_the_migration(tmp_path):
    repo = Git(tmp_path / "repo", _ledger(
        phases=[_phase("E", note="old", tags=["a"]), _phase("Y"),
                _phase("M", status="shipped")]))

    # The older branch: edits E, adds N, archives M the old way.
    repo.branch("board/older")
    repo.edit_live(_edit_inline("phases", "E", _set(audit_rounds=1, audit_clean=False,
                                                     note="branch", tags=["a", "b"])))
    repo.edit_live(lambda live: (live["phases"].append(_phase("N")),
                                 live.update(active_phase="E", working_branch="board/older")))
    repo.commit("open the older piece")
    repo.commit("round 2: E")

    def archive_m(live):
        m = live["phases"].pop(2)
        _write(repo.path / SP / "archive" / "older.json", {"phases": [dict(m, note="branch")]})
        live["archive_files"] = ["archive/older.json"]

    repo.edit_live(archive_m)
    repo.commit("archive M")
    undercount = repo.drift()
    assert len(undercount) == 1 and "round 2" in undercount[0]

    # main migrates, then updates Y's record and adds its own item to E's list.
    repo.checkout("main")
    assert _split(repo.path, "--write")[0] == 0
    repo.commit("migrate the ledger")
    repo.edit(f"{SP}/phases/Y.json", _set(audit_rounds=3))
    repo.edit(f"{SP}/phases/E.json", _set(tags=["a", "c"], size="S"))
    repo.commit("main updates Y and E")
    repo.publish()
    y_on_main = repo.entry("phases", "Y")

    # Step 1
    repo.checkout("board/older")
    base = repo.git("merge-base", "HEAD", "origin/main").strip()
    listed = repo.git("diff", base, "HEAD", "--", STATE_REL, f"{SP}/archive")
    assert '"N"' in listed and "older.json" in listed
    # Step 2
    assert repo.merge_no_commit() == [STATE_REL]
    repo.git("checkout", "origin/main", "--", STATE_REL)
    repo.edit_live(_set(active_phase="E", working_branch="board/older",
                        archive_files=["archive/older.json"]))
    # Step 3
    repo.edit(f"{SP}/phases/E.json", _set(audit_rounds=1, audit_clean=False, note="branch",
                                          tags=["a", "c", "b"]))
    # Step 4
    repo.edit(f"{SP}/archive/older.json", lambda archive: archive.update(phases=[]))
    repo.edit(f"{SP}/phases/M.json", _set(note="branch", archived=True))
    # Step 5
    repo.edit_live(lambda live: live["phases"].append(_phase("N")))
    code, out = _split(repo.path, "--write")
    assert code == 0, out
    # Step 6
    assert repo.drift() == undercount
    repo.git("add", SP)
    repo.git("commit", "-q", "--no-edit")

    merged = _load(repo.path)
    assert {p["id"] for p in merged["phases"]} == {"E", "Y", "M", "N"}
    e = repo.entry("phases", "E")
    assert (e["note"], e["tags"], e["size"], e["audit_rounds"]) == ("branch", ["a", "c", "b"], "S", 1)
    assert repo.entry("phases", "Y") == y_on_main and y_on_main["audit_rounds"] == 3
    assert repo.entry("phases", "M")["note"] == "branch" and "M" in merged["_archived"]["phases"]
    assert merged["active_phase"] == "E"
    assert repo.drift() == undercount


def test_an_entry_left_in_two_places_after_a_merge_is_drift(tmp_path):
    root = _tree(tmp_path, _ledger(phases=[_phase("E")]),
                 records=[("phases/E.json", _phase("E", seq=1))])
    code, out = _py(root, "state.py", "--quiet")
    assert code == 1 and "STATE DRIFT" in out and "'E' twice" in out


# --- two branches on the new layout ----------------------------------------

def _new_layout(path: Path) -> Git:
    repo = Git(path, _ledger())
    _write(repo.path / SP / "phases" / "Y.json", _phase("Y", seq=1))
    repo.commit("record layout")
    repo.publish()
    return repo


def test_two_branches_changing_different_records_merge_without_a_conflict(tmp_path):
    repo = _new_layout(tmp_path)
    repo.branch("x")
    _write(repo.path / SP / "phases" / "X.json", _phase("X", seq=2))
    repo.commit("add X")
    repo.branch("y")
    repo.edit(f"{SP}/phases/Y.json", _set(audit_rounds=2))
    repo.commit("update Y")

    repo.checkout("main")
    repo.git("merge", "-q", "--no-ff", "--no-edit", "x")   # check=True: no conflict
    repo.git("merge", "-q", "--no-ff", "--no-edit", "y")

    assert {p["id"]: p["audit_rounds"] for p in _load(repo.path)["phases"]} == {"X": 1, "Y": 2}


def test_two_branches_setting_the_pointer_conflict_only_in_the_shared_file(tmp_path):
    repo = _new_layout(tmp_path)
    for name, pid in (("x", "X"), ("y", "Z")):
        repo.branch(name)
        _write(repo.path / SP / "phases" / f"{pid}.json",
               _phase(pid, seq=2, audit_clean=False))
        repo.edit_live(_set(active_phase=pid, working_branch=name))
        repo.commit(f"open {pid}")
        repo.commit(f"round 2: {pid}")
    repo.checkout("main")
    repo.git("merge", "-q", "--no-ff", "--no-edit", "y")
    repo.publish()
    repo.checkout("x")
    before = repo.drift()
    assert len(before) == 1 and "Phase X" in before[0] and "round 2" in before[0]

    assert repo.merge_no_commit() == [STATE_REL]
    repo.git("checkout", "--ours", "--", STATE_REL)   # keep your own pointer
    repo.git("add", SP)
    repo.git("commit", "-q", "--no-edit")

    assert repo.drift() == before
    assert {p["id"] for p in _load(repo.path)["phases"]} == {"X", "Y", "Z"}


def test_the_written_procedure_names_the_commands_the_tests_run():
    doc = (REPO / SP / "STATE_TRACKING.md").read_text(encoding="utf-8")
    for command in (
        "git diff $(git merge-base HEAD origin/main) HEAD -- docs/superpowers/PROJECT_STATE.json",
        "git diff $(git merge-base HEAD origin/main) HEAD -- docs/superpowers/PROJECT_STATE.json docs/superpowers/archive",
        "git merge --no-commit origin/main",
        "git checkout origin/main -- docs/superpowers/PROJECT_STATE.json",
        "git rm -r docs/superpowers/phases docs/superpowers/shipped",
        "python3 scripts/state_split.py --write",
    ):
        assert command in doc, command
