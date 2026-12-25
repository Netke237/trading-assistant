# Income stage 1 close: 2027 macro event dates (#1070) — Plan

**Phase:** `INCOME-STAGE1-CLOSE` · **Issue:** #1070 (part of #915, "Further Notes" questions 1-3)
**Branch:** `board/income-stage1-close-55ace21b`
**Door:** two-way (config values, tests, docs; no order, broker call, deletion, schema change or message)

## Problem

`market_safety.macro_events` is empty and `macro_events_valid_through` is null in `backend/config/income_rules.yaml`. The macro part of Gate 1 therefore never stops an Income scan; the screen only warns that the list is not set.

## The dates (31 events)

**FOMC, 7 decision days** (second day of each meeting): 2027-01-27, 03-17, 04-28, 06-09, 07-28, 09-15, 11-17.
Read directly on 2026-12-24 from:
- https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm ("Last Update: December 09, 2026"): January 26-27, March 16-17, April 27-28, June 8-9, July 27-28, September 14-15, "October 26-27 Monetary Policy Strategy Meeting", November 16-17; next meeting January 25-26, 2028.
- https://www.federalreserve.gov/newsevents/pressreleases/monetary20261112a.htm (revised schedule, 2026-11-12): the Committee "will announce its policy decision as usual on the second day of each meeting, except the October 26-27 meeting. That meeting will be dedicated to the discussion of broad monetary policy strategy issues".

The item's acceptance line says 8 FOMC days. The official schedule gives 7: October has no policy decision, and there is no December meeting.

**CPI (12) and jobs report (12):** the YAML block in https://github.com/Netke237/trading-assistant/issues/1070#issuecomment-8033008819. The dates came from web search summaries; Kenneth compared them with the two official BLS schedules (`/schedule/news_release/cpi.htm`, `/schedule/news_release/empsit.htm`) and answered "dates match". bls.gov refuses automated clients, so no agent has read those pages.
- JOBS: 2027-01-08, 02-05, 03-05, 04-02, 05-07, 06-04, 07-02, 08-06, 09-03, 10-08, 11-05, 12-03
- CPI: 2027-01-13, 02-11, 03-10, 04-13, 05-12, 06-10, 07-14, 08-11, 09-14, 10-14, 11-10, 12-10

`macro_events_valid_through: "2027-12-31"`. Nothing is missing before the first entry (no FOMC, CPI or jobs release falls between today and 2026-12-31).

## Change (one ticket)

1. `backend/config/income_rules.yaml`
   - Fill `macro_events` with the 31 entries, grouped FOMC / JOBS / CPI, dates as quoted strings; set `macro_events_valid_through`.
   - Replace the "proposed default" comment with: kept by hand (Kenneth's answer 2026-12-23), refresh once a year and when a source changes its schedule, the four source URLs, how each was checked and when, and why October has no FOMC entry.
   - The universe comment says "spec question 3, proposed default": record that Kenneth confirmed the fixed list. The list itself is unchanged.
   - `cloud3` / `cloud4` stay `verified: false` (no values posted on #1070).
2. `docs/architecture.md`, Income path: one sentence on the hand-kept macro list, its `valid_through` and the yearly refresh.
3. No change to `backend/app/`, the frontend, thresholds, `event_window_days` or the Unvalidated label.

## Tests (existing seams: `income_config.validate` / `health`, `check_macro_events`, `evaluate_market_safety`, `POST /api/income/scan`)

New, red before the config change:
- **T1 shipped calendar** (`test_income_config.py`): the shipped list, grouped by name, equals the literal dates above; no duplicates; names only FOMC, CPI, JOBS; `valid_through` is 2027-12-31.
- **T2 every shipped event stops a scan** (`test_income_market_safety.py`): for each entry in the shipped list, `check_macro_events` blocks 2 days before and on the day, naming that event and date. It asserts the list has 31 entries, so an empty list cannot pass.
- **T3 whole gate, fixed date**: shipped config, QQQ green and VIX calm. Wed 2027-01-06 (2 days before the 01-08 jobs report) → `unsafe`, and the only reason is the JOBS one. Tue 2027-01-05 → `safe`, `macro_events_out_of_date` False.
- **T4 screen warning**: a scan through the endpoint, with both clocks (scan and health check) at 2026-12-24, has no macro text in `config_warnings`; the same with the clocks at 2028-01-01 has it (yearly refresh reminder).

Guard, green before and after:
- **T5 October**: 2027-10-26 and 10-27 are not blocked.

Existing tests that pin the old empty list:
- `test_empty_macro_list_is_reported_as_out_of_date` relied on the shipped list being empty: set an empty list and null on the `doc` fixture and call `validate`. Same behaviour, explicit input.
- `test_safe_market_returns_safe_and_cash_reserve_text`: `macro_events_out_of_date` is now False for the shipped config.
- `test_ripster_periods_and_unverified_flags` stays as it is.

## Acceptance

- [ ] 31 events in the config; the PR lists the source URLs and the 7-not-8 explanation
- [ ] T1-T5 green; T1-T4 seen red first; full backend suite (Python 3.11), frontend typecheck and tests green
- [ ] Sabotage: removing or moving one date turns T1 red; emptying the list turns T1-T4 red
- [ ] #915 gets a comment recording answers 1-3
