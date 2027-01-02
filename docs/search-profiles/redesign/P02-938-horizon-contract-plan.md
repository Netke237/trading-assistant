# P02 · #938 Horizon contract: resolve and freeze horizon settings before dispatch

[claude · board-worker] Slice plan for #875 / #938 (P02.1). Branch `board/trend-validation-p02-938-389daf90`, base `integration/trend-validation-875` at 66c9e62e (#1103 merged, P01 parity done). Claim `TREND-VALIDATION-P02`. PR into `integration/trend-validation-875`. **Door: two-way.** The slice adds one optional, validated request block and a pure resolver. It does not touch money, broker orders, data deletion, the database schema, messages or the safety rules. The door becomes **one-way** if the build does any of the following: rewrites `scan_schedule.yaml` (a `scan_schedule_store` version bump or migration); adds a DB migration or changes `search_profiles` columns; bumps `CURRENT_SEARCH_PROFILES_SCHEMA_VERSION` (older builds would hide re-saved rows); lets the block reach an order or arm path (`phone_order`, `auto_trader`, `AutoTradeArm`, `StockSendDialog`, `ScanRequestContext`/`request_context`); or makes Enhanced or Comparison runnable.

**Status: plan audit round 1 clean (0 gate findings, 1f77cf83); built (#1119–#1122); code audit round 1 clean (0 gate findings, 7b4388da).**

## Authority

- **#938 / plan.md 02.1:** extend `horizonPresets.ts`, `searchProfileSnapshot.ts`, `scanScheduleResolve.ts`, `schemas/scan.py`, `stock_scan.py`. Preserve the legacy horizon fields. Add pending, versioned engine settings and an immutable profile resolver before scheduling. Round-trip the six presets plus range-derived Custom, invalid inputs, pins, defaults and reset. Exercise the Step 3 controls and both request resolvers. No implicit Intraday expansion.
- **Q2:** SemiAnnual keeps its identity through resolution even where Classic scores Position. **Gate U** (acceptance.md) confirms that Classic maps SemiAnnual to Position. rules.md "never collapse long presets to a Classic scoring bucket" governs Enhanced, so it does not conflict with keeping the Classic collapse.
- **Q56:** Classic, Enhanced and Comparison are chosen per profile. An old profile gives Classic results, and Enhanced activation stays gated. **Q7:** Classic stays the default. **rules.md:** "One immutable active engine per run"; "Scheduled jobs explicitly follow approved versions or pin. Freeze on dispatch." **README out of scope:** "No silent defaults". **Q70 (P10):** follow-or-pin and "no silent fallback". This slice implements only *pin*.
- **Q13 (P02):** advanced Step 3 overrides and reset. In 02.1, only the existing horizon controls and the existing "Reset to defaults" are exercised. The new advanced controls belong to 02.3 and visual batch A.
- **acceptance.md batch A** (Step 3 needs owner preview approval before substantial UI work). **This plan contains no layout or control change.** Question 1 covers the one possible new error sentence.
- **CODING_STANDARDS §2/§3/§6, AGENTS.md:** a calculation that exists on both sides changes on both sides, with a test on each; new persisted Zustand fields need a version bump and `migrate()`; red before green; sabotage check. **docs/architecture.md:** `searchProfilesStore.ts` has no `persist()` (the backend holds an opaque snapshot) and `scanStore.ts` is persisted at v19. **This slice adds no field to any persisted store**, so no version bump and no storage-key change.

## Today (base 66c9e62e)

- **`frontend/lib/horizonPresets.ts`**: `HorizonKey` (6 presets + `Custom`), `HORIZON_PRESETS` (Intraday 0–2, Swing 5–15, Position 15–45, Quarterly 45–60, SemiAnnual 90–105, Annual 165–200; Quarterly/SemiAnnual/Annual have `scoringHorizon: 'Position'`), `presetByKey` (an unknown key falls back to **Swing silently**), `scoringHorizonForHold` (≤4 Intraday, ≤20 Swing, else Position), `resolveParamsHorizon` (options defaults row), `tunedParamsHorizon` (Intraday → `null`; Custom nearest tuned holdMax, a tie goes to the shorter), `sanitizeHoldDays`. There are no engine settings anywhere.
- **The horizon is resolved in four places, each written inline:** `components/organisms/RunScanButton/index.tsx` (options: `presetByKey(resolveParamsHorizon(presetKey, holdMax)).scoringHorizon`, with a null context defaulting to Swing 5–15); `lib/stockScan.ts` `runStockScanWithContinuation` (horizon **parsed from the display string** `context.horizon.split(' ')[0]`; a null context sends `Swing`, no hold and no `params_horizon`); `lib/scanScheduleResolve.ts` `resolveProfileToScanRequest` (recomputes from the profile); `lib/currentScanReportInputs.ts` (a copy of both). `lib/analysisStore.ts` builds a stock analysis body the same way.
- **Builders:** `buildOptionsScanRequestBody(ResolvedScanContext)` already sends `horizon_preset`. `buildStockScanRequestBody(ResolvedStockScanContext)` sends `horizon`, `params_horizon` (when non-null) and `hold_max_days`, but **no preset key**, so Custom 60–185 reaches the backend only as `params_horizon: 'Annual'`.
- **Profiles:** `types/searchProfile.ts` `SearchProfile` has `horizonPreset`/`holdMin`/`holdMax`. `searchProfileValidation.isValidSearchProfile` checks the preset only as a non-empty string. `searchProfilesStore.updateProfile` merges `{...cur, ...snapshot}`, so unknown stored fields survive. `SearchProfileBar` `isDirty` compares an explicit field list against `captureCurrentSnapshot`. `applySearchProfile` errors are shown by `SearchProfileBar` (`setError(err.message)`). `resolveProfileToScanRequest` errors are shown by `app/(frame)/settings/page.tsx`.
- **Step 3** (`app/(frame)/screener/step-3-direction/page.tsx`): preset buttons (`aria-pressed`) call `handleHzChange`. A preset sets its fixed range and writes the `PARAM_DEFAULTS_PER_HORIZON` overrides. **Custom keeps the current range.** The range inputs (`aria-label` "Minimum days"/"Maximum days") are disabled unless Custom and are rounded and clamped. "Reset to defaults" calls `setScanOverrides({})`. `syncToStore` writes `ScanContext`.
- **Backend:** `ScanRequest` lives in **`backend/app/schemas/__init__.py`**, not `schemas/scan.py`, which holds `ContinuousScan*`/`ScanDelta`/`ScanHistoryEntry` and is already imported by `__init__`. `horizon: Literal` has three values. `horizon_preset: Optional[str]` is **untyped on purpose** (an unknown value reprices at Swing). `_validate_hold_days` checks ordering only. `StockScanRequest` (`schemas/stock_scan.py`) has `params_horizon: Optional[TunedHorizon]` and `hold_max_days` (≤3650), and no hold_min or preset. Both use pydantic's default `extra` policy, which ignores unknown keys. `services/horizon_profiles.py` has `TUNED_HORIZONS`, `HOLD_MAX_DAYS` (tuned only, parity-tested against the TS file by `tests/test_horizon_profiles.py::test_hold_max_matches_frontend_presets`), `tuned_params_horizon`, `resolve_params_horizon` (an explicit `params_horizon` wins **even for Intraday**), `hold_for_backtest` and `migrate_saved_stock_request`.
- **Schedules:** `schemas/scan_schedule.py` `ScanScheduleEntry.check_resolved_request_shape` validates `resolved_request` at save. `services/scan_schedule_scheduler.build_request_from_entry` is the single place an entry becomes a request (scheduler and phone `scan_job_runner`). The stored dict is replayed as is, with no re-resolve.
- **Saved reports:** `services/scan_report_lifecycle.project` keeps only known domain strings (`_DOMAINS` has `horizon`, `horizon_preset`, `params_horizon`, and no `engine`). `SavedScanReportInspector.scanReportInputsDiffer` compares the **union of keys** of the frozen request and `useCurrentScanReportInputs`.

## Design

**1. One pure, frozen resolver (frontend, `horizonPresets.ts`).** `resolveHorizon(input: { horizonPreset: unknown; holdMin: unknown; holdMax: unknown; engineSettings?: unknown }): ResolvedHorizon`. `SearchProfile` and `ScanContext` both fit the input structurally. It returns a deep-frozen `ResolvedHorizon` `{ contractVersion: 1, preset, holdMin, holdMax, scoringHorizon, optionsParamsHorizon, tunedParamsHorizon, engine: { version: 1, engine } }`. Every derived value comes from today's helpers unchanged: `presetByKey(resolveParamsHorizon(..)).scoringHorizon`, `resolveParamsHorizon`, `tunedParamsHorizon`. Invalid input throws `HorizonInputError` with a `code`:
   - `unknown_preset`: not a `HorizonKey`. This removes the silent Swing fallback on these paths.
   - `invalid_hold`: non-finite, negative, fractional, or min > max.
   - `preset_hold_mismatch`: a fixed preset off its own range.
   - `engine_pending`: Enhanced or Comparison.
   - `engine_version_unknown`: version ≠ 1, or a malformed block.

   A missing `engineSettings` resolves to the exported frozen `DEFAULT_ENGINE_SETTINGS = { version: 1, engine: 'Classic' }`. Also added: `EngineKind = 'Classic'|'Enhanced'|'Comparison'`, `ENGINE_SETTINGS_VERSION`, `HORIZON_CONTRACT_VERSION`, `isHorizonKey`, and `horizonSettingsWire(r)`. The last returns the snake_case block `{ contract_version, horizon_preset, hold_min_days, hold_max_days, horizon, params_horizon, engine_settings: { version, engine } }`. `optionsParamsHorizon` stays frontend-only, because it selects the options defaults row and has no wire field.

**2. Pending engines are refused (422), not stored-and-forced.** Forcing Classic while recording Enhanced would be a silent fallback (README; Q70) and would misstate the one immutable engine of the run (rules.md). "Pending" means the version-1 vocabulary can be **represented** (the type, and an optional `SearchProfile.engineSettings` that survives `updateProfile`) but can **never be dispatched**. No control in this build can set it (Q56: activation stays gated).

**3. Wire block (backend `schemas/scan.py`, per the ticket).** Two models, both `ConfigDict(extra='forbid', frozen=True)`:
   - `EngineSettings { version: Literal[1]; engine: Literal['Classic','Enhanced','Comparison'] }`. Any engine other than Classic gives `ValueError("engine '<x>' is pending: only Classic can run")`.
   - `HorizonSettings { contract_version: Literal[1]; horizon_preset: Literal[7 keys]; hold_min_days: int ≥0; hold_max_days: int ≥0 ≤3650; horizon: Literal[3]; params_horizon: TunedHorizon | None; engine_settings }`. Its validator calls `horizon_profiles.check_horizon_settings` (imported locally, as in the `scan_schedule.py` precedent).

   `ScanRequest` and `StockScanRequest` each gain `horizon_settings: Optional[HorizonSettings] = None`, plus a model validator that runs **only when the block is present**:
   - options: `horizon`, `horizon_preset`, `hold_min_days` and `hold_max_days` must equal the block, and the two holds must be present;
   - stocks: `horizon` and `hold_max_days` must equal the block, and `params_horizon` must equal the block's (absent ↔ `None`).

   `StockAnalysisRequest` inherits the optional field; nobody sends it there. The top-level `horizon_preset` stays untyped, because tightening it would 422 stored legacy entries.

**4. Backend mirror (`horizon_profiles.py`).** Adds `PRESET_HOLD_RANGES` (six presets with min and max; separate from `HOLD_MAX_DAYS` so Intraday never joins the tuned set), `PRESET_SCORING_HORIZON`, `scoring_horizon_for_hold` (≤4 / ≤20, sharing `_INTRADAY_HOLD_MAX`) and `check_horizon_settings`:
   - a fixed preset needs its exact range, its scoring horizon, and `params_horizon = preset if tuned else None`;
   - Custom needs `horizon = scoring_horizon_for_hold(max)` and `params_horizon = tuned_params_horizon(max)`.

   As a result, **Intraday, or Custom ≤4, with any `params_horizon` is a 422 when the block is present**. Legacy bodies keep today's `resolve_params_horizon` behaviour untouched.

**5. One path for manual and scheduled runs.** `ResolvedScanContext` and `ResolvedStockScanContext` gain an optional `horizonSettings`. When it is present, each builder emits `horizon_settings`, and throws if it disagrees with the legacy fields it was given. Every caller resolves first and then takes **all** legacy horizon fields from the same `ResolvedHorizon`:
   - `RunScanButton`: a null context resolves Swing 5–15, the same as today.
   - `stockScan.ts`: the context-derived `horizon` replaces the display-string parse. They are identical for every context that Step 3, `applySearchProfile`, `contextFromScanRequest` and scanStore's v10 migrate write. A null context keeps today's body with no block.
   - `scanScheduleResolve`: resolves **before** building, so a refused profile never reaches `POST /api/scan-schedule`.
   - `currentScanReportInputs`: emits the block, so new runs compare as equal.

   `analysisStore` is left as is (no block). `applySearchProfile` calls `resolveHorizon(profile)` first, so a pending-engine or invalid profile is refused through the existing `SearchProfileBar` error line. `captureCurrentSnapshot` writes **no** `engineSettings`, so `isDirty` is unchanged for every old profile.

**6. Freeze and pin.** The schedule entry stores the resolved body, contract included (v1, engine v1). `build_request_from_entry` validates and replays it: there is no re-resolve at dispatch, and the frozen pydantic model refuses mutation. Re-saving the profile re-pins through the existing `resyncScheduleEntriesForProfile`. Follow-approved-version is P10 (Q70).

**7. Saved report.** In `scan_report_lifecycle._DOMAINS`, add `'engine': {'Classic','Enhanced','Comparison'}`, so the projected request keeps `horizon_settings` with no `*_unavailable` marker. The block's other strings use existing domain keys (`horizon`, `horizon_preset`, `params_horizon`). `scanReportInputsDiffer` skips `horizon_settings` when the **frozen** request lacks it, so an older run is compared on its legacy fields, exactly as today.

**Amendment at build (#1121, 2026-12-25).** An existing test saves a profile with preset `Position` and holds 60–185, and old saved profiles may carry fixed presets off today's ranges (e.g. `Quarterly` 20–60). Refusing them would stop existing profiles and schedule entries from loading, a behaviour change that waits for Kenneth (question 2). So on **every** path (manual live, profile apply, schedule resolve) a `HorizonInputError` with code `unknown_preset`, `invalid_hold` or `preset_hold_mismatch` keeps today's behaviour exactly: today's store writes or body, no `horizon_settings` block, no new message. Only `engine_pending` and `engine_version_unknown` refuse on the profile and schedule paths. T3-3 becomes `a pending-engine profile can be neither applied nor scheduled; an off-range or unknown-preset profile keeps today's body with no block`. Noted, not changed: `analysisStore`'s last-scan replay spreads the saved stock request, so it forwards a saved `horizon_settings` unchanged to the analyze endpoint; it agrees with the fields it is sent with.

### Known answers (shared golden `backend/tests/fixtures/horizon_contract_cases.json`, hand-written)

| Input | horizon (Classic) | options params | params_horizon (tuned) |
|---|---|---|---|
| Intraday 0–2 | Intraday | Intraday | null |
| Swing 5–15 / Position 15–45 | Swing / Position | same | Swing / Position |
| Quarterly 45–60 | Position | Quarterly | Quarterly |
| SemiAnnual 90–105 | **Position** | SemiAnnual | **SemiAnnual** (preset stays SemiAnnual, Q2) |
| Annual 165–200 | Position | Annual | Annual |
| Custom 60–185 | Position | Position | Annual (\|185−200\|=15) |
| Custom 10–30 | Position (30>20) | Position | **Swing** (tie 15/15 → shorter) |
| Custom 0–4 / 0–3 | Intraday | Intraday | null |
| Custom 5–20 / 5–21 | Swing / Position | same | Swing / Swing |
| SemiAnnual → Custom (keeps 90–105) | Position | Position | SemiAnnual, preset `Custom` |

Invalid cases: `Monthly`, `''`, NaN, −1, 20–10, 4.5, Swing 5–16, Enhanced, Comparison, engine version 2, contract version 2, and an extra key in the block.

### What proves Classic is unchanged for old requests and profiles

- **P1 (backend):** for every legacy body, `model_dump()` equals the base output, with `horizon_settings` set to `None`. For every golden case, `model_dump(exclude={'horizon_settings'})` with the block equals the same body without it. `stock_scan._params_horizon`, `hold_for_backtest` and `effective_veto_days` give equal results for both.
- **P2 (static):** under `backend/app`, `horizon_settings` appears only in `schemas/__init__.py`, `schemas/stock_scan.py`, `schemas/scan.py` and `services/horizon_profiles.py`. No scorer or router reads it.
- **P3:** `test_ups_classic_saved_score_round_trip` and every existing scorer, schedule and request-pin test pass with **no assertion edited**.
- **P4 (frontend):** per preset, the manual and scheduled bodies minus `horizon_settings` equal literal goldens of today's bodies. A stocks run with no context still sends no hold, no `params_horizon` and no block.
- **P5:** a stored entry or `last_request_json` without the block dispatches identically through `build_request_from_entry` / `restore_stock_from_db`, and the stored dict is not mutated.

## Tickets (test-first, each ≤ ~500 lines)

Cut 2026-12-25 after a fresh reviewer approved: T1 #1119, T2 #1120, T3 #1121, T4 #1122.

| Ticket | Layer | Contents | Blocked by |
|---|---|---|---|
| 938-T1 Frontend contract and engine settings | frontend lib + fixture | `horizonPresets.ts` resolver, types and wire helper; `types/searchProfile.ts` optional `engineSettings`; `backend/tests/fixtures/horizon_contract_cases.json`; tests T1-1…9 | none |
| 938-T2 Backend block, validation, freeze | backend | `schemas/scan.py` models; field and validators in `schemas/__init__.py` `ScanRequest` and `schemas/stock_scan.py`; `horizon_profiles.py` mirror; one `_DOMAINS` line; tests T2-1…14. **`routers/stock_scan.py` needs no logic change**: the endpoint, last-request restore and report path are covered by tests | T1 (fixture) |
| 938-T3 Both resolvers and both run paths | frontend lib + 2 components | both builders, `RunScanButton`, `stockScan.ts`, `scanScheduleResolve.ts`, `searchProfileSnapshot.ts`, `currentScanReportInputs.ts`, `SavedScanReportInspector` diff rule; tests T3-1…8 | T1, T2 |
| 938-T4 Step 3 controls end to end and Intraday pins | frontend tests + docs | Step 3 page tests T4-1…6, static pins T4-7, this plan's evidence section | T3 |

## Tests

**T1, `frontend/lib/__tests__/horizonContract.test.ts`:**
1. `resolves each of the six presets to its own identity and Classic bucket`
2. `keeps SemiAnnual as SemiAnnual while Classic scores Position`
3. `derives Custom from its range` (60–185, 10–30, 0–4, 5–20, 5–21)
4. `refuses unknown presets, unreadable holds and a fixed preset off its range` (asserts each `code`)
5. `defaults a missing engine block to Classic version 1`
6. `holds Enhanced and Comparison as pending and refuses to resolve them`
7. `refuses an unknown engine-settings version`
8. `returns a deep-frozen contract that later edits of the input cannot change` (strict-mode assignment throws; mutating the profile afterwards leaves the contract equal)
9. `matches every case in the shared golden, and the wire block is snake_case`

**T2, `backend/tests/test_horizon_settings_contract.py`** (temp env, fake channels, no network or broker):
1. `test_every_golden_case_validates_on_both_requests`
2. `test_semiannual_keeps_its_identity_and_scores_position`
3. `test_requests_without_the_block_are_unchanged` (P1)
4. `test_block_and_legacy_fields_must_agree` (horizon, holds, top-level preset, params_horizon)
5. `test_pending_engines_are_refused[Enhanced|Comparison]`
6. `test_unknown_versions_and_extra_keys_are_refused`
7. `test_the_block_is_frozen`
8. `test_intraday_never_gets_a_tuned_params_horizon` (block Intraday or Custom 0–4 with Swing → 422; a legacy Intraday body is unchanged)
9. `test_preset_ranges_match_frontend` (reads the TS file, like the `HOLD_MAX_DAYS` test)
10. `test_classic_reads_no_new_field` (P2)
11. `test_stock_scan_endpoint_refuses_a_pending_engine` (`client` fixture, 422, no scan started)
12. `test_last_stock_request_round_trip_keeps_the_block` (`migrate_saved_stock_request` + validate)
13. `test_saved_report_request_keeps_the_block` (`project`)

T2-14 adds to `tests/test_scan_schedule_entry.py` and `tests/test_scan_schedule_request_builder.py`: `test_entry_with_a_pending_engine_is_refused_at_save`, `test_dispatch_carries_the_stored_block_unchanged`, `test_legacy_entry_dispatches_with_no_block` (P5).

**T3:**
1. `frontend/lib/__tests__/horizonRequestParity.test.ts`: `a profile and the same live state give identical horizon fields in both modes` (7 presets + Custom 60–185)
2. same file: `an old profile resolves to today's body plus only horizon_settings` (literal goldens, P4)
3. same file: `a pending-engine or invalid profile can be neither applied nor scheduled`
4. same file: `a stocks scan with no context sends no hold, params_horizon or block`
5. same file: ~~`an unreadable live horizon refuses the manual scan without calling the API`~~ **replaced at ticket cutting (#1121), while question 1 is open:** `an unreadable live horizon keeps today's legacy body with no block and no new message` (both modes). The refusal waits for Kenneth's answer to question 1.
6. `resolveOptionsScanRequest.test.ts`: `the builder refuses a block that disagrees with the legacy fields`
7. `searchProfileSnapshot.test.ts`: `capture writes no engineSettings, so an unchanged old profile is not dirty`, and `update keeps a stored engineSettings`
8. `SavedScanReportInspector` test: `an older run without the block is compared on legacy fields; a new run compares the block`

**T4, `frontend/app/(frame)/screener/step-3-direction/__tests__/step3HorizonContract.test.tsx`** (page rendered with the existing mocks of `step3PipelineInspector.test.tsx`; `RunScanButton` and `runStockScanWithContinuation` with mocked `api.postScanBody`/`postStockScan`; scheduled body from `resolveProfileToScanRequest(captureCurrentSnapshot(mode))`):
1. `each preset button gives the manual and the scheduled request the same horizon fields`
2. `Custom keeps the previous range, then the typed range, and is range-derived` (SemiAnnual → Custom → 60/185)
3. `the range inputs clamp, and both resolvers agree on the clamped range`
4. `Reset to defaults clears the overrides and leaves the contract unchanged`
5. `a preset after Custom restores its fixed range`
6. `Intraday sends no params_horizon and Classic only`

T4-7, `frontend/__tests__/horizonContractReaders.static.test.ts`: `only the builders, the schedule resolver, the run paths, Step 3 inputs and the profile snapshot read the resolved horizon; no order, arm, send or phone module does`.

Commands (Python 3.11; check `python --version`):
`cd backend && python -m pytest -q tests/test_horizon_settings_contract.py tests/test_horizon_profiles.py tests/test_scan_schedule_entry.py tests/test_scan_schedule_request_builder.py tests/test_scan_schema.py tests/test_scan_report_lifecycle.py`
`cd frontend && npm run typecheck && npm run test -- --runInBand --testPathPattern='horizonContract|horizonRequestParity|step3HorizonContract|horizonPresets|scanScheduleResolve|resolveOptionsScanRequest|resolveStockScanRequest|stockScanRequestPins|stocksHorizonProfileRequests|searchProfileSnapshot|SavedScanReportInspector|RunScanButton|repriceHorizonPayload'`, then the full `npm run test` with no new failure.

**Sabotage (each shown red, then reverted, with the failing test names recorded):**
- the resolver returns the scoring bucket as the preset → T1-2, T2-2;
- drop `Object.freeze` → T1-8;
- remove the pending-engine validator → T2-5, T2-11;
- `tunedParamsHorizon('Intraday')` returns Swing → T1-1, T4-6;
- skip the hold-agreement check → T2-4;
- `stockScan.ts` goes back to parsing `context.horizon`, with an inconsistent context → T3-1;
- remove the builder's disagreement throw → T3-6;
- remove the `_DOMAINS` engine line → T2-13;
- revert the diff rule → T3-8;
- "Reset to defaults" also resets the horizon → T4-4.

## Out of scope

- Any Step 3 layout or control, and the advanced Q13 controls (02.3, batch A preview).
- Enhanced or Comparison activation, or any scoring change (02.2/02.3).
- `ScanRequestContext` echo, phone order, `AutoTradeArm` and `StockSendDialog`.
- Follow-approved-version (P10).
- A `scan_schedule.yaml` migration, a search-profile schema bump, DB migrations, real deliveries or broker writes.
- `analysisStore` bodies.
- A latent pre-existing edge, logged against main rather than fixed: a stale non-integer Custom hold makes today's scoring use the raw max while the rounded max is sent.

## Questions for Kenneth (numbered for `needs-kenneth`)

1. **New error sentence (blocks only T3's live-path refusal).** A corrupted or stale live horizon (unknown preset, fractional hold) would now refuse the manual run instead of silently scanning Swing or a rounded hold. **Recommendation:** one fixed sentence, "The holding horizon could not be read. Pick it again on Step 3.", shown through the existing scan-failed toast (options) and stock error line (stocks), instead of the misleading `STOCK_SCAN_SETTINGS_INVALID`. Screenshot on request. T1, T2 and the profile and schedule paths, which already show `err.message`, proceed regardless.
2. **Fractional or off-range saved holds (non-blocking).** Should the resolver refuse them (recommended: no silent number change, re-select on Step 3), or round first and derive from the rounded hold? Rounding changes the Classic horizon only for Custom maxima in (4, 4.5) and (20, 20.5).
3. **"Pins" (non-blocking).** Read as: a schedule entry pins contract v1 and engine settings v1 at save, freezes on dispatch and never re-resolves; re-saving the profile re-pins. Follow-approved stays P10. Please confirm.
4. **Pending engines (non-blocking).** Reject Enhanced and Comparison with 422, and refuse them in the resolver, rather than storing them and running Classic. Recommended, because forcing Classic is a silent fallback.
5. **File list (non-blocking).** `ScanRequest` is in `schemas/__init__.py`, so the new models go into `schemas/scan.py` as the ticket says and are wired there. `routers/stock_scan.py` needs tests only, no code. Three files outside the ticket list are required:
   - `scan_report_lifecycle.py`: one domain line;
   - `SavedScanReportInspector`: older runs are not flagged "Current controls differ";
   - `currentScanReportInputs.ts`.

   Recommendation: accept.

## Acceptance checklist

- [ ] Plan audit clean (fresh gate auditor, cap 3).
- [ ] T1–T4 built test-first; every sabotage shown red and reverted.
- [ ] Both commands green on Python 3.11. Base failures listed separately.
- [ ] No existing assertion edited, weakened or deleted.
- [ ] `git diff --stat` touches no migration, `scan_schedule_store` version, `CURRENT_SEARCH_PROFILES_SCHEMA_VERSION`, scanStore version, order or arm module, `.github/` or `.claude/`.
- [ ] Questions posted on #938.
- [ ] One `/pocock-code-review`; a clean gate audit; PR with `Door: two-way`.

## Evidence (build)

Observed 2026-12-25 while building T4. This records test runs only; no audit of the build is claimed here.

| Ticket | Commit | Tests observed |
|---|---|---|
| 938-T1 (#1119) | 419bb313 | `horizonContract.test.ts` 9 passed |
| 938-T2 (#1120) | 1a320d48 | `test_horizon_settings_contract.py` 46 passed; with the five other backend files of the command above, 169 passed (Python 3.11.18) |
| 938-T3 (#1121) | 2fcc3585 | `horizonRequestParity.test.ts` 6 passed; `resolveOptionsScanRequest` 12, `searchProfileSnapshot` 10, `SavedScanReportInspector` 46 passed (whole files) |
| 938-T4 (#1122) | the commit adding this section | `step3HorizonContract.test.tsx` 6 passed; `horizonContractReaders.static.test.ts` 1 passed |

Full frontend run with T4: `npm run typecheck` clean; `npm run test` 525 suites, 9034 tests, all passed. The full backend suite was not run for T4 (no backend change).

T4 sabotage, each shown red and then reverted:

- "Reset to defaults" also resets the horizon to Swing → `Reset to defaults clears the overrides and leaves the contract unchanged`.
- A `horizon_settings` reference in `lib/directOrder.ts` → the T4-7 reader pin.
- The stocks run path passes no contract to its builder → the six Step 3 tests.

T1–T3 sabotage (from the implementers' reports), each shown red and then reverted:

- T1: the resolver returns the scoring bucket as the preset → T1-1, T1-2, T1-3, T1-9; `Object.freeze` dropped → T1-8; `tunedParamsHorizon('Intraday')` returns Swing → T1-1, T1-9.
- T2: pending-engine validator removed → `test_pending_engines_are_refused[Enhanced|Comparison]`, `test_unknown_versions_and_extra_keys_are_refused[Enhanced|Comparison]`, `test_stock_scan_endpoint_refuses_a_pending_engine[Enhanced-422]`, `test_entry_with_a_pending_engine_is_refused_at_save`; hold agreement skipped → `test_block_and_legacy_fields_must_agree`; `_DOMAINS` engine line removed → `test_saved_report_request_keeps_the_block`; preset collapsed to its bucket in `check_horizon_settings` → `test_every_golden_case_validates_on_both_requests[Quarterly|SemiAnnual|Annual]`, `test_semiannual_keeps_its_identity_and_scores_position`, `test_requests_without_the_block_are_unchanged`, `test_last_stock_request_round_trip_keeps_the_block`.
- T3: `stockScan.ts` back to parsing `context.horizon` → T3-1; options / stocks builder disagreement throw removed → `the builder refuses a block that disagrees with the legacy fields` / `the stocks builder refuses …`; diff rule reverted → T3-8; current inputs without the block → `the current-controls inputs carry the block for a readable context`; engine check removed from `readHorizon` → T3-3.

## Review (one `/pocock-code-review`, 2026-12-25; not an audit round)

Standards: no hard violation; judgement-call smells only (the preset table is mirrored in both languages, as CODING_STANDARDS §2 requires; the agreement check exists in both request models and both builders; legacy fields travel beside the block; `readHorizon` vs `resolveHorizon` naming). Spec: no blocking gap. Fixed once: the sabotage test names above (spec a2) and question 2's wording on #938 (spec a3). Logged, not changed: `RunScanButton`, the options branch of `currentScanReportInputs` and `scanScheduleResolve` still compute the legacy `horizon` with today's expression and pass the contract beside it. The values are equal by construction, and the builder throws on any disagreement, so no request can carry two different horizons (spec a1). An unreadable live stocks context still parses the display string (today's body, per the amendment). The saved-run comparison reports "differ" when an older-format live context has no block and the frozen run has one.
