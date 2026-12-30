# Income Stage 2A validation: pre-registered protocol

Study `INCOME-STAGE2-STUDY` (#1140, ADR 0008). Frozen before the real (Phase 2B) run. Plan: `docs/superpowers/plans/2026-12-25-income-stage2-study-plan.md`.

This file states what the **implemented** engine does: `backend/app/services/income_validation.py`, `income_validation_data.py` and `backend/scripts/income_validation_study.py`. Where the code and the plan differ, the code is what runs and the difference is listed under [Deviations](#deviations-from-the-plan).

**Freeze rule.** After a real result has been seen, no constant, config value, split, baseline or bar below is changed to alter a verdict. A change means a new protocol revision, and the report says that the holdout was already opened.

The study is offline and read-only. It changes no live scan, config value, label, order or database row. Its verdict is a recommendation for Kenneth's review.

## 1. Inputs

| Input | Rule |
| --- | --- |
| Bars | `ohlcv_daily` (`symbol, date, open, high, low, close, volume, adj_factor`), `default_transaction_read_only=on` inside a read-only transaction. Fixtures: `--bars-json`. |
| Price scales | `adjusted = stored * adj_factor` on O, H, L, C; `raw = stored`. `adj_factor` null counts as 1. A symbol whose rows all have factor 1 is `raw_scale_unknown`. |
| Symbols | The 14 `mega_caps + beginner_etfs`, the `leveraged_mapping` partners, `SPY` and `QQQ`. |
| Loaded range | `start - 1137` calendar days to `end`. |
| VIX | `docs/superpowers/measurements/options-profiles/data/VIX.csv` (2009-01-02..2026-11-27), sha256 checked against its `MANIFEST.json` on every run. |
| Macro events | `data/macro_events.csv` (573 rows: FOMC, CPI, JOBS; coverage 2009-01-01..2026-12-31), sha256, row count, per-year counts and coverage checked against `data/MANIFEST.json`. Scheduled FOMC decision days only. |
| Study range | `--start` 2009-01-01 (default), `--end` today in New York (default). A database run is refused when the macro coverage does not span it. |

**No look-ahead.** A decision on session `t` sees bars and VIX closes dated `<= t` only. Macro events are dates published in advance, so later dates inside the Gate 1 window are known on `t`.

**Signal and fill.** Gates decide on completed session `t` (evaluated as at 20:00 America/New_York). The put is sold at the close of the next NYSE session `f`: spot, IV, expiries, DTE and put choice are all as of `f`. The strike tier (RSI) is from `t`. The last signal session is the one before the last NYSE session in the range. No bar on `f` for the symbol, or no SPY/VIX inputs on `f`, means no trade (`no_fill`).

## 2. Gate replay (shipped Stage 1 functions)

Windows: QQQ and stock daily bars in `[t - 1137, t]` calendar days (`max(400, int(max(650, 89*7) * 1.75))`), VIX in `[t - 30, t]`.

| Step | Function | Rule with the shipped values |
| --- | --- | --- |
| Gate 1 market safety | `evaluate_market_safety`, no live VIX | QQQ completed-week Ripster clouds: at least 2 of 3 green. One-session VIX rise of 20% or more blocks. A FOMC, CPI or JOBS date 0..2 calendar days ahead blocks. Missing or stale data blocks. |
| Gate 2 universe | `qualify_universe` | Fixed lists; every mega cap gets a market cap of 1e15; no fundamentals. |
| Gate 2 IV | `enrich_candidates_with_iv`, `monthly_churn` band | IV of the put at the strike nearest spot (tie: lower) must be at least 50%. A bid under 0.05 there gives `no_iv`. |
| Gate 2 swap | `apply_leveraged_swap` | Below 50%: the leveraged partner replaces it (NVDA→NVDL, TSLA→TSLL, AAPL→AAPU, MSFT→MSFU, AMZN→AMZU, GOOGL→GGLL, META→FBL, AVGO→AVL, QQQ→TQQQ, IWM→TNA, SMH→SOXL). A partner with no bar on `t` is dropped (`leveraged partner not yet listed`); no bars are synthesised. Any other symbol with no bar on `t` is dropped (`no bars`). |
| Gate 3 trend | `evaluate_stock_trend` | At least 2 of clouds (5/12, 34/50, 72/89) green on weekly and on daily bars. Only `pass` continues. |
| Gate 4 entry timing | `evaluate_entry` | Last session down 5..10%, or close 10..20% under the highest high of the last 63 completed sessions (bounds inclusive, 2 decimals). |
| Gate 5 weekly RSI (Wilder 14) | `evaluate_entry` | `>= 70` wait; `>= 60` sell an OTM put; `>= 50` sell an ATM put; `>= 40` and lower: not an income setup. |
| Gate 6 put | `apply_put_selection`, per variant | Section 4. |
| Gate 7 earnings | not replayed | Open interest is set to `min_open_interest`. |

Gate 2 IV and swap run once per session with the `monthly_churn` band and are reused by all variants and runs.

**Gate 1 is checked twice**, on `t` and on `f` (the same call with data through `f`). Unsafe on `t`: no entry. Unsafe on `f`: no trade (counted `no_fill_gate1`). Open puts keep running.

### Runs (baseline and ablations)

| Run | Change |
| --- | --- |
| `full` | none; the only run the adoption bar judges |
| `drop_gate1` | both Gate 1 checks skipped |
| `drop_gate3` | Gate 3 skipped |
| `drop_gate4` | day-drop bounds set to -1e9..1e9, so a trigger always fires; Gate 5 still applies |
| `drop_gate5` | RSI never waits and never routes away (`wait_at_or_above 1e9`, `atm_put -1e9`); OTM/ATM steering kept |
| `mechanical` (baseline) | Gates 1, 3, 4 and 5 skipped, weekly RSI not computed, tier `atm_put` (highest qualifying strike). Gates 2 and 6 and the de-overlap unchanged |

## 3. Synthetic chain and IV

**Expiries** as of the day priced: every Friday 1..60 days ahead, plus every third Friday (day 15..21) up to 130 days. A closed Friday moves to the preceding NYSE session.

**IV**

- `rv(t)` = sample standard deviation of the 20 daily log returns of adjusted closes ending on `t`, times `sqrt(252)`.
- `k = clip((VIX_t / 100) / rv_SPY(t), 0.80, 2.00)`.
- `IV_entry = clip(rv_stock(f) * k(f), 0.10, 2.50)`, using the exact VIX close of `f`.
- On a later session `u`: `IV_u = clip(IV_entry * VIX_u / VIX_entry, 0.10, 2.50)`. `VIX_u` is the latest close on or before `u`, at most 7 calendar days old, and only while `u` is not past the file's last date.
- The smile is flat. Skew sensitivity only: `IV_K = IV + 0.005 * max(0, (spot - K) / spot * 100)`, capped at `IV + 0.20`, then clipped to `[0.10, 2.50]`.

**Strikes** on the pricing scale: multiples of 0.50 when spot is under 25, else 1.00, within `[0.50, 1.10] * spot`.

**Quotes.** `mid` = Black-Scholes put, `T = dte / 365`, `r = 0.05`, no dividends; delta from the same model. With `h = spread / 2` (8% spread, `h = 0.04`): bid = `mid * (1 - h)` rounded down to the cent, ask = `mid * (1 + h)` rounded up. A bid under 0.05 means no bid. Every quote is treated as live.

**Pricing scale.** `s = raw_close_f / adj_close_f` (1 for `raw_scale_unknown`). Spot on `f` is the raw close; on every later session `adj_close_u * s`, so a split inside a trade creates no jump.

## 4. Put choice and lifecycle

Gate 6 is the shipped `income_put_selection` with `contracts = 1` (collateral = `strike * 100`), credit = bid (`credit_fill_pct_between_bid_and_ask 0`), buy-back = `credit * 50%` rounded down to the cent, open interest `>= 200`, spread `<= 20%` of mid. Inclusive limits, percentages rounded to 2 decimals. Chance of profit = `1 - |delta|`.

| Variant | DTE | Yield on strike | Chance of profit | Breakeven below spot |
| --- | --- | --- | --- | --- |
| `monthly_churn` | 25..35 | `>= 5%` | `>= 70%` | `>= 10%` |
| `low_risk_weekly` | 7..15 | `>= 1%` per week | `>= 85%` | `>= 15%` |
| `set_and_forget` | 60..90 (to 120 only if none in band) | 10..30% | 50..65% | 24..33% |
| `aggressive_assignment` | 7..14 | `>= 8%` | 50..60% | 0..5% |

The expiry is the one nearest the middle of the band (tie: shorter). Among passing strikes: tier `otm_put` takes the lowest, `atm_put` the highest.

**De-overlap.** One open put per `(run, variant, post-swap symbol)`. A signal whose fill session is on or before the open put's exit session is skipped (`skipped_overlap`). Candidates are taken in fill-date order. `incomplete` and `vix_missing` trades are counted, left out, and block nothing.

**Exit**

1. A trade needs the symbol's bars to reach the settlement session (the last NYSE session on or before expiry); otherwise `incomplete`. The VIX file's last date must reach it too; otherwise `vix_missing`, checked before any buy-back, so winners and losers are excluded alike.
2. Each bar after `f` and before the settlement bar (the last bar dated on or before expiry): `T = (expiry - u).days / 365`, ask from the model at `IV_u`. If `ask <= buy-back` (Decimal comparison), exit at the buy-back price: `net = (credit - buy_back) * 100 - 2 * 0.65`.
3. Otherwise settle on the settlement bar: `loss = max(0, strike - spot)`, `net = (credit - loss) * 100 - 0.65`.
4. A mark day with no usable VIX close: `vix_missing`.

`return on collateral = net / (strike * 100)`; `annualised = return * 365 / max(1, calendar days from f to exit)`.

Known answers (strike 90, mid 5.00, 8% spread): bid 4.80, buy-back 2.40, collateral 9000. Mid 2.35 (ask 2.45) stays open; mid 2.30 (ask 2.40) exits at net +238.70 (+2.6522%). Never hit and expiry close 82.00: net -320.65 (-3.5628%).

## 5. Splits and statistics

| Split | Fill date | Condition |
| --- | --- | --- |
| Evaluation | 2009-01-01..2024-12-31 | expiry `<= 2024-12-31` |
| Purged (counted only) | 2009-01-01..2024-12-31 | expiry `>= 2025-01-01` |
| Holdout (sealed) | 2025-01-01..2026-12-31 | completed trade |

The split uses the **expiry**, not the exit date. Skipped-overlap counts go to evaluation or holdout by fill date.

Per `(run, variant, split)`: trades, symbols, mean and median return on collateral, mean annualised, assignment rate (`loss > 0`), early-exit rate, P5 (linear interpolation), worst, tail-adjusted `mean / |P5|` (when `P5 == 0`: `inf` if mean > 0, else null), skipped overlap.

**Bootstrap CI** of the mean: resample whole fill-date calendar months with replacement, 2,000 resamples, `random.Random(20261225)`, each resample's mean taken over its trades, 2.5th and 97.5th percentiles. Fewer than 2 months: null.

**Crash windows** 2011-05-01..10-31, 2018-10-01..12-31, 2020-02-01..04-30, 2022-01-01..12-31. Mark of an open put: `(credit - ask) * 100 - 0.65` (exit session: the realised net); mark before the fill 0. Day return per put = change of mark / `(strike * 100)`; a session without a bar keeps the last mark. Portfolio day return = equal-weighted mean over open puts, 0 when none. Drawdown = lowest `equity / running max - 1`, both starting at 1. Only sessions inside the study range and SPY's bars are covered; `complete` is false otherwise. Also reported for puts filled in the window: count, assignment rate, worst, P5.

**Track 2** is the `full` trades filled from 2022-01-01, by post-swap symbol and by `mapped_from`, flagged `short history / single regime`.

**Track 3** (underlying entry study, no swap, IV or chain) covers the 14 base symbols. On each session with a Wilder ATR14, a signal is Gates 1, 3, 4 and 5 all passing on the base symbol at `t`. Forward close return at `h` = 10, 30, 75 bars (mean and median), mean favourable and adverse excursion from highs and lows over `(t, t+h]`, each in percent of `close_t` and in ATR units, adjusted prices. Signal sessions against all sessions, per symbol and pooled. Evaluation: entry 2009..2024 with `t + h` on or before 2024-12-31 (later ones purged); holdout: entry 2025..2026. Sessions without `h` forward bars are counted as missing.

## 6. Sensitivity

Eight runs, each one change against the baseline, `full` gates:

| Name | Change | `mechanical` re-run |
| --- | --- | --- |
| `spread_4pct`, `spread_16pct` | spread 4%, 16% | yes |
| `r_0` | `r = 0` | yes |
| `skew_on` | linear put skew | yes |
| `vix_spike_pct_15`, `vix_spike_pct_25` | Gate 1 VIX limit | no (it skips Gate 1) |
| `pullback_lookback_42`, `pullback_lookback_126` | Gate 4 window | no (it skips Gate 4) |

Each reports, per variant, the evaluation trade count, mean, CI, mechanical mean and the verdict under that setting. **The verdict of record is the baseline's.** `--skip-sensitivity` omits all eight.

## 7. Income adoption bar (per variant, `full` run)

1. Sample: evaluation `>= 60` trades on `>= 3` post-swap symbols **and** holdout `>= 15` trades.
2. Edge: evaluation CI lower bound `> 0` **and** holdout mean `> 0`.
3. Beats `mechanical` (same variant, evaluation) on mean annualised **or** tail-adjusted return, strictly. A null on the variant side does not beat; a null on the mechanical side is beaten by a non-null value.
4. Drawdown `> -0.25` in both `2020-Q1` and `2022`, each window fully covered.

All four: `Backtested (estimated premiums) candidate`. Rule 1 fails: `Inconclusive`. Rule 1 holds and any of 2-4 fails: `Unvalidated (Income)`.

## 8. Stated limits

1. Premiums are Black-Scholes estimates from modelled IV with an assumed spread, not real quotes. No real put skew (sensitivity only) and no earnings IV crush.
2. Gate 7 (earnings) and live open interest are not replayed.
3. Today's fixed universe over 17 years: survivorship and hindsight bias push results up. Market cap is not point-in-time.
4. Single-stock weeklies are offered before they were listed (about 2011-2013).
5. Entries fill at the next session's close.
6. No dividends, no early assignment; fees are 0.65 per leg.
7. Leveraged partners exist only from listing (the single-stock 2x funds 2022-2024).
8. **Early warm-up.** The loader asks for bars from 2005-11, which retention cannot hold (20 years at most). Sessions before about early 2010 (20 years stored) see a shorter window than the live 1137 days. With 19 years stored from 2008-01, the 89-week cloud is not available until about September 2009, so Gates 1 and 3 fail closed before that.
9. **VIX end.** The committed VIX file ends 2026-11-27. Without a refreshed copy, later sessions fail Gate 1 and give no fill, and a trade whose life to settlement passes the file's last date is `vix_missing`, whether it would win or lose.
10. The committed VIX file starts 2009-01-02, so Gate 1 has no previous VIX close on that first session.

## Deviations from the plan

| Plan | Implemented |
| --- | --- |
| §2: `macro_events_valid_through` = the CSV's last date | The manifest's `coverage_end` (2026-12-31; the last event is 2026-12-10). |
| §3.5: `incomplete` only when data ends before settlement | Checked before any buy-back: a trade whose bars stop before settlement is excluded even if it would have been bought back earlier. |
| §3.2: `VIX_u` of session `u` | Latest close on or before `u`, at most 7 days old (entry uses the exact close). |
| §5 rule 4: drawdown in both windows | A window the data does not fully cover also fails the rule. |
| §4: sensitivity "full gates" | `mechanical` is also re-run for the four pricing changes, and each setting gets a verdict. |
| §3.3: row keys and `sellIvPct` for every row | Rows without a bid carry `sellIvPct = null`; rows also carry the other live keys (`optionSymbol`, `volume`, ...). |
