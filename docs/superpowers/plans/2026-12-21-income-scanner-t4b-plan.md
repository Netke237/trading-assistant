# Income Scanner T4b (#1009) — EDGAR XBRL Fixes & Fundamentals Display Plan

**Part of:** #915 (Income / Wheel scanner, stage 1: scan and display only)
**Ticket:** #1009 (`INCOME-SCANNER-T4B`)
**Branch:** `board/income-scanner-t4b-8085c1fb`
**Door:** two-way (display-only; no orders, broker calls, deletions, DB schema changes, or messages)

## Scope

1. Fix the pre-existing XBRL parsing defects in `backend/app/data/edgar.py` (without changing `parse_quarterly_concept`, `get_eps_series`, `get_splits`, `app/models/fundamentals.py`, `app/services/fundamentals_store.py`, or `app/scoring/fundamentals_scorer.py`):
   - **Finite numeric guard (`_to_decimal`, `_safe_div`, `_yoy_growth`)**: reject `bool`, `NaN`, `Inf`, and non-finite `Decimal` results (return `None`).
   - **R3-2 duration filter & safe dedupe (`_pick_annual_values`)**:
     - Keep only `form in ("10-K", "10-K/A")` and `fp == "FY"`.
     - Require valid ISO `end` date via `_iso(u.get("end"))` and valid finite `_to_decimal(u.get("val")) is not None`.
     - When `start` is present and not `None` / `""`: require valid ISO `start = _iso(u.get("start"))` AND `330 <= (end - start).days <= 400` (drops Q4 / 3-mo / 6-mo / 9-mo / stub rows even if labeled `10-K`/`FY`). Rows omitting `start` (instant balance-sheet facts and legacy fixtures like `edgar_aapl.json`) are kept.
     - Deduplicate by normalized ISO `end` string (`end.isoformat()`), keeping the row with the latest valid ISO `filed` date (missing/unparseable `filed` treated as `date.min`).
     - Sort newest `end` date first.
   - **F3 / R3-1 multi-tag selection (`_extract_concept`)**:
     - Add optional `target_end: date | None = None` parameter: `def _extract_concept(facts: dict, field: str, target_end: date | None = None) -> list[dict]:`.
     - Guard non-`dict` `facts`, `facts["facts"]`, `us-gaap`, `entry`, and `units`.
     - Evaluate **every** concept in `_CONCEPT_MAP.get(field, [])` (never stop at a stale or quarterly-only primary tag).
     - For each concept, scan `("USD", "shares", "USD/shares")` and pick the first unit key whose `_pick_annual_values(vals)` is non-empty.
     - **When `target_end is not None` (used for all non-anchor fields in `_build_snapshot`, fixing `PLAN-T4B-F1`)**: return the rows of the **highest-priority** concept (lowest index in `_CONCEPT_MAP[field]`) that contains a valid FY row at exact `end == target_end` (else `[]`). This prevents a secondary instant concept with a stray post-FY cover-page date (e.g. `CommonStockSharesOutstanding` dated `2024-02-01` with no `start` key) from hijacking a primary concept (`WeightedAverageNumberOfDilutedSharesOutstanding`) at `period_end = 2023-12-31`.
     - **When `target_end is None` (used only when discovering the anchor `period_end`, and by direct callers)**: choose the **single** winning concept with the newest valid FY `end` date, breaking ties by `_CONCEPT_MAP` priority order (lowest index wins). Never mix two concepts across `current` and `prev` for YoY growth.
   - **R3-3 total debt at exact target end (`_total_debt_at_end`, `_compute_total_debt`)**:
     - Add `_total_debt_at_end(facts: dict, target_end: date) -> Decimal | None` reading valid annual `USD` rows for `LongTermDebtNoncurrent`, `LongTermDebtCurrent`, and `LongTermDebt` matched on exact `end == target_end`.
     - If both `LongTermDebtNoncurrent` and `LongTermDebtCurrent` exist at `target_end`: return `noncurrent + current_lt`.
     - If only one component exists at `target_end`: compare against aggregate `LongTermDebt` at exact `target_end`; return `aggregate` if `aggregate is not None and aggregate > single`, else `single`.
     - If neither component exists at `target_end`: return `aggregate` (may be `None`).
     - Update `_compute_total_debt(facts: dict, target_end: date | None = None)` to delegate to `_total_debt_at_end`. When `target_end is None`, pick the newest valid `end` date across the three debt concepts (returning `None` if none).
   - **F4 / R3-2 exact period alignment & YoY span (`_build_snapshot`)**:
     - Anchor `period_end` on the newest valid FY `end` date of `"revenue"` via `_extract_concept(facts, "revenue")` (if missing, fall back in order to `"net_income"`, `"stockholders_eq"`, `"current_assets"`). Read `filed_date = _iso(anchor_row.get("filed"))`.
     - Extract every current-year field using `_extract_concept(facts, field, target_end=period_end)` and exact `end == period_end` lookup via `_row_at_end(rows, period_end)` (returns `None` if no row matches `period_end`). Compute `total_debt = _total_debt_at_end(facts, period_end)`.
     - Extract prior-year raw values (`prev_rev`, `prev_eps`, `prev_shares`) from the **same** winning concept's rows via `_prev_at_end(rows, period_end)` keeping only rows with `330 <= (period_end - end).days <= 400` (choosing the row whose distance is closest to `365` days if multiple match). This rejects 2-year-old cumulative YoY growth and short-stub comparisons while preserving 52/53-week fiscal calendars (e.g. AAPL FY2022→FY2023 = 371 days).
     - Derived ratios (`gross_margin`, `operating_margin`, `debt_to_equity`, `current_ratio`) and YoY growth (`revenue_growth_yoy`, `eps_growth_yoy`, `share_growth_yoy`) are therefore guaranteed aligned on `period_end` (and `period_end - 330..400d`).
     - Note on `fcf`: keep existing `(ocf - capex) if (ocf is not None and capex is not None) else ocf` (both are now aligned at `period_end`; not a scored field).
     - Preserve `FundamentalsSnapshot` fields and DB schema completely unchanged (no migration, no one-way door).
     - **Impact on Options/Stocks callers (`PLAN-T4B-F2`, explicitly scoped):** `score_fundamentals()` in `backend/app/scoring/fundamentals_scorer.py`, `backend/app/schemas/__init__.py` (`quality_label: str`, `risk_label: str`), `scan.py`, `stock_scan.py`, `stock_scorer.py`, and `money_config.py` are **NOT** modified in #1009 because `FundamentalHealth` is a non-nullable contract shared with Options/Stocks scoring and `test_fundamentals_scorer.py:45-52,218-222` explicitly pins the legacy `50`/`Low` behavior for missing values. F1/R2-1 and F2 strict withholding are enforced in `income_universe.summarize_fundamentals_snapshot` for Income (#1009 item 2). After this EDGAR fix, lagging/mismatched fields on Options/Stocks snapshots become `None` instead of stale cross-period numbers (strictly preventing cross-period corruption); a separate follow-up issue will be filed under #915 for updating `fundamentals_scorer.py` and its non-Income callers (`scan.py`, `stock_scan.py`, `schemas/__init__.py`) to withhold missing/negative-equity scores (requires Kenneth's sign-off since it changes Options/Stocks scoring).

