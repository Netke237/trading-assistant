# MOBILE-SCHEDULED-RESULTS - plan (draft 1)

Board item #795 is the tracking issue. Follows `MOBILE-P2-SCAN-JOBS` (#720, merged; plan `2026-12-06-mobile-p2-scan-jobs-plan.md`).
**Status: draft 1, plan audit not run; no tickets, no code.**

Scope (item body): on the phone, each saved scan shows its latest run, whether the phone or the schedule started it, and the candidates of a scheduled run can be opened with the same cards as a phone job. Read-only: no new phone write.
Out: orders from results (#721); editing schedules on the phone; a "running" state for scheduled runs (a scheduled run is only recorded when it has finished, see F4).

## Decisions

| Id | Decision |
|---|---|
| D1 | **Push for scheduled runs: yes** (Kenneth, this session's chat, 2026-12-08, `MOBILE-SCHEDULED-RESULTS-PUSH-2026-12-08`). A finished scheduled run (success or error) also sends a Web Push whose click opens that run on the phone. Telegram/Gmail are unchanged. |
| D2 | **Everything the phone reads stays under `/api/scan-jobs`** (`routers/scan_jobs.py`), so the phone's one pinned fetch target (`${getApiBase()}/api/scan-jobs${suffix}`) is unchanged and only one read suffix is added. `/api/scan-schedule/*` and the desktop Settings UI are not touched. |
| D3 | **Which run is "latest" is decided by the server**, not the phone (the phone's data module computes nothing). Order per saved scan: a live phone job (queued/running) is newest; otherwise the later finish time (`finished_at` for a job, `fired_at` for a scheduled run, which `record_scheduled_scan_run` stamps at completion); an exact tie puts the phone job first. |
| D4 | **A scheduled run's error is shown only as a fixed code**, never the stored text: stored `"scan_failed"` → `scan_failed`; stored text equal to the `_LegacyCapUnitsError` message (`scan_job_store.ERROR_MESSAGES["legacy_cap_units"]`) → `legacy_cap_units`; anything else, including rows written before the scheduler stopped storing `str(exc)` → `scan_failed`. |
| D5 | **Legacy stored results are read defensively.** Rows written before 2026-10-13 (`fbb1d241`) hold `result.model_dump_json()` instead of `persisted_result(...)`; the same candidate field names exist in both (options camelCase field names, stocks snake_case), so one projection reads both. Unparseable JSON, a non-dict root or a non-list `candidates` → `result_unavailable: true`, zero candidates, no counts — never a 500 and never a guessed number. Each projected value is type-checked (finite number or `None`; status only `PASS`/`CAUTION`/`REJECT`; symbol only the ticker pattern; label strings length-capped) for scheduled runs. |
| D6 | **The mobile guard is not edited.** Every new route is a GET, already allowed for an edge session; the four-write allowlist is unchanged and stays pinned. |

## Gate exposure (`audit_rule`)

- **A wrong number in front of a user.** Counts, candidate count, regime and stale flag of a scheduled run come from the same pure helpers jobs use (`candidate_status_counts`, `derive_regime`, `is_stale`) over the stored result; cards use the existing `compact_candidate` field mapping. A legacy or damaged row shows "result unavailable", never zeros as if the scan found nothing (`candidate_count: null` there, so the phone prints no count). Wrong origin label or wrong "latest" choice is a wrong statement about which result is current: pinned by tests over every ordering case in D3.
- **Corrupt persisted data.** No schema change, no migration. `record_scheduled_scan_run` only gains a return value (the new row id). The push send has its own try/except after the row is committed and after Telegram, so a push failure can never change or lose the run record or the Telegram notice.
- **A broker order.** None: read-only screens, no order path.
- Not gate-level: wording, layout.

## Facts found in the code (origin/main 99686649, 2026-12-08)

- `ScheduledScanRunModel` (`models/scheduled_scan_run.py`): `id` = `str(uuid4())` (36 chars with dashes), `schedule_entry_id`, `mode`, `fired_at` (set at write time = completion), `status` `success|error`, `error` (text), `result_json`. Written only by `scan_schedule_store.record_scheduled_scan_run` from `_run_scheduled_entry` (`services/scan_schedule_scheduler.py:176-247`), which also serves `POST /api/scan-schedule/{id}/run-now`. Error rows store `"scan_failed"` or the legacy-cap message; mode may be `"unknown"` on an error row.
- Retention: `prune_scheduled_scan_runs` (90 days default, nightly) keeps each entry's latest success; deleting an entry deletes its rows.
- Phone job API (`routers/scan_jobs.py`): `GET /entries`, `GET ""` → `{jobs, lastByEntry}`, `GET /{32-hex}` → summary + `candidates` via `compact_candidate`, two POSTs. `scan_job_store.to_summary` is the job summary shape.
- Push: `push.send_to_all(subject, plain, job_id)` builds `{"title","body","url":"#/scan/<job_id>"}`; no-op without VAPID. Called from `scan_job_runner._notify` in its own try/except.
- Phone: `lib/mobile/scanJobs.ts` (one `fetch`; static test pins reads `''`, `'/entries'`, `` `/${id}` `` and the two writes), `lib/mobile/router.ts` (`#/scan/<32-hex>` → `scan-job`; anything else → Home), `components/mobile/ScanJobs/` (`ScanScreen` uses `lastByEntry`, `ScanJobScreen`), `components/mobile/MobileApp/index.tsx` (route switch), `public/m-sw.js` (`SCAN_HASH = /^#\/scan\/[0-9a-f]{32}$/` filters push and click URLs), `__tests__/mobileReadOnly.network.test.tsx` (presses every control on every route hash and asserts the POST set).

## Design

### Backend
1. **Store reads** (`services/scan_schedule_store.py`): `get_scheduled_scan_run(db, run_id)` and `latest_scheduled_scan_runs(db, entry_ids)` → `{entry_id: row}` (one query per entry, ordered `fired_at desc, id desc`, limit 1; entry count is small). `record_scheduled_scan_run` returns the new row's id (callers that ignore it are unchanged).
2. **Scheduled-run view** (new `services/scheduled_run_view.py`, pure, no DB): `run_summary(row, entry, *, now=None) -> dict | None` returns the job summary shape plus `origin: "schedule"`: `id`, `entry_id`, `profile_id`/`profile_name` from the entry, `mode` (row mode if `options|stocks`, else the entry's, else `None` → the run is omitted), `status` (`success`→`succeeded`, `error`→`failed`), `created_at`/`started_at` `None`, `finished_at` = `fired_at`, `error` (D4 code or `None`), `candidate_count` (`None` when `result_unavailable`), `status_counts`, `regime`, `summary` (`scan_job_runner.summary_text(entry)`), `stale` (`is_stale(fired_at)` on success only), `result_unavailable`. `run_detail(row, entry)` adds `candidates` (D5-sanitised `compact_candidate`). `scan_job_store.to_summary` gains `origin: "phone"` (and `result_unavailable: false`).
3. **Router** (`routers/scan_jobs.py`): `GET ""` keeps `jobs` and `lastByEntry` exactly, and adds `runsByEntry: {entry_id: [summary, …]}` — at most one phone job (the existing last) and one scheduled run (the latest) per listed entry, ordered per D3, so `runsByEntry[id][0]` is the latest. Entries are those `GET /entries` lists. New `GET /scheduled/{run_id}` with `run_id` matching the canonical lowercase uuid4 text (`[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}`), else 404; a row whose entry no longer exists or whose mode is unresolvable → 404.
4. **Push for scheduled runs (D1)** (`services/push.py`, `services/scan_schedule_scheduler.py`): `push.py` gets one internal `_send_all(subject, plain, url)`; `send_to_all(subject, plain, job_id)` keeps its signature and payload; new `send_scheduled_run(subject, plain, run_id)` sends `url "#/scan/scheduled/<run_id>"`, each refusing an id not matching its pattern (no send). In `_run_scheduled_entry`, after the row is recorded and after the existing Telegram notice, in its own `try/except` that logs and never re-raises: success → `"Scheduled scan done"`, `"Scheduled scan done: N candidate(s), <entry label>"`; error → `"Scheduled scan failed"`, `"Scheduled scan failed: <ERROR_MESSAGES[D4 code]>"` — never `str(exc)`. The `run-now` endpoint pushes too (it is a scheduled run record).

### Phone
5. **Data module** (`lib/mobile/scanJobs.ts`): `ScanJob` gains `origin: 'phone' | 'schedule'` and `result_unavailable: boolean`, `candidate_count: number | null`; `ScanJobList` gains `runsByEntry`; `isJob` requires a known `origin`. New read `fetchScheduledRun(id)` → `request(`/scheduled/${id}`)`, refusing a non-uuid id like `fetchJob`. Still no computation; still one fetch. Static test: read suffixes become `''`, `'/entries'`, `` `/${id}` ``, `` `/scheduled/${id}` `` (writes unchanged).
6. **Route** (`lib/mobile/router.ts`): `#/scan/scheduled/<uuid>` → `{ screen: 'scan-run', runId }`; `scanRunHash(id)`; anything malformed is still Home. `router.test.ts` extended.
7. **Service worker** (`public/m-sw.js`): the push/click URL filter also accepts `#/scan/scheduled/<uuid>`; `serviceWorker.test.ts` extended (accepted, and a malformed scheduled hash dropped). `CACHE_NAME` unchanged (caching rules do not change).
8. **Screens** (`components/mobile/ScanJobs/`): `ScanScreen` renders `runsByEntry[entry.id]`: each run with its origin label ("Phone" / "Scheduled"), the first one marked "Latest", each with "Open results" (job → `scanJobHash`, scheduled → `scanRunHash`); Start/Cancel and the 5 s live poll still follow the phone job only. New `ScanRunScreen` (same `Summary` and `CandidateCard`, origin label, no Cancel, "Result unavailable" when `result_unavailable`); `MobileApp` routes `scan-run` to it. `jobText` unchanged except a "Scheduled"/"Phone" label helper.
9. **Network test**: the press-everything route list gains a scheduled-run hash with a mocked answer; the POST set stays exactly the existing writes.

## Tickets (cut only after the plan audit is clean)

| # | Ticket | Blocked by |
|---|---|---|
| T1 | Backend read side: store reads, `scheduled_run_view.py`, `origin` on job summaries, `runsByEntry` + `GET /scheduled/{run_id}`, D3/D4/D5 tests (legacy row, damaged JSON, mode `unknown`, deleted entry, every ordering case), guard-app test that the new GET passes for an edge session and a POST to it is 403 | none |
| T2 | Backend push for scheduled runs: `record_scheduled_scan_run` returns id, `push.send_scheduled_run`, scheduler push after Telegram; tests (payload url, no raw error text, push failure keeps row and Telegram) | T1 (same file `scan_schedule_store.py`) |
| T3 | Phone data + route + SW: `scanJobs.ts`, `router.ts`, `m-sw.js`, static / router / SW tests | T1 (API contract) |
| T4 | Phone screens: `ScanScreen` runs list, `ScanRunScreen`, `MobileApp` route, network test | T3 |
| T5 | Docs: `docs/mobile/SETUP.md` (scheduled results and push on the phone), `CLAUDE.md` mobile section line, phase record | T2, T4 |

## Verification the coordinator runs

- Backend suite on Python 3.11; frontend `npm run typecheck` and `npm run test`; `npx playwright test --config=playwright.mobile.config.ts`.
- Runtime evidence: backend against a SQLite DB holding a phone job and scheduled rows (new format, legacy format, error with raw text) for one entry; `GET /api/scan-jobs` and `GET /api/scan-jobs/scheduled/<id>` responses captured.
- Not verifiable by agents: the real phone and real push delivery (Kenneth).

## State / audit

`audit_rounds: 0`, `audit_clean: false`, `plan_audit_clean: false`. Cap: three rounds per stage.
