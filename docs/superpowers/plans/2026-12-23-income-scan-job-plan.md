# Income Scan as a Background Job (#971) — Plan

**Issue:** #971 (`INCOME-SCAN-JOB`), follow-up to #915 (Income scanner)
**Branch:** `claude/practical-faraday-pl0zlu`
**Door:** two-way (no order, broker call, deletion, database schema or message to people; jobs live in memory only)
**Decision:** Kenneth, in session 2026-12-23: build a small Income job (option 1 below), not a `scan_jobs` reuse.

## Measurement (issue step 1)

This container cannot reach Tradier, so the floor was measured offline on `origin/main` 79aa267e. The real `income_scan()` route got fake Tradier replies with zero network delay, through the **real** governor (`tradier` bucket, `governor.py:429`: 2 requests/s, 15-request burst). Gates 3–6 were wrapped so every stock reaches the end:

| Case (same counts in all four modes) | Tradier calls | Wall time |
|---|---|---|
| Low IV, all 11 mapped stocks swap | 80 | 32.5 s |
| High IV, no swap | 59 | 22.1 s |

Not counted: 8 yfinance `.info`, 8 EDGAR snapshots, and up to 11 Tradier earnings-calendar calls on the day's first scan. Network latency and other scans sharing the bucket only add to this. Recorded on #971 (comment 7983037871).

## What was checked and rejected

The existing `scan_jobs` path (`services/scan_job_runner.py`, `routers/scan_jobs.py`, `models/scan_job.py`) does not fit the desktop Income screen as it stands:
- a job needs a saved `scan_schedule` entry (`entry_id`), and Income has none;
- `_run` → `_notify` sends Telegram and Web Push on every finish. Messages to people make it a one-way door;
- `compact_candidate`, `trusted_parsed` and `order_hint` assume `options` / `stocks` results;
- ADR 0006 already assigns the phone's Income path to `scan_jobs` in #972. #972 calls the service function this plan extracts.

## Design

### 1. `backend/app/services/income_scan.py` (new): the scan body, moved unchanged

```python
def run_income_scan(body: IncomeScanRequest) -> IncomeScanResult
```

This is the exact body of today's `routers/income.py::income_scan`, together with `_memo_candles` and `_memo_chain`, moved verbatim. Every gate call still looks up its module attribute at call time, so existing test patches on `income_chain`, `income_trend`, `income_universe`, `income_earnings` and `income_market_safety` still land. It raises `income_config.IncomeConfigError` when the rules file is unusable, as before; it does not catch it.

`routers/income.py::income_scan` (`POST /api/income/scan`) becomes a thin wrapper: call `run_income_scan(body)`, and turn `IncomeConfigError` into the same 503 with the same detail and the same `logger.error` line. The synchronous endpoint stays, because the backend tests drive it and an external caller may use it. The desktop screen stops calling it.

The module name contains `income`, so `tests/test_income_never_reaches_orders.py` covers it automatically.

### 2. `backend/app/services/income_scan_jobs.py` (new): in-memory jobs

There is no database table, no schema, no notification and no scheduler semaphore. The sync endpoint never took the semaphore either. Income keeps today's concurrency with other scans; only the request/response shape changes.

