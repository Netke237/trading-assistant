# P07.2 · #953 Explain portfolio overlap and exposure uncertainty

[gemini] Slice plan for #875 / #953 (P07.2). Branch `board/trend-validation-p07-2-6d639879`, base `sync/trend-validation-main-20261231` at `bc2d340ac` (PR #1171 into `integration/trend-validation-875`). Claim `TREND-VALIDATION-P07-2`. **Door: two-way.** Size L, complexity 4, P2.

Started as an **isolated backend + plan slice** per Kenneth's chat approval while native blocker `#952` (P07.1 `R/analysis` / `analysisStore.ts`) remains open and unchanged. Batch D UI preview approval is still required before any substantial UI work.

## Scope

One new pure, read-only, informational backend module `backend/app/services/portfolio_overlap.py` with tests `backend/tests/test_portfolio_overlap.py`.

- **Reuses (read-only, zero edits):**
  - `app.services.portfolio_exposure.capacity_positions` and `app.services.portfolio_exposure._uncovered_notional` (via an explicit ORM+holds adapter) for the enforceable capacity baseline.
  - `app.services.portfolio_risk.check_position_risk` and `app.services.portfolio_risk.PortfolioPosition` for the read-only enforceable risk readout when inputs satisfy its contract.
  - `app.services.portfolio_performance._contract_multiplier` convention (`|STOCK` → `1`), tightened so unrecognized contract formats never silently default to `100`.
  - `app.services.premium_stop.is_short_stock_position` for translating ORM `PortfolioPositionModel` rows where Bearish `|STOCK` stores positive `qty` in DB.
  - `app.data.sector_map.sector_for_symbol` and `app.data.index_lists` (`load_rows`, `read_retired`) inside an optional pure-input loader helper `load_classification_map(symbols)`. (Seed `sp500.csv` has no `industry` column; `ndx100.csv` and `dow30.csv` do — missing/empty/`Unknown` stays `None`.)
- **Zero changes to:** `portfolio_exposure.py`, `portfolio_risk.py`, `risk_rules.yaml`, `routers/portfolio.py`, `models/portfolio.py`, DB schemas/migrations, broker/order paths, mobile access rules, or frontend UI. Nothing calls `portfolio_overlap.py` in this slice; it introduces zero new vetoes and cannot alter enforceable risk checks or order eligibility.

