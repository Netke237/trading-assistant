# Income Scanner T10 (#928) — The Other Three Modes Plan

**Part of:** #915 (Income / Wheel scanner, stage 1: scan and display only)
**Ticket:** #928 (`INCOME-SCANNER-T10`)
**Branch:** `board/income-scanner-t10-f746d497`
**Door:** two-way (numbers on a screen only: no order, broker call, deletion, schema change or message)

## What the spec and ticket ask

Ticket #928: "the mode picker and Low-risk weekly, Set-and-forget and Aggressive assignment with their bands and thresholds from config; the IV gate is checked under each band. Fixture: only a 24-day expiry exists under Low-risk weekly, so the result is 'no expiry in window'."

Spec #915 Gate 6 mode table (days to expiry / yield / chance of profit / breakeven buffer):

| Mode | DTE | Yield | Chance of profit | Breakeven buffer |
|---|---|---|---|---|
| Monthly churn (T9, shipped) | 25-35 | at least 5% | at least 70% | 10-15% or more |
| Low-risk weekly | 7-15 | at least 1% per week | at least 85% | about 15% |
| Set-and-forget | 60-90 (max 120) | 10-30% | about 50-65% | 24-33% |
| Aggressive assignment | 7-14 | about 8% | about 50-60% | narrow |

Spec rules that carry over unchanged: exact DTE band, no 10-day tolerance, a put outside the band is "no expiry in window"; IV at the expiry the chosen mode would trade, from the same chain rows as the put.

## Starting point (T1-T9 merged, `origin/main` a54ac0db5)

- `income_rules.yaml` `put_selection.modes` already holds all four modes, including `set_and_forget.dte_hard_max: 120`, `max_yield_pct` / `max_chance_of_profit_pct` on Set-and-forget and Aggressive assignment, and `breakeven_buffer_max_pct` on every mode. Only `monthly_churn`'s keys are read by code today; `income_config.validate` checks `_MODE_NUMERIC` for all four.
- Router `POST /api/income/scan`: Gates 2-6 run only `if body.mode == "monthly_churn"`; any other mode gets the qualified universe with a warning "... lands in T10 (#928)".
- Gates 2 (`income_chain.enrich_candidates_with_iv`), the T6 swap (which calls Gate 2 for the partner) and Gate 6 (`income_put_selection.apply_put_selection`) all read `modes[mode].dte_min/dte_max`; Gates 3-5 are mode-free. `apply_put_selection` reads `min_yield_pct`, `min_chance_of_profit_pct`, `breakeven_buffer_min_pct` only.
- Frontend: the mode picker already exists on `step-1-income/page.tsx` (all four modes, sends `mode`); `PutCard` shows the T9 numbers.

So the code is mode-generic except for: the router guard, the three mode rules Monthly churn does not have (per-week yield, ceilings, the 120-day hard maximum), and the card wording for them.

## Design

### 1. Router: every mode runs Gates 2-6

Remove the `monthly_churn` guard and the T10 warning; the same pipeline (memoised chain, spot and candles) runs for every mode with `mode=body.mode`. Market-unsafe still returns nothing.

### 2. Config (`income_rules.yaml`, validated in `income_config.validate`; an error refuses the scan)

New per-mode keys, required on every mode so nothing is implicit:

- `yield_basis: period | per_week`. `per_week` for `low_risk_weekly` ("at least 1% per week"), `period` for the other three. **PROPOSED** reading of "per week".
- `breakeven_buffer_is_ceiling: true | false` (a YAML boolean). `false` for `monthly_churn` (its max is the "15% or more" target, as T9 decided) and `low_risk_weekly` ("about 15%": min = max = 15, so a ceiling would demand exactly 15.00%); `true` for `set_and_forget` (24-33%) and `aggressive_assignment` ("narrow", PROPOSED 0-5 since T1). **PROPOSED.**

Optional keys already in the file, now read and validated:

- `max_yield_pct` (Set-and-forget 30; Aggressive has none, its "about 8%" stays a floor) and `max_chance_of_profit_pct` (Set-and-forget 65, Aggressive 60): when present they are **inclusive ceilings**; 0-100; must be >= the matching minimum. **PROPOSED**: the spec writes these as ranges.
- `dte_hard_max` (Set-and-forget 120): when present, a whole number >= `dte_max`. Others have none.

`breakeven_buffer_max_pct` validation is unchanged (number 0-100, >= min). `max_yield_pct` is compared with the yield on the mode's basis (per week for a `per_week` mode).

### 3. One chain window per mode: `income_chain.fetch_mode_chain(...)`

New helper in `income_chain.py`:

```python
def fetch_mode_chain(mode_cfg, symbol, *, chain_fn, today_et=None) -> dict
```

