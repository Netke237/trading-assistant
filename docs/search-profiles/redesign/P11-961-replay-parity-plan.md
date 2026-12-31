# P11.1 · #961 Lock replay conventions against historical baselines

[gemini] Slice plan for #875 / #961 (P11.1). Branch `board/trend-validation-p11-1-f419b0ae`, base `integration/trend-validation-875` at `2c91c8495`. Claim `TREND-VALIDATION-P11-1`. **Door: two-way.** Size M, complexity 4, P2.

## Authorization note

Native blocker `#960` (P10.2, mobile scan details) was removed per Kenneth's explicit instruction in session chat (`"Remove the block on 961 and proceed"`, 2026-12-31). In code, P11.1 touches no files modified by `#941`–`#960` or `integration/trend-validation-875`.

## Scope

Freeze deterministic parity fixtures and extend the replay/tuning regression suites with **zero production code changes** (`backend/app/**` untouched):

- Freeze historical baseline fixtures for:
  - `backend/app/services/strategy_backtest.py` (`run_strategy_backtest`, `run_strategy_backtest_trades`)
  - `backend/app/services/horizon_tuning/simulate.py` (`simulate_trades`, `bar_dates`)
  - `backend/app/services/walk_forward.py` (`build_folds`, `commission_for`, `slice_with_warmup`, `consensus`, `consistency`, `degradation_pct`, `_complexity_penalty`, `WARMUP_BARS`, `MIN_SCORED_BARS`)
  - `backend/app/services/strategy_param_optimizer.py` (`build_proposal`, `_optimize_strategy_sync`)
- Preserve the existing horizon baseline conventions:
  - Next-bar DAY limits (`low <= limit` -> `min(open, limit)` for buy; `high >= limit` -> `max(open, limit)` for sell; cancelled after bar `t+1`).
  - Contingent SL/TP inactive on the fill bar (deferred to bar `t+2`), verified with `backtesting` `0.6.6`.
  - Per-leg commission on both entry and exit (`abs(size) * price * commission`), deducted at entry so whole-unit sizing reflects cash after entry commission.
  - Time exit queued ahead of stop/target at next bar's open (`(d_t - d_e).days >= hold_max_days`, calendar days).
  - Stop-first ambiguity when a single bar touches both stop and target.
- Preserve separate Settings conventions (no accidental convergence between legacy Settings tuner and horizon tuner):
  - Legacy Settings (`strategy_params.yaml` `costs`/`windows`/`optimization`/`basket` + `walk_forward.py` + `strategy_param_optimizer.py`): `fee_pct=0.001`, `slippage_pct=0.001` (`commission_for == 0.002`), rolling `12/3`, `min_trades=20`, `min_consistency=0.5`, `min_symbols=3`, `basket.per_sector=5`, `WARMUP_BARS=260`, `MIN_SCORED_BARS=40`, `_WARMUP_FETCH={"months": 14}`, no `hold_max_days`, no `entry_end`.
  - Horizon baseline (`strategy_params.yaml` `tuning:` + `horizon_profiles.py` + `horizon_tuning/`): `cost_per_leg=0.0005`, `stress_cost_per_leg=0.002`, `held_out_months=12`, `exit_buffer_days=14`, per-horizon `windows`, `HOLD_MAX_DAYS` (`15/45/60/105/200`), `min_train_trades=30`, `min_folds_not_thin=4`, `basket.per_sector=10`, `SIGNAL_WINDOW_BARS=400`.

Out of scope: any production code change to simulators, scorers, routers, YAML configs, UI, persistence, or P11.2 layered replay / research objectives.

## Known baseline divergence documented (not fixed in P11.1)

Measured directly on `2c91c8495` (Python 3.11.9, `backtesting` 0.6.6):

