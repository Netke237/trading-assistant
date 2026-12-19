# DESKTOP-STALE-RUN-WARNING — plan (#988)

Board item #988 is the scope; this plan says how. Door: two-way (display only).

## Problem Statement

On the desktop, the screener step tables (Options: Step 3 results, Stock Ranking, Vol + Events, Contracts, Trade Card; Stocks: Step 3, Strategy, Backtest, Position) show the browser's own saved scan (`scanStore`, localStorage). Scans started from the phone or by a schedule are saved only on the backend (scan reports) and never replace those tables. On 2026-12-18 Step 6 still listed the desktop run of 2026-12-11 while a phone run of the same mode had finished that afternoon; the only hint was small grey text in Step 3's saved-report box. Kenneth read the two lists as a mismatch. Old candidates can be mistaken for the latest ones.

## Solution

One notice at the top of the screener step content, for the Options and Stocks step pages listed above, that compares the run the tables show with the newest finished backend run of the same scan category:

- **Newer run exists**: a prominent caution notice: "These tables show the desktop run of <date time>. A newer <Options|Stocks> scan finished <date time> (from <origin>)." plus what to do: "Run the scan again here to load it into these steps, or view the newer run's read-only results." The second part is a button that opens the existing `SavedScanReportInspector` as a drawer for that category (read-only saved report with its candidate table).
- **Tables show the newest run, or no newer finished run exists**: no notice.
- **Could not check** (scan-report read failed: backend unreachable, storage unavailable): a notice that says the check failed and that a newer scan may exist, naming the run the tables show; never worded as "up to date". A "Check again" button retries.
- **Cannot compare** (the table result has no usable timestamp and its run id differs from the newest backend run): a notice "A saved <mode> scan from <date time> (<origin>) is not the run these tables show; it may be newer." Never silent, never "up to date".
- **A newer result may have been replaced** (no newer complete report is visible, but the backend's latest attempt is a different run that ended after the table's run, whatever its end status; or a succeeded phone job of the matching mode finished after the table's run and its report is not visible): a notice "A <mode> scan finished <date time> (<origin>, <status>) after the run these tables show (<date time>). A newer result may exist or may have been replaced on the backend; view the saved report or run the scan again." Reason: the backend keeps only two reports per category and deletes others (see Implementation Decisions), so a newer complete run can vanish.
- No table result at all: no notice (the pages already show their own empty state).

## User Stories

1. As Kenneth, I want Steps 4–7 to warn me when a newer scan of the same mode finished elsewhere, so that I don't act on an old candidate list.
2. As Kenneth, I want the warning to name the date and time of the run the tables show, so that I know how old it is.
3. As Kenneth, I want the warning to name the date, time and origin (phone, schedule, desktop) of the newer run, so that I recognise it.
4. As Kenneth, I want the warning to tell me what to do, so that I can get the current list.
5. As Kenneth, I want a button that opens the newer run's read-only results, so that I can compare without re-running.
6. As Kenneth, I want no warning when the tables already show the newest run, so that the notice keeps its meaning.
7. As Kenneth, I want no warning when nothing ran after the tables' run (a run still running is not "newer results"), and a softer "may have been replaced" notice — never silence — when a later run ended without a visible complete result, because the backend may have deleted a newer complete one.
8. As Kenneth, I want a clear "could not check" message when the backend cannot be reached, so that I never read silence as "up to date".
9. As Kenneth, I want the same behaviour on the Stocks steps, compared with Stocks runs only (and Pullback runs when the table came from a Pullback scan), so that modes never cross.
10. As Kenneth, I want Step 3's results area to carry the same notice, so that I see it where the scan starts.
11. As Kenneth, I want the notice to re-check when I open another step or run a scan, so that it does not keep showing a stale verdict after I re-run.
12. As Kenneth, I want my saved browser data untouched, so that nothing I saved is lost.

## Implementation Decisions

- **One seam: a new organism `NewerScanNotice`**, rendered once by the screener nested layout directly above the step content (inside the scroll area, before `ScreenerStepGate`'s children). The layout already wraps every step page; placing it there avoids editing five-plus step pages. It reads the pathname and `screenerMode` to decide what applies:
  - Options mode, slugs `step-3-direction`, `step-4-ranking`, `step-5-vol-events`, `step-6-contracts`, `step-7-trade-card` → category `options`; table = `scanResult`.
  - Stocks mode, slugs `step-3-direction`, `step-4-stocks`, `step-6-backtest`, `step-7-position-card` → category `stockScanRequest?.category ?? 'stocks'` (`'stocks' | 'pullback'`); table = `stockScanResult`.
  - Any other slug or mode (Steps 1–2, Pre-Breakout, Income) → renders nothing and makes no request.
- **Table identity** = `{ runId: result.report_run_id ?? null, at: result.timestamp }`. `timestamp` is the backend's UTC ISO time (with offset) set when the result was built, so it compares directly with scan-report times. `optionsScanAt` / `stockScanAt` are local wall-clock strings without zone and are **not** used.
- **Newest finished backend run**: `api.getLatestScanReport(category)` returns `latest_attempt` (the newest started run) and `previous_report` (the last run that recorded diagnostics, only when it differs from the latest). **The backend keeps only these two per category and deletes every other report** (`scan_reports._prune`): a later run that ends `failed` with diagnostics becomes the usable report and deletes an earlier `complete` one; a run that finishes while it is no longer the latest is deleted at once. So a newer complete run can be gone. Candidates for a **newer** verdict are those of the two with `status === 'complete'` and a parseable `ended_at`; the newest by `ended_at` wins. `running` never counts.
- **Pure decision function** `compareTableRun(table, latest)` in `frontend/lib/` (new module, e.g. `newerScanRun.ts`) returning one of:
  - `{ kind: 'none' }` — only when none of the verdicts below applies (no table result; or no newer complete report, no `replaced` evidence). A newest complete report equal to the table's run, or older than it, rules out `newer` only; `replaced` is still evaluated (e.g. the usable report is the table's own run while a later run failed without promotion).
  - `{ kind: 'newer', run }` — newest complete run has a different `run_id` and `ended_at` strictly after the table's `at`.
  - `{ kind: 'unknown', run }` — the table's `at` is missing or unparseable, and the newest complete run's `run_id` differs from the table's.
  - `{ kind: 'replaced', evidence }` — no `newer` verdict, the table's `at` is parseable, and either (a) `latest_attempt` has a terminal status (anything but `running`), a `run_id` different from the table's, and `ended_at` strictly after the table's `at`; or (b) a phone job (`jobs[]` from `GET /api/scan-jobs`) with status `succeeded`, matching mode (`options` for category options; `stocks` for categories stocks and pullback — jobs do not carry the stocks/pullback category, so the notice names it "Stocks/Pullback" in that case), `finished_at` strictly after the table's `at`. or (c) a schedule run (`runsByEntry[*]` items from the same `GET /api/scan-jobs` response with `origin: "schedule"`; `finished_at` is the schedule row's `fired_at`, written after the scan ends) with status `succeeded`, the same mode matching and naming, and `finished_at` strictly after the table's `at` (a manual scan in another browser runs outside the scheduler semaphore, so a schedule run that finishes while that scan is still the latest attempt is deleted from scan reports at once; `runsByEntry` still lists it). (b) and (c) are skipped when the jobs read failed. `evidence` is the latest such item (report or job) with its time, origin and status.
  Precedence: `newer` > `unknown` > `replaced` > `none`. The scan-report fetch failing is handled by the component as `'error'` (regardless of the jobs read).
  The function signature becomes `compareTableRun(table, latest, jobs | null)`.
- **Origin of the newer run**: scan reports record `trigger` `manual` (desktop browser, this or another) or `scheduled` (both the schedule **and** phone-started jobs use `scheduled`; see `scan_job_runner._execute`). To tell phone from schedule, the notice also reads `GET /api/scan-jobs` (new read-only `api.listScanJobs()` returning `{ jobs, runsByEntry }`; desktop read only, no writes): a report with trigger `scheduled` is "phone" when a job with **any terminal status** (`succeeded`, `failed`, `cancelled`, `interrupted` — a phone scan that fails ends its report `failed` and its job `failed`, both with trigger `scheduled`), `mode` equal to the run's mode (`options` for category options; `stocks` for categories stocks/pullback), `(started_at ?? created_at) <= report.started_at` and `finished_at >= report.ended_at` exists (only one scan runs at a time under the scheduler semaphore, so containment identifies the job); otherwise "schedule". If the jobs read fails, the origin reads "phone or schedule". `manual` reads "desktop". Any other trigger value is shown as-is. This mapping is a second pure function `runOrigin(report, jobs | null)` in the same module. The jobs read runs on every check, in parallel with the scan-report read, because it also feeds the `replaced` verdict; its failure never turns into "up to date" (the report-only verdict stands, origins read "phone or schedule").
- **Times shown** in the browser's local time as `18 Dec 2026, 17:14` (a small formatter with an optional `timeZone` argument so tests can pin `UTC`). Unparseable time → "unknown time" (never a made-up time).
- **When it checks**: on mount, **on every pathname change** (the screener layout stays mounted across step navigation, so mount alone would never re-check when Kenneth moves from Step 3 to Step 6), when the window regains focus/visibility, when the category or the table's `runId`/`at` changes (a new desktop scan), and on "Check again". One request at a time; a stale response (category or table changed meanwhile) is dropped via an abort/active flag, as `SavedScanReportInspector` does. No polling.
- **Look**: caution tint per `CODING_STANDARDS.md` §4 (`color-mix(in srgb, var(--caution) N%, var(--bg-surface))`, `1px solid` border, no shadow), `role="status"` for newer/unknown, `role="alert"` for could-not-check; text through the primitives.
- **No store change**: reads `scanStore` with selectors only; no new persisted field, no version bump, no storage key touched. No backend change.

## Testing Decisions

- Tests check what the user sees for known inputs, at the highest seam: the `NewerScanNotice` organism rendered with a seeded `useScanStore` state, a mocked `usePathname`, and mocked `api.getLatestScanReport` / `api.listScanJobs` (prior art: `components/organisms/SavedScanReportInspector/__tests__/SavedScanReportInspector.test.tsx`, which mocks `@/lib/api`; screener pages' tests mock `next/navigation`).
- Required component cases (each maps to an acceptance line):
  1. Options, table run A (timestamp 2026-12-11T18:35Z), latest complete run B ended 2026-12-18T16:33Z with trigger `scheduled` and a matching succeeded phone job → notice names the table run's date, B's date and "phone"; same on Step 6's slug and Step 4's slug.
  2. Same but no matching job → "schedule"; jobs read rejects → "phone or schedule".
  3. Table run id equals the latest complete run → no notice.
  4. Latest attempt `running` newer than the table, previous report older, no job after the table → no notice. Latest attempt `failed` (ended after the table), `previous_report: null` → "may have been replaced" notice naming its time/status (the F1 deletion path). A succeeded phone job finished after the table's run with no visible report → "may have been replaced" notice.
  4b. `previous_report` = the table's own run, `latest_attempt` failed and ended after it → "may have been replaced".
  4c. Latest attempt `running` (manual, another browser), `previous_report` older, `runsByEntry` holds a succeeded schedule run of the mode finished after the table → "may have been replaced" naming "schedule".
  4d. Latest attempt `failed` / `cancelled` with trigger `scheduled` and a matching failed / cancelled phone job → origin "phone", not "schedule".
  10. Re-check on navigation: mounted on Step 3 with a `none` verdict; the mock then returns a newer run; the pathname changes to Step 6 → the notice appears (a second request was made).
  5. No backend report at all (`latest_attempt: null`) → no notice.
  6. `getLatestScanReport` rejects → "could not check" alert, never "up to date"; "Check again" re-requests.
  7. Stocks mode on `step-6-backtest` with a `pullback` table request → requests the `pullback` category; Stocks result compared with Stocks runs.
  8. Steps 1–2, Pre-Breakout and Income → no request, no notice.
  9. "View newer run" opens the saved-report drawer for the category.
- Unit tests for `compareTableRun` (`none` / `newer` / `unknown` / `replaced` incl. both evidence sources, precedence, equal times, unparseable times, jobs `null`) and `runOrigin` (containment edges, any terminal job status, `created_at` fallback, mode mismatch, null jobs).
- A static/behaviour check that the notice writes nothing to storage is not needed beyond: no `scanStore` setter is called (the component only uses selectors); the reviewer checks there is no new persisted field.
- Red before green for each; sabotage check before the PR (flip the `ended_at` comparison or drop the run-id equality → cases 1/3 go red).

## Tickets (for `/to-tickets`)

1. **T1 — decision + origin functions and the jobs reader** (`lib/newerScanRun.ts`, `api.listScanJobs`, unit tests). Size S, no blocker.
2. **T2 — `NewerScanNotice` organism in the screener layout** (component, CSS module, layout render, component tests 1–10). Blocked by T1.

Both are thin enough to stay under the ~500-line auditable limit together.

## Out of Scope

- Loading a phone/scheduled run into the desktop step tables. Not recommended now: it writes saved browser data (store version bump, migrate) and would make the tables' origin ambiguous; the read-only drawer covers the comparison need. A separate item if Kenneth wants it.
- Pre-Breakout / Fib: their backend runs can only be started from a desktop browser (phone jobs and schedules support only `options` / `stocks`), so the misread case does not arise from the phone or a schedule; their page already shows the saved-report box with the table run id.
- Any change to scans, scores, contracts, orders, the phone app, or the backend; company names in results.
- Recording a distinct `phone` trigger on the backend (would change persisted report data); the jobs cross-check covers the display.

## Further Notes

- Residuals: `runsByEntry` holds only the latest schedule run per saved entry and `jobs` the last 30 / 14 days of phone jobs; an older deleted run that is superseded by a later visible one is covered by that later one. A manual run from another browser that is deleted (it finished while not the latest attempt) leaves no trace readable from these APIs.

- The notice is advisory display only; it changes no number on any step. Wrong output here would be a wrong date/origin in a sentence, not a wrong price or order value.
- Evidence of the incident: phone job f496a972 (2026-12-18 16:14 UTC) vs desktop table run 510e8e4e (2026-12-11 18:35).
