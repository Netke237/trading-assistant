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
| pullback_ema | Bullish | Swing | ema_period=35, trend_ema=50, atr_stop_mult=2.0, exit_swing_lookback=20, tolerance=0.02 | 10379 | 110 | 0.146 | [0.075, 0.217] | -0.154 | [-0.225, -0.084] | 47492 | 496 | 0.182 | [0.151, 0.211] | -0.118 | [-0.149, -0.090] | -0.262 | -0.562 | 1534 | -0.020 | -0.320 | 2025-11-13 .. 2026-10-15 | 23.021 | 24.485 | 15.873 | 53 | no | fails | heldout_expectancy |
| pullback_ema | Bullish | Position | ema_period=50, trend_ema=100, atr_stop_mult=2.5, exit_swing_lookback=30, tolerance=0.03 | 9086 | 110 | 0.329 | [0.213, 0.433] | 0.029 | [-0.088, 0.132] | 41485 | 496 | 0.413 | [0.366, 0.459] | 0.112 | [0.065, 0.158] | 0.172 | -0.128 | 1332 | 0.324 | 0.023 | 2025-11-13 .. 2026-09-15 | 32.848 | 34.794 | 23.603 | 53 | no | passes | - |
| pullback_ema | Bullish | Quarterly | ema_period=100, trend_ema=150, atr_stop_mult=3.0, exit_swing_lookback=50, tolerance=0.04 | 6029 | 110 | 0.583 | [0.408, 0.759] | 0.282 | [0.107, 0.457] | 26659 | 496 | 0.757 | [0.679, 0.839] | 0.456 | [0.377, 0.537] | 1.260 | 0.958 | 884 | 0.946 | 0.644 | 2025-11-13 .. 2026-08-31 | 25.754 | 26.626 | 19.091 | 40 | no | passes | - |
| pullback_ema | Bullish | SemiAnnual | ema_period=100, trend_ema=150, atr_stop_mult=4.0, exit_swing_lookback=100, tolerance=0.04 | 4004 | 110 | 1.096 | [0.830, 1.347] | 0.794 | [0.529, 1.045] | 17505 | 496 | 1.399 | [1.279, 1.519] | 1.097 | [0.977, 1.216] | 2.675 | 2.371 | 633 | 2.626 | 2.322 | 2025-11-13 .. 2026-07-17 | 25.754 | 26.626 | 19.091 | 19 | no | passes | - |
| pullback_ema | Bullish | Annual | ema_period=150, trend_ema=200, atr_stop_mult=5.0, exit_swing_lookback=150, tolerance=0.06 | 3138 | 109 | 1.500 | [1.151, 1.824] | 1.198 | [0.849, 1.521] | 14184 | 494 | 1.770 | [1.605, 1.938] | 1.467 | [1.302, 1.635] | 3.484 | 3.178 | 382 | 3.194 | 2.889 | 2025-11-13 .. 2026-04-13 | 29.779 | 30.961 | 21.024 | 12 | no | passes | - |

## Bearish cells (blocked (P0B))

| strategy | direction | horizon | final_params | sample_oos_trades | sample_oos_symbols | sample_oos_exp_cost | sample_oos_ci_cost | sample_oos_exp_stress | sample_oos_ci_stress | oos_trades | oos_symbols | oos_exp_cost | oos_ci_cost | oos_exp_stress | oos_ci_stress | sample_heldout_exp_cost | sample_heldout_exp_stress | heldout_trades | heldout_exp_cost | heldout_exp_stress | heldout_entry_span | fire_rate_scaled | fire_rate_full_wf | fire_rate_full_heldout | folds | thin | verdict | failed_criteria |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|

## Chance count (bullish cells only)

- bullish cells passed: 4 of 5
- expected by chance: 0.0625
- expected by chance ~= n_bullish_cells_evaluated x 0.025 x 0.5 = 5 x 0.025 x 0.5 = 0.0625 (one-sided CI miss under no edge x an independent held-out coin flip; an approximation: cells share symbols and periods, so they are not independent)