1. **`None` OHLC quote (`close=None`):** `run_strategy_backtest_trades` catches the error and returns empty (`"Some OHLC values are missing (NaN)..."`); `simulate_trades` raises `TypeError: float() argument must be a string or a real number, not 'NoneType'`. Pinned as current baseline behavior; candidate hardening for P11.2.
2. **Unsorted timestamps:** `simulate_trades` raises `ValueError("simulate_trades needs bars in ascending date order")`; `run_strategy_backtest_trades` warns and sorts internally (deliberate contract difference documented in `simulate.py:114`).
3. **`open=high=inf` short entry with `commission=0.0`:** Because `inf * 0.0 == nan`, `plus_commission == nan`, so `run_strategy_backtest_trades` catches the error and returns empty (`"cannot convert float NaN to integer"`) while `simulate_trades` raises `ValueError: cannot convert float NaN to integer` (neither module guards `math.isfinite` on OHLC bars). With `commission > 0`, `inf * commission == inf`, `cash // inf == 0.0`, and both engines silently cancel with zero units.
4. **`0.0` OHLC on entry bar (`open=0.0, low=0.0`, long entry):** `backtesting` 0.6.6 `_Broker._adjusted_price` replaces falsy `0.0` with `self.last_price`, which is the **entry bar's `Close`** (not the limit price; it matches the limit only when `entry_bar["close"] == limit`). When `entry_bar["close"] == 0.0`, `run_strategy_backtest_trades` catches `OverflowError` and returns empty (`"cannot convert float infinity to integer"`). `simulate_trades` raises `ZeroDivisionError: float floor division by zero` at `simulate.py:175` (`plus_commission = 0.0`).
5. **`0.0` OHLC on active long trade exit bar:** In `backtesting` 0.6.6, `Trade.pl_pct` is evaluated when `stats["_trades"]` is built after the run ends and replaces falsy `self.__exit_price` (`0.0`) with `self.__broker.last_price` — the **final bar's `Close` (`bars[-1]["close"]`)** — while `_Broker._close_trade` computes exit commission on the literal `0.0` (`0.0`) and entry commission on `entry_price`. `simulate_trades` uses the literal `exit_price=0.0` and the same entry-only commission, giving `net_return_pct = -100.0 - commission * 100.0`. Thus BT reports `0.0%` vs SIM `-100.0%` (100 pp) only when `bars[-1]["close"] == entry_price` and `commission == 0.0`.

## Deliverables

1. **`backend/tests/fixtures/replay_parity_p11_1.json`** — frozen deterministic fixture containing:
   - `meta`: `base_commit` (`2c91c8495`), `python_minor` (`"3.11"`), `python_recorded` (`"3.11.9"`), `backtesting_version` (`"0.6.6"`), `cash` (`100000.0`).
   - `trade_scenarios`: exact deterministic OHLCV patch specs (base flat 120-bar calendar + overrides + one-shot/multi-shot `SignalPoint`s) and frozen expected `TradeRecord` dicts (`entry_date`, `exit_date`, `entry_price`, `exit_price`, `net_return_pct`, `exit_reason`, `size`) + `dropped_open` covering:
     - **Costs:** Bullish & Bearish with `commission=0.0`, `0.0005`, `0.002` (exact sizing & per-leg commission drag).
     - **DAY limits:** Next-bar fill vs expired stale limit on `t+2`.
     - **Fill-bar deferral:** Fill bar also touching stop and target (SL/TP ignored on fill bar, closes later).
     - **Time exits:** Weekend + holiday calendar-day exit; `hold_max_days - 1` boundary stays open; time-exit close queued ahead of gap-through stop and intraday stop/target; open trade at `entry_end` still time-exits.
     - **Gaps:** Bullish gap below buy limit (fills at open); Bearish gap above sell limit (fills at open); Bullish & Bearish gap through stop (fills at open, `"stop"`); Bullish & Bearish gap through target (fills at open, `"target"`).
     - **Ambiguous bars:** Bullish & Bearish bar touching both stop and target -> `"stop"` at stop price; gap open through target while low also hits stop (long) / mirrored (short) -> actual fill order verified and pinned!
     - **Overlap / exclusive orders:** Second signal emitted while position is open is ignored (no overlapping trade); signal emitted on the exit bar itself places a DAY limit for the next bar and fills cleanly.
     - **Missing quotes / bars & zero-share sizing:** Multi-day bar halt/holiday between signal bar and next available bar (DAY limit fills on next bar index `i+1`); `NaN` quote returns empty; `high=inf` with finite `open` (active long trade and short entry) fills normally in both; `open=high=inf` short entry with `commission > 0` silently cancels with zero units in both; `0.0` OHLC on an unrelated earlier bar trades normally in both; zero-unit sizing checks the **fill price** (`min(open, limit)` buy / `max(open, limit)` sell) against `cash * (1 - eps) / (1 + commission)` (cover both exact equality `fill_price = 100_000 / 1.002` cancelling with zero units AND `limit=100_000` gapping down to `open=90_000` filling `size=1` at `90_000`); baseline divergences pinned explicitly (`None` close: BT empty vs SIM `TypeError`; `open=high=inf` short entry at `commission=0.0`: BT empty vs SIM `ValueError`; `0.0` entry bar: BT fills at `entry_bar["close"]` or returns empty if `entry_bar["close"] == 0.0` vs SIM `ZeroDivisionError`; `0.0` exit bar: BT evaluates `Trade.pl_pct` with `bars[-1]["close"]` minus commissions vs SIM `-100.0 - commission * 100.0`).
     - **Timestamps:** Timezone-aware UTC (`+00:00`) and non-UTC offset (`-05:00`) ISO timestamps produce identical trades to naive ISO dates; duplicate timestamp on `t+2` does not extend DAY limit past `t+1`; unsorted timestamps raise `ValueError` in `simulate_trades` while `backtesting` sorts with warning; bars omitting `"time"` (`RangeIndex`) are refused by `run_strategy_backtest_trades` (`"trade records need dated bars"`).
   - `walk_forward_baseline`: frozen expected outputs for `build_folds` (rolling & anchored), `commission_for` (default & explicit), `slice_with_warmup`, `consensus`, `consistency`, `degradation_pct`, `_complexity_penalty`, and `settings_constants` vs `horizon_constants`.
   - `optimizer_baseline`: frozen expected `build_proposal` outputs (eligible, ineligible, marginal) and `_optimize_strategy_sync` call-contract pin (verifying `hold_max_days` and `entry_end` are NOT passed, and `commission=fee_pct+slippage_pct`).
