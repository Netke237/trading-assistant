# J1 import: check, then rebind or re-run (#736) — check plan

**Issue:** #736 (`STOCKS-HORIZON-T2-IMPORT`), board item since 2026-12-24; unblocks #188.
**Branch:** `board/stocks-horizon-t2-import-dcb70ca8`
**Decision:** Kenneth, chat 2026-12-24: "Check, then rebind". If the post-J1 code changes alter no J1 cell result, rebind with an audit-cited diff (his OK at that step); if any does, stop and ask him to re-run. Either way, build the mini-PC import path and give him exact commands.

## Inputs

- J1 run: `docs/superpowers/measurements/2026-11-16-j1-run/` (complete 60/60, 2026-12-08), pinned commit `d15620d8`, frozen bars only on the mini PC (`C:\bamendjou-tuning\bars-2026-11-13`, hashes in `export-bars-2026-11-13.sha256.csv`).
- Verdict inputs: `backend/config/verdict_files.lock.json` (30 whole-file members + symbol members + 4 data files + the `strategy_params.yaml` section). A whole-file member whose blob differs from the pinned commit makes a verdict `stale_evidence`.
- Importer: `backend/scripts/import_tuning_report.py` (`--rebind` = "only for a documented no-behaviour change, with an audit-cited diff and Kenneth's instruction").

## Check results (2026-12-24, full history fetched)