2. Wire strict, display-only fundamentals summary into Income (`backend/app/services/income_universe.py`, `backend/app/schemas/income.py`, `frontend/lib/incomeScan.ts`, `frontend/app/(frame)/screener/step-1-income/page.tsx` + `page.module.css`):
   - **Strict summary helper `summarize_fundamentals_snapshot(snap: FundamentalsSnapshot | None, *, cfg: dict | None = None) -> tuple[int | None, str | None, str | None, list[str]]`** in `income_universe.py`:
     - If `snap is None`: return `(None, None, None, [])`.
     - Calls `score_fundamentals(snap, "Bullish", cfg=cfg)` (wrapped in error guard returning `(None, None, None, [])` if scoring raises).
     - Defines finite-present check `_is_finite_num(v)` (rejects `None`, `bool`, `NaN`, `Inf`).
     - Scored 7 fields: `revenue_growth_yoy`, `eps_growth_yoy`, `gross_margin`, `operating_margin`, `debt_to_equity`, `current_ratio`, `share_growth_yoy`.
     - `all_7_present`: all 7 pass `_is_finite_num`.
     - `both_margins_present`: `gross_margin` and `operating_margin` pass `_is_finite_num`.
     - `has_de`: `debt_to_equity` passes `_is_finite_num`.
     - `has_negative_equity`: `("negative_equity" in fh.safety_flags) or (snap.stockholders_eq is not None and snap.stockholders_eq < 0) or (has_de and snap.debt_to_equity < 0)`.
     - **F1 / R2-1**:
       - `score = fh.score if (all_7_present and not has_negative_equity) else None`
       - `quality_label = fh.quality_label if both_margins_present else None`
       - `risk_label = fh.risk_label if (has_de and not has_negative_equity) else None`
     - **F2**:
       - `flags = list(fh.safety_flags)`
       - If `has_negative_equity` and `"negative_equity"` not in `flags`: append `"negative_equity"`.
       - If `not all_7_present` and `"incomplete_fundamentals"` not in `flags`: append `"incomplete_fundamentals"`.
     - Return `(score, quality_label, risk_label, flags)`.
   - **Wiring in `qualify_universe(...)`**:
     - Add optional keyword parameter `fundamentals_fn: Callable[[str], FundamentalsSnapshot | None] | None = None` (defaults to `edgar.get_snapshot`).
     - ETFs (`leveraged_etf`, `beginner_etf`) do NOT call `fundamentals_fn`; leave `fundamentals_*` as `None` / `[]`.
     - Passing corporate stocks (`qualification == "market_cap"`) call `fundamentals_fn(sym)` inside `try/except`; any exception falls back to `None`. Pass the result to `summarize_fundamentals_snapshot`.
     - **Display-only invariant**: fundamentals NEVER drop, filter, pause, wait, or rank a stock (a weak score `5`, negative equity, or missing snapshot still qualifies with `qualification="market_cap"`).
   - **Schema (`backend/app/schemas/income.py` & `frontend/lib/incomeScan.ts`)**:
     - Add `fundamentals_flags: list[str] = Field(default_factory=list)` to `IncomeCandidate` (and optional `fundamentals_flags?: string[];` in TypeScript `IncomeCandidate`).
   - **UI (`frontend/app/(frame)/screener/step-1-income/page.tsx` & `page.module.css`)**:
     - Build fundamentals display cleanly (missing = `—`, never `0` or `0/100`):
       - Score token: `${c.fundamentals_score}/100` when `typeof c.fundamentals_score === 'number'`, else `'—'`.
       - Append `c.fundamentals_quality` when present; append `Risk: ${c.fundamentals_risk}` when present.
       - Join with `' · '` (e.g. `82/100 · Strong · Risk: Low`, `— · Strong` when score withheld, `—` when all missing).
     - Render each entry in `c.fundamentals_flags` as a subtle caution pill (`<Text size={11} tone="caution">`) with underscores replaced by spaces (e.g. `negative equity`, `incomplete fundamentals`, `extreme leverage`), using `color-mix(in srgb, var(--caution) 12%, var(--bg-surface))` and `border: 1px solid var(--caution)` (per `CODING_STANDARDS.md`, no card shadows, no hardcoded colours).
     - Keep `Unvalidated`, `nothing is sent anywhere`, and zero order/broker UI unchanged.

