# FUNDAMENTALS-READER-COVERAGE plan (#1050)

Board item: #1050 · Phase id: `FUNDAMENTALS-READER-COVERAGE` · Branch: `claude/bold-fermat-9d8ybk` (earlier: `board/fundamentals-reader-coverage-c0bbe7e7`, `-3dc8ef08`)
Door: **one-way** (it changes the inputs of the live fundamentals gate, rewrites the stored fundamentals cache, and adds one nullable database column). Kenneth merges.
Decisions: the item's scope, plus Kenneth's untagged comment "agree with all proposal" (2026-12-22 19:20) accepting the four proposals on #1050: (1) the forced refetch with current code (already done 19:25), (2) a "not applicable" flag by SEC industry code, step 1 only, (3) a predecessor-CIK override for XOM and SYY, (4) total debt includes short-term borrowings and commercial paper, leases stay out.
**Proposal 4 withdrawn from this phase** by Kenneth's untagged comment on #1050 (2026-12-23 08:20), after plan round 4 found short-term double counts (R4-1, R4-2) and the only rule that fixed them overstates Chevron: short-term debt becomes its own board item (`FUNDAMENTALS-SHORT-TERM-DEBT`); total debt in this phase stays long-term only, with the new long-term fallbacks; the `DebtCurrent` rule is not used. The same comment answers question 3: once a plan round is clean, tickets may be cut and built.
Diagnosis: the first comment on #1050 (measured 2026-12-22 on Kenneth's database and on fresh SEC CompanyFacts for the 518-symbol nightly universe).

## Problem Statement

The fundamentals score on Options, Stocks, Analysis and Income cards is built from the SEC numbers the EDGAR reader stores. The reader misses numbers companies do report, and sometimes reads the wrong year:

- **Wrong fiscal year.** For 19 S&P 500 companies the reader anchors on a fiscal year that is years old, because the company moved its revenue to a tag the reader does not know (NEE reads 2012, MS 2014, WFC 2019).
- **Revenue too low.** For 27 companies the reader prefers the narrower "contract revenue" tag over total `Revenues`, so lease, insurance, interest and derivative revenue is dropped (URI revenue 4.4 times too low, which gives a gross margin of 166%).
- **Missing numbers that are reported.** Revenue for 8 companies, gross profit for 133 (they report cost of revenue instead of a gross profit line), operating income for 21, equity for 33 (only reported including minority interest), debt for 87 (reported under lease-inclusive or combined tags). `BRK.B` and `BF.B` never find their SEC company number.
- **Real gaps look like data gaps.** Banks, insurers and REITs have no gross margin or current ratio by design; nothing tells the scorer that this is "not applicable" rather than "missing".
- **Two companies have nothing.** XOM and SYY moved to new holding companies whose SEC record has no annual report yet.
- **Old rows stay.** A stored row is only refetched after 90 days, so rows written by the old reader would survive this fix for months.

## Solution

