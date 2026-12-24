# Income Mode on the Phone (#972) — Plan

**Issue:** #972 (`MOBILE-INCOME`), board item, follow-up to #915 (Income scanner) and #971 (Income scan job)
**Branch:** `board/mobile-income-a0ba0819`
**Decision:** ADR `docs/adr/0006-phone-income-via-scan-jobs.md`; design Q1–Q8 approved by Kenneth 2026-12-21 (#972 comments).
**Door:** **one-way (messages to people).** Kenneth, in session 2026-12-23: keep the alerts. Income runs started from the phone or the schedule send the existing Telegram notice and Web Push alert on finish, so Kenneth merges. Apart from that: no order, no broker call, no deletion, no database schema change, no new `MobileAuthGuard` write route.

## What exists (read before building)

- `services/income_scan.py::run_income_scan(IncomeScanRequest) -> IncomeScanResult` (#971): the whole scan, synchronous, raises `income_config.IncomeConfigError`.
- `services/income_scan_jobs.py` (#971): the desktop's in-memory Income jobs (`_jobs`, newest last, `result` is the model object).
- Saved scans: `config/scan_schedule.yaml` through `services/scan_schedule_store.py`, entries validated by `schemas/scan_schedule.py::ScanScheduleEntry` (`mode: Literal['options','stocks']`).
- Phone jobs: `services/scan_job_runner.py` (start, `_execute`, `_run` under `scan_schedule_scheduler._SCHEDULED_SCAN_SEMAPHORE`, `notice_text`, `_notify` → Telegram + Web Push), `services/scan_job_store.py` (`finish_job` writes `result_json`, `status_counts_json`, `candidate_count`, `regime`), `routers/scan_jobs.py`, `models/scan_job.py` (`mode String(16)`, no CheckConstraint on mode; `error` IS check-constrained to `scan_failed | cancelled | interrupted | legacy_cap_units`).
- Scheduled runs: `services/scan_schedule_scheduler.py::_run_scheduled_entry` (records a `ScheduledScanRunModel` row, `mode` is a plain `String`; then Telegram + Web Push), `services/scheduled_run_view.py` (phone view of a scheduled run; `MODES = ("options","stocks")`).
- PC manual runs on the phone: `services/manual_run_view.py`, `routers/scan_jobs.py` `/manual`, `/manual/{mode}`.
- Phone: `frontend/lib/mobile/scanJobs.ts` (the scan-job writer module), `lib/mobile/router.ts`, `components/mobile/ScanJobs/*`.
- PC schedule editor: `frontend/app/(frame)/settings/page.tsx` `ScheduledScansSection` / `ScheduleEntryRow`; profile re-sync in `frontend/lib/searchProfilesStore.ts::resyncScheduleEntriesForProfile`.
- Guards that must stay green unchanged: `backend/tests/test_income_never_reaches_orders.py` (every `app/**/*income*.py` file imports nothing order/broker/risk), `frontend/__tests__/mobileReadOnly.static.test.ts` (four writer modules; `scanJobs.ts` has one fetch to `/api/scan-jobs`, exactly nine read suffixes, two write suffixes).

## Design

### D1. A saved Income scan is a schedule entry with `mode: "income"`

- `ScanScheduleEntry.mode`, `ScanScheduleEntryCreate.mode` and `ScheduledScanRunOut.mode` become `Literal['options', 'stocks', 'income']`.
- For `mode == "income"`, `resolved_request` must validate as `IncomeScanRequest` (`extra="forbid"`: exactly `{mode, beginner_only}`, `mode` one of the four Income modes). `check_resolved_request_shape` gets the third branch; the `else` stays stocks.
- The profile fields carry no profile for Income: the PC sets `profile_id = "income:<income mode>"`, `profile_name` = the mode's label (`Monthly churn`, …, from `INCOME_MODES` in `lib/incomeScan.ts`), plus ` (beginner)` when `beginner_only`. The backend does not interpret them (they are display only, as today).
- `routers/scan_schedule.py::_build_entry`: the stocks-only multi-variant check stays stocks-only.
- `scan_schedule_scheduler.build_request_from_entry`: `mode == "income"` → `IncomeScanRequest.model_validate(entry["resolved_request"])`.
- No YAML schema version bump: existing entries are untouched, and an older backend would only drop the new rows from its list (its validator refuses them; `list_scan_schedule_entries` already logs and skips entries that no longer validate).

### D2. One new module, `backend/app/services/income_saved_scan.py`

Its name contains `income`, so the standing orders guard covers it. It holds everything Income-specific that the shared scan-job and schedule code calls; the shared code calls into it, never the other way.

```python
INCOME_MODE_LABELS = {"monthly_churn": "Monthly churn", "low_risk_weekly": "Low-risk weekly",
                      "set_and_forget": "Set and forget", "aggressive_assignment": "Aggressive assignment"}
# As shipped, the labels follow frontend/lib/incomeScan.ts: "set_and_forget" is "Set-and-forget".

async def run_for_request(req: IncomeScanRequest) -> dict
    # result = await asyncio.to_thread(income_scan.run_income_scan, req)   (module attribute looked up at call time)
    # return json.loads(result.model_dump_json())
    # model_dump_json writes a non-finite float as null (pydantic's default), so the dict is JSON-safe
    # and finish_job's json.dumps(allow_nan=False) cannot fail on it. IncomeConfigError and every other
    # exception propagate unchanged (the callers map them to "scan_failed").

def summary_text(entry: dict) -> str
    # "Income · <label>" plus " · beginner" when resolved_request.beginner_only is True;
    # an unknown or missing mode → "Income".

def trusted(result) -> dict | None
    # result: a parsed dict (or None). IncomeScanResult.model_validate(result) → on success
    # json.loads(model.model_dump_json()) (non-finite → null); any ValidationError/TypeError → None.
    # This is the D5 rule for Income: a stored result that no longer matches today's schema is
    # "result unavailable", never partly shown.

def trusted_json(result_json) -> dict | None
    # str/bytes → json.loads (ValueError/TypeError/RecursionError → None) → trusted(...). Anything else → None.

def candidate_count(trusted_result: dict) -> int   # len(trusted_result["candidates"])

def latest_manual_job() -> dict | None
    # The newest job in income_scan_jobs._jobs with status "succeeded" (dict order = creation order),
    # read at call time, or None. Returns the record itself (read only; never mutated).
```

### D3. Phone jobs (`scan_job_runner.py`, `scan_job_store.py`)

- `start`: the allowed modes become `("options", "stocks", "income")`; `summary_text(entry)` delegates to `income_saved_scan.summary_text` for an Income entry.
- `_execute`: an Income entry → `return await income_saved_scan.run_for_request(sss.build_request_from_entry(entry))` (no DB session, no `run_reported_scan`, no `persisted_result`). It runs inside `_run`'s existing semaphore block, so it queues behind scheduled scans like every phone job.
- Errors: `IncomeConfigError` and anything else fall into `_run`'s existing `except Exception` → `error="scan_failed"`. **No new error code**, so the `ck_scan_jobs_error` CheckConstraint is untouched (no schema change).
- `scan_job_store.finish_job`: for a job whose `mode == "income"`, `status_counts_json = None` and `regime = None` (an Income candidate has no PASS/CAUTION/REJECT and no sentiment). Without this, the phone would print "0 PASS · 0 CAUTION · 0 REJECT" for every Income run, which is a wrong number on screen. `candidate_count` stays `len(candidates)`.
- Cancel: unchanged. Cancelling the task cannot stop the worker thread (`asyncio.to_thread`): the awaiting task gets `CancelledError` at once and `_run`'s existing handler marks the row `cancelled` (no notice: `_notify` is only reached after a normal finish); the thread finishes in the background and its return value is dropped. The semaphore is released when the task ends, so the next scan may start while the cancelled thread still runs; accepted (it only shares the Tradier bucket, as two desktop and phone scans already may).
- Notices: `notice_text` and `_notify` unchanged. An Income job sends `Scan done: <n> candidate(s), Income · <label>` or `Scan failed: <fixed reason>` to Telegram and Web Push. This is the one-way part.

### D4. Scheduled Income runs (`scan_schedule_scheduler._run_scheduled_entry`)

A third branch:

```python
elif mode == "income":
    req = build_request_from_entry(entry)
    result = await income_saved_scan.run_for_request(req)
    result_json = json.dumps(result, allow_nan=False)
    candidate_count = len(result["candidates"])
```

No previous-result delta (Income has none). Errors go through the existing `except` → `error="scan_failed"`, the existing error notice and push. Success → the existing success notice (`Scan entry '<label>': <n> candidate(s) found`) and push. Settings' "Run now" uses the same path.

### D5. Phone read views (`routers/scan_jobs.py`, `scheduled_run_view.py`)

The phone shows an Income run through the same summary shape as any run, plus one new field on the **detail** views only:

- **Summary** (list rows, `lastByEntry`, `runsByEntry`, `/manual`): unchanged shape. For Income: `status_counts: null`, `regime: null`, `candidate_count` = Income candidates, `stale` by the same New York trading-day rule.
- **Detail** (`GET /{job_id}`, `GET /scheduled/{run_id}`, `GET /manual/income`): for Income, `candidates: []` (the options/stocks compact cards do not apply) and `income: <trusted(result)>` or `null` when the run did not succeed or its result is not trusted. No `order_hint` anywhere for Income: the Income branch returns before `phone_order.order_hint` is imported or called. Options and stocks responses gain no `income` key.

Concretely:
- `_listed_entries()` lists `mode in ("options", "stocks", "income")`; `/entries` gives an Income entry `direction: null`, `horizon: null`, `summary` from D2.
- `GET /{job_id}`: if `job["mode"] == "income"` → `job["candidates"] = []`, `job["income"] = income_saved_scan.trusted(result) if succeeded else None`, return.
- `GET /{job_id}/card/{symbol}`, `/scheduled/{run_id}/card/{symbol}`, `/manual/{mode}/{scan_id}/card/{symbol}`: an Income run → 404 `"Trade card not available"` (Income has no trade card on the phone; its put numbers are in the detail). `manual.MODES` stays `("options","stocks")`, so `/manual/income/...` card paths 404 as "No manual run" already; the job and scheduled card routes need an explicit Income check before `trusted_parsed` (which returns None for an unknown mode and would already 404 as "Job not found"/"Run not found" — keep that behaviour, just pin it with a test).
- `scheduled_run_view`: `_mode` accepts `"income"` (row mode or entry mode); `_view` uses `income_saved_scan.trusted_json(row.result_json)` for Income, sets `candidate_count` from it and leaves `status_counts`/`regime` `None`; `run_detail` for Income sets `candidates = []` and `income = <trusted or None>` and never calls `order_hint`.
- `GET /manual`: adds `"income": <summary or null>` from `latest_manual_job()`: `id` = job id, `origin "manual"`, `entry_id null`, `profile_id null`, `profile_name null`, `mode "income"`, `status "succeeded"`, `created_at` = job `created_at`, `started_at null`, `finished_at` = job `finished_at`, `error null`, `candidate_count`, `status_counts null`, `regime null`, `summary` = `"Income · <label>"` (+ ` · beginner`), `stale` = `is_stale(finished_at)`, `result_unavailable false`. The `income` field is `trusted(json.loads(job["result"].model_dump_json()))` (non-finite → null, as the desktop's `response_model` path does; never `model_dump(mode="json")`, which keeps NaN).
- `GET /manual/income`: that summary plus `candidates: []` and `income`; 404 `"No manual run"` when there is none. `GET /manual/{mode}` keeps its current options/stocks path.

### D6. PC schedule editor (`settings/page.tsx`, `lib/api.ts`, `lib/searchProfilesStore.ts`)

- `lib/api.ts`: `ScanScheduleEntry.mode` and `ScanScheduleRun.mode` gain `'income'`.
- `ScheduledScansSection`: a third button **"+ Add Income entry"** creates `{label: "Income · Monthly churn", mode: "income", profile_id: "income:monthly_churn", profile_name: "Monthly churn", profile_synced_at: now, resolved_request: {mode: "monthly_churn", beginner_only: false}, pattern: "fixed_time", enabled: true, days_of_week: [0..4], fire_time: "09:00"}`. No saved search profile is needed.
- `ScheduleEntryRow` for an Income entry: the tag reads `Income`; instead of the profile `<select>` it shows an Income-mode `<select>` (the four `INCOME_MODES`) and a "Beginner ETFs only" checkbox. Changing either sends `profile_id`, `profile_name`, `profile_synced_at` and `resolved_request` built as in D1. The missing-profile warning, the stale re-sync warning and the 0%-risk warning never show for Income.
- `resyncScheduleEntriesForProfile` skips entries with `mode === 'income'`.

### D7. Phone screens (`lib/mobile/scanJobs.ts`, `lib/mobile/router.ts`, `components/mobile/ScanJobs/*`)

- Types: `export type RunMode = ScanMode | 'income'`. `ScanEntry.mode` and `ScanJob.mode` become `RunMode`. `ManualRuns` gains `income: ScanJob | null`. `ScanJobDetail` gains `income?: IncomeScanResult | null` (the type from `lib/incomeScan.ts`). `CardSource` stays `ScanMode` (no Income cards). `fetchManualRun(mode: RunMode)`. **No new fetch, method or suffix**: `/manual/${mode}` already covers `income`, so `mobileReadOnly.static.test.ts` stays unchanged.
- `router.ts`: `#/scan/manual/income` parses to `{screen: 'scan-manual', mode: 'income'}`; a manual card path with `income` stays invalid (`isMode` for cards stays options/stocks). `scanManualHash(mode: RunMode)`.
- `ScanScreen`: `MODE_LABEL` gains `income: 'Income'`; the entry card's mode text uses it; `ManualSection` shows three rows (`options`, `stocks`, `income`).
- New `components/mobile/ScanJobs/IncomeResult.tsx`: given `job: ScanJobDetail`, prints, in this order and with no number computed on the phone (values printed as the backend rounded them; a missing value is `—`, never 0):
  1. the `label` (Unvalidated) and `nothing_sent_text`, always at the top;
  2. market safety: verdict, each reason, `cash_reserve_text`;
  3. `config_warnings`, one line each;
  4. each candidate: symbol (with `mapped_from` when set), and its put: strike, expiry, `dte` days, credit, yield (`yield_pct` %, and `yield_per_week_pct` per week when `yield_basis` is `per_week`), chance of profit %, assigned price, collateral, contracts, and **"Buy back at <buy_back_price> (<profit_take_pct>% profit)"** for manual entry; quote state when the quote is not live; the earnings line (`earnings_text`); `put_note` when there is no put;
  5. "Paused", "Waiting", "Dropped" lists: symbol and reason (dropped also the gate);
  6. no order button, no order link, no trade-card link.
  When `job.income` is null on a succeeded run, it shows the existing "Result unavailable" text; on a failed run, nothing (the Summary already shows the error).
- `ScanJobScreen`, `ScanRunScreen`, `ManualRunScreen`: when `job.mode === 'income'` render `<IncomeResult job={…} />` instead of `<Candidates …/>`. `Summary` names a manual Income run `Income scan`.
- Online only; no offline snapshot, no `m-sw.js` change.

### D8. Docs

- `docs/mobile/SETUP.md`: a short "Income scans on the phone" paragraph (make an Income entry in Settings → Scheduled scans; start/cancel on `/m`; results are Unvalidated; nothing is sent; alerts as for other scans).
- `docs/architecture.md`: the scan-jobs row mentions the Income mode and `income_saved_scan.py`.
- ADR 0006 unchanged (it already says alerts come for free).

## Tickets

1. **T1 backend: Income as a saved-scan mode that runs** — D1, D2 (`run_for_request`, `summary_text`, labels), D3, D4. Files: `schemas/scan_schedule.py`, `services/income_saved_scan.py` (new), `services/scan_schedule_scheduler.py`, `services/scan_job_runner.py`, `services/scan_job_store.py`, tests. Blocked by: none.
2. **T2 backend: phone read views for Income runs** — D2 (`trusted*`, `candidate_count`, `latest_manual_job`), D5. Files: `routers/scan_jobs.py`, `services/scheduled_run_view.py`, `services/income_saved_scan.py`, tests. Blocked by: T1.
3. **T3 PC: Income entries in Settings → Scheduled scans** — D6. Files: `lib/api.ts`, `app/(frame)/settings/page.tsx`, `lib/searchProfilesStore.ts`, tests. Blocked by: T1.
4. **T4 phone: Income runs on `/m`** — D7, D8. Files: `lib/mobile/scanJobs.ts`, `lib/mobile/router.ts`, `components/mobile/ScanJobs/{ScanScreen,IncomeResult,ScanJobScreen,ScanRunScreen,ManualRunScreen,RunDetail}.tsx`, `docs/mobile/SETUP.md`, `docs/architecture.md`, tests. Blocked by: T2.

## Tests (written first)

**T1 (`backend/tests/test_income_saved_scan.py`, plus the existing scan-schedule / scan-job test files):**
1. An Income entry (`resolved_request {mode: "low_risk_weekly", beginner_only: true}`) is accepted by POST `/api/scan-schedule`; a bad Income request (`mode: "nope"`, an extra key, an options body under `mode: "income"`) → 422. Existing options/stocks entries still validate.
2. `build_request_from_entry` on an Income entry returns an `IncomeScanRequest` with those values.
3. `run_for_request` with `income_scan.run_income_scan` patched to return a result holding a `NaN` and an `inf` float → a dict with `None` in their place, and `json.dumps(..., allow_nan=False)` succeeds.
4. Phone job: start on an Income entry → 202; with `run_income_scan` patched, the job ends `succeeded`, `candidate_count` = number of candidates, `status_counts` is `null`, `regime` is `null`, and `_notify` (patched) got `"Scan done: 2 candidates, Income · Low-risk weekly · beginner"`.
5. Phone job failure: `run_income_scan` raising `IncomeConfigError` → `failed`, `error == "scan_failed"`; a `RuntimeError("secret")` → `scan_failed` and `"secret"` is in no API body.
6. Scheduled run: `_run_scheduled_entry` on an Income entry records a `success` row whose `result_json` parses and holds the candidates; the success notice and push (patched) get the candidate count. A raised scan → an `error` row with `"scan_failed"` and the error notice.
7. Cancel of a running Income job → `cancelled`; when the patched scan then returns, the row stays `cancelled` and no "Scan done" notice is sent.
8. `test_income_never_reaches_orders.py` passes unchanged and its file list includes `income_saved_scan.py`.

**T2 (`backend/tests/test_income_phone_views.py`):**
1. `/entries` lists an Income entry with `mode "income"`, null direction/horizon and the D2 summary.
2. `GET /api/scan-jobs/{id}` for a succeeded Income job → `candidates == []`, `income` equals the stored result (validated), no `order_hint` key anywhere in the body; `phone_order.order_hint` (patched to raise) is never called.
3. A stored Income result that no longer validates (e.g. `market_safety` removed) → `income: null`; in the scheduled view `result_unavailable: true`.
4. `GET /api/scan-jobs/scheduled/{run_id}` for an Income run → summary with `mode "income"`, `status_counts null`, `regime null`, `candidate_count`, plus `income`; `GET /api/scan-jobs` `runsByEntry` includes it.
5. `GET /api/scan-jobs/manual` → `income` null with no desktop job; after a succeeded `income_scan_jobs` job (seeded via `_jobs`) → the D5 summary (id = job id). A newer *failed* job does not replace it. `GET /manual/income` → summary + `candidates []` + `income` (a non-finite float in the stored model → `null`); none → 404.
6. Card routes for an Income job, scheduled run and `/manual/income/<id>/card/X` → 404.
7. Options and stocks job/scheduled/manual details are unchanged (no `income` key) — existing tests stay green.

**T3 (`frontend/app/(frame)/settings/__tests__/`):**
1. "+ Add Income entry" posts the D6 body (no profile needed, no error with zero saved profiles).
2. An Income row shows the `Income` tag, the Income-mode select and the beginner checkbox, and no profile select or missing-profile warning; changing the mode sends `profile_id "income:set_and_forget"`, `profile_name "Set-and-forget"`, `resolved_request {mode: "set_and_forget", beginner_only: false}`; ticking beginner sends `beginner_only: true` and `profile_name "Set-and-forget (beginner)"`.
3. `resyncScheduleEntriesForProfile` never PUTs an Income entry.

**T4 (`frontend/components/mobile/ScanJobs/__tests__/`, `frontend/lib/mobile/__tests__/`):**
1. `router`: `#/scan/manual/income` → the manual screen for Income; `#/scan/manual/income/<id>/X` → no route.
2. `ScanScreen`: an Income entry card shows `Income`; the manual section shows an Income row ("Never run" when null).
3. `IncomeResult` with a fixture result: Unvalidated label and nothing-sent text first; market safety verdict and reasons; a candidate's put numbers exactly as given, including "Buy back at 0.62 (50% profit)"; a missing `delta`/`dte` prints `—`; paused/waiting/dropped lists with reasons; no link whose href is an order or card hash.
4. `ScanJobScreen` / `ScanRunScreen` / `ManualRunScreen` with an Income detail render `IncomeResult` and no "No candidates"; with `income: null` on a succeeded run → "Result unavailable".
5. `mobileReadOnly.static.test.ts` passes unchanged.

## Acceptance

- [ ] An Income saved scan can be made on the PC, started and cancelled from `/m`, and run on its schedule; its results show on `/m` with the Unvalidated label and the nothing-sent notice, and no order path.
- [ ] `/m` shows the PC's last Income run (desktop job).
- [ ] `MobileAuthGuard` still nine writes; `mobileReadOnly.static.test.ts` and `test_income_never_reaches_orders.py` unchanged and green.
- [ ] No database schema change; no new error code.
- [ ] Typecheck and full tests green; plan audit and code audit clean (`audit_rule`). PR labelled `door:one-way`; Kenneth merges.

## Out of scope

- Ad-hoc Income parameters from the phone (presets live on the PC schedule; ADR 0006 trade-off).
- Any order, roll or buy-back placement from the phone (#1015, one-way).
- An Income trade-card screen (the detail already carries the put numbers).
- Offline caching of Income results.
- Stopping the worker thread on cancel.
