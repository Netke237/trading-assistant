# Income Scanner T3 (#921) — Market-Safety Gate Plan (Round 3 Fixes Applied, NOT Re-Audited)

**Part of:** #915 (Income / Wheel scanner, stage 1: scan and display only)
**Ticket:** #921 (`INCOME-SCANNER-T3`)
**Branch:** `board/income-scanner-t3-0063bdc9`
**Door:** two-way (no orders, broker calls, deletions, schema changes, or messages)

> **Plan audit status:** 3-round cap reached without a clean round (round 1: 7 findings, fixed; round 2: 4 findings, fixed; round 3: 2 findings, fixed below using `is_nyse_trading_day`, NOT re-audited). Waiting on Kenneth before building.

## Scope

Implement Gate 1 (market safety) for `POST /api/income/scan`, plus the shared Ripster EMA cloud and weekly-bar helpers that Gate 3 will reuse.

All round-1 (T3-F1..F7), round-2 (T3-R2-F1..F4), and round-3 (T3-R3-F1..F2) plan audit findings are addressed below:
- No day-keyed `_candles_cache` reads for QQQ or VIX (T3-F1, T3-F2).
- Exact ISO-week freshness check for QQQ completed weekly bars; canonical NYSE trading-day calendar (`app.services.history_gap_detector.is_nyse_trading_day`, pure stdlib) for VIX freshness and strict consecutive-trading-day adjacency (T3-F3, T3-R2-F2, T3-R2-F3, T3-R3-F1, T3-R3-F2).
- `live_vix` never trusts `live_vix["prev_close"]` — always compares against verified `vix_daily` close, and fails closed when `vix_daily` is empty (T3-R2-F1).
- Exact `Decimal(str(...))` arithmetic for the VIX spike threshold comparison and rounded display value (T3-R2-F4).
- Completed ISO weekly bars only via `scheduling_tz.MARKET_TZ`, no `composite_trigger_evaluator` or `market_session` imports (T3-F4, T3-F7).
- Full validation, deduplication, and chronological sorting before trimming unclosed weekly bars (T3-F5).
- Strict `YYYY-MM-DD` date parsing (plus `datetime.date` from unquoted YAML, excluding `datetime.datetime`), only literal `None` allowed as unset for `macro_events_valid_through`, and macro checks always run (T3-F6).

## Design

1. `backend/app/services/income_indicators.py` (new):
   - `expected_completed_week_key(now: datetime) -> tuple[int, int]`
     - Converts aware `now` (raises `ValueError` if naive) to `MARKET_TZ` (`app.services.scheduling_tz.MARKET_TZ`).
     - Week closes Friday at `nyse_session_close_time(friday)` (13:00 ET on Black Friday, 16:00 ET otherwise): if `(weekday == 4 and time >= nyse_session_close_time(now_et.date()))` or `weekday >= 5`, returns `now_et.date().isocalendar()[:2]`; otherwise returns `(now_et.date() - timedelta(days=7)).isocalendar()[:2]` (always the exact preceding ISO week, including 52/53-week year boundaries).
   - `iso_week_key(iso_date: str) -> tuple[int, int]`
     - Returns `date.fromisoformat(iso_date).isocalendar()[:2]`.
   - `build_weekly_bars(daily_candles: list[dict]) -> list[dict]`
     - Validates every element is a `dict` with strict `YYYY-MM-DD` ISO date `time` (first 10 chars rejected if trailing garbage exists unless exact `YYYY-MM-DD`, or `YYYY-MM-DD` / `YYYY-MM-DDTHH:MM...`? Require strict `YYYY-MM-DD` matching `^\d{4}-\d{2}-\d{2}$` — same shape `market.py` emits) and finite non-bool numeric `open`, `high`, `low`, `close` (and optional `volume`, defaulting `None` to `0`, rejecting bool/non-finite/negative). Raises `ValueError` on any corrupt row instead of silently dropping it.
     - Deduplicates by ISO date (`YYYY-MM-DD`), last occurrence wins; sorts chronologically by date.
     - Groups by ISO calendar week `(d.isocalendar().year, d.isocalendar().week)` so holiday weeks and year-boundary weeks group accurately.
     - Emits `{time: last_day_iso, open: first_open, high: max_high, low: min_low, close: last_close, volume: sum_volume}` sorted by ISO week.
     - Empty input returns `[]`.
   - `evaluate_ripster_clouds(candles: list[dict], ripster_cfg: dict, *, min_green: int) -> dict`
     - Reuses `app.services.indicator_compute._ema_seeded(closes, period)`.
     - Validates every element is a `dict` with finite non-bool numeric `close`. When `time` is present on rows, verifies strict ascending chronological order (raises `ValueError` on unsorted or duplicate dates).
     - Evaluates `cloud2`, `cloud3`, `cloud4` (`income_config.CLOUD_IDS`; cloud 1 is off).
     - Polarity on raw unrounded floats: `fast_val > slow_val` → `"green"` (`green=True`); `fast_val < slow_val` → `"red"` (`green=False`); `fast_val == slow_val` → `"neutral"` (`green=False`); either `None` → `"unavailable"` (`green=None`).
     - Returns `clouds` (with display `fast_ema`/`slow_ema` rounded to 4 decimals), `green_count`, `available_count`, `complete` (`available_count == 3`), `passed` (`complete and green_count >= min_green`), `unverified_clouds`, `bar_count`, `min_bars_needed`.