- Calls `chain_fn(symbol, dte_min, dte_max, today_et=today_et)`.
- If the result's status is `no_expiry_in_window` and `mode_cfg` has `dte_hard_max`, calls `chain_fn(symbol, dte_min, dte_hard_max, today_et=today_et)` once and returns that result (its midpoint pick, `(60 + 120) / 2 = 90`, chooses the listed expiry nearest 90, i.e. the first one past the band). Any other status (including `no_chain`) is returned as is: no second fetch.
- Returns the chain dict unchanged otherwise.

`enrich_candidates_with_iv` (so also the T6 swap, which calls it) and `apply_put_selection` both get their chain through `fetch_mode_chain`, so Gate 2's IV and Gate 6's put still come from the same rows (the router memo keys on `(symbol, dte_min, dte_max)`, so the fallback window is a second memo entry, fetched once).

`apply_put_selection`'s defensive DTE check uses `[dte_min, dte_hard_max or dte_max]`. A picked put whose DTE is above `dte_max` gets the label `"beyond the 90-day band (max 120)"` (text built from config: `beyond the {dte_max}-day band (max {dte_hard_max})`). In T9's reason string the window text stays the chain's own expiry and DTE.

### 4. Gate 6 rules per mode (`income_put_selection.py`)

`evaluate_put_row` adds:

