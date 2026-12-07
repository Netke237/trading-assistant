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
| breakout_base | Bullish | Swing | base_lookback=20, atr_tight_max=3.5, volume_mult=1.1, measured_move_mult=1.0 | 2384 | 110 | 0.136 | [-0.003, 0.280] | -0.165 | [-0.303, -0.021] | 10848 | 496 | -0.012 | [-0.078, 0.049] | -0.312 | [-0.378, -0.251] | 0.597 | 0.296 | 488 | 0.456 | 0.155 | 2025-11-13 .. 2026-10-15 | 2.893 | 2.981 | 2.976 | 53 | no | fails | oos_ci_lower |
| breakout_base | Bullish | Position | base_lookback=30, atr_tight_max=4.0, volume_mult=1.1, measured_move_mult=1.5 | 1282 | 110 | 0.612 | [0.334, 0.924] | 0.310 | [0.034, 0.622] | 5814 | 495 | 0.238 | [0.122, 0.355] | -0.062 | [-0.179, 0.055] | 1.409 | 1.107 | 276 | -0.018 | -0.318 | 2025-11-13 .. 2026-09-15 | 1.577 | 1.641 | 1.853 | 53 | no | fails | heldout_expectancy |
| breakout_base | Bullish | Quarterly | base_lookback=30, atr_tight_max=4.0, volume_mult=1.3, measured_move_mult=2.0 | 939 | 110 | 0.837 | [0.381, 1.353] | 0.536 | [0.080, 1.051] | 4303 | 495 | 0.268 | [0.095, 0.441] | -0.032 | [-0.205, 0.140] | 1.155 | 0.853 | 189 | -0.040 | -0.340 | 2025-11-13 .. 2026-08-31 | 1.096 | 1.172 | 1.274 | 40 | no | fails | heldout_expectancy |
| breakout_base | Bullish | SemiAnnual | base_lookback=30, atr_tight_max=4.0, volume_mult=1.3, measured_move_mult=3.0 | 834 | 108 | 1.076 | [0.521, 1.645] | 0.774 | [0.220, 1.342] | 3868 | 491 | 0.571 | [0.352, 0.787] | 0.270 | [0.052, 0.485] | 1.133 | 0.831 | 156 | 0.308 | 0.008 | 2025-11-13 .. 2026-07-17 | 1.096 | 1.172 | 1.274 | 19 | no | passes | - |
| breakout_base | Bullish | Annual | base_lookback=40, atr_tight_max=5.0, volume_mult=1.3, measured_move_mult=4.0 | 572 | 108 | 0.723 | [-0.009, 1.426] | 0.421 | [-0.309, 1.124] | 2599 | 487 | 0.348 | [0.014, 0.683] | 0.047 | [-0.286, 0.382] | 1.338 | 1.035 | 148 | 1.284 | 0.982 | 2025-11-13 .. 2026-04-13 | 1.376 | 1.551 | 1.758 | 12 | no | passes | - |

## Bearish cells (blocked (P0B))

| strategy | direction | horizon | final_params | sample_oos_trades | sample_oos_symbols | sample_oos_exp_cost | sample_oos_ci_cost | sample_oos_exp_stress | sample_oos_ci_stress | oos_trades | oos_symbols | oos_exp_cost | oos_ci_cost | oos_exp_stress | oos_ci_stress | sample_heldout_exp_cost | sample_heldout_exp_stress | heldout_trades | heldout_exp_cost | heldout_exp_stress | heldout_entry_span | fire_rate_scaled | fire_rate_full_wf | fire_rate_full_heldout | folds | thin | verdict | failed_criteria |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|

## Chance count (bullish cells only)

- bullish cells passed: 2 of 5
- expected by chance: 0.0625
- expected by chance ~= n_bullish_cells_evaluated x 0.025 x 0.5 = 5 x 0.025 x 0.5 = 0.0625 (one-sided CI miss under no edge x an independent held-out coin flip; an approximation: cells share symbols and periods, so they are not independent)