2. `backend/app/services/income_config.py` (edit):
   - Add shared `parse_strict_date(val: Any) -> _dt.date | None` (raises `ValueError` on invalid values; returns `None` ONLY if `val is None`):
     - Accepts `_dt.date` (rejecting `_dt.datetime`, since YAML unquoted dates parse as `_dt.date`).
     - Accepts `str` matching `^\d{4}-\d{2}-\d{2}$` and passing `_dt.date.fromisoformat`.
     - Rejects everything else (`""`, `False`, `0`, `[]`, `"20261220"`, `"2026-W51-7"`, `"2027-01-27 00:00"`, etc.).
   - In `validate(doc)`:
     - Always run `macro_events` entry validation (when `macro_events` is a list): each item must be a `dict` with non-empty `str` `name` and valid `date` via `parse_strict_date` (not `None`).
     - Always run `macro_events_valid_through` validation regardless of unrelated errors: literal `None` is valid (emits out-of-date warning); any other invalid/falsy value is an error.
     - Warning check (`not events or through_d is None or through_d < today_et`): use `America/New_York` date via `MARKET_TZ` (Wait: import `ZoneInfo("America/New_York")` locally or `MARKET_TZ` from `scheduling_tz` so `income_config.py` stays lightweight — `ZoneInfo("America/New_York")` avoids any extra config file read in `income_config.py`).

