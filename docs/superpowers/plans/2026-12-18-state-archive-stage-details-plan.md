# STATE-ARCHIVE-STAGE-DETAILS — make room in the live state file

**Asked by:** Kenneth in chat, 2026-12-18 ("Extend archive tool"), after PR #980's `backend` check failed `test_real_live_file_is_small_and_keeps_what_the_gate_needs` (live file 101,388 bytes, limit 100,000).
**Door:** one-way when unsure: it moves audit records of the state file. Kenneth merges.

## Problem

`docs/superpowers/PROJECT_STATE.json` on `origin/main` is 99,816 bytes, 184 under the 100 KB limit that `backend/tests/test_state_archive_split.py` pins. Any new phase entry (about 1.5 KB) breaks the test. `python scripts/state_archive.py <name>` moves nothing: every shipped-and-clean entry is already archived, and the space left is held by the 28 live entries that are `built` and `audit_clean: true` but not yet merged. Their bulk is the stage records: `code_stage` 9.9 KB, `plan_stage` 6.2 KB, `summary` 1.9 KB, `code_stages` 0.9 KB, `plan_stages` 0.9 KB (measured on `origin/main` cd0023a6).

## Change

1. **`scripts/state_archive.py`**: the detail fields moved from an audit-clean live entry into the archive's `entry_details` become `note`, `notes` (as today) **plus** `summary`, `plan_stage`, `code_stage`, `plan_stages`, `code_stages`. The entry `active_phase` points at keeps those five new fields live (the audit-bookkeeping check reads the active target's `plan_stage`/stages; keeping them live means nobody edits a moved copy). Entries that are not audit-clean keep everything, as today. The docstring list is updated.
2. **`scripts/state.py` `_merge_archive`**: `entry_details` from several archives merge **per entry, field by field** (a later archive adds fields to an id an earlier archive already holds details for), instead of the later archive's per-id dict replacing the earlier one. Today the two archives share no id, so the merged state of the current files does not change; without this fix the next archive run could silently drop an entry's `note` held in an older archive.
3. **Run it**: `python scripts/state_archive.py PROJECT_STATE-history-2026-12c.json --write`. Expected: live file about 80 KB; a new read-only archive file listed in `archive_files`.
4. **`docs/superpowers/STATE_TRACKING.md`** "Moving more history out": name the new fields and the active-target exception.

`_reattach_details` already restores every moved field with `setdefault` (a live value wins), so `load_state()` returns the same merged state before and after. Nothing else reads these fields from the raw live file: the only raw reads are the presence-probe text search (which already concatenates archive files) and `_declared_rounds_at`, which reads only `audit_rounds` of the active target from old git blobs.

## Tests (written first, seen red)

In `backend/tests/test_state_archive_split.py`:

- `split()` moves `summary`, `plan_stage`, `code_stage`, `plan_stages`, `code_stages` of an audit-clean `built` live entry into `entry_details.phases[<id>]` and off the live entry; leaves them on a not-clean entry; leaves them on the active target. Same for an `already_shipped` entry (keyed by `name`).
- Round trip: a live file with those fields, split then loaded through `load_state`, equals the original (extends the existing round-trip test's fixture).
- Two archives holding different detail fields for the same id: `load_state` restores both fields (red today: the second dict replaces the first).
- Real files: `load_state()` on the real tree returns the same merged dict before and after step 3 (checked once by a script during the build and recorded in the PR; the existing real-file tests keep pinning size, audit rule and active target).

Sabotage check (code audit): drop one field from the new list → its test goes red; revert the per-field merge → the two-archive test goes red.

## Acceptance

- [ ] Tests above red first, then green; `pytest tests/test_state_archive_split.py tests/test_state_*.py` green on Python 3.11.
- [ ] Live file under 100 KB with room (target ≥ 15 KB free); `python scripts/state.py` exits 0, no drift, same phase/audit table as before.
- [ ] Merged state identical before/after the real run (excluding `archive_files`).
- [ ] Plan audit clean; code audit clean (`audit_rule`) with the sabotage check.
- [ ] PR `Door: one-way (safety rules: audit records)`, labels `door:one-way` + `waiting-merge`.

## Out of scope

The 100 KB limit itself; the failing `test_income_config` on main (pre-existing, not this change); PR #980's own content.
