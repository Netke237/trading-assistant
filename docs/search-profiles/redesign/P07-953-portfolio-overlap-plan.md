# P07.2 · #953 Explain portfolio overlap and exposure uncertainty

[gemini] Slice plan for #875 / #953 (P07.2). Branch `board/trend-validation-p07-2-6d639879`, base `sync/trend-validation-main-20261231` at `bc2d340ac` (PR #1171 into `integration/trend-validation-875`). Claim `TREND-VALIDATION-P07-2`. **Door: two-way.** Size L, complexity 4, P2.

Started as an **isolated backend + plan slice** per Kenneth's chat approval while native blocker `#952` (P07.1 `R/analysis` / `analysisStore.ts`) remains open and unchanged. Batch D UI preview approval is still required before any substantial UI work.

## Scope

One new pure, read-only, informational backend module `backend/app/services/portfolio_overlap.py` with tests `backend/tests/test_portfolio_overlap.py`.

- **Reuses (read-only, zero edits):**
  - `app.services.portfolio_exposure._uncovered_notional` and `app.services.portfolio_exposure.capacity_positions` for the enforceable capacity baseline (only after duplicate `rec_id` validation).
  - `app.services.portfolio_risk.check_position_risk` and `app.services.portfolio_risk.PortfolioPosition` for the read-only enforceable risk readout when inputs satisfy its exact USD / `|STOCK` / multiplier / long-only contract.
  - `app.services.portfolio_performance._contract_multiplier` convention (`|STOCK` → `1`), tightened so unrecognized contract formats never silently default to `100`.
  - `app.services.premium_stop.is_short_stock_position` for translating ORM `PortfolioPositionModel` rows where Bearish `|STOCK` stores positive `qty` in DB.
  - `app.data.strike.parse_strike_text` and `app.data.option_symbol.option_right` (extended with `option_identity`'s symbol pattern `[A-Z][A-Z0-9.^-]{0,14}` for dot tickers like `BRK.B` / `BF.B`, plus strict ISO/OCC calendar date and positive-strike checks).
  - `app.data.sector_map.sector_for_symbol` and `app.data.index_lists` (`load_rows`, `read_retired`) inside an optional loader helper `load_classification_map(symbols)`. (Seed `sp500.csv` has no `industry` column; `ndx100.csv` and `dow30.csv` do — missing/empty/`Unknown` stays `None`.)
- **Zero changes to:** `portfolio_exposure.py`, `portfolio_risk.py`, `risk_rules.yaml`, `routers/portfolio.py`, `models/portfolio.py`, DB schemas/migrations, broker/order paths, mobile access rules, or frontend UI. Nothing calls `portfolio_overlap.py` in this slice; it introduces zero new vetoes and cannot alter enforceable risk checks or order eligibility.

Sources: [plan.md](plan.md) P07.2, [decisions.md](decisions.md) Q51 & Q52, [acceptance.md](acceptance.md) Batch D & Gate 03/19, [#953](https://github.com/Netke237/trading-assistant/issues/953).

Out of scope: P07.1 run-linked Analysis UI (`#952`), P07.3 trade-to-evidence linking (`#954`), live FX/quote fetching, frontend components (gated on Batch D preview approval), short-option margin/max-loss modeling, and changing any enforceable risk rule.

## Sign, Units & Precision Rules

1. **Contract parsing & symbol parity (`parse_contract(contract_id)`).**
   - Stock format: `<SYMBOL>|STOCK` where `<SYMBOL>` matches `[A-Z][A-Z0-9.^-]{0,14}` (e.g., `AAPL|STOCK`, `BRK.B|STOCK`) → `instrument_kind = "stock"`, `parsed_symbol = SYMBOL`, `format = "stock_pipe"`.
   - Pipe option format (repo standard): `<SYMBOL>|<STRIKE>|<YYYY-MM-DD>|<C|P>` (e.g., `AAPL|185|2025-05-16|C`, `BRK.B|450.5|2027-01-15|P`) where `<SYMBOL>` matches `[A-Z][A-Z0-9.^-]{0,14}`, `<STRIKE>` parses cleanly via `strike.parse_strike_text` to finite `0 < strike <= 99999.999`, `<YYYY-MM-DD>` passes strict `date.fromisoformat(s).isoformat() == s`, and right is `"C"` or `"P"` → `instrument_kind = "call"` / `"put"`, `parsed_symbol = SYMBOL`, `format = "option_pipe"`.
   - OCC option format: `<SYMBOL><YY><MM><DD><C|P><STRIKE_MILLIS_8>` (e.g., `AAPL250516C00185000`) where `<SYMBOL>` is 1–6 uppercase letters, `<YY><MM><DD>` forms a valid calendar date `date(2000 + yy, mm, dd)`, right is `"C"` or `"P"`, and `int(STRIKE_MILLIS_8) > 0` → `instrument_kind = "call"` / `"put"`, `parsed_symbol = SYMBOL`, `format = "option_occ"`.
   - Anything else → `instrument_kind = "unknown"`, `parsed_symbol = None`, `format = "unknown"`.
   - Uppercase `holding.symbol` and `proposed.symbol` for comparison; if `parsed_symbol` is non-`None` and `parsed_symbol != symbol.strip().upper()` → emit `symbol_contract_mismatch` warning, retain `mismatched_parsed_symbol = parsed_symbol` on the row, and force `instrument_kind = "unknown"`, `format = "unknown"`, `signed_notional_base = None`, `abs_notional_base = None`, `capital_at_risk_base = None`, `delta_dollars_base = None`, `directional_sign = None` (`unknown_reason = "symbol_contract_mismatch"`), even if `multiplier` was passed explicitly, so the mismatched row never contributes notional or direction into the wrong bucket.
2. **Signed quantity (`signed_qty`).** Strictly `int` (reject `bool`, `float`, `str`), non-zero:
   - `signed_qty > 0` = long contract/shares; `signed_qty < 0` = short contract/shares; `0` = invalid (`invalid_signed_qty`).
   - ORM adapter `holdings_from_orm(rows, holds=(), *, currency=None, quote_as_of=None, price_basis="entry") -> OrmHoldingsBundle` translates `PortfolioPositionModel` rows and `ExposureHold` rows (returning `holdings: list[HoldingInput]`, `enforceable_positions: list[PortfolioPosition]`, and `issues: list[ValidationIssue]`):
     - Prefix every position ID as `pos:{row.rec_id}` and every hold ID as `hold:{hold.attempt_id}` so the two tables can never collide.
     - Check duplicate `row.rec_id` **before** building any lookup catalog (unlike `capacity_positions`'s silent dict overwrite!). Check duplicate `hold.attempt_id` too.
     - Positive `qty` on `|STOCK` with `direction == "Bearish"` (per `is_short_stock_position`) → `signed_qty = -qty`.
     - Positive `qty` on `|STOCK` with `direction == "Bullish"` → `signed_qty = +qty`.
     - Positive `qty` on `|STOCK` with any other `direction` → `signed_qty = None` (`invalid_direction`).
     - Positive `qty` on option contracts → `signed_qty = +qty`; `instrument_kind` comes from `parse_contract(row.contract)` (`"C"` → `"call"`, `"P"` → `"put"`, else `"unknown"`). Note: Bearish option rows in this repo are **long puts**, NOT short calls; if a contract is a call with `direction == "Bearish"` or a put with `direction == "Bullish"`, keep `signed_qty = +qty` (long option) and add a `direction_contract_mismatch` warning (do not flip the sign!).
     - Negative `qty` on an ORM row: **never silently dropped** (unlike `orm_positions_to_risk`). If `|STOCK` with `direction == "Bearish"`, reject sign as `ambiguous_short_sign` (`signed_qty = None`); otherwise preserve `signed_qty = qty` and emit `negative_orm_qty` warning.
     - `qty == 0`, non-int, `bool`, or `None` → `signed_qty = None` (`invalid_signed_qty`).
     - For `ExposureHold` rows (`models/broker_attempt.py`: `attempt_id`, `instrument`, `quantity`, `limit_price`, `multiplier`, `notional`, `effect`, `saved_rec_id`, `coverage_quantity`):
       - Set `price_basis = "limit"` (never `"entry"`), `unit_price = float(Decimal(str(hold.limit_price)))`, `multiplier = int(hold.multiplier)`, `parsed = parse_contract(hold.instrument)` (handles OCC symbols; does **not** use `instrument.split("|", 1)[0]`).
       - Link `saved_rec_id` to `pos:{saved_rec_id}` and compute uncovered dollar residual strictly via `portfolio_exposure._uncovered_notional(hold, linked_row)` (which itself guards `if retained > 0:`, so negative `row.qty` leaves full `notional` uncovered; emit `negative_linked_qty` warning when `linked_row` has `qty < 0`).
       - **Do NOT subtract quantities (`hold_qty - min(covered_qty, open_qty)`)** and **do NOT feed `capacity_positions` output directly as `HoldingInput`** (because `capacity_positions` stores `contracts=max(qty, 1)` and `entry_premium=limit_price` even for a price-gap residual!).
       - If `remaining <= 0` → fully covered by the linked open row; omit from informational exposure list (avoid double-counting).
        - If `remaining > 0` AND `hold` has **zero** retained coverage (`linked_row is None` or `coverage_quantity <= 0` or `int(linked_row.qty or 0) <= 0`) AND `remaining == Decimal(str(hold.notional))`:
          - For **option** holds (`BUY`-only via `broker.py`, `phone_order.py`, `auto_trader.py`): emit as a normal `HoldingInput(source="hold", signed_qty=+int(hold.quantity), ...)` with `price_basis="limit"`.
          - For **stock** (`|STOCK`) or unknown-format holds (`ExposureHold` stores no `action`/direction column, and `broker.py` allows `SELL OPEN` stock orders): emit as a dollar-residual hold with `residual_sign=None`, `signed_qty=None`, `signed_qty_reason="unknown_hold_direction"`, positive `abs_notional_base`/`capital_at_risk_base`, and `unknown_hold_direction` warning — never assume long!
        - Otherwise (partial qty coverage and/or price-gap residual where `0 < remaining < hold.notional` or `remaining` reflects `min(limit, entry)` gap): emit as a **dollar-residual hold** (`source="hold"`, `residual_notional_override=float(remaining)`, `residual_sign` = `1` for options/Bullish linked stock, `-1` for Bearish linked `|STOCK` per `is_short_stock_position`, or `None` when direction is unproven, `signed_qty=None`, `delta_dollars_base=None`, `capital_at_risk_base=float(remaining) * fx_rate`, `price_basis="limit"`). This preserves the exact uncovered `$200` / `$700` residual without double-counting the linked open row or inventing a fractional contract count or wrong short sign!
3. **Multiplier (`multiplier`).** Strictly `int > 0` (not `bool`). Resolution order:
   - Explicit `multiplier` supplied by caller → `multiplier_source = "explicit"` (reject non-int / `bool` / `<= 0` → `None`, `invalid_multiplier`).
   - Else `parse_contract(contract_id).format == "stock_pipe"` → `1`, `multiplier_source = "stock_suffix"`.
   - Else `parse_contract(contract_id).format in {"option_pipe", "option_occ"}` → `100`, `multiplier_source = "option_format"`.
   - Else → `None`, `multiplier_source = "unknown"` (`missing_multiplier`). Never silently default unknown formats to `100`.
4. **Currency & FX conversion (`FxRates`).**
   - `FxRates` dataclass requires `base_currency: str` (ISO 3-letter uppercase code), `rates_to_base: Mapping[str, float]`, and optional `as_of: datetime | None`.
   - `base_currency` arg: uppercase 3-letter ISO code (`^[A-Z]{3}$`); missing/invalid → `None` (`missing_base_currency`), marking all monetary totals and `%` unknown.
   - Holding/scenario `currency`: uppercase 3-letter ISO code; missing/invalid → `None` (`missing_currency`).
   - If `currency == base_currency` → `fx_rate = 1.0`, `fx_status = "identity"`.
   - Else require `fx_rates is not None` AND normalized `fx_rates.base_currency == base_currency`; if mismatched → `fx_rate = None`, `fx_status = "fx_base_currency_mismatch"`.
   - Look up finite `> 0` (non-`bool`) rate in `fx_rates.rates_to_base[currency]` (units of `base_currency` per 1 unit of `currency`). Missing/invalid → `fx_rate = None`, `fx_status = "missing_fx_conversion"`.
   - `fx_rates.as_of` (if present) must be timezone-aware UTC/offset datetime; naive datetimes are ignored and reported as `fx_age_status = "naive_timestamp"`.
5. **Quote age & basis.**
   - `quote_age_s = (now_utc - quote_as_of).total_seconds()` **only** when both `now_utc` and `quote_as_of` are timezone-aware datetimes. Missing or naive → `quote_age_s = None`, `quote_age_status = "unknown"`. Preserve negative `quote_age_s` if clock skew exists and mark `quote_age_status = "clock_skew"` (never clamp to `0`).
   - `price_basis` is preserved verbatim per leg (`"mid"`, `"last"`, `"bid"`, `"ask"`, `"entry"`, `"limit"`, or `None` → `"unknown"`).
6. **Dual exposure metrics (never conflated).**
   - **Notional / market value (`signed_notional_base`, `abs_notional_base`):**
     - If `unknown_reason == "symbol_contract_mismatch"` → both `None` (never credited to any bucket or total).
     - Standard holding (`residual_notional_override is None`): `signed_notional_base = signed_qty * unit_price * multiplier * fx_rate` (requires valid `signed_qty`, finite `unit_price > 0`, valid `multiplier`, valid `fx_rate`); `abs_notional_base = abs(signed_notional_base)`.
     - Dollar-residual hold (`residual_notional_override is not None`): requires finite `residual_notional_override > 0` and valid `fx_rate`; `abs_notional_base = residual_notional_override * fx_rate`, `signed_notional_base` = `+abs_notional_base` (`residual_sign == 1`), `-abs_notional_base` (`residual_sign == -1`, e.g., Bearish linked `|STOCK` residual), or `None` (`residual_sign is None`, `unknown_hold_direction`), `price_basis="limit"`, `delta_dollars_base = None`.
     - `capital_at_risk_base`:
       - Stock (long or short): labelled `abs_notional_base` (with note that short stock loss is theoretically unbounded; `capital_at_risk_basis = "stock_notional"`).
       - Long option (`instrument_kind in {"call", "put"}` and `signed_qty > 0`): `abs_notional_base` (`capital_at_risk_basis = "long_option_premium"`).
       - Dollar-residual hold: `abs_notional_base` (`capital_at_risk_basis = "uncovered_hold_notional"`).
       - Short option (`signed_qty < 0`) or `instrument_kind == "unknown"`: `capital_at_risk_base = None` (`short_option_risk_unspecified` / `unknown_instrument_kind`).
   - **Underlying delta-dollar exposure (`delta_dollars_base`):**
     - Stock (`instrument_kind == "stock"`): `delta_used = 1.0`, `ref_price = underlying_price if valid else unit_price`.
       `delta_dollars_base = signed_qty * 1.0 * ref_price * multiplier * fx_rate`.
     - Option (`instrument_kind in {"call", "put"}` and `residual_notional_override is None`): requires explicit finite (non-`bool`) `option_delta` with valid sign/bounds (call: `0.0 <= delta <= 1.0`; put: `-1.0 <= delta <= 0.0`) AND explicit finite `underlying_price > 0` AND valid `signed_qty`, `multiplier`, `fx_rate`.
       `delta_dollars_base = signed_qty * option_delta * underlying_price * multiplier * fx_rate`.
       - Missing `option_delta` → `None` (`missing_contract_delta`). Never substitute `0.0`, `0.5`, or `1.0`.
       - Out-of-bounds/wrong-sign `option_delta` → `None` (`invalid_option_delta`).
       - Missing `underlying_price` → `None` (`missing_underlying_price`).
   - **Qualitative directional sign (`directional_sign`: `+1 | -1 | None`):**
     - Long stock / long call / short put → `+1` (bullish).
     - Short stock / long put / short call → `-1` (bearish).
     - `unknown` kind, dollar-residual hold, or invalid `signed_qty` → `None`.
     - Note: qualitative direction does **not** supply a numeric `delta_dollars_base`.
7. **Percent of portfolio.**
   - `pct_of_portfolio = (value_base / portfolio_value_base) * 100.0` (unrounded internally; callers format).
   - If `portfolio_value_base` is `None`, `bool`, non-finite, or `<= 0` → `None` (`missing_portfolio_value`). Never return `0.0` for missing denominator.

## Duplicate Holdings & Coverage Validation

Run before aggregation; never silently drop or merge distinct records:

1. **Duplicate `holding_id`** (non-empty `holding_id` appears more than once in `holdings`): record `ValidationIssue(code="duplicate_holding_id", ...)` and mark **all** portfolio-level, projected, delta, and group aggregates that include that ID as `None` (`unknown_reason="duplicate_holding_id"`).
2. **Linked `ExposureHold` coverage (`saved_rec_id`, `coverage_quantity`).** In `holdings_from_orm`, always compute uncovered hold notional via `portfolio_exposure._uncovered_notional(hold, linked_row)` (never `hold_qty - min(covered_qty, open_qty)`). If a linked `pos:{saved_rec_id}` does not exist in `rows`, keep full hold notional and emit `unmatched_coverage_ref` warning. Never double-count covered open rows. For manually constructed `HoldingInput` holds carrying `saved_rec_id`, emit `unverified_manual_coverage` unless already passed as a dollar-residual hold.
3. **Multiple lots of the same `contract_id`** (distinct `holding_id`s): valid — keep both rows, **sum** their signed quantities/exposures, and record `duplicate_contract_lots` informational issue listing the `holding_id`s.
4. **Same `symbol` across different contracts** (e.g., `AAPL|STOCK` + `AAPL|185|2027-01-15|C`): group under `same_symbol` overlap.

## Overlap & Directional Classification (Q51)

For each bucket (`symbol`, `sector`, `industry`, `portfolio`):

- Track `member_ids`, `unknown_member_ids` (members whose required metric/classification is `None`), `existing_signed_notional_base`, `existing_delta_dollars_base`, `projected_signed_notional_base`, `projected_delta_dollars_base`, `delta_change_base`, and `%` of portfolio.
- **Tainting rule:** if **any** member contributing to a bucket has `None` for a metric (e.g., missing FX, missing multiplier, missing delta, dollar-residual hold without delta, invalid `signed_qty`, duplicate `holding_id`), that bucket's aggregate for that metric is `None` (never a partial sum disguised as the total), with `incomplete_members` listing the offending `holding_id`s and `unknown_reason`. Unaffected buckets keep their exact numeric values.
- **Classification uncertainty rule (sector / industry):**
  - If the scenario's sector (or industry) is `None` → bucket `overlap_status = "unknown"`, `direction_basis = "unknown"`, `opposing_effect = "unknown"`, all bucket totals `None` (`missing_scenario_classification`).
  - If **any** existing holding has `sector is None` (or `industry is None`) → **always** taint that sector (or industry) bucket's aggregate totals and `% of portfolio` to `None`, set `classification_incomplete = True`, list those holdings in `incomplete_members` (`unknown_reason = "incomplete_classification_coverage"`), and set the bucket's primary `overlap_status = "unknown"`, `direction_basis = "unknown"`, `opposing_effect = "unknown"` — **even when** another holding matches the scenario's sector/industry (real repo data: 12 `ndx100.csv` tickers have `sector="Unknown"`, 396 `sp500.csv` tickers have no `industry`). Never claim `"none"`, `"offsets_to_flat"`, `"reduces_exposure"`, or `"flips_direction"` when unclassified holdings exist. When confirmed matches exist, surface them separately via `confirmed_member_ids` and `confirmed_only_qualitative_direction` (`"+1" | "-1" | "mixed" | "unknown"` from confirmed members' qualitative signs only).
- **Overlap status (`overlap_status`) — mutually exclusive decision tree:**
  1. If `holdings is None`, scenario missing/invalid size or direction, duplicate `holding_id`, `missing_scenario_classification`, `classification_incomplete`, or any holding has `symbol_contract_mismatch` affecting this bucket — matching either `h.symbol.strip().upper()` or `h.mismatched_parsed_symbol`, or (per dimension) for a `sector` bucket if either symbol has `cls is None or cls.sector is None` or `cls.sector == bucket_sector`, and for an `industry` bucket if either symbol has `cls is None or cls.industry is None` or `cls.industry == bucket_industry` — → `"unknown"`, `direction_basis = "unknown"`, `opposing_effect = "unknown"`, all bucket totals and `%` = `None` (`incomplete_members` lists `h.holding_id`, `unknown_reason = "symbol_contract_mismatch"`).
  2. Else if `0` existing members in bucket → `"none"`, `direction_basis = "unknown"`, `opposing_effect = None`.
  3. Else if **both** `existing_delta_dollars_base` (net sum across bucket members via `math.fsum`, untainted) **and** `scenario_delta_dollars_base` are known:
     - `direction_basis = "delta_dollars"`.
     - Compute `existing_net = math.fsum(m.delta_dollars_base for m in members)`, `existing_gross = math.fsum(abs(m.delta_dollars_base) for m in members)`, `scen = scenario_delta_dollars_base`, `projected = existing_net + scen`.
     - Use scale-relative zero tolerances (avoiding IEEE-754 drift such as `0.15*10.2*100 + 0.35*10.2*100 - 0.5*10.2*100 = -5.68e-14`):
       - `tol_existing = 1e-9 * existing_gross`
       - `tol_projected = 1e-9 * max(existing_gross, abs(scen))`
     - If `abs(existing_net) <= tol_existing`:
       - If `existing_gross > 0.0` → `"mixed"` (hedged to flat), `opposing_effect = "unknown"`.
       - Else (`existing_gross == 0.0`, e.g., deep-OTM `delta == 0.0` option) → `"neutral_zero_delta"`, `opposing_effect = "unknown"`.
     - Else if `scen == 0.0 or projected == existing_net` → `"neutral_zero_delta"`, `opposing_effect = "unknown"` (handles float64 absorption when `0 < abs(scen) <= 0.5 * ulp(existing_net)` so the three `opposing_effect` branches below are exhaustive over finite float64).
     - Else if `(existing_net > 0) == (scen > 0)` → `"same_direction"`, `opposing_effect = None`.
     - Else (`(existing_net > 0) != (scen > 0)`) → `"opposing"`, with `opposing_effect`:
       - `"offsets_to_flat"` when `abs(projected) <= tol_projected`,
       - `"reduces_exposure"` when `abs(projected) < abs(existing_net)` and `(projected > 0) == (existing_net > 0)`,
       - `"flips_direction"` when `(projected > 0) != (existing_net > 0)`.
     *(Note: a hedged bucket with e.g. `+$15,000` stock and `-$7,500` put has `existing_net = +$7,500`, so it classifies cleanly as `same_direction` or `opposing` with exact `opposing_effect`, NOT `"mixed"`.)*
  4. Else (fallback when numeric `delta_dollars_base` is unavailable on either side):
     - `direction_basis = "qualitative_sign"`, `opposing_effect = "unknown"`.
     - If scenario `directional_sign` is `None` or any bucket member has `directional_sign is None` → `"unknown"`.
     - Else collect `signs = {m.directional_sign for m in members}`:
       - If `signs == {+1, -1}` → `"mixed"`.
       - Else if `next(iter(signs)) == scenario_sign` → `"same_direction"`.
       - Else → `"opposing"`.

## Correlation Analysis (Q52)

Purely informational **underlying equity return correlation**, explicitly labelled `basis = "underlying_simple_returns"` (never confused with derivative/option risk).

- Inputs:
  - `ReturnObservation`: `(prev_date_iso: str, date_iso: str, value: float)`.
  - `ReturnSeries`: `symbol: str`, `returns: Sequence[ReturnObservation]`, `adjustment_basis: str | None`.
  - **Shared validator (runs on ALL `ReturnSeries`, both from `returns_from_closes` and caller-supplied):**
    - `adjustment_basis` must be a non-empty string after `.strip()`.
    - Every `prev_date_iso` and `date_iso` must satisfy strict ISO calendar validation (`date.fromisoformat(s).isoformat() == s`) with `prev_date_iso < date_iso`.
    - No duplicate `date_iso` (and no duplicate `(prev_date_iso, date_iso)`).
    - Every `value` must be `int | float` (strictly **not** `bool`) and `math.isfinite(value)`.
    - Failing any rule marks the series `valid = False` with explicit reason (`"invalid_series"` / `"missing_adjustment_basis"` / `"duplicate_date"` / `"non_finite_return"`).
    - Validated observations are **sorted ascending by `date_iso`** before any window slicing, so newest-first caller arrays anchor cleanly to the most recent observations.
  - Helper `returns_from_closes(symbol, closes, *, adjustment_basis) -> ReturnSeries` computes `(prev_date_iso, date_iso, (c_t - c_prev) / c_prev)` strictly from consecutive strictly ascending session dates within the symbol's own series (validating strict ISO dates, no duplicates, non-`bool` finite positive closes). Because both `prev_date_iso` and `date_iso` are preserved, a missing trading day creates a multi-day interval `(Mon, Wed)` that will **never** silently pair against a peer's 1-day interval `(Tue, Wed)`, while normal weekends/holidays `(Fri, Mon)` match cleanly across both symbols!
  - `overlap_window_days: int = 60` (must be `int`, not `bool`, `>= 2`, else `ValueError`).
  - `min_paired_returns: int = 20` (must be `int`, not `bool`, `2 <= min_paired_returns <= overlap_window_days`, else `ValueError`).
  - `as_of_date: str | None = None` (if provided, must pass strict ISO `YYYY-MM-DD` validation, else `ValueError`).
- **Window definition:**
  - First check `proposed`: if `proposed` is missing, has an empty symbol, or carries `symbol_contract_mismatch` → return peer correlation summary `status = "unknown"` with explicit reason (`"symbol_contract_mismatch"` when mismatched), `max_abs_peer_correlation = None`, `mean_peer_correlation = None`, and emit no identity `1.0` or peer correlation entries against `proposed.symbol`.
  - Anchor dates strictly to `proposed.symbol`'s **ascending-sorted** valid return observations with `obs.date_iso <= as_of_date` (or all valid observations if `as_of_date is None`).
  - Take the most recent `overlap_window_days` observations of `proposed.symbol` → `[window_start, window_end]` (where `window_start = selected[0].date_iso`, `window_end = selected[-1].date_iso`). (Prevents sparse peer history from silently stretching the stated window across years.)
  - For each unique holding symbol (uppercased):
    - If any holding matching that symbol or `mismatched_parsed_symbol` carries `symbol_contract_mismatch` → emit `CorrelationEntry(symbol=..., correlation=None, reason="symbol_contract_mismatch")`, excluded from `peer_correlations` / summaries (mark summaries incomplete via `missing_peer_symbols`).
    - If holding symbol == `proposed.symbol`: emit `CorrelationEntry(symbol=..., is_same_symbol=True, correlation=1.0, basis="identity", ...)`, **excluded** from `peer_correlations` / `max_abs_peer_correlation` / `mean_peer_correlation`.
    - Check both series exist, pass the shared validator, and have matching stripped `adjustment_basis` (else `correlation=None, reason="missing_returns"` / `"invalid_series"` / `"basis_mismatch"`).
    - Filter paired returns to **exact matching `(prev_date_iso, date_iso)` pairs** inside `[window_start, window_end]`. (Refuses to pair a bridged 2-day return against a 1-day return!)
    - If `paired_count < min_paired_returns` → `correlation=None, reason="insufficient_paired_returns"`.
    - **Constant-series / zero-variance guard (IEEE-754 safe):**
      - If `all(v == xs[0] for v in xs) or all(v == ys[0] for v in ys)` → `correlation=None, reason="zero_variance"` (prevents `[0.01]*20` rounding to `ss = 6e-35` and returning a bogus `1.0`!).
    - Compute means and sums of squares/cross-products with `math.fsum`.
      - If `ss_x == 0.0 or ss_y == 0.0` → `correlation=None, reason="zero_variance"`.
      - `r = sxy / math.sqrt(ss_x * ss_y)`. If `not math.isfinite(r)` → `correlation=None, reason="non_finite_correlation"`.
      - If `1.0 < abs(r) <= 1.0 + 1e-12` (float rounding only), clamp to `±1.0`.
      - Report `correlation`, `paired_count`, `required_min_paired`, `overlap_window_days`, `window_start`, `window_end`, `adjustment_basis`, `basis="underlying_simple_returns"`, `reason=None`.
  - If `holdings is None`, `proposed` symbol missing, `proposed` carries `symbol_contract_mismatch`, or `return_series is None` → peer correlation summary `status="unknown"` with explicit reason. If any distinct peer has `correlation is None`, keep valid peer rows visible AND mark `max_abs_peer_correlation` / `mean_peer_correlation` as `None` (incomplete) with `missing_peer_symbols` disclosed — never drop an unknown peer and report a reassuringly low max correlation!

## Read-Only Enforceable Baseline (`EnforceableBaseline`)

Calls existing `portfolio_risk.check_position_risk(...)` **unchanged** only when ALL hold:
1. `holdings is not None` and zero `duplicate_holding_id` errors.
2. `base_currency == "USD"` (because `risk_rules.yaml`'s `min_portfolio_value: 5000.0` and caps are USD-denominated; else `status="unknown", reason="unsupported_base_currency_for_risk_gate"`).
3. `daily_recommendation_count` is a non-`bool` `int >= 0` (else `status="unknown", reason="invalid_daily_recommendation_count"`).
4. `proposed` is present with `signed_qty` strictly `> 0` (if `< 0`, `status="unknown", reason="short_scenario_not_modeled_by_long_risk_gate"`).
5. `portfolio_value_base` is finite and `> 0`.
6. **Every** existing holding (including dollar-residual holds) AND `proposed` must satisfy:
   - valid `fx_rate` (`currency == "USD"` or valid FX rate into USD),
   - valid `signed_qty > 0` (for non-residual holdings; dollar-residual holds must carry valid finite `residual_notional_override > 0`),
   - valid finite `unit_price > 0`,
   - **contract/`multiplier` parity matching `portfolio_risk.py` exactly**: `contract_id.endswith("|STOCK")` ↔ `multiplier == 1`, valid option pipe/OCC format (not ending with `|STOCK`) ↔ `multiplier == 100` (mismatch on **any** existing holding or `proposed` → `status="unknown", reason="multiplier_mismatch_for_risk_gate"`),
   - no `symbol_contract_mismatch`,
   - valid `capital_at_risk_base` (no short options or short stocks).
7. Pass **FX-converted USD** values on **both** `proposed` (`entry_premium = current_price = proposed.unit_price * proposed.fx_rate`) **and** every non-residual existing `PortfolioPosition` (`entry_premium = current_price = h.unit_price * h.fx_rate`, `capital_at_risk = h.capital_at_risk_base`), with **uppercased** `symbol` on every row and on `proposed` (preventing `duplicate_symbol_already_open` case bypass).
8. When `enforceable_positions` (pre-built from `capacity_positions(rows, holds)` after duplicate-`rec_id` validation) is supplied via `OrmHoldingsBundle`:
   - Permit the passthrough **only** when every existing holding has `currency == "USD"` (because `capacity_positions` carries no FX parameter; otherwise return `status="unknown", reason="non_usd_enforceable_positions"`).
   - Uppercase `symbol` on every row before passing to `check_position_risk` so price-gap hold residuals and position counts match `ExposureBook.admit` identically. If `enforceable_positions` is `None` and any dollar-residual hold is present, return `status="unknown", reason="missing_enforceable_positions_for_residual_hold"` rather than inventing contract counts.

When called, returns `status="evaluated"`, `approved`, `reasons`, `adjusted_size`, `portfolio_exposure_pct`, `judged_size`, `max_contracts`, `enforced=False` (read-only informational mirror). Never calls `ExposureBook.admit`, never writes DB state.

## Interface

`analyze_portfolio_overlap(*, holdings, proposed, portfolio_value_base=None, base_currency="USD", fx_rates=None, classifications=None, return_series=None, overlap_window_days=60, min_paired_returns=20, as_of_date=None, now_utc=None, daily_recommendation_count=0, enforceable_positions=None) -> PortfolioOverlapReport`

Also:
- `parse_contract(contract_id) -> ParsedContract`
- `holdings_from_orm(rows, holds=(), *, currency=None, quote_as_of=None, price_basis="entry") -> OrmHoldingsBundle` (reuses `portfolio_exposure._uncovered_notional`, `capacity_positions`, `is_short_stock_position`, checks duplicate `rec_id`/`attempt_id` first, preserves `qty < 0`, sets `price_basis="limit"` on holds, parses OCC symbols).
- `returns_from_closes(symbol, closes, *, adjustment_basis) -> ReturnSeries`
- `load_classification_map(symbols) -> dict[str, Classification]` (reuses `sector_map.sector_for_symbol` and `index_lists.load_rows` / `read_retired`).
- Constant `ENFORCEABLE_RULES_CHANGED: Final[bool] = False`.

## Tickets (for after clean plan audit)

1. **T1 · Core types, `parse_contract`, validation, signed/ORM translation (`_uncovered_notional`), currency/FX (`FxRates.base_currency`), multiplier/quote-age, dual exposures** (`portfolio_overlap.py` + core unit tests, red first).
2. **T2 · Overlap buckets (symbol/sector/industry/portfolio with classification tainting + mutually exclusive decision tree), classification loader, correlation analysis (`(prev_date, date)` pairs + IEEE-754 zero-variance guard + full `ReturnSeries` validator), read-only `check_position_risk` adapter, sabotage checks** (`portfolio_overlap.py` + remaining tests).

## Tests (`backend/tests/test_portfolio_overlap.py`, synthetic data, red first)

- Known-answer numerical cases (hand-verified):
  - Repo contract formats: `AAPL|185|2025-05-16|C`, `BRK.B|450.5|2027-01-15|P`, `AAPL250516C00185000`, `AAPL|STOCK`, `BRK.B|STOCK`; transposed `AAPL|2027-01-15|150|C` rejected as `unknown`; `symbol="XOM"` with `contract_id="AAPL|185|2025-05-16|C"` taints notional/delta/capital_at_risk/direction to `None` (`symbol_contract_mismatch`), taints **both** `XOM` and `AAPL` symbol buckets (and their sector/industry buckets) to `unknown`/`None` rather than `"none"`/`0`, and marks correlation `symbol_contract_mismatch` instead of correlating `XOM`. Also: (a) `proposed` carrying `symbol_contract_mismatch` (`symbol="XOM"`, `contract_id="AAPL|185|2025-05-16|C"`) with valid `XOM`/`MSFT` holdings returns correlation summary `status="unknown"`, `reason="symbol_contract_mismatch"` (no identity `1.0` or peer correlation); (b) holding `symbol="MSFT"` with `contract_id="ARM|100|2027-01-15|C"` (`ARM` `sector=None`, `industry="Semiconductors"`) taints an unrelated `Energy` sector bucket to `unknown`/`None`; (c) holding `symbol="AAPL"` with `contract_id="XOM|100|2027-01-15|C"` (`XOM` `sector="Energy"`, `industry=None`) taints an unrelated `Systems Software` industry bucket to `unknown`/`None`.
  - Long stock + long call on same symbol (delta-dollars sum; option premium notional ≠ delta-dollars).
  - Hedged bucket: long 100 stock (`+$15k`) + long 1 put (`-$7.5k`) → `existing_net = +$7.5k` (NOT `"mixed"`), proposed long 1 put (`-$7.5k`) → `opposing`, `offsets_to_flat`; also `reduces_exposure`, `flips_direction`, `neutral_zero_delta` (`gross == 0`), float64 absorption (`+100_000.0` stock vs `option_delta=-1e-15`, `underlying_price=50.0` put → `neutral_zero_delta`, NOT `"flips_direction"`), and IEEE-754 float-offset cases (`10.2` with deltas `0.15, 0.35, -0.5` → `offsets_to_flat`; `185.3` / `fx=1.08` flat hedged bucket → `"mixed"`).
  - Short stock (`is_short_stock_position` from ORM `Bearish` `|STOCK` with positive `qty`) vs Bearish option (long put, positive `signed_qty`, negative delta).
  - `ExposureHold` coverage: price-gap residual (`hold(1, limit=5, notional=500)` on `R1(qty=1, entry=3)` → `$200` uncovered, total `$500`, NOT `$300`); partial qty + price gap (`hold(2, limit=5, notional=1000)` on `R1(qty=1, entry=3)` → `$700` uncovered, total `$1000`); `price_basis="limit"`; OCC hold symbol parsed properly; negative `linked_row.qty` leaves full hold uncovered.
  - Foreign-currency holding with matching `FxRates.base_currency` converts exactly; mismatched `FxRates.base_currency` returns `fx_base_currency_mismatch`; missing FX rate taints only affected buckets & portfolio totals, leaves unaffected sector numeric with `incomplete_members`.
  - Pearson correlation matches exact hand-computed value on a known 20-day paired return series; self-symbol excluded from peer summary; sparse peer does not stretch `[window_start, window_end]`.
  - Missing-day gap test: `AAPL` missing Tue pairs `(Mon, Wed)` which is NOT paired against `MSFT`'s `(Tue, Wed)`, while normal weekend `(Fri, Mon)` pairs cleanly.
  - IEEE-754 constant-series test: `[0.01]*20` vs `[0.01]*20` and `[0.01]*20` vs `[0.07]*20` and `[0.01]*21` vs alternating series all return `correlation=None ("zero_variance")`, never `1.0` or `-1e-16`.
- Uncertainty / missing-input matrix:
  - `holdings=None` vs `holdings=[]` (unknown vs confirmed empty).
  - Missing/zero/bool scenario size.
  - Missing `option_delta`, wrong-sign delta (call `< 0` or `> 1`, put `> 0` or `< -1`), missing `underlying_price`.
  - Unknown contract format with `multiplier=None` (never defaults to `100`).
  - Missing `portfolio_value_base` or `<= 0` → `%` is `None`, never `0.0`.
  - Raw `ReturnSeries` with duplicate date, `bool` return, non-padded `"2026-6-1"`, empty `adjustment_basis`, invalid `as_of_date`, and newest-first ordering (120 rows sorted ascending before `[-60:]` slice so window is the most recent 60 rows).
  - Insufficient paired returns (`paired_count == min_paired_returns - 1`), basis mismatch, NaN/Inf returns → `correlation=None`, never `0.0`.
  - Missing sector/industry with ANOTHER holding matching (e.g., `MSFT` + `ARM` unknown sector; `AAPL` + S&P-only unknown industry) → bucket totals AND primary `overlap_status`/`opposing_effect` tainted to `None`/`"unknown"` (`incomplete_classification_coverage`), while `confirmed_member_ids` and `confirmed_only_qualitative_direction` expose the confirmed subset separately.
  - Missing or naive `quote_as_of` → `quote_age_s=None`; future stamp → negative `quote_age_s` + `clock_skew`.
- Validation & enforceable baseline:
  - Duplicate `holding_id` / duplicate `rec_id` (checked before `catalog` dict!) taints aggregates; distinct lots of same `contract_id` sum with `duplicate_contract_lots` notice.
  - Negative ORM `qty` is never silently dropped; ambiguous double-negative (`Bearish` `|STOCK` with `qty < 0`) flagged invalid.
  - `EnforceableBaseline`: rejects non-USD `base_currency`, FX-converts both existing holdings and `proposed.unit_price`, rejects non-USD `enforceable_positions` passthrough (`non_usd_enforceable_positions`), enforces `multiplier`/contract parity on dollar-residual holds too, rejects existing stock with non-`|STOCK` contract_id + `multiplier=1`, uppercases symbols (catches `"aapl"` vs `"AAPL"` duplicate), rejects short scenario (`signed_qty < 0`), rejects `bool` / negative `daily_recommendation_count`.
  - `ENFORCEABLE_RULES_CHANGED is False`; `portfolio_exposure.py` and `portfolio_risk.py` untouched (diff check).
- Sabotage checks (must turn tests red):
  - Default unknown `multiplier` to `100`.
  - Default missing `option_delta` to `1.0` or `0.0`.
  - Subtract `hold_qty - min(covered_qty, open_qty)` instead of `_uncovered_notional`.
  - Skip `duplicate_holding_id` tainting or skip `FxRates.base_currency` check.
  - Pair returns on `date_iso` alone instead of `(prev_date_iso, date_iso)`.
  - Remove `all(v == xs[0] for v in xs)` constant-series guard.
  - Allow partial-sum peer `max_abs_peer_correlation` when one peer is unknown.
  - Call `check_position_risk` on a short scenario using `abs(signed_qty)` or pass unconverted `proposed.unit_price`.

## Acceptance

- Pure backend module `backend/app/services/portfolio_overlap.py` and tests `backend/tests/test_portfolio_overlap.py` only (plus plan, phase record, `PROJECT_STATE.json`).
- Zero changes to enforceable risk/exposure modules, DB schema, orders, or UI.
- Targeted pytest suites (`test_portfolio_overlap.py` + existing `test_portfolio_*.py` + `test_dispatch_exposure_races.py`) green on Python 3.11.
- Independent plan audit clean (cap 3 rounds), then independent code audit clean (cap 3 rounds) before PR.
