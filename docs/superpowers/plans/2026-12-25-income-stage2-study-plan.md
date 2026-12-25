# INCOME-STAGE2-STUDY plan (#1140, Stage 2A of #915, ADR 0008)

Status: plan, written 2026-12-25 by the board worker on `board/income-stage2-study-908051e0`. The scope is the body of #1140 (it wins over this plan where they disagree, and any disagreement found is a plan defect). Door: **two-way** (offline read-only study, static measurement CSVs, tests and docs; no live scan logic, config value, label, order, broker call, schema or notification changes).

## 0. What ships

| File | What |
|---|---|
| `backend/app/services/income_validation.py` | Pure study engine (name contains `income`, so `tests/test_income_never_reaches_orders.py` guards it automatically). No database import, no network. |
| `backend/app/services/income_validation_data.py` | Input loaders: read-only Postgres bar reader, `--bars-json` fixture reader, VIX CSV + macro-event CSV readers with sha256 manifest checks. |
| `backend/scripts/income_validation_study.py` | CLI: loads inputs, runs the engine, writes `report.json` + `report.md`. |
| `backend/tests/test_income_validation_study.py` (+ `test_income_validation_*.py` split files as tickets need) | Synthetic-fixture tests, including the six named in #1140 Acceptance. |
| `docs/superpowers/measurements/income-validation/PROTOCOL.md` | Pre-registered protocol (every number in sections 2–6 below, frozen before the real run). |
| `docs/superpowers/measurements/income-validation/RUNBOOK.md` | Phase 2B mini-PC steps (history_years 19/20, the one-time backfill, the CLI command, where the report goes). |
| `docs/superpowers/measurements/income-validation/data/macro_events.csv` + `MANIFEST.json` | 2009-01-01..2026-12-31 FOMC decision days, CPI release days, BLS Employment Situation days; sha256 pinned; source URLs. |
| `docs/superpowers/measurements/income-validation/fixture-example/` | Committed `report.json`/`report.md` from the synthetic fixture, headed `FIXTURE - NOT EVIDENCE`. |

VIX: reuse `docs/superpowers/measurements/options-profiles/data/VIX.csv` and its `MANIFEST.json` (2009-01-02..2026-11-27, sha256 pinned) through the existing `verify_manifest`/`parse_index_csv` pattern of `backend/scripts/options_profiles_offline_study.py` (copy the small parsing logic into `income_validation_data.py`; the script module is not importable as a package). The CLI takes `--vix-dir` so Phase 2B can point at a refreshed copy; the report records the VIX last date and that trades whose life extends past it are dropped as `vix_missing` (counted, never priced with a guessed VIX).

Nothing in `income_rules.yaml`, `contract_rules.yaml`, the Income endpoints, the desktop/phone UI or the database schema changes. The engine **reads** `income_rules.yaml` through `income_config.load_income_rules()` and `contract_rules.yaml` through `hard_reject_liquidity_limits()`.

## 1. Inputs and the no-look-ahead rule

