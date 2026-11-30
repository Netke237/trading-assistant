# MOBILE-P0-SHARED-STATE — plan (draft 1)

Board item #723. Scope, decision and acceptance are in the item body; the per-store check is the comment on #723 (2026-11-29). This plan covers tickets 2-6. Phone UI, PWA, VPN and notifications are out (#719+). Journal, notes, portfolio are already backend-synced and untouched.

## Gate exposure (audit_rule)
- **Wrong number on a broker order / risk limit**: risk limits drive position sizing and the Step 7 / SendToBrokerDialog pre-checks. A stale local limit must never be used silently.
- **Corrupt or lost persisted data**: the legacy-upload path can lose a user's watchlist, starred contracts or search profiles if it clears local before the backend has them.

## Shared client mechanism — `frontend/lib/legacyUpload.ts` (ticket 2, before any store)
`migrateLegacyIfBackendEmpty({ key, parse, fetchBackend, isEmpty, upload })`:
1. Read the raw persisted payload at `key` (existing key, never renamed) and run it through that store's existing exported `migrateX()` so every historical version is understood.
2. `fetchBackend()`. If it fails (throws / non-2xx) -> return `'backend-unreachable'`; local copy untouched.
3. **Merge by key, never discard** (audit r1 F1). Compute local items whose id / symbol / contract_id is missing on the backend and upload only those. Backend wins only on a conflict for the *same* key. Then re-fetch and verify by **deep equality of each uploaded item** (not id presence). Only when every local item is present and equal is the local copy removed. Any failure -> local untouched, retried next load.
3a. **Never destroy bytes the app cannot represent** (audit r1 F2). If the stored `version` is above the store's current schema, or `migrateX` reports a dropped field (e.g. `legacyTargetPctDropped`), do not upload and do not remove: leave the key as is and surface a warning. Before the first `removeItem`, copy the raw payload to a backup key `bamendjou:legacy-backup:<key>`; the backup is deleted only on a later load that finds the backend still equal to it. Search-profile snapshots are stored as an opaque JSON column plus `schema_version`, so no field is dropped by a typed schema.
4. Single-flight per key (module-level promise) so two tabs / StrictMode double-mounts do not double-upload; uploads are idempotent per store (POST of an existing symbol/contract/profile id is a no-op).
5. After migration the store no longer calls `persist()` for the migrated data (precedent: `journalStore`, `notesStore`). The legacy key is only read, then removed.
Tests: unreachable, upload fails midway, verify mismatch, backend non-empty wins, double mount, malformed/old-version payload.

