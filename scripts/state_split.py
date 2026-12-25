#!/usr/bin/env python3
"""Move inline ledger entries of PROJECT_STATE.json into record files.

Every `phases` / `already_shipped` entry still written inside the shared file
goes into its own `phases/<id>.json` or `shipped/<slug of name>.json`, with
`seq` continuing from the highest one in that folder. The two lists stay in the
shared file, empty; nothing else in it changes.

    python scripts/state_split.py            # dry run
    python scripts/state_split.py --write    # do it

It never overwrites, deletes, compares or merges copies. It REFUSES, writing
nothing, when an inline entry is already in a record file or an archive file,
has no key, or would share a file name (ignoring letter case) with another
entry. The way out of a refusal is the procedure in
`docs/superpowers/STATE_TRACKING.md`, "Merging when the ledger moved".

Before writing, the result is built in a temporary copy of docs/superpowers/
and both versions are loaded: the entries and every other field must be the
same. On the first run (no record file yet) the list order and the output of
`state.py --all` must be identical too.
Stdlib only.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIVE = ROOT / "docs" / "superpowers" / "PROJECT_STATE.json"

# The loader, its record layout and the renderer are state.py's: one definition.
_spec = importlib.util.spec_from_file_location("state_for_split", Path(__file__).with_name("state.py"))
_state = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_state)

_BAD_FILE_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _dump(obj) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


def _json_or_empty(path: Path) -> dict:
    """A file this script only reads keys from. One that cannot be read is left
    to `load_state`, which reports it."""
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return obj if isinstance(obj, dict) else {}


def plan_split(live_path: Path) -> tuple[dict, dict, list[str]]:
    """(new shared file, {record path: entry}, refusals). Writes nothing."""
    live = json.loads(live_path.read_text(encoding="utf-8"))
    new_live, records, refused = dict(live), {}, []
    archives = [_json_or_empty(live_path.parent / rel) for rel in live.get("archive_files", []) or []]
    for pool, folder, ident in _state._RECORD_POOLS:
        taken: dict[str, str] = {}      # file name, casefolded -> who holds it
        recorded: set = set()
        seq = 0
        for path in _state._record_paths(live_path, folder):
            taken[path.stem.casefold()] = f"record file {folder}/{path.name}"
            entry = _json_or_empty(path)
            recorded.add(entry.get(ident))
            if type(entry.get("seq")) is int:
                seq = max(seq, entry["seq"])
        archived = {e.get(ident) for a in archives for e in a.get(pool, []) if isinstance(e, dict)}
        for entry in live.get(pool, []):
            key = entry.get(ident) if isinstance(entry, dict) else None
            if not isinstance(key, str) or not key:
                refused.append(f"a {pool} entry has no `{ident}`: {json.dumps(entry)[:200]}")
                continue
            stem = _state._record_stem(pool, key)
            if key in recorded:
                refused.append(f"{pool} {key!r} is inline and already has a record file")
            elif key in archived:
                refused.append(f"{pool} {key!r} is inline and already in an archive file")
            elif not stem.strip(".") or _BAD_FILE_CHARS.search(stem):
                refused.append(f"{pool} {key!r} does not make a usable file name")
            elif stem.casefold() in taken:
                refused.append(f"{pool} {key!r} needs the file name {folder}/{stem}.json, "
                               f"which {taken[stem.casefold()]} already uses")
            else:
                taken[stem.casefold()] = repr(key)
                seq += 1
                records[f"{folder}/{stem}.json"] = {**entry, "seq": seq}
        if pool in new_live:
            new_live[pool] = []
    return new_live, records, refused


def _write(live_path: Path, new_live: dict, records: dict) -> None:
    # Records first: stopping half way leaves entries in two places, which the
    # loader reports as drift. The other order could lose them.
    for rel, entry in records.items():
        target = live_path.parent / rel
        target.parent.mkdir(exist_ok=True)
        with target.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(_dump(entry))
    live_path.write_text(_dump(new_live), encoding="utf-8", newline="\n")


def _comparable(state: dict) -> dict:
    """The merged state with `seq` and list order ignored."""
    out = dict(state)
    out.pop("_archived")        # derived; only rendering reads it
    for pool, _, ident in _state._RECORD_POOLS:
        out[pool] = {e.get(ident): {k: v for k, v in e.items() if k != "seq"}
                     for e in out.get(pool, [])}
    return out


def _render_all(copy: Path) -> tuple[int, str]:
    """`state.py --all` with the ledger read from `copy`. Probes on the shared
    file read the copy; the bookkeeping check keeps the real file's git history."""
    real_probe, real_bookkeeping = _state.probe, _state.audit_bookkeeping_drift

    def probe(v: dict):
        if _state.ROOT / v["path"] == LIVE:
            v = dict(v, path=str(copy))
        return real_probe(v)

    def bookkeeping(state: dict):
        _state.STATE = LIVE
        try:
            return real_bookkeeping(state)
        finally:
            _state.STATE = copy

    out, argv = io.StringIO(), sys.argv
    _state.STATE, _state.probe, _state.audit_bookkeeping_drift = copy, probe, bookkeeping
    sys.argv = ["state.py", "--all"]
    try:
        with contextlib.redirect_stdout(out):
            code = _state.main()
    finally:
        sys.argv = argv
        _state.probe, _state.audit_bookkeeping_drift = real_probe, real_bookkeeping
    return code, out.getvalue()


def check(new_live: dict, records: dict) -> list[str]:
    """What would differ if the plan were written. Empty means safe."""
    _state.ROOT = ROOT
    first = not any(_state._record_paths(LIVE, folder) for _, folder, _ in _state._RECORD_POOLS)
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "superpowers" / LIVE.name
        shutil.copytree(LIVE.parent, copy.parent)
        before = _state.load_state(copy)
        shown = _render_all(copy) if first else None
        _write(copy, new_live, records)
        after = _state.load_state(copy)
        differs = []
        if _comparable(before) != _comparable(after):
            differs.append("the merged state (entries and other fields) would not be the same")
        if first:
            for pool, _, ident in _state._RECORD_POOLS:
                if [e.get(ident) for e in before.get(pool, [])] != [e.get(ident) for e in after.get(pool, [])]:
                    differs.append(f"the order of {pool} would change")
            if _render_all(copy) != shown:
                differs.append("`state.py --all` would print something else or exit differently")
    return differs


def main() -> int:
    args = sys.argv[1:]
    if any(a != "--write" for a in args):
        print(__doc__)
        return 2
    new_live, records, refused = plan_split(LIVE)
    if refused:
        print("REFUSED, nothing written:")
        for line in refused:
            print(f"  {line}")
        return 1
    if not records:
        print("No inline entry: nothing to move.")
        return 0
    differs = check(new_live, records)
    if differs:
        print("REFUSED, nothing written:")
        for line in differs:
            print(f"  {line}")
        return 1
    for rel in records:
        print(f"  {rel}")
    if "--write" in args:
        _write(LIVE, new_live, records)
        print(f"moved {len(records)} entries into record files")
    else:
        print(f"dry run: {len(records)} entries would move; --write to do it")
    return 0


if __name__ == "__main__":
    sys.exit(main())
