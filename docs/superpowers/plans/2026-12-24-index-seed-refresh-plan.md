# INDEX-SEED-REFRESH plan (#1101)

Scope is the body of #1101. This file says how.

## 1. Facts this plan rests on (checked 2026-12-24)

- Preview of the live pages against the committed seeds, with `ims.PARSERS` and `ims.validate_fetched`
  (all three pages pass): S&P 500 517 → 503 rows, 134 changes (limit 20); Nasdaq-100 101 → 101,
  62 changes (limit 12); Dow 30 30 → 30, 8 changes (limit 4).
- Every symbol #1101 names is in the removed set of its list.
- `ims.refresh` cannot be used for seeds: it reads and writes runtime files (`backend/data/index_lists/`).
- `DDOG` and `WDAY` are now S&P 500 members;
  `tests/test_sector_universes.py::test_non_sp500_override_names_never_enter_a_sector_universe`
  asserts they are not.
- Yahoo is not reachable from this cloud session; it is normally reachable from a GitHub runner
  (not verified).
- A PR opened with `GITHUB_TOKEN` gets its `pull_request` runs in an approval-required state
  (GitHub docs, found by web search; not tried here).
- The cells of `config/horizon_verdicts.yaml` hash `app/data/sector_overrides.csv`
  (`config/verdict_files.lock.json`): any edit of it turns all 60 verdicts stale. **Owner decision
  (session chat, 2026-12-24): the seed refresh never edits that file.**

## 2. Script `backend/scripts/refresh_seed_lists.py`

`refresh_seeds(*, fetch, yf_sector, force) -> {name: outcome}` plus a `main()`.
Reuses `ims.PAGE_URLS`, `PARSERS`, `validate_fetched`, `CHANGE_LIMITS`, `_merge_rows`, `_Ctx`,
`_read_overrides`. No change to `index_membership_service` or `index_lists`.

Per list, independently:
1. Fetch, parse, `validate_fetched`. Any exception → `rejected`, membership untouched.
2. Current = `index_lists.seed_rows(name)` (never the runtime file). Unusable → `rejected`.
3. Same member set → `unchanged`, file not rewritten (a name or sector change alone opens no PR; see the sync rule below for runs that do write).
4. Adds + removes over `CHANGE_LIMITS[name]` and not `force` → `held`, membership untouched.
5. New rows = `_merge_rows(..., keep_order=False)` (page order, as the app does on a membership
   change). Sector context is built from the three **seeds** and `sector_overrides.csv` only:
   no runtime file, no `retired.csv`. `sp_page` is the S&P page when it passed step 1.
6. `validate_fetched(name, new_rows)`, then write atomically to `index_lists.seed_path(name)` with
   the seed's own header (the S&P seed keeps `symbol,sector,liquidity`). Liquidity of staying
   symbols is kept; new S&P symbols have it empty until the app's volume update.

**Sector sync and removed symbols.** `sector_map` reads sp500, ndx100, dow30, then
`sector_overrides.csv`; dropping a row hands the answer to the next of these, which may be older.
`sector_overrides.csv` is read and never written (owner decision, section 1). Two rules, both
comparing through `NORMALIZE`, both reported:

1. **Sync.** Only in a run that writes at least one seed for a membership change, and whose S&P
   page passed step 1: every symbol on that page gets the page's sector in each seed row that is
   being kept (also in a list whose membership did not change, which is then rewritten with only
   those sectors changed). A `held` or `rejected` list keeps its rows, order and every other column,
   but the `sector` cell of its existing rows is corrected too (when its current seed is usable);
   its status and exit 1 stay. A run with no membership change anywhere writes nothing.
2. **Removed from sp500, still in ndx100 or dow30** (also when that list is `held` or `rejected`):
   the remaining row takes the dropped row's known sector, so the app's answer does not change.

