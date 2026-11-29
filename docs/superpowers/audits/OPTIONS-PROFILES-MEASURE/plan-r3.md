# OPTIONS-PROFILES-MEASURE plan audit, round 3 of 3 (final)

Scope: `git diff 97ec8eff..2cf33824` of the plan (lines 7, 46, 55) plus interactions with unchanged text.

- G1 resolved: line 7 now specifies the column as "shortlist cap only (see 2.7); liquidity: judgement-only", linked to 2.7, consistent with the identity check.
- G2 resolved: 2.7 anchors all entry dates to one global SPY-calendar grid, ranks on the renormalised score (composite reported, live-rank difference stated), uses an unpaired date-clustered difference, states the 150-symbol limit, reports qualifying-date count, and adds a full-universe Kenneth follow-up when thin. Line 28 still says "each symbol's bars with a stride"; read with 2.7 this is the grid stride, so cosmetic only.
- G3 resolved: line 46 splits paired (entry-set-preserving params) vs difference of arm means with month-clustered SE (trend/score floors); non-score sweeps select on the renormalised score; score-floor sweep capped at thin. Nested arms ignoring covariance makes the SE conservative, not wrong.

Non-gate notes (not findings): top-10 vs top-20 arms overlap (primary contrast is top-10 vs ranks 11-20); recommendation criteria text still says "paired" for floor sweeps but the preceding sentence defines the arm-mean form.

GATE FINDINGS: 0
Checked: each round-2 fix against the diff and grep of remaining "paired/stride/tier effect" text; no new units, look-ahead, leakage or unmet-acceptance defects introduced; issue hard constraints unaffected.
