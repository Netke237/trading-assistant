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

## 2. Script `backend/scripts/refresh_seed_lists.py`

`refresh_seeds(*, fetch, yf_sector, force, today) -> {name: outcome}` plus a `main()`.
Reuses `ims.PAGE_URLS`, `PARSERS`, `validate_fetched`, `CHANGE_LIMITS`, `_merge_rows`, `_Ctx`,
`_read_overrides`. No change to `index_membership_service` or `index_lists`.

Per list, independently:
1. Fetch, parse, `validate_fetched`. Any exception → `rejected`, seed untouched.
2. Current = `index_lists.seed_rows(name)` (never the runtime file). Unusable → `rejected`.
3. Same member set → `unchanged`, file not rewritten (a name or sector change alone opens no PR).
4. Adds + removes over `CHANGE_LIMITS[name]` and not `force` → `held`, seed untouched.
5. New rows = `_merge_rows(..., keep_order=False)` (page order, as the app does on a membership
   change). Sector context is built from the three **seeds** and `sector_overrides.csv` only:
   no runtime file, no `retired.csv`. `sp_page` is the S&P page when it passed step 1.
6. `validate_fetched(name, new_rows)`, then write atomically to `index_lists.seed_path(name)` with
   the seed's own header (the S&P seed keeps `symbol,sector,liquidity`). Liquidity of staying
   symbols is kept; new S&P symbols have it empty until the app's volume update.

**Sectors of removed symbols.** `sector_map` also reads the seeds, so dropping a row can drop the
newest stored sector of a symbol someone still holds. After the writes, for every removed symbol
whose old seed row has a known sector and which is in no seed, compare that sector with its row in
`sector_overrides.csv`, both through `NORMALIZE`:
- no row → append it (canonical sector, `source` = `removed-from-seed`, `as_of` = today);
- the row differs → replace that row's `sector`, `source` and `as_of`, and list it in the report
  (the override may be older than a reclassification the seed had already picked up);
- the row agrees → leave it.
All other rows of that file stay byte for byte. `sector_overrides.csv` is a hashed member of
`config/verdict_files.lock.json`: if its test fails after the one-time edit, follow that file's own
procedure, never weaken the check.

**Report** (`--report <path>`, always written): per list status, reason, added, removed, unplaced
rows (sector `Unknown`), new S&P symbols without liquidity; source pages and date; a `Door:` line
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
identical, exit 0 · bad page → that seed untouched, others written, exit 1 · over the limit → held,
and written with `force` · runtime files and `retired.csv` never read or written · removed symbol's
sector appended to overrides, a conflicting row takes the seed's sector, unrelated rows unchanged · report passes `check_pr_evidence` ·
workflow file: has the four months and `workflow_dispatch`, no merge command, no push to `main`.

## 6. Tickets

1. Script, report and tests.
2. One-time refresh of the seeds (and overrides), seed-dependent tests (blocked by 1).
3. Workflow, its test, and `docs/architecture.md` "Index lists" (blocked by 1).

## 7. Door and what stays open after the merge

`Door: one-way` (new workflow under `.github/`; removes rows from committed lists). Kenneth merges.

"One real run started by hand" needs the workflow on `main`, so it happens after the merge. The PR
says `Refs #1101`, not `Closes`, and #1101 stays open until that run is linked.
