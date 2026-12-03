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
| breakout_base | Bearish | Swing | base_lookback=20, atr_tight_max=4.0, volume_mult=1.5, measured_move_mult=1.0 | 2764 | 110 | -0.231 | [-0.328, -0.118] | -0.532 | [-0.628, -0.418] | 12161 | 496 | -0.281 | [-0.335, -0.224] | -0.581 | [-0.636, -0.524] | -0.623 | -0.924 | 519 | -0.288 | -0.588 | 2025-11-13 .. 2026-10-15 | 2.664 | 2.909 | 2.869 | 53 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |
| breakout_base | Bearish | Position | base_lookback=15, atr_tight_max=3.0, volume_mult=1.1, measured_move_mult=0.75 | 1333 | 110 | -0.564 | [-0.743, -0.372] | -0.865 | [-1.044, -0.672] | 5587 | 495 | -0.532 | [-0.632, -0.434] | -0.832 | [-0.933, -0.735] | -0.420 | -0.720 | 397 | -0.536 | -0.837 | 2025-11-13 .. 2026-09-15 | 2.115 | 2.252 | 2.472 | 53 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |
| breakout_base | Bearish | Quarterly | base_lookback=40, atr_tight_max=4.5, volume_mult=1.5, measured_move_mult=1.0 | 1040 | 110 | -0.657 | [-0.914, -0.386] | -0.958 | [-1.216, -0.686] | 4693 | 494 | -0.820 | [-0.959, -0.689] | -1.121 | [-1.261, -0.990] | -1.633 | -1.935 | 120 | -0.282 | -0.582 | 2025-11-13 .. 2026-08-31 | 0.712 | 0.747 | 0.742 | 40 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |
| breakout_base | Bearish | SemiAnnual | base_lookback=40, atr_tight_max=4.5, volume_mult=1.3, measured_move_mult=1.5 | 900 | 109 | -0.802 | [-1.064, -0.539] | -1.103 | [-1.365, -0.840] | 3816 | 492 | -0.902 | [-1.037, -0.760] | -1.203 | [-1.339, -1.061] | -2.463 | -2.766 | 139 | -1.069 | -1.370 | 2025-11-13 .. 2026-07-17 | 0.980 | 0.992 | 0.940 | 19 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |
| breakout_base | Bearish | Annual | base_lookback=40, atr_tight_max=5.0, volume_mult=1.1, measured_move_mult=2.0 | 974 | 110 | -0.958 | [-1.328, -0.558] | -1.259 | [-1.629, -0.858] | 4303 | 494 | -0.700 | [-0.903, -0.506] | -1.001 | [-1.204, -0.806] | -3.216 | -3.521 | 182 | -1.328 | -1.630 | 2025-11-13 .. 2026-04-13 | 2.150 | 2.245 | 2.127 | 12 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |

## Chance count (bullish cells only)

- bullish cells passed: 0 of 0
- expected by chance: 0
- expected by chance ~= n_bullish_cells_evaluated x 0.025 x 0.5 = 0 x 0.025 x 0.5 = 0 (one-sided CI miss under no edge x an independent held-out coin flip; an approximation: cells share symbols and periods, so they are not independent)
