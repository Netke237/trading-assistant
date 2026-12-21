# NOTIFY-BANNER-UX — Implementation Plan (#1017)

**Phase id:** `NOTIFY-BANNER-UX`  
**Issue:** #1017  
**Branch:** `board/notify-banner-ux-b85dd0cf`  
**Door:** `one-way` (touches Telegram/Gmail alert delivery verification; Kenneth merges)  
**Decision:** Kenneth confirmed in chat and untagged comment on #1017 (2026-12-21), overriding `NOTIFY-DELIVERY-HEALTH` ("test records nothing") and `DOCC-5-BANNER-DESIGN-2026-09-30` ("banner starts expanded and re-expands on change/clean").

## Goal
1. Successful Gmail and Telegram tests in Settings > Notifications record a verified delivery observation (when the tested credentials match the saved config) and immediately re-poll config health so the "not verified since the backend restarted" banner disappears without waiting up to 30 s.
2. Testing unsaved/different credentials never clobbers the saved config's recorded delivery state.
3. The config-health banner defaults to collapsed (thin headline only) and never expands automatically — details open only when the user clicks **Show details** (or clicks the top-bar chip).

## Non-goals
- Persisting `channel_health` verification state across backend restarts (remains in-memory).
- Changing `GET /api/config/health` response schema or `dispatch.py` send ordering.
- Changing real alert send behavior (except aligning Gmail space-stripping — see Task 1 below).

## Tasks

### Task 1 — Backend: record successful matching Settings tests & align Gmail normalization
**Files:**
- `backend/app/services/notifications/channel_health.py`
- `backend/app/services/notifications/gmail.py`
- `backend/app/routers/chart_alerts.py`
- `backend/tests/test_notify_delivery_health.py`
- `backend/tests/test_notification_test_endpoint.py`