3. `backend/app/services/income_market_safety.py` (new):
   - `format_cash_reserve_text(cash_reserve_cfg: dict) -> str`:
     - Uses `healthy_max_pct` and `risky_pct` from `income_rules.yaml`. Integer-valued floats formatted without `.0`. Text only, never enforced.
   - `check_vix_spike(vix_daily: list[dict], vix_spike_pct: float, *, now: datetime, live_vix: dict | None = None) -> dict`:
     - Uses the repo's canonical pure-stdlib NYSE calendar `app.services.history_gap_detector.is_nyse_trading_day` (zero external/app imports).
     - Validates every element of `vix_daily` is a dict with strict `YYYY-MM-DD` date `time` and finite positive non-bool `close` (`> 0`). Returns `ok=False` with explicit reason on any invalid row (fail closed).
     - Deduplicates by date (last wins), sorts chronologically.
     - Computes `now_et = now.astimezone(MARKET_TZ)` and `expected_session`: `now_et.date()` if `is_nyse_trading_day(now_et.date()) and now_et.time() >= nyse_session_close_time(now_et.date())` else the previous date where `is_nyse_trading_day(d)` is `True`. `nyse_session_close_time(d)` returns `time(13, 0)` on NYSE early-close half-days (Black Friday = day after Thanksgiving, trading-day Dec 24, trading-day Jul 3 when Jul 4 falls Tue–Fri) and `time(16, 0)` on all other trading days (fixes T3-R4-F1).
     - Requires `vix_daily` to be non-empty (fail closed if empty, since `prev_close` is always anchored to verified daily history).
     - Never trusts `live_vix["prev_close"]` (Tradier rolls `prevclose` on weekends/pre-market). If `live_vix` is provided and valid (finite positive non-bool `last`, valid `trade_date`):
       - `live_date = live_vix["trade_date"]` (must satisfy `is_nyse_trading_day(live_date)` and `expected_session <= live_date <= now_et.date()`).
       - If `live_date > latest_daily_date`: pair `prev_close = rows[-1]["close"]`, `prev_date = latest_daily_date`, `latest_close = live_vix["last"]`, `latest_date = live_date`.
       - Else if `live_date == latest_daily_date == now_et.date()` and `len(rows) >= 2`: pair `prev_close = rows[-2]["close"]`, `prev_date = rows[-2]["date"]`, `latest_close = live_vix["last"]`, `latest_date = live_date`.
       - Else (weekend/overnight rollover where `live_date < now_et.date()`, or stale `live_date < latest_daily_date`): ignore `live_vix` and use `rows[-2:]`.
     - Otherwise (no valid `live_vix` override): require `len(rows) >= 2` and use `rows[-2:]`.
     - Freshness check: require `is_nyse_trading_day(latest_date)` and `expected_session <= latest_date <= now_et.date()`.
     - Strict consecutive-session adjacency check: require `prev_date < latest_date`, `is_nyse_trading_day(prev_date)`, and **no** date `d` strictly between `prev_date` and `latest_date` satisfies `is_nyse_trading_day(d)` (so a 2-session cumulative move can never be mislabelled as a 1-day VIX `%` change).
     - Exact `Decimal(str(...))` arithmetic (no IEEE-754 drift at exact `16.0 -> 19.2` = `+20.0%` boundary):
       - `prev_d = Decimal(str(prev_close))`, `latest_d = Decimal(str(latest_close))`, `limit_d = Decimal(str(vix_spike_pct))`.
       - `spiking = (latest_d - prev_d) * Decimal(100) >= limit_d * prev_d`.
       - Display `change_pct = float(((latest_d - prev_d) * Decimal(100) / prev_d).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))`.
     - Returns `{ok, spiking, change_pct, latest_close, prev_close, latest_date, prev_date, reason}`.
   - `check_macro_events(market_safety_cfg: dict, today: date | None = None) -> dict`:
     - Defaults `today` to `datetime.now(MARKET_TZ).date()`.
     - Validates `macro_events` is a list; each entry is a dict with non-empty `str` `name` and valid date via `income_config.parse_strict_date` (not `None`). Malformed entry → appends to `blocking_reasons` (fail closed).
     - Triggers blocking reason when `0 <= (event_date - today).days <= event_window_days`.
     - Validates `macro_events_valid_through` via `income_config.parse_strict_date`; invalid value → `out_of_date = True` + blocking reason (fail closed). Literal `None`, empty `events`, or `through_d < today` → `out_of_date = True` + warning (does not stop the scan by itself).
   - `evaluate_market_safety(cfg: dict, *, qqq_daily: list[dict], vix_daily: list[dict], live_vix: dict | None = None, now: datetime | None = None) -> MarketSafety`:
     - Uses aware `datetime.now(MARKET_TZ)` if `now` is omitted; raises `ValueError` if `now` is naive.
     - **QQQ weekly Ripster check (completed weeks only):**
       1. Calls `build_weekly_bars(qqq_daily)` FIRST (validates all rows, deduplicates, sorts chronologically; catches `ValueError` → fail closed with explicit reason).
       2. Computes `expected_week = expected_completed_week_key(now)`.
       3. Drops any weekly bar with `iso_week_key(bar["time"]) > expected_week` (unclosed current/future week).
       4. Checks non-empty and `iso_week_key(completed_weeks[-1]["time"]) == expected_week`; if missing or behind/stale → fail closed (`verdict="unsafe"`, explicit stale QQQ reason).
       5. Calls `evaluate_ripster_clouds(completed_weeks, cfg["ripster"], min_green=cfg["market_safety"]["qqq_weekly_green_clouds_min"])`.
       6. If `not complete` → fail closed (names unavailable clouds and bar counts).
       7. If `not passed` → `unsafe` (`"QQQ weekly trend is red (X of 3 Ripster clouds green; need at least Y)"`).
     - **VIX check:** calls `check_vix_spike(vix_daily, cfg["market_safety"]["vix_spike_pct"], now=now, live_vix=live_vix)`. If `not ok` or `spiking` → adds reason.
     - **Macro events check:** calls `check_macro_events(cfg["market_safety"], today=now.astimezone(MARKET_TZ).date())`. Extends `reasons` with `blocking_reasons`.
     - Verdict: `"unsafe"` if `reasons` else `"safe"`.
     - Populates `cash_reserve_text` and optional structured fields.
   - `fetch_market_safety_inputs(cfg: dict) -> tuple[list[dict], list[dict], dict | None]`:
     - Bypasses `app.data.market._candles_cache` completely (never reads or writes it).
     - Computes `market_today = datetime.now(MARKET_TZ).date()`.
     - **QQQ daily history (uncached):** calls `market._tradier_get("/v1/markets/history", ...)` with `start = market_today - timedelta(days=max(400, int(qqq_bars * 1.75)))`, `end = market_today` where `qqq_bars = max(650, max_slow * 7)`. Falls back to `market._fetch_daily_yf("QQQ")` on exception or empty response.
     - **VIX daily history (uncached):** calls `market._tradier_get("/v1/markets/history", ...)` for `"VIX"` (~30 calendar days). Falls back to `market._fetch_daily_yf("VIX")` on exception or empty response.
     - **VIX live quote (uncached):** calls `market._tradier_get("/v1/markets/quotes", params={"symbols": "VIX"})`; parses finite positive `last` and `trade_date` (epoch ms → `MARKET_TZ` date). If Tradier quote fails or lacks valid `last`/`trade_date`, returns `live_vix = None` (falls back to uncached `vix_daily`). Does not rely on `prevclose` or `yfinance` `fast_info` (which lacks a reliable `trade_date`).
     - Catches provider exceptions per source, logs a warning, and returns `[]`/`None` so `evaluate_market_safety` fails closed cleanly instead of returning HTTP 500.