- **Bars.** `ohlcv_daily` read with `SELECT symbol, date, open, high, low, close, volume, adj_factor` only, on a connection opened with `server_settings={"default_transaction_read_only": "on"}` inside a read-only transaction (same as `options_profiles_offline_study.read_bars_db`). Static test: the reader module source contains no `INSERT|UPDATE|DELETE|CREATE|ALTER|DROP|TRUNCATE|COPY|GRANT` token. The fixture path (`--bars-json`) takes the same row shape.
- **Two price scales per row** (decision of this plan; see 3.6): `adjusted = stored * adj_factor` on all four OHLC fields (indicators, gates, returns, as #1140 requires), and `raw = stored` (what traded that day). A row with `adj_factor` null counts as 1. Symbols whose rows all have `adj_factor == 1` are reported as `raw_scale_unknown` (yfinance stores adjusted OHLC), and the report lists them.
- **No look-ahead.** Every decision on session `t` sees only bars dated `<= t`, VIX closes dated `<= t`, and macro events (which are scheduled calendar dates published in advance, so dates after `t` within the event window are known on `t`). Each gate call gets `now = t 20:00 America/New_York` (after every NYSE close, so `_expected_session_date(now) == t`) and only the rows the live scan would fetch for that `now`: QQQ and per-stock daily rows dated in `[t - 1137 calendar days, t]` (`max(400, int(max(650, 89*7) * 1.75))`, the live window in `fetch_daily_candles` / `fetch_market_safety_inputs`, computed from the loaded config, not hard-coded) and VIX rows in `[t - 30, t]`. A test pins that appending a bar dated `t+1` with an extreme value changes no decision on `t`.
- **Entry fill (next session, plan round 1 fix F3).** Gates decide on completed session `t` (the signal session). The put is sold on the **next** NYSE session `f` (the fill session) at `f`'s close: spot = `close_f` (raw-rescaled for pricing, 3.6), `IV_entry` from `rv` through `f` and `VIX_f`, expiries and DTE as of `f`, `today_et = f` for `fetch_mode_chain` / `apply_put_selection`, and the Gate 5 tier from `t` for strike steering. Every input is known at `f`'s close; the signal bar's close is never a fill price. No bar for the post-swap symbol on `f`, or no SPY/VIX on `f` → no trade (`no_fill`, counted). The run's last signal session is the one before the last available session. A test pins that changing `close_t` of the signal session (keeping the gate verdict) does not change the credit, and changing `close_f` does.

## 2. Gate replay: the shipped Stage 1 code, called per session

Per NYSE session `t` in the run range (sessions from `is_nyse_trading_day`), in the live order of `income_scan.run_income_scan`:

1. **Gate 1** `income_market_safety.evaluate_market_safety(cfg_t, qqq_daily=..., vix_daily=..., live_vix=None, now=now_t)` where `cfg_t` is a deep copy of the rules with `market_safety.macro_events` replaced by the historical CSV events (`{name, date}`) and `macro_events_valid_through` set to the CSV's last date. Unsafe → no new entries on `t` for any variant (open puts keep running). Gate 1 is computed once per session (it is variant-independent). **A trade also needs Gate 1 safe on its fill session `f`** (plan round 2 fix G1): the same call with `now = f 20:00 ET` and data through `f` (all known at `f`'s close, the moment of the sale; it is the verdict a scan run on `f` gives). Unsafe on `f` → no trade (`no_fill_gate1`, counted). `drop_gate1` and `mechanical` skip both checks.
2. **Gate 2 universe** `income_universe.qualify_universe(cfg, market_cap_fn=..., fundamentals_fn=lambda s: None)` with `market_cap_fn` returning `1e15` for every `mega_caps` symbol (fixed list; survivorship-bias notice in every report). Run once; the list does not change by date.
3. **Gate 2 IV + swap** `income_chain.enrich_candidates_with_iv` then `income_swap.apply_leveraged_swap`, both with the study's synthetic `chain_fn` and `spot_fn` (section 3). A symbol with no bar on `t` or without warm-up (fewer than 21 adjusted closes, so no 20-session realized vol) returns `{"status": "no_chain", "reason": "no bars on <t>"}` from `chain_fn`. After the swap, a candidate whose symbol is a `leveraged_mapping` partner with no bar on `t` is removed and recorded as a universe drop `"leveraged partner not yet listed"` (never priced, never given invented bars). A base symbol with no bar on `t` is a universe drop `"no bars"`.
4. **Gate 3** `income_trend.evaluate_stock_trend(cfg, rows, now=now_t)` on the post-swap symbol (`pass` continues; `paused`/`hold`/`no_data` stop that symbol on `t`).
5. **Gates 4 and 5** `income_entry.evaluate_entry(cfg, rows, now=now_t)` (`pass` continues with its `rsi_tier`).
6. **Gate 6** per variant (section 3).
7. **Gate 7 (earnings) is not replayed**; `contract_rules.yaml` `min_open_interest` is satisfied by a dummy open interest equal to that limit. Both are stated limits.

Gates 1–5 and the Gate 2 IV/swap step do not depend on the variant **except** that the swap's IV comes from the variant's chain expiry; with the flat-smile model (and with skew, whose ATM value is unchanged) the ATM IV is the same for every expiry, so step 3 is computed once per session using the `monthly_churn` band and reused. A test pins that all four bands give the same `iv_status` on a fixture day.

### 2.1 Ablations and the mechanical baseline (config overrides into the same real functions)

