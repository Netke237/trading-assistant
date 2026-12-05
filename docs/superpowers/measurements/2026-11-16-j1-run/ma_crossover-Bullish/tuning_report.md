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
| ma_crossover | Bullish | Swing | fast=20, slow=50, lookback=10, atr_target_mult=3.0 | 5833 | 110 | 0.546 | [0.427, 0.665] | 0.245 | [0.126, 0.364] | 26152 | 496 | 0.458 | [0.397, 0.516] | 0.158 | [0.097, 0.215] | 0.585 | 0.284 | 1757 | 0.300 | -0.000 | 2025-11-13 .. 2026-10-15 | 41.107 | 44.599 | 51.734 | 53 | no | passes | - |
| ma_crossover | Bullish | Position | fast=20, slow=50, lookback=5, atr_target_mult=4.0 | 3241 | 110 | 0.967 | [0.759, 1.177] | 0.665 | [0.457, 0.875] | 14429 | 496 | 0.790 | [0.676, 0.900] | 0.488 | [0.375, 0.598] | 1.003 | 0.702 | 1150 | 1.112 | 0.810 | 2025-11-13 .. 2026-09-15 | 20.051 | 21.718 | 25.099 | 53 | no | passes | - |
| ma_crossover | Bullish | Quarterly | fast=50, slow=150, lookback=5, atr_target_mult=5.0 | 1677 | 110 | 1.027 | [0.627, 1.403] | 0.725 | [0.326, 1.101] | 7553 | 496 | 0.900 | [0.713, 1.087] | 0.599 | [0.412, 0.786] | -0.616 | -0.915 | 399 | 0.420 | 0.119 | 2025-11-13 .. 2026-08-31 | 7.088 | 7.815 | 8.627 | 40 | no | passes | - |
| ma_crossover | Bullish | SemiAnnual | fast=50, slow=200, lookback=10, atr_target_mult=8.0 | 1450 | 110 | 1.676 | [1.115, 2.266] | 1.373 | [0.813, 1.962] | 6458 | 495 | 1.772 | [1.510, 2.026] | 1.469 | [1.208, 1.723] | 1.327 | 1.025 | 274 | 1.074 | 0.772 | 2025-11-13 .. 2026-07-17 | 11.500 | 12.610 | 13.667 | 19 | no | passes | - |
| ma_crossover | Bullish | Annual | fast=100, slow=300, lookback=20, atr_target_mult=10.0 | 682 | 107 | 2.554 | [1.551, 3.571] | 2.250 | [1.249, 3.265] | 3081 | 491 | 3.453 | [2.965, 3.949] | 3.148 | [2.661, 3.643] | 8.017 | 7.705 | 120 | 4.483 | 4.177 | 2025-11-13 .. 2026-04-13 | 11.584 | 12.928 | 15.460 | 12 | no | passes | - |

## Bearish cells (blocked (P0B))

| strategy | direction | horizon | final_params | sample_oos_trades | sample_oos_symbols | sample_oos_exp_cost | sample_oos_ci_cost | sample_oos_exp_stress | sample_oos_ci_stress | oos_trades | oos_symbols | oos_exp_cost | oos_ci_cost | oos_exp_stress | oos_ci_stress | sample_heldout_exp_cost | sample_heldout_exp_stress | heldout_trades | heldout_exp_cost | heldout_exp_stress | heldout_entry_span | fire_rate_scaled | fire_rate_full_wf | fire_rate_full_heldout | folds | thin | verdict | failed_criteria |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|

## Chance count (bullish cells only)

- bullish cells passed: 5 of 5
- expected by chance: 0.0625
- expected by chance ~= n_bullish_cells_evaluated x 0.025 x 0.5 = 5 x 0.025 x 0.5 = 0.0625 (one-sided CI miss under no edge x an independent held-out coin flip; an approximation: cells share symbols and periods, so they are not independent)
