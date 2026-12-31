# FUNDAMENTALS-SHORT-TERM-DEBT: short-term debt in EDGAR total debt (#1082)

**Phase id:** `FUNDAMENTALS-SHORT-TERM-DEBT` · **Scope:** the body of #1082 · **Door:** one-way (live fundamentals gate inputs, stored rows rewritten) · **Touches:** the EDGAR reader in `backend/app/data/`, its tests and fixtures, one new script, `docs/architecture.md`.

## 1. What the data says

Measured 2026-12-24 on CompanyFacts of the nightly universe (535 symbols). The truth used is the filer's own `DebtLongtermAndShorttermCombinedAmount`, checked against balance sheets where they disagree. One tag name means different things per filer:

| filer | what the tags hold |
|---|---|
| DVN, ICE | `ShortTermBorrowings` = the current maturities already in long-term debt |
| CVX | `ShortTermBorrowings` = the whole current debt line; long-term debt is noncurrent only; `DebtCurrent` also includes paper reclassified to long-term |
| LEG, BC | commercial paper already inside long-term debt |
| EMR, BMY | `DebtCurrent` = current maturities + separate paper / bank borrowings |
| ACN | noncurrent only; `DebtCurrent` is the whole current line |
| PH, DOV 2025 | one balance-sheet line holds notes and current maturities |

So no single tag can be added. The rule adds a short-term amount only when the filing's own tags show it sits outside the long-term figure.

## 2. The rule (`_total_debt_at_end`)

`L` = today's long-term figure, unchanged. No `L`: the combined tag or None, unchanged (nothing is added to either).

With `L`, at the same period end, FY 10-K rows only:

**Case A, `L` has no current maturities.** `L` equals `LongTermDebtNoncurrent` or `LongTermDebtAndCapitalLeaseObligations`, and no pair (a non-current tag, a current-maturities tag with a value above 0) sums to `L` within 0.5%. Add:
- `ShortTermBorrowings` if tagged, but never more than `DebtCurrent` when that is tagged;
- else `DebtCurrent`;
- else nothing (commercial paper alone is not added: nothing shows it is outside long-term debt).

A negative value adds nothing.

**Case B, otherwise.** `cur` = the current maturities inside `L`: the current tag of the first family (plain, then lease) whose non-current + current is at most `L`; else `L` minus the first non-current tag below `L`; else `LongTermDebtCurrent`, else `LongTermDebtAndCapitalLeaseObligationsCurrent`. With `cur` and `DebtCurrent` known, add the first `x > 0` with `|cur + x - DebtCurrent| <= min(0.5% of DebtCurrent, 10% of x)`, where `x` is, in order: borrowings + paper, paper, borrowings, bank loans (`ShortTermBankLoansAndNotesPayable`) + paper, bank loans. Else nothing. The `10% of x` bound stops a small `x` matching on tolerance alone.

**Cap in case B.** The match shows `x` is inside `DebtCurrent`, not that it is outside `L`: a filer's aggregate can already include short-term bank loans (AT&T FY2021: `L` 169,045M = non-current 151,011M + current 7,934M + bank loans 10,100M). So with `N` = the largest non-current tag (`LongTermDebtNoncurrent`, `LongTermDebtAndCapitalLeaseObligations`) at most `L`, add `min(x, N + DebtCurrent - L)`, never below 0; here 6,586M, total 175,631M. With no such `N`, add `x`.

Not used: `DebtCurrent` minus current maturities (CVX would read 28,779M against 24,541M).

`READER_VERSION` becomes `sec_edgar:v3`, so the next nightly run replaces stored rows.

## 3. Error table

Filers of the nightly universe that report the combined tag; that tag removed from the input of every rule.

**Newest year with the tag, one per filer** (n=81)

| rule | within 1% | over by >5% | under by >5% |
|---|---|---|---|
| Long-term only (today) | 42 | 2 | 21 |
| + ShortTermBorrowings | 50 | 8 | 10 |
| + CommercialPaper | 40 | 4 | 18 |
| + larger of the two | 49 | 9 | 8 |
| + STB minus current maturities | 51 | 3 | 13 |
| + DebtCurrent minus maturities (rejected) | 58 | 2 | 9 |
| This plan's rule | 62 | 2 | 7 |

**Every fiscal year since 2021** (n=360)

| rule | within 1% | over by >5% | under by >5% |
|---|---|---|---|
| Long-term only (today) | 192 | 8 | 91 |
| + ShortTermBorrowings | 220 | 38 | 50 |
| + CommercialPaper | 193 | 13 | 72 |
| + larger of the two | 223 | 39 | 40 |
| + STB minus current maturities | 229 | 15 | 58 |
| + DebtCurrent minus maturities (rejected) | 267 | 9 | 29 |
| This plan's rule | 273 | 10 | 27 |

The rule changes the latest total of 54 universe filers. Their 10-K balance sheets were fetched (with two more that only a paper-only fallback, since dropped, changed): the added amount is a debt line outside the long-term figure used, matched by value or, where the page's values did not parse, by its tag. Over all years two more filer-years read over the combined tag by more than 5% than today (DOV FY2022 and FY2023): there the tag leaves out borrowings the balance sheet shows.

Latest year, debt-to-equity: one company crosses a scoring band (0.5 / 2.0): EMR 0.40 to 0.59. DOV, PH, NDSN and LITE, listed in #1050's proposal 4, do not: their short-term debt is already inside a counted line (their balance sheets show one combined line).

## 4. Known limits (deliberate: understate, never double count)

- No proof, no addition: for example SCHW paper (1,900M, no `DebtCurrent`) and current maturities under custom tags (CNP gets its 500M of borrowings, its current maturities stay missing).
- CAT: today's `L` already lacks current maturities (tagged only by segment); borrowings are added, maturities stay missing.
- **Found, not fixed (outside this item: it is #1050's long-term rule):** PPG and OTIS tag their *total* long-term debt as `LongTermDebtAndCapitalLeaseObligations` (the non-current tag), and today's code adds current maturities again: PPG 8,006M (balance sheet about 7,308M), OTIS 8,626M (about 7,956M). Put to Kenneth on #1082.

## 5. Tickets

**T1: the rule.** Test first. The rule above and `READER_VERSION`. Fixtures trimmed from real CompanyFacts in `backend/tests/fixtures/edgar_reader/` for DVN FY2025, ICE FY2024, LEG FY2024, BC FY2025, CVX FY2024, ACN FY2024, EMR FY2025, DOV FY2023 and FY2025, BMY FY2025, PH FY2025, AT&T FY2021, with expected totals: AT&T 175,631M; DVN 8,389M; ICE 20,368M; LEG 1,864M; BC 2,121M (its combined tag is 2,102M, within 1%); CVX 24,541M; ACN 1,025M; EMR 13,116M; DOV 3,460M and 3,328M; BMY 45,111M; PH 9,285M. Update the fixture README table and the `test_total_debt_rule` rows whose expectation changes. Add synthetic rows for: both tolerance bounds, `DebtCurrent` below borrowings in case A, commercial paper alone in case A, a non-current tag equal to another pair's sum, the cap (partly and down to 0). Store test: a `sec_edgar:v2` row is refetched. Update "Total debt" and the reader version in `docs/architecture.md`.

**T2: the measurement script.** `backend/scripts/measure_short_term_debt.py`: offline and read-only (no requests, no database). It reads the CompanyFacts files in a `--cache-dir` that `measure_fundamentals_gaps.py` filled, and prints the error table (today, each naive rule, the reader) and, at the latest year, each changed company's debt-to-equity before and after and the band crossings. One test on the fixtures. Blocked by T1. Its output goes in the PR.