| Run | How |
|---|---|
| `full` | as above |
| `drop_gate1` | step 1 skipped (treated as safe) |
| `drop_gate3` | step 4 skipped |
| `drop_gate4` | `entry_timing.day_drop_min_pct = -1e9`, `day_drop_max_pct = 1e9` in a deep-copied cfg, so a trigger always fires and `evaluate_entry` still runs Gate 5 itself |
| `drop_gate5` | `rsi_tiers` overridden to `wait_at_or_above = 1e9`, `otm_put` unchanged, `atm_put = -1e9`, `buy_shares = -1e9 - 1`, `long_call = -1e9 - 2` (never wait, never "other instrument"; the OTM/ATM steering is kept) |
| `mechanical` | steps 1, 4 and 5 skipped; strike steering = `atm_put` (highest qualifying strike); Gates 2 and 6 and the de-overlap unchanged |

A weekly-RSI that is unavailable still blocks in `drop_gate4`/`drop_gate5` (it is a data gap, not a gate decision); `mechanical` does not compute it.

### 2.2 Track 3: underlying entry study

On every base symbol in `mega_caps + beginner_etfs` (14), every session `t` with bars and warm-up: record whether Gates 1, 3, 4 and 5 pass on the **base** symbol (no swap, no IV, no chain), and the forward outcomes on adjusted bars: return to the close `h` sessions later for `h in {10, 30, 75}`, and max favourable / max adverse excursion over `(t, t+h]` from highs/lows, in percent of `close_t` and in Wilder ATR14 at `t` (`options_profiles_offline_study.wilder_atr` logic). Sessions without `h` forward bars are excluded for that `h` (counted). Reported per symbol and pooled: signal sessions vs all sessions (the baseline), with the same purged split (2009–2024 entries with `t + h` sessions dated `<= 2024-12-31`; holdout 2025–2026).

## 3. Variant simulation (Track 1, and Track 2 as its slice)

