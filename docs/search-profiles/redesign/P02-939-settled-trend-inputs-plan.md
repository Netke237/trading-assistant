# P02 · #939 Isolate settled trend inputs from forming candles

[gemini · board-worker] Slice plan for #875 / #939 (P02.2). Branch `board/trend-validation-p02-939-cc0afced`, base `integration/trend-validation-875` at `013091bc2` (#1123 and #1127 merged, #938 closed). Claim `TREND-VALIDATION-P02`. PR into `integration/trend-validation-875`. **Door: two-way.** This slice adds a pure, zero-I/O as-of candle and benchmark adapter (`backend/app/scoring/trend_assessment.py`), moves the pure stale-adjustment rule into `backend/app/services/history_basis.py` (re-exported unchanged from `historical_store.py`), adds strictly read-only as-of adapter functions to `backend/app/services/historical_store.py`, and adds additive settled-only cache/confidence guards to `backend/app/services/confidence_history.py` and `backend/app/data/confidence_cache.py`. It does not touch money, broker orders, database schema, deleting data, outbound messages, or safety rules. The door becomes **one-way** if the build changes `ohlcv_daily` writes/deletions/migrations, changes `BARS_BASIS_VERSION` (`"b5"`), changes Classic scan scoring outputs, or edits any order/risk/notification/phone path.

