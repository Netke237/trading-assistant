# OPTIONS-PROFILES-MEASURE plan audit, round 2 of 3

Scope: `git diff 137502c4..97ec8eff` of the plan, plus interactions with unchanged text. Gate: wrong number / hard-constraint violation / unmet acceptance.

Round 1 fixes verified resolved: F2 (DTE numbers 180-215, direct DTE sweep, no-effect test), F3 (T4 fixture-only, Kenneth follow-up), F4 (renormalised score, thin cap), F5 (IV-path cap at thin), F7 (exit-bar rule, 2.5 on grid). F1 and F6 are only partly resolved; the gaps below.

## G1. Section 0.1 still prints "tier effect measurable from bars: none" after F1 made the shortlist cap bar-measurable
- Evidence: plan line 7 keeps "cannot be answered on underlying bars ... plus an explicit 'tier effect measurable from bars: none' column", while the same paragraph and 2.7 say the 10 vs 20 cap is measurable and is "the only bars-measurable tier effect".
- Why: the report column would state a false measured fact for the Loose vs Baseline/Restrictive difference, and the identity check reports the cap as a tier difference while the column says none. Kenneth would read "none" next to the one effect the study measures.
- Fix: replace the column with "bars-measurable tier effect: shortlist cap only (see 2.7); liquidity: judgement-only", and make the tier table link that cell to the 2.7 result.

## G2. The shortlist study (2.7) needs same-date cross-sections, but 2.1 produces per-symbol strides and 2.7 is under-specified
- Evidence: 2.1 walks "each symbol's bars with a deterministic stride" with no common calendar grid. 2.7 uses "each shared entry date" and "paired difference" of top-10 vs top-20 vs ranks 11-20. It does not say which score ranks (inflated composite or renormalised), nor that top-10 and ranks 11-20 are different entries (so not paired).
- Failure: without a common date grid across symbols, almost no date has >= 20 gate-passing candidates, so the result is always `thin` and acceptance bullet "does Restrictive beat Baseline beat Loose" is silently unanswered. Ranking by the event-inflated composite gives a different top-10 than live. A "paired" SE on disjoint sets is wrong.
- Fix: in 2.1 anchor entry dates to a global trading-calendar grid (same dates for all symbols; per-symbol stride only when the symbol has bars), rank on the renormalised score (report composite too), use an unpaired difference with date-clustered SE for top-10 vs 11-20, and state the 150-symbol subset vs live universe size limit in 2.6. If still `thin`, add the Kenneth follow-up for a full-universe run.

## G3. "Paired difference on the same entries" is undefined for gate sweeps (trend floor, score floor), and non-score sweeps may be selected on the inflated score
- Evidence: 2.3 held-out rule defines the comparison as alternative minus current "on the same entries". For trend-floor and score-floor sweeps the alternative changes WHICH entries qualify, so the two arms hold different entries and no per-entry pairing exists. Separately, the registry lets trend floor / ATR / hold be `measured` provided the sweep does not pass through "the event/vol-inflated score", but the funnel's candidate set (gate b, score >= 45) is the composite; the plan never says which score selects candidates for those sweeps.
- Failure: a "confirmed" trend-floor change computed with a pairing that does not exist (or with an ad hoc SE) is unsound statistics; trend/ATR sweeps run on a candidate set chosen by the inflated score would be labelled `measured` against the plan's own rule.
- Fix: for gate-floor sweeps use a difference of arm means with month-clustered SE on the union (or per-month mean differences); keep entry-level pairing only for parameters that do not change the entry set. Specify that non-score sweeps select candidates on the renormalised score, or cap them at `thin`.

GATE FINDINGS: 3

Checked: full diff and unchanged plan text against round-1 findings F1-F7 and issue #712 (hard constraints, writes-only-to-new-files, fixtures-only build, acceptance bullets). No violation of the issue's write set, Postgres-write, mini-PC or config-change constraints found in the revision.