- Job record (a dict): `id` (uuid4 hex), `status` (`running` | `succeeded` | `failed`), `mode`, `beginner_only`, `created_at` and `finished_at` (ISO-8601 UTC), `elapsed_s` (wall seconds, 1 decimal, set at finish), `error` (a fixed code or `None`), `message` (the fixed text for that code, or `None`), `result` (the `IncomeScanResult` **model object**, set only on success; never pre-dumped).
- `ERROR_MESSAGES`: `config_unusable` → `"Income rules file is unusable; see /api/income/config-health"` (the sync endpoint's detail); `scan_failed` → `"Income scan failed."`. Exception text never reaches a job.
- **One live job at a time.** `start(body)` raises `IncomeJobAlreadyLive(existing_view)` while any job is `running`. A second scan would compete for the same 2 requests/s bucket and slow both.
- `async start(body) -> dict`: create the record, spawn `asyncio.create_task(_run(...))`, keep a reference to the task (so it is not garbage-collected), and return the view without a result.
- `async _run(job_id, body)`: `result = await asyncio.to_thread(income_scan.run_income_scan, body)`.
  - On success: `status="succeeded"` and `result = <the IncomeScanResult object>`.
  - `IncomeConfigError` → `failed` / `config_unusable`.
  - Any other `Exception` → `failed` / `scan_failed`, logged with `exc_info`.
  - Always: set `finished_at` and `elapsed_s`, log one INFO line `income scan job <id> (<mode>) <status> in <s>s` (the real timing #971 asks for), then prune.
  - `asyncio.CancelledError` (shutdown) is not caught.
- `get(job_id) -> dict | None`: the view, with `result` only when `succeeded`. `run_income_scan` is looked up on the module at call time, so tests can patch it.
- Retention: every live job plus the newest 20 finished jobs; older ones are dropped. A server restart loses every job, and the poller sees 404.
- `_reset_for_tests()` clears both dicts.

**Serialisation parity.** The GET endpoint declares `response_model=IncomeScanJobView` (a new schema in `schemas/income.py`: the job fields plus `result: IncomeScanResult | None = None`). FastAPI serialises the stored model object through the same `response_model` path the sync endpoint uses, so the JSON is the same, including the corner the plan audit found (a non-finite float becomes `null` there but would stay NaN through `model_dump(mode="json")`). The POST 202 response uses the same model (with `result` None). A parity test pins this (T1 test 3).

### 3. Endpoints, in `routers/income.py`

- `POST /api/income/scan-jobs`: body `IncomeScanRequest` (`extra="forbid"`, so a bad body gets FastAPI's 422). Returns **202** with the job view. While a job is live it returns **409** with `detail = {"message": "An Income scan is already running", "existing": <view of the live job>}`.
- `GET /api/income/scan-jobs/{job_id}`: if `job_id` is not 32 lowercase hex, or is unknown → **404** `"Income scan job not found"`. Otherwise **200** with the view (`result` when succeeded).
- The phone edge (`mobile_auth_guard.py`) refuses this POST like any other non-allowlisted write, so the guard stays at nine writes. GET is a read.

### 4. Frontend `frontend/lib/incomeScan.ts`: `runIncomeScan` starts and polls

The signature stays the same and gains an options bag: `runIncomeScan(mode, signal?, beginnerOnly?, opts?: { pollMs?: number })`, still resolving to `IncomeScanResult`. So the page's result handling does not change.

1. `POST /api/income/scan-jobs` with `{mode, beginner_only}`.
   - 202 → the job.
   - 409 → read `detail.existing`. Same `mode` and `beginner_only` → poll that job (a second tab or a re-click joins the running scan). Otherwise throw `Error('An Income scan with other settings is already running. Wait for it to finish, then run again.')`.
   - Any other non-OK → throw `API /api/income/scan-jobs → <status>[: <detail>]`, the existing format.
2. Loop: wait `pollMs` (default 1500; the wait ends early on abort), then `GET /api/income/scan-jobs/<id>`.
   - `succeeded` → return `job.result`.
   - `failed` → throw `Error(job.message ?? 'Income scan failed')`.
   - `running` → continue.
   - 404 → throw `Error('The Income scan was lost (the server may have restarted). Run it again.')`.
   - Other non-OK → throw `API /api/income/scan-jobs/<id> → <status>`.
3. `signal` aborts the wait and the fetches. The rejection is the abort error (`signal.reason`, or a `DOMException('Aborted', 'AbortError')`).

New exported type `IncomeScanJob` mirrors the job view.

### 5. Page `frontend/app/(frame)/screener/step-1-income/page.tsx`

**Result always matches the controls (plan audit round 1, G1; the bug is already on main).** Today the Mode select and the Beginner checkbox stay active during a scan, and `result` is never checked against them. A user who changes either during the 22–32 s scan, or after a result is on screen, sees one mode's put cards under another mode's label. The fix:
- disable the select and the checkbox while `scanning`;
- clear `result` (and `error`) whenever the mode or the Beginner setting changes;
- render the result only when `result.mode === mode && result.beginner_only === beginnerOnly` (a second guard, in case a result arrives for settings no longer shown).

Also:
- Hold an `AbortController` in a ref, abort it on unmount, and pass its signal to `runIncomeScan`. An abort sets no error and no result, and leaves the page alone if it is unmounted.
- While scanning, show one line under the controls: `The scan runs in the background and can take a minute.` It contains no numbers.

Apart from the result guard above, the page's result rendering, its Unvalidated label and its no-send state stay as they are.

## Tickets

- **T1 backend** (`services/income_scan.py`, `services/income_scan_jobs.py`, `routers/income.py`, `tests/test_income_scan_jobs.py`).
- **T2 frontend** (`lib/incomeScan.ts`, the page, `lib/__tests__/incomeScanJob.test.ts`, a page test). T2 is blocked by T1.

## Tests (written first)

**Backend `tests/test_income_scan_jobs.py`** (async tests via `httpx.AsyncClient` + `ASGITransport`, as the other async router tests do; `_reset_for_tests()` before each test):
1. Start → 202 with `status="running"`, a 32-hex `id`, `mode`, `beginner_only` and no `result`. After the task completes (await the job's task, or poll `get`), GET → `succeeded` with `result` and a non-negative `elapsed_s`.
2. A second POST while the first runs (`run_income_scan` patched to block on a `threading.Event`) → 409 with `existing.id` equal to the first id. After release, a third POST → 202.
3. **Parity:** with the same stubs as `test_income_scan_endpoint.py`, the job's `result` equals `POST /api/income/scan`'s JSON for the same body.
4. `run_income_scan` raising `IncomeConfigError` → `failed`, `error="config_unusable"`, message equal to the sync 503 detail. A `RuntimeError("secret text")` → `scan_failed`, and `"secret text"` appears nowhere in the GET body.
5. GET with a malformed id and with an unknown 32-hex id → 404.
6. Retention: 25 finished jobs (stubbed fast) → only the newest 20 remain; the oldest id → 404.
7. Bad body (`mode="nope"`, extra key) → 422.
8. The existing `test_income_scan_endpoint.py` and `test_income_never_reaches_orders.py` stay green unchanged. The guard's file list now includes the two new modules.

**Frontend `lib/__tests__/incomeScanJob.test.ts`** (mocked `global.fetch`, fake timers):
1. 202 → running → succeeded: resolves to the result; the POST body is `{mode, beginner_only}`, and GETs hit `/api/income/scan-jobs/<id>`.
2. `failed` with a message → rejects with that message.
3. GET 404 → rejects with the "lost" message.
4. 409 with matching `existing` → polls the existing id and resolves; 409 with other settings → rejects with the settings message and sends no GET.
5. POST 503 with a detail → rejects `API /api/income/scan-jobs → 503: <detail>`.
6. Abort during the wait → rejects with an AbortError, and no further fetch is made.

**Page test** (extend `app/(frame)/screener/__tests__/` with an Income page test, mocking `runIncomeScan`):
- the background line shows while scanning;
- the select and the checkbox are disabled while scanning;
- a result whose `mode` differs from the selected mode renders no put card (the mock resolves `mode: 'low_risk_weekly'` while the select shows `monthly_churn`);
- changing the select after a result clears it;
- an AbortError on unmount sets no error.

## Acceptance

- [ ] Measured time recorded on #971 (done: comment 7983037871).
- [ ] The desktop Income scan runs as a job: start, poll, result. `POST /api/income/scan` behaves exactly as before.
- [ ] No order, broker, exposure, daily-risk or auto-trade reach (standing test green). No DB table, migration or notification.
- [ ] Typecheck and full tests green. Plan audit and code audit clean (`audit_rule`).

## Out of scope

- A cancel endpoint (the thread cannot be stopped).
- Persisted jobs.
- Progress percentages.
- Phone Income (#972), which reuses `run_income_scan`.
- Making the scan itself faster (parallel fetches would hit the same governor).

## Review (one `/pocock-code-review` of `origin/main...26faa97c`)

Standards: no hard violations. Spec: no blocking gap. Fixed once, before the audit:
- The non-finite-float parity test the plan promised (T1 test 3) is added: `test_non_finite_numbers_serialise_like_the_synchronous_scan`.
- The sync endpoint's 503 text now comes from `income_scan.CONFIG_UNUSABLE_MESSAGE` (shared with the job's `config_unusable` message), not from the job module.
- The 422 test checks behaviour a caller can see (a following POST gets 202) instead of the private `_jobs` dict.
- The page header documents the job and the result guard.

Logged, not fixed (judgement calls, no gate impact):
- the job record is a dict with a hidden `_t0` key, not a dataclass;
- status and error-code strings are repeated in the schema Literals, the jobs module and the TS type;
- `incomeScan.ts` hand-builds the `API … → status` error instead of sharing `lib/api.ts`'s unexported `apiError()`;
- `runIncomeScan`'s positional optionals (`signal`, `beginnerOnly`) plus an `opts` used only by tests could become one options object;
- the router imports `income_scan as income_scan_service` to avoid a clash with the endpoint function name;
- a 409 with no `existing` shows the "other settings" text;
- a job task cancelled without a restart would stay `running` (only shutdown cancels it).
