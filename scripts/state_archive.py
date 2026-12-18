#!/usr/bin/env python3
"""Move finished history out of docs/superpowers/PROJECT_STATE.json.

The live file is read at every session start, so it must stay small. History is
moved, never deleted, into an archive file named in the live file's
`archive_files` list. `scripts/state.py` reads live + archive as one state, so
no probe, decision lookup or audit check is lost.

    python scripts/state_archive.py ARCHIVE_NAME.json            # dry run
    python scripts/state_archive.py ARCHIVE_NAME.json --write    # do it

What moves (everything else stays live):
  - phases that are `shipped` AND `audit_clean: true`, except the active target
  - `already_shipped` entries that are `audit_clean: true`, except the active target
  - per-round audit records (`audit_history`) of the entries that stay live, and
    the long prose (`note`, `notes`) of those that are audit-clean; they go to
    the archive's `entry_details` and `state.py` puts them back on load
  - the prose stage records (`summary`, `code_stage`, `code_stages`) of
    audit-clean live entries other than the active target, the same way. No
    check reads them. `plan_stage` / `plan_stages` never move: the hard cap reads
    them, and an entry made active again must have them in the live file
  - every entry of `decisions`, `open_questions`, `pending_kenneth`
  - every top-level key that is not in LIVE_KEYS (round records, backlogs, ...)
  - `main`: the long history string; the live file keeps its first sentence

Never archive the entry `active_phase` points at: the audit-bookkeeping check
finds its introducing commit in the live file's git history.
Stdlib only.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIVE = ROOT / "docs" / "superpowers" / "PROJECT_STATE.json"
ARCHIVE_DIR = LIVE.parent / "archive"

# Top-level keys that stay in the live file (lists are emptied, not removed).
LIVE_KEYS = {
    "_README", "updated", "updated_by", "working_branch", "main", "active_phase",
    "active_phase_note", "audit_rule", "authoritative_documents", "traps",
    "audited_through", "open_questions_note", "phases", "already_shipped",
    "decisions", "open_questions", "pending_kenneth", "archive_files",
}
DETAIL_ALWAYS = ("audit_history",)
DETAIL_IF_CLEAN = ("note", "notes")
# Prose stage records: moved off audit-clean entries except the active target.
# Never `plan_stage` / `plan_stages` (state.py's hard cap reads those).
DETAIL_IF_CLEAN_NOT_ACTIVE = ("summary", "code_stage", "code_stages")
MOVE_ALL_LISTS = ("decisions", "open_questions", "pending_kenneth")


def dump(obj) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


def split(live: dict, archive_rel: str, existing: dict | None = None):
    """Return (new_live, archive_additions). Pure; nothing is written."""
    active = live.get("active_phase")
    moved: dict = {}

    live = json.loads(json.dumps(live))  # never mutate the caller's copy
    new_live = dict(live)
    keep, out = [], []
    for ph in live.get("phases", []):
        if ph.get("status") == "shipped" and ph.get("audit_clean") is True and ph.get("id") != active:
            out.append(ph)
        else:
            keep.append(ph)
    new_live["phases"], moved["phases"] = keep, out

    keep, out = [], []
    for it in live.get("already_shipped", []):
        if it.get("audit_clean") is True and it.get("name") != active:
            out.append(it)
        else:
            keep.append(it)
    new_live["already_shipped"], moved["already_shipped"] = keep, out

    details: dict = {"phases": {}, "already_shipped": {}}
    for pool, ident in (("phases", "id"), ("already_shipped", "name")):
        for entry in new_live[pool]:
            fields = list(DETAIL_ALWAYS)
            if entry.get("audit_clean") is True:
                fields += DETAIL_IF_CLEAN
                if entry.get(ident) != active:
                    fields += DETAIL_IF_CLEAN_NOT_ACTIVE
            got = {f: entry.pop(f) for f in fields if f in entry}
            if got:
                details[pool][entry[ident]] = got
    new_live["phases"] = [dict(e) for e in new_live["phases"]]
    moved["entry_details"] = {k: v for k, v in details.items() if v}

    for key in MOVE_ALL_LISTS:
        moved[key] = list(live.get(key, []))
        new_live[key] = []

    for key in list(live):
        if key not in LIVE_KEYS:
            moved[key] = live[key]
            del new_live[key]

    main = live.get("main")
    if isinstance(main, str) and "||" in main:
        moved["main"] = main
        short = main.split("||", 1)[0].strip()
        new_live["main"] = (short + " [Earlier merge history: archive file, key `main`.]")

    files = list(new_live.get("archive_files", []))
    if archive_rel not in files:
        files.append(archive_rel)
    new_live["archive_files"] = files
    return new_live, {k: v for k, v in moved.items() if v not in ([], {}, None)}


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__)
        return 2
    rel = f"archive/{args[0]}"
    target = ARCHIVE_DIR / args[0]
    live = json.loads(LIVE.read_text(encoding="utf-8"))
    if target.exists():
        print(f"{target} already exists; pick a new name (archives are append-never-edit).")
        return 2
    new_live, moved = split(live, rel)
    live_text, arch_text = dump(new_live), dump(moved)
    print(f"live: {len(LIVE.read_bytes()):,} -> {len(live_text.encode()):,} bytes; "
          f"archive: {len(arch_text.encode()):,} bytes")
    for k, v in moved.items():
        print(f"  moved {k}: {len(v) if isinstance(v, list) else 'key'}")
    if "--write" in sys.argv:
        ARCHIVE_DIR.mkdir(exist_ok=True)
        target.write_text(arch_text, encoding="utf-8", newline="\n")
        LIVE.write_text(live_text, encoding="utf-8", newline="\n")
        print("written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
