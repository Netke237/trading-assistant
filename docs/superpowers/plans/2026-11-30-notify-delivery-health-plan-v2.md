# NOTIFY-DELIVERY-HEALTH — simplified plan (v2, NEW plan audit stage)

Replaces `2026-11-30-notify-delivery-health-plan.md` (kept as the record of the capped stage).
Kenneth chose "option 2, simplify" in chat (relayed by the parent session). Decision
`NOTIFY-DELIVERY-HEALTH-SIMPLIFY-2026-11-30`: this is a new plan stage, cap reset for it only.

## Behaviour
- Only REAL alert sends (`dispatch._safe_notify`) are observations. The Settings test button
  records nothing. Nothing is persisted: state is in memory.
- Per channel, three states while the channel is enabled in settings.yaml:
  - **failing**: the last real send failed. Banner: `Gmail alerts are failing: <reason>. Open Settings > Notifications.`
  - **unverified**: no real send observed since the backend started. Banner:
    `Gmail alerts have not been verified since the backend restarted. Open Settings > Notifications.`
  - **ok** (last real send delivered): nothing shown.
  A success replaces failing/unverified; a failure replaces ok/unverified. A disabled channel is
  not reported. A settings.yaml that exists but cannot be read
  gives one fail-loud entry `{channel:"", state:"unreadable"}`, never green.
- Known limit (stated in the module header): after a fix the channel stays shown until the next
  real alert is sent; the app has no way to verify sooner. After a restart every enabled channel
  is "unverified" until its first real send.

## Backend
1. New `backend/app/services/notifications/channel_health.py`: dict + `threading.Lock`;
   `record(channel, ok, reason=None)`; `report(cfg_result)` -> list of
   `{channel, state: 'failing'|'unverified'|'unreadable', reason, at}` (`at` epoch seconds of the
   last observation, 0 for unverified/unreadable). `reason_for(channel, exc)` returns FIXED strings
   only, never `str(exc)`: Gmail `SMTPAuthenticationError` -> `Gmail rejected the login`; other
   `SMTPException`/`OSError` -> `Gmail could not reach the mail server`; Telegram
   `httpx.HTTPStatusError` 401/403/404 -> `Telegram rejected the bot token or chat id`, other status
   -> `Telegram returned an error`; `httpx.HTTPError`/`OSError` -> `Telegram could not be reached`;
   a send that returns False -> `<Channel> is not configured`; anything else ->
   `<Channel> send failed`.
2. `dispatch._safe_notify`: success -> `record(ok)`; exception -> `record(failure, reason_for)`;
   `sent` False -> `record(failure, 'not configured')`. The failure log line becomes
   `Alert notification failed (channel=%s reason=%s type=%s)` with the fixed reason and
   `type(exc).__name__`, WITHOUT `exc_info` (httpx errors embed the token-bearing URL).
3. `GET /api/config/health` (routers/config.py): after `config_health.report()` set
   `report["delivery"] = channel_health.report(read_notification_config())` inside try/except;
   on exception log the exception type only and return one `unreadable` entry. `config_health.py`
   is untouched. `ok` keeps meaning "config files clean".
4. CREDENTIAL FINGERPRINT replaces any reset-on-save (rev 3; round 2 showed a reset cannot
   invalidate a send that began under the old config). Each record stores the sha256 (in memory
   only, never in the payload or logs) of the credentials/target the send ACTUALLY used:
   Gmail `(smtp_user, effective password, to)`, Telegram `(effective bot token, chat id)`, where
   effective = the value passed to the send, else the env fallback the sender itself applies
   (`BAMENDJOU_GMAIL_*`, `BAMENDJOU_TELEGRAM_*`). `fp_from_send(channel, kwargs)` is computed in
   `_safe_notify` from the kwargs of that very send (so from the config snapshot the send used).
   `report(cfg)` computes `fp_from_cfg(channel, cfg)` from the CURRENT saved config with the same
   resolution and treats a record whose fingerprint differs as ABSENT, i.e. "unverified". So a
   success or failure observed under old credentials/target can never describe the current ones,
   whether the change came from Settings save, a hand edit of settings.yaml, an env change, or a
   send that was in flight during a save (it records under the OLD fingerprint and is ignored).
   An unchanged config keeps its record; disable then re-enable with identical credentials keeps
   it too (the same credentials were exercised). No change to `save_notifications` beyond the
   comment fix. Tests: success, then save a different password/to/chat id -> unverified; send
   begun with old creds finishing after the config changed -> unverified; same creds -> record
   kept; fp_from_send and fp_from_cfg agree for the same credentials incl. env-fallback cases.
5. Fix the comment at `routers/notification_settings.py:35` (and the Telegram line 42): the
   password/token IS persisted to `config/settings.yaml` by `save_notifications`.

## Frontend
1. `parseConfigHealth`: REQUIRED `delivery` array of `{channel: string, state: one of
   failing|unverified|unreadable, reason: string, at: number}`; refuses otherwise.
2. `tierOf`: new tier `delivery` after `stale`, before `multiworker`
   (`error > stale > delivery > multiworker > warning > clean`); any delivery entry can never be
   `clean`. `fingerprintOf` includes delivery entries; `TIER_TONE.delivery='caution'`;
   `TIER_SHORT_LABEL.delivery='Alerts need attention'`.
3. Banner headline: failing -> `<Gmail|Telegram> alerts are failing: <reason>. Open Settings > Notifications.`;
   unverified -> the "not verified since the backend restarted" sentence; unreadable -> `Alert delivery status could not be read.`;
   one sentence per entry. Details list shows the entries (and last attempt time for failing).
   Delivery lines also appear in the detail under error/stale so they are never hidden.
4. Chip reads the tier only through `useConfigHealthView`. Fixtures (`testFixtures/configHealth.ts`,
   `e2e/fixtures/api-mocks.ts`) get `delivery: []`.

## Tests (first)
Backend: reason_for fixed strings (no password/token/URL/exception text in payload or failure log
line, with a token-bearing httpx error); failing -> success clears; success -> failure; unverified
for an enabled channel with no record; disabled channel absent; `_safe_notify` False/exception/
success paths; health route has `delivery`, `ok` unchanged, never 500 when the delivery step raises;
test endpoint records nothing. Frontend: parser accept/refuse; tier precedence table; fingerprint;
banner headlines; chip label.

## Gate
False green (a failing or unverified channel shown as `Config OK`), secret leak into payload or
the failure log line, health route 500 or payload the strict parser refuses. In-memory only:
no persisted data is written.

## Stage-2 audit record
- Round 1 (fresh gate-auditor a1ea02d2edaba01e0, whole v2 plan @d6494c73): 1 gate finding — a
  success recorded before a settings change hides a newly broken config. Fixed above (backend
  item 4: reset both channels on every save; test: success, save, health shows unverified).
- Round 2 (fresh gate-auditor ada4010c4c925a311, git show e8d2e0d2): 1 gate finding — a send that
  began under the old config can record a success after the reset. Fixed: credential fingerprint
  (backend item 4, rev 3) replaces reset-on-save.
- Round 3 (fresh gate-auditor ab3a128ef8f6a6e8c, git show 6b7a0b13): ZERO gate findings. Plan stage
  closed clean after 3 rounds (new stage; cap not exceeded). Implementation follows.
