# P02 · #940 Compare four trend methods across Stocks and Options

[gemini · board-worker] Slice plan for #875 / #940 (P02.3). Branch `board/trend-validation-p02-940-78e4e046`, base `integration/trend-validation-875` at `5e9a57418` (PR #1134 merged, #939 closed). Claim `TREND-VALIDATION-P02`. PR into `integration/trend-validation-875`. **Door: two-way.** This slice adds a versioned, **disabled-by-default** multi-factor trend threshold file (`backend/config/trend_methods.yaml`), a pure multi-factor trend and cross-method comparison module (`backend/app/scoring/trend_methods.py`), opt-in gated dispatch in `backend/app/scoring/stock_scorer.py`, `horizon_preset` forwarding and fail-closed gating in `backend/app/routers/scan.py` and `backend/app/routers/stock_scan.py`, `'multi_factor'` enum admission in `backend/app/services/scan_report_lifecycle.py`, and regression/parity/fixture tests. It does **not** enable `multi_factor` in production, change Classic defaults or outputs, touch `scoring_rules.yaml` or `SCORING_VERSION`, touch money/broker orders/DB schema/deleting data/outbound messages/safety rules, or make any UI change. The door becomes **one-way** if the build enables `multi_factor` for live scans, changes any Classic score/status/weight/threshold, or edits any order/risk/notification/phone path.

**Status: plan drafted; awaiting fresh independent plan audit round 1.**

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
- **Out of scope:** Step 3 UI controls (visual batch A, preview approval required), `setup_assessment.py` / Pullback Stage (P03.1), pre-filter retention (P03.2), DB schema/history (P04), enabling `Enhanced`/`Comparison` HTTP requests (P02.1 keeps them refused), changing `scoring_rules.yaml` or `SCORING_VERSION`.

## Today (base `5e9a57418`)

- `backend/app/scoring/stock_scorer.py`:
  - Three trend methods: `_trend_additive`, `_trend_crossover`, `_trend_relative_strength`.
  - `_rule_trend` silently falls through to `_trend_crossover` for any unknown `method` string (line 476).
  - `resolve_rs_benchmark(horizon, overrides)` returns the benchmark name only for `relative_strength`.
  - `score_stock(...)` does not accept `horizon_preset`, `trend_methods_config`, `sector_benchmark_candles`, `primary_series_bars`, or `allow_trial_multi_factor`.
  - `score_stock(...)` caps `final_status` only on `pullback`, `confidence`, `regime`, `fundamentals` — NOT on `trend`.
  - `explanation` already freezes `weights`, `components` (with unrounded `contribution = raw_score * weight`), `caps`, `gate_config`, `unrounded_score`, `rounding`, `pass_threshold`, `caution_threshold`.
  - `SCORING_VERSION = "2026-12-17.1"` (unchanged for Classic).
