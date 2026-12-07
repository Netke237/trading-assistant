# Per-horizon tuning report (STOCKS-HORIZON-T1)

- git commit: d15620d8bcf47d130d6341667441ad6ad22e7c15
- data range: 2009-11-20 .. 2026-11-13
- sample: 110 symbols, liquidity-selected (dollar volume), equal count per sector; per sector 10
- universe: trade universe 497 symbols (S&P 500 + NDX 100 minus both exclusion scopes); fire-rate universe 511 symbols (minus the scan scope only: evidence-scope symbols add fires, never trades)
- cost model: 0.05% per leg (selection and the adoption bar); stress 0.2% per leg (reported). The live Step-6 backtest gate keeps its own costs.
- runtime: 42 s total; projected 0.00 h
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
| mean_reversion_bb | Bearish | Swing | bb_period=10, bb_std=2.5, trend_sma=100, stop_atr_mult=0.5 | 2146 | 110 | -0.259 | [-0.394, -0.117] | -0.559 | [-0.695, -0.417] | 9205 | 495 | -0.353 | [-0.416, -0.286] | -0.654 | [-0.717, -0.586] | -0.464 | -0.765 | 698 | -0.325 | -0.625 | 2025-11-13 .. 2026-10-15 | 2.443 | 2.666 | 4.663 | 53 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |
| mean_reversion_bb | Bearish | Position | bb_period=20, bb_std=2.0, trend_sma=100, stop_atr_mult=0.5 | 1709 | 109 | -0.718 | [-0.920, -0.525] | -1.019 | [-1.221, -0.826] | 7840 | 495 | -0.681 | [-0.777, -0.587] | -0.982 | [-1.078, -0.888] | -0.611 | -0.912 | 993 | -0.362 | -0.663 | 2025-11-13 .. 2026-09-15 | 5.078 | 5.527 | 9.615 | 53 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |
| mean_reversion_bb | Bearish | Quarterly | bb_period=30, bb_std=2.0, trend_sma=100, stop_atr_mult=1.0 | 954 | 107 | -0.801 | [-1.166, -0.465] | -1.102 | [-1.467, -0.765] | 4309 | 492 | -0.821 | [-1.000, -0.641] | -1.122 | [-1.301, -0.942] | -0.265 | -0.565 | 511 | -0.151 | -0.451 | 2025-11-13 .. 2026-08-31 | 2.804 | 3.100 | 5.504 | 40 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |
| mean_reversion_bb | Bearish | SemiAnnual | bb_period=50, bb_std=2.0, trend_sma=200, stop_atr_mult=1.5 | 207 | 91 | -1.004 | [-1.969, -0.175] | -1.305 | [-2.271, -0.475] | 807 | 351 | -1.132 | [-1.624, -0.643] | -1.433 | [-1.927, -0.943] | -1.504 | -1.806 | 166 | -0.720 | -1.021 | 2025-11-13 .. 2026-07-17 | 1.046 | 1.135 | 2.052 | 19 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |
| mean_reversion_bb | Bearish | Annual | - | 0 | 0 | - | - | - | - | 0 | 0 | - | - | - | - | - | - | 0 | - | - | - | - | - | - | 12 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy, min_oos_trades, min_symbols, fire_rate |

## Chance count (bullish cells only)

- bullish cells passed: 0 of 0
- expected by chance: 0
- expected by chance ~= n_bullish_cells_evaluated x 0.025 x 0.5 = 0 x 0.025 x 0.5 = 0 (one-sided CI miss under no edge x an independent held-out coin flip; an approximation: cells share symbols and periods, so they are not independent)
