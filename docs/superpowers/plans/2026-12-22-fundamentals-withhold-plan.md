# FUNDAMENTALS-WITHHOLD plan (#1019)

Board item: #1019 · Phase id: `FUNDAMENTALS-WITHHOLD` · Branch: `board/fundamentals-withhold-283a5d8c`
Door: **one-way** (safety rules: changes which Options/Stocks setups pass the fundamentals gate, and so which can be armed). Kenneth merges.
Decision: Kenneth in chat, 2026-12-22: option A (withhold, not neutral fill-in), then the **milder** version after the measurement below.

## Problem Statement

The shared fundamentals scorer fills every missing number with a neutral 50 and gives a missing debt-to-equity the label "Low" risk. A partial filing therefore shows, for example, "59/100, Neutral quality, Low risk" on Options, Stocks and Analysis cards: numbers not backed by data. That made-up score also drives the fundamentals gate (Bullish: below 30 REJECT, below 45 CAUTION; Bearish: above 80 REJECT, above 70 CAUTION), so a setup can PASS the gate on guesses. Separately, negative equity with debt makes debt-to-equity negative, which the inverted metric scores as a perfect 100 and labels "Low" risk (the `negative_equity` safety flag already rejects the setup, so that part is display only).

Measured on Kenneth's local database (latest stored EDGAR snapshot of 492 S&P 500 stocks, 2026-12-22):

| Rule | Snapshots with no score | Bullish setups that PASS the gate today and would become CAUTION |
|---|---|---|
| Strict (all 7 metrics present, equity not negative) | 309 (63%) | 214 |
| **Milder (chosen)**: withheld only when a whole group is empty or equity is negative | 112 (23%) | 67 |

Most gaps are data gaps (gross margin missing for 246, 217 of those with revenue present); that is a separate follow-up, out of scope here.

## Solution

1. The scorer stops inventing numbers. Each group score (growth, quality, risk) is the average of the metric scores that **exist**; a group with no usable metric has no score. The overall score exists only when all three groups have a score and equity is not negative. Labels follow the Income screen's rules.
2. The fundamentals gate treats "no score" as **CAUTION** in both directions. Safety flags still REJECT first, exactly as today.
3. Every screen that shows the fundamentals score, group scores, labels or the gate's rule score shows a withheld value as missing ("—" / "not enough data"), never as 0, 50 or "null".

A snapshot with all 7 metrics present and non-negative equity scores exactly as today (same numbers, same labels).

## User Stories

1. As Kenneth, I want a company whose filing lacks data to show "not enough data" instead of a made-up score, so that I do not trust a number that was never measured.
2. As Kenneth, I want a setup whose fundamentals score is withheld to be marked CAUTION, not PASS, so that a guess never lets a setup through the fundamentals check.
3. As Kenneth, I want a company with negative equity never labelled "Low risk" and never given a perfect debt score, so that the label cannot contradict the safety flag.
4. As Kenneth, I want companies with complete data to score exactly as before, so that nothing I rely on moves without reason.
5. As Kenneth, I want a group score (growth, quality, risk) shown when at least one of its numbers exists, computed from the numbers that exist, so that I still see what is known.
6. As Kenneth, I want the quality label shown only when both margins exist and the risk label only when debt-to-equity exists and equity is not negative, so that Options, Stocks and Income agree on when a label is earned.
7. As Kenneth, I want the Analysis page's rule breakdown to show "—" for a withheld fundamentals rule, not "0/100", so that a missing reading is not read as a terrible one.
8. As Kenneth, I want the candidate table's fundamentals column and its sort to treat a withheld score as missing, so that withheld names neither show a number nor sort as strong.
9. As Kenneth, I want old saved scans (which carry the old numbers) to keep opening, so that my scan history is not thrown away.
10. As Kenneth, I want the Income screen to keep its own strict rule unchanged, so that the audited Income result does not move.

## Implementation Decisions