**Status: built (#1130–#1132); `/pocock-code-review` fixed once (`4a953ceac`); code audit round 1 (3 findings F1–F3, fixed in `fd79d1a5e`) → round 2 CLEAN (0 gate findings, `83f7ad01`); 6/6 sabotage checks red.**

## Authority

- **#939 / plan.md 02.2:**
  - In new `backend/app/scoring/trend_assessment.py` and `backend/app/services/historical_store.py`, introduce the as-of candle and benchmark adapter.
  - Validate coverage and freshness per source, late publication, gaps, non-finite prices, split adjustments, incomplete warm-up and no look-ahead.
  - Ensure forming observations cannot contaminate settled caches or confidence history.
- **Q8 / ADR 0005:** separate primary, pullback and trigger timeframes for all six holding presets (`Intraday`, `Swing`, `Position`, `Quarterly`, `SemiAnnual`, `Annual`), including shared bars and dual primary frames (`SemiAnnual`: weekly + monthly; `Annual`: monthly + weekly).
- **Q10:** only information available at assessment time (`as_of`); later confirmation or publication never backdates into an earlier assessment.
- **Q12:** benchmark against broad market (`SPY` default), sector (`app.data.sector_map.sector_for_symbol`), and own earlier history; distinguish relative weakness from unavailable references.
- **Q76:** `Current`, `Delayed`, `Stale`, and `Unavailable` freshness per source, with actual timestamps and session basis.
- **rules.md:** finalized sessions supply confirmation; a forming bar has its own timestamp and provisional status, isolated from settled series; calendar rules cover early close (13:00 ET), NYSE holidays, DST (`America/New_York`), and weekly/monthly boundaries; missing data never becomes neutral.
- **Out of scope (belongs to P02.3 / #940 or later):** integrating the four trend methods into `stock_scorer.py`, changing `routers/scan.py` or `routers/stock_scan.py` scoring/request/response shapes, any UI/frontend change, any DB migration, changing `confidence_cache.BARS_BASIS_VERSION`.

## Today (base `013091bc2`)

- **`backend/app/services/historical_store.py`**:
  - `_store_bars` enforces the settle rule on write (`is_settled(d, now)` = `now >= 16:00 ET on d + 2h`, 18:00 ET).
  - `_read_bars` returns stored OHLCV dicts scaled by `adj_factor` with NO `fetched_at`, NO `source`, NO `adj_factor`/`split_factor`/`div_cash`, NO `as_of` cutoff, and NO exclusion of legacy provisional rows (`_is_provisional(d, fetched_at)`).
  - `stale_reasons(rows, verified_seam=None)` implements the four pure stale-basis rules (`jump`, `pre_action_fetch`, `batch_step`, `mixed_basis`) directly inside `historical_store.py` (which pulls SQLAlchemy/DB/confidence imports).
  - `get_bars` may fetch from providers and write to DB; there is no read-only as-of adapter.
- **`backend/app/services/history_gap_detector.py`**: canonical pure-Python NYSE holiday calendar (`is_nyse_trading_day`, `get_nyse_trading_days`, `detect_history_gaps`, `SPECIAL_CLOSURES`, `get_nyse_holidays_for_year`).
- **`backend/app/services/market_session.py`**: has weekday-only `todays_bar_is_unclosed`, `week_is_unclosed`, `last_session_close`, `last_week_close`, `completed_session_bars`, with NO holiday calendar, NO early-close table, and NO monthly close. Not modified in this slice (its import graph pulls `strategy_watch_scheduler` and routers/services).
- **`backend/app/services/confidence_history.py`**: `has_complete_history(horizon, bars)` checks only `len(bars) >= _max_bars(horizon)` (tested with `[{}] * MAX_BARS[horizon]` in `test_confidence_history.py`).
- **`backend/app/data/confidence_cache.py`**: `set_cached(key, value, *, bars_generation=None)` writes to memory and SQLite (`BARS_BASIS_VERSION = "b5"`). No guard refuses an unsettled/forming bar input if a caller passes one.
- **`backend/app/data/sector_map.py`**: `sector_for_symbol(symbol) -> (canonical_sector_name, sector_etf)`.
- **`backend/app/data/market.py`**: `normalize_interval`, `is_intraday_interval`, `completed_bars_for_interval`, `_INTERVAL_COMPLETION_SECONDS`.
- **`backend/app/scoring/trend_assessment.py`**: does not exist yet.

## Design

### 1. Canonical pure stale-basis check (`backend/app/services/history_basis.py`)

Move `StaleReport`, `_JUMP_THRESHOLD`, `_FACTOR_STEP_TOL`, `_f`, `_as_utc`, `_fetch_date`, and `stale_reasons(rows, verified_seam=None)` verbatim from `historical_store.py` into `history_basis.py` (which only depends on stdlib and `scheduling_tz.MARKET_TZ`). Re-export all seven symbols in `historical_store.py` so every existing importer (including `history_backfill.py` and tests patching `hs.stale_reasons`) continues unchanged. Zero behavioral change to `find_stale_adjustment` or `refresh_adjustments`.

### 2. Pure as-of calendar, validation, resampling & adapter (`backend/app/scoring/trend_assessment.py`)

Zero I/O, zero DB, zero network, zero router imports. All output types are `@dataclass(frozen=True)` using tuples (never mutable lists).

#### 2a. Timeframe map & trial warm-up defaults (Q8 / ADR 0005)
- `TIMEFRAME_SPECS: dict[str, TimeframeSpec]` covering all six presets:
  - `Intraday`: primary `("1h",)`, pullback `"15min"`, trigger `"5min"`
  - `Swing`: primary `("daily",)`, pullback `"4h"`, trigger `"1h"`
  - `Position`: primary `("weekly",)`, pullback `"daily"`, trigger `"4h"`
  - `Quarterly`: primary `("weekly",)`, pullback `"daily"`, trigger `"daily"`
  - `SemiAnnual`: primary `("weekly", "monthly")`, pullback `"daily"`, trigger `"daily"`
  - `Annual`: primary `("monthly", "weekly")`, pullback `"weekly"`, trigger `"daily"`
- `TRIAL_WARMUP_BARS: dict[str, int]` (explicitly documented as uncalibrated trial defaults): `{"5min": 60, "15min": 60, "1h": 60, "4h": 60, "daily": 200, "weekly": 52, "monthly": 24}`. Callers may pass `required_warmup_bars` explicitly.
- Helper `resolve_timeframe_spec(horizon_preset: str) -> TimeframeSpec` (raises `ValueError` for unknown preset — never silently falls back to `Swing`).

#### 2b. NYSE calendar, early close, DST, settle & period-end boundaries
Reuses `is_nyse_trading_day`, `get_nyse_trading_days`, `detect_history_gaps` from `history_gap_detector.py` and `MARKET_TZ` from `scheduling_tz.py`.
- `nyse_early_close_dates(year: int) -> frozenset[date]` for the three NYSE 13:00 ET half-days (only included when the date is a trading day per `is_nyse_trading_day`):
  1. `date(year, 7, 3)` when July 4 is a weekday (`Tue`–`Fri`; if July 4 is Saturday then July 3 is already a full holiday, so excluded; if July 4 is Sunday then July 5 is the observed holiday and July 2 is a full day).
  2. Friday after Thanksgiving (4th Thursday of November + 1 day).
  3. `date(year, 12, 24)` when Christmas Eve is a trading day (if Dec 25 is Saturday then Dec 24 is already a full holiday, so excluded).
- `session_close_et(d: date) -> datetime | None`: `None` if not a NYSE trading day; `13:00 ET` if in `nyse_early_close_dates(d.year)`; `16:00 ET` otherwise.
- `daily_settle_instant(d: date, settle_lag: timedelta = timedelta(hours=2)) -> datetime | None`: `None` if not a trading day; otherwise `datetime.combine(d, 16:00, tzinfo=MARKET_TZ) + settle_lag` (18:00 ET on both regular and half-days, matching `historical_store._SETTLE` exactly so daily DB settlement and adapter settlement agree).
- `is_daily_bar_settled(d: date, as_of: datetime, settle_lag: timedelta = timedelta(hours=2)) -> bool`: requires aware `as_of`; True iff `d` is a NYSE trading day and `as_of >= daily_settle_instant(d, settle_lag)`.
- `last_expected_settled_date(as_of: datetime, settle_lag: timedelta = timedelta(hours=2)) -> date`: walks back from `as_of.astimezone(MARKET_TZ).date()` until `is_daily_bar_settled(d, as_of, settle_lag)` is True.
- `first_trading_day_of_week(d: date) -> date` / `last_trading_day_of_week(d: date) -> date` (first/last NYSE trading day in `d`'s Mon–Fri week, e.g. Thursday when Friday is Good Friday).
- `first_trading_day_of_month(year: int, month: int) -> date` / `last_trading_day_of_month(year: int, month: int) -> date` (first/last NYSE trading day in `(year, month)`).
- `last_completed_period_end(timeframe: str, as_of: datetime, settle_lag: timedelta = timedelta(hours=2)) -> date`:
  - `"daily"`: `last_expected_settled_date(as_of, settle_lag)`.
  - `"weekly"`: latest `last_trading_day_of_week` whose `daily_settle_instant <= as_of`.
  - `"monthly"`: latest `last_trading_day_of_month` whose `daily_settle_instant <= as_of`.
- `_require_aware(dt: datetime, name: str) -> datetime`: raises `ValueError` for naive datetimes (`tzinfo is None or utcoffset() is None`) or non-`datetime` values (never guesses host timezone).

#### 2c. Per-bar validation, adjustment coherence & isolation (no look-ahead)
- **Raw bar schema** accepted by `validate_as_of_series(..., *, prices_are_raw: bool, ...)`: dict with `"time"`, `"open"`, `"high"`, `"low"`, `"close"`, `"volume"`, optional `"adj_factor"`, `"split_factor"`, `"div_cash"`, `"source"`, `"fetched_at"`, `"published_at"`.
  - **Time field contract (no ambiguous timezone shift, F6):**
    - For `"daily"`, `"weekly"`, and `"monthly"`: `"time"` MUST be a plain `datetime.date` (`isinstance(t, date) and not isinstance(t, datetime)`) or a strict 10-character ISO calendar date string `"YYYY-MM-DD"`. `datetime` objects and timestamp strings carrying a time or timezone offset are rejected (`invalid_bar_count += 1`, `"invalid_timestamp"`).
    - For intraday (`"5min"`, `"15min"`, `"1h"`, `"4h"`): `"time"` MUST be a unix int second (not `bool`) or a timezone-aware `datetime` (naive `datetime` or string with no offset is rejected as `"invalid_timestamp"`).
- **Checks applied per bar:**
  1. **Type/date validity:** invalid date/timestamp → `invalid_bar_count += 1`, reason `"invalid_timestamp"`, excluded. `bool` is rejected everywhere (`int`/`float` subclass trap).
  2. **Non-finite / invalid OHLC & volume (F4):** `open`, `high`, `low`, `close` must be finite real numbers `> 0`; `high >= max(open, close, low)` and `low <= min(open, close, high)`; `volume` must be finite real `>= 0`. If `adj_factor` or `split_factor` is present and not `None`, it must be finite and `> 0`. If `div_cash` is present and not `None`, it must be finite and `>= 0`.
     - When `prices_are_raw=True` and `adj_factor` is not `None`: scale output `open/high/low/close` by `adj_factor` (`round(x * adj_factor, 6)`, matching `historical_store._read_bars` exactly), and pass the unscaled `raw_close` into `stale_reasons`.
     - When `prices_are_raw=False`: do NOT scale OHLC; if `adj_factor` is present and not `None`, pass `close / adj_factor` as `raw_close` into `stale_reasons` (preventing double adjustment by `adj_factor^2`).
  3. **Non-trading day (daily only):** daily bar on a weekend/holiday/special closure → rejected (`invalid_bar_count += 1`, reason `"non_trading_day"`). Weekly/monthly bars normalize any calendar date inside their week/month to that period's `period_end` (`last_trading_day_of_week` / `last_trading_day_of_month`).
  4. **Duplicate timestamps/dates & chronological sorting (F6):**
     - First detect duplicates across the **entire** input using the canonical key (`bar_date` for daily, `period_end` for weekly/monthly, unix int second for intraday). **Every** duplicate occurrence for that key is rejected (never silently pick first or last!) with reason `"duplicate_bar"` and `invalid_bar_count += 1`.
     - Sort all remaining parsed candidates **ascending by canonical key** before running settlement/as-of checks, `stale_reasons`, freshness, output `bars`, and `aggregate_settled_bars`.
  5. **Strict as-of / no look-ahead / late publication / provisional isolation:**
     - **Daily bar (`bar_date`):**
       - If `bar_date > as_of_et_date` → `excluded_future += 1`, reason `"future_bar"`, excluded completely (NOT even in `forming_observation`).
       - Else if `published_at` is present and `_require_aware(published_at) > as_of` → `excluded_late_publication += 1`, reason `"late_publication"`, excluded completely.
       - Else if `not allow_post_as_of_fetch` and `fetched_at` is present and `_as_utc(fetched_at) > as_of` → `excluded_late_publication += 1`, reason `"fetched_after_as_of"`, excluded completely (strict point-in-time default).
       - If `allow_post_as_of_fetch` and `fetched_at` is present and `_as_utc(fetched_at) > as_of`: mark `is_point_in_time=False` and add reason `"fetched_after_as_of"` (and continue to provisional + settle checks below).
       - If `fetched_at` is present and `_as_utc(fetched_at) < daily_settle_instant(bar_date, settle_lag)` → `excluded_provisional += 1`, reason `"provisional_row"`, excluded from settled `bars` (placed in `forming_observation` only if `bar_date == as_of_et_date` and no newer forming bar exists; older unhealed provisional rows are strictly dropped from settled `bars`).
       - Else if `not is_daily_bar_settled(bar_date, as_of, settle_lag)` → `excluded_forming += 1`, reason `"forming_bar"`, excluded from settled `bars`, placed in `forming_observation` with `is_forming=True` (never in `bars`!).
     - **Weekly / monthly bar (canonical `period_first`, `period_end`, F2):**
       - If `period_first > as_of_et_date` → `excluded_future += 1`, reason `"future_bar"`, excluded completely.
       - Else if `published_at` is present and `_require_aware(published_at) > as_of` → `excluded_late_publication += 1`, reason `"late_publication"`, excluded completely.
       - Else if `not allow_post_as_of_fetch` and `fetched_at` is present and `_as_utc(fetched_at) > as_of` → `excluded_late_publication += 1`, reason `"fetched_after_as_of"`, excluded completely.
       - If `allow_post_as_of_fetch` and `fetched_at` is present and `_as_utc(fetched_at) > as_of`: mark `is_point_in_time=False` and add reason `"fetched_after_as_of"` (and continue below).
       - If `fetched_at` is present and `_as_utc(fetched_at) < daily_settle_instant(period_end, settle_lag)` → `excluded_provisional += 1`, reason `"provisional_row"`, excluded from settled `bars` (placed in `forming_observation` only if `period_end > last_completed_period_end(timeframe, as_of, settle_lag)`).
       - Else if `period_end > last_completed_period_end(timeframe, as_of, settle_lag)` → `excluded_forming += 1`, reason `"forming_bar"`, excluded from settled `bars`, placed in `forming_observation` with `is_forming=True` (never in `bars`!).
     - **Intraday bar (`5min`, `15min`, `1h`, `4h`, F3):**
       - Uses span table matching `market.py._INTERVAL_COMPLETION_SECONDS` (`5min`: 300, `15min`: 900, `1h`: 3600, `4h`: 18000) + `feed_lag_seconds` (default `0`, caller passes `intraday_feed_lag_seconds()` for Tradier sandbox).
       - `bar_end = start_ts + timedelta(seconds=span + feed_lag_seconds)`.
       - If `start_ts > as_of` → `excluded_future += 1`, `"future_bar"`, excluded completely.
       - Else if `published_at` is present and `_require_aware(published_at) > as_of` → `excluded_late_publication += 1`, `"late_publication"`, excluded completely.
       - Else if `not allow_post_as_of_fetch` and `fetched_at` is present and `_as_utc(fetched_at) > as_of` → `excluded_late_publication += 1`, `"fetched_after_as_of"`, excluded completely.
       - If `allow_post_as_of_fetch` and `fetched_at` is present and `_as_utc(fetched_at) > as_of`: mark `is_point_in_time=False` and add reason `"fetched_after_as_of"` (and continue below).
       - If `fetched_at` is present and `_as_utc(fetched_at) < bar_end` → `excluded_provisional += 1`, `"provisional_row"`, excluded from settled `bars` (isolated in `forming_observation` only if `as_of < bar_end`).
       - Else if `as_of < bar_end` → `excluded_forming += 1`, `"forming_bar"`, isolated in `forming_observation` with `is_forming=True`, never in `bars`.
       - Else: settled candidate.
  6. **Provenance completeness check (F5):**
     - `SourceDiagnostic` tracks `missing_provenance: bool` (True if any surviving settled bar lacks `fetched_at` or `source`). Also `is_point_in_time: bool` (True iff no bar had `fetched_at > as_of`).
  7. **Split / adjustment / mixed-basis check:** runs `history_basis.stale_reasons(raw_tuples, verified_seam=verified_seam)` **only over the date-ordered surviving settled candidate rows** (so a future split/fetch outside `as_of` cannot leak backward!).
     - If `stale_report` is non-None: record `adjustment_issues = tuple(stale_report.reasons)` and append `"adjustment_issue"` to `reasons`.
     - **Fail closed on compromised basis:** when `adjustment_issues` is non-empty, set `basis_coherent = False` and `cache_safe = False`. When `require_coherent_basis=True` (default), set `freshness = "Unavailable"` and `bars = ()`. Diagnostic callers passing `require_coherent_basis=False` can still inspect `bars` with `adjustment_issues` populated and `cache_safe=False`.
  8. **Gap detection (daily only):** calls `detect_history_gaps(symbol, [b.bar_date for b in settled], start=gap_start, end=gap_end)` where `gap_start = requested_start if requested_start is not None else settled[0].bar_date` and `gap_end = min(requested_end, expected_latest) if requested_end is not None else expected_latest`. Records `gap_dates: tuple[date, ...]` and appends `"history_gap"` if non-empty. Missing trading days are never filled or interpolated.
  9. **Warm-up check:** `warmup_complete = len(settled) >= required_warmup_bars`. If False, appends `"incomplete_warmup"`.
  10. **Per-source freshness (Q76, F7):**
     - `Unavailable`: `len(settled) == 0` OR (`adjustment_issues` non-empty and `require_coherent_basis=True`).
     - `Current`: `latest_settled_date == expected_latest` (for intraday: latest settled bar end is within 1 bar span + `feed_lag` of the most recent completed interval at `as_of`).
     - `Delayed`: behind `expected_latest` by `<= max_delay_sessions` NYSE trading days (default `1` session; intraday default `1` extra bar span).
     - `Stale`: behind `expected_latest` by `> max_delay_sessions` NYSE trading days.
     - Always records `session_basis` stating **both** the exchange close and the actual settle instant:
       - regular daily/weekly/monthly: `f"NYSE/close-16:00ET/16:00ET+{lag_h:g}h-settle"` (default `"NYSE/close-16:00ET/16:00ET+2h-settle"` = 18:00 ET)
       - early-close daily/weekly/monthly: `f"NYSE/early-close-13:00ET/16:00ET+{lag_h:g}h-settle"` (default `"NYSE/early-close-13:00ET/16:00ET+2h-settle"` = 18:00 ET, matching `historical_store._SETTLE`)
       - intraday: `f"intraday:{timeframe}"` (with `+lag{feed_lag_seconds}s` when non-zero).
  11. **Weekly / monthly resampling (`aggregate_settled_bars`, F1):**
      - Takes settled daily `AsOfSeries` (already validated, sorted ascending, and adjusted!) and `target_timeframe` in `("weekly", "monthly")`.
      - Groups bars by ISO calendar week `(iso_year, iso_week)` for `"weekly"` or `(year, month)` for `"monthly"`.
      - For each group, compute `expected_days = get_nyse_trading_days(period_first_td, period_last_td)` and `group_dates = [b.bar_date for b in group]`.
      - A group is **settled** iff `period_last_td <= last_completed_period_end(target_timeframe, as_of, settle_lag)` **AND** `group_dates == expected_days` (no missing opening, internal, or closing trading day!).
      - If a group is the **trailing** group and is incomplete because either `period_last_td > last_completed_period_end(...)` OR `period_last_td not in group_dates` (delayed final session bar): aggregate it into `forming_observation` with `is_forming=True` and **never** put it in settled `bars`!
      - Any other incomplete group (leading mid-period start, or internal trading-day gap inside a completed period) is **excluded** from settled `bars` (never emitted as a partial settled candle!), increments `excluded_incomplete_periods`, and adds `"incomplete_period"` to `reasons`.
      - Complete settled OHLCV aggregation: `open` = first bar open, `high` = max high, `low` = min low, `close` = last bar close, `volume` = sum volume, `bar_date` = `period_last_td`, `source` = common source or `"mixed"`.
      - Re-checks `warmup_complete`, `freshness`, `coverage_bars`, and `cache_safe` on the aggregated series. Propagates parent `adjustment_issues`, `is_point_in_time`, `missing_provenance`, and `excluded_*` counters!
  12. **Benchmark & bundle builders:**
      - `build_benchmark_set(market_series, sector_series, self_series, sector_name, sector_etf) -> BenchmarkSet`: distinguishes relative weakness (valid settled series) from unavailable reference (`freshness == "Unavailable"`).
      - `build_trend_input_bundle(...) -> TrendInputBundle`: sets `cache_safe = all(s.cache_safe for s in all_series if s is not None)`.
  13. **Cache-safety & confidence-history guards (F4, F5, F8):**
      - `bars_are_cache_safe(bars, *, as_of, prices_are_raw: bool, timeframe="daily", settle_lag=timedelta(hours=2), feed_lag_seconds=0, require_provenance: bool = True, verified_seam: dict | None = None) -> tuple[bool, tuple[str, ...]]`:
        - Always strict point-in-time (`allow_post_as_of_fetch=False` hard-coded — no bypass parameter!).
        - Returns `(True, ())` iff the input is non-empty AND contains zero forming, provisional, future, late-published (`published_at > as_of` or `fetched_at > as_of`), non-trading-day, duplicate, invalid/non-finite, incoherent-adjustment bars, AND `is_point_in_time` is `True`, AND (when `require_provenance=True`) zero bars are missing `fetched_at` or `source` (`"missing_provenance"`).
      - `filter_settled_for_confidence(bars, *, as_of, prices_are_raw: bool, timeframe="daily", settle_lag=timedelta(hours=2), feed_lag_seconds=0, require_provenance: bool = True, verified_seam: dict | None = None) -> list[dict]`:
        - Always strict point-in-time (`allow_post_as_of_fetch=False`).
        - Returns a new list of original bar dicts **sorted ascending by canonical key** (`bar_date` / `period_end` / unix second, matching `validate_as_of_series`), containing ONLY settled, valid, non-provisional, non-future, non-late bars (never mutates input dicts). Returns `[]` if `adjustment_issues` is non-empty OR (when `require_provenance=True`) `missing_provenance` is `True`, so compromised or provenance-free series never feed confidence history.

### 3. Read-only as-of adapter (`backend/app/services/historical_store.py`)

Strictly additive — zero change to `get_bars`, `_read_bars`, `_store_bars`, `refresh_adjustments`, `_run_prefetch`:
- `read_as_of_raw_rows(symbol, start, end, *, as_of, db=None) -> tuple[list[dict], dict | None]`:
  - Read-only `SELECT` from `ohlcv_daily` where `symbol == symbol AND date >= start AND date <= min(end, as_of_et_date)` ordered by `date`, plus `OhlcvHistoryStateModel.verified_seam()`.
  - Returns raw (unscaled!) prices plus `adj_factor`, `split_factor`, `div_cash`, `source`, `fetched_at` (normalized UTC aware), and `verified_seam`.
  - **Never calls any provider, never writes, never commits.**
- `get_as_of_series(symbol, start, end, *, as_of, timeframe="daily", role="primary", required_warmup_bars=None, settle_lag=_SETTLE, allow_post_as_of_fetch=False, require_coherent_basis=True, db=None) -> AsOfSeries`:
  - For `"daily"`: loads raw rows via `read_as_of_raw_rows`, validates with `trend_assessment.validate_as_of_series(..., prices_are_raw=True, verified_seam=seam, ...)`.
  - For `"weekly"` / `"monthly"`: widens the internal read `start` back to `first_trading_day_of_week(start)` / `first_trading_day_of_month(start.year, start.month)` (never widens `end` past caller's `end`), loads the settled daily series, and runs `aggregate_settled_bars`. Any period missing a trading day or cut off by `end` is excluded or routed to `forming_observation`, never emitted as a partial settled candle.
  - For intraday (`"5min"`, `"15min"`, `"1h"`, `"4h"`): returns an `Unavailable` `AsOfSeries` with reason `"intraday_history_unavailable"` (DB stores daily bars only).
- `get_as_of_benchmarks(symbol, start, end, *, as_of, market_symbol="SPY", timeframe="daily", required_warmup_bars=None, allow_post_as_of_fetch=False, db=None) -> BenchmarkSet`:
  - Resolves sector via `app.data.sector_map.sector_for_symbol(symbol)`.
  - Loads `market_series` (`market_symbol`), `sector_series` (via `sector_etf`, or `Unavailable` with reason `"sector_benchmark_unknown"` if `sector_etf` is `None`), and `self_series` (`symbol`).
- `get_as_of_trend_inputs(symbol, horizon_preset, *, as_of, start=None, market_symbol="SPY", intraday_bars=None, intraday_prices_are_raw: bool | None = None, feed_lag_seconds: Mapping[str, int] | int = 0, allow_post_as_of_fetch=False, db=None) -> TrendInputBundle`:
  - Resolves timeframes with `resolve_timeframe_spec(horizon_preset)`.
  - Loads daily bars once (read-only) and derives primary/pullback/trigger series; if `intraday_bars` (mapping timeframe → list of bar dicts) is supplied, `intraday_prices_are_raw` MUST be an explicit `bool` (raises `ValueError` if `None`), and each intraday timeframe is validated through `validate_as_of_series(..., prices_are_raw=intraday_prices_are_raw, feed_lag_seconds=tf_lag, allow_post_as_of_fetch=allow_post_as_of_fetch)` without touching DB or caches.
  - **Per-timeframe feed lag (R3-F1):** if `feed_lag_seconds` is a `Mapping[str, int]`, `tf_lag = int(feed_lag_seconds.get(tf, 0))` (rejects negative values and `bool` with `ValueError`). If it is a scalar `int` (rejects negative values and `bool` with `ValueError`), it applies **only** to Tradier-served intraday intervals (`tf in _TRADIER_INTRADAY_INTERVALS`, i.e. `{"1min", "5min", "15min"}`) and `0` is passed for `1h`/`4h` — matching `market.py:908`, `chart_cache.py:97`, and `chart_alert_scheduler.py:57`.

### 4. Settled-cache & confidence-history guards (additive)

- **`backend/app/services/confidence_history.py`**:
  - Keep `has_complete_history(horizon, bars)` **100% unchanged** (preserves `test_confidence_history.py`).
  - Add `has_complete_settled_history(horizon, bars, *, as_of, prices_are_raw: bool, timeframe="daily", settle_lag=timedelta(hours=2), feed_lag_seconds=0, require_provenance: bool = True, verified_seam: dict | None = None) -> bool`: always strict point-in-time; returns True iff `bars_are_cache_safe(...)` is True AND `len(filter_settled_for_confidence(..., require_provenance=require_provenance, verified_seam=verified_seam)) >= _max_bars(horizon)`.
- **`backend/app/data/confidence_cache.py`**:
  - Keep `BARS_BASIS_VERSION = "b5"`, `cache_key`, `get_cached`, and existing `set_cached(key, value, *, bars_generation=None)` calls 100% backward-compatible.
  - Add optional keyword-only `is_settled_input: bool = True` to `set_cached`: if `False`, returns immediately without writing to `_store` or SQLite (logs debug).
  - Add `async def set_cached_if_settled(key, value, *, bars, as_of, prices_are_raw: bool, timeframe="daily", bars_generation=None, settle_lag=timedelta(hours=2), feed_lag_seconds=0, require_provenance: bool = True, verified_seam: dict | None = None) -> bool`: always strict point-in-time (no `allow_post_as_of_fetch` bypass); checks `bars_are_cache_safe(...)`; writes via `set_cached` and returns `True` only when safe, otherwise writes nothing and returns `False`. Callers must pass provenance-bearing rows (e.g. `read_as_of_raw_rows`) when `require_provenance=True`; stripped `_read_bars` / `get_bars` output is rejected with `"missing_provenance"`.

## Residual risks & explicit decisions

1. **Historical `fetched_at` overwrites on nightly rescale:** `ohlcv_daily` stores only the latest `fetched_at` per `(symbol, date)`, not a bitemporal history. Strict point-in-time default (`allow_post_as_of_fetch=False`) fails closed and excludes rows whose `fetched_at > as_of`. Callers explicitly inspecting a current-basis historical snapshot must pass `allow_post_as_of_fetch=True` (which marks `is_point_in_time=False` and records `"fetched_after_as_of"`).
2. **Half-day settlement instant:** `session_close_et` knows NYSE 13:00 ET early closes (July 3, Black Friday, Christmas Eve). `daily_settle_instant` keeps `16:00 ET + 2h = 18:00 ET` on half-days too, matching `historical_store._SETTLE` exactly (Tiingo EOD publication timing).
3. **Classic callers unchanged:** `scan.py`, `stock_scan.py`, `confidence_job.py`, `_run_prefetch`, `get_bars`, `_read_bars`, `_store_bars`, and `BARS_BASIS_VERSION = "b5"` are not modified in P02.2; P02.3 (`#940`) wires `trend_assessment.py` into scoring and scan paths with full parity checks.
4. **No intraday DB storage:** `ohlcv_daily` holds daily bars only; `get_as_of_trend_inputs` never silently substitutes daily bars for `5min`/`15min`/`1h`/`4h` roles — it reports `Unavailable` (`"intraday_history_unavailable"`) unless validated intraday bars are explicitly provided.

## Planned Tickets (for `/to-tickets` after clean plan audit)

1. **T1 — Shared stale-basis check + pure calendar & timeframe specs** (`history_basis.py`, re-exports in `historical_store.py`, new `trend_assessment.py` timeframe/calendar/settle/period-end functions + tests).
2. **T2 — Pure as-of validation, adjustment coherence, resampling & cache guards** (core `validate_as_of_series`, `aggregate_settled_bars`, `build_benchmark_set`, `build_trend_input_bundle`, `bars_are_cache_safe`, `filter_settled_for_confidence` + comprehensive edge-case tests).
3. **T3 — Read-only `historical_store` as-of adapter & settled confidence cache guards** (`read_as_of_raw_rows`, `get_as_of_series`, `get_as_of_benchmarks`, `get_as_of_trend_inputs`, `confidence_history.has_complete_settled_history`, `confidence_cache.set_cached(..., is_settled_input=...)` / `set_cached_if_settled` + SQLite isolation tests proving forming observations never contaminate settled caches or confidence history).

## Test Matrix (highlights)

- All 6 holding presets (`Intraday`, `Swing`, `Position`, `Quarterly`, `SemiAnnual`, `Annual`), shared bars, unknown preset error.
- Calendar: regular day 16:00/18:00 ET, early close (July 3 2024, Black Friday 2026, Dec 24 2026 = 13:00 close, 18:00 settle), holiday (July 4, Good Friday, Juneteenth, Jan 9 2025 Jimmy Carter), July 4 on Saturday (July 3 is full holiday, NOT early close), Dec 25 on Saturday (Dec 24 is full holiday, NOT early close), DST spring-forward (2026-03-08) and fall-back (2026-11-01), weekly boundary across Good Friday (Thursday close), monthly boundary across month-end weekend/holiday.
- Naive `as_of` raises `ValueError`.
- No look-ahead: future bar excluded entirely, late `published_at > as_of` excluded, `fetched_at > as_of` excluded by default (and flagged when `allow_post_as_of_fetch=True`), unhealed provisional row excluded, forming bar isolated in `forming_observation` and absent from `bars`.
- Data hygiene: `NaN`, `Inf`, `-Inf`, `None`, `bool`, `0`, negative price, `high < low`, `high < close`, negative volume, duplicate dates (both dropped), non-trading day rejected, non-finite/non-positive `adj_factor`/`split_factor`.
- Split/adjustment: `jump`, `pre_action_fetch`, `batch_step`, `mixed_basis` caught identically to `historical_store.stale_reasons`; future split outside `as_of` does not leak backward; coherent verified seam passes.
- Gaps: weekend/holiday NOT flagged; missing NYSE trading day flagged in `gap_dates` without interpolation.
- Warm-up: short history sets `warmup_complete=False` and `"incomplete_warmup"`.
- Freshness Q76: `Current`, `Delayed`, `Stale`, `Unavailable` with exact timestamps and `session_basis`.
- Benchmarks Q12: market (`SPY`), sector (resolved via `sector_map`), unknown sector (`Unavailable`, never neutral), self history.
- Weekly/monthly resampling: completed weeks/months settled; in-progress week/month isolated in `forming_observation`.
- `SourceDiagnostic` fields include: `excluded_incomplete_periods: int`, `is_point_in_time: bool`, `missing_provenance: bool`, `basis_coherent: bool`.
- Cache/confidence contamination: `bars_are_cache_safe` rejects forming/provisional/future/late/invalid/incoherent/missing-provenance/post-`as_of`-fetch; `filter_settled_for_confidence` strips them, rejects missing provenance when `require_provenance=True`, and returns surviving dicts sorted ascending by canonical key; `set_cached(..., is_settled_input=False)` and `set_cached_if_settled` leave both memory and SQLite untouched; `has_complete_settled_history` returns `False` when forming bars push length over `max_bars` while settled count is short (or when any forming bar or missing provenance is present).
- `get_as_of_trend_inputs` intraday contract: raises `ValueError` when `intraday_bars` is provided without explicit `intraday_prices_are_raw: bool`; mixed `{"1h", "15min", "5min"}` sandbox bundle with scalar `feed_lag_seconds=900` applies `+900s` to `5min`/`15min` and `0` to `1h` (and `4h`); `Mapping[str, int]` overrides per timeframe; negative or `bool` lag raises `ValueError`.
- Weekly/monthly edge cases: delayed Friday bar keeps Mon–Thu in `forming_observation`; mid-period `start` in `get_as_of_series` widens to period start; internal Tuesday gap drops the incomplete week (`"incomplete_period"`) rather than emitting a 4-day settled bar; forming weekly bar stamped Monday/Friday is refused by `validate_as_of_series` and `set_cached_if_settled`.
- Intraday edge cases: partial bar with `fetched_at < bar_end` is excluded as `"provisional_row"`; `allow_post_as_of_fetch=True` marks `is_point_in_time=False`.
- `prices_are_raw=False` with `adj_factor` does not double-scale; newest-first input is sorted ascending before duplicate/stale/resampling/freshness checks; `datetime` passed for daily `"time"` is rejected as `"invalid_timestamp"`.
- Read-only guarantee: `read_as_of_raw_rows` / `get_as_of_series` / `get_as_of_benchmarks` / `get_as_of_trend_inputs` never call provider fetchers and never write to `ohlcv_daily`.

## Plan Audit Record (cap: 3 rounds per stage)

All three rounds ran in fresh, independent, read-only `research` subagents on Gemini Helium (High) applying `docs/agents/audit/bmad-review-adversarial-general.md` against the repo's gate (`audit_rule`).

- **Round 1** (`6d9e62ee8`, subagent `f7f301f7-bd6f-419a-a9ec-16ffa903c4f2`): **8 gate findings** (F1–F8: weekly/monthly partial bar gating, weekly/monthly settle branch, intraday provisional & `allow_post_as_of_fetch`, explicit `prices_are_raw`, `require_provenance` for cache-safety, chronological sort & strict daily `date` contract, early-close `session_basis` wording, removing `allow_post_as_of_fetch` from cache-safety helpers). All 8 fixed in `14c13d616`.
- **Round 2** (`6d9e62ee8..14c13d616`, subagent `bffa080d-cc75-4d07-92ff-59ed668fcc12`): **3 gate findings** (R2-F1 `get_as_of_trend_inputs` missing `intraday_prices_are_raw` and `feed_lag_seconds`, R2-F2 `filter_settled_for_confidence` missing `require_provenance`, R2-F3 `filter_settled_for_confidence` ascending canonical sort). All 3 fixed in `1b1c1c80a`.
- **Round 3** (`14c13d616..1b1c1c80a`, subagent `e730cc7e-8798-4504-b44f-c28a1619beb0`): **1 gate finding** (R2-F2, R2-F3, and `intraday_prices_are_raw` verified clean):
  - **R3-F1** (`get_as_of_trend_inputs`, lines 163–165): scalar `feed_lag_seconds: int = 0` is forwarded to every entry in the multi-timeframe `intraday_bars` mapping (`Intraday` mixes `1h`, `15min`, `5min`), while Tradier sandbox lag (`900s`) applies only to `_TRADIER_INTRADAY_INTERVALS = {"1min", "5min", "15min"}` (`market.py:475, 908`, `chart_cache.py:97`, `chart_alert_scheduler.py:57`). Passing `0` lets partial sandbox `5min`/`15min` bars pass as settled; passing `900` drops completed `1h`/`4h` bars while still marking `1h` `"Current"`.
  - **R3-F1 fix applied (follow-up plan audit stage authorized by Kenneth, 2026-12-25):** changed `feed_lag_seconds` on `get_as_of_trend_inputs` to `Mapping[str, int] | int = 0`, gating a scalar lag strictly to `_TRADIER_INTRADAY_INTERVALS` (`{"1min", "5min", "15min"}`) with `0` for `1h`/`4h` (matching `market.py:908`), rejecting negative/`bool` lags, and adding a mixed `{"1h", "15min", "5min"}` sandbox test.
- **Follow-up Plan Audit Round 1** (`a686c0f95..cbf7c0c64`, subagent `c75d97b1-09b7-4f64-bf3d-f77270cff33c`, Gemini Helium (High)): **0 gate findings (CLEAN)**. Checked `_TRADIER_INTRADAY_INTERVALS` parity (`market.py:475, 908`, `chart_cache.py:97`, `chart_alert_scheduler.py:57`), circular imports, `TIMEFRAME_SPECS` keys, `validate_as_of_series` interaction, and negative/`bool` rejection.

## Build, Review & Code Audit Record

- **Tickets:** `#1130` (T1, `735967ef6`), `#1131` (T2, `20485f602`), `#1132` (T3, `a6a023c45`). Breakdown approved by fresh reviewer `eaebedcd-b2f4-4d4a-aa68-e23d2b60c576`.
- **Base merge:** `origin/integration/trend-validation-875` merged cleanly at `db73449b5` before review/audit (PR #1133 mobile-only, zero file overlap).
- **One `/pocock-code-review`:** parallel Standards (`e52a8311`, 0 blocking) and Spec (`e6299ca9`). Fixed the two real bugs once in `4a953ceac` (RED before GREEN): `_intraday_freshness` double-counted `feed_lag_seconds`, and non-`datetime` `fetched_at` raised instead of excluding that bar as `"invalid_timestamp"`.
- **Code Audit Round 1** (`origin/integration/trend-validation-875...4a953ceac`, subagent `c19d77fe-ee21-4ead-98c0-084c460e84c0`, Gemini Helium (High)): **3 gate findings** (F1 post-scaling underflow/overflow/`raw_close` inf, F2 `aggregate_settled_bars` back-evaluation `as_of < parent_diag.as_of`, F3 `get_as_of_trend_inputs` mid-week month-start feeding weekly resampling). All 3 fixed test-first in `fd79d1a5e` (276 passed).
- **Code Audit Round 2** (`4a953ceac..fd79d1a5e`, subagent `83f7ad01-52d9-4238-931c-e9f78641e144`, Gemini Helium (High)): **0 gate findings (CLEAN)**.
- **Sabotage check (all 6 RED, restored clean via `git checkout`):**
  1. `current_window = span` → `span + feed_lag_seconds` → `test_intraday_freshness_does_not_double_count_feed_lag` FAILED (`rc=1`)
  2. remove post-scaling finiteness/positivity guard (F1) → `test_post_scaling_underflow_overflow_and_raw_close_inf_rejected` FAILED (`rc=1`)
  3. remove `aggregate_settled_bars` back-eval guard (F2) → `test_aggregate_settled_bars_rejects_earlier_as_of_than_parent` FAILED (`rc=1`)
  4. drop `_TRADIER_INTRADAY_INTERVALS` scalar lag gating (R3-F1) → `test_historical_store_as_of.py -k feed_lag` FAILED (`rc=1`)
  5. drop `is_settled_input=False` guard in `set_cached` → `test_confidence_cache_set_cached_unsettled_writes_nothing` FAILED (`rc=1`)
  6. feed month-aligned start into weekly resampling (F3) → `test_trend_inputs_semiannual_midweek_month_start_has_zero_incomplete_periods` FAILED (`rc=1`)