## Exact Files to Change

- `backend/app/data/edgar.py`
- `backend/app/services/income_universe.py`
- `backend/app/schemas/income.py`
- `frontend/lib/incomeScan.ts`
- `frontend/app/(frame)/screener/step-1-income/page.tsx`
- `frontend/app/(frame)/screener/step-1-income/page.module.css`
- `backend/tests/test_edgar.py`
- `backend/tests/test_income_universe.py`
- `backend/tests/test_income_scan_endpoint.py`
- `frontend/app/(frame)/screener/step-1-income/__tests__/page.test.tsx`

## Safety & Invariants

- Income never imports `fundamentals_store`, `database`, or any `FORBIDDEN` module (`test_income_never_reaches_orders.py` and `test_runtime_isolation_loads_no_forbidden_module` stay green).
- No DB schema change, no storage key change, no `scoring_rules.yaml` or `income_rules.yaml` change.
- Existing `fundamentals_scorer.py` tests and `parse_quarterly_concept` valuation tests stay unchanged and green.
- Missing values always render as `—` / `None`, never `0`.

## Tests (TDD: red before green)

1. **`backend/tests/test_edgar.py`**:
   - F3 / R3-1: quarterly-only primary tag falls through to fallback FY concept; stale primary tag (FY2021) loses to newer fallback tag (FY2023) — verified with both synthetic data and `edgar_quarterly_acme.json` (`revenue == 5.8B`, `period_end == 2023-12-31`, `gross_margin is None`, `operating_margin is None`, `revenue_growth_yoy is None`, `eps_diluted == 3.1`, `eps_growth_yoy ~= (3.1-2.3)/2.3`).
   - F3 tie-break: when two concepts share the newest FY `end` date, `_CONCEPT_MAP` priority order wins.
   - `PLAN-T4B-F1` regression: when `CommonStockSharesOutstanding` (instant, no `start`) carries a stray post-FY date `2024-02-01` AND `2023-12-31`, while primary `WeightedAverageNumberOfDilutedSharesOutstanding` carries `2023-12-31` and `2022-12-31`, `_build_snapshot` anchors on `2023-12-31` and selects `WeightedAverageNumberOfDilutedSharesOutstanding` (NOT `CommonStockSharesOutstanding`). Same check when `shares_diluted` primary tag has stopped reporting at `2023-12-31` (falls through to `CommonStockSharesOutstanding`).
   - R3-2: `_pick_annual_values` drops rows with `start` whose duration is `< 330` or `> 400` days (e.g. Q4 90-day row labeled `form="10-K", fp="FY"`), while keeping instant rows without `start`; dedupes by normalized ISO `end` using parsed `filed` date.
   - F4: 2-year-old prior filing (730 days) returns `None` for YoY growth; 371-day prior filing (AAPL 53-week year) computes YoY growth; lagging `gross_profit` / `current_liab` / `stockholders_eq` with older `end` date yields `None` (never cross-period ratio).
   - R3-3: `_total_debt_at_end` sums both components at exact `target_end`; when only one component exists and aggregate `LongTermDebt` at `target_end` is larger, returns aggregate; when aggregate is smaller, returns the single component; ignores components from a different `end` date.
   - Non-finite values (`NaN`, `Inf`, `bool`) return `None` from `_to_decimal` and are dropped by `_pick_annual_values`.
   - Existing `edgar_aapl.json` test stays green.