**Definitions (scorer).**
- *Usable metric*: a finite number (not None, not NaN, not ±inf). The seven scored metrics are revenue growth, EPS growth (growth group); gross margin, operating margin (quality group); debt-to-equity, current ratio, share growth (risk group).
- *Negative equity*: stockholders' equity is a finite number below 0, **or** debt-to-equity is a finite number below 0 (same test as Income's `summarize_fundamentals_snapshot`). Under negative equity, debt-to-equity counts as **not usable** (so it never scores 100).
- *Group score*: `round(mean)` of the usable metrics' 0–100 scores in that group (same thresholds and `_metric_score` mapping as today); `None` when the group has no usable metric.
- *Overall score*: `None` when any group score is `None` or equity is negative; otherwise the existing weighted sum (weights 0.35/0.35/0.30 from config), clamped 0–100, exactly as today.
- *quality_label*: `None` unless both margins are usable; otherwise from `quality_score` with the existing thresholds.
- *risk_label*: `None` unless debt-to-equity is usable (which already excludes negative equity); otherwise the existing Low/Medium/High boundaries. The old "missing debt → Low" rule is removed.
- *Safety flags*: unchanged (`negative_equity` from stockholders' equity, `extreme_leverage` at debt-to-equity ≥ the configured reject level).
- *Detail*: keeps every raw metric as today, plus `missing_metrics` (list of unusable metric names, in the order above) and `score_withheld` (bool).
- For a complete snapshot (all 7 usable, equity not negative) every output field equals today's output. This is pinned by a known-answer test using the existing strong-company fixture.

**Contract.**
- `FundamentalHealth` (scorer dataclass) and the API's `FundamentalsOut`: `score`, `quality_label`, `risk_label`, `growth_score`, `quality_score`, `risk_score` become optional (nullable). `safety_flags` and `detail` stay as they are.
- `RuleResult.score` (scoring dataclass) and the stock-scan API's `RuleContribution.score` become nullable; only the fundamentals gate ever puts `None` there. `RejectedCandidate.breakdown` values become `int | None` (the options scan builds it from every rule's score, including the fundamentals gate rule).
- No `SCAN_RESULT_SCHEMA_VERSION` bump: the change only loosens types, old stored results still validate and show their old numbers, and a bump would refuse every stored result (the reasoning recorded next to that constant).
- No database schema change, no new persisted browser field, no storage key change.

**Gate (stock scorer, shared by Options and Stocks).**
- Order unchanged: gate enabled and not Intraday → safety flags present → REJECT (both directions, as today).
- New: otherwise, if `fundamentals.score is None` → CAUTION in **both** directions; the appended rule is `RuleResult(name="fundamentals", status="CAUTION", score=None, measured=False, detail=...)` with `score: None` and the `missing_metrics` / `score_withheld` detail, and the cap is recorded through the same `record_cap` call.
- Otherwise the existing Bullish/Bearish threshold logic runs unchanged.
- ETFs/indices (no snapshot → `fundamentals is None`) skip the gate exactly as today. Scorer-research and horizon-tuning paths pass `fundamentals=None` and are unaffected.

**Income.** `summarize_fundamentals_snapshot` keeps its strict rule and its output unchanged. Its existing tests must stay green with no edits (the scorer now returns `None` labels in the same cases where Income already withheld them).

**Frontend (display only; no calculation is duplicated in the browser).**
- Types: the `FundamentalsOut` and `AnalysisFundamentals` score/label/group fields and `RuleContribution.score` become `number | null` / `string | null`.
- `FundamentalHealthCard`: overall score null → "Not enough data" in place of the number (dim tone, no score tone), group score null → "—", null label → "not rated" (e.g. "Quality not rated · Low risk"); the score tooltips handle null with a "withheld: not enough filing data" text.
- Candidate table (Stocks step 6): a null score shows "—" and sorts as missing (the existing `?? -1` sort is kept; the cell must not render the bare value).
- Analysis page: HEALTH cell already shows "—" for null (kept); the rule breakdown shows "—" in the RAW cell and an empty meter when `score` is null.
- Pre-Breakout selected-stock context: a card with null labels must not fall into the raw fallback that prints `null`; withheld values render as in `FundamentalHealthCard`.
- Stock position evidence: "Fundamentals: not enough data" when the score is null (not "score null").
- `docs/architecture.md` rows for `fundamentals_scorer` and `fundamentals_gate`: state the withholding rule and the CAUTION outcome.

## Ticket split (one layer each, under ~500 lines each, per `audit_rule` batch size)

