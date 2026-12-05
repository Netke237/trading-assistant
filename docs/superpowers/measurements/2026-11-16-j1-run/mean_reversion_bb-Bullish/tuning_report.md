# Per-horizon tuning report (STOCKS-HORIZON-T1)

- git commit: d15620d8bcf47d130d6341667441ad6ad22e7c15
- data range: 2009-11-20 .. 2026-11-13
- sample: 110 symbols, liquidity-selected (dollar volume), equal count per sector; per sector 10
- universe: trade universe 497 symbols (S&P 500 + NDX 100 minus both exclusion scopes); fire-rate universe 511 symbols (minus the scan scope only: evidence-scope symbols add fires, never trades)
- cost model: 0.05% per leg (selection and the adoption bar); stress 0.2% per leg (reported). The live Step-6 backtest gate keeps its own costs.
- runtime: 36 s total; projected 0.00 h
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
| mean_reversion_bb | Bullish | Swing | bb_period=20, bb_std=2.5, trend_sma=200, stop_atr_mult=1.0 | 2531 | 110 | -0.081 | [-0.217, 0.047] | -0.381 | [-0.517, -0.253] | 11687 | 495 | 0.035 | [-0.024, 0.094] | -0.265 | [-0.324, -0.206] | -0.737 | -1.036 | 395 | -0.527 | -0.826 | 2025-11-13 .. 2026-10-15 | 3.492 | 3.694 | 2.512 | 53 | no | fails | oos_ci_lower, heldout_expectancy |
| mean_reversion_bb | Bullish | Position | bb_period=30, bb_std=2.5, trend_sma=200, stop_atr_mult=1.5 | 2070 | 110 | 0.466 | [0.245, 0.698] | 0.165 | [-0.056, 0.397] | 9451 | 494 | 0.444 | [0.350, 0.536] | 0.143 | [0.049, 0.235] | 1.072 | 0.770 | 328 | 0.308 | 0.008 | 2025-11-13 .. 2026-09-15 | 3.997 | 4.426 | 2.861 | 53 | no | passes | - |
| mean_reversion_bb | Bullish | Quarterly | bb_period=50, bb_std=2.5, trend_sma=200, stop_atr_mult=2.0 | 1109 | 108 | 0.464 | [0.167, 0.787] | 0.164 | [-0.133, 0.485] | 5255 | 491 | 0.595 | [0.452, 0.735] | 0.294 | [0.151, 0.434] | 1.125 | 0.823 | 107 | 0.261 | -0.040 | 2025-11-13 .. 2026-08-31 | 1.526 | 1.691 | 1.226 | 40 | no | passes | - |
| mean_reversion_bb | Bullish | SemiAnnual | bb_period=50, bb_std=2.5, trend_sma=200, stop_atr_mult=3.0 | 774 | 108 | 0.846 | [0.390, 1.301] | 0.544 | [0.089, 0.999] | 3629 | 490 | 0.698 | [0.481, 0.923] | 0.397 | [0.180, 0.622] | 2.285 | 1.981 | 99 | 1.538 | 1.235 | 2025-11-13 .. 2026-07-17 | 1.526 | 1.691 | 1.226 | 19 | no | passes | - |
| mean_reversion_bb | Bullish | Annual | bb_period=100, bb_std=2.0, trend_sma=200, stop_atr_mult=4.0 | 10 | 10 | 2.042 | [-2.972, 6.141] | 1.739 | [-3.268, 5.832] | 52 | 51 | -1.189 | [-3.715, 1.129] | -1.487 | [-4.010, 0.827] | 6.343 | 6.034 | 13 | 5.103 | 4.795 | 2025-11-13 .. 2026-04-13 | 0.190 | 0.236 | 0.135 | 12 | no | fails | oos_ci_lower, min_oos_trades |

## Bearish cells (blocked (P0B))

| strategy | direction | horizon | final_params | sample_oos_trades | sample_oos_symbols | sample_oos_exp_cost | sample_oos_ci_cost | sample_oos_exp_stress | sample_oos_ci_stress | oos_trades | oos_symbols | oos_exp_cost | oos_ci_cost | oos_exp_stress | oos_ci_stress | sample_heldout_exp_cost | sample_heldout_exp_stress | heldout_trades | heldout_exp_cost | heldout_exp_stress | heldout_entry_span | fire_rate_scaled | fire_rate_full_wf | fire_rate_full_heldout | folds | thin | verdict | failed_criteria |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|

## Chance count (bullish cells only)

- bullish cells passed: 3 of 5
- expected by chance: 0.0625
- expected by chance ~= n_bullish_cells_evaluated x 0.025 x 0.5 = 5 x 0.025 x 0.5 = 0.0625 (one-sided CI miss under no edge x an independent held-out coin flip; an approximation: cells share symbols and periods, so they are not independent)