A symbol in no seed any more gets no override row. Where its dropped row had a known sector, the
report lists it under the first list that dropped it: "without a sector" when the override file has
none, or "differing override" when the file's sector is another one. The first is then answered as
Unknown (unless the app's runtime `retired.csv` has it), the second with the override's sector.

**Report** (`--report <path>`, always written): per list status, reason, added, removed, unplaced
rows (sector `Unknown`), new S&P symbols without liquidity, the two removed-symbol lists above and
why the override file is not edited; source pages and date; a `Door:` line
and an `## Evidence` section so the file can be used as a PR body and passes
`scripts/check_pr_evidence.py`. It also says how to start the checks (section 3).

Exit 0: every list `updated` or `unchanged`. Exit 1: at least one `held` or `rejected` (the other
lists are still written).

## 3. Workflow `.github/workflows/index-seed-refresh.yml`

Kenneth allowed adding this file (session chat, 2026-12-24).

- Triggers: `schedule` `23 5 8 1,4,7,10 *` (8 Jan/Apr/Jul/Oct, after the quarterly index changes
  and the December reconstitution) and `workflow_dispatch` with a boolean `force`, default false,
  for applying a held list after looking at it. The schedule never forces.
- Permissions: `contents: write`, `pull-requests: write`. No secrets beyond `GITHUB_TOKEN`.
- Steps: checkout `main`; Python 3.11; `pip install -r backend/requirements.txt`; run the script;
  put the report in the job summary; if `backend/app/data` changed, commit on a new branch
  `bot/index-seed-refresh-<run_id>`, push it, `gh pr create --base main --body-file <report>` and
  label the PR `waiting-merge` and `door:one-way` (so the board watch messages Kenneth). Last step
  fails the run when the script exited non-zero, so a held or rejected list is noticed even when no
  PR was opened. It never pushes to `main` and has no merge step.
- **How the required checks start:** Kenneth clicks "Approve workflows to run" on the PR (close and
  reopen does the same if the button is missing). No personal access token.
- **Who merges:** Kenneth. No agent merges it (`board.md`: only your own PR).
- **One repository setting**, Kenneth's to turn on: Settings → Actions → General → "Allow GitHub
  Actions to create and approve pull requests". Without it `gh pr create` fails, the run is red and
  the pushed branch is still there.

## 4. One-time refresh

Run the script locally with `--force` (all three lists exceed their limits; the person reviewing the
PR is the check the limit asks for). The PR lists every added and removed symbol and every unplaced
row. No sector is typed in by hand.

Seed-dependent tests are fixed where the new membership breaks them: the override test stops naming
companies that can join the S&P 500 and asserts that the override file holds some non-members.

## 5. Tests (`backend/tests/test_refresh_seed_lists.py`, no network, temp seed directory)

changed list → new seed, correct added/removed, header kept, liquidity kept · unchanged → file bytes
identical, exit 0 · bad page → that membership untouched, others written, exit 1 · over the limit → held,
and written with `force` · runtime files and `retired.csv` never read or written · sync updates kept
seed rows from the S&P page (including a list with unchanged membership) · no
membership change writes nothing, sectors included · symbol leaving sp500 but staying in ndx100 keeps
its sector (ndx100 changed, unchanged and held) · a held list gets corrected sector cells, so a later
forced run cannot bring an old sector back · `sector_overrides.csv` bytes unchanged by a refresh with
removals and sector corrections (owner decision) · removed symbols without a sector or with a
differing override are reported · report says why the override file is not edited · report passes
`check_pr_evidence` · workflow file: has the four months and `workflow_dispatch`, no merge command,
no push to `main`.

## 6. Tickets

1. Script, report and tests.
2. One-time refresh of the seeds, seed-dependent tests (blocked by 1).
3. Workflow, its test, and `docs/architecture.md` "Index lists" (blocked by 1).

## 7. Door and what stays open after the merge

`Door: one-way` (new workflow under `.github/`; removes rows from committed lists). Kenneth merges.

"One real run started by hand" needs the workflow on `main`, so it happens after the merge. The PR
says `Refs #1101`, not `Closes`, and #1101 stays open until that run is linked.