4. `backend/app/schemas/income.py` (edit):
   - Add `RipsterCloudSnapshot(fast: int, slow: int, state: Literal["green", "red", "neutral", "unavailable"], verified: bool)`.
   - Extend `MarketSafety` with optional defaulted fields: `qqq_weekly_green_clouds: int | None = None`, `qqq_weekly_clouds: dict[str, RipsterCloudSnapshot] | None = None`, `vix_change_pct: float | None = None`, `vix_latest: float | None = None`, `macro_events_out_of_date: bool | None = None`.

5. `backend/app/routers/income.py` (edit):
   - Calls `qqq_daily, vix_daily, live_vix = income_market_safety.fetch_market_safety_inputs(cfg)`.
   - Calls `safety = income_market_safety.evaluate_market_safety(cfg, qqq_daily=qqq_daily, vix_daily=vix_daily, live_vix=live_vix)`.
   - Deduplicates macro out-of-date warning into `config_warnings` if `safety.macro_events_out_of_date` is True and not already present.
   - Returns immediately with empty lists when `unsafe` (and also empty lists when `safe`, until T4–T11).

6. `frontend/lib/incomeScan.ts` + `frontend/app/(frame)/screener/step-1-income/page.tsx` + `page.module.css` (edit):
   - Mirrors the optional `market_safety` fields in TypeScript.
   - Renders the market-safety verdict box for both `safe` (`--pass` tint via `color-mix`) and `unsafe` (`--reject` tint): verdict text, QQQ weekly cloud count & per-cloud states, VIX level and 1d % change, reasons when unsafe, and `cash_reserve_text` (text only).
   - Preserves `Unvalidated`, `nothing is sent anywhere`, unverified Ripster warning, `config_warnings`, dropped/paused/waiting/candidates sections, and zero order/broker UI.

## Safety & Invariants

