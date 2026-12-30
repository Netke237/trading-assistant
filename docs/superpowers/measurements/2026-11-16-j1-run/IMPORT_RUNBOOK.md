# J1 import run-book (mini PC) — #736

The commands Kenneth runs on the mini PC to bring the 12 published J1 reports into
`backend/config/horizon_verdicts.yaml`. Plan: `docs/superpowers/plans/2026-12-24-stocks-horizon-t2-import-plan.md`.
Windows PowerShell, Python 3.11. Each `import_tuning_report.py` command below is one line, and
`backend/tests/test_import_runbook.py` parses every one with the importer's real argument parser.

**Stop on any difference from what a step expects.** Copy the output and send it to a Claude session or the
#736 thread; do not work around a refusal, and never edit `backend/config/rebind_audits.yaml` by hand.

## 0. Set the paths (once per PowerShell window)

```powershell
$Repo   = "C:\path\to\trading-assistant"            # your checkout of the repo: change this line
$Py     = "$Repo\backend\.venv\Scripts\python.exe"
$Run    = "$Repo\docs\superpowers\measurements\2026-11-16-j1-run"
$Pinned = "C:\bamendjou-tuning\code"                 # the J1 pinned worktree (d15620d8)
$Bars   = "C:\bamendjou-tuning\bars-2026-11-13"      # the J1 frozen bars (read-only)
Set-Location $Repo
& $Py --version                                      # expect: Python 3.11.x
```

## 1. A clean, current checkout

```powershell
git fetch origin
git switch main
git pull --ff-only
git status --porcelain                               # expect: no output
git ls-files --eol "docs/superpowers/measurements/2026-11-16-j1-run/*/tuning_summary.json"
```

Expect 12 lines, each starting `i/lf    w/lf`. If any line shows `w/crlf`, Git rewrote line endings in your
checkout. The rebind then matches 0 cells, because the audit lists the reports' committed bytes. Fix it,
then run this step again. **`git reset --hard` throws away uncommitted changes**: run it only after
`git status --porcelain` above printed nothing.

```powershell
git config core.autocrlf false
git rm -r -q --cached docs/superpowers/measurements/2026-11-16-j1-run
git reset -q --hard
```

## 2. The pinned worktree

```powershell
git -C $Pinned rev-parse HEAD                        # expect: the same sha as the next line
Get-Content "$Run\PINNED_COMMIT.txt"
git -C $Pinned status --porcelain                    # expect: no output
```

The frozen bars are verified by the importer itself in step 3, file by file: each file's sha256 against
`export-bars-2026-11-13.sha256.csv` and the manifest, no missing or extra file, and the count against the
manifest. It refuses before writing anything if one differs, so there is no separate bars command. It also
re-checks the worktree.

## 3. Import the 12 reports, with the universe derived on the frozen bars

```powershell
git switch -c import/j1-verdicts
Get-ChildItem "$Run\*\tuning_summary.json" | ForEach-Object { $rel = "docs/superpowers/measurements/2026-11-16-j1-run/$($_.Directory.Name)/tuning_summary.json"; & $Py backend\scripts\import_tuning_report.py --summary $_.FullName --manifest "$Run\export-manifest.json" --pinned-commit "$Run\PINNED_COMMIT.txt" --repo . --report-path $rel --derive-universe --pinned-worktree $Pinned --bars-dir $Bars --bars-hashes "$Run\export-bars-2026-11-13.sha256.csv" --symbols-file "$Run\symbols.txt"; if ($LASTEXITCODE -ne 0) { throw "import refused: $rel" } }
```

Expect 12 times `imported 5 cells into ...` and `derivation report: ...`, with no `refused:` line. A
`refused:` line stops the loop; send its text. The derivation re-runs for every report, so allow a few
minutes each.

Check the result:

```powershell
& $Py -c "import sys, yaml, collections; sys.path.insert(0, 'backend'); from pathlib import Path; from app.services import horizon_verdicts as hv; c = yaml.safe_load(open('backend/config/horizon_verdicts.yaml'))['cells']; print(len(c), collections.Counter(hv.cell_verdict(x['strategy'], x['direction'], x['horizon'], root=Path('backend'), verdicts_path=Path('backend/config/horizon_verdicts.yaml')).reason for x in c))"
```

Expect: `60 Counter({'stale_evidence': 30, 'bearish_blocked_p0b': 30})`. Stale is right at this point:
`app/data/index_lists.py` did not exist at the J1 commit, so it is recorded as `absent`.

Commit the import. The rebind refuses to run on a checkout with uncommitted changes.

```powershell
git add backend/config/horizon_verdicts.yaml docs/superpowers/measurements/2026-11-16-j1-run
git commit -m "data(verdicts): import the 12 J1 reports with the derived universe (#736)"
git status --porcelain                               # expect: no output
```

## 4. Rebind (Kenneth's OK step)

This re-stamps the 60 J1 cells against today's code, under the audit that found no code change since
`d15620d8` alters a J1 result. The entry `j1-d15620d8-b25570c5` in `backend/config/rebind_audits.yaml`
names exactly what was checked.

```powershell
& $Py backend\scripts\import_tuning_report.py --rebind --audit j1-d15620d8-b25570c5 --repo .
```

Expect `re-bound 60 cells in ...` and **no** `left as it is` line. Then run the check command from step 3
again. Expect: `60 Counter({'passes_bar_not_adopted': 19, 'fails_bar': 11, 'bearish_blocked_p0b': 30})`.

If it refuses:

- `differs from the audited end commit` or `member set differs`: a verdict input changed on `main` after
  `b25570c5`. **Stop.** That change was never audited; a new range needs its own audited entry.
- `0 cells matched`: the summaries' bytes differ from the audited ones (line endings). Go back to step 1.
- `not clean`: commit or remove the change `git status` shows, then run step 4 again.

## 5. The chance count

```powershell
& $Py -c "import json, glob; c = [json.load(open(f))['chance_count'] for f in glob.glob(r'$Run\*\tuning_summary.json')]; print(sum(x['bullish_cells_evaluated'] for x in c), sum(x['bullish_cells_passed'] for x in c), sum(x['expected_by_chance'] for x in c))"
```

Expect `30 19 0.375`: 30 Bullish cells evaluated, 19 passed, about 0.4 expected to pass by chance alone.

## 6. Commit, push, open the PR

```powershell
git add backend/config/horizon_verdicts.yaml
git commit -m "data(verdicts): rebind the J1 cells under audit j1-d15620d8-b25570c5 (#736)"
git push -u origin import/j1-verdicts
```

Open a pull request from `import/j1-verdicts`, or ask a Claude session to write it. Put the counts from
steps 3, 4 and 5 in the body. It is a one-way change (it decides which cells can be adopted), so you
merge it yourself.

## 7. After the merge

Done on 2026-12-24: PR #1097 (`2074fa5d`). The 19 passing Bullish horizons show as "passes, not adopted" in the app (16 are adoptable today; the 3 `mean_reversion_multi` cells are refused with `params_not_applied` since PR #1104, tracked in #1109). Adopting a cell is your action
in the app and is not part of this run-book. #188 (Stocks search profiles) can start once you adopt cells and answer its `needs-kenneth` questions.

How to adopt, and what the run taught for the next import:
`docs/superpowers/handoffs/2026-12-25-j1-import-and-adopt.md`.