2. **`backend/tests/test_tuning_simulator_parity.py`** — add fixture-driven deterministic parity tests covering all `trade_scenarios` (every scenario runs BOTH `run_strategy_backtest_trades` and `simulate_trades` where applicable, asserting parity within `1e-9` AND exact match against the frozen JSON fixture).
3. **`backend/tests/test_horizon_tuning_walk_forward.py`** — add baseline convention lock tests covering:
   - `walk_forward_baseline` and `optimizer_baseline` from `replay_parity_p11_1.json`.
   - Separate Settings vs Horizon conventions (`get_costs`/`get_windows`/`get_optimization_config`/`strategy_param_store._load().get("basket", {})` — per `backend/app/routers/strategy_tuning.py:72-75` — vs `get_tuning_config`/`HOLD_MAX_DAYS`).
   - Exact `cost_per_leg` (0.0005) vs `stress_cost_per_leg` (0.002) net return delta inside `simulate_window`.
   - Walk-forward rolling train overlap vs disjoint test windows, and no overlapping trades within a symbol in `simulate_window` when multiple signals fire while a trade is open.
   - Multi-day bar gap/halt boundary, duplicate timestamp, and tz-aware timestamp handling in `bar_dates` / `simulate_window`.
4. **State tracking:** `docs/superpowers/phases/TREND-VALIDATION-P11-1.json` + pointer in `docs/superpowers/PROJECT_STATE.json`.

## Verification & Audit Plan

1. Plan audit: fresh independent reviewer subagent checks this plan against `simulate.py`, `strategy_backtest.py`, `walk_forward.py`, `strategy_param_optimizer.py`, `walk_forward_cell.py`, and `#961` acceptance criteria (gate: wrong number / corrupted data / mechanism-misstating comment). Cap 3 rounds.
2. Build & verify: generate fixture values directly from the untouched `2c91c8495` baseline under Python 3.11.9 (`backtesting` 0.6.6), inspect every number by hand, write tests, verify each test passes against baseline AND run sabotage check (flip stop-first order, drop fill-bar deferral, change `commission_for` default, pass `hold_max_days` into optimizer -> confirm tests go red; then revert).
3. Single `/pocock-code-review`, then gate audit loop (fresh independent auditor, cap 3 rounds).
4. Open PR targeting `integration/trend-validation-875` (`Door: two-way`).
