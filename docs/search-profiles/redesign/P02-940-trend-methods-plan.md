# P02 · #940 Compare four trend methods across Stocks and Options

[gemini · board-worker] Slice plan for #875 / #940 (P02.3). Branch `board/trend-validation-p02-940-78e4e046`, base `integration/trend-validation-875` at `5e9a57418` (PR #1134 merged, #939 closed). Claim `TREND-VALIDATION-P02`. PR into `integration/trend-validation-875`. **Door: two-way.** This slice adds a versioned, **disabled-by-default** multi-factor trend threshold file (`backend/config/trend_methods.yaml`), a pure multi-factor trend and cross-method comparison module (`backend/app/scoring/trend_methods.py`), opt-in gated dispatch in `backend/app/scoring/stock_scorer.py`, `horizon_preset` forwarding and fail-closed gating in `backend/app/routers/scan.py` and `backend/app/routers/stock_scan.py`, `'multi_factor'` enum admission in `backend/app/services/scan_report_lifecycle.py` (both `_DOMAINS['method']` and `_DOMAINS['trend_method']`), and regression/parity/fixture tests. It does **not** enable `multi_factor` in production, change Classic defaults or outputs, touch `scoring_rules.yaml` or `SCORING_VERSION`, touch money/broker orders/DB schema/deleting data/outbound messages/safety rules, or make any UI change. The door becomes **one-way** if the build enables `multi_factor` for live scans, changes any Classic score/status/weight/threshold, or edits any order/risk/notification/phone path.

