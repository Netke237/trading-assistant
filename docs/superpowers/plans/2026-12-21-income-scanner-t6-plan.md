# Income Scanner T6 (#924) — Leveraged-Partner Swap Plan

**Part of:** #915 (Income / Wheel scanner, stage 1: scan and display only)
**Ticket:** #924 (`INCOME-SCANNER-T6`)
**Branch:** `board/income-scanner-t6-06cced58`
**Door:** two-way (no orders, broker execution, deletions, schema changes, or messages)

## What the spec asks (Gate 2, #915)

- A stock whose absolute ATM IV is under `universe.min_iv_pct` (50) **and** has a mapped partner in `leveraged_mapping` is replaced by the partner. Without a partner it drops (gate `universe`).
- The partner's **own** chain supplies the IV at the same mode expiry band. The partner must itself pass IV >= 50%, or get the no-IV handling ("no IV", not ranked, never treated as under 50%).
- The card shows only the partner's numbers; the original is shown only as `mapped from X` text.
- A stock with no IV (missing, 0, no bid, crossed, no spot) is **never** swapped.
- Fixtures: absolute IV 45% with IV rank 80 is swapped; IV 60% with rank 20 passes.
- Out of scope: trend on the partner's candles (T7 #925), day drop / RSI on the partner's candles (T8 #926), put ranking (T9), non-monthly modes (T10). After this ticket, `candidate.symbol` is already the post-swap symbol, so T7/T8 read the partner's candles by construction.

## Starting point (T5, merged in PR #1024)

- `income_chain.enrich_candidates_with_iv(cfg, candidates, *, mode, chain_fn, spot_fn, today_et)` sets `iv_status` to `pass | below_min | no_iv | no_chain | no_expiry_in_window` per candidate and never drops. `below_min` candidates stay in `candidates` today.
- The router runs the IV enrichment for `monthly_churn` only; other modes stay `not_checked` (T10). No `not_checked` candidate is ever `below_min`, so the swap is naturally a no-op in other modes.
- `leveraged_mapping` (config): NVDA→NVDL, TSLA→TSLL, AAPL→AAPU, MSFT→MSFU, AMZN→AMZU, GOOGL→GGLL, META→FBL, AVGO→AVL, QQQ→TQQQ, IWM→TNA, SMH→SOXL. TQQQ, TNA and SOXL are also in `beginner_etfs`, so they can already be candidates in the same scan.
- The frontend already renders `mapped from ${c.mapped_from}` on a candidate row and keys rows by `symbol` (so a symbol must never appear twice in `candidates`).

## Design

### 1. New module `backend/app/services/income_swap.py`

Stem contains `income`, so `test_income_never_reaches_orders.py` covers it automatically. Imports only `app.schemas.income`, `app.services.income_chain`.

```
apply_leveraged_swap(cfg, candidates, *, mode, beginner_only=False,
                     chain_fn=None, spot_fn=None, today_et=None)
    -> tuple[list[IncomeCandidate], list[DroppedStock]]
```

Input: candidates already IV-enriched by T5. Output: the post-swap candidate list (same order, partner in the original's position) and the new drops (gate `universe`).

Rules, in this order, for each candidate `O` with `iv_status == "below_min"` (all other candidates pass through unchanged):

1. `P = normalize(leveraged_mapping.get(O.symbol))` (strip + upper; mapping keys normalized the same way). No partner (missing, empty, or `P == O.symbol`) → drop `O`: `IV <O.atm_iv_display> below <min>% minimum; no leveraged partner`.
2. `beginner_only` and `P` not in normalized `beginner_etfs` → drop `O`: `IV <disp> below <min>% minimum; leveraged partner P is not in the beginner ETF-only list`.
3. `P` is already a symbol in the input `candidates` (an original that qualified on its own, IV already evaluated):
   - that row `R` is `below_min` → drop `O`: `IV <disp> below <min>% minimum; leveraged partner P is also below <min>% minimum`. (`R` is handled by these same rules as its own original; no second fetch.)
   - otherwise → `O` merges into `R`: `R.mapped_from = O.symbol` (first original in input order wins), `O` is not listed anywhere, `R` keeps its own numbers. No second chain fetch for `P`. A later original mapping to the same `P` when `R.mapped_from` is already set → drop it: `IV <disp> below <min>% minimum; leveraged partner P is already listed (mapped from <first>)`.
4. Otherwise `P` is fetched once (several originals mapping to the same new `P`: first in input order swaps, later ones drop with the "already listed" reason above). Fetch = `income_chain.enrich_candidates_with_iv(cfg, [fresh P], mode=mode, chain_fn=chain_fn, spot_fn=spot_fn, today_et=today_et)` on a fresh `IncomeCandidate(symbol=P, mapped_from=None, qualification="leveraged_etf")` with every other field at its default (market cap, fundamentals and flags never copied from `O`). Partner outcome:
   - `pass`, `no_iv`, `no_chain`, `no_expiry_in_window` → the enriched partner replaces `O` at `O`'s position with `mapped_from = O.symbol`. (no-IV handling: shown "no IV", not ranked; never treated as under 50%.)
   - `below_min` → drop `O`: `IV <disp> below <min>% minimum; leveraged partner P IV <P disp> also below <min>% minimum`. `P` is not listed and is **not** swapped again (one swap only, no chains).
   - The T5 enricher already turns a per-symbol exception into `no_chain`, so one partner's failure never breaks the scan.

`<disp>` is T5's boundary-safe `atm_iv_display` (never re-rounded); `<min>` is `income_chain._fmt_pct(Decimal(str(cfg["universe"]["min_iv_pct"])))` (never hardcoded 50).

Output invariant: no symbol appears twice in the returned candidates; no returned candidate has `iv_status == "below_min"`.

### 2. Router `backend/app/routers/income.py`

Inside the `safe` + `monthly_churn` branch, right after `enrich_candidates_with_iv`:

```python
candidates, swap_dropped = income_swap.apply_leveraged_swap(
    cfg, candidates, mode=body.mode, beginner_only=body.beginner_only)
dropped = dropped + swap_dropped
```

Other modes unchanged (no swap call needed; nothing is `below_min`).

### 3. Frontend

No code change: `mapped from X` is already rendered. One test in `frontend/app/(frame)/screener/step-1-income/__tests__/page.test.tsx` pins that a swapped row shows the partner's numbers and `mapped from NVDA` (the existing rendering was never tested with a non-null `mapped_from`).

### 4. Docs

`docs/architecture.md`: add one line to the Income section (if present) naming `income_swap.py` and the swap rule. Code wins over docs.

## Test plan (red before green)

New `backend/tests/test_income_swap.py` (unit, stub `chain_fn`/`spot_fn` building rows with T5's real `build_income_put_row`, raw rows carry a top-level `iv_rank` to prove rank is ignored):

1. **Known answer, swap:** NVDA mid IV 0.45 with `iv_rank` 80 → result has `NVDL` (`mapped_from="NVDA"`, `qualification="leveraged_etf"`, `atm_iv_display="62.00%"`, `market_cap_billion is None`, `fundamentals_score is None`, `fundamentals_flags == []`); `NVDA` appears neither in candidates nor in dropped; the partner fetch used the same DTE band (25, 35).
2. **Known answer, pass:** TSLA mid IV 0.60 with `iv_rank` 20 → stays `TSLA`, `mapped_from is None`; `TSLL` is never fetched.
3. **No partner:** a `below_min` symbol absent from the mapping → dropped, gate `universe`, reason contains `below 50% minimum; no leveraged partner`.
4. **Partner below minimum:** NVDA 45%, NVDL 40% → NVDA dropped with both IVs in the reason; NVDL not listed.
5. **Partner no IV:** NVDL mid IV 0 → NVDL listed, `iv_status="no_iv"`, `mapped_from="NVDA"`.
6. **Original no IV is never swapped:** NVDA mid IV 0, and NVDA missing greeks → NVDA stays `no_iv`; NVDL never fetched.
7. **Partner already in scan, passes:** QQQ 45%, TQQQ 62% (both originals) → one `TQQQ` row, `mapped_from="QQQ"`, QQQ not listed, TQQQ not fetched a second time.
8. **Partner already in scan, below min:** QQQ 45%, TQQQ 40% → QQQ dropped ("also below"), TQQQ dropped ("no leveraged partner").
9. **beginner_only, partner outside beginner list:** cfg with `beginner_etfs` lacking the partner → dropped with the beginner reason, partner not fetched.
10. **Partner fetch raises** → partner listed `no_chain`, `mapped_from` set; other candidates unaffected.
11. **No chained swap:** cfg maps NVDL→XYZ too; NVDA 45%, NVDL 40% → NVDA dropped; XYZ never fetched.
12. **Two originals, one new partner:** cfg maps NVDA and AAPL both to NVDL; both below min → one NVDL row `mapped_from="NVDA"`, AAPL dropped "already listed (mapped from NVDA)", NVDL fetched once.
13. **Custom min threshold:** `min_iv_pct=45` cfg → drop reason says `45%`.

Extend `backend/tests/test_income_scan_endpoint.py`: one end-to-end safe `monthly_churn` scan (NVDA 45%/rank 80 → NVDL mapped from NVDA; TSLA 60%/rank 20 passes; a below-min no-partner stock in `dropped` with gate `universe`; no symbol twice).

Frontend test: a candidate `{symbol: 'NVDL', mapped_from: 'NVDA', ...}` renders `mapped from NVDA` and the partner's IV.

Standing: `test_income_never_reaches_orders.py` stays green (covers the new module by stem).

## Non-goals

- No change to `income_chain.py`, `income_universe.py`, `income_rules.yaml`, `market.py`, `contract_rules.yaml`, shared chain rows.
- No trend / day-drop / RSI / put ranking (T7–T9), no other modes (T10).
- No verification that the partner tickers are live listings (spec: confirm before relying on a pair; a missing listing shows `no chain`).

## Plan audit record

- **Round 1** (fresh `gate-auditor`, plan at `5f8114fa5`): **0 gate findings, clean.** Noted below the gate (config-only, not in the shipped mapping): if two originals map to the same new partner and that partner is below the minimum, the second original's reason says "already listed" rather than "also below". Logged, not fixed.
- **Code review note** (`/pocock-code-review`, commit `8c59b4388`): the code records a fetched partner only after it passes, so when two originals map to the same new partner and that partner is below the minimum, the second original fetches it again and drops with the correct "also below" reason (one redundant fetch, custom config only). The "already listed" reason applies only when the partner was listed.

## Code audit record

- **Round 1** (fresh `gate-auditor`, diff `origin/main...ee98e5df1`, whole target): **0 gate findings, clean.** Sabotage check (coordinator, auditor confirmed the catching tests exist): router not calling the swap; no-IV stocks made swap-eligible; original's fields copied onto the partner; below-minimum partner kept. Each turned 2 tests red.
