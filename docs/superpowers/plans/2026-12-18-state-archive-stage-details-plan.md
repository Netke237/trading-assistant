# STATE-ARCHIVE-STAGE-DETAILS — make room in the live state file

**Asked by:** Kenneth in chat, 2026-12-18 ("Extend archive tool"), after PR #980's `backend` check failed `test_real_live_file_is_small_and_keeps_what_the_gate_needs` (live file 101,388 bytes, limit 100,000).
**Door:** one-way when unsure: it moves audit records of the state file. Kenneth merges.

## Problem

`docs/superpowers/PROJECT_STATE.json` on `origin/main` is 99,816 bytes, 184 under the 100 KB limit that `backend/tests/test_state_archive_split.py` pins. Any new phase entry (about 1.5 KB) breaks the test. `python scripts/state_archive.py <name>` moves nothing: every shipped-and-clean entry is already archived, and the space left is held by the 28 live entries that are `built` and `audit_clean: true` but not yet merged. Their bulk is the stage records: `code_stage` 9.9 KB, `plan_stage` 6.2 KB, `summary` 1.9 KB, `code_stages` 0.9 KB, `plan_stages` 0.9 KB (measured on `origin/main` cd0023a6). Moving `summary`, `code_stage`, `code_stages` frees about 12.7 KB.

## Change

1. **`scripts/state_archive.py`**: the detail fields moved from an audit-clean live entry into the archive's `entry_details` become `note`, `notes` (as today) **plus** `summary`, `code_stage`, `code_stages`. These three are prose records for people: no check in `state.py` (drift, audit bookkeeping, hard cap) reads them. **`plan_stage` and `plan_stages` stay live on every entry**: `_plan_stage` / `_plan_stages` read them for the per-stage hard cap, and an entry that becomes the active target again later (Kenneth sends a waiting PR back) must have them in the live file, where they can be edited (plan round 1 finding F1). The entry `active_phase` points at keeps the three new fields live too. Entries that are not audit-clean keep everything, as today. The docstring list is updated.
2. **`scripts/state.py` `_merge_archive`**: `entry_details` from several archives merge **per entry, field by field, and the later archive (later in `archive_files`) wins for a field both hold**: `live[key].setdefault(pool, {}).setdefault(id, {}).update(fields)`. Today the later archive's per-id dict replaces the earlier one, dropping fields only the earlier one holds. Later-wins keeps today's answer where both hold the same field (for example `audit_history`, which moves off every live entry on each run), because the later archive holds the newer value (plan round 1 finding F2). Today the two archives share no id, so the merged state of the current files does not change; without this fix the next archive run could silently drop an entry's `note` held in an older archive.
3. **Run it**: `python scripts/state_archive.py PROJECT_STATE-history-2026-12c.json --write`. Expected: live file about 88 KB; a new read-only archive file listed in `archive_files`.
4. **`docs/superpowers/STATE_TRACKING.md`** "Moving more history out": name the new fields, that `plan_stage(s)` never move, the active-target exception, and that an entry re-activated later shows its archived `summary` / `code_stage(s)` until a live value is written (a live value wins; the archived one stays in its file).

`_reattach_details` already restores every moved field with `setdefault` (a live value wins), so `load_state()` returns the same merged state before and after. Nothing else reads these fields from the raw live file: the only raw reads are the presence-probe text search (which already concatenates archive files) and `_declared_rounds_at`, which reads only `audit_rounds` of the active target from old git blobs.

## Tests (written first, seen red)

In `backend/tests/test_state_archive_split.py`:

- `split()` moves `summary`, `code_stage`, `code_stages` of an audit-clean `built` live entry into `entry_details.phases[<id>]` and off the live entry; keeps `plan_stage` and `plan_stages` live on it; leaves all of them on a not-clean entry; leaves them on the active target. Same for an `already_shipped` entry (keyed by `name`).
- Round trip: a live file with those fields, split then loaded through `load_state`, equals the original (extends the existing round-trip test's fixture).
- Two archives holding different detail fields for the same id: `load_state` restores both fields (red today: the second dict replaces the first).
- Two archives holding the same field for the same id: `load_state` returns the later archive's value.
- Re-activation: an entry whose `code_stage` was moved becomes the active target and gets a live `code_stage`: the live one is returned; its `plan_stage` was never moved, so `_plan_stage` reads the same value as before the split.
- Real files: `load_state()` on the real tree returns the same merged dict before and after step 3 (checked once by a script during the build and recorded in the PR; the existing real-file tests keep pinning size, audit rule and active target).

Sabotage check (code audit): drop one field from the new list → its test goes red; add `plan_stage` to the list → the keep-live test goes red; revert the per-field merge → the two-archive test goes red; make it earliest-wins → the same-field test goes red.

## Acceptance

- [ ] Tests above red first, then green; `pytest tests/test_state_archive_split.py tests/test_state_*.py` green on Python 3.11.
- [ ] Live file under 100 KB with room (target ≥ 8 KB free); `python scripts/state.py` exits 0, no drift, same phase/audit table as before.
- [ ] Merged state identical before/after the real run (excluding `archive_files`).
- [ ] Plan audit clean; code audit clean (`audit_rule`) with the sabotage check.
- [ ] PR `Door: one-way (safety rules: audit records)`, labels `door:one-way` + `waiting-merge`.

## Out of scope

The 100 KB limit itself; the failing `test_income_config` on main (pre-existing, not this change); PR #980's own content.