Sources: [plan.md](plan.md) P07.2, [decisions.md](decisions.md) Q51 & Q52, [acceptance.md](acceptance.md) Batch D & Gate 03/19, [#953](https://github.com/Netke237/trading-assistant/issues/953).

Out of scope: P07.1 run-linked Analysis UI (`#952`), P07.3 trade-to-evidence linking (`#954`), live FX/quote fetching, frontend components (gated on Batch D preview approval), short-option margin/max-loss modeling, and changing any enforceable risk rule.

## Sign, Units & Precision Rules

1. **Signed quantity (`signed_qty`).** Strictly `int` (reject `bool`, `float`, `str`), non-zero:
   - `signed_qty > 0` = long contract/shares; `signed_qty < 0` = short contract/shares; `0` = invalid (`invalid_signed_qty`).
   - ORM adapter `holdings_from_orm(rows, holds=(), *, ...)` translates `PortfolioPositionModel` rows:
     - Positive `qty` on `|STOCK` with `direction == "Bearish"` (per `is_short_stock_position`) → `signed_qty = -qty`.
     - Positive `qty` on `|STOCK` with `direction == "Bullish"` → `signed_qty = +qty`.
     - Positive `qty` on `|STOCK` with any other `direction` → `signed_qty = None` (`invalid_direction`).
     - Positive `qty` on option contracts → `signed_qty = +qty`; `instrument_kind` comes from parsed contract right (`"C"` → `"call"`, `"P"` → `"put"`, else `"unknown"`). Note: Bearish option rows in this repo are **long puts**, NOT short calls; if a contract is a call with `direction == "Bearish"` or a put with `direction == "Bullish"`, keep `signed_qty = +qty` (long option) and add a `direction_contract_mismatch` warning (do not flip the sign!).
     - Negative `qty` on an ORM row: **never silently dropped** (unlike `orm_positions_to_risk`). If `|STOCK` with `direction == "Bearish"`, reject sign as `ambiguous_short_sign` (`signed_qty = None`); otherwise preserve `signed_qty = qty` and emit `negative_orm_qty` warning.
     - `qty == 0`, non-int, `bool`, or `None` → `signed_qty = None` (`invalid_signed_qty`).
2. **Multiplier (`multiplier`).** Strictly `int > 0` (not `bool`). Resolution order:
   - Explicit `multiplier` supplied by caller → `multiplier_source = "explicit"` (reject non-int / `bool` / `<= 0` → `None`, `invalid_multiplier`).
   - Else `contract_id.endswith("|STOCK")` → `1`, `multiplier_source = "stock_suffix"`.
   - Else recognized standard US equity option format `SYMBOL|YYYY-MM-DD|STRIKE|C|P` (valid ISO date, positive finite strike, right in `{"C", "P"}`) → `100`, `multiplier_source = "option_format"`.
   - Else → `None`, `multiplier_source = "unknown"` (`missing_multiplier`). Never silently default unknown formats to `100`.
3. **Currency & FX conversion (`FxRates`).**
   - `base_currency`: uppercase 3-letter ISO code (`^[A-Z]{3}$`); missing/invalid → `None` (`missing_base_currency`), marking all monetary totals and `%` unknown.
   - Holding/scenario `currency`: uppercase 3-letter ISO code; missing/invalid → `None` (`missing_currency`).
   - If `currency == base_currency` → `fx_rate = 1.0`, `fx_status = "identity"`.
   - Else look up finite `> 0` (non-`bool`) rate in `FxRates.rates_to_base[currency]` (units of `base_currency` per 1 unit of `currency`). Missing/invalid → `fx_rate = None`, `fx_status = "missing_fx_conversion"`.
   - `FxRates.as_of` (if present) must be timezone-aware UTC/offset datetime; naive datetimes are ignored and reported as `fx_age_status = "naive_timestamp"`.
4. **Quote age & basis.**
   - `quote_age_s = (now_utc - quote_as_of).total_seconds()` **only** when both `now_utc` and `quote_as_of` are timezone-aware datetimes. Missing or naive → `quote_age_s = None`, `quote_age_status = "unknown"`. Preserve negative `quote_age_s` if clock skew exists and mark `quote_age_status = "clock_skew"` (never clamp to `0`).
   - `price_basis` is preserved verbatim per leg (`"mid"`, `"last"`, `"bid"`, `"ask"`, `"entry"`, `"limit"`, or `None` → `"unknown"`).
5. **Dual exposure metrics (never conflated).**
   - **Notional / market value (`signed_notional_base`, `abs_notional_base`):**
     - `signed_notional_base = signed_qty * unit_price * multiplier * fx_rate` (requires valid `signed_qty`, finite `unit_price > 0`, valid `multiplier`, valid `fx_rate`).
     - `abs_notional_base = abs(signed_notional_base)`.
     - `capital_at_risk_base`:
       - Stock (long or short): labelled `abs_notional_base` (with note that short stock loss is theoretically unbounded; `capital_at_risk_basis = "stock_notional"`).
       - Long option (`instrument_kind in {"call", "put"}` and `signed_qty > 0`): `abs_notional_base` (`capital_at_risk_basis = "long_option_premium"`).
       - Short option (`signed_qty < 0`) or `instrument_kind == "unknown"`: `capital_at_risk_base = None` (`short_option_risk_unspecified` / `unknown_instrument_kind`).
   - **Underlying delta-dollar exposure (`delta_dollars_base`):**
     - Stock (`instrument_kind == "stock"`): `delta_used = 1.0`, `ref_price = underlying_price if valid else unit_price`.
       `delta_dollars_base = signed_qty * 1.0 * ref_price * multiplier * fx_rate`.
     - Option (`instrument_kind in {"call", "put"}`): requires explicit finite (non-`bool`) `option_delta` with valid sign/bounds (call: `0.0 <= delta <= 1.0`; put: `-1.0 <= delta <= 0.0`) AND explicit finite `underlying_price > 0` AND valid `signed_qty`, `multiplier`, `fx_rate`.
       `delta_dollars_base = signed_qty * option_delta * underlying_price * multiplier * fx_rate`.
       - Missing `option_delta` → `None` (`missing_contract_delta`). Never substitute `0.0`, `0.5`, or `1.0`.
       - Out-of-bounds/wrong-sign `option_delta` → `None` (`invalid_option_delta`).
       - Missing `underlying_price` → `None` (`missing_underlying_price`).
   - **Qualitative directional sign (`directional_sign`: `+1 | -1 | None`):**
     - Long stock / long call / short put → `+1` (bullish).
     - Short stock / long put / short call → `-1` (bearish).
     - `unknown` kind or invalid `signed_qty` → `None`.
     - Note: qualitative direction does **not** supply a numeric `delta_dollars_base`.
6. **Percent of portfolio.**
   - `pct_of_portfolio = (value_base / portfolio_value_base) * 100.0` (unrounded internally; callers format).
   - If `portfolio_value_base` is `None`, `bool`, non-finite, or `<= 0` → `None` (`missing_portfolio_value`). Never return `0.0` for missing denominator.

## Duplicate Holdings & Coverage Validation

Run before aggregation; never silently drop or merge distinct records:

1. **Duplicate `holding_id`** (non-empty `holding_id` appears more than once in `holdings`): record `ValidationIssue(code="duplicate_holding_id", ...)` and mark **all** portfolio-level, projected, delta, and group aggregates that include that ID as `None` (`unknown_reason="duplicate_holding_id"`).
2. **Linked `ExposureHold` coverage (`coverage_ref`).** When a hold references an existing open position's `holding_id` via `coverage_ref`, reuse `portfolio_exposure._uncovered_notional` semantics for the enforceable baseline (`capacity_positions`). For informational exposure, include only the **uncovered** portion (`hold_qty - min(covered_qty, open_qty)`); if `coverage_ref` matches no open position, keep full hold qty and emit `unmatched_coverage_ref` warning. If a hold lacks `coverage_ref` or links to a closed/missing row, keep full hold notional. Never double-count covered open rows.
3. **Multiple lots of the same `contract_id`** (distinct `holding_id`s): valid — keep both rows, **sum** their signed quantities/exposures, and record `duplicate_contract_lots` informational issue listing the `holding_id`s.
4. **Same `symbol` across different contracts** (e.g., `AAPL|STOCK` + `AAPL|2027-01-15|150|C`): group under `same_symbol` overlap.

## Overlap & Directional Classification (Q51)

For each bucket (`symbol`, `sector`, `industry`, `portfolio`):

- Track `member_ids`, `unknown_member_ids` (members whose required metric/classification is `None`), `existing_signed_notional_base`, `existing_delta_dollars_base`, `projected_signed_notional_base`, `projected_delta_dollars_base`, `delta_change_base`, and `%` of portfolio.
- **Tainting rule:** if **any** member contributing to a bucket has `None` for a metric (e.g., missing FX, missing multiplier, missing delta, invalid signed_qty, duplicate holding_id), that bucket's aggregate for that metric is `None` (never a partial sum disguised as the total), with `incomplete_members` listing the offending `holding_id`s and `unknown_reason`. Unaffected buckets keep their exact numeric values.
- **Classification uncertainty rule (sector / industry):** if the scenario's sector (or industry) is `None` → bucket `overlap_status = "unknown"` (`missing_scenario_classification`). If any existing holding has `sector is None` (or `industry is None`) and there is no confirmed same-sector (or same-industry) match → `overlap_status = "unknown"` (`incomplete_classification_coverage`), never `"none"`.
- **Overlap status (`overlap_status`):**
  - `"unknown"` — missing portfolio (`holdings is None`), missing/invalid scenario size or direction, duplicate `holding_id`, or classification uncertainty above.
  - `"none"` — known empty bucket (`0` existing members, no unknown classifications).
  - `"mixed"` — existing members have both positive and negative qualitative directions (or net existing delta is `0` with non-zero gross members).
  - `"same_direction"` — existing net direction matches scenario direction (non-zero, same sign).
  - `"opposing"` — existing net direction opposes scenario direction; also set `opposing_effect` to:
    - `"reduces_exposure"` when `|existing + scenario| < |existing|` and same sign as existing,
    - `"flips_direction"` when sign of `existing + scenario` flips to scenario's sign (or hits `0` → `"offsets_to_flat"`),
    - `"unknown"` when quantitative delta-dollars are unavailable on either side.
- Use `delta_dollars_base` when both existing net and scenario delta-dollars are known; otherwise fall back **only** to qualitative `directional_sign` for `same_direction` / `opposing` / `mixed` (with `direction_basis = "qualitative_sign"` and `opposing_effect = "unknown"`). Always record `direction_basis` (`"delta_dollars" | "qualitative_sign" | "unknown"`).

## Correlation Analysis (Q52)

Purely informational **underlying equity return correlation**, explicitly labelled `basis = "underlying_simple_returns"` (never confused with derivative/option risk).

- Inputs:
  - `return_series: Mapping[str, ReturnSeries] | None` where `ReturnSeries` carries `symbol`, `returns: Sequence[tuple[str, float]]` (exact ISO session date `YYYY-MM-DD`, simple return `(c_t - c_{t-1}) / c_{t-1}`), and `adjustment_basis: str | None`.
  - Helper `returns_from_closes(symbol, closes, *, adjustment_basis) -> ReturnSeries` computes simple returns strictly from consecutive strictly ascending session dates within the symbol's own series (never bridging a missing day as a single-day return without disclosure — callers pass actual bar dates). Duplicate dates or non-positive/non-finite closes raise/flag invalid series (`valid = False`, `reason = "invalid_price_series"`).
  - `overlap_window_days: int = 60` (must be `int >= 2`, else `ValueError`).
  - `min_paired_returns: int = 20` (must be `int`, `2 <= min_paired_returns <= overlap_window_days`, else `ValueError`).
  - `as_of_date: str | None = None` (ISO `YYYY-MM-DD`).
- **Window definition:**
  - Anchor dates strictly to `proposed.symbol`'s valid return dates `<= as_of_date` (or all valid dates if `as_of_date is None`).
  - Take the most recent `overlap_window_days` dates of `proposed.symbol` → `[window_start, window_end]`. (Prevents sparse peer history from silently stretching the stated window across years.)
  - For each unique holding symbol:
    - If holding symbol == `proposed.symbol`: emit `CorrelationEntry(symbol=..., is_same_symbol=True, correlation=1.0, basis="identity", ...)`, **excluded** from `peer_correlations` / `max_abs_peer_correlation` / `mean_peer_correlation`.
    - Check both series exist, are valid, have non-empty matching `adjustment_basis` (else `correlation=None, reason="missing_returns"` / `"invalid_series"` / `"basis_mismatch"`).
    - Filter paired returns to exact matching `date_iso` inside `[window_start, window_end]` with finite values on both sides.
    - If `paired_count < min_paired_returns` → `correlation=None, reason="insufficient_paired_returns"`.
    - Compute Pearson `r` using standard mean-centered formula:
      - If `sum((x - mean_x)^2) == 0.0` or `sum((y - mean_y)^2) == 0.0` → `correlation=None, reason="zero_variance"`.
      - If `1.0 < abs(r) <= 1.0 + 1e-12` (float rounding only), clamp to `±1.0`.
      - Report `correlation`, `paired_count`, `required_min_paired`, `overlap_window_days`, `window_start`, `window_end`, `adjustment_basis`, `basis="underlying_simple_returns"`, `reason=None`.
  - If `holdings is None`, `proposed` symbol missing, or `return_series is None` → peer correlation summary `status="unknown"` with explicit reason. If any distinct peer has `correlation is None`, keep valid peer rows visible AND mark `max_abs_peer_correlation` / `mean_peer_correlation` as `None` (incomplete) with `missing_peer_symbols` disclosed — never drop an unknown peer and report a reassuringly low max correlation!

## Read-Only Enforceable Baseline (`EnforceableBaseline`)

Calls existing `portfolio_risk.check_position_risk(...)` **unchanged** only when ALL hold:
1. `holdings is not None` and zero `duplicate_holding_id` errors.
2. `proposed` is present with `signed_qty` strictly `> 0` (if `< 0`, `status="unknown", reason="short_scenario_not_modeled_by_long_risk_gate"`).
3. `portfolio_value_base` is finite and `> 0`.
4. All existing holdings + scenario are in `base_currency` (or cleanly FX-converted), have valid `signed_qty > 0`, valid `unit_price > 0`, valid `multiplier`, and valid `capital_at_risk_base` (if any holding is short or missing a required field → `status="unknown", reason="unsupported_or_incomplete_holdings_for_risk_gate"`).
5. `proposed.unit_price` is finite and `> 0` and `proposed.multiplier` matches `portfolio_risk`'s fixed assumption (`1` for `|STOCK`, `100` for options — mismatch → `status="unknown", reason="multiplier_mismatch_for_risk_gate"`).

When called, returns `status="evaluated"`, `approved`, `reasons`, `adjusted_size`, `portfolio_exposure_pct`, `judged_size`, `max_contracts`, `enforced=False` (read-only informational mirror). Never calls `ExposureBook.admit`, never writes DB state.

## Interface

`analyze_portfolio_overlap(*, holdings, proposed, portfolio_value_base=None, base_currency="USD", fx_rates=None, classifications=None, return_series=None, overlap_window_days=60, min_paired_returns=20, as_of_date=None, now_utc=None, daily_recommendation_count=0) -> PortfolioOverlapReport`

Also:
- `holdings_from_orm(rows, holds=(), *, currency=None, quote_as_of=None, price_basis="entry") -> list[HoldingInput]` (reuses `portfolio_exposure._uncovered_notional`, `is_short_stock_position`, never drops `qty < 0`).
- `returns_from_closes(symbol, closes, *, adjustment_basis) -> ReturnSeries`
- `load_classification_map(symbols) -> dict[str, Classification]` (reuses `sector_map.sector_for_symbol` and `index_lists.load_rows` / `read_retired`).
- Constant `ENFORCEABLE_RULES_CHANGED: Final[bool] = False`.

## Tickets (for after clean plan audit)

1. **T1 · Core types, validation, signed/ORM translation, currency/FX/multiplier/quote-age, dual exposures** (`portfolio_overlap.py` + core unit tests, red first).
2. **T2 · Overlap buckets (symbol/sector/industry/portfolio), classification loader, correlation analysis, read-only `check_position_risk` adapter, full uncertainty matrix tests** (`portfolio_overlap.py` + remaining tests + sabotage checks).

## Tests (`backend/tests/test_portfolio_overlap.py`, synthetic data, red first)

- Known-answer numerical cases (hand-verified):
  - Long stock + long call on same symbol (delta-dollars sum; option premium notional ≠ delta-dollars).
  - Long stock + long put on same symbol (opposing delta-dollars: `reduces_exposure`, `offsets_to_flat`, `flips_direction`).
  - Short stock (`is_short_stock_position` from ORM `Bearish` `|STOCK` with positive `qty`) vs Bearish option (long put, positive `signed_qty`, negative delta).
  - Foreign-currency holding with valid FX rate converts exactly to `base_currency`; missing FX rate taints only affected buckets & portfolio totals, leaves unaffected sector numeric with `incomplete_members`.
  - Pearson correlation matches exact hand-computed value on a known 20-day paired return series; self-symbol excluded from peer summary; sparse peer does not stretch `[window_start, window_end]`.
- Uncertainty / missing-input matrix:
  - `holdings=None` vs `holdings=[]` (unknown vs confirmed empty).
  - Missing/zero/bool scenario size.
  - Missing `option_delta`, wrong-sign delta (call `< 0` or `> 1`, put `> 0` or `< -1`), missing `underlying_price`.
  - Unknown contract format with `multiplier=None` (never defaults to `100`).
  - Missing `portfolio_value_base` or `<= 0` → `%` is `None`, never `0.0`.
  - Insufficient paired returns (`paired_count == min_paired_returns - 1`), basis mismatch, zero variance, NaN/Inf returns → `correlation=None`, never `0.0`.
  - Missing sector/industry (`sp500` seed has no industry) → `overlap_status="unknown"`, never `"none"`.
  - Missing or naive `quote_as_of` → `quote_age_s=None`; future stamp → negative `quote_age_s` + `clock_skew`.
- Validation:
  - Duplicate `holding_id` taints aggregates; distinct lots of same `contract_id` sum with `duplicate_contract_lots` notice; linked `ExposureHold` counts only uncovered qty.
  - Negative ORM `qty` is never silently dropped; ambiguous double-negative (`Bearish` `|STOCK` with `qty < 0`) flagged invalid.
  - Short scenario skips `check_position_risk` (`status="unknown"`).
  - `ENFORCEABLE_RULES_CHANGED is False`; `portfolio_exposure.py` and `portfolio_risk.py` untouched (diff check).
- Sabotage checks (must turn tests red):
  - Default unknown `multiplier` to `100`.
  - Default missing `option_delta` to `1.0` or `0.0`.
  - Skip `duplicate_holding_id` tainting.
  - Allow partial-sum peer `max_abs_peer_correlation` when one peer is unknown.
  - Call `check_position_risk` on a short scenario using `abs(signed_qty)`.

## Acceptance

- Pure backend module `backend/app/services/portfolio_overlap.py` and tests `backend/tests/test_portfolio_overlap.py` only (plus plan, phase record, `PROJECT_STATE.json`).
- Zero changes to enforceable risk/exposure modules, DB schema, orders, or UI.
- Targeted pytest suites (`test_portfolio_overlap.py` + existing `test_portfolio_*.py` + `test_dispatch_exposure_races.py`) green on Python 3.11.
- Independent plan audit clean (cap 3 rounds), then independent code audit clean (cap 3 rounds) before PR.
