# Domain Docs

How the engineering skills should consume this repo's domain documentation when exploring the codebase.

## Before exploring, read these

- **`GLOSSARY.md`** at the repo root, or
- **`GLOSSARY-MAP.md`** at the repo root if it exists: it points at one `GLOSSARY.md` per context. Read each one relevant to the topic.
- **`docs/adr/`**: read ADRs that touch the area you're about to work in. In multi-context repos, also check `src/<context>/docs/adr/` for context-scoped decisions.

If any of these files don't exist, **proceed silently**. Don't flag their absence; don't suggest creating them upfront. The `/domain-modeling` skill (reached via `/grill-with-docs` and `/improve-codebase-architecture`) creates them lazily when terms or decisions actually get resolved.

## File structure

Single-context repo (most repos):

```
/
├── GLOSSARY.md
├── docs/adr/
│   ├── 0001-event-sourced-orders.md
│   └── 0002-postgres-for-write-model.md
└── src/
```

Multi-context repo (presence of `GLOSSARY-MAP.md` at the root):

```
/
├── GLOSSARY-MAP.md
├── docs/adr/                          ← system-wide decisions
└── src/
    ├── ordering/
    │   ├── GLOSSARY.md
    │   └── docs/adr/                  ← context-specific decisions
    └── billing/
        ├── GLOSSARY.md
        └── docs/adr/
```

## Use the glossary's vocabulary

When your output names a domain concept (in an issue title, a refactor proposal, a hypothesis, a test name), use the term as defined in `GLOSSARY.md`. Don't drift to synonyms the glossary explicitly avoids.

If the concept you need isn't in the glossary yet, that's a signal: either you're inventing language the project doesn't use (reconsider) or there's a real gap (note it for `/domain-modeling`).

## Flag ADR conflicts

If your output contradicts an existing ADR, surface it explicitly rather than silently overriding:

> _Contradicts ADR-0007 (event-sourced orders), but worth reopening because…_

## Acceptance criteria (Kenneth's words)

Kenneth's rules for what "done" means. Write them in his own plain words, not in code terms.

- One line each. Format: `Given <situation>, expected <what I will see>.`
- Use the glossary terms (Cell, Horizon, Time exit, Unvalidated and so on). No synonyms.
- Each line is tied to one test (file and test name). A line with no test is not finished: write "test: to be written" and the ticket carries it.
- If Kenneth has not said it, do not write it. Ask him.

Example shape (not a real criterion): `Given a Swing trade held for its full hold window without touching stop or target, expected it closes at the next bar's open and is counted as a time exit. Test: backend/tests/test_backtest_time_exit.py::test_time_exit_at_next_open_across_weekend_and_holiday`

## Known-answer examples

A known-answer example is a case where Kenneth (or an existing audited pin) already knows the right number, such as "this trade on this date must score X". It later becomes a test.

Each example records:

| Field | What to write |
|---|---|
| Input | The strategy, symbol or contract, settings, and direction |
| Date or fixture | The date, or the fixture or seed that supplies the data |
| Expected | The exact number or result |
| Test | File and test name where it lives |

Rule: **never regenerate a known answer to make a test pass.** Same rule as `CODING_STANDARDS.md` section 2 "Numbers". An answer changes only when the intended result changed, with the reason in the commit and an independent audit. If a test disagrees with a known answer, the code is wrong until proven otherwise.

Only add real cases: ones Kenneth gave, or ones already pinned in a test you have read. Never invent an expected value.

### Seed table (verified against the repo on 2026-12-16)

All values below are copied from the named tests as they stand on main.

