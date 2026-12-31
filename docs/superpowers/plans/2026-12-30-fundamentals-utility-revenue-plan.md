# FUNDAMENTALS-UTILITY-REVENUE plan (#1102)

Read revenue for utilities that report it only under `RegulatedAndUnregulatedOperatingRevenue`
(DTE, XEL), in the yearly snapshot only.

## The change (`backend/app/data/edgar.py`)

1. New constant next to `_COST_OF_REVENUE_TAGS`:
   `_ANNUAL_ONLY_TAGS = {"revenue": ("RegulatedAndUnregulatedOperatingRevenue",)}`.
2. `_extract_concept` walks `_CONCEPT_MAP[field]` and then `_ANNUAL_ONLY_TAGS.get(field, ())`.
   The tag is therefore the last revenue fallback: it wins at a year end only when no other revenue
   tag has a yearly row there, and it can move the newest-year anchor only to a newer year. The
   previous-year figure comes from the same tag (`_prev_at_end` on the winning rows).
3. `_CONCEPT_MAP` itself is unchanged, so `parse_quarterly_concept` never reads the tag.
4. `READER_VERSION` `sec_edgar:v3` -> `sec_edgar:v4`, so stored rows are fetched again.

## Why the yearly snapshot only (measured on SEC data of 2026-12-30)

Population: every filer in SEC's XBRL frames for this tag, calendar years and quarters 2009-2026:
72 companies. A filer outside that set has no such fact, so neither reader can change for it.
Each was built with the current reader and with the tag appended to `_CONCEPT_MAP["revenue"]`.

Appending to `_CONCEPT_MAP` would also feed the quarterly series behind the Analysis page's
eight-quarter trend (revenue, year-on-year growth, operating and gross margin). The merge there is
per period, so the tag fills single periods between other tags' figures:

- AWK would gain reported fourth quarters such as 2024-12-31 (1,201M) from a tag whose yearly
  figure differs from the one its other quarters use.
- PPL (S&P 500, not in the issue's table) would gain 17 old quarters, two of them for the same
  quarter end (2010-06-30: 1,473M and 1,503M).
- NEE, DUK, SRE, ATO would gain periods of a second definition too.
- LNT shows the tag can be a small part of revenue (140M of 4,362M), so a gap it fills can be wrong.

Effect on the valuation lines: none under either design (they read only EPS from the series).
Effect on the trend under this plan: none. **Not done:** DTE's and XEL's recent quarters stay
without revenue in the trend, as today. That is a possible follow-up, not part of this item.

## AWK, DUK, NEE: left as they are

The tag is above the reader's figure for DUK (32,237M vs 31,741M), NEE (27,412M vs 25,800M) and
AWK (5,140M vs 5,121M). For DUK, operating income + costs and expenses = 32,282M, close to the tag,
so the reader is probably low there. Correcting it means placing the tag ahead of the
contract-revenue tags (right after `Revenues`). Measured, that variant also changes NJR
(1,560M -> 2,268M, +45%) and IDA (1,747M -> 1,813M), and rests on no rule that separates a company
total from a part (LNT). It needs its own evidence per company. Out of this item.

## Effects

- Yearly snapshot, companies the nightly prefetch reads: DTE revenue 15,814M, growth 26.9%,
  operating margin 15.0%; XEL 14,669M, 9.1%, 17.6%. No other nightly company changes.
  For both, operating income + `CostsAndExpenses` equals the tag exactly.
- Other filers gain revenue when screened outside the nightly universes (for example MGEE, SWX,
  TVA and utility subsidiaries). SWX: 1,940M, growth -21.6% (operating income + costs and expenses
  equals the tag in 2025 and 2024).
- Gross margin: the reader can now compute it from a cost tag for a filled company; on this
  population no gross margin changes.
- Verdict cells: `app.data.edgar` is in the lock's `cut` list, so no member hash changes.
  Before: 0 of 60 cells stale. Check again after.
- Database: no schema change. Rows with `source = sec_edgar:v3` are refetched.
- Door: **one-way** (live fundamentals gate inputs, stored rows rewritten). Kenneth merges.

## Tickets (one slice)

T1. Test first, in `backend/tests/test_edgar_reader.py`, with trimmed real fixtures in
`backend/tests/fixtures/edgar_reader/` (and a README row each):

- `dte_regulated_revenue.json` (DTE, CIK 936340): `_build_snapshot` gives period end 2025-12-31,
  revenue 15,814,000,000, previous 12,457,000,000, growth 3,357/12,457 = 0.269487,
  operating margin 2,374/15,814 = 0.150120.
- `lnt_partial_revenue.json` (LNT): revenue stays 4,362,000,000, previous 3,981,000,000.
- The DTE fixture plus one quarterly row under the tag (and one under `Revenues` for another
  quarter): `parse_quarterly_fundamentals(...)["revenue"]` holds only the `Revenues` quarter.

Then steps 1-4. `backend/tests/test_fundamentals_store.py` hard-codes `sec_edgar:v3`: move it to
v4 and add v3 to the stale-source cases. Sabotage check: removing the fallback must turn the DTE test red; moving the tag to
the front of `_CONCEPT_MAP["revenue"]` must turn the LNT and quarterly tests red.

## Before/after measurement

`backend/scripts/measure_fundamentals_gaps.py` on the nine nightly companies of interest (AWK, ATO,
D, DTE, DUK, LNT, NEE, SRE, XEL), from one cached copy of SEC's records, before and after.
SEC refused `company_tickers.json` (403), so the ticker file in the cache is built from the same
companies' SEC submissions records. The full 517-symbol run is therefore not repeated; the frames
population above is what shows that no other symbol can change. Requests carried only a generic
client name.

PPL, also in the nightly universe with the tag, has `Revenues` for every recent year, so its
snapshot does not change (checked in the same sweep).
