# STATE-PER-PHASE-FILES: one record file per phase (#1089)

**Phase id:** `STATE-PER-PHASE-FILES` · **Item:** #1089 (scope and acceptance live there) · **Door:** one-way (safety rules: `scripts/state.py` runs the `state-drift` CI check and the audit bookkeeping)
**Ratings:** size:L (about 10 files across scripts, tests, docs, plus a data migration) · complexity:4 (raised from 3: the audit-bookkeeping history walk must keep working across the old and new file layouts; see D5) · P2 (as the item says)

## Problem statement

Every branch edits `docs/superpowers/PROJECT_STATE.json`. Parallel branches conflict on it on every merge, and the 100 KB test catches whichever branch merges last (evidence in #1089: 206 commits since 2026-12-01, 23 of them only archive or trim). No code conflicts; only the ledger does.

## Solution

Each `phases[]` entry and each `already_shipped[]` entry moves to its own JSON file. The fields that every branch sets (`active_phase`, `working_branch`, `updated`, `updated_by`) move to a small file named after the branch. `PROJECT_STATE.json` keeps only the shared, rarely edited fields. `scripts/state.py` assembles the same merged state it uses today, so every probe, the drift exit codes, the rendered table and the audit bookkeeping behave as they do now.

## User stories

1. As an agent on a board branch, I want to add or update my phase's record without touching a file other branches edit, so that merging `main` causes no ledger conflict.
2. As an agent, I want to set my active target without editing a shared field, so that two branches with different targets merge cleanly.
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

**D2. Branch file.** `docs/superpowers/branches/<branch with every "/" replaced by "--">.json` holds `{"branch": "<exact name>", "active_phase": ..., "working_branch": ..., "updated": ..., "updated_by": ...}`. Any of those four keys found there overrides the shared file's value. **Which branch file applies is decided from git, not from the branch name alone** (a branch file travels with the commits, as the shared pointer does today; work often runs on a differently named branch that merged the board branch):
1. The branch files added or modified in `<base>..HEAD` (`git log <base>..HEAD --name-only --format= -- docs/superpowers/branches/`, `<base>` from the existing `_resolve_base_ref`). Exactly one → that file. Several → the one whose name matches the current branch name (below), if exactly one does; otherwise **unresolved**.
2. None in the range → the file named after the current branch, if it exists. The name comes from `git symbolic-ref --quiet --short HEAD`, else `GITHUB_HEAD_REF`, else the refs pointing at HEAD (`git for-each-ref --points-at HEAD --format=%(refname:short) refs/heads refs/remotes`, a leading `<remote>/` removed; exactly one matching file, else none).
3. Otherwise no branch file: the shared values apply. Exception: when no name could be resolved at all in step 2 (detached HEAD, no `GITHUB_HEAD_REF`, no ref at HEAD), branch files exist in the folder and the shared `active_phase` is null, the target is **unresolved** (COULD NOT RUN below), never the unphased path.

**Unresolved is never read as "no target".** When step 1 ends unresolved, or git cannot be asked (no base ref), and the shared `active_phase` is null, the audit-bookkeeping check returns its existing "COULD NOT RUN ... an UNCHECKED bill, not a clean one" warning naming the reason (several branch files in this branch's range, or no git). It does not take the unphased path, so no wrong round verdict is printed. A branch with a **resolved** name, no branch file in its range and no file of that name takes today's unphased path: nothing in its own history points at a target, which is exactly today's meaning of a null pointer. Pinned by tests: (i) attached branch under a different name that merged board branch X (X's branch file in range, undercount) → drift, exit 1, same as on X; (ii) detached HEAD at X's tip → same verdict; (iii) a range with two branch files and neither matching the name → COULD NOT RUN, never "No drift" and never the unphased verdict.
A branch file's own consistency check is against **its own stem**, never against the checkout's name: its `branch` value with every `/` replaced by `--` must equal the file stem; a mismatch is STATE DRIFT (exit 1). Branch files of merged branches stay in `main`; they are keyed by unique branch names and only ever selected by the rules above. Clearing them is a later housekeeping task (out of scope).

**D3. Loader (`load_state`).** It keeps its signature and its output shape. Order of assembly:
1. Read the shared file.
2. Append the record files from `phases/` and `shipped/` (sibling folders of the shared file, sorted per D1) **after** any entries still inline in the shared file. Inline entries keep working, so a branch cut before the migration keeps working after merging `main` (user story 5).
3. Apply the branch-file overrides (D2).
4. Run the existing archive merge and `_reattach_details` unchanged. Archive entries still come first, so the merged order matches today's.

The loader raises STATE DRIFT (exit 1, the same message style as an unreadable archive file) when a record file does not parse, does not hold a single JSON object, lacks its key (`id` / `name`), or its stem does not match D1; and, **after step 4**, when the same id (or name) appears twice in a pool across **every** source (archive files, inline entries, record files). Measured on today's files: no key appears twice in either pool, so this check starts green. Missing folders mean no record files: every existing test that builds a state file in a temporary folder keeps its behaviour.

**D4. Probes on the state file itself.** `probe()` already appends the archive files' text when a probe's `path` is the shared file. It also appends the text of every record file in `phases/` and `shipped/`, so a ledger-reconciliation probe whose pattern now sits in a record file still finds it.

**D5. Audit bookkeeping across both layouts.** `_introducing_commit` finds the commit that introduced the active target's entry by reading old versions of `PROJECT_STATE.json` from git. It changes to read **two paths**: the shared file and the target's record file (path from D1, computed from the target's pool and key). For each commit, the target's declared rounds are read from the record file when that commit has it, else from the shared file's inline lists (today's code). "Absent" now means absent from both. The `git log` that lists candidate commits covers both paths.

Consequences, each pinned by a test:
- A branch that spans the migration commit: the parent has the entry inline, the migration commit has it in a record file. Both carry it, so the migration commit is **not** a boundary and the window does not reset. This is the case that would otherwise silently narrow the check.
- A new-layout entry: the commit that created its record file is the boundary, the same rule as today.
- Moving an entry between `phases/` and `shipped/`, or renaming it, still resets the boundary. This is today's accepted hole, recorded in the round record, and it is not widened.

`_target_identity`, `_pointer_target`, the round parsing, the per-stage cap and the unphased banner do not change; they read the merged state.

**D6. Migration script `scripts/state_split.py`** (stdlib only; dry run by default, `--write` to apply). It moves every inline `phases`/`already_shipped` entry of the shared file into its record file, assigns `seq` continuing from the highest existing one, and moves `active_phase`, `working_branch`, `updated`, `updated_by` into the current branch's file (setting the shared values to `null` / leaving the shared `updated` as the migration date). It is re-runnable: on a later run it moves only entries still inline. When an entry's record file already exists and the same key is also in an archive file (`main` archived the entry after the migration commit), it compares the record with the archive copy: equal (ignoring `seq` and `archived`) → it deletes the record file (the archive keeps the entry, probed as before); different → it refuses with a field diff. When an entry is inline **and** its record file already exists, it compares the two: equal (ignoring `seq`) → the inline copy is dropped; different → it refuses, prints a field-by-field diff (field, inline value, record value), and writes nothing. It never silently prefers either side. It also refuses (exit 1, nothing written) when two entries share a slug. Before writing, it computes `load_state()` on the current files and on the would-be files (in a temporary copy of `docs/superpowers/`) and refuses unless the two merged states are equal after removing the `seq` fields. It then prints the result of running the table render in the copy.

**D7. `scripts/state_archive.py`** keeps moving the shared file's history keys (`decisions`, `open_questions`, `pending_kenneth`, round records, the long `main` text) into archive files. Its entry-moving part is removed. When it sees record files it tells the user to set `"archived": true` on a finished entry instead.

**D8. Size test.** The 100 KB assertion in `backend/tests/test_state_archive_split.py` stays, but now on the shared file only (about 23 KB after the migration, measured from today's key sizes). There is no cap on the record folders.

**D9. Docs.** `docs/superpowers/STATE_TRACKING.md` (layout, branch file, migration script, how to add an entry), the shared file's `_README` field, `AGENTS.md` "Start of every session" (one pointer line), `docs/agents/board.md` step 5 "State file" bullet (the entry becomes a record file; set `active_phase` in the branch file), `docs/agents/ticket-orchestration.md` "Units", `docs/agents/agent-briefs.md` (implementers do not edit audit fields in record files). No edit to `board.md`'s hard limits or door rule, to `.github/`, or to the generated `.agents/skills/` copies. `.claude/hooks/session-start.sh` needs no change unless a ticket finds otherwise (it runs `state.py --brief`); `.github/workflows/pr-evidence.yml` is not edited and its `python scripts/state.py --quiet` keeps working.

**D10. The live migration happens last**, in the final ticket, and is the only commit that touches every entry. The procedure when the ledger changes underneath it (written into `STATE_TRACKING.md`, same text):
- **On the migration branch, when `main` changed `PROJECT_STATE.json` after the migration commit:** before merging, list the branch's own edits to the shared file outside `phases`/`already_shipped` (`git diff <merge-base> HEAD -- docs/superpowers/PROJECT_STATE.json`). Merge `origin/main`; resolve the conflict by taking `main`'s `PROJECT_STATE.json`; re-apply the listed shared-field edits; run `state_split.py --write`. Every entry `main` did not change compares equal and its inline copy is dropped; an entry `main` changed differs from the branch's record file, so the script refuses with the diff. Then copy `main`'s changed fields into the record file (the branch never edits other phases' entries, so `main`'s values are the right ones; the branch's own entry is merged field by field) and re-run until it writes. Nothing is dropped without a diff being shown first.
- **When `main` archived an entry after the migration commit** (`state_archive.py` run on `main`): after the merge the entry is in an archive file and in the branch's record file, which is STATE DRIFT (duplicate, D3). `state_split.py --write` compares them (D6): equal → the record file is removed; different → refusal with the diff, then the record is reconciled by hand and the script re-run. The Board comment announcing the migration PR also asks that `state_archive.py` not move entries on `main` until it merges.
- **On a branch cut before the migration that edited an existing entry E inline:** after merging `main`, E is both inline and in `phases/E.json` (main's copy), which is STATE DRIFT (duplicate). Run `state_split.py --write`: it refuses with the diff between the branch's inline E and main's record; move the branch's changes into the record file and re-run. Its new shared-list items stay in the shared file (the merge keeps them; resolve that file's text conflict as for any merge).
- Pinned by tests: `main` updates entry Y after the migration commit; following the procedure ends with Y's record holding main's update and the branch's own `decisions` item kept. An in-flight branch's edit to E survives the same way. In both, the script's first run refuses with a diff that names the changed field.

## Testing decisions

- Test external behaviour at the existing seam: `load_state()`, `main()` exit codes and output, and `audit_bookkeeping_drift()` against real temporary git repositories, using the `Repo` helper in `backend/tests/test_state_audit_bookkeeping.py`. Prior art: that file and `backend/tests/test_state_archive_split.py`.
- Loader: record files load in seq order after inline entries; archived flag hides the row and keeps the probe (mutating its symbol is drift); duplicate id across inline and file is drift; stem mismatch, unparsable file, file without its key are drift; missing folders are a no-op; branch file overrides the four keys; a branch file whose `branch` value does not match its own stem is drift; `GITHUB_HEAD_REF` is used on a detached HEAD.
- Probe on the state file finds text that lives only in a record file.
- Bookkeeping: (a) entry inline at commit A, migrated to a record file at commit B, round subjects after A: the window starts at A's introduction, not at B (a subjects-reach-round-3 vs declared-1 case must be drift); (b) record file created at commit C: boundary is C; (c) moving a record from `phases/` to `shipped/` resets as today.
- Migration: inline entry equal to its existing record → inline dropped; different → refusal with a field diff, nothing written (two tests).
- Duplicate across archive and record (D3) → drift; `state_split` removes an equal record and refuses with a diff on a different one (two tests).
- Detached HEAD (D2): a ref at HEAD → same verdict as attached; no ref → COULD NOT RUN warning, never the unphased verdict and never "No drift".
- Migration: on a copy of the real files, `state_split.py --write` leaves `state.py --all` output and exit code byte-identical (with colour), and `load_state()` equal after removing `seq`; a second run is a no-op; it refuses on an existing target file and on a slug collision.
- Two branches: in a temporary git repo with the new layout, branch X adds `phases/X.json` and its branch file, branch Y adds `phases/Y.json` and its branch file; both merge into `main` with no conflict, and `load_state()` on the result holds both.
- Sabotage check for the code audit: revert the two-path read in D5; test (a) must go red.

## Out of scope

- Splitting `decisions`, `open_questions`, `pending_kenneth`, `task_backlog` or other shared lists (rarer conflicts; a follow-up if they still hurt).
- Deleting or rewriting existing archive files, or deleting merged branches' branch files.
- Any change to the round-parsing rules, the hard cap, `audit_rule`, `.github/` or the hook's behaviour.

## Tickets (proposed, cut after the plan audit and Kenneth's ok)

1. **Loader, probe text and branch file** (D1–D4, D8 test kept passing): `scripts/state.py` + tests. No data moved. size:M · complexity:3 · P2.
2. **Bookkeeping across both layouts** (D5) + tests (a)–(c). Blocked by 1. size:M · complexity:4 · P2.
3. **Migration script, live migration, archive script, docs** (D6, D7, D9, D10) + migration and two-branch tests. Blocked by 2. size:M · complexity:3 · P2.

## Acceptance (from #1089)

- [ ] `python3 scripts/state.py` and `--all` print the same table before and after the migration and exit with the same code.
- [ ] Two branches that each add or update a different phase merge into `main` with no conflict (the two-branch test).
- [ ] No size cap on the record folders; the session-start brief stays under 2 KB.
- [ ] Typecheck + full tests green; plan audit and code audit clean (`audit_rule`).
