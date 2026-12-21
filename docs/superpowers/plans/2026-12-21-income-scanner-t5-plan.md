# Income Scanner T5 (#923) — Income Chain Fetch and IV Gate Plan

**Part of:** #915 (Income / Wheel scanner, stage 1: scan and display only)
**Ticket:** #923 (`INCOME-SCANNER-T5`)
**Branch:** `board/income-scanner-t5-f50519b0`
**Door:** two-way (no orders, broker execution, deletions, schema changes, or messages)

## Preconditions & T2 Findings Applied

- T2 (#920, PR #1023) merged at `4d3cdfb93`; findings doc: `docs/superpowers/plans/2026-12-21-income-scanner-t2-tradier-sample-findings.md`.
- T2 confirmed on 2,410 live in-session Tradier rows:
  1. Per-contract mid IV is `greeks.mid_iv` (decimal, `0.47` = `47%`). Top-level `implied_volatility` does not exist on live rows. `greeks.smv_vol` is unused.
  2. `bid_date`, `ask_date`, `trade_date` are epoch milliseconds (13 digits). `greeks.updated_at` is a UTC string (`YYYY-MM-DD HH:MM:SS`) and can lag quotes by up to ~1 hour.
  3. `mid_iv == 0.0` means `"no IV"` for that contract (not `"no quote"` — 83/86 zero-IV rows had positive bid).
  4. `bid == 0.0` with positive `mid_iv` occurs on 348 rows (ask-only derived IV). A contract with no bid (`<= 0`) never supplies IV.
  5. `delta == 0.0` occurs on 283 rows; missing or zero delta must remain distinguishable from valid deltas (never defaulted to `0.0` when missing).
- Standing safety: `tests/test_income_never_reaches_orders.py` must stay green. `app.data.market`, `contract_rules.yaml`, and `app.data.quote_liveness` are NOT modified.

## Scope & Design

### 1. New module: `backend/app/services/income_chain.py`
Contains `income` in stem so `test_income_never_reaches_orders.py` checks it automatically. Lazy-imports `app.data.market` only for `_tradier_get`, `_tradier_base`, `_headers`, `_now`, `intraday_feed_lag_seconds`, and `app.scoring.contract_validator.max_quote_age_seconds`. Never calls `market.fetch_option_chain*`, never reads shared chain rows' `iv`/`ivRank`/`ivPercentile`, and never writes `_candles_cache`.

- **Strict date & exact DTE band:**
  - `pick_income_expiration(dates: list[str], dte_min: int, dte_max: int, today_et: date) -> str | None`
  - Parses each date strictly via `income_config.parse_strict_date` (skips malformed entries, logs warning).
  - Keeps only expiries with `dte_min <= (exp_date - today_et).days <= dte_max` (**zero tolerance**, no 10-day fallback).
  - Returns the in-band expiry closest to midpoint `(dte_min + dte_max) / 2` (tie-break: shorter DTE), or `None` when none fall in band.
- **Numeric parsing & boundary-safe IV formatting:**
  - `_parse_decimal_nonneg(val) -> Decimal | None`: rejects `bool`, `None`, non-numeric, `NaN`, `Inf`, `< 0`.
  - `_parse_decimal_pos(val) -> Decimal | None`: same, plus strictly `> 0`.
  - `_parse_finite_float(val) -> float | None`: rejects `bool`, `None`, non-numeric, `NaN`, `Inf`.
  - `_format_iv_pct(iv_d: Decimal, thresholds: tuple[Decimal, ...]) -> str`: formats `iv_d` with a trailing `"%"` for display/reasons without ever flipping or collapsing across any active threshold (`min_iv`, `sweet_low`, `sweet_high`, `flag_above`). Tries `(ROUND_HALF_UP, ROUND_DOWN, ROUND_UP)` to `0.01` in order and returns `f"{rounded:.2f}%"` for the first candidate whose `< / == / >` relation matches `iv_d` for every threshold in `thresholds`; if no 2-dp rounding preserves every threshold comparison, falls back to `f"{format(iv_d.normalize(), 'f')}%"`. Both backend `iv_reason` and frontend display use this string (never `toFixed(1)`).
  - `_fmt_pct(d: Decimal) -> str`: prints integral thresholds without trailing decimals (`50`), else normalized decimals (`49.5`). Never hardcodes `50%` or `70%`.
- **Bid-only quote freshness:**
  - `income_quote_liveness_inputs() -> tuple[float, bool, float, float]`: captured **once per chain fetch** so every row uses the same instant. `now_s = market._now()`, `now_et = datetime.fromtimestamp(now_s, tz=MARKET_TZ)`, `session_open = is_nyse_trading_day(now_et.date()) and dtime(9, 30) <= now_et.time() <= income_indicators.nyse_session_close_time(now_et.date())`, `feed_lag_s = float(market.intraday_feed_lag_seconds())`, `max_age_s = max_quote_age_seconds()`.
  - `classify_sell_quote(sell_bid: float | None, bid_date_ms: Any, *, now_s: float, session_open: bool, feed_lag_s: float, max_age_s: float) -> tuple[QuoteState, float | None]`: reuses `quote_liveness._stamp_s` for `bid_date_ms` ONLY — **never reads `ask_date_ms`**. Rules (first match wins):
    1. `sell_bid is None or not math.isfinite(sell_bid) or sell_bid <= 0` → `("one_sided", bid_age_s)`
    2. `not session_open` → `("session_closed", bid_age_s)`
    3. `bid_age_s is None` → `("stale", None)`
    4. `bid_age_s > max_age_s` → `("stale", bid_age_s)`
    5. otherwise → `("live", bid_age_s)`
- **Put-row builder (no `bid`/`ask` keys, no mid-spread reconstruction):**
  - `build_income_put_row(raw: dict, symbol: str, expiry: str, dte: int, quote_inputs: tuple[float, bool, float, float]) -> dict | None`
  - Accepts only `raw.get("option_type") == "put"`.
  - **Contract identity & standard-multiplier guards (fixes T5-PLAN-G3, T5-PLAN-G4):**
    - Strictly parses `raw.get("expiration_date")` via `income_config.parse_strict_date`; skips row if `None`, malformed (`ValueError`), or `!= parse_strict_date(expiry)`.
    - Requires `isinstance(raw.get("root_symbol"), str)` and `raw["root_symbol"].strip().upper() == symbol.strip().upper()`; skips adjusted/non-standard roots (e.g. `TQQQ1`).
    - Requires `cs = raw.get("contract_size")` is non-bool numeric (`isinstance(cs, (int, float)) and not isinstance(cs, bool)`) and `cs == 100`; skips non-standard contract sizes.
  - Validates strike via `app.data.strike.canonical_strike`; skips row if invalid.
  - Reads raw Tradier `bid` → `sellBid` and `ask` → `sellAsk` (never named `bid` or `ask`, never computed from mid/spread).
  - `hasBid = sell_bid_d is not None and sell_bid_d > 0`.
  - `crossed = sell_bid_d is not None and sell_ask_d is not None and sell_bid_d > sell_ask_d`.
  - Reads `greeks.mid_iv` ONLY (never top-level `implied_volatility`, never `smv_vol`, never `ivRank`/`iv_rank`).
  - If `hasBid and not crossed` and `mid_iv` is finite `> 0`: `sellIvPctDecimal = Decimal(str(mid_iv)) * Decimal("100")`, `sellIvPct = float(sellIvPctDecimal)`. Otherwise `sellIvPct = None` (zero IV or missing IV or no bid or crossed quote never supplies IV).
  - `delta`: raw finite numeric `float` or `None` (never coerced to `0.0` when missing; exact `0.0` stays `0.0`).
  - `quoteState`, `quoteLive` (`quoteState == "live"`), `bidAgeS` (`round(bid_age_s, 1)` if not `None` else `None`).
  - Also preserves: `optionSymbol`, `symbol`, `strike`, `expiry`, `dte`, `openInterest`, `volume`, `bidDateMs`, `askDateMs`, `greeksUpdatedAt`.
- **Income fetchers (Tradier GET only):**
  - `fetch_spot_price(symbol: str) -> float | None`: Tradier `/v1/markets/quotes?symbols=<symbol>`. Uses finite positive `last`, else finite positive `close`. Rejects `bool`, non-finite, `<= 0`, or request errors → `None`. Never reads `_candles_cache` or falls back to yfinance.
  - `fetch_income_put_chain(symbol: str, dte_min: int, dte_max: int, *, today_et: date | None = None) -> dict`:
    - Uses `today_et = datetime.fromtimestamp(market._now(), tz=MARKET_TZ).date()` when omitted (never host `date.today()`).
    - Calls `/v1/markets/options/expirations?symbol=<symbol>&includeAllRoots=false` (excludes adjusted/non-standard roots). Normalizes single-string `expirations.date` to a 1-element list.
    - Empty/error/missing expirations → `{"status": "no_chain", "expiry": None, "dte": None, "rows": [], "reason": "no option chain"}`.
    - `target_exp = pick_income_expiration(dates, dte_min, dte_max, today_et)`.
    - If `target_exp is None` → `{"status": "no_expiry_in_window", "expiry": None, "dte": None, "rows": [], "reason": "no expiry in window"}`.
    - Calls `/v1/markets/options/chains?symbol=<symbol>&expiration=<target_exp>&greeks=true`. Normalizes single-dict `options.option` to a 1-element list.
    - Empty/error/missing puts → `{"status": "no_chain", "expiry": target_exp, "dte": dte, "rows": [], "reason": "no option chain"}`.
    - Builds rows with a single `income_quote_liveness_inputs()` call.
    - Returns `{"status": "ok", "expiry": target_exp, "dte": dte, "rows": rows, "reason": None}`.
- **ATM selection & Gate 2 IV evaluation:**
  - `evaluate_iv_gate(cfg: dict, *, chain_result: dict, spot_price: float | None) -> dict`:
    - Propagates `"no_chain"` and `"no_expiry_in_window"`.
    - Validates `spot_price` is finite non-bool `> 0`; else returns `iv_status="no_iv"`, `iv_reason="no IV (spot price unavailable for ATM IV)"`.
    - Selects the single put row minimizing `abs(Decimal(str(row["strike"])) - Decimal(str(spot_price)))`, tie-breaking by lower strike. Never falls back to a distant strike.
    - Reads ATM `sellBid`, `crossed`, `sellIvPct`, `quoteState`, `quoteLive`, `bidAgeS`.
    - If `not row["hasBid"]`: `iv_status="no_iv"`, `iv_reason="no IV (ATM put has no bid)"`.
    - Else if `row["crossed"]`: `iv_status="no_iv"`, `iv_reason="no IV (ATM put quote is crossed)"`.
    - Else if `row["sellIvPct"] is None`: `iv_status="no_iv"`, `iv_reason="no IV (ATM put mid IV missing or 0)"`.
    - Else computes exact `Decimal` comparison against `cfg["universe"]`:
      - `min_iv = Decimal(str(u["min_iv_pct"]))` (50)
      - `sweet_low = Decimal(str(u["iv_sweet_spot_low_pct"]))` (40)
      - `sweet_high = Decimal(str(u["iv_sweet_spot_high_pct"]))` (70)
      - `flag_above = Decimal(str(u["iv_flag_above_pct"]))` (70)
      - `iv_disp = _format_iv_pct(iv_d, (min_iv, sweet_low, sweet_high, flag_above))` (fixes T5-PLAN-G1; also returned as `atm_iv_display`).
      - `in_sweet_spot = sweet_low <= iv_d <= sweet_high`
      - `flags`: append `f"iv_above_{_fmt_pct(flag_above)}"` when `iv_d > flag_above`; append `"not live"` when `not row["quoteLive"]`.
      - If `iv_d < min_iv`: `iv_status="below_min"`, `iv_reason=f"IV {iv_disp} below {_fmt_pct(min_iv)}% minimum (swap eligible)"` (T5 does NOT drop or swap — T6 owns the swap).
      - Else: `iv_status="pass"`, `iv_reason=f"IV above {_fmt_pct(flag_above)}%: quality check"` when `iv_d > flag_above`, else `None` (fixes T5-PLAN-G2 — no hardcoded `50%`/`70%`).
- **Batch enricher:**
  - `enrich_candidates_with_iv(cfg: dict, candidates: list[IncomeCandidate], *, mode: str, chain_fn=None, spot_fn=None, today_et: date | None = None) -> list[IncomeCandidate]`
  - Reads exact `dte_min`, `dte_max` from `cfg["put_selection"]["modes"][mode]`.
  - Attaches IV fields via `model_copy(update=...)`. Catches unexpected per-symbol errors and records `iv_status="no_chain"` so one symbol never breaks the scan.

### 2. Schema: `backend/app/schemas/income.py`
- Add `IncomeIvStatus = Literal["not_checked", "pass", "below_min", "no_iv", "no_chain", "no_expiry_in_window"]`.
- Add `IncomeIvThresholds(BaseModel)` (`min_iv_pct`, `iv_sweet_spot_low_pct`, `iv_sweet_spot_high_pct`, `iv_flag_above_pct` — floats populated from `cfg["universe"]` so the UI never hardcodes `50%` or `70%`, fixes T5-PLAN-G2).
- Add `iv_thresholds: IncomeIvThresholds | None = None` to `IncomeScanResult`.
- Extend `IncomeCandidate` with optional defaulted fields:
  - `atm_iv_pct: float | None = None`
  - `atm_iv_display: str | None = None`
  - `atm_strike: float | None = None`
  - `chain_expiry: str | None = None`
  - `chain_dte: int | None = None`
  - `iv_status: IncomeIvStatus = "not_checked"`
  - `iv_in_sweet_spot: bool | None = None`
  - `iv_flags: list[str] = Field(default_factory=list)`
  - `iv_reason: str | None = None`
  - `quote_state: Literal["live", "one_sided", "session_closed", "stale"] | None = None`
  - `quote_live: bool | None = None`
  - `bid_age_s: float | None = None`

### 3. Router: `backend/app/routers/income.py`
- Populate `iv_thresholds` on `IncomeScanResult` from `cfg["universe"]`.
- When `safety.verdict == "safe"`:
  - Run `income_universe.qualify_universe(cfg, beginner_only=body.beginner_only)`.
  - If `body.mode == "monthly_churn"`: run `income_chain.enrich_candidates_with_iv(cfg, candidates, mode=body.mode)`.
  - Else (`low_risk_weekly`, `set_and_forget`, `aggressive_assignment`): do NOT run `monthly_churn` chain fetch under another mode's label; leave `iv_status="not_checked"` and append a warning explaining that chain fetch and IV gate run for `monthly_churn` only until T10 (#928).

### 4. Frontend: `frontend/lib/incomeScan.ts` + `frontend/app/(frame)/screener/step-1-income/page.tsx`
- Mirror new optional fields (`atm_iv_display`, `iv_thresholds`, etc.) on `IncomeCandidate` and `IncomeScanResult` in `incomeScan.ts`.
- On each candidate row, append `IV: ...` after `Cap: ... · Fundamentals: ...` (preserving all existing T4 text assertions):
  - `pass` / `below_min` with `atm_iv_display` (or fallback `typeof atm_iv_pct === 'number' && Number.isFinite(atm_iv_pct) ? `${atm_iv_pct}%` : '—'` — never `toFixed(1)` or `toFixed(2)`): display the backend's boundary-safe string plus config-driven notes using `result.iv_thresholds` (`below ${min}%` / `below minimum`, `sweet spot`, `quality check >${flag}%` / `quality check`, `not live`) — never hardcoded `50%` or `70%`.
  - `no_iv` → `no IV`
  - `no_chain` → `no chain`
  - `no_expiry_in_window` → `no expiry in window`
  - `not_checked` / missing → `—` (never `0%`).

## Explicit Non-Goals (deferred to T6–T11)
- No leveraged-partner swap execution or dropping below-50% stocks (T6 #924).
- No put ranking / yield / collateral / breakeven / 50% buyback math (T9 #927).
- No non-`monthly_churn` mode execution in `/api/income/scan` (T10 #928).
- No changes to `market.py`, `quote_liveness.py`, `contract_rules.yaml`, or `income_rules.yaml`.

## Test Plan (Red Before Green)
1. `backend/tests/test_income_chain.py` (new):
   - Exact DTE window: 24-day expiry under `[25, 35]` returns `None` (`"no expiry in window"`); 25 and 35 included; midpoint + shorter tie-break; malformed date skipped.
   - Raw `sellBid`/`sellAsk` keys only (no `bid`/`ask` keys); rounding fixture (`bid=4.60, ask=5.41` → `sellBid=4.60`, not `4.59`); one-sided fixture (`bid=0, ask=0.30` → `sellBid=0.0, hasBid=False, sellIvPct=None`); crossed quote (`bid=5.0, ask=4.0` → `crossed=True, sellIvPct=None`).
   - Bid-only freshness: 29-min bid + 2s ask (live at 30m limit); 31-min bid + 2s ask (`stale` / `quoteLive=False` even though ask is 2s old!); session closed → `session_closed`; `bid=0` → `one_sided`; missing `bid_date` → `stale`.
   - IV source & zero/missing guards: top-level `implied_volatility` and `ivRank=80` ignored; `greeks.mid_iv=0.45` with `ivRank=80` → `atm_iv_pct=45.0, iv_status="below_min"` (not 80%); `greeks.mid_iv=0.0` with `bid>0` → `"no IV"`; missing `greeks` / missing `mid_iv` → `"no IV"`; `bid=0` with positive `mid_iv` → `"no IV"`; `spot_price=None` → `"no IV"`.
   - Exact boundary & boundary-safe display: `0.50` → `pass`, `0.4999` → `below_min` + `atm_iv_display == "49.99%"` (never `"50.0%"`), `0.49999` → `below_min` + `atm_iv_display == "49.99%"`, `0.3999` → `in_sweet_spot=False` + `"39.99%"`, `0.7004` → `iv_above_70` + `"70.04%"`, `0.70001` → `iv_above_70` + `"70.01%"`, `0.60` → `pass` + `in_sweet_spot=True`, `0.75` → `pass` + `iv_above_70` + `in_sweet_spot=False`.
   - Custom config thresholds (`min_iv_pct=45`, `iv_flag_above_pct=65`): reasons use `"45%"` and `"65%"` (never hardcoded `50%`/`70%`).
   - Contract identity guards: mismatched/missing/malformed `expiration_date` skipped; non-matching `root_symbol` (e.g. `TQQQ1`) skipped; `contract_size != 100` (e.g. `50`, `10`, `True`, `None`) skipped; `fetch_income_put_chain` passes `includeAllRoots="false"`.
   - Real T2 fixture (`tradier_put_chain_in_session_2026-12-21.json`): NVDA/NVDL/QQQ parse cleanly with `greeks.mid_iv`; real zero-IV row keeps `sellBid > 0` and gives `sellIvPct=None`.
   - Delta missing stays `None` (never `0.0`); `delta=0.0` stays `0.0`.
   - `fetch_income_put_chain`: no expirations → `"no_chain"`; only out-of-window expiry → `"no_expiry_in_window"`; empty chain / HTTP error → `"no_chain"`; valid chain passes exact `today_et` date (not host date).
2. `backend/tests/test_income_scan_endpoint.py` (extend):
   - Safe `monthly_churn` scan enriches candidates with IV statuses, handles `no_chain` for one stock without failing others, and does NOT call `enrich_candidates_with_iv` for `low_risk_weekly` (records warning).
3. `frontend/app/(frame)/screener/step-1-income/__tests__/page.test.tsx` (extend):
   - Renders `IV: 45.00%` (`below 50%`), `IV: 49.99%` (never `50.0%`), `IV: 62.00%` (`sweet spot`), `IV: 75.00%` (`>70%`), custom `iv_thresholds` (`below 45%`, `>65%`), `IV: no IV`, `IV: no chain`, `IV: no expiry in window`, `not live`, and `—` for `not_checked` (never `0%`).
4. Standing check: `backend/tests/test_income_never_reaches_orders.py` passes.
