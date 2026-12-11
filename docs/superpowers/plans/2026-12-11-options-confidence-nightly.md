# OPTIONS-CONFIDENCE-NIGHTLY — plan (#852)

Scope and acceptance are in issue #852. This plan says how.

## 0. Measured before building

`compute_confidence` on synthetic bars of the configured length, one thread, this PC:
**13.0 s per symbol** for 2 directions × 3 horizons (intraday 0.6–1.3 s, swing 2.8–3.5 s,
position 2.1–2.7 s). 540 symbols ≈ **1 h 57 min** for the default ATR pairs. It fits
overnight (05:30 → about 07:30 operator time). Each extra saved-schedule ATR pair adds
about a third of that (one horizon).

## 1. Five years of history (backend)

New module `backend/app/services/confidence_history.py`, the one place that says which
bars the Options confidence input uses:

- `window_start(horizon, end) -> date`: `max_bars = int(history_years*252) + n_days`
  (the same expression `compute_confidence` truncates with, read through
  `load_backtest_cfg`); calendar days = `ceil(max_bars * 365 / 252) + 30`.
  Loading at least `max_bars` bars makes every caller's result identical, because
  `compute_confidence` cuts to the last `max_bars`.
- `widest_window_start(end)`: the earliest of the three.

`routers/scan.py::_process_symbol` (cache miss only):

- load `get_bars(symbol, window_start(horizon, today), today)`; compute confidence from it;
  cache it.
- If that load raises, returns nothing, or returns fewer bars than the scan's own
  `candles`: compute from `candles` as today and **do not cache** (a short-history value
  must not be served for a week). A symbol that really has little history returns the
  same bars from both reads and is cached normally.
- `candles`, scores, indicators, entry and contract selection are untouched.
- `bars_generation` stays the value captured before the scan's first bar read.

`data/confidence_cache.py`: `BARS_BASIS_VERSION = "b5"` (comment extended; every user of
the token follows automatically, including `stock_scan._backtest_key`);
`_TTL_SECONDS = 8 days`. Reason for 8: with a weekly schedule the same symbol is
rewritten 7 days later, give or take the ingestion wait (≤3 h) and run length (≈2 h).

`services/historical_store.py::_run_prefetch` (it pre-warms the same keys): load
`min(fetch_start, widest_window_start(fetch_end))`; compute `options` variants from the
full list and `stock` variants from the slice `date >= fetch_start` (their input does not
change). A prefetch with `years=1` therefore cannot store a short-history Options value.

## 2. Nightly job (backend)

Files, following the tuning schedule pattern:

- `services/confidence_schedule_store.py`: YAML `config/confidence_schedule.yaml`
  (gitignored), env override `BAMENDJOU_CONFIDENCE_SCHEDULE_PATH`, defaults
  `enabled: false, time: "05:30", days_of_week: [0..6]` (0 = Monday).
