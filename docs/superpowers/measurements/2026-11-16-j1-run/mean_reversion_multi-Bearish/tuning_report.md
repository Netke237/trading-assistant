# Per-horizon tuning report (STOCKS-HORIZON-T1)

- git commit: d15620d8bcf47d130d6341667441ad6ad22e7c15
- data range: 2009-11-20 .. 2026-11-13
- sample: 110 symbols, liquidity-selected (dollar volume), equal count per sector; per sector 10
- universe: trade universe 497 symbols (S&P 500 + NDX 100 minus both exclusion scopes); fire-rate universe 511 symbols (minus the scan scope only: evidence-scope symbols add fires, never trades)
- cost model: 0.05% per leg (selection and the adoption bar); stress 0.2% per leg (reported). The live Step-6 backtest gate keeps its own costs.
- runtime: 28 s total; projected 0.00 h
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
| mean_reversion_multi | Bearish | Swing | - | 0 | 0 | - | - | - | - | 0 | 0 | - | - | - | - | - | - | 0 | - | - | - | - | - | - | 53 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy, min_oos_trades, min_symbols, fire_rate |
| mean_reversion_multi | Bearish | Position | - | 0 | 0 | - | - | - | - | 0 | 0 | - | - | - | - | - | - | 0 | - | - | - | - | - | - | 53 | no | blocked (P0B) | oos_ci_lower, heldout_expectancy, min_oos_trades, min_symbols, fire_rate |
| mean_reversion_multi | Bearish | Quarterly | min_confirmations=2, mean_reversion_vwap_daily.vwap_lookback=50, mean_reversion_vwap_daily.vwap_deviation_pct=0.03, mean_reversion_rsi.rsi_overbought=60, mean_reversion_bb.bb_std=2.0 | 118 | 71 | -1.207 | [-2.058, -0.326] | -1.509 | [-2.361, -0.626] | 531 | 314 | -1.196 | [-1.594, -0.790] | -1.498 | [-1.896, -1.091] | 0.497 | 0.198 | 177 | 0.284 | -0.015 | 2025-11-13 .. 2026-08-31 | 0.755 | 0.814 | 1.452 | 40 | no | blocked (P0B) | oos_ci_lower |
| mean_reversion_multi | Bearish | SemiAnnual | min_confirmations=2, mean_reversion_vwap_daily.vwap_lookback=50, mean_reversion_vwap_daily.vwap_deviation_pct=0.03, mean_reversion_rsi.rsi_overbought=60, mean_reversion_bb.bb_std=2.0 | 186 | 84 | -0.096 | [-1.043, 1.005] | -0.396 | [-1.344, 0.706] | 857 | 386 | -0.559 | [-0.941, -0.170] | -0.859 | [-1.242, -0.470] | -0.282 | -0.583 | 152 | 0.233 | -0.066 | 2025-11-13 .. 2026-07-17 | 0.755 | 0.814 | 1.452 | 19 | no | blocked (P0B) | oos_ci_lower |
| mean_reversion_multi | Bearish | Annual | min_confirmations=2, mean_reversion_vwap_daily.vwap_lookback=50, mean_reversion_vwap_daily.vwap_deviation_pct=0.03, mean_reversion_rsi.rsi_overbought=60, mean_reversion_bb.bb_std=2.0 | 211 | 82 | -0.309 | [-1.075, 0.531] | -0.609 | [-1.376, 0.232] | 880 | 369 | -0.319 | [-0.665, 0.037] | -0.620 | [-0.966, -0.263] | -1.734 | -2.036 | 86 | 0.067 | -0.233 | 2025-11-13 .. 2026-04-13 | 0.755 | 0.814 | 1.452 | 12 | no | blocked (P0B) | oos_ci_lower |

## Chance count (bullish cells only)

- bullish cells passed: 0 of 0
- expected by chance: 0
- expected by chance ~= n_bullish_cells_evaluated x 0.025 x 0.5 = 0 x 0.025 x 0.5 = 0 (one-sided CI miss under no edge x an independent held-out coin flip; an approximation: cells share symbols and periods, so they are not independent)
