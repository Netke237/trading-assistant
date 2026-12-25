# J1 import and adoption handoff (#736, #188)

Session of 2026-12-24/25, branch `board/stocks-horizon-t2-import-dcb70ca8` (merged). The record file
`docs/superpowers/phases/STOCKS-HORIZON-T2-IMPORT.json` holds the status; this note says what happened and what to watch for.

## Done and on `main`

| PR | What | Merge |
|---|---|---|
| #1087 | Importer rebind path (`backend/config/rebind_audits.yaml`, entry `j1-d15620d8-b25570c5`), `--derive-universe` (`backend/scripts/derive_universe.py`), absent-member rule, `IMPORT_RUNBOOK.md` | `aabfb0cb` |
| #1104 | Adopt refuses cells whose dotted parameters scans would ignore (`409 params_not_applied` in `backend/app/services/cell_adopt.py`) | `8c253207` |
| #1097 | Kenneth ran the run-book on the mini PC: 60 J1 cells in `backend/config/horizon_verdicts.yaml` and 12 `universe_derivation.json` | `2074fa5d` |
| #1090, #1099 | State records for #1087, #1081, #1091 | |
| #1110 | Flaky `test_no_secret_in_payload_or_failure_log` (fake chat id `999` matched inside a float timestamp) | |

The verdict file now reads 19 Bullish `passes_bar_not_adopted`, 11 Bullish `fails_bar` and 30 Bearish
`bearish_blocked_p0b`. The chance count is 30 evaluated, 19 passed, 0.375 expected by chance. No cell is adopted.

The 19 passing Bullish cells (16 adoptable today; 3 refused pending #1109):

| Strategy | Horizons |
|---|---|
| ma_crossover | Swing, Position, Quarterly, SemiAnnual, Annual |
| pullback_ema | Position, Quarterly, SemiAnnual, Annual |
| mean_reversion_bb | Position, Quarterly, SemiAnnual |
| mean_reversion_multi* | Quarterly, SemiAnnual, Annual |
| breakout_base | SemiAnnual, Annual |
| mean_reversion_rsi | Quarterly, SemiAnnual |

\* Refused by Adopt with `409 params_not_applied` since PR #1104 (`8c253207`): their tuned settings use dotted keys that scans currently ignore. Tracked in open issue #1109 (`door:one-way`; do not start without Kenneth's go).

## Next

1. **Kenneth adopts the cells he wants.** This is his action, never an agent's. The app on the mini PC must run on
   current `main` first (the backend reads the verdict file from its own checkout). Then in the web app go to
   Settings > Strategy Tuning > "Adopt a validated cell", pick strategy, Bullish and a horizon, then Adopt and
   confirm. Only an Adopted cell can lift a stock candidate to PASS, arm it or open a position. Today 16 cells can
   be adopted; the 3 `mean_reversion_multi` cells wait on #1109.
2. **#188 Stocks search profiles**, once cells are adopted. It no longer waits on #736, but it is currently labeled
   `needs-kenneth` with 3 open questions from the 2026-12-24 scheduled run (build on adopted cells only, one
   profile per `(horizon, strategy)`, no Bearish profiles).

## Watch for

- **Adopt writes `backend/config/strategy_params.yaml` in the mini PC's checkout** (`cell_adopt.adopt`,
  `hv.PARAMS_RELPATH`). That file then shows as changed in Git there. A `git reset --hard`, a "discard changes"
  or a careless conflict resolution on a later pull deletes the adoptions. Never discard it to make a pull work.
- **Staleness is live.** Editing any of the 44 verdict members (`backend/config/verdict_files.lock.json`)
  turns every cell `stale_evidence` until a new audited rebind entry covers that range. The rebind entry above
  covers only `d15620d8..b25570c5`.
- **The test now pins each shipped cell to its report row** (`test_the_shipped_file_holds_the_j1_run_as_imported`).
  A new import (J2) must update that test in the same PR, or backend CI fails.
- **Stale prose, left alone:** the header comment of the generated `horizon_verdicts.yaml` still says "Empty by
  default". The importer writes it, and the file is never hand-edited.

## Run-book lessons for the next import (from the #1097 run)

1. **Step 1's line-ending check expects the wrong thing.** The 12 `tuning_summary.json` are committed with CRLF
   and `-text`, so `git ls-files --eol` shows `i/crlf w/crlf attr/-text`, and that is correct. The file that
   actually broke under `core.autocrlf=true` was `export-manifest.json`: committed LF, checked out CRLF, no `-text`
   rule. The importer then refused with "the export manifest does not match manifest.json in the hash list".
   Step 1's own repair (`core.autocrlf false`, `git rm --cached`, `reset --hard`) fixed it. Next time, check
   `export-manifest.json` too, or pin the run's files in `.gitattributes`.
2. **`symbols.txt` is one comma-separated line.** `derive_universe.py` split on line breaks only until #1097
   (`a4d48326`). The rehearsal tests had used one symbol per line, so they never caught it. Test against the real
   artefact format.
3. **Two old tests assumed an empty verdict file.** Nobody ran the full backend suite against a populated file
   before the import PR. Run the whole suite on the import branch before opening the PR.