## Tickets
| # | Ticket | Layer | Blocked by |
|---|---|---|---|
| 2 | `legacyUpload` helper + tests | frontend lib | — |
| 3a | **Risk backend**: `portfolioValueUpdatedAt` server-side (risk yaml, GET/POST); pin test that a client-sent limit cannot loosen the server order admission (`broker.py` `exposure_hooks.admit`). | backend | — |
| 3b | **Risk client**: tri-state `riskStatus` = `loading` / `ready` / `unavailable` (audit r1 F3); `limits` readable only when `ready`; any non-2xx (incl. the 422 invalid-account-value) = `unavailable`; store initial state is `loading`, never `DEFAULT_LIMITS`. App-wide hydration + refresh on focus; backend wins. Every consumer is enumerated and gets a test that no sizing, scan request or exposure metric is produced unless `ready`, and shows "Risk limits unavailable" instead: `lib/stockScan.ts` (`scanSizingFromRisk`), `lib/portfolioStore.ts` (`accountValue()` drops its `|| 100_000` default; `toBackendPayload(p, portfolioValue = 100_000)` at ~line 333 loses its default and its callers fail when the value is unavailable), **Settings `RiskForm` (`app/(frame)/settings/page.tsx` ~1369-1460): read-only with Save disabled while `riskStatus` is not `ready`; `setLimits` and `saveRiskSettings` refuse limits not loaded from the backend; the save payload is built from the server's last-read object, never from `DEFAULT_LIMITS` or merged store defaults** (audit r2 F1), `lib/currentScanReportInputs.ts`, `lib/scanScheduleResolve.ts`, `TradeCard`, `StockPositionCard`, `RiskPanel`, portfolio `EditDrawer`, `step-4-prebreakout` page + `SelectedStockContext`, Step 7, `SendToBrokerDialog`, `AutoTradeArm`. A 3b test greps the frontend for `|| 100_000`, `= 100_000` and `DEFAULT_LIMITS` fallbacks outside the store's definition. Daily counter/metrics stay local. Split into 3b-1 (store + lib consumers) and 3b-2 (component consumers) so each stays near 500 lines. | frontend | 2, 3a |
| 4 | **Watchlist**: endpoints exist; read via `/api/watchlist`, WatchStar writes the backend first; legacy upload per helper (SEED_SYMBOLS are not uploaded unless the user's local list differs from the seed). | frontend | 2 |
| 5 | **Watched contracts** incl. grading on upload (existing POST accepts grading). | frontend | 2 |
| 6 | **Search profiles**: new `search_profiles` table + Alembic migration + `GET/POST/PUT/DELETE /api/search-profiles` (id stable, client-generated, so `resyncScheduleEntriesForProfile` keeps working); store reads/writes backend; legacy upload per helper. | backend + frontend | 2 |
| 7 | **Alert delivery config** (Kenneth 2026-11-30: `alertStore.config` only; auto-trade prefs and scan params stay local). See section "Ticket 7: alert delivery config" below. | backend + frontend | — |
| — | Auto-trade prefs and scan params: **stay local** (Kenneth 2026-11-30); revisit only if #719 phone screens need them. | — | — |

Tickets 3-6 are disjoint files and may run in parallel after 2; each is one layer or ≤500 lines for the audit.

## Per-ticket acceptance (each)
- Reads/writes through the backend; reload and a second browser show identical data (test with two store instances over one fake backend).
- Existing localStorage migrates without loss; failed-upload and backend-down cases tested; typecheck + full tests green.

## Risk-specific behaviour, defined
Backend unreachable, non-2xx, or still loading: `riskStatus` is not `ready`; `limits` are unreadable, UI shows "Risk limits unavailable — backend unreachable", every action that needs a limit is disabled (not defaulted). A reachable backend replaces the value on every focus/refresh, so a limit changed on one device reaches the other.

## State / audit
`PROJECT_STATE.json`: move the item from `task_backlog.items` to `phases[]`, `active_phase: MOBILE-P0-SHARED-STATE`. Plan audit (fresh gate-auditor, cap 3) before tickets are cut; code audit once over the integrated diff (cap 3).

## Ticket 7: alert delivery config (stage opened by Kenneth 2026-11-30)
Today `/settings/alert-delivery` (GET/POST, `settings.yaml` block `alert_delivery`) already drives the server monitors, but the browser keeps its own copy in `alertStore.config` and syncs it only while the Alerts page is open, with three defects: (a) the page POSTs a hard-coded `masterEnabled: true`, so any edit silently re-enables a master switch that was off on the server; (b) when the GET fails the page marks itself loaded and its next edit POSTs the stale local copy over the server's; (c) both calls swallow errors (`.catch(() => {})`), so a failed save looks saved. A second device sees changes only after visiting the Alerts page.

**Server-owned fields (8):** `masterEnabled`, `enabledTypes`, `dedupWindowMinutes`, `reminderIntervalHours`, `retentionDays`, `positionAlertRetentionDays`, `checkIntervalSeconds`, `positionSustainMinutes`. **Device-local, unchanged:** `soundEnabled`, `keepAlertsDays`, toasts, `firedAlerts`, `suppressedAlerts`, `episodes`.

**Backend:** `GET /settings/alert-delivery` also returns `configured: bool` (the `alert_delivery` block exists in `settings.yaml`); POST body and clamping unchanged. Test: absent block -> `configured:false` + defaults; after POST -> `configured:true`.

**Client:** `deliveryStatus: 'loading'|'ready'|'unavailable'` plus `serverDelivery` (the last object read) and `masterEnabled` in `alertStore`. `StoreHydration` loads it at app start and on window focus; on `ready` the 8 fields in `config` are replaced by the server's (backend wins). `config` stays persisted as a last-known cache used only for local toast dedup and display; it is never the source of a write. A write (`setDeliveryConfig(patch)`) is allowed only when `ready`. **Writes are serialized (audit r1 F1):** the store keeps one promise chain and a `pendingWrites` counter; each queued write reads the latest confirmed `serverDelivery` when it RUNS (not when it was requested), applies its patch, POSTs, and on success replaces `serverDelivery` and the 8 `config` fields with the server's response (post-clamping). A focus/refresh GET is skipped while `pendingWrites > 0` and its result is dropped if a write started after it began. `masterEnabled` always comes from `serverDelivery`, never hard-coded. On failure the server value is kept, `error` is set and the call returns false; later queued writes still run from the last confirmed value. The Alerts page commits number inputs on blur/Enter (not per keystroke); toggles call the store directly and queue. The Alerts page loses its own fetch/POST effects and calls the store; the 8 controls are disabled with "Delivery settings unavailable" when not `ready`; `soundEnabled` and `keepAlertsDays` stay editable.

**Legacy local config (audit r1 F2):** the cached `config` is never overwritten until it is safe. Rules, one per case:
- `configured:false` and the cached delivery fields equal `DEFAULT_CONFIG`: nothing to migrate, status `ready`.
- `configured:false` and they differ: upload them once with POST, then re-GET and verify equality (after the server's clamping). Success: status `ready`. **Upload or verify failure: `deliveryStatus` stays `unavailable`** (controls disabled, "Delivery settings unavailable"), the cache is untouched, no replace happens, retry on the next focus/load. The page therefore never shows legacy values that are not live, and never loses them.
- `configured:true` and the cache differs from the server: write the cache to `bamendjou:legacy-backup:alert-delivery` first (once; an existing backup is never overwritten), then the server wins and replaces the 8 fields.
- Malformed cache: ignored, defaults used for the comparison, raw text backed up first.
- The controls display only the 8 fields as last confirmed by the server (`ready`), never an unconfirmed cache.

**Tests (each failing first):** backend `configured` flag; store: backend wins, second-instance sees the first's write, backend down -> `unavailable` + write refused + no POST, failed POST -> server value kept + `error`, `masterEnabled:false` survives an unrelated edit, two rapid edits to different fields with the first response delayed (both persist), a focus GET during a pending write (dropped), a failed write followed by a queued one, legacy upload success / upload failure (stays `unavailable`, cache untouched) / verify failure, differing cache backed up before replace; page: controls disabled when not ready, no fetch in the page. Typecheck and the related suites green.
