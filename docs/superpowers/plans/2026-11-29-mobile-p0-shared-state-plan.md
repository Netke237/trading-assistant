# MOBILE-P0-SHARED-STATE — plan (draft 1)

Board item #723. Scope, decision and acceptance are in the item body; the per-store check is the comment on #723 (2026-11-29). This plan covers tickets 2-6. Phone UI, PWA, VPN and notifications are out (#719+). Journal, notes, portfolio are already backend-synced and untouched.

## Gate exposure (audit_rule)
- **Wrong number on a broker order / risk limit**: risk limits drive position sizing and the Step 7 / SendToBrokerDialog pre-checks. A stale local limit must never be used silently.
- **Corrupt or lost persisted data**: the legacy-upload path can lose a user's watchlist, starred contracts or search profiles if it clears local before the backend has them.

## Shared client mechanism — `frontend/lib/legacyUpload.ts` (ticket 2, before any store)
`migrateLegacyIfBackendEmpty({ key, parse, fetchBackend, isEmpty, upload })`:
1. Read the raw persisted payload at `key` (existing key, never renamed) and run it through that store's existing exported `migrateX()` so every historical version is understood.
2. `fetchBackend()`. If it fails (throws / non-2xx) -> return `'backend-unreachable'`; local copy untouched.
3. Backend non-empty -> local is discarded **only after** the backend read succeeded (backend wins; data already there is never overwritten). Backend empty and local non-empty -> `upload()`; then **re-fetch** and verify every uploaded item is present; only then `localStorage.removeItem(key)`. Any failure at upload or verify -> local untouched, retried next load.
4. Single-flight per key (module-level promise) so two tabs / StrictMode double-mounts do not double-upload; uploads are idempotent per store (POST of an existing symbol/contract/profile id is a no-op).
5. After migration the store no longer calls `persist()` for the migrated data (precedent: `journalStore`, `notesStore`). The legacy key is only read, then removed.
Tests: unreachable, upload fails midway, verify mismatch, backend non-empty wins, double mount, malformed/old-version payload.

## Tickets
| # | Ticket | Layer | Blocked by |
|---|---|---|---|
| 2 | `legacyUpload` helper + tests | frontend lib | — |
| 3 | **Risk**: app-wide hydration from `GET /settings/risk`; backend wins; unreachable -> store status `'unreachable'`, a visible warning, and Step 7 / SendToBrokerDialog / AutoTradeArm size/send checks disabled with the reason (no stale local fallback). Order endpoints already admit exposure from the server value (`broker.py` `exposure_hooks.admit`, `portfolio_risk.account_value`); add a test pinning that a client-sent limit cannot loosen it. `portfolioValueUpdatedAt` moves server-side (new field in the risk yaml, GET/POST). Daily counter/metrics stay local (not shared data). | backend + frontend | 2 |
| 4 | **Watchlist**: endpoints exist; read via `/api/watchlist`, WatchStar writes the backend first; legacy upload per helper (SEED_SYMBOLS are not uploaded unless the user's local list differs from the seed). | frontend | 2 |
| 5 | **Watched contracts** incl. grading on upload (existing POST accepts grading). | frontend | 2 |
| 6 | **Search profiles**: new `search_profiles` table + Alembic migration + `GET/POST/PUT/DELETE /api/search-profiles` (id stable, client-generated, so `resyncScheduleEntriesForProfile` keeps working); store reads/writes backend; legacy upload per helper. | backend + frontend | 2 |
| 7 | **Alert config** (`alertStore.config`) via existing `/settings/alert-delivery` — **waiting on Kenneth's answer** (see #723 comment). | — | Kenneth |
| — | Auto-trade prefs and scan params: **not planned**; revisit only if #719 phone screens need them. | — | Kenneth |

Tickets 3-6 are disjoint files and may run in parallel after 2; each is one layer or ≤500 lines for the audit.

## Per-ticket acceptance (each)
- Reads/writes through the backend; reload and a second browser show identical data (test with two store instances over one fake backend).
- Existing localStorage migrates without loss; failed-upload and backend-down cases tested; typecheck + full tests green.

## Risk-specific behaviour, defined
Backend unreachable at load or on refresh: `limits` are `null`, UI shows "Risk limits unavailable — backend unreachable", every action that needs a limit is disabled (not defaulted). A reachable backend replaces the value on every focus/refresh, so a limit changed on one device reaches the other.

## State / audit
`PROJECT_STATE.json`: move the item from `task_backlog.items` to `phases[]`, `active_phase: MOBILE-P0-SHARED-STATE`. Plan audit (fresh gate-auditor, cap 3) before tickets are cut; code audit once over the integrated diff (cap 3).
