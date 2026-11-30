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
  not reported (its record is ignored, not deleted). A settings.yaml that exists but cannot be read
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
4. Fix the comment at `routers/notification_settings.py:35` (and the Telegram line 42): the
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