- `backend/app/scoring/trend_assessment.py` (from P02.2 / #939):
  - Exports `TIMEFRAME_SPECS`, `resolve_timeframe_spec`, `AsOfSeries`, `TrendInputBundle`, `validate_as_of_series`, `aggregate_settled_bars`.
- `backend/app/routers/scan.py`:
  - Calls `score_stock` at two sites (`card_pre` line 872, `card` line 979), passing `candles` (full fetched list) and `_aligned_benchmark(rs_benchmark, candles)`. Does not pass `horizon_preset`.
- `backend/app/routers/stock_scan.py`:
  - Calls `score_stock` at two sites (`_analyze_core` line 1157, `_process_stock` line 1734), passing `bars[-120:]` and `_aligned_benchmark(rs_benchmark_candles, bars[-120:])`. Does not pass `horizon_preset`.
  - `_direction_conviction_drop` (line 386) removes `measured=False` trends as `direction_conviction_unmeasured` when `min_trend is not None`, and returns `None` when `min_trend is None` (Intraday).
- `backend/app/services/scan_report_lifecycle.py`:
  - `_DOMAINS['trend_method']` (line 45) allows only `{'crossover', 'additive', 'relative_strength'}`.
- `backend/config/scoring_rules.yaml`:
  - Classic config watched by `config_health.py` (`HORIZON_KEYS` is closed). Left **completely untouched** for Classic byte/number parity.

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
- `weights`: exact 6 keys (`ma_alignment`, `slopes`, `market_structure`, `directional_strength`, `relative_strength`, `higher_timeframe`), all finite nonnegative numbers (not bool), `abs(sum - 1.0) <= 1e-9`.
- `status_thresholds`: exact `{"pass", "caution"}`, finite, `0 <= caution < pass <= 100`; `minimum_trend_qualification`: finite in `[0, 100]`.
- `horizons`: exact 6 keys matching `TIMEFRAME_SPECS` keys; for each preset, `tuple(primary_timeframes) == spec.primary`, `dominant_timeframe == spec.primary[0]`, `pullback_timeframe == spec.pullback`, `trigger_timeframe == spec.trigger`; `ma_type in {"EMA", "SMA"}`; positive ints (not bool) with `fast_ma < mid_ma < slow_ma`; `slope_lookback >= 2`, `slope_flat_pct >= 0`; `swing_left >= 1`, `swing_right >= 1`; `adx_period >= 2`, `0 < adx_caution < adx_pass`, `adx_di_min_spread >= 0`; `rs_period >= 1`, `rs_caution_pct < rs_pass_pct`, non-empty `rs_market_benchmark`; `htf_ma_period >= 2`, `htf_slope_lookback >= 2`.

### 2. Pure Multi-Factor Trend Engine & Cross-Method Comparison (`backend/app/scoring/trend_methods.py`)

Zero I/O except `load_trend_methods_config(path=None)` (cached via `lru_cache(maxsize=1)` when `path is None`, never mutates returned dicts via `copy.deepcopy`). Uses `trend_assessment.TIMEFRAME_SPECS` for preset timeframes and reuses `stock_scorer._ema`, `_sma`, `_slope`, `_wilder_smooth`, `_roc` (imported inside helper functions or shared cleanly with zero circular imports).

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

#### Exact Input Validation
- Helper `_finite_bar_ohlc(bar)` rejects `bool`, `None`, `NaN`, `Inf`, non-positive `open`/`high`/`low`/`close`, or `high < max(open, close, low)` / `low > min(open, close, high)`. Any invalid bar inside the input series causes affected factors to fail closed (`state="Unavailable"`, `reason="invalid_bar_data"`).
- `as_of_index: int | None = None`: when provided, truncates `bars` to `bars[: as_of_index + 1]` before computing ANY indicator or swing confirmation (strict no-look-ahead guarantee; invalid negative or out-of-range raises `ValueError`).
- `horizon_preset`: must be one of the 6 keys of `TIMEFRAME_SPECS`. If caller passes `None`, map `"Intraday" -> "Intraday"`, `"Swing" -> "Swing"`, `"Position" -> "Position"`; any other value raises `ValueError`.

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
4. **`directional_strength` (0.15, Q11):**
   - Helper `directional_adx_di(bars, period) -> tuple[float, float, float] | None` using exact Wilder smoothing matching `stock_scorer._wilder_smooth` / `_adx`. Requires `len(bars) >= 2 * period + 1` (so the Wilder ADX seed has `period` DX values); if fewer bars or any `atr_v == 0` leaves insufficient DX values, returns `None` (`Unavailable`, `"insufficient_bars_for_adx"`).
   - `di_supports`:
     - Bullish: `(plus_di - minus_di) > adx_di_min_spread` (strictly greater when spread is `0.0`, so exact tie gives `False`).
     - Bearish: `(minus_di - plus_di) > adx_di_min_spread`.
   - **Q11 invariant:** if `not di_supports`, `raw_score = 0.0`, `reason = "di_tie"` if `plus_di == minus_di` else `"di_opposes_direction"` (even if `adx >= 60`).
   - If `di_supports`:
     - `adx >= adx_pass` → `100.0`
     - `adx >= adx_caution` → `50.0 + 50.0 * (adx - adx_caution) / (adx_pass - adx_caution)`
     - `adx < adx_caution` → `0.0` (`reason = "weak_adx"`).
5. **`relative_strength` (0.15, Q12):**
   - Stock ROC: `_roc(closes, rs_period)`. Requires `len(closes) > rs_period`.
   - Three independent references:
     - `market`: `market_benchmark_closes` (if provided and `len > rs_period` and finite). Note: when callers pass bar dicts via `score_stock`, `_aligned_benchmark` already ensures date alignment.
     - `sector`: `sector_benchmark_closes` (if provided and `len > rs_period` and finite).
     - `self`: stock's own prior non-overlapping window `closes[: -rs_period]` (requires `len(closes) >= 2 * rs_period + 1`).
   - For each available ref: `diff = stock_roc - ref_roc` (negated for Bearish), mapped linearly from `[rs_caution_pct, rs_pass_pct]` → `[0.0, 100.0]` clamped to `[0.0, 100.0]`.
   - Track `market_available`, `sector_available`, `self_available`, per-ref `diff`, and per-ref `score` (`None` when unavailable, never `0.0` or `50.0`).
   - All 3 unavailable → `raw_score=None, state="Unavailable", reason="no_rs_references"`.
   - 1 or 2 available → `raw_score = mean(available_scores), state="Partial", reason="partial_rs_references"`.
   - All 3 available → `raw_score = mean(available_scores), state="Complete", reason="ok"`.
6. **`higher_timeframe` (0.10, Q8 / Q14 / Q43):**
   - Uses `primary_series_bars: Mapping[str, list[dict]] | None`.
   - If a preset has a single primary frame (e.g., `Swing`: `daily`) and `primary_series_bars` omits it, `daily` defaults to `bars` **only** when `timeframe == "daily"` and the caller is on daily bars (explicitly tagged `source="input_bars"`). Any missing non-input frame (`weekly`, `monthly`, `1h`) is strictly `"unavailable"` — never synthesized or defaulted to neutral!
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
    - `sector_benchmark_candles: list[dict] | None = None`
    - `primary_series_bars: dict[str, list[dict]] | None = None`
    - `trend_methods_config: dict | None = None`
    - `allow_trial_multi_factor: bool = False`
  - **Fix silent fallthrough in `_rule_trend`:**
    - `"additive"` → `_trend_additive` (unchanged)
    - `"crossover"` → `_trend_crossover` (unchanged)
    - `"relative_strength"` → `_trend_relative_strength` (unchanged)
    - `"multi_factor"` → `_trend_multi_factor(...)`:
      - Loads `trend_methods_config or load_trend_methods_config()` (if load/validation fails, returns `RuleResult("trend", "REJECT", 0, {"method": "multi_factor", "reason": "invalid_trend_methods_config", "error": str(exc)}, measured=False)`).
      - **Activation gate:** if `not cfg_mf["enabled"]` and `not allow_trial_multi_factor`, returns `RuleResult("trend", "REJECT", 0, {"method": "multi_factor", "reason": "formula_not_enabled", "threshold_version": cfg_mf["threshold_version"], "approval_status": cfg_mf["approval_status"], "approved": False, "score": None, "unrounded_score": None}, measured=False)`.
      - Otherwise evaluates `evaluate_multi_factor_trend(...)`; if `not mf.measured`, returns `RuleResult("trend", "CAUTION", 0, mf.to_detail_dict(), measured=False)`; else `RuleResult("trend", mf.status, mf.score, mf.to_detail_dict(), measured=True)`.
    - any other value → `RuleResult("trend", "REJECT", 0, {"method": method, "reason": "unknown_trend_method"}, measured=False)` (no silent crossover fallback!).
  - **Prevent `PASS` bypass on disabled/unknown/unmeasured/conflicting `multi_factor`:**
    - After `raw_status` is computed (and ONLY when `trend_result.detail.get("method") in ("multi_factor",) or trend_result.detail.get("reason") == "unknown_trend_method"`):
      - If `reason in ("formula_not_enabled", "unknown_trend_method", "invalid_trend_methods_config")`: cap `final_status = _worse(final_status, "REJECT")` and record cap `"trend_method_gate"`.
      - Else if `not trend_result.measured`: cap `final_status = _worse(final_status, "CAUTION")` and record cap `"multi_factor_incomplete"`.
      - Else if `trend_result.detail.get("alignment") in ("Conflicting", "Countertrend", "Opposite", "Emerging")`: cap `final_status = _worse(final_status, "CAUTION")` and record cap `"trend_alignment"`.
    - **Classic parity:** when `method` is `"additive"`, `"crossover"`, or `"relative_strength"`, NONE of these new branches execute — `score`, `status`, `rules`, `volume_bonus`, and `explanation` (every key and value except `evaluated_at`) are **100% identical** to base `5e9a57418`.
  - Keep `SCORING_VERSION = "2026-12-17.1"` and `resolve_rs_benchmark` unchanged.
- **`backend/app/routers/scan.py` & `backend/app/routers/stock_scan.py`:**
  - Shared helper `_effective_horizon_preset(req) -> str | None` in `stock_scan.py` (imported by `scan.py`): returns `req.horizon_settings.horizon_preset` if `getattr(req, "horizon_settings", None)` is not None, else `None`.
  - Pass `horizon_preset=_effective_horizon_preset(req)` at all 4 `score_stock` call sites (`scan.py`: `card_pre`, `card`; `stock_scan.py`: `_analyze_core`, `_process_stock`).
  - Neither router exposes `allow_trial_multi_factor` or `trend_methods_config` on HTTP requests — so HTTP callers requesting `overrides={"trend_method": "multi_factor"}` while `enabled: false` fail closed identically on both routers (cannot earn `PASS` on any horizon, including Intraday).
- **`backend/app/services/scan_report_lifecycle.py`:**
  - Add `'multi_factor'` to `_DOMAINS['trend_method']` so saved reports preserve the method name instead of stripping it.

### 4. Parity, Directional, Strength, Conflict & Cross-Instrument Fixtures

- `backend/tests/fixtures/trend_methods_p023.json`: deterministic synthetic fixtures covering:
  - Strong bullish uptrend (aligned MAs, positive slopes, rising HH/HL swings, ADX >= 25 with `+DI > -DI`, outperforming market/sector/self).
  - Strong bearish downtrend (mirrored).
  - High ADX with opposing DI (`+DI < -DI` on Bullish with ADX > 30 → directional credit MUST be `0.0`).
  - Reversal warning / broken swing structure.
  - Dual-primary conflicts (`SemiAnnual`: weekly supports + monthly opposes → `Conflicting` / no PASS; `Annual`: monthly opposes + weekly supports → `Countertrend`).
  - Missing references (missing market/sector benchmark → `None`, distinct from negative RS weakness `0.0`).
  - Look-ahead trap (future swing pivot confirmed after `as_of_index` must NOT appear in `confirmed_swings` or affect score).
- `backend/tests/test_trend_methods.py`: unit + config-validation + comparison tests (all 6 presets, custom `as_of_index` no-look-ahead, exact hand-checked factor math, contribution reconciliation, unknown method refused, activation gate refused while `enabled: false`, `enable: true` without `"approved"`/`approved_versions` refused, Classic `scoring_rules.yaml` unchanged).
- `backend/tests/test_stock_scorer_trend_parity.py`:
  - Reproduces Classic `additive`/`crossover`/`relative_strength` snapshots (byte/number parity against `5e9a57418` golden values captured before changing code — never regenerated!).
  - Cross-instrument parity: `score_stock(..., scoring_mode="stock")` vs `score_stock(..., scoring_mode="options")` on identical shared inputs produce identical `trend` RuleResult (`score`, `status`, `measured`, `detail`) across all 4 methods, while instrument scores remain independent.
  - Router integration: both `scan.py` and `stock_scan.py` pass `horizon_preset` and refuse disabled `multi_factor` on `Swing`, `Position`, AND `Intraday` (no PASS leak).
  - Lifecycle: `scan_report_lifecycle` preserves `'multi_factor'` in `_DOMAINS['trend_method']`.

## Ticket Plan (3 thin end-to-end slices)

1. **T1 — Versioned config & pure multi-factor trend engine** (`backend/config/trend_methods.yaml`, `backend/app/scoring/trend_methods.py`, `backend/tests/fixtures/trend_methods_p023.json`, `backend/tests/test_trend_methods.py`).
2. **T2 — `stock_scorer.py` gated four-method dispatch & parity tests** (`backend/app/scoring/stock_scorer.py`, `backend/tests/test_stock_scorer_trend_parity.py`). Blocked by T1.
3. **T3 — Both scan routers, report lifecycle & cross-instrument integration tests** (`backend/app/routers/scan.py`, `backend/app/routers/stock_scan.py`, `backend/app/services/scan_report_lifecycle.py`, `backend/tests/test_stock_scorer_trend_parity.py`). Blocked by T2.

## Verification & Sabotage Plan

- Python 3.11 (`backend\.venv\Scripts\python.exe`): run `pytest` on all new tests + `test_stock_scorer_*`, `test_trend_scoring.py`, `test_overrides.py`, `test_p3a_scan_sizing_signals.py`, `test_p3c_options_direction_unmeasured.py`, `test_docc4_config_health.py`, `test_config_loader.py`, `test_config_score_thresholds.py`, `test_scan_report_lifecycle.py`, `test_analysis_verdict.py`, `test_horizon_profiles.py`.
- Sabotage checks (each must turn tests red before revert):
  1. Remove `enabled` activation gate in `trend_methods.py` / `stock_scorer.py`.
  2. Award ADX credit when DI opposes direction (Q11).
  3. Include unconfirmed swing pivot past `as_of_index` (Q10).
  4. Renormalize weights when a required factor is missing (Q41).
  5. Drop Q43 `Conflicting` cap so opposing primary frames can PASS.
  6. Restore silent `_trend_crossover` fallthrough for unknown `trend_method`.
  7. Remove `final_status` cap on disabled `multi_factor` for Intraday.

## Audit & Review Record

- Plan audit round 1: pending.
