# Per-horizon tuning report (STOCKS-HORIZON-T1)

- git commit: d15620d8bcf47d130d6341667441ad6ad22e7c15
- data range: 2009-11-20 .. 2026-11-13
- sample: 110 symbols, liquidity-selected (dollar volume), equal count per sector; per sector 10
- universe: trade universe 497 symbols (S&P 500 + NDX 100 minus both exclusion scopes); fire-rate universe 511 symbols (minus the scan scope only: evidence-scope symbols add fires, never trades)
- cost model: 0.05% per leg (selection and the adoption bar); stress 0.2% per leg (reported). The live Step-6 backtest gate keeps its own costs.
- runtime: 33 s total; projected 0.00 h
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
| pullback_ema | Bearish | Swing | ema_period=10, trend_ema=50, atr_stop_mult=1.0, exit_swing_lookback=20, tolerance=0.04 | 5539 | 110 | -0.633 | [-0.744, -0.523] | -0.934 | [-1.045, -0.823] | 25048 | 495 | -0.646 | [-0.694, -0.597] | -0.947 | [-0.995, -0.898] | -0.437 | -0.738 | 3770 | -0.278 | -0.578 | 2025-11-13 .. 2026-10-15 | 29.926 | 34.855 | 43.190 | 53 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |
| pullback_ema | Bearish | Position | ema_period=20, trend_ema=200, atr_stop_mult=1.5, exit_swing_lookback=20, tolerance=0.06 | 3834 | 110 | -1.256 | [-1.456, -1.068] | -1.558 | [-1.758, -1.370] | 17058 | 495 | -1.291 | [-1.386, -1.191] | -1.593 | [-1.688, -1.493] | -0.976 | -1.277 | 1826 | -0.839 | -1.140 | 2025-11-13 .. 2026-09-15 | 22.834 | 26.664 | 34.238 | 53 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |
| pullback_ema | Bearish | Quarterly | ema_period=100, trend_ema=200, atr_stop_mult=3.0, exit_swing_lookback=30, tolerance=0.04 | 2443 | 108 | -1.343 | [-1.661, -1.025] | -1.645 | [-1.963, -1.327] | 11109 | 494 | -1.442 | [-1.582, -1.309] | -1.744 | [-1.884, -1.611] | -1.955 | -2.257 | 539 | -1.671 | -1.974 | 2025-11-13 .. 2026-08-31 | 8.215 | 9.116 | 10.540 | 40 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |
| pullback_ema | Bearish | SemiAnnual | ema_period=100, trend_ema=150, atr_stop_mult=2.5, exit_swing_lookback=50, tolerance=0.04 | 1854 | 108 | -1.849 | [-2.370, -1.374] | -2.152 | [-2.673, -1.676] | 8180 | 493 | -2.157 | [-2.366, -1.950] | -2.460 | [-2.669, -2.253] | -2.701 | -3.004 | 458 | -2.219 | -2.522 | 2025-11-13 .. 2026-07-17 | 9.402 | 10.253 | 10.976 | 19 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |
| pullback_ema | Bearish | Annual | ema_period=50, trend_ema=200, atr_stop_mult=3.0, exit_swing_lookback=100, tolerance=0.1 | 1669 | 108 | -3.350 | [-3.937, -2.766] | -3.655 | [-4.242, -3.070] | 7280 | 492 | -4.034 | [-4.333, -3.739] | -4.340 | [-4.639, -4.045] | -1.620 | -1.922 | 680 | -1.861 | -2.163 | 2025-11-13 .. 2026-04-13 | 24.714 | 28.834 | 36.909 | 12 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy |

## Chance count (bullish cells only)

- bullish cells passed: 0 of 0
- expected by chance: 0
- expected by chance ~= n_bullish_cells_evaluated x 0.025 x 0.5 = 0 x 0.025 x 0.5 = 0 (one-sided CI miss under no edge x an independent held-out coin flip; an approximation: cells share symbols and periods, so they are not independent)
