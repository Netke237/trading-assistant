# Per-horizon tuning report (STOCKS-HORIZON-T1)

- git commit: d15620d8bcf47d130d6341667441ad6ad22e7c15
- data range: 2009-11-20 .. 2026-11-13
- sample: 110 symbols, liquidity-selected (dollar volume), equal count per sector; per sector 10
- universe: trade universe 497 symbols (S&P 500 + NDX 100 minus both exclusion scopes); fire-rate universe 511 symbols (minus the scan scope only: evidence-scope symbols add fires, never trades)
- cost model: 0.05% per leg (selection and the adoption bar); stress 0.2% per leg (reported). The live Step-6 backtest gate keeps its own costs.
- runtime: 25 s total; projected 0.00 h
- gates not applied (decision STOCKS-HORIZON-T1-DESIGN-2026-10-05): regime gate; regime filter; fundamentals; IV; earnings dates; confidence replay; min_stock_score; per-symbol backtest gate; pullback_ema current_price: live scans pass the live quote, the tuner uses the close
- current_price: live scans pass the live quote as `current_price` to pullback_ema; the tuner uses the close
- legacy Settings tuner has no time exit: Settings -> Strategy Tuning (strategy_param_optimizer.py / walk_forward.py) still runs without a hold.
- survivorship / bull-market label: the universe is today's constituents only (no delisted names), and the history is mostly a bull market; results overstate what a point-in-time universe would show.
- Annual window note: Annual tests 12 months < 2 x its 200-day hold (13.2 months), as decided; its held-out entry span is about 12 months - 214 days.
- breakout_setup / fibonacci_pullback are research only: fire rates count gated confirmed entry events at setup AND trigger, never raw scanner setups. Their scanner UI has no backtest, adoption, entry/exit integration or broker order bridge. Synthetic fixtures validate machinery only; historical evidence requires historical data.
- Nothing is written to `active:` (adoption is T2). Bearish cells are blocked (P0B).
- adoption bar (full-universe numbers, cost per leg): OOS cluster-bootstrap CI lower bound > 0; held-out net expectancy > 0; pooled OOS trades >= min_oos_trades; symbols with an OOS trade >= min_symbols; measured full-universe walk-forward fire rate >= the horizon floor.
- columns: `sample_*` = the sector sample (selection); unprefixed = the full-universe re-check; `*_cost` at 0.05%, `*_stress` at 0.2%; net expectancy in % per trade.

## Bullish cells

| strategy | direction | horizon | final_params | sample_oos_trades | sample_oos_symbols | sample_oos_exp_cost | sample_oos_ci_cost | sample_oos_exp_stress | sample_oos_ci_stress | oos_trades | oos_symbols | oos_exp_cost | oos_ci_cost | oos_exp_stress | oos_ci_stress | sample_heldout_exp_cost | sample_heldout_exp_stress | heldout_trades | heldout_exp_cost | heldout_exp_stress | heldout_entry_span | fire_rate_scaled | fire_rate_full_wf | fire_rate_full_heldout | folds | thin | verdict | failed_criteria |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|

## Bearish cells (blocked (P0B))

| strategy | direction | horizon | final_params | sample_oos_trades | sample_oos_symbols | sample_oos_exp_cost | sample_oos_ci_cost | sample_oos_exp_stress | sample_oos_ci_stress | oos_trades | oos_symbols | oos_exp_cost | oos_ci_cost | oos_exp_stress | oos_ci_stress | sample_heldout_exp_cost | sample_heldout_exp_stress | heldout_trades | heldout_exp_cost | heldout_exp_stress | heldout_entry_span | fire_rate_scaled | fire_rate_full_wf | fire_rate_full_heldout | folds | thin | verdict | failed_criteria |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| mean_reversion_rsi | Bearish | Swing | rsi_period=2, rsi_overbought=65, trend_sma=50, exit_sma_period=5 | 1759 | 110 | -0.390 | [-0.544, -0.229] | -0.691 | [-0.845, -0.529] | 8003 | 496 | -0.408 | [-0.481, -0.335] | -0.708 | [-0.781, -0.635] | -0.488 | -0.788 | 810 | -0.491 | -0.791 | 2025-11-13 .. 2026-10-15 | 3.404 | 3.688 | 4.603 | 53 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |
| mean_reversion_rsi | Bearish | Position | rsi_period=7, rsi_overbought=65, trend_sma=100, exit_sma_period=20 | 1436 | 109 | -0.518 | [-0.716, -0.337] | -0.819 | [-1.017, -0.638] | 6513 | 495 | -0.456 | [-0.546, -0.363] | -0.756 | [-0.847, -0.664] | -0.554 | -0.855 | 386 | -0.203 | -0.503 | 2025-11-13 .. 2026-09-15 | 1.947 | 2.207 | 3.194 | 53 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |
| mean_reversion_rsi | Bearish | Quarterly | rsi_period=14, rsi_overbought=60, trend_sma=200, exit_sma_period=20 | 360 | 99 | -0.933 | [-1.575, -0.309] | -1.234 | [-1.877, -0.610] | 1757 | 462 | -0.803 | [-1.012, -0.586] | -1.104 | [-1.313, -0.887] | 0.062 | -0.237 | 274 | -0.371 | -0.671 | 2025-11-13 .. 2026-08-31 | 1.498 | 1.671 | 2.702 | 40 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |
| mean_reversion_rsi | Bearish | SemiAnnual | rsi_period=14, rsi_overbought=60, trend_sma=200, exit_sma_period=100 | 552 | 103 | -0.800 | [-1.236, -0.361] | -1.101 | [-1.538, -0.661] | 2555 | 477 | -0.690 | [-0.864, -0.515] | -0.991 | [-1.165, -0.815] | 0.320 | 0.021 | 241 | 0.019 | -0.281 | 2025-11-13 .. 2026-07-17 | 1.498 | 1.671 | 2.702 | 19 | no | blocked (P0B) | oos_ci_lower |
| mean_reversion_rsi | Bearish | Annual | rsi_period=14, rsi_overbought=60, trend_sma=200, exit_sma_period=150 | 600 | 102 | -0.561 | [-1.014, -0.115] | -0.862 | [-1.316, -0.415] | 2815 | 478 | -0.549 | [-0.712, -0.374] | -0.849 | [-1.013, -0.674] | -0.164 | -0.464 | 132 | -0.497 | -0.798 | 2025-11-13 .. 2026-04-13 | 1.498 | 1.671 | 2.702 | 12 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |

## Chance count (bullish cells only)

- bullish cells passed: 0 of 0
- expected by chance: 0
- expected by chance ~= n_bullish_cells_evaluated x 0.025 x 0.5 = 0 x 0.025 x 0.5 = 0 (one-sided CI miss under no edge x an independent held-out coin flip; an approximation: cells share symbols and periods, so they are not independent)