2. **`backend/tests/test_income_universe.py`**:
   - `summarize_fundamentals_snapshot`:
     - `snap is None` → `(None, None, None, [])`.
     - All-7-`None` snapshot → `score=None`, `quality_label=None`, `risk_label=None`, `"incomplete_fundamentals"` in flags.
     - Partial snapshot (6 of 7 present, missing `eps_growth_yoy`) → `score=None`, `quality_label` present, `risk_label` present, `"incomplete_fundamentals"` in flags.
     - Partial margins (only `gross_margin` present, `operating_margin=None`) → `quality_label=None`.
     - Missing `debt_to_equity` → `risk_label=None`.
     - Negative equity (`stockholders_eq < 0` or `debt_to_equity < 0`, including when `safety.reject_on_negative_equity=False`) → `score=None`, `risk_label=None`, `"negative_equity"` in flags.
     - Complete valid snapshot → exact `score`, `quality_label`, `risk_label`, `flags=[]`.
   - `qualify_universe`:
     - ETFs never call `fundamentals_fn`.
     - Passing stock displays fundamentals score/quality/risk/flags.
     - Weak stock (`score=5`, `"Weak"`, `"High"`) and negative-equity stock still pass (display-only).
     - Exception in `fundamentals_fn` yields `None` / `[]` and still passes.
     - Runtime isolation test passes with zero `FORBIDDEN` modules and neither `app.services.fundamentals_store` nor `app.database`.
3. **`backend/tests/test_income_scan_endpoint.py`**:
   - Stub `income_universe.fetch_fundamentals_snapshot` (no live SEC calls!) and verify `POST /api/income/scan` returns `fundamentals_score`, `fundamentals_quality`, `fundamentals_risk`, and `fundamentals_flags` on passing corporate stocks, and `None`/`[]` on ETFs.
4. **`frontend/app/(frame)/screener/step-1-income/__tests__/page.test.tsx`**:
   - Candidate with complete fundamentals renders `82/100 · Strong · Risk: Low`.
   - Candidate with withheld score (`null`), quality `'Strong'`, risk `null`, and flags `['negative_equity', 'incomplete_fundamentals']` renders `Fundamentals: — · Strong` and both flag labels (`negative equity`, `incomplete fundamentals`), never `0/100`.
   - Existing T1/T3/T4 tests stay green.