- `yield_per_week_pct`: `yield_pct x 7 / dte`, 2 decimals `ROUND_HALF_UP`, computed from the unrounded yield (`credit / strike x 100 x 7 / dte`) then rounded once; `None` when credit or a positive int `dte` is missing. Computed for every mode (shown on the card only for `per_week` modes).
- The **basis yield** for the rules is `yield_per_week_pct` when `yield_basis == "per_week"`, else `yield_pct`.
- New failing rules, in this order after the existing ones (counted and named in the drop reason like T9's):
  - `yield` (existing) now compares the basis yield with `min_yield_pct`; its label says `yield under 1% per week` for a `per_week` mode.
  - `yield_ceiling`: basis yield above `max_yield_pct` (when present) -> `yield over 30%`.
  - `chance_of_profit` (existing).
  - `chance_of_profit_ceiling`: above `max_chance_of_profit_pct` (when present) -> `chance of profit over 65%`.
  - `breakeven` (existing floor).
  - `breakeven_ceiling`: when `breakeven_buffer_is_ceiling` is true, distance above `breakeven_buffer_max_pct` -> `breakeven over 33% below the price`.
- All rules decided on the rounded 2-decimal values, boundaries inclusive (as T9).

Order of the full list: no bid; crossed; no ask; outside window; no delta; open interest; spread; yield; yield ceiling; chance of profit; chance-of-profit ceiling; breakeven; breakeven ceiling.

**Picking** within a stock is unchanged (live first; `atm_put` highest qualifying strike, `otm_put` lowest).

**Ranking** across stocks: live before not live, then higher **basis yield** (per week for Low-risk weekly, so a 14-day put is not ranked above a 7-day put just for its longer life), then lower weekly RSI, then the T8 order. Monthly churn's order is unchanged (its basis is `period`).

### 5. Schema (`backend/app/schemas/income.py`)

`IncomePut` gains `yield_per_week_pct: float | None = None` and `yield_basis: Literal["period", "per_week"] = "period"` (additive). `labels` may now also carry the beyond-band text.

### 6. Frontend

- `frontend/lib/incomeScan.ts`: the two fields on `IncomePut` (optional).
- `PutCard`: when `yield_basis === 'per_week'`, the yield reads `Yield 1.20% (0.60% per week)`; every label other than `not live` renders as a dim line under the numbers (the `not live` pill stays as is). No number computed in the browser.
- The mode picker is unchanged (already sends the mode); a test pins that each of the three modes is sent.

### 7. Docs and state

- `docs/architecture.md` Income section: one sentence that all four modes run Gates 2-6, with the per-week yield, ceilings and 120-day fallback.
- `income_rules.yaml` comments for the new keys and the ceilings (PROPOSED flags).
- `PROJECT_STATE.json`: phase entry `INCOME-SCANNER-T10` (presence probe `def fetch_mode_chain` in `income_chain.py`), `active_phase` set to it.

## Tickets

#928 is itself a build ticket of #915 (size M, one backend service layer plus a two-line card change, ~400 lines with tests). No sub-tickets are cut: the T5-T9 precedent ran each `#915` ticket as one phase. One fresh implementer builds it test-first.

## Test plan (red before green)

Config (`test_income_config.py`):
1. Shipped values: `yield_basis` is `period`, `per_week`, `period`, `period`; `breakeven_buffer_is_ceiling` is false, false, true, true; Set-and-forget `max_yield_pct` 30, `max_chance_of_profit_pct` 65; Aggressive `max_chance_of_profit_pct` 60 and no `max_yield_pct`.
2. Errors: `yield_basis` missing or `"weekly"`; `breakeven_buffer_is_ceiling` missing or `"yes"`; `max_yield_pct` below `min_yield_pct` or 101; `max_chance_of_profit_pct` below min; `dte_hard_max` below `dte_max`, 120.5 or `true`.

Chain helper (`test_income_chain.py` or a new `test_income_modes.py`):
3. `fetch_mode_chain` with a stub: in-band result returned with one call; `no_expiry_in_window` with `dte_hard_max` -> second call with `(60, 120)` and its result returned; `no_expiry_in_window` without `dte_hard_max` -> one call; `no_chain` with `dte_hard_max` -> one call.

Gate 6 (`test_income_put_selection.py`, real `build_income_put_row` rows, spot 100):
4. **Per week**: Low-risk weekly, strike 85, bid 1.70, dte 14: yield 2.00, per week 1.00 -> passes the 1% floor (inclusive); bid 1.68 (1.98%, 0.99/week) fails "yield under 1% per week". Same put at dte 7 with bid 0.85 gives 1.00/week too.
5. **Per-week ranking**: two Low-risk weekly stocks, A 14 days 2.40% (1.20/week), B 7 days 1.40% (1.40/week): B ranks first.
6. **Ceilings**: Set-and-forget yield exactly 30.00% passes, 30.01% fails "yield over 30%"; chance of profit 65.00 passes, 66.00 fails "chance of profit over 65%"; breakeven 33.00% passes, 33.01% fails "breakeven over 33% below the price"; Monthly churn with a 40% breakeven still passes (not a ceiling); Low-risk weekly with a 20% breakeven passes.
7. **Aggressive assignment**: yield floor 8 (no ceiling: 12% passes), chance of profit 50-60 band, breakeven 0-5 band (5.00 passes, 5.01 fails, -0.01 fails).
8. **Hard max**: Set-and-forget row at dte 105 qualifies and carries label `beyond the 90-day band (max 120)`; dte 121 fails "no expiry in window"; dte 75 has no such label.
9. Monthly churn T9 tests unchanged and green (regression).

Endpoint (`test_income_scan_endpoint.py`):
10. Replace the three "must not run until T10" tests: each of `low_risk_weekly`, `set_and_forget`, `aggressive_assignment` runs the chain, trend and entry gates (stubs record the DTE windows: `(7, 15)`, `(60, 90)`, `(7, 14)`), no "T10" warning.
11. **The ticket fixture**: Low-risk weekly, the stub lists only a 24-day expiry (stub at the `market._tradier_get` level, through the real `fetch_income_put_chain`) -> the candidate shows `iv_status == "no_expiry_in_window"`, no put, `put_note` "not ranked: no expiry in window".
12. **Set-and-forget fallback end to end**: expirations at 45 and 105 days only -> Gate 2's IV and the put both come from the 105-day expiry (one fetch per window), the put carries the beyond-band label.
13. **IV under each band**: the same stock's ATM IV differs per mode because each mode's stub chain differs (7-15 vs 60-90), and the scan for each mode reports that mode's IV.

Frontend (`page.test.tsx` / `PutCard` test):
14. A `per_week` put shows `Yield 1.20% (0.60% per week)`; a `period` put shows no per-week text; a beyond-band label renders; missing per-week value is a dash.
15. Selecting each of the three modes sends it in the request body.

Standing: `test_income_never_reaches_orders.py` stays green.

## Non-goals

- No change to Monthly churn's numbers or order, to Gates 1, 3-5, liveness, the IV gate's rules, the shared chain rows or any contract rule value.
- No earnings (T11 #929), no order, order hint or broker call, no background job (#971).

## For Kenneth (design choices, not defects)

1. "Per week" = yield x 7 / days to expiry; Low-risk weekly ranks by that number.
2. Ranges written in the spec as `a-b` are inclusive bands (Set-and-forget yield 10-30%, chance of profit 50-65%, breakeven 24-33%; Aggressive chance of profit 50-60%, breakeven 0-5%). "About 15%" (Low-risk weekly breakeven) and "10-15% or more" (Monthly churn) are floors only; "about 8%" (Aggressive yield) is a floor only.
3. "Max 120" for Set-and-forget: only when no expiry lies in 60-90 days, the listed expiry nearest 90 up to 120 days is used, and the card says it is beyond the band.

## Audit record

- **Plan round 1** (fresh independent auditor, general-purpose subagent on Opus, plan at ecb357437): **0 gate findings, clean.** Below-gate notes (not fixed, per `audit_rule`): a 91-120-day fallback put ranks by whole-period yield (design, For Kenneth 3); `dte_min: 0` with `per_week` would compare `None` (unreachable with the shipped config); `evaluate_put_row` should emit `yield_basis` (it does: §5 field, set from the mode's config).
