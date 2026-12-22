# Income Scanner T9 (#927) — Put Selection for Monthly Churn Plan

**Part of:** #915 (Income / Wheel scanner, stage 1: scan and display only)
**Ticket:** #927 (`INCOME-SCANNER-T9`)
**Branch:** `board/income-scanner-t9-612cb29c`
**Door:** two-way (numbers on a screen only: no order, broker call, deletion, schema change or message)

## What the spec and ticket ask (Gate 6, #915)

For stocks that pass Gates 1-5 in `monthly_churn`, pick the best put to sell and show its numbers:

- Mode filter (Monthly churn): 25-35 days to expiry, yield at least 5%, chance of profit at least 70%, breakeven buffer "10-15% or more".
- **Credit = the bid** (or the configured fill between bid and ask; default the bid). Never rebuilt from mid and spread. A bid of 0 or less = "no bid": no credit, not ranked.
- Yield = credit / strike. Chance of profit = 1 - |delta|, labelled an approximation; delta missing or exactly 0 = "no delta", never 100%, left out of the filter and the ranking.
- Breakeven distance; price if assigned = strike - credit; collateral = strike x 100 x contracts; price at 50% profit = half the credit.
- Liquidity and bid-ask limits: the open-interest and spread values the existing contract rules use, reused as values (not copied).
- "Not live" judged on the bid's own timestamp alone (T5 already does this per row); a not-live quote is labelled and never ranked above a live one.
- Ranking, keeping lowest weekly RSI as the tie-break (T8 hand-over); the OTM / ATM tier from T8 steers the strike.
- The card shows the "nothing is sent" text and "Earnings: not yet checked" (T11 #929 fills earnings).
- Fixtures: wide spread (4.60 / 5.40 gives 4.6%, 95.40), rounding (4.60 / 5.41 gives credit 4.60), one-sided, stale bid, delta -0.30 gives 70%, no delta.
- Out of scope: other modes (T10 #928), earnings (T11 #929).

## Starting point (T5-T8 merged)

- Router `monthly_churn` branch: `qualify_universe` -> `enrich_candidates_with_iv` (T5: fetches each chain, keeps only the IV fields, drops the rows) -> `apply_leveraged_swap` (T6: the partner's chain is fetched inside) -> `apply_trend_gate` (T7) -> `apply_entry_gate` (T8; candidates sorted by weekly RSI ascending, stable).
- `income_chain.fetch_income_put_chain(symbol, dte_min, dte_max, *, today_et)` returns `{"status", "expiry", "dte", "rows", "reason"}`; each row (`build_income_put_row`) has `strike`, `expiry`, `dte`, `sellBid`, `sellAsk`, `hasBid`, `crossed`, `delta` (finite float or None), `openInterest` (int or None), `sellIvPct`, `quoteState`, `quoteLive`, `bidAgeS`, `optionSymbol`. Liveness is already bid-only, against `contract_validator.max_quote_age_seconds()` (30 minutes).
- `income_chain.fetch_spot_price(symbol)` gives the price used for the ATM IV.
- `income_rules.yaml` `put_selection` holds `credit_fill_pct_between_bid_and_ask: 0`, `profit_take_pct: 50` and the mode table; `IncomeGate` already lists `put_selection`.
- `contract_rules.yaml` `hard_reject`: `min_open_interest: 200`, `max_bid_ask_spread_pct: 0.20` (a fraction of the mid, `(ask - bid) / ((bid + ask) / 2)`, as `_hard_reject_reasons` computes it).

## Design

### 1. One chain and one spot fetch per symbol per scan (router)

T5 throws the chain rows away. Rather than fetch every chain twice, the router memoises `income_chain.fetch_income_put_chain` and `income_chain.fetch_spot_price` per request (looked up at call time so test stubs still apply; a raised fetch is not cached), exactly like T8's `_memo_candles`, and passes them as `chain_fn` / `spot_fn` to `enrich_candidates_with_iv`, `apply_leveraged_swap` and the new put gate. So Gate 2's IV and Gate 6's put come from the same rows and the same price. Memo key for the chain: `(symbol, dte_min, dte_max)`.

### 2. Config

`income_rules.yaml` `put_selection` gains one key, validated (error, scan refused):

- `contracts: 1` — contracts the collateral is shown for. **PROPOSED** (the note does not state it). Whole number 1-100.

`contract_validator.py` gains a read-only accessor next to `hard_reject_delta_band()`: `hard_reject_liquidity_limits() -> (min_open_interest: int, max_bid_ask_spread_pct: float)`, reading the same cached `hard_reject` block. No contract rule value changes.

Monthly churn's `breakeven_buffer_max_pct: 15` is the note's "15% or more" target, **not a ceiling**: the filter uses `breakeven_buffer_min_pct` (10) as a floor. A YAML comment says so. (The other modes' ranges are T10's to decide.)

### 3. New module `backend/app/services/income_put_selection.py`

Stem contains `income`, so `test_income_never_reaches_orders.py` covers it. Imports only `app.schemas.income`, `app.services.income_config`, `app.scoring.contract_validator` (already imported by `income_chain`), `decimal`.

```
evaluate_put_row(cfg, row, *, spot, mode) -> dict
    # pure: the card numbers for one chain row plus "fail": None | <first failed rule>
apply_put_selection(cfg, candidates, *, mode, chain_fn, spot_fn, today_et=None)
    -> tuple[list[IncomeCandidate], list[DroppedStock]]
```

**Numbers for one row** (`Decimal` from `str(value)`, money to the cent, percents to 2 decimals `ROUND_HALF_UP`; rules decided on the rounded values, as T8):

- `bid` / `ask`: the row's `sellBid` / `sellAsk`.
- `credit`: `None` when `hasBid` is false (bid missing or <= 0). Else `bid + (ask - bid) x fill / 100`, rounded **down** to the cent (never above what the fill gives); with fill 0 it is exactly the bid. Fill > 0 with no ask: the bid.
- `yield_pct = credit / strike x 100`.
- `chance_of_profit_pct = (1 - |delta|) x 100`; `None` ("no delta") when delta is `None`, exactly 0 or `|delta| > 1`.
- `assigned_price = strike - credit` (also the breakeven at expiry).
- `breakeven_distance_pct = (spot - assigned_price) / spot x 100` (how far the stock can fall before the trade loses; negative when the breakeven is above the price).
- `collateral = strike x 100 x contracts`.
- `buy_back_price = credit x (100 - profit_take_pct) / 100`, rounded **down** to the cent (buying back at or under it keeps at least 50%).
- `spread_pct = (ask - bid) / ((bid + ask) / 2) x 100`; `None` when either side is missing or the mid is 0.
- `open_interest`, `iv_pct` (the row's own `sellIvPct`, 2 decimals), `quote_state`, `quote_live`, `bid_age_s`, `labels` (`"not live"` when not live).

**First failed rule, in this order** (each named in the drop reason): no bid; crossed quote (bid above ask); no ask; outside the day window (defensive: the fetch already keeps the exact band); no delta; open interest under the contract-rules minimum (or missing); spread over the contract-rules maximum; yield under `min_yield_pct`; chance of profit under `min_chance_of_profit_pct`; breakeven under `breakeven_buffer_min_pct` below the price. Boundaries are inclusive (exactly 5.00%, 70.00%, 10.00%, open interest 200, spread 20.00% all pass).

**Picking the put for one stock** (rows that fail nothing):

1. Live rows first: a not-live row is picked only when no live row qualifies.
2. The T8 tier steers the strike: `atm_put` -> the **highest** qualifying strike (nearest the money, most premium); `otm_put` -> the **lowest** qualifying strike (furthest out of the money that still meets every rule).

**Placement:**

- Candidate with `iv_status != "pass"` (no chain, no IV, no expiry in window): unchanged data gap from T5. It stays in `candidates`, no put, not ranked, `put_note` = "not ranked: <no chain | no IV | no expiry in window>". Its chain is not re-read.
- Spot price missing at this point: stays, not ranked, `put_note` "not ranked: no price for the breakeven".
- Chain rows present but no row qualifies: **dropped**, gate `put_selection`, reason e.g. `No put meets Monthly churn (2027-01-22, 32 days): 6 checked; 2 no bid, 1 no delta, 3 yield under 5%` (counts by first failed rule, in the order above), `; mapped from X` on a swapped row.
- A put picked: kept with `put` (the card numbers) and `put_rank`.

**Ranking** across kept candidates with a put: live before not live, then higher `yield_pct`, then lower `weekly_rsi` (the spec's tie-break), then the T8 order (stable sort). `put_rank` = 1..n. Unranked candidates follow in their T8 order with `put_rank = None`.

### 4. Schema `backend/app/schemas/income.py`

New `IncomePut` (all money and percents as floats already rounded as above): `option_symbol`, `strike`, `expiry`, `dte`, `bid`, `ask`, `credit`, `credit_fill_pct`, `yield_pct`, `delta`, `chance_of_profit_pct`, `assigned_price`, `breakeven_distance_pct`, `collateral`, `contracts`, `buy_back_price`, `profit_take_pct`, `open_interest`, `spread_pct`, `iv_pct`, `quote_state`, `quote_live`, `bid_age_s`, `labels`.

`IncomeCandidate` gains (additive; `None` = not checked): `put: IncomePut | None`, `put_rank: int | None`, `put_note: str | None`, `earnings_status: Literal["not_checked"] = "not_checked"` (T11 extends it). No order or order-hint field anywhere.

### 5. Router

After the entry gate, in `monthly_churn` only:

```python
candidates, put_dropped = income_put_selection.apply_put_selection(
    cfg, candidates, mode=body.mode, chain_fn=chain, spot_fn=spot)
dropped = dropped + put_dropped
```

The other-modes warning names put selection too.

### 6. Frontend

- `frontend/lib/incomeScan.ts`: `IncomePut` type and the four candidate fields (optional).
- `step-1-income/page.tsx`: under a candidate with a put, a put card: `#1 · Sell the 85 put, 2027-01-22 (32 days)`, then `Credit 4.50 (bid) · Yield 5.29% · Chance of profit 75.00% (approximation: 1 − |delta|)`, `If assigned 80.50 · Breakeven 19.50% below the price · Collateral $8,500.00 (1 contract)`, `Buy back at 2.25 for 50% profit · Open interest 500 · Spread 6.45%`, a `not live` tag when not live, `Earnings: not yet checked`, and the result's `nothing_sent_text`. No number is computed in the browser; a missing value is a dash, never 0. A candidate without a put shows its `put_note`.
- Tests in `page.test.tsx`: a ranked put renders every number and both texts; a not-live put shows the tag; an unranked candidate shows its note and no card.

### 7. Docs and state

- `docs/architecture.md` Income section: one sentence on `income_put_selection.py`.
- `PROJECT_STATE.json`: phase entry `INCOME-SCANNER-T9` (presence probe on `def apply_put_selection` in `income_put_selection.py`), `active_phase` set to it.

## Test plan (red before green)

New `backend/tests/test_income_put_selection.py` (rows built with the real `income_chain.build_income_put_row`, live quote inputs unless stated; spot 100 unless stated):

1. **Wide spread** (strike 100, bid 4.60, ask 5.40): credit 4.60, yield 4.6, price if assigned 95.40, breakeven distance 4.6 (spot 100), buy back 2.30, collateral 10000; fails "yield under 5%" (the mid 5.00 never shows).
2. **Rounding** (bid 4.60, ask 5.41): credit 4.60, not 4.59.
3. **Fill from config**: fill 50 on 4.60 / 5.41 gives 5.00 (5.005 rounded down); fill 0 gives the bid.
4. **One-sided** (bid 0, ask 0.30): credit `None`, fails "no bid", never picked even when it is the only row (stock dropped, reason names "no bid").
5. **Stale bid**: a bid 31 minutes old with a 2-second-old ask is "not live" (labels hold "not live"); between a live and a stale qualifying put of the same stock, the live one is picked even when the stale one yields more; across stocks, a live put ranks above a not-live one with a higher yield. (The ticket says "29 min old bid"; T5 already pins 29 minutes as live under the 30-minute limit, so T9 uses 31 minutes. Noted for Kenneth.)
6. **Delta -0.30** gives 70.00 and passes the 70% floor (inclusive); -0.31 gives 69.00 and fails.
7. **No delta**: greeks missing, and delta exactly 0: `chance_of_profit_pct` `None` (never 100), fails "no delta", not picked.
8. **Boundaries**: yield exactly 5.00% passes, 4.99% fails; breakeven exactly 10.00% passes, 9.99% fails; open interest 200 passes, 199 and missing fail; spread exactly 20.00% passes, over fails.
9. **Tier steers the strike**: three qualifying strikes; `atm_put` picks the highest, `otm_put` the lowest.
10. **Ranking**: two live candidates with different yields -> higher yield first, `put_rank` 1 and 2; equal yields -> lower weekly RSI first whatever the input order.
11. **Placement**: `no_chain` and `no_iv` candidates stay unranked with their note, after the ranked ones; a chain with no qualifying put drops at `put_selection` with the counted reason and `; mapped from NVDA` on a partner.
12. **Contracts** from config: `contracts: 2` doubles the collateral.

Config tests (`test_income_config.py`): `contracts` exists and is 1; 0, 1.5, `true` and 101 are errors. Contract accessor: returns `(200, 0.2)` from the shipped file.

Endpoint (`test_income_scan_endpoint.py`):
- New end-to-end safe `monthly_churn` scan: TSLA (ATM tier, live chain with three qualifying strikes and one one-sided row) gets a put with the highest qualifying strike and its numbers; NVDA swapped to NVDL (OTM tier) gets the lowest qualifying strike; a stock with only non-qualifying puts drops at `put_selection`; each chain fetched once per symbol (memo), the same rows give the IV and the put; ranks 1..n; no candidate carries an order field.
- The T5-T8 endpoint tests whose stub chains hold only one non-qualifying put (strike 100, bid 4.60, delta -0.35, no open interest) get one extra qualifying row in the stub (strike 85) so their stocks stay candidates; the strike-100 row stays, so their asserted ATM IV values are unchanged.

Frontend tests as in §6.

Standing: `test_income_never_reaches_orders.py` stays green (covers the new module by stem).

## Non-goals

- No change to `income_chain.py` row building, liveness, IV gate, `income_swap.py`, `income_trend.py`, `income_entry.py`, shared chain rows, or any contract rule value.
- No other mode (T10), no earnings lookup (T11), no order, order hint or broker call.

## For Kenneth (design choices, not defects)

1. **Ranking** is by yield on collateral (higher first), after live-before-not-live; ties by lowest weekly RSI. The spec does not name the ranking number.
2. **Tier steers the strike**: ATM tier -> highest strike that meets every Monthly churn rule; OTM tier -> lowest strike that still meets them. A true at-the-money put (about 50% chance of profit) can never meet the 70% floor, so "ATM" here means "nearest the money that still qualifies".
3. **Breakeven buffer** "10-15% or more": 10% is a floor; 15% is not a ceiling.
4. **Contracts = 1** for the collateral (config `put_selection.contracts`, PROPOSED).
5. **Rounding**: the credit with a fill above 0 and the 50% buy-back price are rounded down to the cent (conservative).
6. **Stale-bid fixture**: the ticket's "29 minutes" would still be live under the 30-minute quote age; T9 tests 31 minutes.
7. A stock whose chain exists but has no qualifying put is **dropped** at `put_selection` (reason counts why); a stock with no chain or no IV stays listed, not ranked (T5's rule).

## Plan audit record

- **Round 1** (fresh `gate-auditor`, plan at `4e81914e6`): **0 gate findings, clean.** Checked: one chain and one price fetch per symbol (no T5/T6 number changes: no symbol was fetched twice before either), the row fields relied on, bid-only liveness against the 30-minute age, the contract-rule spread formula and open-interest comparison, the fixture numbers (4.6%, 95.40, 4.60 not 4.59, 5.005 rounded down to 5.00, delta -0.30 gives 70.00 with no float drift), the order of the failed-rule checks, tier and RSI always defined for T8's candidates, live-before-not-live, the `contracts` validation, no persisted frontend data. Noted, not gate-level: the card's "IV" in #915 is the at-the-money IV (the put's own IV must be labelled as such); a "(bid)" label would be wrong if the fill were set above 0.

## Code review record

- **`/pocock-code-review`** (`origin/main...57f7825b0`): nothing blocking on either axis. Fixed before the audit: the spread is now compared unrounded with the contract-rules limit, as `contract_validator` does (a 20.0049% spread showed as 20.00 and passed; test added); the card shows the at-the-money IV (the spec's card "IV") next to the put's own IV; the card reads `earnings_status` instead of a fixed text; a row outside the day band is counted as "no expiry in window" (the spec's words); the put card moved to its own `PutCard/` folder with its own CSS module (CODING_STANDARDS section 4); the fail rules and their texts are one ordered map; the `IncomePut` buy-back docstring now states the formula. Logged, not taken: the change spans backend + frontend (about 1,100 lines with tests and plan, over the 500-line guide); rows with no bid or no delta are counted in the drop reason, not shown as cards (plan item 7); mode labels repeat the frontend's; `evaluate_put_row` returns a dict; `_CENT` / `_dec` repeat sibling helpers; the ticket's 29-minute stale fixture is tested at 31 minutes (plan item 6).

## Code audit record

- **Round 1** (fresh `gate-auditor`, diff `origin/main...e525132fd`, whole target): **0 gate findings, clean.** Checked: every card number against #915 Gate 6 / #927 (credit from the bid or fill rounded down, never below the bid; no bid; yield; 1 - |delta| with missing / 0 / over-1 delta never 100%; price if assigned; breakeven from the memoised price; collateral; buy-back rounded down), the rule order and rounded decisions (spread unrounded, same direction as `_hard_reject_reasons`), `hard_reject_liquidity_limits` reading the cached block, row field names against `build_income_put_row`, the router memo (same rows and price for Gate 2, the swap and Gate 6; a partner uses its own chain; a raised fetch not cached), only OTM / ATM tiers reach Gate 6, live-first picking and ranking with the RSI tie-break, the card computing nothing and showing dashes for missing values, `contracts` validation, comments vs code. 106 backend tests and 19 screen tests passed on Python 3.11.9. Sabotage check (coordinator, 9 breaks, each turned 1+ tests red): credit from the mid; missing delta shown as 100%; live rows not preferred inside a stock; not-live put ranked above a live one; tier not steering the strike; spread judged on the rounded percent; yield floor exclusive; router skipping put selection; chain fetched again instead of memoised.