- `services/confidence_job.py`: the run.
  - One at a time: a module state dict (`idle|waiting|running|completed|skipped|failed`,
    total, done, failed, no_data, current_symbol, started_at, elapsed_secs);
    `start_if_idle() -> bool` creates the asyncio task.
  - Waits while `ingestion_job.get_ingestion_state()["status"] == "running"`, polling every
    60 s, at most 3 h; then state `skipped`, one WARNING, nothing computed.
  - Universe `await nightly_universe()`.
  - Pairs per horizon: the built-in defaults (YAML `confidence_backtest.<h>` target/stop,
    equal to the frontend's `DEFAULT_ATR_MULT_BY_HORIZON`), plus every complete
    `confidence_atr_mult_target/_stop` pair in a saved **options** scan-schedule entry's
    `resolved_request` for that horizon. A pair set only in the browser is not
    precomputed; the scan computes it on demand and caches it.
  - For each symbol: `gen = confidence_cache.generation()`; read stored bars only
    (`historical_store._read_bars` under `history_lock`, from `widest_window_start`;
    no provider request, so no Tiingo budget is used); no bars → `no_data`.
  - For each direction × horizon × pair: `await asyncio.to_thread(compute_confidence, bars,
    direction=, horizon=, atr_mult_target=, atr_mult_stop=)` sequentially (one thread, so
    the event loop and scans keep running); **always recompute** (overwrite), then
    `set_cached` under `cache_key(symbol, direction, horizon, t, s, scoring_mode="options")`
    with `bars_generation=gen`. When the pair equals the YAML default, also store the same
    value under the no-override key (`None, None`).
  - Cached value shape is exactly the scan's: `{"confidence", "sample_size"}`.
  - One symbol raising is logged and counted; the run continues. Final INFO line:
    done / failed / no_data / duration.
- `services/confidence_scheduler.py`: `configure(enabled, time, days_of_week)`,
  `next_run_time()`, `start()`, `shutdown()` using `get_or_rebuild_scheduler`.
- `routers/ingestion.py` (prefix `/api/data`):
  - `GET /confidence/schedule` → `{enabled, time, days_of_week, next_run, timezone,
    next_run_et, time_et}`. `next_run_et` = `next_run` converted with
    `astimezone(MARKET_TZ)`. `time_et` = the ET wall time of the next occurrence of `time`
    in the operator zone (computed even when disabled). Zones from IANA only.
  - `POST /confidence/schedule` body `{enabled, time, days_of_week}`; validate HH:MM and a
    non-empty list of 0..6 (422); same response shape.
  - `POST /confidence/run` → starts now, 409 if one is already waiting/running.
  - `GET /confidence/status` → the state dict.
- `main.py`: configure+start at startup, shutdown on exit.
- `routers/risk_settings.py::put_scheduling`: becomes `async def` and re-applies the
  confidence schedule after saving, because `get_or_rebuild_scheduler` returns a new,
  **empty** scheduler when the operator zone changes.

## 3. Settings section (frontend)

`lib/api.ts`: get/save schedule and run-now calls. In Settings → Data, a section
"Options confidence" built on `ScheduleSection` (`showDaysOfWeek`, default `05:30`,
`onTrigger` = run now). `ScheduleSection` gains an optional ET line shown under the time
field (`time_et`, labelled "New York time (ET)") and under "Next scheduled run"
(`next_run_et` formatted with `timeZone: 'America/New_York'`, `timeZoneName: 'short'`);
for this section the operator-time next run is formatted with the response's `timezone`.
Other sections look and behave as before. The day-picker default is all seven days here.

## 4. Badge (frontend)

- `lib/confidenceText.ts`: `confidenceTier(confidence, thresholds = {cautionBelow: 50,
  rejectBelow: 35})`: `>= cautionBelow` high (green), `>= rejectBelow` moderate (amber),
  else low (red). `step-4-prebreakout` keeps calling it without thresholds (unchanged).
- A hook (`lib/useConfidenceThresholds.ts`) returns the Step 3 override
  (`confidence_caution_below` / `confidence_reject_below`, finite number) when present,
  else the Settings values — read from the same stores the scan request resolvers read.
  It follows later changes live.
- `ConfidenceBadge` uses the hook. No value: `–` in the dim tone, tooltip "Not enough past
  setups (fewer than 20). The card is still capped at CAUTION." (this text replaces the
  passed `title` when there is no value). Tier tooltips stop quoting fixed numbers they no
  longer follow.
- Step 4 CONF column: set its width so a value never runs into STOP.

## Known effects (not defects)

- The `b5` bump makes every cached confidence, stock backtest and tuning signal cache entry
  recompute. `config/horizon_verdicts.yaml` has `cells: []`, so no adopted verdict changes.
- Until the nightly job is switched on and has run once, the first scan computes missing
  symbols itself and is slower (about 2–3 s of CPU per symbol that reaches this step).

## Tickets

1. **T1** history window, `b5`, TTL, scan and prefetch input (section 1). Tests: window
   covers `max_bars`; scan passes the long list to `compute_confidence` and the short one to
   `score_stock`; fallback is not cached; prefetch `years=1`.
2. **T2** job, schedule store, scheduler, endpoints, startup, timezone re-apply
   (section 2). Blocked by T1. Tests: keys match what a scan with the default pair looks up
   (a scan after a run does not call `compute_confidence`); saved-schedule pairs;
   ingestion wait and skip; one failing symbol; 409; DST: `time_et`/`next_run_et` for
   Berlin 05:30 is 23:30 ET normally and 00:30 ET in the weeks when only the US is on
   summer time; timezone change keeps the job scheduled.
3. **T3** Settings section (section 3). Blocked by T2. Jest tests.
4. **T4** badge, hook, column (section 4). Jest tests: changed thresholds change the tone;
   Step 3 override wins; null shows `–`.

Verify per ticket: Python 3.11 `pytest`, `npm run typecheck`, `npm run test`.