**Status: built (#1142–#1144, all closed); single code review fixed (`5f9d7ded9`); code audit reached 3-round cap with 1 open finding (`R3-COMPARE-RS-NONE-TIMEFRAME-BYPASS` at `26d5b3d5a`). Waiting for Kenneth (`needs-kenneth`).**

## Authority

- **#940 / plan.md 02.3:**
  - Integrate `backend/app/scoring/stock_scorer.py` and both scan routers (`scan.py`, `stock_scan.py`) with four trend methods (`additive`, `crossover`, `relative_strength`, `multi_factor`) and frozen per-engine contributions.
  - Reproduce Classic tests in `test_stock_scorer_*` and compare identical shared inputs across instruments (`scoring_mode="stock"` vs `scoring_mode="options"`).
  - Require directional, strength and conflict fixtures and old-profile byte/number parity.
  - Version approved strategy thresholds before enabling any new formula.
- **ADR 0005 / decisions.md:**
  - **Q1:** identical inputs (`symbol`, `direction`, `horizon`, `horizon_preset`, `bars`, `benchmark_bars`, `overrides`) produce identical underlying trend assessment across Stocks and Options, while instrument grades/weights/vol/event rules remain separate.
  - **Q5:** retain five categories, raw scores, weights, unrounded contributions and reasons; displayed totals reconcile from unrounded contributions.
  - **Q8:** all six ADR 0005 presets (`Intraday`, `Swing`, `Position`, `Quarterly`, `SemiAnnual`, `Annual`) retain their distinct `TIMEFRAME_SPECS` from `trend_assessment.py` (never collapsed to `Position`).
  - **Q9:** `multi_factor` is the selectable fourth method with starting **trial** weights: `ma_alignment` 0.20, `slopes` 0.15, `market_structure` 0.25, `directional_strength` 0.15, `relative_strength` 0.15, `higher_timeframe` 0.10.
  - **Q10:** confirmed swing highs/lows with horizon-specific sensitivity (`swing_left`, `swing_right`); distinguish `rising`, `falling`, `expanding`, `consolidating`; flag reversal warnings on opposing breaks; never backdate a swing confirmed after `as_of`.
  - **Q11:** award directional strength credit only when DI supports requested direction (`+DI > -DI` for Bullish, `-DI > +DI` for Bearish, respecting `adx_di_min_spread`); high ADX with opposing DI gets `0.0` credit.
  - **Q12:** compare stock against broad market, sector and own earlier history; distinguish relative weakness (`0.0`) from unavailable references (`None`).
  - **Q14:** report `primary_direction`, `secondary_direction`, `short_term_momentum`, `directional_qualification`, `strength`, `alignment`, `structural_state` separately.
  - **Q41:** explicit `Complete`, `Partial`, `Unavailable` data states; missing data never becomes neutral or zero.
  - **Q43:** exact `rules.md` dominance table (`SemiAnnual`: weekly leads, monthly supports; `Annual`: monthly leads, weekly supports); opposing primary frames yield `Conflicting` and cap status below `PASS`.
  - **Q56 / Q7:** Classic remains default; `multi_factor` stays disabled in `trend_methods.yaml` until calibrated thresholds are approved and versioned.
- **Out of scope:** Step 3 UI controls (visual batch A, preview approval required), `setup_assessment.py` / Pullback Stage (P03.1), pre-filter retention (P03.2), DB schema/history (P04), enabling `Enhanced`/`Comparison` HTTP requests (P02.1 keeps them refused), changing `scoring_rules.yaml` or `SCORING_VERSION`, live benchmark fetching for `multi_factor` (explicit activation prerequisite below — `resolve_rs_benchmark` stays unchanged and returns `None` for `multi_factor`).

## Today (base `5e9a57418`)

- `backend/app/scoring/stock_scorer.py`:
  - Three trend methods: `_trend_additive`, `_trend_crossover`, `_trend_relative_strength`.
  - `_rule_trend` silently falls through to `_trend_crossover` for any unknown `method` string (line 476).
  - `_adx` (lines 231-242) uses `if atr_v == 0: continue`, which skips flat bars.
  - `resolve_rs_benchmark(horizon, overrides)` (lines 77-94) returns the benchmark name only for `relative_strength` (`None` for every other method).
  - `score_stock(...)` does not accept `horizon_preset`, `bars_timeframe`, `trend_methods_config`, `sector_benchmark_candles`, `primary_series_bars`, or `allow_trial_multi_factor`.
  - `score_stock(...)` computes `weighted_score = sum(r.score * name_to_weight[r.name] for r in rules)` (line 1273) and caps `final_status` only on `pullback`, `confidence`, `regime`, `fundamentals` — NOT on `trend`.
  - `score_stock(...)` freezes `copy.deepcopy(cfg[r.name])` and sets `rule_config["crossover"]["ma_type"] = ma_type` (lines 1384-1398).
  - `SCORING_VERSION = "2026-12-17.1"` (unchanged for Classic).
- `backend/app/scoring/trend_assessment.py` (from P02.2 / #939):
  - Exports `TIMEFRAME_SPECS`, `resolve_timeframe_spec`, `AsOfSeries`, `TrendInputBundle`, `validate_as_of_series`, `aggregate_settled_bars`.
- `backend/app/routers/scan.py`:
  - `_execute_scan_core` passes `horizon_preset=req.horizon_preset` (line 2133) into `_process_symbol(..., horizon_preset: str | None = None)` (line 643). `_process_symbol` has **no** `req` parameter; both `score_stock` calls (`card_pre` line 872, `card` line 979) sit inside `_process_symbol` and pass full fetched daily `candles` (not sliced to `[-120:]`).
  - `_execute_scan_core` skips the post-gather floor when `_min_trend is None` (Intraday, line 2212).
  - `_process_symbol` line 884 formats `f"Pre-screen: score {card_pre.score} rejected"` on `REJECT`, and line 895 calls `_direction_conviction_drop`.
- `backend/app/routers/stock_scan.py`:
  - Calls `score_stock` at two sites (`_analyze_core` line 1157, `_process_stock` line 1734), slicing `bars[-120:]`. Neither passes `horizon_preset`.
  - `_direction_conviction_drop` (line 386) returns `None` immediately when `min_trend is None` (Intraday, lines 398-399).
  - `_aligned_benchmark` (lines 583-600) checks **only** that the last bar's calendar day matches (`_bar_day(trimmed[-1]) == last`); it does **not** align interior dates or verify index `-(rs_period + 1)`.
  - `_analyze_core` / `analyze_stock` (lines 1518-1530) return `stock_score=card.score`, `stock_status=card.status`, `stock_explanation=_stock_explanation_out(...)`, `rules=[...]`.
- `backend/app/services/scan_report_lifecycle.py`:
  - `_DOMAINS['method']` (line 44) and `_DOMAINS['trend_method']` (line 45) neither contain `'multi_factor'`.
- `backend/config/scoring_rules.yaml`:
  - Classic config watched by `config_health.py` (`HORIZON_KEYS` is closed). Intraday sets `bullish_min_trend: null` / `bearish_min_trend: null` (lines 312-313). Left **completely untouched** for Classic byte/number parity.

## Design

### 1. Versioned threshold config (`backend/config/trend_methods.yaml`)

Dedicated YAML file (leaves `scoring_rules.yaml` byte-for-byte unchanged):

```yaml
schema_version: 1
threshold_version: "2026-12-25.trial-1"
approval_status: "trial"   # "trial" | "approved"
enabled: false             # HARD GATE: live scans refuse multi_factor while false
approved_versions: []      # threshold_version must appear here when enabled: true
weights:
  ma_alignment: 0.20
  slopes: 0.15
  market_structure: 0.25
  directional_strength: 0.15
  relative_strength: 0.15
  higher_timeframe: 0.10
status_thresholds:
  pass: 70
  caution: 40
minimum_trend_qualification: 40
horizons:
  Intraday:   { dominant_timeframe: "1h",      primary_timeframes: ["1h"],                pullback_timeframe: "15min",  trigger_timeframe: "5min",  ma_type: "EMA", fast_ma: 9,  mid_ma: 20, slow_ma: 50,  slope_lookback: 5,  slope_flat_pct: 0.02, swing_left: 2, swing_right: 2, adx_period: 14, adx_pass: 25, adx_caution: 20, adx_di_min_spread: 0.0, rs_period: 10, rs_market_benchmark: "SPY", rs_pass_pct: 1.0, rs_caution_pct: -0.5, htf_ma_period: 20, htf_slope_lookback: 5 }
  Swing:      { dominant_timeframe: "daily",   primary_timeframes: ["daily"],             pullback_timeframe: "4h",     trigger_timeframe: "1h",    ma_type: "EMA", fast_ma: 10, mid_ma: 20, slow_ma: 50,  slope_lookback: 10, slope_flat_pct: 0.05, swing_left: 3, swing_right: 3, adx_period: 14, adx_pass: 25, adx_caution: 20, adx_di_min_spread: 0.0, rs_period: 20, rs_market_benchmark: "SPY", rs_pass_pct: 2.0, rs_caution_pct: -1.0, htf_ma_period: 20, htf_slope_lookback: 5 }
  Position:   { dominant_timeframe: "weekly",  primary_timeframes: ["weekly"],            pullback_timeframe: "daily",  trigger_timeframe: "4h",    ma_type: "SMA", fast_ma: 20, mid_ma: 50, slow_ma: 100, slope_lookback: 10, slope_flat_pct: 0.05, swing_left: 3, swing_right: 3, adx_period: 14, adx_pass: 25, adx_caution: 15, adx_di_min_spread: 0.0, rs_period: 50, rs_market_benchmark: "SPY", rs_pass_pct: 3.0, rs_caution_pct: -1.5, htf_ma_period: 20, htf_slope_lookback: 5 }
  Quarterly:  { dominant_timeframe: "weekly",  primary_timeframes: ["weekly"],            pullback_timeframe: "daily",  trigger_timeframe: "daily", ma_type: "SMA", fast_ma: 20, mid_ma: 50, slow_ma: 100, slope_lookback: 10, slope_flat_pct: 0.05, swing_left: 3, swing_right: 3, adx_period: 14, adx_pass: 25, adx_caution: 15, adx_di_min_spread: 0.0, rs_period: 50, rs_market_benchmark: "SPY", rs_pass_pct: 3.0, rs_caution_pct: -1.5, htf_ma_period: 20, htf_slope_lookback: 5 }
  SemiAnnual: { dominant_timeframe: "weekly",  primary_timeframes: ["weekly", "monthly"], pullback_timeframe: "daily",  trigger_timeframe: "daily", ma_type: "SMA", fast_ma: 20, mid_ma: 50, slow_ma: 100, slope_lookback: 10, slope_flat_pct: 0.05, swing_left: 3, swing_right: 3, adx_period: 14, adx_pass: 25, adx_caution: 15, adx_di_min_spread: 0.0, rs_period: 60, rs_market_benchmark: "SPY", rs_pass_pct: 4.0, rs_caution_pct: -2.0, htf_ma_period: 10, htf_slope_lookback: 4 }
  Annual:     { dominant_timeframe: "monthly", primary_timeframes: ["monthly", "weekly"], pullback_timeframe: "weekly", trigger_timeframe: "daily", ma_type: "SMA", fast_ma: 20, mid_ma: 50, slow_ma: 100, slope_lookback: 10, slope_flat_pct: 0.05, swing_left: 3, swing_right: 3, adx_period: 14, adx_pass: 25, adx_caution: 15, adx_di_min_spread: 0.0, rs_period: 60, rs_market_benchmark: "SPY", rs_pass_pct: 5.0, rs_caution_pct: -2.5, htf_ma_period: 10, htf_slope_lookback: 4 }
```

All horizon parameters above are explicitly **trial** values (uncalibrated). Strict validator `validate_trend_methods_config(doc)` checks:
- Exact top-level key set (`schema_version`, `threshold_version`, `approval_status`, `enabled`, `approved_versions`, `weights`, `status_thresholds`, `minimum_trend_qualification`, `horizons`).
- `schema_version == 1` (int, not bool), non-empty string `threshold_version`, `approval_status in {"trial", "approved"}`, `isinstance(enabled, bool)`, `approved_versions` is a list of non-empty strings.
- **Hard activation gate:** `enabled is True` requires `approval_status == "approved"` AND `threshold_version in approved_versions`. Otherwise raise `ValueError`.
- Helper `_require_finite_num(val, name)` rejects `bool`, `None`, non-numeric types, `NaN`, and `Inf`; `_require_int(val, name)` rejects `bool`. Applied to **every** numeric YAML field at every depth.
- `weights`: exact 6 keys (`ma_alignment`, `slopes`, `market_structure`, `directional_strength`, `relative_strength`, `higher_timeframe`), all finite nonnegative numbers (not bool), `abs(sum - 1.0) <= 1e-9`.
- `status_thresholds`: exact `{"pass", "caution"}`, finite, `0 <= caution < pass <= 100`; `minimum_trend_qualification`: finite in `[0, 100]`.
- `horizons`: exact 6 keys matching `TIMEFRAME_SPECS` keys; for each preset, `tuple(primary_timeframes) == spec.primary`, `dominant_timeframe == spec.primary[0]`, `pullback_timeframe == spec.pullback`, `trigger_timeframe == spec.trigger`; `ma_type in {"EMA", "SMA"}`; positive ints (not bool) with `fast_ma < mid_ma < slow_ma`; `slope_lookback >= 2`, `slope_flat_pct >= 0`; `swing_left >= 1`, `swing_right >= 1`; `adx_period >= 2`, `0 < adx_caution < adx_pass`, `adx_di_min_spread >= 0`; `rs_period >= 1`, `rs_caution_pct < rs_pass_pct`, non-empty `rs_market_benchmark`; `htf_ma_period >= 2`, `htf_slope_lookback >= 2`.

### 2. Pure Multi-Factor Trend Engine & Cross-Method Comparison (`backend/app/scoring/trend_methods.py`)

Zero I/O except `load_trend_methods_config(path=None)` (cached via content-keyed `_DEFAULT_CONFIG_CACHE` matching disk bytes when `path is None`, never mutates returned dicts via `copy.deepcopy`; avoids unregistered `@lru_cache` per DOCC-4 / `test_t16_every_cached_function_is_registered_or_allowlisted`). Uses `trend_assessment.TIMEFRAME_SPECS` for preset timeframes and reuses `stock_scorer._ema`, `_sma`, `_slope`, `_wilder_smooth`, `_roc` (imported inside helper functions with zero circular imports).

#### Dataclasses (all `@dataclass(frozen=True)`)
- `SwingPoint(index: int, price: float, kind: Literal["high", "low"], confirmed_at_index: int)`
- `TrendFactorResult(name: str, raw_score: float | None, weight: float, contribution: float | None, state: DataState, reason: str, detail: dict)`
- `MultiFactorTrendResult`:
  - `method: Literal["multi_factor"]`
  - `threshold_version: str`, `approval_status: str`, `enabled: bool`
  - `horizon_preset: str`, `direction_requested: Literal["Bullish", "Bearish"]`
  - `data_state: Literal["Complete", "Partial", "Unavailable"]`
  - `measured: bool`
  - `status: Literal["PASS", "CAUTION", "REJECT"]`
  - `score: int | None`, `unrounded_score: float | None`
  - `contributions_reconcile: bool`
  - `primary_direction`, `secondary_direction`, `short_term_momentum`: `"bullish" | "bearish" | "neutral" | "unavailable"`
  - `directional_qualification`: `"qualified" | "unqualified" | "unavailable"`
  - `strength`: `float | None` (ADX value when available)
  - `alignment`: `"Fully aligned" | "Partially aligned" | "Conflicting" | "Emerging" | "Countertrend" | "Opposite" | "Indeterminate" | "Unavailable"`
  - `alignment_ceiling`: `str`
  - `structural_state`: `"rising" | "falling" | "expanding" | "consolidating" | "reversal_risk" | "unavailable"`
  - `confirmed_swings: tuple[SwingPoint, ...]`
  - `factors: tuple[TrendFactorResult, ...]`
  - `reasons: tuple[str, ...]`
  - `to_detail_dict() -> dict` (JSON-safe serialization with tuples converted to lists, copies of dicts).
- `MethodComparisonRow(method, measured, status, score, unrounded_score, data_state, reason, detail, weights_frozen)`
- `CrossInstrumentComparison(symbol, direction, horizon, horizon_preset, stock_trend_detail, options_trend_detail, trends_identical, stock_score, stock_status, options_score, options_status)`

#### Exact Input Validation, `as_of_index` Cutoff & Bar Timeframe Contract (F2, F5, F9)
- Helper `_finite_bar_ohlc(bar)` rejects `bool`, `None`, `NaN`, `Inf`, non-positive `open`/`high`/`low`/`close`, or `high < max(open, close, low)` / `low > min(open, close, high)`. Any invalid bar inside the input series causes affected factors to fail closed (`state="Unavailable"`, `reason="invalid_bar_data"`).
- **Bar key helper `_bar_key(bar, timeframe) -> str | int | None` (R2-F3, R3-F1, R3-F2):**
  - For `"daily"`: returns ISO calendar day `"YYYY-MM-DD"` (from `str` `t[:10]`, `date`, or unix-int/float UTC date — matching `stock_scan._bar_day`).
  - For `"weekly"` / `"monthly"` (R3-F1): parses calendar date the same way, then normalizes to the **period-end NYSE trading day** ISO string via `trend_assessment.last_trading_day_of_week(d)` / `last_trading_day_of_month(d.year, d.month)` (matching `trend_assessment.py:617-624`), so period-start timestamps (`"2025-01-06"` for week Jan 6–10, `"2025-01-01"` for January) NEVER leak in-progress weeks/months!
  - For intraday timeframes (`"5min"`, `"15min"`, `"1h"`, `"4h"`): returns integer UTC epoch seconds (from unix `int`/`float` not `bool`, or timezone-aware ISO datetime / `datetime` converted via `timestamp()`; rejects date-only strings or naive datetimes as `None` so hours on the same day NEVER collide!).
  - Any duplicate non-`None` key inside a series causes that series to fail closed (`None` / `"duplicate_bar_key"`).
- **`as_of_index: int | None = None` (F5, R2-F3, R3-F1, R3-F2):**
  - Reject `bool` (`isinstance(as_of_index, bool)`) and non-int values; reject negative or `>= len(bars)` with `ValueError`.
  - Truncates `bars` to `bars[: as_of_index + 1]` BEFORE computing ANY indicator or swing confirmation.
  - Computes `as_of_cutoff = _bar_key(bars[as_of_index], bars_timeframe)` (when `bars_timeframe` is `None`, fail external series closed as `Unavailable` `"missing_as_of_timestamp"`!). Applies `as_of_cutoff` to **every** external series:
    - For `market_benchmark_bars` and `sector_benchmark_bars`: if `as_of_cutoff is None`, or `bars_timeframe is None`, or any bar lacks a comparable `_bar_key(b, bars_timeframe)`, fail that reference closed (`None`, `"missing_as_of_timestamp"`). Otherwise keep only bars with `_bar_key(b, bars_timeframe) <= as_of_cutoff` (rejecting duplicates).
    - For `primary_series_bars[tf]`:
      - If `tf` is intraday and `bars_timeframe` is intraday (R3-F2, FU-F1): when `tf == bars_timeframe`, compare `bar_start <= as_of_start` directly. When `tf != bars_timeframe`, use nominal span (`composite_trigger_evaluator._NOMINAL_SPAN_SECONDS[bars_timeframe]`, where `"4h": 14400`) for `as_of_end = as_of_start + _NOMINAL_SPAN_SECONDS[bars_timeframe]` while keeping `trend_assessment._INTRADAY_COMPLETION_SECONDS[tf]` (where `"4h": 18000`) for the candidate `tf_end = bar_start + _INTRADAY_COMPLETION_SECONDS[tf]`, keeping only bars where `tf_end <= as_of_end`. (Avoids the `4h = 5h` completion-lag leak warned about in `composite_trigger_evaluator.py:80-83` while staying conservative against look-ahead in both directions!)
      - If `tf` is calendar (`daily`/`weekly`/`monthly`) and `bars_timeframe` is calendar (R3-F1): compare normalized `_bar_key(b, tf) <= as_of_cutoff` (where `weekly`/`monthly` keys are period-end NYSE trading days!).
      - If `tf` is calendar and `bars_timeframe` is intraday (e.g. `Swing` with `4h` bars and `daily` primary, R3-F1): convert `as_of_cutoff` UTC epoch to `America/New_York` date `"YYYY-MM-DD"` and keep only strictly completed prior-day bars whose **normalized** `_bar_key(b, tf) < as_of_et_date` so an incomplete same-day daily/weekly/monthly bar never leaks!
      - Otherwise (e.g. `bars_timeframe` missing/mismatched or any bar lacks key): fail that primary frame closed (`"unavailable"`, `"missing_as_of_timestamp"`).
    - For bare undated float lists (`market_benchmark_closes`, `sector_benchmark_closes`): when `as_of_index is not None`, fail those references closed as `Unavailable` (`"undated_benchmark_with_as_of"`) because a cutoff cannot be proven!
- **`horizon_preset` (F2):**
  - Must be one of the 6 keys of `TIMEFRAME_SPECS`. When called via `evaluate_multi_factor_trend` directly, `"Custom"` or unknown raises `ValueError`. When called via `stock_scorer._trend_multi_factor`, `"Custom"` or unknown fails closed with `RuleResult("trend", "REJECT", 0, {"method": "multi_factor", "reason": "unsupported_horizon_preset", "horizon_preset": horizon_preset, "score": None, "unrounded_score": None}, measured=False)` (never collapses `"Custom"` to `"Position"` and never raises unhandled past the gate!).
  - If `horizon_preset is None`, map `"Intraday" -> "Intraday"`, `"Swing" -> "Swing"`, `"Position" -> "Position"`.
- **`bars_timeframe: str | None = None` (F9):**
  - Explicit parameter on both `evaluate_multi_factor_trend` and `score_stock`. Never inferred from `bar["time"]` format!
  - Single-primary `higher_timeframe` fallback defaults to `bars` **only** when `bars_timeframe is not None and bars_timeframe == spec.primary[0]`. Both `scan.py` and `stock_scan.py` pass `bars_timeframe="daily"`.

#### The 6 Factor Formulas
1. **`ma_alignment` (0.20):** requires `len(closes) >= slow_ma`. Uses horizon `ma_type` (`EMA`/`SMA`) for `fast_ma`, `mid_ma`, `slow_ma`. Counts satisfied ordered comparisons out of 3:
   - Bullish: `(close > fast) + (fast > mid) + (mid > slow)`
   - Bearish: `(close < fast) + (fast < mid) + (mid < slow)`
   - `raw_score = count * 100.0 / 3.0`.
2. **`slopes` (0.15):** requires `len(fast_series) >= slope_lookback` and `len(slow_series) >= slope_lookback`.
   - `pct_slope(s) = (_slope(s, slope_lookback) / s[-1]) * 100.0` (guard `s[-1] > 0` and finite).
   - For each series: Bullish (`> flat -> 1.0`, `abs <= flat -> 0.5`, `< -flat -> 0.0`), Bearish mirrored (`< -flat -> 1.0`, `abs <= flat -> 0.5`, `> flat -> 0.0`).
   - `raw_score = (0.4 * fast_credit + 0.6 * slow_credit) * 100.0`.
   - `short_term_momentum`: `"bullish"` if `fast_slope_pct > flat`, `"bearish"` if `fast_slope_pct < -flat`, else `"neutral"`.
3. **`market_structure` (0.25, Q10):**
   - Confirmed pivots only: bar `i` in `[swing_left, n - 1 - swing_right]` is a swing high iff `bars[i]["high"] > bars[j]["high"]` for all `j` in `[i - swing_left, i + swing_right]`, `j != i`; swing low mirrored with `<`. `confirmed_at_index = i + swing_right` (always `<= n - 1`).
   - Requires `>= 2` confirmed swing highs AND `>= 2` confirmed swing lows. Else `Unavailable` (`"insufficient_confirmed_swings"`).
   - Compare last two confirmed highs `(h1, h2)` and last two confirmed lows `(l1, l2)`:
     - `h2 > h1 and l2 > l1` → `"rising"`
     - `h2 < h1 and l2 < l1` → `"falling"`
     - `h2 > h1 and l2 < l1` → `"expanding"`
     - otherwise → `"consolidating"`
   - Opposing break check (`reversal_warning`): Bullish `closes[-1] < l2.price`; Bearish `closes[-1] > h2.price`.
   - Score table (Bullish; Bearish mirrors `rising`↔`falling`):
     - aligned (`rising` / `falling`): `100.0` (or `30.0` if `reversal_warning`)
     - `consolidating`: `50.0` (or `25.0` if `reversal_warning`)
     - `expanding`: `40.0` (or `20.0` if `reversal_warning`)
     - opposite (`falling` / `rising`): `0.0`
   - `structural_state` = `"reversal_risk"` if `reversal_warning` else structure label.
4. **`directional_strength` (0.15, Q11, F7):**
   - Helper `directional_adx_di(bars, period) -> tuple[float, float, float] | None` using exact Wilder smoothing matching `stock_scorer._wilder_smooth`. Requires `len(bars) >= 2 * period + 1` (so the Wilder ADX seed has `period` DX values).
   - **Flat-bar guard (F7):** MUST check `len(atr_s) > 0 and math.isfinite(atr_s[-1]) and atr_s[-1] > 0` (and compute `plus_di`, `minus_di` specifically from `pdm_s[-1]`, `mdm_s[-1]`, `atr_s[-1]`, never carrying forward loop variables from an earlier non-flat bar!). If `atr_s[-1] <= 0` or non-finite, or `len(dx_vals) < period`, return `None` (`Unavailable`, `"zero_atr_latest_bar"` / `"insufficient_bars_for_adx"`).
   - `spread = (plus_di - minus_di) if direction == "Bullish" else (minus_di - plus_di)`.
   - `di_supports = spread > adx_di_min_spread` (strictly greater when spread is `0.0`, so exact tie gives `False`).
   - **Q11 invariant:** if `not di_supports`, `raw_score = 0.0`, reason `"di_tie"` if `plus_di == minus_di`, `"di_spread_below_min"` if `spread > 0`, else `"di_opposes_direction"` (even if `adx >= 60`).
   - If `di_supports`:
     - `adx >= adx_pass` → `100.0`
     - `adx >= adx_caution` → `50.0 + 50.0 * (adx - adx_caution) / (adx_pass - adx_caution)`
     - `adx < adx_caution` → `0.0` (`reason = "weak_adx"`).
5. **`relative_strength` (0.15, Q12, F6):**
   - Stock ROC: `_roc(closes, rs_period)`. Requires `len(closes) > rs_period`.
   - Three independent references:
     - `market`: prefers dated `market_benchmark_bars` aligned by **both** endpoints via `_aligned_roc_pair(stock_bars, ref_bars, rs_period, timeframe=bars_timeframe)` (uses `_bar_key(bar, timeframe)`: exact ISO date for calendar, exact UTC epoch seconds for intraday; rejects duplicate keys; matches BOTH `end_key = _bar_key(stock_bars[-1], timeframe)` AND `start_key = _bar_key(stock_bars[-(rs_period + 1)], timeframe)` in `ref_bars`! If either endpoint key is missing, `None`, or mismatched — halt, gap, same-day hour mismatch, or interval mismatch — returns `None`, `"benchmark_endpoint_mismatch"`). Falls back to undated `market_benchmark_closes` ONLY when `as_of_index is None` and `market_benchmark_bars is None` (explicitly tagged `date_aligned=False`).
     - `sector`: same contract (`sector_benchmark_bars` with `_aligned_roc_pair`, or undated `sector_benchmark_closes` only when `as_of_index is None`).
     - `self`: stock's own prior non-overlapping window `closes[: -rs_period]` (requires `len(closes) >= 2 * rs_period + 1`).
   - For each available ref: `diff = stock_roc - ref_roc` (negated for Bearish), mapped linearly from `[rs_caution_pct, rs_pass_pct]` → `[0.0, 100.0]` clamped to `[0.0, 100.0]`.
   - Track `market_available`, `sector_available`, `self_available`, per-ref `diff`, and per-ref `score` (`None` when unavailable, never `0.0` or `50.0`).
   - All 3 unavailable → `raw_score=None, state="Unavailable", reason="no_rs_references"`.
   - 1 or 2 available → `raw_score = mean(available_scores), state="Partial", reason="partial_rs_references"`.
   - All 3 available → `raw_score = mean(available_scores), state="Complete", reason="ok"`.
6. **`higher_timeframe` (0.10, Q8 / Q14 / Q43, F9):**
   - Uses `primary_series_bars: Mapping[str, list[dict]] | None` (already filtered to `<= as_of_cutoff` when `as_of_index` is set).
   - If a preset has a single primary frame and `primary_series_bars` omits it, defaults to `bars` **only** when `bars_timeframe is not None and bars_timeframe == spec.primary[0]` (explicitly tagged `source="input_bars"`). Any missing non-matching frame (`weekly`, `monthly`, `1h`, or unknown `bars_timeframe`) is strictly `"unavailable"` — never synthesized or defaulted to neutral!
   - Per-frame direction classifier (`_frame_direction(frame_bars, ma_type, ma_period, slope_lookback, slope_flat_pct, direction)`):
     - Requires `len(frame_bars) >= max(ma_period + slope_lookback - 1, ma_period)` and all finite OHLC. Else `"unavailable"`.
     - `price_ok`: Bullish `close > ma[-1]`, Bearish `close < ma[-1]`.
     - `slope_ok`: Bullish `slope_pct > flat`, Bearish `slope_pct < -flat`; `slope_opp`: Bullish `slope_pct < -flat`, Bearish `slope_pct > flat`.
     - Both favorable → `"supports"`; both unfavorable → `"opposes"`; otherwise → `"neutral"`.
   - Dominant / supporting classification (`rules.md` exact table):
     - Dual-primary (`SemiAnnual`: `dominant="weekly", supporting="monthly"`; `Annual`: `dominant="monthly", supporting="weekly"`):
       - `("supports", "supports")` → `("Fully aligned", "Usual checks", 100.0, "Complete")`
       - `("supports", "neutral")` → `("Partially aligned", "Conditional on validated profile rules", 70.0, "Complete")`
       - `("supports", "opposes")` → `("Conflicting", "No PASS for conflicting primary frames", 35.0, "Complete")`
       - `("neutral", "supports")` → `("Emerging", "Review only", 55.0, "Complete")`
       - `("opposes", "supports")` → `("Countertrend", "Diagnostics", 15.0, "Complete")`
       - `("opposes", "opposes")` → `("Opposite", "Diagnostics", 0.0, "Complete")`
       - any other non-unavailable pair → `("Indeterminate", "Cannot establish direction", None, "Partial")`
       - either `"unavailable"` → `("Unavailable", "Missing primary evidence", None, "Unavailable")`
     - Single-primary:
       - `"supports"` → `("Fully aligned", "Usual checks", 100.0, "Complete")`
       - `"neutral"` → `("Emerging", "Review only", 50.0, "Complete")`
       - `"opposes"` → `("Opposite", "Diagnostics", 0.0, "Complete")`
       - `"unavailable"` → `("Unavailable", "Missing primary evidence", None, "Unavailable")`
   - Map `primary_direction` / `secondary_direction` directly to `"bullish" | "bearish" | "neutral" | "unavailable"` in market direction (not just requested-relative).

#### Composite Score, Gate Caps & Reconciliation
- No silent renormalization: if ANY of the 6 factors has `raw_score is None`, then `unrounded_score = None`, `score = None`, `measured = False`, `status = "CAUTION"`, `directional_qualification = "unavailable"`, `contributions_reconcile = True`, `data_state = "Unavailable"` if all 6 are unavailable else `"Partial"`.
- If all 6 factors have finite `raw_score`:
  - `contribution = f.raw_score * f.weight` (unrounded float).
  - `unrounded_score = sum(f.contribution for f in factors)`.
  - `score = max(0, min(100, round(unrounded_score)))` (`python_round_ties_to_even`).
  - `contributions_reconcile = math.isclose(sum(f.contribution for f in factors), unrounded_score, abs_tol=1e-9)`.
  - `data_state = "Partial"` if any factor has `state == "Partial"` else `"Complete"`.
  - `measured = True`.
  - Raw status from `status_thresholds` (`pass` / `caution`).
  - **Q43 ceiling:** if `alignment in ("Conflicting", "Countertrend", "Opposite", "Emerging")`, cap `status` at `"CAUTION"`.
  - **Q14 `directional_qualification`:** `"qualified"` iff `score >= minimum_trend_qualification` and `di_supports is True` and `alignment not in ("Conflicting", "Countertrend", "Opposite", "Indeterminate", "Unavailable")`; else `"unqualified"`.

### 3. Integration in `stock_scorer.py`, both scan routers & lifecycle enum

- **`backend/app/scoring/stock_scorer.py`:**
  - Add optional keyword-only args to `score_stock(...)` (all default `None` / `False`, **never** read from HTTP `overrides`):
    - `horizon_preset: str | None = None`
    - `bars_timeframe: str | None = None`
    - `trend_bars: list[dict] | None = None` (optional dedicated history slice for `multi_factor` only so `pullback`/`trigger`/`vol` stay on `bars` while `multi_factor` gets the shared window across routers — R2-F4!)
    - `sector_benchmark_candles: list[dict] | None = None`
    - `primary_series_bars: dict[str, list[dict]] | None = None`
    - `trend_methods_config: dict | None = None`
    - `allow_trial_multi_factor: bool = False`
  - **Fix silent fallthrough in `_rule_trend`:**
    - `"additive"` → `_trend_additive` (unchanged)
    - `"crossover"` → `_trend_crossover` (unchanged)
    - `"relative_strength"` → `_trend_relative_strength` (unchanged)
    - `"multi_factor"` → `_trend_multi_factor(...)`:
      - Loads `trend_methods_config if trend_methods_config is not None else load_trend_methods_config()` (if load/validation fails, returns `RuleResult("trend", "REJECT", 0, {"method": "multi_factor", "reason": "invalid_trend_methods_config", "error": str(exc), "score": None, "unrounded_score": None}, measured=False)`).
      - **Activation gate:** if `not cfg_mf["enabled"]` and `not allow_trial_multi_factor`, returns `RuleResult("trend", "REJECT", 0, {"method": "multi_factor", "reason": "formula_not_enabled", "threshold_version": cfg_mf["threshold_version"], "approval_status": cfg_mf["approval_status"], "approved": False, "score": None, "unrounded_score": None}, measured=False)`.
      - **Preset guard (F2):** if `horizon_preset` resolves to `"Custom"` or unknown (outside the 6 keys of `TIMEFRAME_SPECS`), returns `RuleResult("trend", "REJECT", 0, {"method": "multi_factor", "reason": "unsupported_horizon_preset", "horizon_preset": horizon_preset, "score": None, "unrounded_score": None}, measured=False)` — never collapses `"Custom"` to `"Position"` or raises unhandled.
      - Otherwise evaluates `evaluate_multi_factor_trend(trend_bars if trend_bars is not None else bars, ..., market_benchmark_bars=benchmark_candles, sector_benchmark_bars=sector_benchmark_candles, primary_series_bars=primary_series_bars, bars_timeframe=bars_timeframe)`; if `not mf.measured`, returns `RuleResult("trend", "CAUTION", 0, mf.to_detail_dict(), measured=False)`; else `RuleResult("trend", mf.status, mf.score, mf.to_detail_dict(), measured=True)`.
    - any other value → `RuleResult("trend", "REJECT", 0, {"method": method, "reason": "unknown_trend_method", "score": None, "unrounded_score": None}, measured=False)` (no silent crossover fallback!).
  - **Prevent `PASS` bypass & mark withheld composite scores explicitly (F3):**
    - Only when `trend_result.detail.get("method") == "multi_factor"` or `trend_result.detail.get("reason") == "unknown_trend_method"`:
      - If `reason in ("formula_not_enabled", "unknown_trend_method", "invalid_trend_methods_config", "unsupported_horizon_preset")`: cap `final_status = _worse(final_status, "REJECT")`, record cap `"trend_method_gate"`, set `explanation["trend_score_withheld"] = True` and `explanation["composite_score_unavailable"] = True`.
      - Else if `not trend_result.measured`: cap `final_status = _worse(final_status, "CAUTION")`, record cap `"multi_factor_incomplete"`, set `explanation["trend_score_withheld"] = True` and `explanation["composite_score_unavailable"] = True`.
      - Else if `trend_result.detail.get("alignment") in ("Conflicting", "Countertrend", "Opposite", "Emerging")`: cap `final_status = _worse(final_status, "CAUTION")` and record cap `"trend_alignment"`.
    - **Note on `RuleResult.score = 0` internal slot:** kept as `int` only because `weighted_score` and existing Pydantic schemas require an `int` slot; `detail["score"] = None`, `detail["unrounded_score"] = None`, `measured = False`, and `explanation["composite_score_unavailable"] = True` explicitly distinguish withheld/unavailable from a real `0` reading.
  - **Freeze `trend_methods.yaml` config in `explanation["components"]["trend"]["config"]` (F4):**
    - At `stock_scorer.py:1386-1388`, when `r.name == "trend"` and `r.detail.get("method") == "multi_factor"` and a valid `cfg_mf` was resolved, freeze `{threshold_version, approval_status, enabled, weights, status_thresholds, minimum_trend_qualification, preset_params}` (deep-copied) instead of Classic `cfg["trend"]` (no `crossover.ma_type` mutation). Classic methods untouched.
  - **Classic parity:** when `method` is `"additive"`, `"crossover"`, or `"relative_strength"`, NONE of these new branches execute — `score`, `status`, `rules`, `volume_bonus`, and `explanation` (every key and value except `evaluated_at`) are **100% identical** to base `5e9a57418`.
  - Keep `SCORING_VERSION = "2026-12-17.1"` and `resolve_rs_benchmark` unchanged.
- **`backend/app/schemas/__init__.py` (`StockExplanation`, R2-F1, R3-F5):**
  - Add `trend_score_withheld: Optional[bool] = None` and `composite_score_unavailable: Optional[bool] = None` to `StockExplanation` (lines 313-333) AND add a `@model_serializer(mode='wrap')` that omits **only** those two keys when their value is `None`! That way:
    - On `multi_factor` / unknown-method unmeasured cards, both flags are preserved on the wire (`stock_scan.py:342` `StockExplanation.model_validate` and `TradeCardData.stockExplanation`).
    - On Classic cards, neither key is emitted as `null` — `card["stockExplanation"]` stays 100% key/byte-identical to `stock_results[-1].explanation`, keeping `backend/tests/test_scan_stop_cost.py:170` green!
- **`backend/app/services/analysis_verdict.py` (R2-F1):**
  - Add optional keyword param `composite_score_unavailable: bool = False` to `build_verdict(...)` (default `False` so all existing callers stay unchanged). When `True`, line 160 emits `f"The scan status is {stock_status}; composite score is unavailable because trend measurement is withheld."` instead of printing the fabricated numeric `score`. Note that `card.status` (capped by `score_stock`) drives `build_verdict`'s `outcome`; `gate_flags` only populate `held_back`.
- **`backend/app/routers/scan.py` & `backend/app/routers/stock_scan.py` (F2, F3, F6, F8, F9, R2-F1, R2-F2, R2-F4, R2-F6):**
  - Shared constant `MULTI_FACTOR_TREND_WINDOW_BARS = 252` in `trend_methods.py` (imported by both routers; matches `fetch_candles_async`'s 252-bar default and exceeds `max(slow_ma=100 + slope_lookback=10, 2 * rs_period=120 + 1, 2 * adx_period=28 + 1) = 121`).
  - Shared helper `_effective_horizon_preset(req) -> str | None` in `stock_scan.py` (imported by `scan.py`, R2-F2, R3-F3):
    1. If `getattr(req, "horizon_settings", None)` is not None → return `req.horizon_settings.horizon_preset`.
    2. Else if `getattr(req, "horizon_preset", None)` is not None → return `req.horizon_preset` (legacy `ScanRequest`).
    3. Else if `getattr(req, "params_horizon", None)` is not None or `getattr(req, "hold_max_days", None)` is not None → return `resolve_params_horizon(getattr(req, "params_horizon", None), req.horizon, getattr(req, "hold_max_days", None))` (reusing the exact helper `_params_horizon(req)` calls at `stock_scan.py:242-246`, so legacy `hold_max_days=105`/`200` resolve to `"SemiAnnual"`/`"Annual"` instead of silently downgrading to `"Position"`!).
    4. Else → return `None`.
  - **`scan.py`:** `_execute_scan_core` (line 2133) passes `horizon_preset=_effective_horizon_preset(req)` into `_process_symbol`. Inside `_process_symbol` (line 643 — no `req`!), both `score_stock` calls (`card_pre` line 872, `card` line 979) pass `horizon_preset=horizon_preset, bars_timeframe="daily"`, plus `trend_bars=candles[-MULTI_FACTOR_TREND_WINDOW_BARS:]` when `(overrides or {}).get("trend_method") == "multi_factor"`.
  - **`stock_scan.py`:** both `score_stock` calls (`_analyze_core` line 1157, `_process_stock` line 1734) keep `bars=bars[-120:]` (so `pullback`/`trigger`/`vol` and all Classic rules are 100% untouched — R2-F4!) and pass `horizon_preset=_effective_horizon_preset(req), bars_timeframe="daily"`. When `(req.overrides or {}).get("trend_method") == "multi_factor"`, pass `trend_bars=bars[-MULTI_FACTOR_TREND_WINDOW_BARS:]` and align `benchmark_candles` to the same slice (`_aligned_benchmark(..., bars[-MULTI_FACTOR_TREND_WINDOW_BARS:])`) — exact window parity with `scan.py` (`<= 252` bars) with zero shift to non-trend rules!
  - **No `Intraday` survival, exact terminal/funnel reporting & no fabricated reject score (F3, R2-F1, R2-F6):**
    - Add helper `_is_trend_method_unmeasured(card) -> bool` (True iff `trend` rule exists, `not measured`, and `detail.get("method") == "multi_factor"` or `detail.get("reason") == "unknown_trend_method"`).
    - Use the **exact existing** reason string `f"direction_conviction_unmeasured: no trend measurement for {direction} {horizon}"` (already matched by `_bucket()` → `failed_direction_unmeasured` at `stock_scan.py:748-749` and by `scan_report_lifecycle._REASON_PATTERNS` line 89!) and call `observe_terminal(symbol, "no_data", "trend_unmeasured", observations={"direction": direction})` whenever dropping in `stock_scan.py`!
    - In `scan.py` `_process_symbol`: when `card_pre.status == "REJECT"` and `_is_trend_method_unmeasured(card_pre)`, emit `reason = f"direction_conviction_unmeasured: no trend measurement for {direction} {horizon}"` (never the fabricated composite score). After line 895, if `_is_trend_method_unmeasured(card_pre)` (even when `min_trend is None` on Intraday!), drop with that same reason.
    - In `stock_scan.py` `_process_stock`: when `_is_trend_method_unmeasured(card)` (check right before line 1747 so even `REJECT` on Intraday is handled identically and emits `observe_terminal`!), call `observe_terminal(symbol, "no_data", "trend_unmeasured", observations={"direction": req.direction})` and return `{"symbol": symbol, "reason": f"direction_conviction_unmeasured: no trend measurement for {req.direction} {req.horizon}"}` (never `REJECT score=...` and never falling into `other_rejected` or `unknown_symbols`, R2-F6!).
    - In `stock_scan.py` `_analyze_core` (line 1165-1171) and `analyze_stock` (line 1510-1516): make `if _is_trend_method_unmeasured(card):` **replace** the `if card.status == "REJECT": ... elif _min_score_drop(...):` branch (so `_min_score_drop` cannot emit `REJECT score={card.score}` on `CAUTION` incomplete cards!), append `{"gate": "score", "status": "REJECT", "detail": f"direction_conviction_unmeasured: no trend measurement for {req.direction} {req.horizon}"}` and the `direction_conviction` `REJECT` gate flag (guarded against duplication so `_direction_conviction_drop` at line 1170 does not append a second one!) with `_SCAN_DROP_PREFIX` (populating `held_back` while `card.status` capped at `"REJECT"` / `"CAUTION"` drives `build_verdict`'s `outcome`), and pass `composite_score_unavailable=bool((card.explanation or {}).get("composite_score_unavailable"))` into `build_verdict(...)` (R2-F1!).
  - **Live router benchmark note (F6):** `resolve_rs_benchmark` stays unchanged and returns `None` for `multi_factor`, so live routers pass `benchmark_candles=None` (`market_available=False`) while `multi_factor` stays disabled. Wiring live market/sector/HTF fetching is an explicit prerequisite before any future PR sets `enabled: true`.
  - Neither router exposes `allow_trial_multi_factor` or `trend_methods_config` on HTTP requests.
- **`backend/app/services/scan_report_lifecycle.py` (F1, R2-F5, R3-F4):**
  - Add `'multi_factor'` to **both** `_DOMAINS['method']` (line 44) AND `_DOMAINS['trend_method']` (line 45).
  - Add the 7 missing `multi_factor` alignment labels (`'Fully aligned'`, `'Partially aligned'`, `'Conflicting'`, `'Emerging'`, `'Countertrend'`, `'Opposite'`, `'Indeterminate'`) to `_DOMAINS['alignment']` (line 61).
  - Add the 6 `TrendFactorResult.name` values (`'ma_alignment'`, `'slopes'`, `'market_structure'`, `'directional_strength'`, `'relative_strength'`, `'higher_timeframe'`) AND the 3 new `caps[].name` values (`'trend_method_gate'`, `'multi_factor_incomplete'`, `'trend_alignment'`) to `_DOMAINS['name']` (line 76).
  - Add `'Complete'`, `'Partial'`, `'Unavailable'` to `_DOMAINS['state']` (line 40) AND add `'data_state': {'Complete', 'Partial', 'Unavailable'}` to `_DOMAINS`.
  - Add the remaining `MultiFactorTrendResult.to_detail_dict()` string domains to `_DOMAINS`:
    - `'primary_direction'`, `'secondary_direction'`, `'short_term_momentum'`: `{'bullish', 'bearish', 'neutral', 'unavailable'}`
    - `'directional_qualification'`: `{'qualified', 'unqualified', 'unavailable'}`
    - `'structural_state'`: `{'rising', 'falling', 'expanding', 'consolidating', 'reversal_risk', 'unavailable'}`
    - `'direction_requested'`: `{'Bullish', 'Bearish'}`
    - `'approval_status'`: `{'trial', 'approved'}`
    - `'alignment_ceiling'`: `{'Usual checks', 'Conditional on validated profile rules', 'No PASS for conflicting primary frames', 'Review only', 'Diagnostics', 'Cannot establish direction', 'Missing primary evidence'}`
    - `'kind'`: `{'high', 'low'}` (for `confirmed_swings[].kind`)
  - In `_safe_string` (lines 108-127):
    - For `key == 'threshold_version'`: allow strict version regex `r'[0-9]{4}-[0-9]{2}-[0-9]{2}\.[A-Za-z0-9._-]{1,32}'`.
    - For `key in {'reason', 'detail', 'reasons'}`: additionally allow exact membership in the closed `_MULTI_FACTOR_REASONS` frozenset (every reason code emitted by `trend_methods.py` / `_trend_multi_factor`: `'ok'`, `'insufficient_bars'`, `'invalid_bar_data'`, `'insufficient_confirmed_swings'`, `'insufficient_bars_for_adx'`, `'zero_atr_latest_bar'`, `'di_tie'`, `'di_spread_below_min'`, `'di_opposes_direction'`, `'weak_adx'`, `'no_rs_references'`, `'partial_rs_references'`, `'benchmark_endpoint_mismatch'`, `'missing_as_of_timestamp'`, `'undated_benchmark_with_as_of'`, `'duplicate_bar_key'`, `'market_benchmark_unavailable'`, `'formula_not_enabled'`, `'invalid_trend_methods_config'`, `'unsupported_horizon_preset'`, `'unknown_trend_method'`, `'incomplete_factors'`, `'missing_primary_evidence'`, `'conflicting_primary_frames'`, `'indeterminate_alignment'`).
  - Add `'input_bars'` to `_DOMAINS['source']` (line 65, FU-F2) so `higher_timeframe`'s `detail["source"] = "input_bars"` tag is preserved.
  - Add timeframe domains for the frozen `preset_params` keys in `explanation["components"]["trend"]["config"]` (FU-F3): `'dominant_timeframe'`, `'primary_timeframes'`, `'pullback_timeframe'`, `'trigger_timeframe'` allowing `{'5min', '15min', '1h', '4h', 'daily', 'weekly', 'monthly'}`.
  - Add `'rs_market_benchmark'` to the `_TICKER` key set in `_safe_string` (line 111, FU-F3) so `'SPY'` (or any valid ticker benchmark) in `preset_params` is preserved.
  - Add a round-trip test verifying `project()` retains EVERY key of `MultiFactorTrendResult.to_detail_dict()`, `explanation["components"]["trend"]["config"]` (including `preset_params`), AND the 3 new `caps[].name` entries with zero unexpected `*_unavailable: True` markers.

### 4. Parity, Directional, Strength, Conflict & Cross-Instrument Fixtures

- `backend/tests/fixtures/trend_methods_p023.json`: deterministic synthetic fixtures covering:
  - Strong bullish uptrend (aligned MAs, positive slopes, rising HH/HL swings, ADX >= 25 with `+DI > -DI`, outperforming market/sector/self).
  - Strong bearish downtrend (mirrored).
  - High ADX with opposing DI (`+DI < -DI` on Bullish with ADX > 30 → directional credit MUST be `0.0`).
  - Trailing flat bar where `atr_s[-1] == 0` after an uptrend (F7 → `directional_strength` returns `Unavailable`, never stale `100.0`).
  - Reversal warning / broken swing structure.
  - Dual-primary conflicts (`SemiAnnual`: weekly supports + monthly opposes → `Conflicting` / no PASS; `Annual`: monthly opposes + weekly supports → `Countertrend`).
  - Missing references and mismatched endpoint dates (F6 → `None`, distinct from negative RS weakness `0.0`).
  - Look-ahead trap (future swing pivot, future benchmark bars, and future HTF bars after `as_of_index` must NOT affect score or appear in `confirmed_swings`, F5).
- `backend/tests/test_trend_methods.py`: unit + config-validation + comparison tests (all 6 presets, `as_of_index` no-look-ahead across bars/benchmarks/HTF + `bool` rejection, endpoint-aligned RS, flat-bar ADX `None`, `bars_timeframe` gating, exact hand-checked factor math, contribution reconciliation, unknown method refused, activation gate refused while `enabled: false`, `enabled: true` without `"approved"`/`approved_versions` refused, non-finite/bool YAML rejected, Classic `scoring_rules.yaml` unchanged).
- `backend/tests/test_stock_scorer_trend_parity.py`:
  - Reproduces Classic `additive`/`crossover`/`relative_strength` snapshots (byte/number parity against `5e9a57418` golden values captured before changing code — never regenerated!).
  - Cross-instrument parity: `score_stock(..., scoring_mode="stock")` vs `score_stock(..., scoring_mode="options")` on identical shared inputs produce identical `trend` RuleResult (`score`, `status`, `measured`, `detail`) across all 4 methods, while instrument scores remain independent.
  - Explanation config freeze test (F4): `multi_factor` freezes `trend_methods.yaml` values in `explanation["components"]["trend"]["config"]`, never Classic `cfg["trend"]`.
  - Router integration (F2, F3, F8, F9, R2-F1, R2-F2, R2-F4, R2-F6): both `scan.py` and `stock_scan.py` pass `_effective_horizon_preset(req)` (including legacy `ScanRequest.horizon_preset` AND legacy `StockScanRequest.params_horizon="SemiAnnual"` without `horizon_settings`) and `bars_timeframe="daily"`, fail closed on `"Custom"` with `multi_factor`, refuse disabled `multi_factor` on `Swing`, `Position`, AND `Intraday` (no PASS leak, no fabricated reject score, exact `direction_conviction_unmeasured:` bucket + `observe_terminal` call, `StockExplanation` preserves `trend_score_withheld`/`composite_score_unavailable`, `build_verdict` hides score when `composite_score_unavailable=True`), and pass `trend_bars=bars[-MULTI_FACTOR_TREND_WINDOW_BARS:]` (252 bars, keeping `pullback`/`trigger`/`vol` on `bars[-120:]` in `stock_scan.py`) so `SemiAnnual`/`Annual` `self` RS matches `scan.py`.
  - Lifecycle (F1, R2-F5): `scan_report_lifecycle.project()` preserves `'multi_factor'` in BOTH `method` and `trend_method`, plus `alignment`, `factors[].name`, and `factors[].state` on a full `MultiFactorTrendResult.to_detail_dict()` payload.

## Ticket Plan (3 thin end-to-end slices)

1. **T1 — Versioned config & pure multi-factor trend engine** (`backend/config/trend_methods.yaml`, `backend/app/scoring/trend_methods.py`, `backend/tests/fixtures/trend_methods_p023.json`, `backend/tests/test_trend_methods.py`).
2. **T2 — `stock_scorer.py` gated four-method dispatch, config freeze & parity tests** (`backend/app/scoring/stock_scorer.py`, `backend/tests/test_stock_scorer_trend_parity.py`). Blocked by T1.
3. **T3 — Both scan routers, `StockExplanation`, `analysis_verdict`, report lifecycle & cross-instrument integration tests** (`backend/app/schemas/__init__.py`, `backend/app/services/analysis_verdict.py`, `backend/app/routers/scan.py`, `backend/app/routers/stock_scan.py`, `backend/app/services/scan_report_lifecycle.py`, `backend/tests/test_stock_scorer_trend_parity.py`). Blocked by T2.

## Verification & Sabotage Plan

- Python 3.11 (`backend\.venv\Scripts\python.exe`): run `pytest` on all new tests + `test_stock_scorer_*`, `test_trend_scoring.py`, `test_overrides.py`, `test_p3a_scan_sizing_signals.py`, `test_p3c_options_direction_unmeasured.py`, `test_docc4_config_health.py`, `test_config_loader.py`, `test_config_score_thresholds.py`, `test_scan_report_lifecycle.py`, `test_analysis_verdict.py`, `test_horizon_profiles.py`.
- Sabotage checks (each must turn tests red before revert):
  1. Remove `enabled` activation gate in `trend_methods.py` / `stock_scorer.py`.
  2. Award ADX credit when DI opposes direction (Q11) or reuse stale DI when `atr_s[-1] == 0` (F7).
  3. Include unconfirmed swing pivot or future benchmark/HTF bars past `as_of_index` (Q10, F5).
  4. Skip RS start-endpoint date match (F6).
  5. Renormalize weights when a required factor is missing (Q41).
  6. Drop Q43 `Conflicting` cap so opposing primary frames can PASS.
  7. Restore silent `_trend_crossover` fallthrough for unknown `trend_method`.
  8. Remove unmeasured `multi_factor` drop on `Intraday` (F3).
  9. Remove `'multi_factor'` from `_DOMAINS['method']` (F1).

## Audit & Review Record

- **Plan audit round 1** (`13b63f713`, fresh independent auditor `5a5dba3b-7333-4137-84f3-fc1d231f0c1c`): **9 gate findings (F1–F9)** — all verified against real code and fixed above.
- **Plan audit round 2** (`13b63f713..f4686f8fa`, fresh independent auditor `1b1be427-f907-4f08-b16f-5c0010001f25`): **6 gate findings (R2-F1–R2-F6)** — all verified against real code and fixed above.
- **Plan audit round 3** (`f4686f8fa..e65866258`, fresh independent auditor `9e074151-438a-42a0-80a1-3a43714e6777`): **5 gate findings (R3-F1–R3-F5)** — hit 3-round cap; Kenneth approved fixing them and opening a follow-up plan audit stage (2026-12-25 chat). All 5 fixed above:
  - `R3-F1`: Normalized `weekly`/`monthly` `_bar_key` to period-end NYSE trading day (`last_trading_day_of_week`/`last_trading_day_of_month`).
  - `R3-F2`: Intraday cross-TF `as_of_cutoff` now compares bar completion UTC epochs via `_INTRADAY_COMPLETION_SECONDS`.
  - `R3-F3`: `_effective_horizon_preset(req)` now uses `resolve_params_horizon(params_horizon, horizon, hold_max_days)` for legacy `StockScanRequest`/`StockAnalysisRequest`.
  - `R3-F4`: Added all remaining `MultiFactorTrendResult` string domains, `threshold_version` regex, `_MULTI_FACTOR_REASONS` frozenset (including `'reasons'`), and the 3 new `caps[].name` values to `scan_report_lifecycle.py`.
  - `R3-F5`: Added `@model_serializer(mode='wrap')` on `StockExplanation` omitting `trend_score_withheld`/`composite_score_unavailable` when `None` so Classic `card["stockExplanation"]` matches `stock_results[-1].explanation` (`test_scan_stop_cost.py:170`).
  - Also folded in R3's T3 note on `stock_scan.py:1165-1171` (single `if _is_trend_method_unmeasured(card):` branch, no duplicate `direction_conviction` flag).
- **Follow-up plan audit round 1** (`49d2e18f5..c6137831d`, fresh independent auditor `6d18522b-c1d9-4066-a42a-ad765686981c`): **3 gate findings (FU-F1–FU-F3)** — all fixed above:
  - `FU-F1`: Intraday cross-TF cutoff now uses `_NOMINAL_SPAN_SECONDS[bars_timeframe]` (`"4h": 14400`) for `as_of_end` and `_INTRADAY_COMPLETION_SECONDS[tf]` (`"4h": 18000`) for `tf_end`, matching `composite_trigger_evaluator.py:80-83` (while `tf == bars_timeframe` compares `bar_start <= as_of_start`).
  - `FU-F2`: Added `'input_bars'` to `_DOMAINS['source']` (`scan_report_lifecycle.py:65`).
  - `FU-F3`: Added `'dominant_timeframe'`, `'primary_timeframes'`, `'pullback_timeframe'`, `'trigger_timeframe'` to `_DOMAINS`, added `'rs_market_benchmark'` to the `_TICKER` key set (`scan_report_lifecycle.py:111`), and included `explanation["components"]["trend"]["config"]` in the round-trip test.
- **Follow-up plan audit round 2** (`c6137831d..1ac1dfac1`, fresh independent auditor `3bd7b317-2662-4cb0-9719-a507f164b7f3`): **CLEAN — 0 gate findings.** All three fixes (`FU-F1`–`FU-F3`), cross-TF look-ahead bounds, `composite_trigger_evaluator` import purity, and every key of `explanation["components"]["trend"]["config"]` verified against real code.
- **Tickets:** `#1142` (T1, `21a835100`), `#1143` (T2, `01fbf72b5`), `#1144` (T3, `17ac39dd2`) — all built test-first and closed.
- **Single code review** (`fb8f55308..17ac39dd2`, parallel Standards `115cd932` + Spec `172ec506`): fixed in `5f9d7ded9` (620 backend tests passed).
- **Code audit round 1** (`fb8f55308..5f9d7ded9`, fresh independent auditor `8ea58f27-2fc6-40b5-9d7b-f91e1d31ceaa`): **3 gate findings** (`latest_frame_keys` intraday keys stripped; fabricated `StockAnalysisOut.stock_score` + `verdict_history` snapshot; `compare_trend_methods` unaligned Classic benchmark) — all 3 fixed in `6e7717f1c` (242 backend tests passed, frontend `npm run typecheck` clean).
- **Code audit round 2** (`5f9d7ded9..6e7717f1c`, fresh independent auditor `7e123f20-4e67-4af8-942e-5675f46b309a`): **1 gate finding** (`R2-F1`: `compare_trend_methods` checked dict lookup rather than positional `[-1]` / `[-(rs_p + 1)]` endpoints for Classic `_roc`) — fixed in `26d5b3d5a` (114 backend tests passed).
- **Code audit round 3** (`6e7717f1c..26d5b3d5a`, fresh independent auditor `1a93010a-b55e-4384-a632-128e000151ef`): **1 gate finding (`R3-COMPARE-RS-NONE-TIMEFRAME-BYPASS`) — OPEN at 3-round code cap:**
  - In `backend/app/scoring/trend_methods.py:1537-1548`, `bars_timeframe` defaults to `None`; when `bars_timeframe is None` and `as_of_index is None`, the guard `if bars_timeframe is not None and classic_bench:` is skipped, bypassing both positional endpoint alignment and the `rs_p < 1` check. (`compare_trend_methods` currently has zero callers in `backend/app/` — tests only.)
  - Suggested 2-line fix: change `if bars_timeframe is not None and classic_bench:` to `if classic_bench:` and add `bars_timeframe is None` to the drop condition.
- **Follow-up code audit stage** (opened by Kenneth's untagged approval on #940, 2026-12-30 06:20Z):
  - Fix `93566b82f`: the Classic benchmark guard in `compare_trend_methods` always runs and drops the benchmark when `bars_timeframe is None` (2 regression tests). Same commit: `/analyze-stock` reads `card.explanation` via `getattr`, as `_stock_explanation_out` already does; the direct read added in `17ac39dd2` (#1144) had broken `tests/test_confidence_unvalidated.py::test_analyze_stock_endpoint_shows_the_unvalidated_flag` (passes on `integration/trend-validation-875`).
  - **Follow-up code audit round 1** (`26d5b3d5a..93566b82f`, fresh independent auditor, Claude Opus 5.5): **CLEAN — 0 gate findings.** Sabotage check: reverting the outer guard turns both new tests red; reverting the `getattr` line turns `test_analyze_stock_endpoint_shows_the_unvalidated_flag` red; tree restored.
  - Full backend suite on that head then showed 2 regressions from the build (#940 comment). Kenneth approved both fixes in chat (2026-12-30): `9dcab5e4f` (preset helper moved to `services/horizon_profiles.py`), `563d0624d` (multi-factor reason codes kept only under a multi-factor detail; narrows R3-F4 above).
  - **Follow-up code audit round 2** (`feea6abc0..563d0624d`, fresh independent auditor, Claude Opus): **CLEAN — 0 gate findings.** Sabotage check: every break of either fix turned tests red. Full backend suite at `563d0624d`: 15105 passed, 16 skipped, 1 failed (`test_verdict_files::test_committed_lock_equals_a_fresh_generation`, also failing on the integration base).
