# Income Scanner T11 (#929) — Earnings Flag and Docs Plan

**Part of:** #915 (Income / Wheel scanner, stage 1: scan and display only)
**Ticket:** #929 (`INCOME-SCANNER-T11`)
**Branch:** `board/income-scanner-t11-d1cf5eda`
**Door:** two-way (a label and text on a screen: no order, broker call, deletion, schema change or message)

## What the spec and ticket ask

Ticket #929: "earnings inside the put's life flagged or dropped using the existing earnings lookup (the cards stop showing 'not yet checked'); docs/architecture.md section for the Income mode (all four modes) and glossary terms; fixes any doc this change made wrong."

Spec #915 Gate 7: "a stock with earnings inside the put's life is flagged or dropped using the existing earnings lookup." User story 17: "a stock with earnings close to the expiry flagged or dropped, so that I do not sell through an earnings gap."

## Starting point (T1-T10 merged, `origin/main` 01a645e1c)

- `income_rules.yaml` already has `earnings: {action: flag}`; `income_config.validate` refuses any value other than `flag` / `drop`. Nothing reads it yet.
- `schemas/income.py`: `IncomeGate` already includes `"earnings"`; `IncomeEarningsStatus = Literal["not_checked"]`; `IncomeCandidate.earnings_status = "not_checked"`.
- Router `POST /api/income/scan` ends with Gate 6 (`income_put_selection.apply_put_selection`), which returns ranked candidates (each with a `put` carrying `expiry` "YYYY-MM-DD" and `put_rank` 1..n) followed by unranked ones (no put).
- Frontend `PutCard` prints `Earnings: not yet checked` for `not_checked`, else the raw status string. `frontend/lib/incomeScan.ts` types `earnings_status?: 'not_checked'`.
- "The existing earnings lookup": the scan's source chain, Tradier fundamentals first, then the yfinance calendar only when Tradier gave no date (`routers/scan.py` candidate loop; `auto_trader._lookup_earnings_date`). Its two sources are public in `app/data/market.py`: `tradier_next_earnings_date(symbol)` and `yfinance_next_earnings_date(symbol)`. Each returns the next date (today or later), `None` when the source answered with no future date, and raises `market.EarningsLookupError` when it failed; each reuses the same-day cache. Income **must not** call `auto_trader._fetch_earnings_date` (the standing test `test_income_never_reaches_orders.py` forbids any `auto_trader` import), so Income calls the two `market` sources directly, in the same order.
- `app/data/etfs.is_etf(symbol)`: the curated ETF set (index and sector funds, including QQQ, IWM, SMH, TQQQ, TNA, SOXL). Single-stock funds (NVDL, TSLL, ...) are deliberately **not** in it: they move on their company's print.

## Design

### 1. New module `backend/app/services/income_earnings.py` (Gate 7)

```python
def earnings_subject(cfg: dict, symbol: str) -> str
def lookup_next_earnings(symbol: str) -> tuple[date | None, bool]
def apply_earnings_gate(cfg, candidates, *, lookup_fn, today_et) -> tuple[list[IncomeCandidate], list[DroppedStock]]
```

**Whose earnings.** `earnings_subject`: if `symbol` is a value in `cfg["leveraged_mapping"]`, the subject is that entry's key (NVDL -> NVDA, AAPU -> AAPL, TQQQ -> QQQ); otherwise the symbol itself. A single-stock leveraged fund has no earnings date of its own but its price gaps on its company's report, so its put is judged on the company's date. If two keys map to the same value the first one in file order wins (not the case in the shipped file).

**ETFs have no earnings.** If `is_etf(subject)` is true, the status is `not_applicable` and no lookup is made (QQQ, IWM, SMH; TQQQ -> QQQ; TNA -> IWM; SOXL -> SMH). Anything not in the ETF set is treated as a stock (the safe direction, as `etfs.py` documents).