### 3.1 Synthetic expiries (as of the fill session `f`; section 3 prices everything as of `f`, so read `t` as `f` in 3.1–3.6)
Every Friday with `0 < days <= 60` plus every third Friday of a month with `days <= 130`; an expiry Friday that is not an NYSE trading day moves to the previous trading day (Thursday). Deduplicated, ISO strings, passed to `income_chain.pick_income_expiration` through `fetch_mode_chain` (so `set_and_forget`'s `dte_hard_max` fallback is the live one). Stated limit: single-stock weeklies were not listed for most names before ~2011–2013; the study still offers them (spec decision).

### 3.2 IV model (no look-ahead)
`rv_x(t)` = annualised (`sqrt(252)`) sample standard deviation of the 20 daily log returns of adjusted closes ending at `t`. `k_t = clip(VIX_close_t / 100 / rv_SPY(t), 0.80, 2.00)` (VIX in points → fraction). `IV_entry = clip(rv_stock(t) * k_t, 0.10, 2.50)`. On a later session `u`: `IV_u = clip(IV_entry * VIX_u / VIX_entry, 0.10, 2.50)`. SPY bars are required (loaded with the universe); a session without SPY or VIX on `t` produces no entry (`no_iv_inputs`, counted). Skew sensitivity: `IV_K = IV + 0.005 * max(0, (spot - K) / spot * 100)`, capped at `IV + 0.20`, then the same `[0.10, 2.50]` clip; ATM is unaffected.

### 3.3 Strike grid and row prices
Strikes: on the **pricing scale** (3.6), every multiple of `0.50` when `spot_p < 25`, else every multiple of `1.00`, within `[0.50 * spot_p, 1.10 * spot_p]`. Per strike: `mid = bs_price(S=spot_p, K, T=dte/365, r, sigma=IV_K, is_call=False)`, `delta = bs_delta(..., is_call=False)` from `app.models.black_scholes`, `r = 0.05` (a module constant `RISK_FREE_RATE = 0.05` with a test asserting it equals `app.scoring.stop_cost.RISK_FREE_RATE`; import it only if the import guard stays green, else keep the pinned copy). Haircut with half-spread `h = spread / 2` (baseline spread 8% → `h = 0.04`): `sellBid = round_down(mid * (1 - h), 0.01)`, `sellAsk = round_up(mid * (1 + h), 0.01)`, all in `Decimal` from `str(mid)`. `sellBid < 0.05` → the row is given `sellBid = 0`, `hasBid = False` (so `evaluate_put_row` fails it `no_bid`, and the ATM row then yields `no_iv` exactly as live). Row dict: the keys `build_income_put_row` produces (`strike` via `canonical_strike`, `expiry`, `dte`, `sellBid`, `sellAsk`, `hasBid`, `crossed=False`, `sellIvPct = IV_atm*100` as float and `sellIvPctDecimal` as `Decimal(str(...))` for the ATM-IV gate, `delta`, `openInterest = min_open_interest`, `quoteState="live"`, `quoteLive=True`). `chain_fn` returns `{"status": "ok", "expiry", "dte", "rows"}` or `{"status": "no_expiry_in_window", ...}` exactly as `fetch_income_put_chain` does; `spot_fn` returns `spot_p`.

### 3.4 Put choice
`income_put_selection.apply_put_selection(cfg, candidates, mode=variant, chain_fn, spot_fn, today_et=t)`; the candidate's `put` (with `credit`, `buy_back_price`, `strike`, `expiry`, `dte`, `collateral`, `yield_pct`, `chance_of_profit_pct`, `breakeven_distance_pct`) is the trade. `put_selection.contracts` is overridden to `1` for the study (collateral per contract = `strike * 100`); the report states this.

### 3.5 De-overlap and lifecycle
- One open put per `(run, variant, post_swap_symbol)`: a signal on `t` is skipped and counted (`skipped_overlap`) when a put for that key is open on its fill session `f` (open = from its own fill session through its exit session, inclusive). The lifecycle checks below start on the session after `f`.
- For each later session `u` with `u < expiry`: `T_u = (expiry - u).days / 365`, `IV_u` per 3.2 (with skew if on), `mid_u = bs_price(spot_p_u, K, T_u, r, IV_u, put)`, `sellAsk_u = round_up(mid_u * (1 + h), 0.01)`. If `sellAsk_u <= buy_back_price`: exit at `buy_back_price` on `u`; `net_pnl = (credit - buy_back_price) * 100 - 2 * 0.65`.
- Otherwise settle on the expiry date, or the last session `<= expiry` when expiry is not a session (and the last available bar if the data ends first: then the trade is `incomplete` and excluded, counted): `assignment_loss = max(0, K - close_p_expiry)`, `net_pnl = (credit - assignment_loss) * 100 - 0.65`.
- `return_on_collateral = net_pnl / (K * 100)`; annualised = `return_on_collateral * 365 / max(1, calendar days from f to exit)`. Entry date for splits, months and windows = the fill session `f`.
- The buy-back comparison is done in `Decimal`: `sellAsk_u <= Decimal(str(put.buy_back_price))` (a float compared with a Decimal fails at equality).
- A trade whose life needs a VIX close not in the file is excluded `vix_missing` (counted).
- Known answers (#1140 table rows 3 and 4, exact to the cent): strike 90, mid 5.00, 8% → `sellBid 4.80`, credit 4.80, buy-back 2.40, collateral 9000; day A mid 2.35 → ask 2.45 stays open; day B mid 2.30 → ask 2.40 exits, net +238.70, +2.6522%; never hit, expiry close 82.00 → net −320.65, −3.5628%.

### 3.6 Pricing scale (decision of this plan)
Adjusted history makes early prices tiny (split-adjusted NVDA in 2009 is cents), which would make the cent rounding, the `$0.05` minimum bid and the `$0.65` fee wrong by orders of magnitude. So each trade is priced on a constant per-trade scale: `s = raw_close_f / adj_close_f` at the **fill** session `f` (so `spot_p_f = raw close_f`, the price that traded at the sale; plan round 2 fix G2), `spot_p_u = adj_close_u * s` for every session of that trade (the adjusted path, shown at the entry day's traded price level; no split jump inside a trade). Gates and Track 3 use adjusted prices only. For `raw_scale_unknown` symbols `s = 1` and the report flags their trades. A test pins that a 2:1 split inside a trade's life does not create an assignment loss, and a second that a split whose ex-date is the fill session prices the put at `f`'s raw close level.

### 3.7 Tracks
- **Track 1** (primary, adoption bar): all sessions 2009-01-01..data end, universe as in section 2, partners only when listed.
- **Track 2** (post-inception live swap): the Track 1 trades with entry on or after `2022-01-01`, broken down by post-swap symbol and by `mapped_from`, flagged `short history / single regime`. No separate engine run.

## 4. Splits and statistics

- **Evaluation** = Track 1 trades with entry `>= 2009-01-01` and **expiry** `<= 2024-12-31`. **Purged** = entry `< 2025-01-01` and expiry `>= 2025-01-01` (in neither; counted). **Holdout** = entry `2025-01-01..2026-12-31` with a completed outcome.
- Per `(run, variant, split)`: trade count, symbol count, mean and median net return on collateral, mean annualised, assignment rate (`assignment_loss > 0`), early-exit rate, P5 trade return (`percentile` as in the options study: linear interpolation on the sorted list), worst trade, tail-adjusted return `mean / |P5|` whenever `P5 != 0` (a positive P5 is used as is, per #1140; plan round 1 fix F2); when `P5 == 0`: `+inf` if `mean > 0`, else null (JSON writes `+inf` as the string `"inf"`). Known-answer test with `P5 > 0`, skipped-overlap count.
- **Bootstrap CI** for the mean net return on collateral: resample whole **entry calendar months** with replacement (2,000 resamples, `random.Random(20261225)`), 2.5th and 97.5th percentiles of the resampled means; fewer than 2 months → null.
- **Crash windows** (`2011-05-01..2011-10-31`, `2018-10-01..2018-12-31`, `2020-02-01..2020-04-30`, `2022-01-01..2022-12-31`): per session `u` in the window, each put open on `u` is marked at `m_u = (credit - sellAsk_u) * 100 - 0.65` (fill-session mark uses `sellAsk_f`; exit session uses the realised `net_pnl`); its day return is `(m_u - m_{u-1}) / (K * 100)`, with `m_{f-1} = 0`. The portfolio day return is the equal-weighted mean over the puts open that day (0 when none). Equity = product of `(1 + r)` from the window start; drawdown = min over the window of `equity / running max - 1`. Plus trade count, assignment rate, worst and P5 trade return for trades entered in the window.
- **Sensitivity** (each a full Track 1 run with one change, `full` gates): spread `{4%, 16%}` (8% is baseline), `r = 0.00`, skew on, `vix_spike_pct {15, 25}`, `pullback_lookback_sessions {42, 126}`. Reported as the per-variant evaluation mean, CI, trade count and verdict next to the baseline.

## 5. Income adoption bar (per variant, Track 1, run `full`)

1. Evaluation `>= 60` trades across `>= 3` post-swap symbols **and** holdout `>= 15` trades; else `Inconclusive`.
2. Evaluation CI lower bound `> 0` **and** holdout mean `> 0`.
3. Evaluation beats `mechanical` (same variant) on mean annualised net return **or** on tail-adjusted return (strictly greater; a null on the variant side counts as not beating on that measure, a null on the mechanical side with a non-null variant value counts as beating).
4. Crash drawdown better than `-25%` (i.e. `> -0.25`) in both `2020-Q1` and `2022`.

All four → `Backtested (estimated premiums) candidate`; 1 fails → `Inconclusive`; 1 holds and any of 2–4 fails → `Unvalidated (Income)`. The verdict is a recommendation for Kenneth's Phase 2B review; nothing is changed by it.

## 6. Report

`report.json` (canonical: sorted keys, floats rounded to 6 digits, as `dumps_canonical`) and `report.md` with: header (`FIXTURE - NOT EVIDENCE` when bars came from `--bars-json`), inputs (bar source, symbols and first/last dates, `raw_scale_unknown`, VIX file sha256 and last date, macro CSV sha256 and last date, git commit), limits (Gate 7 and open interest not replayed, fixed universe/survivorship, weeklies before ~2011, fill at close, flat or linear skew, no dividends/early assignment, partner bars only from listing), funnel counts per gate, per-variant tables (evaluation, holdout, purged count; full, ablations, mechanical), crash table, sensitivity table, Track 2 table, Track 3 tables, verdicts. Deterministic: two runs with the same inputs produce byte-identical files (test).

CLI: `python scripts/income_validation_study.py (--bars-json PATH | --dsn DSN) [--vix-dir DIR] [--macro-dir DIR] [--start 2009-01-01] [--end YYYY-MM-DD] [--symbols ...] [--skip-sensitivity] --out DIR`. Real (DSN) runs refuse to start when either manifest check fails or the macro CSV does not cover `[start, end]`; fixture runs may pass `--macro-csv` with a fixture file and then label the report `FIXTURE - NOT EVIDENCE`. The DSN comes from `--dsn` or `DATABASE_URL`; it is never written to the report.

## 7. Macro events CSV

Columns `name,date` (`FOMC|CPI|JOBS`, ISO date), sorted, one row per event, 2009-01-01..2026-12-31. FOMC = the statement/decision day of each **scheduled** meeting only (second day of two-day meetings). Unscheduled meetings and conference calls (e.g. 2020-03-03, 2020-03-15) are **not** listed: they were not known in advance, so listing them would let Gate 1 block sessions before them on information nobody had (plan round 1 fix F1). CPI and JOBS release days are published in advance and are listed as released (a release moved after its schedule was published, e.g. the 2013 shutdown, is listed on the day it actually came out only if that new date was announced at least `event_window_days` before it; the MANIFEST notes each such case). CPI = BLS CPI release day for each month. JOBS = BLS Employment Situation release day. Sources: federalreserve.gov FOMC historical/calendar pages and BLS release archives (bls.gov/schedule, bls.gov/bls/news-release). `MANIFEST.json` holds sha256 (LF-normalised), row counts per name per year, source URLs and retrieval date. A test checks: per year the scheduled FOMC decision days actually held (8, except where the official calendar shows a scheduled meeting cancelled, e.g. 2020 has 7; the MANIFEST records each such year), 12 CPI, 12 JOBS (2013: October CPI and jobs moved by the shutdown — whatever the official archive shows is what is committed), all dates weekdays, sorted, no duplicates. **This needs a session that can reach `federalreserve.gov` and `bls.gov`** (the 2026-12-25 board session could not: both refused by its network policy). No date may be typed from memory.

## 8. Tickets (build order)

| # | Ticket | Blocked by | Size / complexity |
|---|---|---|---|
| T1 | Data loaders + CLI skeleton: read-only DB reader, `--bars-json`, two price scales, VIX + macro CSV readers with manifest checks, CLI that loads inputs and writes a report with the inputs section only. Tests: read-only static + session settings, adj scaling, manifest mismatch refused, fixture labelling. | — | M / 3 |
| T2 | Gate replay (section 2 incl. 2.1): per-session signals for `full`, ablations and `mechanical`, using the real Stage 1 functions with the live windows and `now = t 20:00 ET`; partner-not-listed drop; funnel counts in the report. Tests: `test_historical_market_safety_blocks_entries`, `test_pre_launch_partner_drops_cleanly_without_synthetic_bars` (its put-proxy half), no-look-ahead test. | T1 | L / 4 |
| T3 | Synthetic chain, put choice, pricing scale, de-overlap and lifecycle (section 3) → per-variant trade lists for every run. Tests: `test_synthetic_chain_selection_and_symbol_de_overlap`, `test_put_lifecycle_early_buyback_and_expiry_assignment` (known answers 3 and 4), split-inside-trade test, same-IV-across-bands test. | T2 | L / 4 |
| T4 | Track 3 underlying entry study (2.2) in the report; completes `test_pre_launch_partner_drops_cleanly_without_synthetic_bars` (underlying half). | T2 | M / 3 |
| T5 | Statistics, crash windows, sensitivity runs, adoption bar, Track 2 table, full JSON/MD report, committed fixture example. Tests: `test_verdict_table_and_purged_holdout_split`, `test_study_is_read_only_and_deterministic`, bootstrap and drawdown known answers. | T3, T4 | L / 4 |
| T6 | `PROTOCOL.md` + `RUNBOOK.md` (history_years 19 or 20, the backfill command from the 2026-12-25 #1140 comment incl. SPY and the 6 pre-2010 mega-caps, the CLI command, report location). | T5 | S / 2 |
| T7 | Real `macro_events.csv` + `MANIFEST.json` from the official sources (section 7) and its structure test; the CLI's real-run coverage check passes against it. Needs Fed/BLS network access. | — | S / 2 |

The phase PR is opened only when T1–T7 are closed (T7 provides the data the real run needs).

## 9. Acceptance mapping

The seven #1140 acceptance tests map to T1 (read-only part), T2, T2+T4, T3, T3, T5 and the existing import guard (which covers the new files by name, verified by a test that `income_validation.py` and `income_validation_data.py` are in `income_files()`). Typecheck + full backend tests green (Python 3.11); frontend untouched.