**Exact changes:**
1. **`backend/app/services/notifications/channel_health.py`**:
   - Update module docstring lines 5–7 to state that real alert sends **and** successful Settings tests matching the saved config fingerprint are recorded observations (failed or unsaved-credential Settings tests do not overwrite the saved config's record).
   - In `fp_from_send()` and `fp_from_cfg()` for `channel == 'gmail'`, normalize the password with `.replace(' ', '')` so a Google App Password pasted with spaces (e.g. `"abcd efgh"`) produces the exact same fingerprint across `settings.yaml`, `dispatch.py`, and `test_notification()`.
   - Update `gmail.py` line 46 to `password = (smtp_password or os.getenv('BAMENDJOU_GMAIL_PASSWORD', '')).replace(' ', '')` so real sends actually use the normalized password that `test_notification()` already sends and `channel_health` hashes. (Without this, normalizing only in `channel_health.py` would falsely mark an unstripped password verified while `dispatch.py` sent it with spaces.)
   - Wait: verify `fp_from_send` and `fp_from_cfg` handle non-string values safely (e.g. `str(block.get('smtp_password', '') or os.getenv('BAMENDJOU_GMAIL_PASSWORD', '')).replace(' ', '')`, matching `test_report_never_raises_on_odd_config`).
2. **`backend/app/routers/chart_alerts.py`** (`test_notification()` lines 894–941):
   - Align Gmail recipient env fallback (line 907):
     ```python
     to = body.to or saved.get('to') or os.getenv('BAMENDJOU_GMAIL_TO', '') or user
     ```
     (Check: if `settings.yaml` has no `to` and `BAMENDJOU_GMAIL_TO` is unset, `to` falls back to `user` for the test send; its fingerprint will not match `fp_from_cfg` which hashes `''`, matching `dispatch.ready_channels()` treating blank `to` as unconfigured.)
   - Compute `saved_fp = channel_health.fp_from_cfg(body.channel, saved)` **before** sending (so a config change made while the test send is in flight cannot cause a stale send to match the new config — wait: re-read `_load_notification_config()` after the send or compare `saved_fp` taken before against the config? Taking `fp` from the exact kwargs sent AND comparing against `fp_from_cfg(body.channel, saved)` taken **before** the send is safe against **both** unsaved form edits AND in-flight saves: if the user saves new creds during the send, `saved_fp` still matches the old config only, and `report()` compares against the *current* saved config!).
   - Guard the `record()` call so `_records[channel]` is **only** overwritten when `sent` is truthy **and** `fp == saved_fp`:
     ```python
     if fp == saved_fp:
         channel_health.record(body.channel, True, '', fp)
     ```
     (Wait: check Telegram `chat_id` casting: `str(saved.get('chat_id') or '')` vs `block.get('chat_id', '')` in `fp_from_cfg` — `_fp` already runs `str(p)` on every part, so integer `999` and string `'999'` hash identically.)
   - Check: do NOT pass `exc` messages into `channel_health` or change existing HTTP error codes/details on failures.
   - Apply the same `fp == saved_fp` guard in the `telegram` branch right before returning `{'status': 'sent', 'channel': 'telegram'}`.
3. **Fix `G1` — align env fallbacks at the three direct `_dispatch` sites in `backend/app/routers/chart_alerts.py` (and `channel_health.fp_from_send`)**:
   - Four existing tests monkeypatch `chart_alerts._dispatch` directly, so keep calling `_dispatch` at lines 807–815, 1173–1181, and 1393–1397 instead of swapping to `notify_channels`.
   - At all three sites, pass:
     - `to=_gmail.get('to', '') or os.getenv('BAMENDJOU_GMAIL_TO', '')` (matching `dispatch.py:148`)
     - `chat_id=_tg.get('chat_id', '') or os.getenv('BAMENDJOU_TELEGRAM_CHAT_ID', '')` (matching `dispatch.py:159`)
   - In `channel_health.fp_from_send()`, also mirror the same env fallbacks for `gmail`'s `to` (`os.getenv('BAMENDJOU_GMAIL_TO', '')`) and `telegram`'s `chat_id` (`os.getenv('BAMENDJOU_TELEGRAM_CHAT_ID', '')`), matching `fp_from_cfg()`.
4. **Tests**:
   - `backend/tests/test_notify_delivery_health.py`:
     - Replace `test_test_endpoint_records_nothing` with tests covering:
       - Failed Settings test does NOT overwrite an existing healthy or unverified saved config record.
       - Successful Settings test matching saved Gmail config clears `unverified` (and clears a prior `failing` record).
       - Successful Settings test matching saved Telegram config clears `unverified`.
       - Successful Settings test with **different** (unsaved) credentials does NOT overwrite an existing healthy or failing saved config record.
       - Saved Gmail App Password containing spaces (`"abcd efgh"`) matches `fp_from_cfg` after successful test AND `gmail.send_gmail` strips spaces when logging in.
       - `BAMENDJOU_GMAIL_TO` env var fallback matches between `test_notification()`, `chart_alerts` real-alert `_dispatch` call sites (checking `to` resolution with blank saved `to`), and `channel_health.fp_from_cfg()`.
       - `BAMENDJOU_TELEGRAM_CHAT_ID` env var fallback matches between `fp_from_send()` and `fp_from_cfg()`.
       - Gmail test with no `to` in config or `BAMENDJOU_GMAIL_TO` falls back to `user` for sending, and does NOT falsely verify `fp_from_cfg` with empty `to`.
   - `backend/tests/test_notification_test_endpoint.py`:
     - Add `BAMENDJOU_GMAIL_TO` to `_no_saved_config` cleanup fixture (alongside existing env vars). Keep existing assertions passing.

**Verify:** `cd backend && pytest tests/test_notify_delivery_health.py tests/test_notification_test_endpoint.py tests/test_notifications.py` (Python 3.11), then full `pytest` before PR.

---

### Task 2 — Frontend: immediate re-poll after successful Settings test + banner collapsed by default & never auto-expand
**Files:**
- `frontend/lib/configHealthStore.ts`
- `frontend/app/(frame)/settings/page.tsx`
- `frontend/lib/__tests__/configHealthStore.test.ts`
- `frontend/components/organisms/ConfigHealthBanner/__tests__/ConfigHealthBanner.test.tsx`
- `frontend/components/organisms/ConfigHealthBanner/__tests__/ConfigHealthBannerDelivery.test.tsx`
- `frontend/components/molecules/ConfigHealthChip/__tests__/ConfigHealthChip.test.tsx`
- `frontend/e2e/tests/docc5-config-health.spec.ts`

**Exact changes:**
1. **`frontend/lib/configHealthStore.ts`**:
   - Change initial state `collapsed: false` → `collapsed: true`.
   - Remove the auto-reset on clean polls (`line 76`): never reset `collapsed` to `false` inside `poll()`.
   - In `useConfigHealthView()` (`line 121`): return `collapsed: s.collapsedFlag` instead of `s.collapsedFlag && s.collapsedFingerprint === fingerprint`.
   - Keep `report`, `status`, `error`, `fetchedAt`, `pids`, `multiWorker`, `restartedAt`, `now` **unpersisted** (no `persist()`), so stale greens remain impossible.
   - Keep `setCollapsed(collapsed, fingerprint)` signature compatible (avoiding unnecessary churn across callers; update its comment).
   - Keep `ConfigHealthChip` explicit click behavior (`setCollapsed(false, v.fingerprint)` + focus banner) because clicking the top-bar chip is an explicit user request to view details.
   - Keep `ConfigHealthBanner` toggle button behavior (`onClick={() => setCollapsed(expanded, v.fingerprint)}`) — when collapsed (`expanded = false`), clicking **Show details** opens details; clicking **Collapse** closes them.
2. **`frontend/app/(frame)/settings/page.tsx`**:
   - Import `useConfigHealthStore` from `@/lib/configHealthStore`.
   - Inside `sendTest()` (`line 1959-1960`), right after `if (res.ok) { setTestResult('Test sent successfully');`, trigger `void useConfigHealthStore.getState().poll();` so the banner clears immediately without waiting for the 30 s timer.
   - Note: `sendTest()` does NOT await the health poll (a failed health fetch must not turn `"Test sent successfully"` into a test-send error).
3. **Tests**:
   - `frontend/lib/__tests__/configHealthStore.test.ts`:
     - Update `S7` to verify collapse starts `true`, persists across changed findings and clean→unhealthy transitions, and changes only via explicit `setCollapsed(...)`.
   - `frontend/components/organisms/ConfigHealthBanner/__tests__/ConfigHealthBanner.test.tsx`:
     - Update `B2`, `B2b`, `B3`, `B5`, `B5b` so tests assert the thin headline on initial load, explicitly click **Show details** where inspecting detail content (`Checked:`, `Not checked:`, error/stale/warning lines, `Last checked`), and assert in `B5`/`B5b` that changed findings and clean→unhealthy cycles stay collapsed until the user clicks **Show details**.
   - `frontend/components/organisms/ConfigHealthBanner/__tests__/ConfigHealthBannerDelivery.test.tsx`:
     - Update `N3` to click **Show details** before asserting `screen.getByLabelText('Alert delivery')`.
   - `frontend/components/molecules/ConfigHealthChip/__tests__/ConfigHealthChip.test.tsx`:
     - Update `C3` to assert the banner starts collapsed (`Show details`), clicking the `Config error` chip explicitly expands it (`Collapse`) and focuses `#config-health-banner`.
   - `frontend/e2e/tests/docc5-config-health.spec.ts`:
     - Click `Show details` before asserting `'must be a number between 0 and 100'` on line 33.
   - Add a focused test in `frontend/app/(frame)/settings/__tests__/NotificationsApiBase.test.tsx` (or new `NotificationsTestPoll.test.tsx`) confirming a successful test POST triggers `useConfigHealthStore.getState().poll()`, and a failed test POST does not.

**Verify:** `cd frontend && npm run typecheck && npm run test`.

---

### Sabotage checks (before PR)
1. Backend: remove `if fp == saved_fp:` guard (or stop calling `channel_health.record`) → new `test_notify_delivery_health.py` tests must go red.
2. Backend: revert `.replace(' ', '')` in `channel_health.py` or `gmail.py` → spaced App Password test must go red.
3. Frontend: flip `collapsed: true` back to `false` or restore `&& s.collapsedFingerprint === fingerprint` → `configHealthStore.test.ts` and `ConfigHealthBanner.test.tsx` must go red.
4. Frontend: remove `useConfigHealthStore.getState().poll()` in `settings/page.tsx` → new Settings test must go red.
5. Backend: remove `or os.getenv('BAMENDJOU_GMAIL_TO', '')` at `chart_alerts.py` `_dispatch` call sites → `BAMENDJOU_GMAIL_TO` chart-alert dispatch test must go red.

### Acceptance mapping
- Clear banner immediately on successful Gmail/Telegram test: Task 1 + Task 2 (`sendTest`).
- Unsaved/wrong creds never clobber saved config health: Task 1 (`sent and fp == saved_fp` guard).
- Gmail env fallback + space-stripping aligned: Task 1 (`BAMENDJOU_GMAIL_TO`, `.replace(' ', '')`).
- Banner thin by default, never auto-expands: Task 2 (`configHealthStore.ts`).
- Health report remains unpersisted: Task 2 (no `persist()`).