| # | Input | Date or fixture | Expected | Test |
|---|---|---|---|---|
| 1 | Time exit. `pullback_ema` Bullish signal: entry 98, stop 95, target 104, hold window 15 calendar days, a holiday on the 15th day | Synthetic flat bars, 150 trading days from 2022-01-03; entry fills on the Tuesday of bar 101 | One trade. Exit reason `time`. Exit price 99.75 (the next open after the window). Net return (99.75/98 − 1) × 100. One time exit | `backend/tests/test_backtest_time_exit.py::test_time_exit_at_next_open_across_weekend_and_holiday` |
| 2 | `mean_reversion_bb`, Bullish, commission 0.002, no hold limit | Fixture `_pin_bars()`: 500 synthetic daily bars from 2020-01-01 | 17 trades, win rate 0.4117647058823529, total return 19.660598754634208 %, max drawdown −2.199281353469318 %, expectancy 1.102, Sharpe 2.273, 0 time exits | `backend/tests/test_backtest_time_exit.py::test_no_hold_matches_pre_h2_trades[mean_reversion_bb]` |
| 3 | `mean_reversion_rsi`, Bullish, commission 0.002, no hold limit | Same `_pin_bars()` fixture | 8 trades, win rate 1.0, total return 29.57626744794728 %, expectancy 3.299, Sharpe 4.142, 0 time exits | `backend/tests/test_backtest_time_exit.py::test_no_hold_matches_pre_h2_trades[mean_reversion_rsi]` |
| 4 | Long call: stock 185, strike 190, 30 days to expiry, premium 5.20, delta 0.40, stop-line (invalidation) 176, trend score 70, first target +20 %, Swing, seed 42 | Seeded simulation, no candles | Stock price needed for the first target: 189.28 (±0.05) | `backend/tests/test_barrier_race.py::test_stage_one_target_stock_price_is_pinned` |
| 5 | Same call as row 4 but 365 days to expiry | Same | Stock price needed for the first target: 186.51 (±0.05), lower than row 4 | same test as row 4 |
| 6 | Same call as row 4, premium stop 60 % | Seeded simulation | Stock stop 176.00, premium stop 2.08 (5.20 × 0.40), 2000 simulated paths | `backend/tests/test_barrier_race.py::test_echoed_barriers_match_the_inputs` |
| 7 | Trend score, Swing, Bullish, price counts for 100 points and slope and ADX weights set to 0 | 60 synthetic bars, seed 42, uptrend, then downtrend | Uptrend scores 100, downtrend scores 0 | `backend/tests/test_trend_scoring.py::test_additive_weights_all_in_price` |
| 8 | Trend score, Swing, Bullish, crossover method | 260 synthetic bars, seed 42, uptrend | PASS, score 90 | `backend/tests/test_trend_scoring.py::test_crossover_fast_above_slow_rising_gives_pass` |
| 9 | Same as row 8 | 260 synthetic bars, seed 42, downtrend | REJECT, score 10 | `backend/tests/test_trend_scoring.py::test_crossover_fast_below_slow_gives_reject` |
| 10 | Bearish put ladder: stock 100, strike 100, 45 days, premium 5, premium stop 60 %, stop-line 125, asked target 50 (or 40) | No data, pure calculation | Plan target capped at 55, final rung stock price 10, target source `capped`, stock stop loss 2 | `backend/tests/test_area3_plan_consistency.py::test_ladder_bearish_cap_applies_to_round_trip` |
| 11 | Standard chart-alert indicators (EMA 20/9/50, SMA 20/50, RSI, ATR, Bollinger, VWAP, volume, close), Python 3.11 only | 40 weekdays of hourly bars from 2025-03-03, random seed 3 | Fingerprint (SHA-256, after the test sets aside the first EMA value on purpose) `44eb35e07f3080defb457e052ba76c030b5c0a30917ad7551d9dacc768486b6d` | `backend/tests/test_composite_momentum_match.py::test_standard_rule_indicators_unchanged_except_ema_seed_bar` |
| 12 | Strike text in a contract id | Table `backend/tests/fixtures/strike_format_golden.json` (for example 185 reads `185`, never `185.0`; 22.5 reads `22.5`) | Backend and frontend print the identical text for every row | `backend/tests/test_strike.py::test_format_strike_matches_the_golden_text` and `frontend/lib/__tests__/strikeFormatGolden.test.ts` |
| 13 | Cost per trade leg, fee 0.002 plus slippage 0.003 | Costs block as given in the test | Backtest commission 0.005. With no costs block: 0.002 | `backend/tests/test_stock_scan_backtest_commission.py::test_backtest_commission_uses_walk_forward_commission_for` and `::test_backtest_commission_defaults_when_costs_block_empty` |

Rows 2 and 3 come from the code before the time exit was added, and must keep matching. Row 11 is a fingerprint, not a single readable number.

## How the grilling skills use this

`/grill-with-docs` must not end until the plan has acceptance criteria and known-answer examples in the formats above, written in this file (if they are general rules or reusable cases) or in the spec being drafted (if they belong to that one piece of work), and every number in them comes from Kenneth or from a test already in the repo. `/to-spec` copies those criteria and known answers into the issue word for word, with their test names, so the ticket's tests start from them.
