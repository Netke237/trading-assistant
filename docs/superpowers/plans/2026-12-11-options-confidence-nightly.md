# OPTIONS-CONFIDENCE-NIGHTLY — plan (#852)

Scope and acceptance are in issue #852. This plan says how.

**Decision (Kenneth, in chat, 2026-12-11, after plan round 1):** the job runs **every
night**. There is no "Active days" choice (this replaces that line of #852), because every
history write evicts the symbol's cached confidence (`bars_changed.notify_bars_changed` ->
`invalidate_symbol`), so a non-daily schedule would leave gaps whatever the TTL.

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

**Complete-history rule (one rule, used by all three writers: scan, job, prefetch):** an
Options confidence value is cached only when its input has at least that horizon's
`max_bars` rows. With fewer it is still computed and shown, but not cached, so it is
recomputed next time (cheap, few bars). `get_bars` never backfills before the first stored
row (it fetches from `start` only when the symbol has no rows), so a short stored history
must never be pinned for a week.

`routers/scan.py`:

- The scan's one bar prefetch requests the long window:
  `get_bars(sym, min(_bar_start, window_start(horizon, today)), today)`. A never-stored
  symbol is therefore fetched and stored with the long history. `bars_map[sym]` stays
  exactly what it is today: the rows with date >= `_bar_start` (441 days). The full list
  goes in a second map used only for confidence. A symbol whose sliced list is empty counts
  as a miss, as today.
- `_process_symbol`, cache miss: compute from the long list when present, else from
  `candles` (provider fallback path); cache per the rule above.
- `candles`, scores, indicators, entry and contract selection receive the same rows as today.
- `bars_generation` stays the value captured before that read.

`data/confidence_cache.py`: `BARS_BASIS_VERSION = "b5"` (comment extended; every user of
the token follows automatically, including `stock_scan._backtest_key`). TTL unchanged
(7 days; the job rewrites daily).

`services/historical_store.py::_run_prefetch` (it pre-warms the same keys): load
`min(fetch_start, widest_window_start(fetch_end))`; compute `options` variants from the
full list, cached per the rule above, and `stock` variants from the slice
`date >= fetch_start` (their input and caching do not change).

## 2. Nightly job (backend)

Files, following the tuning schedule pattern:

- `services/confidence_schedule_store.py`: YAML `config/confidence_schedule.yaml`
  (gitignored), env override `BAMENDJOU_CONFIDENCE_SCHEDULE_PATH`, defaults
  `enabled: false, time: "05:30"` (daily; the shape of `ingestion_schedule_store`).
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
  - For each symbol, in this order:
    1. bring stored bars up to date with `get_bars(symbol, widest_window_start(today), today)`
       inside `tiingo_budget.caller("nightly")`. Without this, with nightly ingestion off
       or incomplete, the next scan would fetch newer bars and evict everything the job
       wrote. When ingestion has already run this is a DB read with no provider request;
       otherwise it is a tail request (Alpaca first; any Tiingo use stops at the nightly
       share).
    2. `gen = confidence_cache.generation()` (after step 1, which may itself evict).
    3. read the rows to compute from with `historical_store._read_bars` under
       `history_lock`; none -> `no_data`.
  - For each direction × horizon × pair: `await asyncio.to_thread(compute_confidence, bars,
    direction=, horizon=, atr_mult_target=, atr_mult_stop=)` sequentially (one thread, so
    the event loop and scans keep running); **always recompute** (overwrite), then
    `set_cached` under `cache_key(symbol, direction, horizon, t, s, scoring_mode="options")`
    with `bars_generation=gen`, per the complete-history rule of section 1. When the pair
    equals the YAML default, also store the same value under the no-override key
    (`None, None`).
  - Cached value shape is exactly the scan's: `{"confidence", "sample_size"}`.
  - One symbol raising is logged and counted; the run continues. Final INFO line:
    done / failed / no_data / duration.
- `services/confidence_scheduler.py`: `configure(enabled, time)`, `next_run_time()`,
  `start()`, `shutdown()` using `get_or_rebuild_scheduler`. The trigger **must** be
  `CronTrigger(hour=, minute=, timezone=operator_zone())`: APScheduler 3.11 gives a
  `CronTrigger` built without `timezone=` the host's zone and ignores the scheduler's. Do
  not copy that from the existing schedulers.
- `routers/ingestion.py` (prefix `/api/data`):
  - `GET /confidence/schedule` → `{enabled, time, next_run, timezone,
    next_run_et, time_et}`. `next_run_et` = `next_run` converted with
    `astimezone(MARKET_TZ)`. `time_et` = the ET wall time of the next occurrence of `time`
    in the operator zone (computed even when disabled). Zones from IANA only.
  - `POST /confidence/schedule` body `{enabled, time}`; validate HH:MM (422); same
    response shape.
  - `POST /confidence/run` → starts now, 409 if one is already waiting/running.
  - `GET /confidence/status` → the state dict.
- `main.py`: configure+start at startup, shutdown on exit.
- `routers/risk_settings.py::put_scheduling`: becomes `async def` and re-applies the
  confidence schedule after saving, because `get_or_rebuild_scheduler` returns a new,
  **empty** scheduler when the operator zone changes.

## 3. Settings section (frontend)

`lib/api.ts`: get/save schedule and run-now calls. In Settings → Data, a section
"Options confidence" built on `ScheduleSection` (daily, no day picker, default `05:30`,
`onTrigger` = run now). `ScheduleSection` gains an optional ET line shown under the time
field (`time_et`, labelled "New York time (ET)") and under "Next scheduled run"
(`next_run_et` formatted with `timeZone: 'America/New_York'`, `timeZoneName: 'short'`);
for this section the operator-time next run is formatted with the response's `timezone`.
Other sections look and behave as before.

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

1. **T1** history window, `b5`, scan and prefetch input (section 1). Tests: window covers
   `max_bars`; the scan passes the long list to `compute_confidence` and the unchanged
   441-day list to `score_stock`; an input shorter than `max_bars` is not cached (including
   a DB holding only 441 days); prefetch `years=1`.
2. **T2** job, schedule store, scheduler, endpoints, startup, timezone re-apply
   (section 2). Blocked by T1. Tests: keys match what a scan with the default pair looks up
   (a scan after a run does not call `compute_confidence`); saved-schedule pairs;
   stored bars one session stale are refreshed first; ingestion wait and skip; one failing symbol; 409; DST: `time_et`/`next_run_et` for
   Berlin 05:30 is 23:30 ET normally and 00:30 ET in the weeks when only the US is on
   summer time; with an operator zone different from the host
   zone the job's `next_run_time` is that wall time in the operator zone; timezone change
   keeps the job scheduled.
3. **T3** Settings section (section 3). Blocked by T2. Jest tests.
4. **T4** badge, hook, column (section 4). Jest tests: changed thresholds change the tone;
   Step 3 override wins; null shows `–`.

Verify per ticket: Python 3.11 `pytest`, `npm run typecheck`, `npm run test`.
