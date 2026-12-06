# MOBILE-P2-SCAN-JOBS - plan (draft 2, plan-audit clean)

Board item #720 is the tracking issue. Design source: `docs/superpowers/specs/2026-12-06-phone-order-workflow/README.md` (decisions 4, 7, 8; merged in PR #785) and the issue scope. Blocker `MOBILE-P1-ACCESS-READONLY` shipped (PR #773).
**Status: plan audit clean after 2 rounds; no tickets yet, no code.** Two decisions below are marked **Needs Kenneth**; each has a default the plan builds on if he does not object.

Scope: Kenneth starts a saved scan (Options or Stocks) from the phone, it runs on the mini PC as a background job that survives the phone sleeping, he is told when it finishes (Telegram and Web Push), and he reviews the results on the phone. Each saved scan shows its last-run information.
Out: placing orders (#721), Pre-Breakout (see D5), profile editing (stays on the PC), scheduled-run UI on the phone (the existing PC scheduler is unchanged), Watch/Alert writes from the phone.

## Decisions

| Id | Decision |
|---|---|
| D1 | **A "saved scan" on the phone is an existing scan-schedule entry** (`/api/scan-schedule`, YAML store). It already holds `profile_id`, `profile_name`, `mode` and a fully resolved `resolved_request`, so no Python port of the TypeScript profile resolver is needed (that resolver reads desktop stores, which the phone must not import). The phone start API takes an `entry_id`, runs that entry's `resolved_request`, and ignores the entry's `enabled` flag (a disabled entry is "phone/manual only"). **Needs Kenneth:** this means a profile appears on the phone only after he has a schedule entry for it on the PC. |
| D2 | **Jobs run through the globals-free cores** (`_execute_scan_core`, `_execute_stock_scan_core`) exactly as `_run_scheduled_entry` does (and, like a scheduled run, become the category's latest scan report; see item 3). Never `POST /api/scan` / `/api/stock-scan`: those set `_last_result` and can fire the auto-trader. A phone job never changes the desktop's "last scan" and never touches auto-trade. |
| D3 | **One scan at a time on the mini PC.** Jobs and scheduled runs share one semaphore; a job waiting for it has status `queued`. Single uvicorn worker is already a documented requirement. |
| D4 | **Retention:** after every job finishes, delete finished jobs older than 14 days and any finished job beyond the newest 30. Running/queued jobs are never deleted. A job whose results are from an earlier trading day (New York calendar date of `finished_at`) opens with "stale since <time>". |
| D5 | **Pre-Breakout is not part of this phase.** It has no saved-profile start path (its sub-modes live in the page), and "Watch and Alert" from the phone are writes that need their own guard allowances. Follow-up. **Needs Kenneth** only if he wants it in. |
| D6 | **Web Push is built here** (its first consumer, per the P1 plan Q4) as the last two tickets, so Telegram-only can ship first if Web Push proves heavy. VAPID variables are named `PUSH_VAPID_*`, never `MOBILE_*` (any `MOBILE_*`/`WEBAUTHN_*` variable switches the guard on). |
| D7 | The phone's list and results are **not stored offline** (no seventh IndexedDB part): starting and reviewing a job needs a connection, and the screen says so when offline. The six-part snapshot and its version are untouched. |

## Gate exposure (`audit_rule`)

- **A write reaching the broker or data it should not.** The guard gets its first phone write. The allowlist is exact `(method, path)` pairs, applied only after the session check, never touching `/broker`, `/auto-trade`, `/settings/credentials`. Tested over every registered route (the existing walk), with an explicit exemption list that is itself pinned.
- **Corrupt persisted data.** New `scan_jobs` and `push_subscriptions` tables: additive reversible migration tested on SQLite and Postgres; results stored with `allow_nan=False`; a job can never be stuck "running" after a restart (startup marks them `interrupted`); retention never deletes a live job.
- **A wrong number shown as a result.** The job stores the unmodified `persisted_result(...)` the scheduler already stores; the phone card reads fields, computes nothing. Counts by status are derived from stored candidates by one function with a test against a fixture result.
- Not gate-level (logged, not fixed in-branch): wording, layout polish, Telegram text style.

## Facts found in the code (verified 2026-12-06 on origin/main 220a2ec9)

- `POST /api/scan` (`routers/scan.py:2432`) and `POST /api/stock-scan` (`routers/stock_scan.py:1921`) are synchronous, set the `_last_*` globals, and `/api/scan` can fire the auto-trader.
- `services/scan_schedule_scheduler.py` `_run_scheduled_entry` (:130-205) already builds the request from an entry (including refusing legacy cap units and dropping `min_stock_score`), runs the cores under `_SCHEDULED_SCAN_SEMAPHORE`, stores `persisted_result`, and notifies through `notify_enabled_channels` (:92-125).
- `run_reported_scan` (`services/scan_report_lifecycle.py:351`) already saves `cancelled` on `asyncio.CancelledError` and re-raises, so cancelling an `asyncio.Task` is supported. There is no cancel endpoint.
- `scheduled_scan_runs` prunes by age only; `scan_reports` keeps latest per category. No job table exists. Table pattern: standalone `DeclarativeBase` + Alembic migration + SQLite bootstrap in `main.py` lifespan.
- `MobileAuthGuard` refuses every non-GET from the edge at `mobile_auth_guard.py:305` and pins "read-only" in `describe_policy`, `test_mobile_auth_guard.py:576`, and the route walk `test_mobile_auth_guard_app.py:106-160` (`probed == refused >= 50`).
- The phone's static test allows request methods only in `lib/mobile/passkey.ts`, forbids stores, `lib/api.ts`, `searchProfilesStore`, `scanScheduleResolve`, any module path matching `stockscan|dialog|broker|...`, and any package but `react`, `react/jsx-runtime`, `lightweight-charts`. The network test presses every control and asserts the exact POST set.
- No Web Push code exists (no VAPID, no `push` handler in `public/m-sw.js`, no subscription table).
- Telegram is `notify_enabled_channels(subject, plain, html)`; Telegram uses HTML parse mode (escape with `html.escape`).

## Design

### Backend
1. **Model `ScanJob`** (`models/scan_job.py`, own base, Alembic migration, SQLite bootstrap): `id` (uuid4 hex), `entry_id`, `profile_id`, `profile_name`, `mode`, `status` (`queued|running|succeeded|failed|cancelled|interrupted`), `created_at`, `started_at`, `finished_at`, `error`, `candidate_count`, `status_counts_json` (PASS/CAUTION/REJECT), `regime` (text from the result), `summary` (e.g. "Bullish Swing"), `result_json` (nullable, only on success).
2. **Shared request builder.** Extract the entry-to-request code from `_run_scheduled_entry` into one function used by both the scheduler and the job runner; the scheduler's behaviour and tests are unchanged (a characterization test lands first).
3. **Runner** (`services/scan_job_runner.py`): `start(entry_id)` creates the row (`queued`), spawns an `asyncio.Task`, registers it in a module dict; the task takes the shared semaphore, sets `running`, runs the core under `run_reported_scan` with the trigger `scheduled` (audit r1: `begin_run` sets the category's head to the newest run whatever the trigger, so **a phone job becomes the desktop's "latest attempt" for that category, exactly as a scheduled run does today; this is accepted, documented in SETUP.md, and no `job` trigger is added**; the globals `_last_result`/`_last_request` and the auto-trader are untouched because the cores are called directly), stores the result, sets the terminal status, prunes (D4), notifies. A second start for an entry that already has a `queued`/`running` job returns that job (409 with the existing id); the check is atomic: a **partial unique index on `entry_id` where status in (`queued`,`running`)`**, with the insert's IntegrityError mapped to the 409 (audit r1 F4), tested with two concurrent starts. `cancel(id)` cancels the task; a queued job is cancelled before it takes the semaphore; **a `queued`/`running` row with no live task (after a restart) is set to `cancelled` by `cancel`**. `recover_interrupted_jobs()` runs in lifespan next to `recover_interrupted()` and marks **both `queued` and `running`** rows `interrupted` (F4), so no row can stay live without a task.
   **Error text (audit r1 F3).** The job `error` column, the API, Telegram and push use only a fixed code allowlist: `scan_failed`, `cancelled`, `interrupted`, `legacy_cap_units` (with its fixed message), mirroring the scheduler (`error = str(exc)` only for `_LegacyCapUnitsError`, otherwise `scan_failed`). Never `str(exc)` otherwise. Push text carries counts and labels only. Test: a scan that raises an exception containing a token-like string; assert the string appears nowhere in the stored row, any API response, the Telegram text or the push payload.
4. **Router `/api/scan-jobs`:** `POST` `{entry_id}` -> 202 job summary; `GET` -> summaries newest first plus `lastByEntry` (last-run info per saved scan: state, `finished_at`, counts, regime, candidate count); `GET /{id}` -> summary + compact candidates (symbol, price, score, status, regime alignment, IV rank, event gate, reward/risk, stale flag) projected from `result_json`; `POST /{id}/cancel`. `GET /api/scan-jobs/entries` lists the saved scans the phone may start (id, label, mode, profile name, direction/horizon text).
5. **Notification.** On `succeeded` / `failed`: Telegram via `notify_enabled_channels` ("Scan done: 12 candidates, Bullish Swing" / "Scan failed: <reason>") copying the scheduler's try/except; Web Push (D6) to every stored subscription with the same text and a click target `#/scan/<id>`. A notification failure never changes the job's status.
6. **Guard allowance.** In `MobileAuthGuard`, after the session check and before the read-only refusal, allow exactly: `POST /api/scan-jobs`, `POST /api/scan-jobs/{id}/cancel` (id = 32 hex), `POST /api/push/subscribe`, `DELETE /api/push/subscribe`. **Order and matching (audit r1 F1):** `_is_denied` runs **before** the allowlist (so a denied spelling can never be rescued by it); the allowlist matches the **raw `scope["path"]` only**, requires `raw == normalise_path(raw)`, uses no `root_path` alternative and no `_candidate_paths` (any-spelling matching is right for deny, wrong for allow), and is an exact `(method, path)` match with the id as exactly 32 lowercase hex. Pinned tests, each expecting 403: `/broker/../api/scan-jobs`, `//api/scan-jobs`, `/api/scan-jobs/` (trailing slash), `/api/scan-jobs/%2e%2e/...`, a `root_path` variant, a 33-hex and an uppercase id, and `PUT`/`PATCH` on the four paths. `describe_policy` text, `docs/mobile/SETUP.md` (table :40-50, :115, :243, :456) and the pinned tests are updated in the same ticket; the route walk gets one exemption list of exactly those four routes plus a test that every other non-GET still returns 403 and that `POST /api/scan-jobs` without a session returns 401.
7. **Web Push** (`PUSH_VAPID_PUBLIC_KEY`, `PUSH_VAPID_PRIVATE_KEY`, `PUSH_VAPID_SUBJECT` in config; unset = push disabled, endpoints return 503, Telegram unaffected): `push_subscriptions` table (endpoint unique, keys, created_at, last_error), `POST/DELETE /api/push/subscribe`, `GET /api/push/public-key` (GET, so already allowed), sender with `pywebpush`, dropping a subscription on 404/410.
   **SSRF defence (audit r1 F2):** `subscribe` accepts only an `https` endpoint whose host is on a fixed allowlist of push services (`fcm.googleapis.com`, `*.push.services.mozilla.com`, `*.notify.windows.com`, `web.push.apple.com`), rejects IP literals, userinfo and non-443 ports, and the sender re-checks the host at send time, resolves it and refuses private/loopback/link-local results, and **does not follow redirects**. Caps: 10 subscriptions, key fields length-limited and base64url-validated. One test per rejection.

### Phone
8. **Second writer module** `lib/mobile/scanJobs.ts` (and `lib/mobile/pushSubscribe.ts`): the only places besides `passkey.ts` that set a request method; the static test gets matching exemptions with exact-target assertions (targets limited to `/api/scan-jobs…` and `/api/push/subscribe`; methods limited to POST/DELETE).
9. **Scan tab** (`#/scan`, `#/scan/<jobId>`, a fifth tab in `router.ts`; `router.test.ts` extended): list of saved scans with last-run info, Start / Cancel, running state polled every 5 s while a job is live (not the 30 s part poll); result list; compact candidate card with score, regime, IV rank, event gate, reward/risk and REJECT/CAUTION always visible; "stale since <time>" banner (D4); offline message (D7). Component folder `components/mobile/ScanJobs/` (name avoids the forbidden path words).
10. **Push on the phone:** "Turn on notifications" button on More (one permission prompt, one subscribe POST), `push` and `notificationclick` handlers in `public/m-sw.js` (payload is text only, click opens `#/scan/<id>`), `CACHE_NAME` bumped, `serviceWorker.test.ts` extended.
11. **Tests that pin read-only are updated in the same tickets that change behaviour:** network test (`CEREMONIES` becomes an allowed-writes list, `BODIES` entries, the press-everything exception list), `mobileData`/`mobileParts` tests if a part is added.

## Tickets (cut only after the plan audit is clean)

| # | Ticket | Blocked by |
|---|---|---|
| T1 | `scan_jobs` model, migration (SQLite + Postgres), store, retention function, stale/status-count helpers, tests | none |
| T2 | Characterization test + extract shared entry-to-request builder from the scheduler | none |
| T3 | Job runner (queue, semaphore, cancel, recover-interrupted, trigger check) + router `/api/scan-jobs` + Telegram notify | T1, T2 |
| T4 | Guard allowlist for the four routes, policy text, SETUP.md, pinned backend tests, route-walk exemption | T3 (route names) |
| T5 | Web Push backend: subscriptions table/migration, VAPID config, sender, endpoints | T1, T4 |
| T6 | Phone: `scanJobs.ts` writer, Scan tab, list/detail/cards, stale banner, router, static + network tests | T3, T4 |
| T7 | Phone: subscribe flow, SW push handler, `CACHE_NAME`, SW tests | T5, T6 |
| T8 | `docs/mobile/SETUP.md` phone section, `CLAUDE.md` mobile section, state record | T6, T7 |

## Verification the coordinator runs

- Backend suite on Python 3.11; frontend `npm run typecheck` and `npm run test`; `npx playwright test --config=playwright.mobile.config.ts`.
- Runtime evidence: start the backend with a mobile guard configured, drive `POST /api/scan-jobs` through a request carrying the edge header and a session against fixture data, show the job reaching `succeeded`, a second concurrent start returning 409, a cancel, and a restart marking a running job `interrupted`.
- Not verifiable by agents (recorded as such): real Xiaomi phone, real Telegram delivery, real push delivery over Caddy HTTPS.

## Needs Kenneth before final acceptance

1. D1: is "a saved scan on the phone = a schedule entry on the PC" acceptable?
2. D6: Web Push in this phase (default) or Telegram first and push as its own item?
3. D5: Pre-Breakout and Watch/Alert from the phone as a later item (default).
4. Real-phone and real-notification checks are his.

## State / audit

`audit_rounds: 0` (code), `audit_clean: false`, **`plan_audit_clean: true`** (plan round 2, fresh gate-auditor, reviewed `7b89b808..68e6d786`, 0 gate findings; Kenneth kept the D1/D5/D6 defaults on 2026-12-06). Plan audit: round 1 (fresh gate-auditor) found F1 guard allowlist bypass via path normalisation, F2 push-subscribe SSRF, F3 error text leak, F4 stuck `queued` rows after restart; all fixed in this draft. Round 2 reviews only those fixes and their interactions. Cap: three rounds. No ticket exists yet.