1. The reader anchors on the newest fiscal year across all revenue tags and net income, prefers total `Revenues`, and knows three more revenue tags.
2. Gross profit, operating income, equity and debt fall back to the other tags companies use, always at the same period end as the anchor (the T4b rule: never mix years).
3. Total debt stays long-term debt only (today's definition); short-term borrowings and commercial paper are never read (own board item `FUNDAMENTALS-SHORT-TERM-DEBT`). Leases stay out.
4. The reader looks up each company's SEC industry code (SIC), stores it, and marks gross margin and current ratio "not applicable" for banks, insurers, brokers and real estate, and gross margin "not applicable" for utilities. Nothing reads the flag yet (the scorer change is a follow-up after #1019).
5. `BRK.B` / `BF.B` map to the SEC ticker file's `BRK-B` / `BF-B`. XOM and SYY fall back to their predecessor company's SEC record while the new one has no annual report.
6. Every row the new reader writes carries a reader version (`sec_edgar:v2`) in the existing `source` column, and a lookup treats rows without the current version as stale, so the next nightly run replaces every row the old reader wrote.
7. A read-only measurement script prints the gaps per metric and per industry class, before and after.

## User Stories

1. As Kenneth, I want a company's fundamentals to be read from its newest annual report, so that NEE or MS is not judged on 2012 or 2014 numbers.
2. As Kenneth, I want total revenue used when a company reports it, so that URI or MET does not show a gross margin above 100%.
3. As Kenneth, I want revenue found for companies that use the "including assessed tax" or "goods net" tags (CRWD, KHC, ODFL, SJM, VLO, ARE), so that their growth and margins are scored.
4. As Kenneth, I want bank revenue net of interest expense read for GS and RKT, so that their revenue is not missing.
5. As Kenneth, I want gross profit computed as revenue minus cost of revenue when a company reports no gross profit line (ZTS, ABBV, AMZN...), so that its gross margin is not missing.
6. As Kenneth, I want operating income computed as revenue minus total costs and expenses when no operating income line exists (ADP, BMY, CVX...), so that its operating margin is not missing.
7. As Kenneth, I want operating income never computed from "operating expenses" alone, so that a company whose operating expenses exclude cost of sales does not get an inflated margin.
8. As Kenneth, I want equity read from the "including noncontrolling interest" tag when that is the only equity line (ADM, CAT, AVGO...), so that debt-to-equity is not missing.
9. As Kenneth, I want debt read from the lease-inclusive and combined debt tags when the plain long-term debt tags are absent (ACN, APD, CMCSA...), so that debt-to-equity is not missing.
10. As Kenneth, I want total debt to stay long-term debt only in this phase, with short-term borrowings and commercial paper never read, so that no short-term double count (DVN, ICE, LEG, CVX shapes) reaches the screen before short-term debt is designed in its own item.
11. As Kenneth, I want a company that reports only short-term borrowings and no long-term debt line to show debt as missing (or its combined-debt tag), so that a short-term line is never passed off as total debt.
12. As Kenneth, I want operating leases kept out of debt, so that retailers and airlines do not look heavily indebted overnight.
13. As Kenneth, I want every derived number built only from facts at the same period end, so that no number mixes two fiscal years.
14. As Kenneth, I want a bank such as JPM to still show no gross profit, operating income or current assets, so that the reader never invents a figure a bank does not report.
15. As Kenneth, I want gross margin and current ratio marked "not applicable" for banks, insurers, brokers and real estate, and gross margin for utilities, so that a later scorer change can tell "not reported by design" from "missing".
16. As Kenneth, I want the industry code stored with the fundamentals row, so that the flag is available on a cache hit without another SEC call.
17. As Kenneth, I want a failed industry-code lookup to leave the flags empty instead of failing the snapshot, so that one SEC hiccup does not cost me the fundamentals.
18. As Kenneth, I want BRK.B and BF.B to find their SEC record, so that they have fundamentals at all.
19. As Kenneth, I want XOM and SYY read from their predecessor's SEC record until the new holding company files its first annual report, so that two large companies are not blank, and the fallback to switch itself off after that first report.
20. As Kenneth, I want every row the old reader wrote replaced by the next nightly run, so that I do not wait up to 90 days for the fix to reach the screen.
21. As Kenneth, I want a stored row that is older than the new reader's version but whose company the new reader cannot read to stay readable, so that a fix never turns a number into a blank because of a fetch failure.
22. As Kenneth, I want the valuation quarterly series and the Income screen to keep working, and any number they change explained in the PR, so that nothing moves without a reason.
23. As Kenneth, I want a measurement I can rerun that shows the gaps by metric and by industry class before and after, so that I can see what the fix bought.
24. As Kenneth, I want the measurement to write nothing to my database, so that I can run it any time.

## Implementation Decisions

**Snapshot reader (EDGAR module).**

- *Anchor.* The fiscal period end is the newest valid FY end among every revenue concept and `NetIncomeLoss` (each concept's newest end after the existing annual-row filter). If neither has a valid FY row, the existing fallback order (equity, then current assets) stays. Revenue is then read at that exact end; if no revenue tag has a row there, revenue is missing (the snapshot is still built, as today for other fields).
- *Revenue tags, in priority order at the anchor end:* `Revenues`, `RevenueFromContractWithCustomerExcludingAssessedTax`, `RevenueFromContractWithCustomerIncludingAssessedTax`, `SalesRevenueNet`, `SalesRevenueGoodsNet`, `RevenuesNetOfInterestExpense`. `Revenues` first is the priority fix. This order lives in the shared concept map, so the valuation quarterly series and the Income universe read the same order (see "Shared map" below).
- *Gross profit:* `GrossProfit` at the anchor end; otherwise revenue at the anchor end minus the first of `CostOfRevenue`, `CostOfGoodsAndServicesSold`, `CostOfGoodsSold`, `CostOfServices`, `CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization` that has a row at the same end. No revenue at the anchor end, or no cost tag there: gross profit is missing. The cost tags are a separate list, **not** in the shared concept map, so the quarterly series never mistakes a cost line for gross profit.
- *Operating income:* `OperatingIncomeLoss` at the anchor end; otherwise revenue minus `CostsAndExpenses` at the same end. `OperatingExpenses` is never used. `CostsAndExpenses` is a separate list, not in the shared map.
- *Equity:* `StockholdersEquity`, else `StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest`, at the anchor end (both in the concept map, in that order).
- *Total debt at the anchor end.* All tags are read at the exact anchor end only.
  - **Long-term part.** A family is a (non-current part, current part, aggregate) triple: plain = (`LongTermDebtNoncurrent`, `LongTermDebtCurrent`, `LongTermDebt`); lease-inclusive = (`LongTermDebtAndCapitalLeaseObligations`, `LongTermDebtAndCapitalLeaseObligationsCurrent`, `LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities`). The lease-inclusive tags include finance (capital) leases, not operating leases; that is accepted as the company's own debt line. Many filers mix the two families (round 2 measured 41 in the CY2024Q4 frames, e.g. XOM, CVX, VZ, CMI: only `LongTermDebtCurrent` in the plain family, the rest in the lease-inclusive family), so each family is computed on its own and the larger is taken (round 3: choosing one family by tag type dropped debt either way, e.g. TMO, UPS, GE with a plain aggregate beside a lease non-current part, and MAR, DPZ with the opposite shape):
    1. *Qualify:* a family qualifies when it has a non-current part or an aggregate at the end. A current part alone never qualifies. If neither family qualifies, **no long-term part is found** (see the last bullet below).
    2. *Each qualifying family's long-term part* is computed with rule a or b below, on its own tags (rule b may borrow the other family's current part, never both current parts). **Long-term part = the larger of the qualifying families' values.** Each value is a complete figure for its own family, so taking the larger can only switch to the family that reports more debt at the same end; it never adds one family's figure to the other's.
    a. *Family has an aggregate:* long-term part = the larger of the aggregate and the sum of that family's own parts that exist. No current part is ever taken from the other family in this case (the aggregate already includes current maturities; borrowing would double count, e.g. CVX: lease aggregate 39,781M, plain current 2,345M).
    b. *Family has no aggregate* (it qualified by its non-current part): long-term part = its non-current part + its own current part if present, else the other family's current part if present, else + 0. Current parts of both families are never added together (VZ and XOM report near-identical values in both).
    Worked results on real FY rows (round 2's SEC download): XOM FY2025 34,241 + 6,234 = 40,475M; CVX FY2025 39,781M (aggregate); VZ FY2025 157,709M (aggregate = 139,532 + 18,177); CMI FY2025 6,792 + 94 (plain current, borrowed: lease family has none) = 6,886M; APD FY2026 17,702M (aggregate, no non-current part in either family); YUM FY2025 max(11,976, 11,872 + 39) = 11,976M; AVGO FY2024 66,295 + 1,271 = 67,566M. Larger-of cases: TMO FY2025 plain aggregate 39,172M against lease non-current 35,852M → 39,172M; UPS FY2025 23,585M against 23,519M → 23,585M; Vivid Seats FY2025 383.4M against 32.9M → 383.4M. Against today's code (plain family only): one intended change is that a plain current part alone (no non-current part, no aggregate in either family), which today becomes total debt, is now no long-term part (combined tag, else missing). Otherwise the result is never lower than today's value when today's value exists, because the plain family is always one of the candidates and its rule a/b value is at least today's (a family with both parts and a larger aggregate now takes the aggregate; today: the sum); it is higher only when the lease-inclusive family reports more debt at the same end, or when a plain non-current part had no current part and borrows the lease family's.
  - **No short-term part.** `ShortTermBorrowings`, `CommercialPaper` and `DebtCurrent` are never read; total debt = the long-term part when one is found (Kenneth, 2026-12-23: short-term debt is its own board item `FUNDAMENTALS-SHORT-TERM-DEBT`, because every short-term rule tried in plan round 4 double counted for some filers: DVN, ICE, BMY, APTV, YUM tag current maturities also as `ShortTermBorrowings`; LEG, BC count commercial paper inside long-term debt; adding `DebtCurrent` minus counted maturities overstates CVX).
  - **No long-term part found (no non-current part and no aggregate in either family at the end, whether or not a current part exists):** total debt = `DebtLongtermAndShorttermCombinedAmount` at the end if present (the filer's own total; it includes short-term borrowings, which is accepted for this fallback only: it is used only when no long-term tag exists at all, and the item scope lists it as a fallback); otherwise total debt is **missing**, even when `ShortTermBorrowings` or `CommercialPaper` exists (a short-term line alone is never total debt: the long-term debt may sit under a tag the reader does not read).
  - Operating lease tags are never read.
- *Ticker lookup:* exact match first; if none, the symbol with `.` replaced by `-` (`BRK.B` → `BRK-B`).
- *Predecessor CIK override:* a small map in a new YAML file under `backend/config/` (symbol → predecessor CIK, plus a one-line reason). Starting entries XOM → Exxon Mobil Corp and SYY → Sysco Corp; the implementer verifies both CIKs against the SEC record (company name and a 10-K FY revenue row) before committing them and records what was checked. Used only when the mapped CIK yields no snapshot (no valid FY anchor); then the predecessor's facts are read and the snapshot carries the predecessor CIK. It switches itself off once the new CIK has a 10-K. A missing or unreadable file means no overrides (logged once), never a failure.
- *Industry code:* `fetch_company_submissions(cik)` reads the SEC submissions record (same headers, timeout and error handling as the CompanyFacts fetch) and takes its `sic` field as an integer. A failed or malformed fetch gives `sic = None`; the snapshot is still built. The snapshot gains `sic: Optional[int]`.
- *Not-applicable rule* (one pure function, keyed by SIC, used on build and on cache read): SIC 6000-6499 (banks, brokers, insurers) and 6500-6599 or 6798 (real estate, REITs) → `{"gross_margin", "current_ratio"}`; SIC 4900-4949 or 4991 (utilities) → `{"gross_margin"}`; anything else or `None` → empty. Exposed on the snapshot as `not_applicable` (a frozenset of metric names). The values themselves are **not** cleared (a utility keeps its computed gross margin); the scorer, the gate, the API and the screens do not read the flag in this phase.

**Shared map.** The concept map is read by the annual snapshot, `parse_quarterly_concept` (valuation quarterly EPS, revenue, gross profit, operating income) and, through `get_snapshot`, the Income universe. Changing the revenue order and adding revenue tags changes the quarterly revenue series for companies that report both tags (the quarterly parser keeps the first tag in map order per period). This is intended (the same total revenue everywhere). Gross profit and operating income fallbacks are annual-only by construction (separate lists). Any changed number in the valuation or Income tests is explained in the PR.

**Store and refresh.**

- `READER_VERSION = "sec_edgar:v2"` is a constant in the EDGAR module; the store writes it into the existing `source` column (String(20), fits).
- New nullable integer column `sic` on the `fundamentals` table (one Alembic migration with downgrade; its `down_revision` is the single head `alembic heads` reports at build time; if it reports more than one head, the implementer stops and reports instead of guessing). This is the one schema change: additive, nullable, no data rewritten by the migration. The store writes it and reads it back; `_row_to_snapshot` rebuilds `not_applicable` from it.
- *Lookup:* the newest row **with the current reader version** that is within `staleness_days` is a cache hit. Otherwise (no row, only old-version rows, or a stale current-version row) the store fetches. A fetched snapshot is upserted and returned, whatever its period. When the fetch returns nothing, the store returns the newest stored row of any version (readable, possibly old) instead of None; today's behaviour of returning None in that case is changed only when a stored row exists. This makes "old row survives a failed refetch" explicit instead of blanking a company. Rows are never deleted.
- The 90-day staleness and the nightly schedule are unchanged; the next nightly run refetches every symbol whose newest current-version row is missing.

**Measurement script (read-only).**

- A CLI under `backend/scripts/` (or `backend/app/cli/` if that is where similar tools live) that, for a symbol list (default: the nightly fundamentals universe; option: a file of symbols), builds snapshots with the current reader from SEC data and prints, per metric (revenue, gross margin, operating margin, debt-to-equity, current ratio, revenue growth) and per class (fin, reit, util, other from SIC), the count missing; plus "quality group empty" (both margins missing), "gross margin above 1.0" count, and "fiscal year older than 18 months" count. It never opens a database session and never writes outside an optional `--cache-dir` (raw SEC JSON, so the "before" and "after" runs read identical data). Output is plain text plus an optional `--json` file.
- Run once on `main`'s reader and once on the branch, on the same cache, for the S&P 500; both outputs go into the PR.

**What does not change.** Scorer, gate and label logic (#1019's scope); the API contract and the frontend; IFRS / 20-F filers; refresh when a new 10-K lands inside the 90 days; any refetch on Kenneth's machine (his call after merge).

## Testing Decisions

- Test external behaviour only: `_build_snapshot(symbol, cik, facts)` output fields, `get_snapshot` with the network faked at `fetch_company_facts` / `fetch_company_submissions` / the ticker map, `ticker_to_cik`, the not-applicable function, and the store's `get_fundamentals` against the existing test database fixture. No assertions on private helper call order.
- Fixtures are trimmed copies of real CompanyFacts records (only the tags the reader reads, three to four fiscal years, values unchanged), one per filing shape: NEE-shape anchor (revenue tag change), URI- or ADM-shape (both revenue tags, `Revenues` larger), ZTS-shape (`CostOfGoodsAndServicesSold`, no `GrossProfit`), CRWD-shape (`RevenueFromContractWithCustomerIncludingAssessedTax`), GS-shape (`RevenuesNetOfInterestExpense`), an ADP- or BMY-shape (`CostsAndExpenses`, no `OperatingIncomeLoss`), an ADM- or CAT-shape equity (noncontrolling-interest tag only), an ACN- or APD-shape debt (lease-inclusive tags), and JPM (bank: still no gross profit, operating income or current assets; SIC in the financial range). Each fixture file names its source company, CIK and accession numbers in a sibling README line. Tests never hit the network.
- Known answers are hand-computed from the fixture values and written in the test (e.g. ZTS gross profit = revenue − cost at the same end), never copied from the code's output.
- Negative cases: a cost tag at a different period end than revenue gives no gross profit; `OperatingExpenses` alone gives no operating income; `ShortTermBorrowings`, `CommercialPaper` and `DebtCurrent` present beside a long-term part never change total debt (it equals the long-term part); `ShortTermBorrowings` with no long-term tag and no combined tag gives total debt None; `ShortTermBorrowings` plus `DebtLongtermAndShorttermCombinedAmount` (no long-term tag) gives the combined value, not the short-term value; lease-inclusive non-current part alone plus `...IncludingCurrentMaturities` gives the including-current value (and the mirror case with only the current part); mixed families, XOM shape (plain current only; lease non-current and current; commercial paper) gives lease non-current + lease current (40,475M), never plain current, never with commercial paper added; CMI shape (plain current only; lease non-current only) gives lease non-current + plain current; CVX shape (plain current; lease non-current and aggregate) gives the lease aggregate, without the plain current added; a current part alone in either family (no non-current part, no aggregate) plus `ShortTermBorrowings` gives None, or the combined tag when present, never the current part, the short-term value or their sum; both families' current parts present are never summed; TMO shape (plain aggregate only; lease non-current only; `DebtCurrent` present) gives the plain aggregate (39,172M), not the lease non-current; MAR or DPZ shape (small plain aggregate; lease non-current + current) gives the lease sum. Known answers for these come from the real FY rows quoted in the debt rule above (fixtures trimmed from those companies' CompanyFacts); a submissions fetch failure gives `sic None` and an empty flag set with all other fields intact.
- Store: a v1 (`sec_edgar`) row within 90 days triggers a fetch and is replaced by a v2 row; a v2 row within 90 days is a hit; a failed refetch returns the old row; the `sic` column round-trips and rebuilds `not_applicable`.
- Migration: upgrade and downgrade run on the test database (same pattern as the existing fundamentals-table migration, if a migration test exists; otherwise a model-level round-trip test).
- Prior art: `backend/tests/test_edgar.py` (`_build_snapshot` fixture tests, `_total_debt_at_end` exact-end tests), `test_edgar_quarterly.py`, `test_fundamentals_store.py` (async store tests), `test_income_universe.py`, `test_valuation_data.py`.
- Every existing EDGAR, store, valuation and Income test still passes, or its changed expectation is explained in the PR (the revenue priority is the only intended source of changed numbers).
- Sabotage check at the code audit: reverting each fallback (one at a time) must turn at least one test red.

## Tickets (build order; each blocked by the one before, they share `edgar.py`)

| # | Ticket | Size |
|---|---|---|
| T1 | Anchor across revenue tags and net income; revenue priority and the three new revenue tags; ticker `.`→`-` lookup. Fixtures NEE, URI/ADM, CRWD, GS. | M |
| T2 | Gross profit from cost of revenue, operating income from `CostsAndExpenses`, equity fallback (joins the shared map and the equity anchor fallback; the quarterly parser does not read equity). Fixtures ZTS, ADP/BMY, ADM/CAT, JPM. | S |
| T3 | Debt: lease-inclusive family, larger-of-families rule, combined fallback (long-term only; short-term tags never read). Fixtures ACN/APD, XOM, CMI, CVX, TMO, MAR/DPZ shapes. | M |
| T4 | Reader only: SIC fetch, `not_applicable` rule (JPM and boundary SICs), predecessor-CIK override (YAML, verified CIKs); new snapshot fields default so the store keeps working. | S |
| T5 | Store: nullable `sic` column + Alembic migration and test; reader version in `source`, version-aware lookup, failed refetch keeps the old row, `sic` round-trip. | M |
| T6 | Measurement script; before/after run on the S&P 500; docs (`docs/architecture.md` EDGAR row, the reader version and refresh rule). | S |

Ticket breakdown approved by a fresh reviewer on the second pass (2026-12-23; the first reviewer moved the `sic` column from T4 to T5 so the column ships with its writer and reader).

## Acceptance (from the item, made checkable)

- [ ] Fixture tests above pass, with hand-computed known answers.
- [ ] Measurement on a fresh S&P 500 pull, branch reader: gross margin missing ≤ about 185, debt-to-equity missing ≤ about 65, quality group empty ≤ about 65 (simulated 181 / 61 / 62); gross margin above 1.0 from a revenue-priority mismatch: 0. Before/after table in the PR. No total debt contains a short-term tag's value except through `DebtLongtermAndShorttermCombinedAmount` (fixture tests above).
- [ ] A v1 row is refreshed by the next lookup (test), and the nightly prefetch path goes through that lookup (unchanged call path).
- [ ] Valuation quarterly series and Income universe tests pass, or their changed numbers are explained in the PR.
- [ ] Backend full suite green on Python 3.11; frontend typecheck clean (no frontend change expected).
- [ ] Plan audit and code audit clean (`audit_rule`).

## Out of Scope

- Scorer, gate and label changes, including counting only applicable metrics and a return-on-equity metric for financials (step 2 of proposal 2: follow-up after #1019).
- IFRS / 20-F / 40-F filers (ASML, ARM, PDD...).
- Refresh when a new 10-K lands inside the 90 days.
- A refetch on Kenneth's machine after merge (his call; the nightly run does it anyway).
- Cleaning up old stored rows for earlier periods (they are not read: lookups take the newest current-version row).
- Banks that report only gross interest income (FITB, RF, TFC): revenue stays missing.
- Short-term borrowings, commercial paper and `DebtCurrent` in total debt (Kenneth, 2026-12-23: own board item `FUNDAMENTALS-SHORT-TERM-DEBT`, to be designed from a measurement of every filer against its own combined-debt tag; plan round 4 findings R4-1 and R4-2 and the CVX overcount are its starting evidence).

## Further Notes

- Kenneth's forced refetch (2026-12-22 19:25) already removed the wrong-year values that current `main` code no longer produces; this phase fixes what the current code still gets wrong, and the reader version makes sure every row it writes replaces the old ones.
- The SEC requests keep the existing User-Agent and the existing prefetch rate limit (4 at once, 150 ms pause). The submissions lookup adds one request per refetched symbol; it runs only on a refetch, not on a cache hit.
- The `sic` column is a schema change (one-way door). It was raised with the ticket-cut question; Kenneth's 2026-12-23 answer ("once a plan audit round comes back clean, an agent may cut the 6 tickets and build") accepts the plan as written, column included. Kenneth merges.
