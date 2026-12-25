# STATE-PER-PHASE-FILES: one record file per phase (#1089)

**Phase id:** `STATE-PER-PHASE-FILES` · **Item:** #1089 (scope and acceptance live there) · **Door:** one-way (safety rules: `scripts/state.py` runs the `state-drift` CI check and the audit bookkeeping)
**Ratings:** size:L (about 10 files across scripts, tests, docs, plus a data migration) · complexity:4 (the audit-bookkeeping history walk must keep working across the old and new file layouts; see D5) · P2 (as the item says)
**Revision:** simplified on Kenneth's instruction (chat, 2026-12-24) after plan round 4; D6 and D10 rewritten after round 5. The per-branch pointer file is gone: every finding of rounds 2 to 4 but one came from it. `active_phase` and `working_branch` stay in the shared file. Decision numbers are kept, so D2 now records that choice.

## Problem statement

Every branch edits `docs/superpowers/PROJECT_STATE.json`. Parallel branches conflict on it on every merge, and the 100 KB test catches whichever branch merges last (evidence in #1089: 206 commits since 2026-12-01, 23 of them only archive or trim). No code conflicts; only the ledger does.

## Solution

Each `phases[]` entry and each `already_shipped[]` entry moves to its own JSON file. `PROJECT_STATE.json` keeps every other field, including `active_phase`, `working_branch`, `updated` and `updated_by`. `scripts/state.py` assembles the same merged state it uses today, so every probe, the drift exit codes, the rendered table and the audit bookkeeping behave as they do now.

## User stories

1. As an agent on a board branch, I want to add or update my phase's record without touching a file other branches edit, so that merging `main` causes no conflict in the records.
2. As an agent, I want the active target to work exactly as today (one shared field that git merges), so that the audit bookkeeping needs no new rule to find it.
3. As Kenneth, I want `python3 scripts/state.py` and `--all` to print the same table and exit code before and after the migration, so that I can trust nothing was lost.
4. As Kenneth, I want the audit bookkeeping check (rounds in commit subjects vs declared `audit_rounds`, the per-stage hard cap) to keep firing exactly as today, including on a branch whose history spans the migration commit, so that the safety rule is not weakened.
5. As an agent on a branch cut before the migration, I want my inline entry in `PROJECT_STATE.json` to keep working after I merge `main`, and a script that moves it into its own file, so that I am not blocked.
6. As an agent, I want a malformed, misnamed or duplicated record file to be reported as STATE DRIFT (exit 1), not silently skipped, so that a typo cannot switch a probe off.
7. As Kenneth, I want the session-start brief to stay under 2 KB.
8. As an agent, I want finished entries to stay readable and probed while the table hides them, the way archive files do today.

## Implementation decisions

**D1. Layout.**
- `docs/superpowers/phases/<ID>.json`: one `phases[]` entry, the same fields as today. The file stem must equal the entry's `id`.
- `docs/superpowers/shipped/<SLUG>.json`: one `already_shipped[]` entry. The stem must equal `slug(name)`, where `slug` replaces every run of characters outside `[A-Za-z0-9._-]` with `-`, strips leading and trailing `-`, and cuts to 100 characters. Two entries with the same slug are an error at migration time, and a drift later.
- Each record file carries one extra integer field, `seq`. The loader orders entries by `(seq, id-or-name)`. Migration numbers today's entries 1..N in their current order. A new entry takes `max(seq) + 1`; two branches that pick the same number do not conflict in git, and the tie breaks by id.
- An optional `"archived": true` in a record file puts that entry in the `_archived` set: the table hides its row unless `--all` is given, and every probe still runs. This replaces moving finished entries into archive files.
- The existing `archive_files` and their merge stay exactly as they are and stay readable. No existing archive file is rewritten.

**D2. The active target stays shared.** `active_phase`, `working_branch`, `updated` and `updated_by` stay in `PROJECT_STATE.json` with today's meaning. No branch file, no new way to resolve the target; `_pointer_target` and `_target_identity` are not touched.
- **Accepted cost:** two branches that both set these fields still conflict on those lines. The rule, written into `STATE_TRACKING.md`: while merging `main` into your branch, keep **your own** `active_phase` and `working_branch`. This is what branches do today.
- To make that conflict rarer, `updated` and `updated_by` need changing only when a shared field other than the pointer changes. A record change alone does not need them.
- `main` keeps showing the pointer of the last merged branch, as today.

**D3. Loader (`load_state`).** It keeps its signature and its output shape. Order of assembly:
1. Read the shared file.
2. Append the record files from `phases/` and `shipped/` (sibling folders of the shared file, sorted per D1) **after** any entries still inline in the shared file. Inline entries keep working, so a branch cut before the migration keeps working after merging `main` (user story 5).
3. Run the existing archive merge and `_reattach_details` unchanged. Archive entries still come first, so the merged order matches today's.

The loader raises STATE DRIFT (exit 1, the same message style as an unreadable archive file) when a record file does not parse, does not hold a single JSON object, lacks its key (`id` / `name`), or its stem does not match D1; and, **after step 3**, when the same id (or name) appears twice in a pool across **every** source (archive files, inline entries, record files). Measured on today's files: no key appears twice in either pool, so this check starts green. Missing folders mean no record files: every existing test that builds a state file in a temporary folder keeps its behaviour.

**D4. Probes on the state file itself.** `probe()` already appends the archive files' text when a probe's `path` is the shared file. It also appends the text of every record file in `phases/` and `shipped/`, so a ledger-reconciliation probe whose pattern now sits in a record file still finds it.

**D5. Audit bookkeeping across both layouts.** `_introducing_commit` finds the commit that introduced the active target's entry by reading old versions of `PROJECT_STATE.json` from git. It changes to read **two paths**: the shared file and the target's record file (path from D1, computed from the target's pool and key). For each commit, the target's declared rounds are read from the record file when that commit has it, else from the shared file's inline lists (today's code). "Absent" now means absent from both. The `git log` that lists candidate commits covers both paths.

Consequences, each pinned by a test:
- A branch that spans the migration commit: the parent has the entry inline, the migration commit has it in a record file. Both carry it, so the migration commit is **not** a boundary and the window does not reset. This is the case that would otherwise silently narrow the check.
- A new-layout entry: the commit that created its record file is the boundary, the same rule as today.
- Moving an entry between `phases/` and `shipped/`, or renaming it, still resets the boundary. This is today's accepted hole, recorded in the round record, and it is not widened.

`_target_identity`, `_pointer_target`, the round parsing, the per-stage cap and the unphased banner do not change; they read the merged state.

**D6. Migration script `scripts/state_split.py`** (stdlib only; dry run by default, `--write` to apply). It does one thing: it moves every inline `phases`/`already_shipped` entry of the shared file into a new record file, with `seq` continuing from the highest existing one (from 1 when there are none). The two lists stay in the shared file, empty; nothing else in it changes. With no inline entry it is a no-op.
- **It never overwrites, deletes, compares or merges copies.** It refuses (exit 1, nothing written, the entries named) when an inline entry's key already exists in a record file or an archive file, when an entry has no key, or when two entries map to the same file name (compared without letter case, because Windows does not tell them apart). The way out of a refusal is D10, never a flag.
- **Check before writing:** it builds the result in a temporary copy of `docs/superpowers/` and calls `load_state()` before and after. Both must load. The two pools must be equal as a map of key to entry, ignoring `seq` and list order, and every other field must be equal. Order is ignored because an entry added inline later sorts before the record files (D3) and after them once moved.
- **First run only (no record file exists yet):** the list order must also be equal, and `state.py --all` must print byte-identical output with the same exit code.

**D7. `scripts/state_archive.py`** keeps moving the shared file's history keys (`decisions`, `open_questions`, `pending_kenneth`, round records, the long `main` text) into archive files. Its entry-moving part is removed. When it sees record files it tells the user to set `"archived": true` on a finished entry instead.

**D8. Size test.** The 100 KB assertion in `backend/tests/test_state_archive_split.py` stays, but now on the shared file only (about 23 KB after the migration, measured from today's key sizes). There is no cap on the record folders. The same test also looks for the active entry in the raw shared file; it changes to look in the merged state among the entries that are not archived.

**D9. Docs.** `docs/superpowers/STATE_TRACKING.md` (layout, migration script, how to add an entry, the merge rule in D2), the shared file's `_README` field, `AGENTS.md` "Start of every session" (one pointer line), `docs/agents/board.md` step 5 "State file" bullet (the entry becomes a record file; `active_phase` is set in the shared file as today), `docs/agents/ticket-orchestration.md` "Units", `docs/agents/agent-briefs.md` (implementers do not edit audit fields in record files). `STATE_TRACKING.md` also says that "the phase entry in `PROJECT_STATE.json`" in any other document means the entry's record file once it has one. No edit to `board.md`'s hard limits or door rule, to `.github/`, or to the generated `.agents/skills/` copies. `.claude/hooks/session-start.sh` needs no change unless a ticket finds otherwise (it runs `state.py --brief`); `.github/workflows/pr-evidence.yml` is not edited and its `python scripts/state.py --quiet` keeps working.

**D10. The live migration happens last**, in the final ticket, and is the only commit that touches every entry. The procedure when the ledger changes underneath it (written into `STATE_TRACKING.md`, same text):
- **Rule for both cases:** never finish a merge with an entry in two places. Take `main`'s `PROJECT_STATE.json` as the base, then put your own changes back. Finish it all in the **merge commit itself**: an entry missing from that commit and restored in a later one would reset the D5 boundary.
- **Case 1: on the migration branch, `main` changed the ledger after the migration commit. Redo the migration; do not patch it.** No record file is edited by hand on this branch, except the branch's own entry, so every other record file can be generated again.
  1. Before merging, list the branch's own edits to the shared file outside the two lists: `git diff $(git merge-base HEAD origin/main) HEAD -- docs/superpowers/PROJECT_STATE.json`.
  2. `git merge --no-commit origin/main`. Keep a copy of the branch's own record file outside the repo. Take `main`'s file: `git checkout origin/main -- docs/superpowers/PROJECT_STATE.json`.
  3. Remove all record files (`git rm -r docs/superpowers/phases docs/superpowers/shipped`). Put the branch's own entry back **inline** in `phases` (without `seq`; it replaces `main`'s copy if there is one) and re-apply the edits listed in step 1, including the pointer.
  4. Run `state_split.py --write`. It is a first run again, so the full D6 check applies. Run `state.py`, then commit the merge.
  - An entry that `main` changed, added or archived needs nothing extra: it comes from `main`'s own files.
- **Case 2: on any other branch cut before the migration, when it merges `main` after the migration landed.** The merge always conflicts in the shared file, because the lists are now empty there.
  1. Before merging, list the branch's own changes to the ledger, **entries included**: `git diff $(git merge-base HEAD origin/main) HEAD -- docs/superpowers/PROJECT_STATE.json docs/superpowers/archive`. Entries it did not change are not its business.
  2. `git merge --no-commit origin/main`. Take `main`'s file (same command as case 1) and re-apply the branch's edits outside the two lists, including its pointer.
  3. **An existing entry the branch changed:** edit `main`'s record file. Write only the fields the branch changed. For a list both sides added to, keep the items of both; for a single value both sides changed, decide by hand. If `main` archived the entry and there is no record file, `main`'s copy stands: drop yours, or correct that archive entry if yours holds something new.
  4. **An entry the branch moved into an archive file:** take it out of that archive file again, apply step 3 to the record file, and set `"archived": true` there.
  5. **An entry the branch added:** put it inline in `phases` or `already_shipped` and run `state_split.py --write`.
  6. Run `state.py`: it shows the same drift as before the merge, if there was any, and none that is new. Check that every item of the step 1 list is in the result, then commit the merge.
- A forgotten step that leaves an entry in two places is STATE DRIFT (D3), never silent.
- Pinned by tests on real temporary git repositories, following the steps exactly. Case 1: `main` updates Y, adds Z and archives W after the migration commit; the result holds all three, the branch's own entry and its `decisions` item, and `load_state()` equals `main`'s state plus the branch's own changes. Case 2: the branch edited E and added N while `main` updated Y's record; the result holds all of it and Y is `main`'s. In both, an undercount that was drift before the merge is still drift after it.

## Testing decisions

- Test external behaviour at the existing seam: `load_state()`, `main()` exit codes and output, and `audit_bookkeeping_drift()` against real temporary git repositories, using the `Repo` helper in `backend/tests/test_state_audit_bookkeeping.py`. Prior art: that file and `backend/tests/test_state_archive_split.py`.
- Loader: record files load in seq order after inline entries; archived flag hides the row and keeps the probe (mutating its symbol is drift); duplicate id across inline and file is drift; stem mismatch, unparsable file, file without its key are drift; missing folders are a no-op.
- Probe on the state file finds text that lives only in a record file.
- Bookkeeping: (a) entry inline at commit A, migrated to a record file at commit B, round subjects after A: the window starts at A's introduction, not at B (a subjects-reach-round-3 vs declared-1 case must be drift); (b) record file created at commit C: boundary is C; (c) moving a record from `phases/` to `shipped/` resets as today.
- Script refusals (D6): inline key also in a record file, inline key also in an archive file, missing key, two names that differ only by letter case or map to one slug; each exits 1 and writes nothing. Duplicate across archive and record is drift in the loader (D3).
- Script, later run: one inline entry next to existing record files is moved, although its position in the list changes.
- Active target (D2): the existing pointer tests in `test_state_audit_bookkeeping.py` stay unchanged and pass when the target's entry is in a record file: undercount, hard cap, pointer resolving to nothing, null pointer.
- Migration: on a copy of the real files, `state_split.py --write` leaves `state.py --all` output and exit code byte-identical (with colour), and `load_state()` equal after removing `seq`; a second run is a no-op.
- Two branches: in a temporary git repo with the new layout, branch X adds `phases/X.json`, branch Y updates `phases/Y.json`, neither touches the shared file; both merge into `main` with no conflict, and `load_state()` on the result holds both.
- Two branches that also set `active_phase`: the merge conflicts only in `PROJECT_STATE.json`, never in a record file; after keeping the branch's own pointer, the bookkeeping verdict equals the one before the merge.
- Sabotage check for the code audit: revert the two-path read in D5; tests (b) and (c) must go red. Read the record file without the shared-file fallback; test (a) must go red. (Corrected in the build: a full revert alone leaves (a) green, because the old code never sees the migration commit as a boundary.)

## Out of scope

- Moving `active_phase`, `working_branch`, `updated` or `updated_by` out of the shared file (tried in rounds 1 to 4, dropped; see D2).
- Splitting `decisions`, `open_questions`, `pending_kenneth`, `task_backlog` or other shared lists (rarer conflicts; a follow-up if they still hurt).
- Deleting or rewriting existing archive files.
- Any change to the round-parsing rules, the hard cap, `audit_rule`, `.github/` or the hook's behaviour.

## Tickets (#1112, #1113, #1114)

1. **Loader and probe text** (D1, D3, D4, D8 test kept passing): `scripts/state.py` + tests. No data moved. size:M · complexity:3 · P2.
2. **Bookkeeping across both layouts** (D5) + tests (a)–(c). Blocked by 1. size:M · complexity:4 · P2.
3. **Migration script, live migration, archive script, docs** (D6, D7, D9, D10) + migration, D10 case 1 and case 2, and two-branch tests. Blocked by 2. size:L · complexity:4 · P2 (re-estimated when the ticket was cut).

## Acceptance (from #1089)

- [ ] `python3 scripts/state.py` and `--all` print the same table before and after the migration and exit with the same code.
- [ ] Two branches that each add or update a different phase merge into `main` with no conflict in the records (the two-branch tests). If both also set `active_phase`, those few shared lines can still conflict (D2).
- [ ] No size cap on the record folders; the session-start brief stays under 2 KB.
- [ ] Typecheck + full tests green; plan audit and code audit clean (`audit_rule`).
