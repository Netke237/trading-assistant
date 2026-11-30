# NOTIFY-DELIVERY-HEALTH — plan

Problem: Gmail alerts failed silently for ~3 months (535, revoked App Password).
`dispatch._safe_notify` swallows the failure into the log; Telegram kept working,
so nothing in the app showed it. Surface a failing channel in the DOCC-5
config-health banner and TopBar chip.

## Design (smallest change that keeps the DOCC-5 gate)

### Backend
1. New `backend/app/services/notifications/channel_health.py`: in-memory
   `{channel: {ok, at, reason}}` behind a lock.
   - `record_success(channel)`, `record_failure(channel, reason)`.
   - `reason_for(channel, exc)`: FIXED strings only, never `str(exc)`:
     Gmail `SMTPAuthenticationError` -> `Gmail rejected the login`;
     other `SMTPException`/`OSError`/timeout -> `Gmail could not reach the mail server`;
     Telegram `httpx.HTTPStatusError` 401/403/404 -> `Telegram rejected the bot token or chat id`,
     other HTTP status -> `Telegram returned an error`; `httpx.HTTPError`/`OSError` ->
     `Telegram could not be reached`; anything else -> `<Channel> send failed`.
     A send that returns False (enabled but credentials missing) -> `<Channel> is not configured`.
   - `failures(enabled: set[str])`: list of `{channel, message, at}` for channels whose
     LAST observation failed AND that are currently enabled in settings.yaml (disabling a
     channel clears its warning at once). `message` is the reason, `at` is epoch seconds.
2. Observation points: `dispatch._safe_notify` (success -> `record_success`; exception or
   False -> `record_failure`; logging unchanged except no new secrets) and
   `chart_alerts.test_notification` (both channels: success / each failure branch). A
   test-button failure therefore counts, and a later successful send clears it.
3. `GET /api/config/health` (routers/config.py): `report = config_health.report()` then
   `report["delivery"] = channel_health.failures(<enabled channels from read_notification_config>)`.
   `config_health.py` itself (heavily gated) is NOT touched. The route must still never
   500, and a failure to compute delivery must not read as green: on exception, log (no
   exception text in the payload) and return one entry
   `{channel: "", message: "Delivery status could not be read", at: 0}` (fail loud). An
   unreadable settings.yaml (`read_notification_config` readable=False) is treated the same way.
4. `ok` keeps meaning "config files clean" (unchanged contract; no consumer reads `ok` except
   `parseConfigHealth` and tests). The tier, not `ok`, decides what the user sees.
5. Memory only: a restart forgets the failure until the next real attempt. Accepted and
   documented in the module header; persisting would add a DB/file write path for little gain.
6. Tiny fix: correct the comment at `notification_settings.py:35` (password IS persisted to
   `config/settings.yaml` by `save_notifications`; Telegram token likewise — check and fix both).

### Frontend
1. `parseConfigHealth`: new REQUIRED key `delivery`: array of `{channel: string, message: string,
   at: number}`; refuses otherwise (DOCC-3 precedent: parser refuses, never repairs).
   Missing key = old backend = refused = tier `unknown`, which is the safe direction.
2. `tierOf`: new tier `delivery`, after `stale`, before `multiworker`:
   `error > stale > delivery > multiworker > warning > clean`. A report with any `delivery`
   entry can never be `clean`, so no false green.
3. `fingerprintOf` includes delivery lines (collapse resets when the failure set changes);
   `TIER_TONE.delivery = 'caution'`; `TIER_SHORT_LABEL.delivery = 'Alerts failing'`.
4. Banner headline for tier `delivery`:
   `"<Gmail|Telegram> alerts are failing: <reason>. Open Settings > Notifications."`,
   one sentence per failing channel; detail list "Alert delivery" with last-attempt time.
   `alsoCounts` / detail show delivery lines under error/stale too so they are never hidden.
5. Chip: label `Alerts failing`, caution tone, same click-to-banner behaviour (reads via
   `useConfigHealthView`, no tier logic of its own).
6. Fixtures: `testFixtures/configHealth.ts` (`delivery: []` in all, plus `DELIVERY_REPORT`),
   `e2e/fixtures/api-mocks.ts`.

### Tests (written first)
Backend: reason mapping contains no secret (password/token/exception text never appears in
payload or logs); success after failure clears; disabled channel not reported; dispatch
failure/False/success; test endpoint failure then success; health route includes `delivery`,
`ok` unchanged, route never 500s when delivery step raises; Telegram 401 maps correctly.
Frontend: parser accepts/refuses `delivery`; tierOf precedence table incl. delivery+stale,
delivery+warning, delivery with aged report -> `unknown`; fingerprint; banner headline and
details; chip label; store test.

### Non-goals
No persistence, no new endpoint, no retry/backoff, no change to alert dispatch behaviour.

## Gate
False green: a failing channel must never show `Config OK`; payload and logs carry only fixed
reason strings (no password, token, chat id, recipient or exception text).

## Round-1 audit fixes (plan revision 2)

F1 (test button must not clear a real failure). `test_notification` records an observation
ONLY when the request carries no credential override (`smtp_user`, `smtp_password`, `to` for
Gmail; `bot_token`, `chat_id` for Telegram all empty), i.e. when it exercised the SAVED
config the real alerts use. A test with typed-in, unsaved values records nothing in either
direction. `_safe_notify` is the other observer and always uses saved config.

F2 (logs). The guarantee is scoped and made true: the payload carries only fixed reason
strings, and the failure log line in `_safe_notify` is changed to
`Alert notification failed (channel=%s reason=%s type=%s)` using the fixed reason and
`type(exc).__name__`, WITHOUT `exc_info` (httpx errors embed the token-bearing request URL).
Existing INFO lines that name a recipient/chat id are out of scope and unchanged; the test
asserts the failure line and payload contain no password/token/URL/exception text.

F3 (restart false green). The last outcome per channel is persisted to
`backend/data/notification_channel_health.json` (gitignored), written atomically (temp file +
`os.replace`) on each CHANGE of outcome only (not every send), read at first use. Content:
`{channel: {ok, at, reason}}`, reason from the fixed set. A file that exists but cannot be
read/parsed is treated as unknown and surfaces as the fail-loud `delivery` entry
`{channel: "", message: "Delivery status could not be read", at: 0}` (never as green); a
missing file = no observation. A write failure is logged (type name only) and the in-memory
state still holds; it never raises into the send path. Settings > Notifications save does
not touch it. Tests use a tmp path via a module-level `STATE_PATH` patched per test.
