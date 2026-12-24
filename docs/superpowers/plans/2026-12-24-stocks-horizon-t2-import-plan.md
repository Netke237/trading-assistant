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
| `app/services/strategy_param_store.py` (+183/−37) | write path only (`adopt_cell`, write lock, atomic write); readers unchanged | No (the tuner only reads) |
| `app/scoring/stock_scorer.py` (+42/−4) | earnings tiers for holds ≥ 90 d; fundamentals withhold; `SCORING_VERSION` | No on the tuner path: `gates.gate_mask` calls `score_stock` with `fundamentals=None`, no earnings date, no `hold_max_days` (Swing/Position defaults 15/45 < 90) |
| `app/scoring/fundamentals_scorer.py` (+64/−26) | withhold rules | No: never called with `fundamentals=None` |
| `app/services/config_loader.py` (+62) | new loaders (valuation) | No (additive) |
| `app/data/confidence_cache.py` (+5/−3) | `BARS_BASIS_VERSION` b4→b5 (Options confidence input) | To confirm: is the token part of any tuner cache key or report value? |
| `app/data/sector_map.py` (+58/−14) | sector resolution now reads sp500, ndx100, dow30, `retired.csv`, then overrides (was: sp500 then overrides) | **Yes, likely**: `basket.sample_basket` stratifies per sector, so a symbol whose sector resolves differently can change the sample a run draws |
| `app/data/universe_presets.py` (+39/−51) | presets read the index-list loader | **Likely**: universe membership |
| `app/services/strategy_basket.py` (+17/−32) | reads the sp500 list through the loader | **Likely**: basket rows |
| `app/data/index_lists.py` (new) | the list loader | Feeds the three above |

## Decision rule

- If the independent check confirms that **any** member change alters what the tuner computes for a J1 cell on the same frozen inputs (sample, trade or fire lists, signals, scores, costs, verdict), the rebind condition ("no-behaviour change") is **not met**: stop, record it on #736, and ask Kenneth to re-run the 30 Bullish cells on current code (the 30 Bearish cells stay `blocked (P0B)`).
- Only if **none** does: rebind is proposed with this table as the audit-cited diff, and the importer must first learn to treat a member that is absent at the pinned commit (finding 1) under an explicit rule, written and audited before use.

## After the decision (not built until the decision is recorded)

- **Re-run path:** a fresh run at a new pinned commit carries `trade_symbols`, `fire_symbols` and `bars_manifest_sha256` in its header (T2-A), so no `--derive-universe` is needed for it; finding 1 does not arise (the new pin contains `index_lists.py`). The deliverable is the run-book update and the exact mini-PC commands.
- **Rebind path:** build `--derive-universe` (plan `2026-11-28-stocks-horizon-t2-plan.md` §11/11.1) and the absent-member rule, then the mini-PC commands.

## Door

The check itself writes nothing. Any later import writes `backend/config/horizon_verdicts.yaml` (persisted verdict data that later gates adoption): treated as one-way, Kenneth merges.
