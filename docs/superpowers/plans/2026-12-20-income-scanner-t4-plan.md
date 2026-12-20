# Income Scanner T4 (#922) — Universe Qualification Plan (Round 3 Fixes Applied, NOT Re-Audited)

**Part of:** #915 (Income / Wheel scanner, stage 1: scan and display only)
**Ticket:** #922 (`INCOME-SCANNER-T4`)
**Branch:** `board/income-scanner-t4-08cda5c0`
**Door:** two-way (no orders, broker calls, deletions, schema changes, or messages)

> **Plan audit status:** 3-round cap reached without a clean round (round 1: 5 findings; round 2: 3 findings; round 3: 3 findings R3-1..R3-3, fixed below, NOT re-audited). Waiting on Kenneth before building.

All Round-1 (F1–F5), Round-2 (R2-1..R2-3), and Round-3 (R3-1..R3-3) findings are addressed inside `income_universe.py` without modifying `edgar.py` or `fundamentals_scorer.py` (keeping Options/Stocks/Pre-Breakout untouched per #915; F3/F4 and the R3 `edgar.py` items should also be filed as a follow-up against `main`):
- R2-1 / F1: require ALL 7 scored fields non-`None` AND aligned on the same fiscal year `period_end` before emitting `score`; require BOTH `gross_margin` and `operating_margin` non-`None` before emitting `quality_label`; require `debt_to_equity` non-`None` and not negative equity before emitting `risk_label`; append `"incomplete_fundamentals"` flag when any of the 7 is missing or mismatched.
- R2-2 / F3 & R3-1: evaluate all concepts in `edgar._CONCEPT_MAP[field]` and pick the concept with the newest valid FY `end` date (breaking ties by `_CONCEPT_MAP` priority order), never stopping at a stale primary concept across a tag switch.
- R2-3 / F4 & R3-2: local annual-row picker filters out rows with a `start` field whose `(end - start).days` is outside `330..400` (keeping instant balance-sheet rows without `start`), matches each `*_growth_yoy` prior year against its own `end` date within `330..400` days, and requires exact `end`-date equality on every ratio.
- R3-3: when only one of `LongTermDebtNoncurrent` or `LongTermDebtCurrent` is present at `target_end`, compare against aggregate `LongTermDebt` at exact `target_end` and use `LongTermDebt` if greater.
- F2: `negative_equity` (or `debt_to_equity < 0`) withholds `score=None` and `risk_label=None` and surfaces `fundamentals_flags`.
- F5: positive market cap `< $10M` formats as `"< $0.01B"` (never `"$0.00B"`).

## Scope

Implement Gate 2 universe qualification (excluding IV >= 50% which is T5 #923 and leveraged-partner swap which is T6 #924):
- Fixed universe from `income_rules.yaml` (`mega_caps` + `beginner_etfs`, deduplicated preserving order).
- Beginner ETF-only list (`beginner_only: bool = False`, selects `universe.beginner_etfs` only).
- Qualification rule per symbol:
  1. Leveraged ETF from `leveraged_mapping.values()` → qualifies (`qualification="leveraged_etf"`).
  2. Beginner ETF from `universe.beginner_etfs` (e.g. `QQQ`, `IWM`, `SMH`) → qualifies (`qualification="beginner_etf"`). Index ETFs have no corporate market cap, so skipping the corporate cap check keeps them from being falsely dropped.
  3. Any other stock → must have finite, non-bool, strictly positive `market_cap` in USD and `Decimal(str(market_cap)) >= Decimal(str(min_market_cap_billion)) * Decimal("1000000000")` (qualifies with `qualification="market_cap"`). Missing, invalid, non-positive, or below-threshold → dropped with `gate="universe"` and a clear reason (fail closed).
- Existing fundamentals scorer (`app.scoring.fundamentals_scorer.score_fundamentals`) shown as a **displayed value only** for passing corporate stocks (never filters, ranks, or drops any symbol; missing/error → `None`, never `0`).

Note: T3 (#921, market-safety gate) is stopped at its plan audit cap (`needs-kenneth`), so `POST /api/income/scan` keeps `market_safety.verdict = "not_checked"` in this ticket.

## Design

1. `backend/app/services/income_universe.py` (new — contains `income` in stem so `test_income_never_reaches_orders.py` covers it):
   - `select_universe(cfg: dict, *, beginner_only: bool = False) -> list[str]`:
     - Normalizes each symbol with `strip().upper()`, drops empty strings, deduplicates preserving first-seen order.
     - `beginner_only=True` → `cfg["universe"]["beginner_etfs"]`.
     - `beginner_only=False` → `cfg["universe"]["mega_caps"]` + `cfg["universe"]["beginner_etfs"]`.
   - `fetch_market_cap(symbol: str) -> float | None`:
     - Direct uncached `yfinance.Ticker(symbol).info.get("marketCap")` (does NOT use `app.data.market._market_cap_cache`, which caches transient `None` forever).
     - Validates finite, non-bool, strictly positive float (`> 0`). Returns `None` on any exception or invalid value.
   - `build_aligned_snapshot(symbol: str, cik: str, facts: dict) -> FundamentalsSnapshot | None` (pure helper inside `income_universe.py`, leaving `edgar.py` untouched):
     - `_pick_duration_checked_annual_values(vals)`: filters `form in ("10-K", "10-K/A")` and `fp == "FY"`, rejects any row that carries a `start` field whose `(end - start).days` is outside `330..400` (keeping instant balance-sheet rows that omit `start`, preventing Q4/stub rows inside `10-K`/`10-K/A` `fp="FY"` from overwriting the full-year row — fixes R3-2), deduplicates by `end` keeping the latest `filed` date, and sorts newest first.
     - `_extract_annual(facts, field)`: evaluates ALL concepts in `edgar._CONCEPT_MAP.get(field, [])` across unit keys `("USD", "shares", "USD/shares")` using `_pick_duration_checked_annual_values`, and returns the non-empty series with the newest `end` date (breaking ties by `_CONCEPT_MAP` priority order — fixes F3 / R2-2 / R3-1).
     - `_latest_and_prev_yoy(rows)`: takes `latest = rows[0]` with `latest_end = date.fromisoformat(latest["end"])` (skipping unparseable dates); scans `rows[1:]` for the first row whose `end` satisfies `330 <= (latest_end - prev_end).days <= 400` (each field uses its own `latest_end`, rejecting 2-year-old filings and mismatched fiscal years — fixes F4 / R2-3). Computes `edgar._yoy_growth(latest_val, prev_val)`.
     - `_value_at_end(rows, target_end)`: returns `edgar._to_decimal(r.get("val"))` for the row whose `date.fromisoformat(r["end"]) == target_end`, else `None`.
     - `_total_debt_at_end(facts, target_end)`: checks `LongTermDebtNoncurrent`, `LongTermDebtCurrent`, and aggregate `LongTermDebt` at exact `target_end`. If both components exist, returns their sum; if exactly one component exists and aggregate `LongTermDebt` also exists and is greater, returns `LongTermDebt`, else the single component; if neither component exists, returns `LongTermDebt` (fixes R3-3).
     - Period-aligned ratios (exact `end`-date equality on numerator & denominator):
       - `gross_margin = edgar._safe_div(_value_at_end(gp_rows, rev_end), rev)`
       - `operating_margin = edgar._safe_div(_value_at_end(op_rows, rev_end), rev)`
       - `debt_to_equity = edgar._safe_div(_total_debt_at_end(facts, eq_end), eq)`
       - `current_ratio = edgar._safe_div(_value_at_end(ca_rows, cl_end), cl)`
     - Checks whether all 7 scored fields share the same fiscal year `period_end`; if any field lags or differs from `rev_end` (or `period_end`), sets a flag / omits `score` in `summarize_fundamentals_snapshot` (fixes R3-1).
     - Returns `None` if all 7 scored fields are `None` or no `period_end` exists.
   - `summarize_fundamentals_snapshot(snap: FundamentalsSnapshot | None) -> dict | None`:
     - Returns `None` if `snap is None` or all 7 scored fields (`revenue_growth_yoy`, `eps_growth_yoy`, `gross_margin`, `operating_margin`, `debt_to_equity`, `current_ratio`, `share_growth_yoy`) are `None`.
     - Calls `health = score_fundamentals(snap, "Bullish")` (unchanged) and copies `flags = list(health.safety_flags)`.
     - `neg_eq = ("negative_equity" in flags) or (snap.debt_to_equity is not None and snap.debt_to_equity < 0)`.
     - `complete = all(v is not None for v in seven_fields)`.
     - If `not complete` and `"incomplete_fundamentals"` not in `flags`: appends `"incomplete_fundamentals"`.
     - Returns:
       - `"score"`: `int(health.score)` ONLY if (`complete and not neg_eq`), else `None` (never displays a score with imputed `50`s or negative-equity `de_s=100` — fixes F1, F2, R2-1).
       - `"quality_label"`: `health.quality_label` ONLY if (`snap.gross_margin is not None and snap.operating_margin is not None`), else `None` (never displays `"Strong"` from one missing margin — fixes R2-1).
       - `"risk_label"`: `health.risk_label` ONLY if (`snap.debt_to_equity is not None and not neg_eq`), else `None` (never displays `"Low"` for missing or negative equity — fixes F1, F2).
       - `"safety_flags"`: `flags`.
   - `fetch_fundamentals_summary(symbol: str) -> dict | None`:
     - Calls `edgar.ticker_to_cik(symbol)` and `edgar.fetch_company_facts(cik)` (avoids `app.services.fundamentals_store`, which imports `app.database` -> forbidden models `broker_attempt` and `daily_risk`).
     - Passes result through `build_aligned_snapshot` and `summarize_fundamentals_snapshot`. Catches exceptions and returns `None` (never drops, never emits `0`).
   - `qualify_universe(cfg: dict, *, beginner_only: bool = False, symbols: list[str] | None = None, market_cap_fn=None, fundamentals_fn=None) -> tuple[list[IncomeCandidate], list[DroppedStock]]`:
     - `symbols`: defaults to `select_universe(cfg, beginner_only=beginner_only)`. When explicitly passed, normalizes (`strip().upper()`) and deduplicates preserving order; if `beginner_only=True`, symbols not in `beginner_etf_set` are dropped with `gate="universe"`, `reason="not in beginner ETF-only list"`.
     - Leveraged ETF set = `{v.strip().upper() for v in cfg["leveraged_mapping"].values() if isinstance(v, str) and v.strip()}`.
     - Beginner ETF set = `{s.strip().upper() for s in cfg["universe"]["beginner_etfs"] if isinstance(s, str) and s.strip()}`.
     - `min_b_d = Decimal(str(cfg["universe"]["min_market_cap_billion"]))`; `min_cap_usd = min_b_d * Decimal("1000000000")`.
     - Per symbol:
       - If `beginner_only` and `sym not in beginner_etf_set`: drop (`gate="universe"`, `"not in beginner ETF-only list"`).
       - Else if `sym in leveraged_etfs`: pass (`qualification="leveraged_etf"`, no market-cap or fundamentals call).
       - Else if `sym in beginner_etf_set`: pass (`qualification="beginner_etf"`, no market-cap or fundamentals call).
       - Else:
         - Call `cap = cap_fn(sym)` (defaults to `fetch_market_cap`; catch exceptions → `cap = None`).
         - Check `_is_valid_positive_number(cap)` (rejects `bool`, `None`, non-numeric, `NaN`, `Inf`, `<= 0`). If invalid → drop (`gate="universe"`, `"market cap unavailable"`).
         - `cap_d = Decimal(str(cap))`.
         - If `cap_d < min_cap_usd`:
           - Format `cap_b_down = (cap_d / Decimal("1000000000")).quantize(Decimal("0.01"), rounding=ROUND_DOWN)` so e.g. `$199,999,000,000` prints `"$199.99B"`, never `"$200.00B"`.
           - If `cap_b_down == Decimal("0.00")` (i.e. `cap_d < $10,000,000`), use `"< $0.01B"` instead of `"$0.00B"` (fixes F5).
           - Drop (`gate="universe"`, `f"market cap {cap_label} is under ${min_b_fmt}B"` where `cap_label` is `"< $0.01B"` or `f"${cap_b_down}B"`).
         - Else (passes):
           - `cap_b_disp = float((cap_d / Decimal("1000000000")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))`.
           - Call `fund = fund_fn(sym)` (defaults to `fetch_fundamentals_summary`; catch exceptions → `fund = None`).
           - Append `IncomeCandidate(symbol=sym, mapped_from=None, qualification="market_cap", market_cap_billion=cap_b_disp, fundamentals_score=..., fundamentals_quality=..., fundamentals_risk=..., fundamentals_flags=...)`.

2. `backend/app/schemas/income.py` (edit):
   - Extend `IncomeScanRequest` with `beginner_only: bool = False`.
   - Extend `IncomeCandidate` with optional defaulted fields:
     - `qualification: Literal["market_cap", "leveraged_etf", "beginner_etf"] | None = None`
     - `market_cap_billion: float | None = None`
     - `fundamentals_score: int | None = None`
     - `fundamentals_quality: str | None = None`
     - `fundamentals_risk: str | None = None`
     - `fundamentals_flags: list[str] = Field(default_factory=list)`
   - Extend `IncomeScanResult` with `beginner_only: bool = False`.

3. `backend/app/routers/income.py` (edit):
   - In `POST /api/income/scan`, run `candidates, dropped = income_universe.qualify_universe(cfg, beginner_only=body.beginner_only)` and return them on `IncomeScanResult` with `beginner_only=body.beginner_only`.

4. `frontend/lib/incomeScan.ts` + `frontend/app/(frame)/screener/step-1-income/page.tsx` + `page.module.css` (edit):
   - Add optional candidate fields and `beginner_only?: boolean` to `IncomeScanResult`.
   - Add optional 3rd parameter `beginnerOnly?: boolean` to `runIncomeScan(mode, signal?, beginnerOnly?)` (sends `{ mode, beginner_only: Boolean(beginnerOnly) }`).
   - Add checkbox `"Beginner list (ETFs only)"` with `<Text size={12} weight={400}>` (per `CODING_STANDARDS.md`).
   - Render candidates with qualification badge, market cap (`$X.XXB` or `—`), fundamentals (`score/100 · quality` or `—`, never `0/100` for missing!), and any `fundamentals_flags` (e.g. `negative equity` caution tag when present).
   - Keep `Unvalidated`, `nothing is sent anywhere`, dropped list with gate (`universe`), and zero order/broker UI.

## Safety & Invariants

- New module `backend/app/services/income_universe.py` contains `income` in its stem (`test_income_never_reaches_orders.py` scans it automatically).
- Imports only `app.data.edgar`, `app.scoring.fundamentals_scorer`, and `app.schemas.income` (plus lazy `import yfinance` inside `fetch_market_cap`). Never imports `app.services.fundamentals_store` or `app.database`.
- Runtime isolation test runs `qualify_universe` in a fresh Python 3.11 process and confirms zero `FORBIDDEN` modules are loaded.
- Missing data is always `None` / `—`, never `0`.
- Fundamentals score is display-only and never drops or filters a stock.
- Existing `income_rules.yaml`, `contract_rules.yaml`, shared chain rows, and other screener modes are untouched.

## Tests (TDD: red before green)

- `backend/tests/test_income_universe.py`:
  - `select_universe`: full fixed list deduplicates while preserving order; `beginner_only=True` returns only `beginner_etfs`.
  - Leveraged ETF from `leveraged_mapping.values()` (`NVDL`, `TQQQ`, `TNA`, `SOXL`) qualifies without calling `market_cap_fn`.
  - Beginner ETF (`QQQ`, `IWM`, `SMH`) qualifies without calling `market_cap_fn`.
  - Exact `$200,000,000,000` (`200B`) passes with `qualification="market_cap"`.
  - `$199,999,999,999` drops with `gate="universe"` and reason showing `$199.99B` (never `$200.00B`!).
  - Missing (`None`), `0`, negative, `NaN`, `Inf`, `bool` (`True`), and provider exception for `market_cap` all drop with `gate="universe"`, `"market cap unavailable"`.
  - `beginner_only=True` with explicit corporate stock drops it with `gate="universe"`.
  - Fundamentals score displayed on passing stock (e.g. `82`, `"Strong"`, `"Low"`). Low fundamentals score (`score=5`, `"Weak"`, `"High"`) STILL passes (never drops!). Missing/error fundamentals → `None`, never `0`.
  - `build_aligned_snapshot`: quarterly-only primary tag falls through to fallback FY 10-K concept (F3); 2-year-old prior filing returns `None` YoY growth (not 2-year cumulative growth, F4); lagging `eps_diluted` uses its own `end` date; mismatched numerator/denominator `end` dates return `None` for ratios.
  - `summarize_fundamentals_snapshot`: all-7-`None` returns `None`; partial snapshot (6 of 7 present, or only 1 margin present) sets `score=None`, `quality_label=None` if either margin missing, `risk_label=None` if `debt_to_equity` missing, and adds `"incomplete_fundamentals"`; negative equity (`debt_to_equity=-6.0`, `safety_flags=['negative_equity']`) emits `score=None`, `risk_label=None`, and preserves `fundamentals_flags`; complete valid snapshot emits exact `score`, `quality_label`, `risk_label`.
  - Positive market cap `< $10M` (e.g. `5_000_000`) drops with `"< $0.01B"` (never `"$0.00B"`).
  - Runtime isolation: calling `qualify_universe` in a fresh Python 3.11 process loads zero `FORBIDDEN` modules.
- `backend/tests/test_income_scan_endpoint.py`:
  - `POST /api/income/scan` returns qualified `candidates` and `dropped` (`gate="universe"`), respects `beginner_only: true`, defaults `beginner_only` to `false`.
- `frontend/app/(frame)/screener/step-1-income/__tests__/page.test.tsx`:
  - Checkbox `"Beginner list (ETFs only)"` sends `beginner_only: true`.
  - Candidate row displays qualification, market cap (`$X.XXB` or `—`), and fundamentals (`score/100 · quality` or `—` when missing, never `0/100`).
  - Existing T1 tests stay green.
