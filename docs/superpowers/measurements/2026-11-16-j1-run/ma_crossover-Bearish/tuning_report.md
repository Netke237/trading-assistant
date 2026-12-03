# Per-horizon tuning report (STOCKS-HORIZON-T1)

- git commit: d15620d8bcf47d130d6341667441ad6ad22e7c15
- data range: 2009-11-20 .. 2026-11-13
- sample: 110 symbols, liquidity-selected (dollar volume), equal count per sector; per sector 10
- universe: trade universe 497 symbols (S&P 500 + NDX 100 minus both exclusion scopes); fire-rate universe 511 symbols (minus the scan scope only: evidence-scope symbols add fires, never trades)
- cost model: 0.05% per leg (selection and the adoption bar); stress 0.2% per leg (reported). The live Step-6 backtest gate keeps its own costs.
- runtime: 26 s total; projected 0.00 h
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
| ma_crossover | Bearish | Swing | fast=5, slow=30, lookback=3, atr_target_mult=1.5 | 6975 | 110 | -0.593 | [-0.699, -0.492] | -0.894 | [-1.000, -0.792] | 31605 | 496 | -0.647 | [-0.697, -0.596] | -0.948 | [-0.998, -0.897] | -0.126 | -0.426 | 2851 | -0.263 | -0.563 | 2025-11-13 .. 2026-10-15 | 26.920 | 29.628 | 30.710 | 53 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |
| ma_crossover | Bearish | Position | fast=10, slow=100, lookback=5, atr_target_mult=2.0 | 3473 | 110 | -0.996 | [-1.227, -0.754] | -1.297 | [-1.529, -1.055] | 15451 | 495 | -0.920 | [-1.037, -0.810] | -1.221 | [-1.339, -1.111] | -0.691 | -0.991 | 1044 | -0.555 | -0.856 | 2025-11-13 .. 2026-09-15 | 16.423 | 17.925 | 19.909 | 53 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |
| ma_crossover | Bearish | Quarterly | fast=50, slow=200, lookback=5, atr_target_mult=3.0 | 2072 | 110 | -2.158 | [-2.505, -1.807] | -2.461 | [-2.808, -2.110] | 9268 | 495 | -2.245 | [-2.428, -2.063] | -2.549 | [-2.732, -2.366] | -1.504 | -1.806 | 277 | -2.665 | -2.969 | 2025-11-13 .. 2026-08-31 | 5.372 | 6.157 | 7.302 | 40 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |
| ma_crossover | Bearish | SemiAnnual | fast=30, slow=200, lookback=10, atr_target_mult=4.0 | 1776 | 109 | -2.518 | [-2.950, -2.055] | -2.821 | [-3.254, -2.357] | 7804 | 494 | -2.811 | [-3.042, -2.572] | -3.115 | [-3.346, -2.875] | -3.063 | -3.368 | 413 | -2.596 | -2.900 | 2025-11-13 .. 2026-07-17 | 13.169 | 14.686 | 17.552 | 19 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |
| ma_crossover | Bearish | Annual | fast=50, slow=200, lookback=20, atr_target_mult=6.0 | 951 | 108 | -3.394 | [-4.173, -2.653] | -3.699 | [-4.479, -2.956] | 4403 | 493 | -3.576 | [-3.946, -3.205] | -3.881 | [-4.252, -3.510] | -3.272 | -3.577 | 266 | -4.173 | -4.480 | 2025-11-13 .. 2026-04-13 | 19.336 | 22.142 | 26.254 | 12 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |

## Chance count (bullish cells only)

- bullish cells passed: 0 of 0
- expected by chance: 0
- expected by chance ~= n_bullish_cells_evaluated x 0.025 x 0.5 = 0 x 0.025 x 0.5 = 0 (one-sided CI miss under no edge x an independent held-out coin flip; an approximation: cells share symbols and periods, so they are not independent)
