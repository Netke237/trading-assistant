# STOCKS-HORIZON-T3 scorer research on the mini PC: run-book

Phase `STOCKS-HORIZON-T3` (board item #117), ticket 08 (#751). This is how Kenneth runs the scorer research script (`backend\scripts\scorer_research.py`) on the Windows mini PC. **Nothing in the build phase runs it on real data.** Every command below is Windows PowerShell 5.1 (`python`, backtick continuation, no `&&`). Paths are examples: choose them once and keep them for the whole run.

## Needs Kenneth

1. **Run the mini-PC steps 1 to 3** (check the code, build the signals, build the report). About half a day of computer time, mostly unattended. Then read `report.md` (step 4).
2. **Approve the freeze** (step 6): you edit two fields in the freeze file by hand. The script never approves anything. Until you do, the holdout stays sealed.
3. **Run the holdout once** (step 7). One run, one look, no repeat.

Ticket 09 (the ranking-versus-filter policy) is not part of this run-book: it waits for the J1 report (#115) and for T2-4 adoption, and then for the holdout result from step 7.

## What this run answers

Does the stock scorer's price-derived score (`score_stock`, `scoring_mode="stock"`) discriminate forward outcomes, separately for Swing and Position and for Bullish and Bearish, and would a different weighting of its four rules do better on data nobody has looked at? Method, data, splits, statistics and decision rules are fixed in the approved protocol `docs/superpowers/plans/2026-12-01-stocks-horizon-t3-protocol.md` (decision `STOCKS-HORIZON-T3-PROTOCOL-2026-12-01`); the build plan is `docs/superpowers/plans/2026-12-01-stocks-horizon-t3-research-script-plan.md`. **Live weights stay unchanged under every outcome.** A negative or inconclusive answer is a result, and is published as prominently as a positive one.

## Limits (read before you read any number)

* **Survivorship:** today's S&P 500 and NDX 100 constituents only, no delisted names. The oldest data, which is the holdout, is the most affected. The rank-based, within-month statistics reduce this but do not remove it.
* **Caps are not replayed:** only the price-derived raw score band (PASS at least 55, CAUTION at least 35, REJECT below) is measured. The pullback, confidence, regime and fundamentals caps, the earnings and IV gates and the per-symbol backtest gate are not replayed, so nothing here describes the final live status of a stock.
* **The holdout is older** than the training data (about 2010 to 2016) and comes from a different market regime.
* Also: `adj_factor` risk in the bars (unquantified); net R and forward returns are shown beside the decision metrics and never decide anything.

## Prerequisites

| What | Example |
|---|---|
| Frozen export (made by `export_tuning_bars.py`, has `manifest.json` and one `<SYMBOL>_candles.json` per symbol). The J1 export can be reused; it must not change. | `C:\bamendjou-tuning\bars-2026-11-13` |
| Python 3.11 (the repo venv). **Not 3.12**: 3.12 changes float summation and can change the numbers. | `C:\GitHub\trading-assistant\backend\.venv\Scripts\python.exe` |
| This branch or its merge commit, checked out as a git worktree at ONE commit | `C:\bamendjou-t3\code` |
| Run root (signals, reports, freeze) | `C:\bamendjou-t3\run` |

Rules for the whole run:

* **Do not edit any file under `backend\` between the steps**, and do not pull, merge or check out another commit in the pinned worktree. The `code_sha256` pins the research package, this script, and the replay dependencies (`stock_scorer.py`, `signal_confidence.py`, `scoring_rules.yaml`, `stock_scan.py`, `config_loader.py`, `horizon_tuning\gates.py`, the universe-exclusion code and config, `strategy_params.yaml`). Any change voids the run: signals and report must be rebuilt and the freeze approved again.
* Work from the **pinned worktree**, not from the development checkout, which keeps moving. Documents under `docs\` are not hashed; committing the results (step 8) is safe.
* Do not run it while the nightly OHLCV ingestion or a MEAS isolated day is running: the signal build saturates the CPUs. (Same quiet-window rule as the J1 run-book, section 4.)
* Never run it in an agent session or on the development machine.

Setup (PowerShell):

```powershell
$Py   = "C:\GitHub\trading-assistant\backend\.venv\Scripts\python.exe"
$Bars = "C:\bamendjou-tuning\bars-2026-11-13"
$Code = "C:\bamendjou-t3\code"
$Run  = "C:\bamendjou-t3\run"
$env:PYTHONUTF8 = "1"
& $Py --version                      # must print Python 3.11.x; stop otherwise
New-Item -ItemType Directory -Force -Path $Run | Out-Null

# once: the pinned worktree at the commit Kenneth chose (the merge commit of ticket 08)
Set-Location "C:\GitHub\trading-assistant"
git fetch origin
git worktree add --detach $Code <COMMIT-SHA>
Set-Location $Code
git rev-parse HEAD | Set-Content "$Run\PINNED_COMMIT.txt"
```

## Step 1. Check the code identity

```powershell
Set-Location $Code
& $Py backend\scripts\scorer_research.py code-hash | Tee-Object "$Run\code-hash-1.txt"
```

It prints `code_sha256: <64 hex>` and the sha256 of every covered file. Write the first line down: **this value must appear unchanged in every artefact** (`signals_manifest.json` under `provenance`, `result.json`, `selection.json`, the freeze file, `holdout_result.json`). Run it again before step 3, step 5 and step 7; if it differs, something changed in `backend\` (stop and read the troubleshooting table). The values are LF-normalised, so they are equal on any machine with the same commit; compare with the development machine's value if in doubt.

Run time: a second.

## Step 2. Build the signals, holdout file included but sealed

**Order matters.** The freeze (step 5) needs the holdout signal file's hash, which exists only if the signals are built **with** `--build-holdout`. A build without it is enough for `report` but is **not enough for the freeze**: you would have to rebuild everything. So build with the flag from the start. The holdout file is built and hashed here; **nobody opens it** until step 7, and no command other than `holdout` reads it.

```powershell
Set-Location $Code
$Workers = [Math]::Max(1, [Environment]::ProcessorCount - 1)
& $Py -u backend\scripts\scorer_research.py build-signals `
  --bars-dir $Bars --out "$Run\signals" --build-holdout --workers $Workers
$LASTEXITCODE                         # 0 = done, 2 = refused
```

`--out` must not exist; the script creates it. Progress goes to the screen as `n/total symbols` every few seconds.

When it finishes it prints the signals manifest path, the signal rows per segment (TRAIN, VALIDATION, RECENT, HOLDOUT) and says that the HOLDOUT file was built and must not be opened. Files in `$Run\signals`:

* `signals_manifest.json`, `signals_train.jsonl.gz`, `signals_validation.jsonl.gz`, `signals_recent.jsonl.gz`
* `holdout\signals_holdout.jsonl.gz` (**sealed: do not open, copy, unzip, or load it in any tool**)

Run time (an estimate, not yet measured on the real export): one `score_stock` call takes about 1.8 ms. The worst case is about four passes (two horizons by two directions) over every bar of every symbol, so for roughly 600 symbols of 4,000 bars it is about 9.6 million calls, **hours on one process** (about 5 hours single process). Use `--workers` = cores minus 1 as above; the result is byte-identical to a single-process build, and if it is interrupted, treat the half-written `--out` as unusable and start again into a new one. Leave the machine alone while it runs.

Save the signals manifest's sha256 for the hand-back:

```powershell
Get-FileHash -Algorithm SHA256 "$Run\signals\signals_manifest.json" | Tee-Object "$Run\signals_manifest.sha256.txt"
```

## Step 3. Build the report (TRAIN, VALIDATION, RECENT only)

```powershell
& $Py -u backend\scripts\scorer_research.py report `
  --signals-dir "$Run\signals" --out "$Run\report"
$LASTEXITCODE
```

Leave `--resamples` out: the default is the protocol's 2000. If a banner says "NOT protocol-conformant" you passed a smaller value: delete nothing, start again without it into a new `--out`.

It runs Stage A (the live weights measured on TRAIN, VALIDATION and RECENT) and Stage B (286 candidate re-weightings per horizon, selected on TRAIN and VALIDATION). It **cannot** open the holdout file. Output in `$Run\report`:

* `report.md` (read this)
* `selection.json` (the selected weights per horizon, or "no change")
* `result.json` (every number, for the record)

and, on the screen, the selection summary per horizon: `no change (<reason>)` or `weights trend=... pullback=... trigger=... vol=...`.

Run time (estimate): the bootstrap is the slow part. A cell with about 20,000 signals takes about 40 seconds at 2000 resamples, and Stage A has 12 cell-segments with several intervals each, so budget **an hour or more** with no screen output in between. That is normal.

## Step 4. Read the report

Open `$Run\report\report.md`. Read in this order:

1. **Stage B selection summary:** per horizon either "selected" (with the weights and the validation objective J, next to the live J) or "no change" with the reason. "No change" is the expected, honest outcome whenever the data do not support a better weighting.
2. **Limits and Universe:** the survivorship label, the excluded names (both exclusion scopes), names missing from the export, names too short to score.
3. **Segments:** the protocol dates and the first and last signal date actually found. HOLDOUT shows as sealed.
4. **Stage A tables per segment:** per horizon and direction: the within-month IC (Spearman rank correlation of score and gross barrier R, mean over qualifying months) with its 95% interval, the quintile means, the PASS minus REJECT band spread, and the secondary figures.

How to read the classes (`Class` column; only the **holdout** classes of step 7 count, those in this report are descriptive):

| Class | Plain meaning |
|---|---|
| **DISCRIMINATES** | The lower end of the 95% interval of the IC is above 0 (and survives the Holm correction): higher scores really went with better outcomes. |
| **NO EVIDENCE** | The interval contains 0: the score cannot be told apart from noise in this cell. |
| **INVERTED** | The upper end is below 0: higher scores went with worse outcomes. |
| **INCONCLUSIVE** | Fewer than 300 decisive signals or fewer than 36 qualifying months: too little data to say anything. Never a rescue: the segment is not extended. |

"Worth taking to ticket 09" appears only in the holdout report: a selected re-weighting must beat the live weights on the holdout (paired difference of J, interval above 0 after Holm over the two horizons) **and** must not significantly hurt either direction. Otherwise the answer is "no change". The ranking-versus-filter choice itself stays Kenneth's.

Gross barrier R is the decision metric; net R (0.2% per leg) and the forward return in ATR are shown beside it and never decide.

## Step 5. Draft the freeze

```powershell
& $Py -u backend\scripts\scorer_research.py freeze-draft `
  --signals-dir "$Run\signals" --selection "$Run\report\selection.json" `
  --out "$Run\freeze_draft.json"
$LASTEXITCODE
```

It refuses unless the signals were built with `--build-holdout` and the signals, `selection.json` and the current code agree. The draft pins: the selected weights, `code_sha256`, the export manifest hash, the signals manifest hash, the `selection.json` hash, the holdout file hash, and the hashes of `scoring_rules.yaml`, `stock_scorer.py` and `signal_confidence.py`. **`approved_by` and `approved_on` are `null`: the script never approves a freeze.**

## Step 6. Kenneth reviews and approves, by hand

1. Review `report.md`, `selection.json` and the draft. Check that `code_sha256` in the draft equals the value you wrote down in step 1 (run `code-hash` again now).
2. Copy the draft and edit the copy in a text editor:

   ```powershell
   Copy-Item "$Run\freeze_draft.json" "$Run\freeze.json"
   notepad "$Run\freeze.json"
   ```

   Set `"approved_by": "<your name>"` and `"approved_on": "YYYY-MM-DD"` (a real date, not in the future). Change nothing else: every pin is checked against the current state, and an edited pin makes the holdout refuse.
3. **Commit the evidence before the look** (see step 8 for the folder): `report.md`, `result.json`, `selection.json`, `signals_manifest.json` and `freeze.json`. This is the record that the choice was frozen before the holdout was opened. Do it from your normal checkout on a new branch, never inside the pinned worktree.

Approving means: "the selected weights (or 'no change') are final, the holdout may be opened now". It cannot be undone.

## Step 7. The holdout, once

Run `code-hash` once more and compare. Then:

```powershell
Set-Location $Code
& $Py -u backend\scripts\scorer_research.py holdout `
  --signals-dir "$Run\signals" --freeze "$Run\freeze.json" `
  --selection "$Run\report\selection.json" --out "$Run\holdout"
$LASTEXITCODE
```

The script prints a one-time-run warning before it reads anything. It refuses unless the freeze is approved and every pinned value still matches. It evaluates, in one run: the live weights, the selected candidate (if any), equal weights (0.25 each) and the trend rule alone. Output: `$Run\holdout\holdout_result.json` and `holdout_report.md`. Run time (estimate): about **10 minutes** for the full look.

**This look is taken once.** The output directory is consumed: it is created before the holdout file is read, so even a crashed run leaves it behind, and the script refuses a second run into the same directory. A different `--out` does not buy a second look either: just before the holdout file is read, the script creates the marker file `$Run\signals\holdout\UNSEALED.json` (exclusively, with the time, the freeze hash, the code hash, the `--out` and the command line), and every later `holdout` run on these signals refuses with `already unsealed` before it reads anything. **Never delete or edit that marker**; it is the record that the single look was taken, and a crashed run leaves it too. No code or configuration change is allowed afterwards. A bug found after the unsealing is reported (to the board agent, with the evidence) and the run is **not** repeated on the same holdout.

## Step 8. Where the results go, and the hand-back

Commit under `docs/superpowers/measurements/2026-12-01-stocks-horizon-t3/` in the repository (on a branch, as a PR):

* `report.md`, `result.json`, `selection.json`, `signals_manifest.json` (from step 3 and step 2)
* the freeze file (`freeze.json`, approved) and the unapproved `freeze_draft.json` if you want the audit trail
* `holdout_result.json`, `holdout_report.md` (from step 7)
* **not** the signal files (`*.jsonl.gz`): they are large and are reproducible from the export and the pinned code.

Then tell the board agent (a comment on #117): the path of that folder, the **signals manifest sha256** (`$Run\signals_manifest.sha256.txt`), the `code_sha256`, the pinned commit (`$Run\PINNED_COMMIT.txt`), and whether anything was refused or unusual. The board agent writes the outcome into the project state; it does not decide the ranking-versus-filter policy.

## What is not allowed

* Changing any code or configuration under `backend\` after the freeze is drafted (and, to keep one identity, at any point of the run).
* Running `holdout` twice, deleting or renaming its output directory to run again, or looking at the holdout signal file by any other means.
* Working around a refusal (editing a pin, patching the hash check, copying numbers between files, hand-editing `selection.json`, `result.json` or a manifest). A refusal is the safeguard doing its job.
* Re-running `report` with different settings until a selection appears. One selection run is the pre-registered procedure; a rebuild is for a refusal or a code or data change only, and then the freeze starts again with a new approval.
* Using these numbers to change a live weight, threshold or `scoring_rules.yaml`. That is ticket 09 and its own audited plan.

## Troubleshooting

Exit code 0 means done. Exit code 2 means the script **refused**: it printed `refused: <reason>` and wrote nothing it should not have. Argparse usage errors also exit 2 (they print a usage message instead).

| Message (shortened) | What it means | What to do |
|---|---|---|
| `refused: sha256 mismatch for <SYMBOL>` (build-signals) | A bars file differs from the export manifest | The frozen export changed. Restore it from the saved hashes (see the J1 run-book, section 2) or re-export; never edit a bars file. |
| `refused: output directory must not exist` / `... directory exists` | The `--out` directory is already there | For `build-signals`, `report`, `freeze-draft` use a new name. For `holdout` see below: never repeat it. |
| `refused: signals manifest code_sha256 ... differs from the current tree` | Code or configuration under `backend\` is not what built the signals | Compare `code-hash` with the value in the manifest. If the pinned worktree moved, put it back. If a change is deliberate, rebuild the signals and the report, and approve a new freeze. |
| `refused: selection.json code_sha256 ... differs` or `... signals_manifest_sha256 ...` | `selection.json` belongs to other signals or other code | Use the `selection.json` the `report` wrote for these signals; if unsure, re-run `report` into a new directory. |
| `refused: the signals manifest has no holdout_file: build the signals with --build-holdout` | The signals were built without the holdout file | Rebuild into a new directory with `--build-holdout` (step 2), then `report` again. |
| `refused: no freeze file` / `the freeze is not approved` | There is no approved freeze | You have not approved yet (step 6): the draft has `null` approval fields. Correct, do not look for a way around it. |
| `refused: freeze pin <name> ... does not match the current ...` | Something changed after the draft (code, config, export, signals, `selection.json`, holdout file) | Find what changed. If it was unintended, undo it. If deliberate, the run is voided: rebuild, new report, new draft, new approval. |
| `refused: holdout output directory exists` | A holdout run has already used this directory, including a run that crashed | **Do not delete it and retry.** Stop and tell the board agent and Kenneth; whether a crashed run before reading counts as a look is Kenneth's call, in writing. |
| `refused: this holdout was already unsealed on <time> ...` | The single look has been used: the marker `holdout\UNSEALED.json` in the signals directory exists (a finished run and a crashed run both leave it) | **Do not delete the marker and do not retry with another `--out`.** Stop and report to the board agent and Kenneth with the marker's contents and the earlier output directory; whether a crashed run counts as the look is Kenneth's call, in writing. |
| `refused: covered code file is missing` | The checkout is not the full commit | Wrong or incomplete worktree: recreate it at the pinned commit. |
| Python is 3.12, or `numpy`/`scipy` import error | Wrong interpreter | Use the repo venv (Python 3.11). Never regenerate numbers to fit another interpreter. |
| `BrokenProcessPool` or out-of-memory with many workers | Too many worker processes for the RAM | Run again with a smaller `--workers` and a new `--out`. |
| `NOT protocol-conformant` banner | `--resamples` below 2000 | Test setting only. Re-run without it into a new `--out`; never publish that output. |
| No output for many minutes in `report` or `holdout` | The bootstraps are slow | Normal. Check the process is using CPU in Task Manager. |
