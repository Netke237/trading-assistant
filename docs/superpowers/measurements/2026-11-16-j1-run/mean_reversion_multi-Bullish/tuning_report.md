# Per-horizon tuning report (STOCKS-HORIZON-T1)

- git commit: d15620d8bcf47d130d6341667441ad6ad22e7c15
- data range: 2009-11-20 .. 2026-11-13
- sample: 110 symbols, liquidity-selected (dollar volume), equal count per sector; per sector 10
- universe: trade universe 497 symbols (S&P 500 + NDX 100 minus both exclusion scopes); fire-rate universe 511 symbols (minus the scan scope only: evidence-scope symbols add fires, never trades)
- cost model: 0.05% per leg (selection and the adoption bar); stress 0.2% per leg (reported). The live Step-6 backtest gate keeps its own costs.
- runtime: 38 s total; projected 0.00 h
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
| mean_reversion_multi | Bullish | Swing | - | 0 | 0 | - | - | - | - | 0 | 0 | - | - | - | - | - | - | 0 | - | - | - | - | - | - | 53 | no | fails | oos_ci_lower, heldout_expectancy, min_oos_trades, min_symbols, fire_rate |
| mean_reversion_multi | Bullish | Position | - | 0 | 0 | - | - | - | - | 0 | 0 | - | - | - | - | - | - | 0 | - | - | - | - | - | - | 53 | no | fails | oos_ci_lower, heldout_expectancy, min_oos_trades, min_symbols, fire_rate |
| mean_reversion_multi | Bullish | Quarterly | min_confirmations=2, mean_reversion_vwap_daily.vwap_lookback=50, mean_reversion_vwap_daily.vwap_deviation_pct=0.03, mean_reversion_rsi.rsi_oversold=40, mean_reversion_bb.bb_std=2.0 | 870 | 108 | 0.030 | [-0.269, 0.338] | -0.270 | [-0.568, 0.037] | 3797 | 492 | 0.231 | [0.073, 0.391] | -0.069 | [-0.227, 0.090] | 0.687 | 0.386 | 192 | 0.271 | -0.030 | 2025-11-13 .. 2026-08-31 | 1.806 | 1.947 | 1.710 | 40 | no | passes | - |
| mean_reversion_multi | Bullish | SemiAnnual | min_confirmations=2, mean_reversion_vwap_daily.vwap_lookback=50, mean_reversion_vwap_daily.vwap_deviation_pct=0.03, mean_reversion_rsi.rsi_oversold=40, mean_reversion_bb.bb_std=2.0 | 799 | 108 | 0.144 | [-0.223, 0.521] | -0.156 | [-0.522, 0.220] | 3551 | 488 | 0.187 | [0.010, 0.350] | -0.114 | [-0.290, 0.049] | 0.689 | 0.387 | 170 | 0.211 | -0.089 | 2025-11-13 .. 2026-07-17 | 1.806 | 1.947 | 1.710 | 19 | no | passes | - |
| mean_reversion_multi | Bullish | Annual | min_confirmations=2, mean_reversion_vwap_daily.vwap_lookback=50, mean_reversion_vwap_daily.vwap_deviation_pct=0.03, mean_reversion_rsi.rsi_oversold=40, mean_reversion_bb.bb_std=2.0 | 575 | 107 | 0.441 | [-0.050, 0.966] | 0.140 | [-0.350, 0.664] | 2635 | 486 | 0.539 | [0.320, 0.752] | 0.238 | [0.020, 0.451] | 0.188 | -0.112 | 133 | 0.165 | -0.136 | 2025-11-13 .. 2026-04-13 | 1.806 | 1.947 | 1.710 | 12 | no | passes | - |

## Bearish cells (blocked (P0B))

| strategy | direction | horizon | final_params | sample_oos_trades | sample_oos_symbols | sample_oos_exp_cost | sample_oos_ci_cost | sample_oos_exp_stress | sample_oos_ci_stress | oos_trades | oos_symbols | oos_exp_cost | oos_ci_cost | oos_exp_stress | oos_ci_stress | sample_heldout_exp_cost | sample_heldout_exp_stress | heldout_trades | heldout_exp_cost | heldout_exp_stress | heldout_entry_span | fire_rate_scaled | fire_rate_full_wf | fire_rate_full_heldout | folds | thin | verdict | failed_criteria |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|

## Chance count (bullish cells only)

- bullish cells passed: 3 of 5
- expected by chance: 0.0625
- expected by chance ~= n_bullish_cells_evaluated x 0.025 x 0.5 = 5 x 0.025 x 0.5 = 0.0625 (one-sided CI miss under no edge x an independent held-out coin flip; an approximation: cells share symbols and periods, so they are not independent)