**Lookup** (`lookup_next_earnings`): call `market.tradier_next_earnings_date(subject)`; a date -> return `(date, False)`. `None` or an exception -> call `market.yfinance_next_earnings_date(subject)`; a date -> `(date, False)`. No date from either: `(None, True)` if either raised, else `(None, False)`. Any exception counts as failed (caught, logged at WARNING). Both functions are looked up on `market` at call time (test patches land). Dates that are `datetime` are reduced to `.date()`.

**Statuses** (`IncomeEarningsStatus`), for a candidate that has a `put` (Gate 6 ranked it):

| Status | When | Card text (`earnings_text`, built by the backend) |
|---|---|---|
| `not_applicable` | subject is an ETF | `none (ETF)` |
| `inside` | `today_et <= earnings_date <= put expiry` (both ends inclusive) | `NVDA reports 2027-01-15, inside the put's life (expires 2027-01-22)` |
| `clear` | `earnings_date > put expiry` | `next report 2027-02-25 (NVDA), after the 2027-01-22 expiry` |
| `unknown` | lookup failed | `unknown: lookup failed for NVDA` |
| `unknown` | both sources answered with no future date | `unknown: no date on file for NVDA` |
| `unknown` | the put has no parseable `expiry` | `unknown: no expiry to compare` |

The `(NVDA)` / `for NVDA` part always names the subject, so a leveraged fund's card says whose report it is. An earnings date earlier than `today_et` (possible only when the source's server-local "today" differs from the ET date) is treated as `unknown: no date on file for X` — never `clear`.

**Unknown is never clear and never dropped**: it is shown on the card as a flag; the stock keeps its rank. Only `inside` is acted on.

