# HISTORY-NIGHTLY-LIVE-FIXES: make the incremental nightly work on live data

**Tracking issue:** #413 (stays open until section 7 passes) · **Phase id:** `HISTORY-NIGHTLY-LIVE-FIXES`
**Branch:** `claude/suspicious-lichterman-55adde` (plan written on `claude/musing-pascal-9c86bc`) · **Status:** plan audit clean (round 3, 0 gate findings); approved by Kenneth in chat 2026-12-08; built 2026-12-09, all three code stages audit clean; not merged, live run (section 7) not done
**Builds on:** `2026-10-19-history-incremental-nightly-plan.md` ("the base plan"); `OHLCV-ALPACA-DAY-HOLES` (#535)
**Decision:** `HISTORY-NIGHTLY-LIVE-FIXES-SIP-2026-12-08` (Kenneth, in chat): the switch to the full-market (SIP) feed is part of this fix.

## 1. Problem, measured 2026-12-08 (read-only)

Local Postgres plus read-only Alpaca market-data requests.

| # | Defect | Evidence |
|---|---|---|
| F1 | **The nightly stores single-exchange (IEX) bars, not full-market bars.** `fetch_end = date.today()`; the free plan answers SIP 403 "subscription does not permit querying recent SIP data" for a window reaching the last 15 minutes; `AlpacaClient._get_bars_page` then switches the client to IEX for the rest of the run. #535's SIP decision never took effect. | SIP with `end` = now - 20 min (RFC 3339) answers 200 including the latest day. Over 30 symbols since 2020-07: IEX volume is 3 % of SIP (median); close differs 0.02 % median, 0.15 % p99, 2.3 % max. |
| F2 | IEX lacks 2021-10-25 for many symbols. A full-window Tiingo/yfinance write stores that day; the next Alpaca run refuses ("current suffix omits existing retained dates") and the symbol is rebuilt single-provider. | IEX lacks it for 59 of the symbols that store it; SIP lacks it for none. |
| F3 | The junk row `L3H` in `backend/app/data/sp500.csv` makes Alpaca answer 400 `invalid symbol: L3H` for its whole 100-symbol chunk; the adapter swallows it and returns `{}`. | 84 symbols take `FULL empty_alpaca` every night. `LHX` is already listed. |
| F4 | `RESCALE` never fires. Alpaca's factor is `round(adjusted close / raw close, 8)` with both closes rounded to about a cent, so after any new dividend the stored/new ratios differ by far more than `ADJ_TOL` = 1e-6. | `prefix_rescaled`, `adjustment_changed`, `prefix_confirmed` are 0 in all 18 stored runs. |
| F5 | There is no way back from the single-provider basis. | 197 symbols are single-provider (47 Tiingo, 150 yfinance), plus 89 Alpaca-basis symbols with no seam (full-window writes). |
| F6 | The nightly can spend the monthly Tiingo bandwidth in a few bad nights. | 827 MB of 900 MB (31 days). |

## 2. Order

Base-plan order of the task (hole, L3H, rescale) changes for one reason: the feed switch rewrites every stored Alpaca close, and without the rounding-aware rule (F4) the first night would send nearly every symbol to a full prefix download. So:

1. **Stage 1:** rounding-aware adjustment rule (F4). Safe on today's IEX data by itself.
2. **Stage 2:** full-market feed (F1, F2), bad-ticker handling and `L3H` (F3), keep an omitted stored day.
3. **Stage 3:** way back to the normal group (F5), no move to single-provider on an empty allowance, nightly daily share (F6).

One PR holds all three stages; each stage is its own code-audit target. No schema change, no migration.

## 3. Stage 1: rounding-aware adjustment rule (`services/history_incremental.py`)

New parameters (same validation as `adj_tol`): `adj_close_half_tick` h = 0.005, `adj_event_floor` = 1e-5, `raw_close_tol` = 0.005.

Notation: for a series s (tonight's `current`, or the stored Alpaca rows), `A(s,d)` = raw close x factor, `rho(s,d)` = h / A(s,d).

- **Event in tonight's series** (used by T6 and `CONFIRM`): date d with `|f(p)/f(d) - 1| > adj_tol + rho(p) + rho(d)`, p = previous row.
- **Reference raw closes** (T5, the five dates R): `|new/stored - 1| <= raw_close_tol`, else `FULL raw_close_changed`. (Was: equal at 4 dp. The feed switch changes closes by cents once.)
- **common** = stored Alpaca rows at or after the seam that are also in `current`. **exact** = every `|f_new/f_stored - 1| <= adj_tol` over `common`.
- **New event:** consecutive `current` rows (p, d) with p stored, or p later than the last stored `common` date (amendment A1; d is then not stored either): `change = (f_new(p)/f_new(d)) / (f_st(p)/f_st(d))` (stored step taken as 1 when d is not stored); new when `|change - 1| >` the sum of `adj_tol`, `rho(new,p)`, `rho(new,d)` and, when d is stored, `rho(st,p)`, `rho(st,d)`.
- **Unchanged** when exact and no new event: today's `SUFFIX_ONLY` / `CONFIRM` / `REVALIDATE` logic.
- Otherwise `r = sum A(new,d) / sum (f_st(d) x close_new(d))` over the `common` dates before the first new event (all of `common` when there is none):
  - any of those rows with `|f_new/(f_st x r) - 1| > adj_tol + rho(new,d) + rho(st,d)` → `FULL non_uniform_ratio`;
  - no new event: `|r - 1| <= adj_event_floor` → unchanged (rounding or a raw-close restatement); else `FULL unexplained_adjustment`;
  - new events: product of their `change` must equal r within the sum of their tolerances, else `FULL ratio_product_mismatch`; every one must have `F < P(E)`, else `FULL event_before_fetch`; then `RESCALE` with ratio r.
- The single-provider window rule (Tiingo, high-precision factors) is unchanged.

**Amendment A1 (found during the build, 2026-12-08, coordinator).** The first wording ("with p stored") hid an event whose previous bar is not stored yet, which happens after one missed nightly run: the symbol would have gone `FULL` instead of `RESCALE`, which today's code does. No separate plan round (the plan stage closed at its third round); the stage 1 code audit reviews this clause.

**Why r over all rows:** the rounding noise of single rows averages out; on real data the error of r is about 1e-6 (median), 4e-5 (max).

**Measured prototype** (244 symbols with a seam, stored rows as of 2026-12-07):
- Real new dividends (AEE 0.66 %, ROST 0.23 %): `RESCALE`.
- Synthetic next-day events on the real series: $0.05 → 240 rescale; 0.5 % → 242; 2:1 split → 242; the rest `FULL`. $0.01 → 238 `FULL` (today's behaviour), 6 treated unchanged (|r-1| <= 1e-5).
- Consecutive-row factor steps divided by the bound: 523,000 at or under 1, about 150 between 1 and 5, 6,200 over 5.

**Accepted bound:** a dividend smaller than about one cent of adjusted price can be treated as unchanged, leaving the older prefix off by at most `adj_event_floor`.

**Tests first:** each branch above with a fixture that fails if the branch is removed; cheap-stock rounding noise after a real dividend gives `RESCALE`; the same noise with no dividend gives unchanged; a 1-cent-scale unexplained shift gives `FULL`; the R4-F1 fixtures (condition F < P(E)) still give `FULL`; T6 ignores rounding-sized steps and still fires on a real one. Existing tests that pin exact-equality behaviour are updated and listed in the commit.

## 4. Stage 2: full-market feed, bad ticker, omitted day

### 4.1 Feed (`data/alpaca.py`, `fetch_daily_bars_batch`)
For feed `sip` (the default) the window is computed **once** per call and used for both the raw and the adjusted request:
- `start = max(start, 2020-07-27)` (`ALPACA_HISTORY_START`: where IEX history began, so no stored seam moves; SIP reaches further back);
- `cutoff = now - 20 min`; if `end` is on or after the New York date of `cutoff`, send `end` = `cutoff` as RFC 3339, else the date as today;
- an empty window (start after end) returns `{}` without a request.

The SIP-403-to-IEX fallback is **removed**: a 403 is logged at error level and the call returns `{}` (the caller's existing Tiingo/yfinance path, which is full-market data). An explicit `feed="iex"` still works.

**Switch run.** Every stored Alpaca row from 2020-07-27 of every symbol the run covers (4.4) is overwritten by its SIP bar by the normal write. Replay: about 233 of 244 seam symbols stay `SUFFIX_ONLY` (no Tiingo request), about 11 go `FULL`. Only one has a reference close off by more than 0.5 % (STX). No separate backfill script is needed; `backfill_alpaca_holes.py` becomes unnecessary.

**What changes for the user:** recent volumes rise about 30-fold to the real figures; highs, lows and closes move by cents (rarely up to 2 %); volume-ratio, VWAP, breakout and ATR readings can differ. Measured before merge (section 6).

Until that run finishes, an on-demand fetch can append a SIP bar after IEX bars (a volume step of about 30x). Section 7 therefore starts the run right after the restart, outside US market hours.

### 4.2 Bad ticker
In `fetch_daily_bars_batch`: on HTTP 400 whose body is `invalid symbol: X` with X in the request, drop X, log it, retry; at most 4 per call (the governor's breaker trips at 5 failures). Any other error behaves as today.

Remove the `L3H` row from `sp500.csv` and from `_UNMATCHED_UNKNOWN` in `test_fill_sectors.py`. No stored rows exist for it.

### 4.3 Keep a stored day the reply omits
Pure helper applied to the Alpaca reply of an Alpaca-basis symbol before classification and writing. A stored settled date is **carried** into the reply when all hold: its stored source is `alpaca`; it lies after the reply's fifth date and before its last; at most 5 dates are omitted; the stored/new factor ratios of the previous and next common dates agree within the rounding bound. The carried bar has the stored prices and volume and factor = stored factor x the next common date's ratio, rounded to 8 dp; it is logged and counted (`omitted_days_carried`). Otherwise today's behaviour. A Tiingo/yfinance row is never relabelled as Alpaca.

**Tests first:** request parameters (end timestamp, start clamp, same window for raw and adjusted, historical end unchanged, empty window sends nothing); 403 returns `{}` and never requests IEX; bad ticker dropped and the other symbols returned; retry cap; carry rule, each condition alone refusing; a symbol with a carried day is `SUFFIX_ONLY`, not rebuilt.

### 4.4 Stored symbols outside the index list
Today the scheduled and startup runs cover only SPY, S&P 500, Nasdaq 100 and Dow 30 minus scan exclusions, while `get_bars` stores any symbol that is scanned or watched. Their IEX rows would never be replaced. Both runs now also cover **every other symbol with stored rows that has at least one `source='alpaca'` row or an `ohlcv_history_state` row**, scan exclusions aside (4 today: XLC, XLK, XLV, XLY). The state row keeps a symbol covered after a rebuild or a full-window fallback has replaced all its Alpaca rows: every history write leaves one and `get_bars` never creates one, so 5.1 and 5.2 can still reach it. If that query fails, the run covers the index list as today. Such a symbol takes the normal path (`FULL` once when it has no state, so its history is extended to the configured horizon), then costs no request on quiet nights. A scan-excluded symbol keeps its IEX rows: its feed has ended, so nothing is appended after them.

**Tests first:** a stored non-index symbol with Alpaca rows is in the run list, and so is one with a state row and no Alpaca row; a scan-excluded one and one with neither are not; a failing query leaves the index list; after the run its Alpaca rows carry the new bars; a non-index symbol rebuilt by one run is in the next run's list and can reach 5.1 and 5.2.

## 5. Stage 3: way back, no pinning, daily share

### 5.1 Return from stored history (no provider request)
New pure check, run in pass 1 for (a) single-provider symbols and (b) Alpaca-basis symbols with no seam, before their current path. With `current` = tonight's SIP bars, `seam = min(current)`, eligible when **all** hold:
1. at least five `current` dates are stored, including the first five;
2. every stored row before `seam` has one source P in {tiingo, yfinance}, with no gap over 7 days, reaching `start + 7 days` or the recorded provider floor;
3. every stored settled date at or after `seam` is in `current`;
4. on **every** stored non-Alpaca date also in `current`, stored adjusted close / SIP adjusted close is within 0.5 % of 1, and the median deviation is within 0.1 %;
5. the stored series was verified within the last 7 calendar days (V = `window_verified_at`, or `floor_checked_at` without a basis);
6. no SIP event (section 3) has `P(E) <= V < E + L`, and none has `E` after V.

Then, in one transaction under `history_lock`: write the SIP bars from `seam`; leave older rows byte-identical; set `basis_provider = NULL`, `basis_rebuilt_at = NULL`, `seam_date`, `old_source = P`, the seam signature, `floor_date/floor_provider/floor_requested_start`, `floor_checked_at = V`, and clear the window anchor. Before commit, `stale_reasons` over the resulting rows must report none of `pre_action_fetch`, `batch_step`, `mixed_basis`, else roll back. Counter `reseamed`. A symbol that is not eligible takes exactly today's path.

Measured: 212 of 286 pass checks 1 and 3-4 (0.5 % part); on 180 of them every day agrees within 0.1 %. The failures are real disagreements (spin-offs such as APTV, DOC, CTRA), delisted names, or Yahoo adjustments differing by 0.5-3 %.

### 5.2 Retry with a Tiingo prefix
For single-provider symbols that are not eligible above but have SIP bars: up to `rejoin_per_night` = 3 per night, rotating by date through the sorted list, last in pass 2, only while the Tiingo budget has room. Today's full prefix path (five-date seam check) with Tiingo only. Success writes as 5.1 would (basis cleared). Any refusal or error leaves rows and state untouched, with no rebuild. Counters `rejoined`, `rejoin_refused`.

This changes the 2026-10-15 decision's behaviour ("no path back"); Kenneth asked for the way back on 2026-12-08.

### 5.3 An empty allowance delays the move to one source by one run
In the nightly's seam-refusal handler: if `tiingo_budget.ensure_room(symbol, "nightly")` refuses **and** the symbol's last history write is less than 36 hours old, do not rebuild; leave rows untouched, count `rebuild_deferred_budget`. The age is read only from what `update_history` writes: `fetched_at` of the stored seam row, else `window_verified_at` or `floor_checked_at`; none of them means rebuild. It is **not** read from the newest bar, which on-demand `get_bars` appends. A deferral writes nothing, so the next run is past 36 hours and rebuilds as today: at most one run is skipped. A symbol rebuilt this way returns through 5.1 or 5.2. Manual `rebuild` / `force_backfill` unchanged.

### 5.4 Nightly daily share
`data_providers.tiingo.nightly_bytes_per_day` (optional, default 25,000,000): the nightly caller is refused once its own recorded bytes in the last 24 h reach it. On-demand callers are unaffected. The four existing limits are unchanged.

**Tests first:** each eligibility condition alone refusing; older rows byte-identical and no provider mock awaited; the next night is `SUFFIX_ONLY`; `stale_reasons` rollback; rejoin refusal leaves a byte-identical snapshot; rotation and cap; deferral after a recent write and rebuild after an old one, including the case where a fresh bar was appended on demand but the last history write is old; share refusal for nightly only, config validation.

## 6. Verification and measurements

- Python 3.11 full backend suite; frontend typecheck (no frontend change expected).
- Fresh `gate-auditor` per round, per stage, cap 3 each.
- Before merge, read-only, recorded under `docs/superpowers/measurements/2026-12-08-history-nightly-live-fixes/`: (a) replay of the built classifier on a fresh snapshot (action counts, Tiingo requests expected on the switch night); (b) IEX vs SIP: how many of today's strategy signals and pre-breakout setups differ.

## 7. Live-run checklist (mini PC, after merge, with Kenneth's go-ahead)

1. Back up `ohlcv_daily` and `ohlcv_history_state` (`pg_dump`). Record group counts and newest-bar dates.
2. The live checkout has `sp500.csv` locally changed by the daily liquidity job: restore it (`git checkout -- backend/app/data/sp500.csv`), pull, restart the backend. The next liquidity run refills the numbers.
3. Right after the restart, outside US market hours, start one ingestion run over the nightly list of 4.4 (`POST /api/data/ingest`) and wait for it. Then check that no `source='alpaca'` row has `fetched_at` before that run's start, except scan-excluded symbols; list every other exception by symbol and rebuild it (`rebuild: true`).
4. First trading night: `reseamed`, `suffix_only`, `rebuilt` (expected near 0), `seam_mismatch`, `tiingo_requests`, duration; newest bar of SPY and share of symbols with the latest settled day; AAPL volume on the latest day is of the order of tens of millions.
5. Within two weeks: at least one `prefix_rescaled` on an ex-date; for five such symbols compare adjusted series before and after a manual `force_backfill` (provider values; difference inside 0.5 %).
6. No new `batch_step` / `pre_action_fetch` flags; group counts; Tiingo 31-day usage falling. Record under the measurements folder, then close #413.

**Rollback:** revert the PR and restart. Stored SIP rows remain valid; restore the backup only if wrong values are found.

## 8. Out of scope

- Alpaca history before 2020-07-27 (would move every seam).
- Backfilling days that no stored row has.
- UI changes; the new counters are visible in the status endpoint only.

## 9. Plan audit log

| Round | Reviewer | Target | Gate findings | Result |
|---|---|---|---:|---|
| 1 (plan 1) | fresh `gate-auditor` subagent (a8c97e8946b6c434f), bmad-review-adversarial-general | whole plan at 329e4d91 vs the code | 2: F1 stored non-index symbols never rewritten to SIP; F2 5.3's age read from rows `get_bars` writes, so the deferral could be unlimited | fixed (4.4, 4.1, section 7; 5.3) |
| 2 (plan 2) | fresh `gate-auditor` subagent (a24a8fa64d3329280), bmad-review-adversarial-general | diff 329e4d91..5fe63e2e and its interactions | 1: R2-1 a 4.4 symbol rebuilt single-provider keeps no Alpaca row, so no later run included it | fixed (4.4: a state row also qualifies; count corrected from 14 to 4, ten of the 14 are scan-excluded) |
| 3 (plan 3) | fresh `gate-auditor` subagent (ab9f2754135d5ff2f), bmad-review-adversarial-general | diff 5fe63e2e..4831fefc and its interactions | 0 | **clean**; plan stage closed |
