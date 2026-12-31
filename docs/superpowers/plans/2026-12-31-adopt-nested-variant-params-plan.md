# ADOPT-NESTED-VARIANT-PARAMS plan (#1109)

Scope is the body of issue #1109. Door: one-way (money). Kenneth merges. No agent adopts a setup.

## Verified facts (2026-12-31, `origin/main` dcfd2d8c)

- 60 cells, 19 pass, 0 stale. Three passing cells carry dotted keys: `mean_reversion_multi` Bullish Quarterly, SemiAnnual, Annual:
  `mean_reversion_bb.bb_std`, `mean_reversion_rsi.rsi_oversold`, `mean_reversion_vwap_daily.vwap_deviation_pct`, `mean_reversion_vwap_daily.vwap_lookback`, plus `min_confirmations`.
- A scan builds multi settings with `stock_scan._multi_params`: `store.get_profile` (baseline overlaid by `active.bullish.<horizon>`, `variant_params` merged per variant), then `merge_multi_params`. It reads only `variants`, `min_confirmations`, `variant_params`.
- The tuner ran `walk_forward_cell.combo_params`, which nests dotted keys the same way.
- With no request override every strategy request field is `None`, so the profile wins.
- `multi_signal` calls `fn(bars, **variant_params[v])` and counts a raising variant as not fired: an unknown parameter name silently removes a variant.
- Strategy watches have no `mean_reversion_multi` signal function; they are not affected.
- `cell_adopt.py` and `horizon_verdicts.py` are not in `config/verdict_files.lock.json`.

## Change

### 1. `backend/app/services/horizon_verdicts.py`

- `stored_params(strategy, params) -> dict`: the one form Adopt writes and the verdict compares. For `mean_reversion_multi`, each key `"<variant>.<name>"` becomes `variant_params.<variant>.<name>`; other keys are copied. For every other strategy, and for params without dotted keys, it returns an equal dict. Pure; does not mutate its input.
- `_cell_verdict`, final comparison: when `cell["final_params"]` is a dict, the stored `active` block must hash equal to `final_params_hash(stored_params(strategy, cell["final_params"]))`; when the cell has no `final_params` key, the existing comparison against `final_params_hash` stays. A stored block in the dotted form therefore reads `params_mismatch` (a scan ignores it).
- Same place: when the expected form has `variant_params`, every variant named there must be in the variants a scan runs (`active.<dir>.<horizon>.variants`, else the direction baseline's `variants`); otherwise `params_mismatch`. A later baseline write that drops a tuned variant would otherwise leave the cell ADOPTED while its setting is ignored.
- `adopted.params_hash` and `cell["final_params_hash"]` stay the hash of the evidence's own (dotted) form: provenance is unchanged.

### 2. `backend/app/services/cell_adopt.py`

Replace the "any dotted key" refusal with: refuse (409 `params_not_applied`, names the keys, writes nothing) every key a scan would ignore.

- Strategy other than `mean_reversion_multi`: any dotted key (as today). Nothing else changes.
- `mean_reversion_multi`: a key is applied only if it is `min_confirmations` or `variants`, or `"<variant>.<name>"` (exactly one dot) where `<variant>` is in the variants the scan will run (the params' `variants`, else the profile's after this write, which is the direction baseline's) and `<name>` is a named parameter of that variant's signal function (`strategy_engine._multi_variant_fns()[variant]`), excluding `bars`, `direction`, `current_price`, and `mean_reversion_vwap` (intraday, rejected by `multi_signal`) is not a usable variant. Every other key, including a literal `variant_params`, is refused.
- Write `hv.stored_params(strategy, params)`.
- The "variants the scan will run" come from `store.get_active(strategy, direction)` with the params' own `variants` winning.

### 3. Frontend reader: `frontend/lib/strategyProfilesStore.ts` + Step 4 page

The Step 4 "Scan parameters" panel shows the RSI fields from the standalone `mean_reversion_rsi` profile even when Multi-Signal is selected. A multi scan never reads that tuned profile: it reads the direction baseline of `mean_reversion_rsi` overlaid by the multi profile's `variant_params.mean_reversion_rsi`. After Adopt the panel would show RSI oversold 30 (or the standalone value) while the scan uses 40.

- `profileView(profiles, direction, horizon, activeStrategy?)`: when `activeStrategy === 'mean_reversion_multi'`, each field whose source strategy is `mean_reversion_rsi` takes `multi.params.variant_params.mean_reversion_rsi[key]` when present, else the `mean_reversion_rsi` **baseline** params; `sources.mean_reversion_rsi` becomes the multi profile's source. Other strategies: unchanged.
- `app/(frame)/screener/step-4-stocks/page.tsx` keeps **two** views. The existing standalone view (no `activeStrategy`) stays the source of `eff`, `strategyLabel`, `entryLabel` and every strategy card: all cards are rendered whichever is selected, and the RSI card describes the standalone strategy. A second view with `activeStrategy` is passed only as the `profile` prop of `StrategyParamsPanel`.
- VWAP lookback and deviation already read the multi profile's nested path; no change. The Settings Adopt screen shows the verdict only; no parameters.
- No persisted store changes; no version bump.

## Tests (red first)

`backend/tests/test_t2d_adopt.py` (or a sibling `test_adopt_nested_params.py`), on a temp copy of the **real** backend `app/`, `scripts/`, `config/` so the real evidence is fresh:

1. For all 19 passing cells: Adopt through the route succeeds and the verdict reads ADOPTED; the settings a scan uses equal the tuner's (`_multi_params(StockScanRequest(...))` == `combo_params(...)` for multi; `_merge_strategy_params(...)` with no request values == `get_exit(s)` overlaid by `combo_params(...)` otherwise).
2. For the three multi cells: the three named values are RSI 40, VWAP 50, 0.03 in the scan's settings.
3. Hand edit of one nested value → `params_mismatch`; a dotted-form `active` block → `params_mismatch`; baseline `variants` without a tuned variant → `params_mismatch`.
4. Ignored settings refused, file byte-identical: unknown variant, unknown parameter name, unknown non-dotted multi key, two dots, dotted key on a non-multi strategy.
5. The existing test `test_a_cell_whose_params_a_scan_would_ignore_cannot_be_adopted` keeps its intent: its fixture uses a non-multi strategy, so it stays refused.
6. After the change `stale_members` is empty for all 60 cells and no locked file differs from `origin/main`.

Frontend: `profileView` unit test with a multi profile carrying `variant_params.mean_reversion_rsi.rsi_oversold: 40` (multi active → 40; rsi active → the standalone value; multi active without a nested value → the RSI baseline, not the RSI horizon profile). Page tests: Multi-Signal selected, multi nested `rsi_oversold: 40`, standalone 30 → the panel input shows 40 and the RSI card still says "RSI < 30"; and the reverse (multi 30, standalone 40 → panel 30, card "RSI < 40").

## Not in scope

- The baseline values under an adopted profile (`active.<dir>` keys outside `final_params`) are not part of the verdict for any strategy; that predates this.
- No change to locked files, the tuner, the importer, `strategy_params.yaml`, or the Adopt screen. No agent runs Adopt against live config.

## Ratings

size S, complexity 4, P2 (as on the issue). One build ticket.