**Action** (`cfg["earnings"]["action"]`):
- `flag` (shipped default): the candidate stays, rank unchanged; the card shows the `inside` text with a caution style.
- `drop`: an `inside` candidate is removed from the candidates and listed in `dropped` with `gate="earnings"` and reason `Earnings inside the put's life: NVDA reports 2027-01-15, the 2027-01-22 put expires after it` (plus `; mapped from NVDA` when the candidate was swapped, as Gate 6's reasons do). The remaining ranked candidates are renumbered `put_rank` 1..n in their existing order (so ranks stay contiguous).

Candidates without a put (unranked) are not looked up and keep `earnings_status="not_checked"` and `earnings_text=None`: there is no put life to compare and no card is shown.

**One lookup per subject per scan.** `apply_earnings_gate` caches `lookup_fn` answers by subject within the call (NVDA and NVDL in one scan cost one lookup).

### 2. Router (`routers/income.py`)

After Gate 6, inside the `safety.verdict == "safe"` branch:

```python
candidates, earnings_dropped = income_earnings.apply_earnings_gate(
    cfg, candidates, lookup_fn=income_earnings.lookup_next_earnings, today_et=now.date())
dropped = dropped + ... + earnings_dropped
```

`lookup_fn` is resolved on the module at call time (`income_earnings.lookup_next_earnings`, not imported by name) so tests can patch it. Module docstring gains "T11 adds Gate 7 (earnings)".

### 3. Schema (`schemas/income.py`)

- `IncomeEarningsStatus = Literal["not_checked", "not_applicable", "inside", "clear", "unknown"]` (comment updated: Gate 7, T11).
- `IncomeCandidate` gains `earnings_date: str | None = None` (ISO date, `None` unless a date was found), `earnings_symbol: str | None = None` (the subject, `None` for `not_checked`), `earnings_text: str | None = None`. Additive; no persisted data.

### 4. Frontend

- `frontend/lib/incomeScan.ts`: `earnings_status?: 'not_checked' | 'not_applicable' | 'inside' | 'clear' | 'unknown'`, plus the three optional fields; the "arrive in T11" comment removed.
- `step-1-income/page.tsx`: passes `earningsText={c.earnings_text ?? null}` alongside `earningsStatus`.
- `PutCard`: the line reads `Earnings: <earnings_text>`; `not yet checked` only when the status is `not_checked` or missing (unchanged for old payloads). When the status is `inside` a caution pill `earnings before expiry` renders (same style as `not live`); `unknown` text renders with caution tone. No date logic in the browser.
- Header comment updated ("T11 fills it" -> what it shows).

### 5. Docs

- `docs/architecture.md` "Income path": the section already covers all four modes (T10); add one sentence for Gate 7 (`services/income_earnings.py`: subject rule, the Tradier-then-yfinance lookup through `market`, the statuses, flag vs drop, unknown never dropped) and name the module in the router chain; fix the Gates list so it reads 1-7.
- `GLOSSARY.md`: new `## Income (option selling)` section with: Income mode, cash-secured put, the wheel, credit, yield on collateral (and per week), chance of profit (approximation), price if assigned, breakeven distance, collateral, buy-back price, leveraged partner (swap), paused / waiting lists, earnings inside the put's life, Unvalidated. One or two sentences each, matching the code's definitions.
- `income_rules.yaml` `earnings` comment: what `flag` and `drop` do, that unknown is shown and never dropped, that a leveraged single-stock fund uses its company's date and an ETF has none.
- Stale comments fixed: `schemas/income.py` IncomeEarningsStatus comment; `incomeScan.ts` line 111; `PutCard` header.
- `PROJECT_STATE.json`: phase entry `INCOME-SCANNER-T11` (presence probe `def apply_earnings_gate` in `backend/app/services/income_earnings.py`), `active_phase` set to it.

## Tickets

#929 is itself a build ticket of #915 (size S: one new backend module, router line, schema fields, a card line, docs). No sub-tickets: the T5-T10 precedent ran each `#915` ticket as one phase. One fresh implementer builds it test-first.

## Test plan (red before green)

Unit (`backend/tests/test_income_earnings.py`, new; `IncomeCandidate` objects with a real `IncomePut`, `today_et = 2026-12-21`, put expiry `2027-01-22`):

1. **Subject**: `earnings_subject` gives NVDA for NVDL, QQQ for TQQQ, TSLA for TSLA, and the symbol itself for one not in the mapping.
2. **Inside, inclusive**: earnings 2027-01-15 -> `inside`, text as in the table; earnings exactly 2027-01-22 (expiry day) -> `inside`; earnings exactly 2026-12-21 (today) -> `inside`.
3. **Clear**: earnings 2027-01-23 -> `clear`, `earnings_date == "2027-01-23"`.
4. **Unknown**: lookup returns `(None, True)` -> `unknown: lookup failed for NVDA`; `(None, False)` -> `unknown: no date on file for NVDA`; a date before today -> `unknown: no date on file ...`; a put with `expiry=None` -> `unknown: no expiry to compare`. Under `action: drop` none of these is dropped.
5. **ETF**: QQQ and TQQQ -> `not_applicable`, `lookup_fn` never called (a stub that raises proves it).
6. **Leveraged single-stock**: NVDL candidate (`mapped_from="NVDA"`) with NVDA earnings inside -> `inside`, `earnings_symbol == "NVDA"`, text names NVDA; `lookup_fn` called with `"NVDA"`, not `"NVDL"`.
7. **Flag keeps rank**: three ranked candidates, the middle one `inside`, `action: flag` -> order and ranks 1, 2, 3 unchanged, nothing dropped.
8. **Drop renumbers**: same three under `action: drop` -> the middle one is in `dropped` with `gate == "earnings"` and the reason text (with `; mapped from NVDA` for a swapped one); the other two keep their order with ranks 1, 2.
9. **No put, no lookup**: an unranked candidate keeps `not_checked`, `earnings_text is None`, and `lookup_fn` is not called for it.
10. **One lookup per subject**: NVDA and NVDL both ranked -> `lookup_fn` called once with `"NVDA"`.
11. **Source order** (`lookup_next_earnings`, patching `market.tradier_next_earnings_date` / `market.yfinance_next_earnings_date`): Tradier date -> returned, yfinance not called; Tradier `None` -> yfinance date returned; Tradier raises, yfinance `None` -> `(None, True)`; both `None` -> `(None, False)`; Tradier raises, yfinance date -> `(date, False)`; a `datetime` answer reduces to its date.

Endpoint (`test_income_scan_endpoint.py`):

12. An autouse fixture in this file stubs `income_earnings.lookup_next_earnings` with a far-future date (no network in any existing test). The existing T9 test's `assert all(c["earnings_status"] == "not_checked" ...)` becomes: ranked TSLA is `clear`, ranked NVDL is `clear` with `earnings_symbol == "NVDA"`, unranked ones stay `not_checked`.
13. End to end with `action: drop` (config patched): TSLA earnings inside its put's life -> TSLA in `dropped` with `gate == "earnings"`, NVDL now `put_rank == 1`.
14. Market unsafe: no lookup is made (stub raises if called).

Standing: `test_income_never_reaches_orders.py` stays green with the new module (it imports only `app.data.market`, `app.data.etfs`, `app.schemas.income`). `test_income_put_selection.py:200` (Gate 6 alone leaves `not_checked`) stays as is.

Frontend (`PutCard` / `page.test.tsx`):

15. `earnings_text` renders as `Earnings: <text>`; `inside` shows the `earnings before expiry` pill; `clear` shows no pill; a payload with `not_checked` or no status still shows `not yet checked`.

## Non-goals

- No change to Gates 1-6, their numbers or order, the shared chain rows, any contract rule value, the options or stocks earnings logic, or `etfs.py`.
- No ranking change under `flag` (an inside put keeps its place; see For Kenneth 2).
- No order, order hint or broker call; no background job (#971); no phone support (#972).

## For Kenneth (design choices, not defects)

1. A leveraged single-stock fund (NVDL, TSLL, ...) is judged on its company's earnings date (NVDA, TSLA, ...); an index fund (QQQ, TQQQ, SOXL, ...) has none.
2. Under `flag` an inside put keeps its rank and gets a caution pill; it is not moved down. Switch `earnings.action` to `drop` to hide such puts.
3. "Inside the put's life" includes a report on the expiry day itself and today.
4. Unknown (lookup failed, or no date on file) is flagged on the card, never treated as clear and never dropped.

## Review (one /pocock-code-review of origin/main...5017e1ce1)

Standards: no hard violations. Spec: everything in sections 1-5 and tests 1-15 present. Fixed once: `docs/architecture.md` credited Gate 7 to T10 (now "T10 #928 for Gates 2-6; Gate 7 by T11 #929"); the Income empty state and page header still said the gates "arrive in later tickets" (now "No candidates: the scan returned no stocks."); `incomeScan.ts` gains a named `IncomeEarningsStatus` type like its other Literals. Logged, not fixed (below the gate): `lookup_next_earnings` calls the two `market` sources without the per-source deadline and retry `auto_trader._lookup_earnings_date` uses (Income may not import `auto_trader`), so a slow source slows the scan but cannot change a status to clear (slowness: #971); three unit tests also assert the call list; `earnings_date` / `earnings_symbol` have no frontend reader yet; `apply_earnings_gate` could split judging from dropping.

## Audit record

- **Plan round 1** (fresh independent gate-auditor on Opus 5.5, plan at 962dc072c): **0 gate findings, clean.** Below-gate notes (not fixed, per `audit_rule`): the sources filter on the server's local date while Gate 7 compares on the ET date, so near midnight a report dated today can show `unknown` (never `clear`); a mapping value written in another case would fall back to the fund's own symbol (`unknown`, never `clear`).
- **Code round 1** (round 2 overall; fresh independent gate-auditor on Opus 5.5, diff origin/main...8d3c97f6b, whole target): **0 gate findings, clean.** Sabotage 9/9 red: inside check exclusive of expiry day, failed/empty lookup as clear, leveraged subject rule skipped, no renumbering, date-before-today guard removed, Tradier only, exception not marked failed, card shows status instead of text, no inside pill. Below-gate note: the subject rule does not case-fold mapping values (shipped file is all uppercase; a mismatch gives `unknown`, never `clear`).