- All new backend modules contain `income` in their filename so `backend/tests/test_income_never_reaches_orders.py` covers them automatically.
- No imports of `composite_trigger_evaluator` or `market_session` (avoiding the lazy runtime chain to `app.models.daily_risk` and `app.models.broker_attempt`).
- A test executes `evaluate_market_safety` (with fixtures) AND imports all Income modules in a fresh Python 3.11 process, verifying zero `FORBIDDEN` modules are loaded even at runtime.
- No existing endpoints, `_candles_cache`, long-premium rules, shared chain rows, or persisted stores are modified.

## Tests (TDD: red before green)

- `backend/tests/test_income_indicators.py`:
  - `build_weekly_bars`: Mon-Fri OHLCV aggregation, holiday week, ISO year-boundary week, duplicate date last-wins, unsorted input sorted, empty input, non-dict/non-finite/bool/bad-date/negative-volume raises `ValueError`.
  - `expected_completed_week_key`: Fri 15:59 ET vs Fri 16:00 ET, Saturday, Sunday, Monday, Wednesday, New Year 52/53-week boundary, naive datetime raises `ValueError`.
  - `evaluate_ripster_clouds`: uptrend → green, downtrend → red, flat → neutral (not green), exact equality, short series → `cloud4` unavailable and `complete=False`, `passed=False`, `unverified_clouds == ["cloud3", "cloud4"]`, unsorted/duplicate/non-finite raises `ValueError`.
- `backend/tests/test_income_market_safety.py`:
  - Safe fixture → `verdict == "safe"`, `cash_reserve_text` formatted cleanly.
  - QQQ weekly < 2/3 green → `unsafe`.
  - QQQ insufficient history → `unsafe` (fail closed).
  - QQQ partial mid-week bars (Mon–Tue on Wed 12:00 ET) are dropped; verdict uses prior completed week.
  - QQQ stale weekly bars (missing latest completed week) → `unsafe`.
  - QQQ corrupt trailing bar or unsorted bars → `unsafe` (fail closed, never silently dropped).
  - VIX exact `16.0 -> 19.2` (`+20.0%` via `Decimal`) → `unsafe`; `16.0 -> 19.19` (`+19.94%`) → `safe`; `< 2` bars, `prev_close <= 0`, NaN, missing prior trading session (via `is_nyse_trading_day`, e.g. Tue 10:00 ET missing Mon bar, Tue live quote paired with Fri close), non-trading-day date, future date → `unsafe`; real holidays (e.g. Good Friday Thu→Mon, Monday holiday Fri→Tue) pass.
  - Live VIX quote (`trade_date == today`, `last=20.0`) stops scan even when `vix_daily` ends yesterday (`14.8`); weekend/pre-market rollover (`trade_date < today`, `prevclose=20.0`) does NOT hide a Friday→Monday `+35.14%` spike; `vix_daily` empty fails closed even if `live_vix` is set.
  - Uncached fetch test: pre-populated `market._candles_cache["QQQ"]` and `market._candles_cache["VIX"]` with stale snapshots are NOT returned by `fetch_market_safety_inputs`.
  - Macro event today / +2 days (window 2) → `unsafe`; +3 days / yesterday → `safe`; empty or past `valid_through` → `safe` with `macro_events_out_of_date=True`; malformed entry or invalid `valid_through` → `unsafe`.
  - Provider failure → returns empty/`None`, `evaluate_market_safety` returns `unsafe` (no HTTP 500).
  - Runtime isolation test: running `evaluate_market_safety` in a fresh Python process loads zero `FORBIDDEN` modules.
- `backend/tests/test_income_config.py`:
  - Rejects `"20261220"`, `"2026-W51-7"`, `""`, `False`, `0`, `[]` for `macro_events_valid_through`; accepts `None`, `"2027-01-31"`, and `date(2027, 1, 31)`.
  - Rejects malformed `macro_events` entries (non-dict, empty name, bad date), and still validates macro fields when another key is broken.
- `backend/tests/test_income_scan_endpoint.py`:
  - Safe scan, unsafe scan (lists empty, reasons shown), unverified clouds warning, macro warning, provider failure (unsafe, 200).
- `frontend/app/(frame)/screener/step-1-income/__tests__/page.test.tsx`:
  - Safe verdict renders QQQ weekly summary, VIX change, and cash-reserve text.
  - Unsafe verdict renders stop header, reasons, and cash-reserve text, with no candidates.
  - Existing T1 tests stay green.