1. **The importer refuses every J1 summary today**: `cannot hash verdict member file:app/data/index_lists.py at the pinned commit`. The lock gained `app/data/index_lists.py` (INDEX-LISTS-AUTO-UPDATE, #865, after 12-08), which does not exist at `d15620d8`. (A shallow clone also refuses with "not an ancestor"; that one is only the clone, not the repo.)
2. **Ten whole-file members differ from `d15620d8`** (not two, as the 12-08 README read):

| Member | Change | Reaches a J1 cell result? |
|---|---|---|
| `scripts/tune_horizons.py` (+12) | report header provenance fields only | No |
| `app/services/strategy_param_store.py` (+146/−37) | write path only (`adopt_cell`, write lock, atomic write); readers unchanged | No (the tuner only reads) |
| `app/scoring/stock_scorer.py` (+42/−4) | earnings tiers for holds ≥ 90 d; fundamentals withhold; `SCORING_VERSION` | No on the tuner path: `gates.gate_mask` calls `score_stock` with `fundamentals=None`, no earnings date, no `hold_max_days` (Swing/Position defaults 15/45 < 90) |
| `app/scoring/fundamentals_scorer.py` (+64/−26) | withhold rules | No: never called with `fundamentals=None` |
| `app/services/config_loader.py` (+62) | new loaders (valuation) | No (additive) |
| `app/data/confidence_cache.py` (+5/−3) | `BARS_BASIS_VERSION` b4→b5 (Options confidence input) | No: only in `cache.signal_key` / `gate_key`; a change is a cache miss that recomputes identical values; not in `data_hash`, the resume identity or any report value |
| `app/data/sector_map.py` (+58/−14) | sector resolution now reads sp500, ndx100, dow30, `retired.csv`, then overrides (was: sp500 then overrides) | No: `sector_for_symbol` gives the same sector (or the same `None`) for all 532 J1 symbols with the `d15620d8` code and data and with main's code and seeds (0 differences; the 35 `sample_unsectored` names match). Caveat for any FUTURE run, not a rebind: main reads the git-ignored runtime `data/index_lists/*.csv` and `retired.csv` before the seeds |
| `app/data/universe_presets.py` (+39/−51) | presets read the index-list loader | No: not on the J1 path. `run-j1.ps1` always passes `--symbols` (the 532 in `symbols.txt`), so `basket.universe_union()` → `expand_universe` never runs (only `probe()` or a run without `--symbols`) |
| `app/services/strategy_basket.py` (+17/−32) | reads the sp500 list through the loader | No: only `propose_basket` changed; the tuner uses `build_basket`, unchanged |
| `app/data/index_lists.py` (new) | the list loader | No: reaches the cells only through `sector_map`, which gives identical results |

## Outcome of the check (plan audit round 1, fresh auditor)

**No member change alters a J1 cell result on the same frozen inputs** (every row above is "No"; the auditor also confirmed the 4 data files, the `strategy_params.yaml` section, the lock constants, the hashed `stock_scan` / `historical_store` symbols and the core tuner modules are unchanged, and the 105-module import closure reaches no other changed module on the cell path). So the rebind condition ("no-behaviour change") is met on the merits, **for the audited range `d15620d8..b25570c5` only**. The 30 Bearish cells stay `blocked (P0B)`.

## Decision rule (rebind path)

1. **Pinned-tree rule (round 1 F2, round 2 F1).** Both ends of the audited range come from a **committed audit record**, never from free CLI text: a new `backend/config/rebind_audits.yaml`, one entry per audited no-behaviour range: `id`, `start_commit` (`d15620d8…` full sha), `end_commit` (`b25570c5…` full sha), `audit_ref` (this plan's audit record), `plan` (this file), `member_ids` (the member set of the lock at `end_commit`; round 3 F1), `reports` (the 12 J1 `report_sha256` values the audit covered; round 3 F2). `--rebind` takes `--audit <id>` and:
   - refuses unless the entry exists, the working tree is clean, and every live member (whole files, symbol members, constants, data files, the yaml section; i.e. every input `member_hash` reads) equals its blob at the entry's `end_commit`;
   - refuses unless the live lock's `member_ids` equal the entry's `member_ids` (a member added to or cut from the lock after the audit, even one unchanged since `end_commit`, was never reviewed);
   - rebinds **only** cells whose `evidence.code_commit` equals the entry's `start_commit` **and** whose `report_sha256` is in the entry's `reports` (the "No" rows for `universe_presets` and `sector_map` hold for J1's own `--symbols` list, not for any other run at the same commit); every other cell is left byte-identical and listed in the output (it stays `stale_evidence`);
   - records `{audit: id, start_commit, end_commit, audit_ref}` in each rebound cell's `rebound` entry;
   - a later range needs a new entry, which is only added by a change whose own audit is clean (the entry is the audit-cited diff in machine form).
   Tests: a cell pinned at another commit stays stale after a rebind; a cell at `start_commit` from an unlisted report stays stale; a live lock with a member added (unchanged since `end_commit`) is refused; an unknown `--audit` id is refused; a live member that differs from `end_commit` is refused; a dirty tree is refused.
2. **Absent-member rule (finding 1).** A lock member that does not exist at the pinned commit is recorded with an explicit `absent` marker (never skipped, never hashed from another tree). An `absent` member never equals a live hash, so such a cell reads `stale_evidence` until a rebind covering it; it can never read as validated by accident.
3. **Kenneth's OK** at the rebind step (the importer's own rule: "with Kenneth's instruction"), with this plan's table and the auditor's record as the audit-cited diff.

## What gets built (tickets after this plan is clean)

- **Importer:** `backend/config/rebind_audits.yaml` with the J1 entry, the absent-member rule and the pinned-tree rule (above); `--derive-universe` per plan `2026-11-28-stocks-horizon-t2-plan.md` §11/11.1 (frozen bars verified file by file, pinned-commit subprocess, refuse on any mismatch); tests first.
- **Run-book:** the exact mini-PC commands, in order: verify the frozen bars; import the 12 summaries with `--derive-universe` (cells come in `stale_evidence`); with Kenneth's OK, `--rebind --audit j1-d15620d8-b25570c5` on a clean checkout whose verdict members equal the entry's `end_commit`; commit `horizon_verdicts.yaml` and the derivation report; record the chance count.
- Not built here: adopting cells (`adopt_cell`, Kenneth's action in the app) and #188's profiles.

## Door

The check itself writes nothing. Any later import writes `backend/config/horizon_verdicts.yaml` (persisted verdict data that later gates adoption): treated as one-way, Kenneth merges.