- **T1 — Backend: scorer withholds, gate cautions, contract nullable.** Scorer rules above; `FundamentalHealth` / `FundamentalsOut` nullable; gate `None → CAUTION` with the rule result (`score=None`, `measured=False`, detail); `RuleResult.score`, `RuleContribution.score`, `RejectedCandidate.breakdown` nullable. Tests: scorer known answers, gate tests, serialisation tests (below). Delivers end to end at the API: a partial snapshot reaches the client as nulls with a CAUTION status.
- **T2 — Frontend: every reader shows a withheld value as missing, plus docs.** Types nullable; `FundamentalHealthCard`, Stocks step-6 cell, Analysis rule breakdown, Pre-Breakout context, position evidence; `docs/architecture.md` rows. Tests: the frontend tests below. Blocked by T1 (it consumes T1's contract).

Between T1 and T2 the branch may render a withheld value badly on screen; nothing merges until both are done and the phase audit is clean.

## Testing Decisions

Tests assert outputs for known inputs (scores, labels, statuses, rendered text), never that a helper was called.

Known-answer scorer tests (default thresholds; fixture = the existing `_snap()` strong company: rev 0.10, eps 0.12, gm 0.45, om 0.18, de 0.30, cr 2.0, sg 0.01, equity 100):
1. Complete fixture: every field identical to today. The expected values are produced by running `origin/main`'s scorer on the same input before the change (growth 74, i.e. rev 67 and eps 80 averaged with Python's `round`), then pinned as literals; never recomputed with the new code.
2. All seven metrics None: every score `None`, both labels `None`, `score_withheld` true, `missing_metrics` lists all seven.
3. Only gross margin missing (gm None, om 0.18): quality group = operating-margin score alone (100); overall score present; `quality_label` None; `risk_label` "Low".
4. Growth group empty (rev and eps None), rest present: `growth_score` None, overall `None`, quality/risk scores and labels present.
5. Negative equity (equity -10, total debt 30, de -3.0): risk group computed from current ratio and share growth only; overall `None`; `risk_label` None; `negative_equity` flag present; no group score 100 from debt-to-equity.
6. Negative debt-to-equity with equity unknown (equity None, de -0.5): treated as negative equity (overall None, risk_label None).
7. Debt-to-equity None, rest present: risk group from the other two; overall present; `risk_label` None (the old "Low" is gone).
8. NaN in a metric (eps NaN): counted as missing, no exception.

Existing pins that change on purpose (reason in the commit, independent audit covers them): `test_none_metrics_return_neutral` (now: everything withheld) and the `debt_to_equity=None → "Low"` line in `test_risk_label_boundaries_follow_thresholds` (now `None`). No other numerical pin may change.

Gate tests (stock scorer, existing gate test module as prior art):
- Withheld score, no safety flag, Bullish, base status PASS → final CAUTION; the fundamentals rule has status CAUTION, score None, measured False.
- Same, Bearish → CAUTION.
- Withheld score with `negative_equity` flag → REJECT (safety precedence).
- Gate disabled or Intraday → no fundamentals rule, status unchanged.
- Complete snapshot → identical status to today for a Bullish 50/44/29 and Bearish 71/81 score.

Integration: an options-scan pre-screen REJECT whose rules include a withheld fundamentals rule returns a `RejectedCandidate` that serialises (`breakdown["fundamentals"] is None`); a stock-scan card with withheld fundamentals serialises `FundamentalsOut` with nulls and `RuleContribution.score` null.

Frontend (Jest + Testing Library, prior art `FundamentalHealthCard.test.tsx`, analysis page tests): null overall → "Not enough data" and no number; null group → "—"; null labels → "not rated"; Analysis RAW cell "—"; position evidence text; step-6 cell "—"; Pre-Breakout context does not print "null".

Sabotage check before the PR: restore the 50 fill-in in the scorer, and separately remove the gate's `None → CAUTION` branch; the new tests must go red each time.

## Out of Scope

- The EDGAR extraction gaps (missing gross profit, operating income, revenue for many filers; refetch of rows stored before #1009). Proposed as a separate board item.
- Income's strict rule and Income screen.
- Changing gate thresholds, weights or label thresholds.
- Giannino's 40/30/20/10 fundamentals score.

## Further Notes

- Impact (measured above): about 67 of 492 S&P 500 names that PASS the Bullish fundamentals gate today would become CAUTION; scores of other partial snapshots move because the 50 fill-in is gone (they are now the average of the numbers that exist).
- Rows measured were the stored snapshots as of 2026-12-22; a refetch after the EDGAR follow-up changes these counts.
