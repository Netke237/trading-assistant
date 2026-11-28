# OPTIONS-PROFILES-MEASURE plan audit, round 1 of 3

Scope: docs/superpowers/plans/2026-11-28-options-profiles-measure-plan.md (137502c4) against issue #712 and the repo. Independent auditor, gate = wrong number / hard-constraint violation / unmet acceptance.

## Findings

### F1. Section 0.1 "tiers differ only in liquidity; tier effect measurable from bars: none" is false (shortlistMaxCandidates differs)
- Evidence: docs/search-profiles/search-profiles-export.json, all six Loose profiles have `scanSettings.shortlistMaxCandidates` 20; Baseline and Restrictive have 10 (verified programmatically over all 18). Plan line 7 claims it is identical across tiers; line 50 files "shortlist cap" as judgement-only.
- Failure: the planned "programmatic check over the JSON" either fails, or is written to ignore the key, and the results print "tier effect measurable from bars: none" as a measured configuration fact. Top-10 vs top-20 by score on the same scan date is a bar-measurable difference (take the cross-section at each date, rank by score, compare outcomes of ranks 1-10 vs 11-20). Loose-vs-Baseline is exactly the question the issue asks; the plan declares it unanswerable and marks a measurable value judgement-only.
- Gate: (a) a verdict labelled judgement-only / "none" that the data can in fact support, and a false statement presented as a measured fact; (c) the "does Restrictive beat Baseline beat Loose" bullet is answered wrongly.
- Fix: correct section 0.1 to list shortlistMaxCandidates (10/10/20) as the one non-liquidity tier difference; add a same-date cross-sectional top-N study (needs common scan dates across symbols, not per-symbol strides); have the identity check assert the exact key set that differs; move shortlist cap out of the judgement-only list.

### F2. SemiAnnual DTE window is stated wrong, and the DTE-multiplier sweep is degenerate for two of three horizons
- Evidence: backend/app/scoring/dte_window.py:97-98: `min_dte = max(1, round(hold_min*m), hold_max+21)`, `max_dte = max(round(hold_max*m), min_dte+35)`. SemiAnnual 90-105, m=2 gives 180-215, not the plan's 126-210 (line 9). For Swing (5-15) every m in {1.5, 2, 3} gives 36-71; for Intraday (0-2) every m gives 23-58, because the `hold_max+21` and `+35` floors dominate. Only SemiAnnual varies with m.
- Failure: (1) any test or doc pinning 126-210 encodes a wrong DTE (proxy entered at 126 DTE instead of 180 changes theta and stop-premium fraction). (2) The sweep for Intraday and Swing re-prices the identical contract three times; the plateau rule then sees zero difference and the registry can emit `measured` / "keep" for "hold x 2 DTE rule" with no information in it.
- Gate: (a) wrong number in the plan's facts; a "measured" verdict for a parameter with no effect.
- Fix: correct the numbers (SemiAnnual 180-215); sweep DTE directly (e.g. 21..120 days or the exit buffer) for Intraday/Swing, or tag the multiplier "non-binding, judgement-only" for those horizons; add a test that a sweep point identical in effect cannot produce `measured`.

### F3. T4 has the agent run against Kenneth's local Postgres, contradicting the issue
- Evidence: issue #712 "No mini PC and no Postgres writes ... this item's build and tests use fixtures or a disposable DB. The real run on Kenneth's data is a SELECT-only step he does after #115 finishes; the agent records it as a separate Kenneth item when the build merges." Plan T4 (line 62) and section 0.4: the agent runs on the local Postgres, commits real evidence and fills verdicts from real numbers, and also "open the Kenneth follow-up" for a fuller run.
- Failure: the build performs the run the issue reserves for Kenneth post-#115 (possibly loading the shared DB while #115 is active), and ships real-data "evidence" and verdicts before Kenneth's step.
- Gate: (b) hard-constraint violation (and acceptance item "verdict table with evidence paths" would then rest on an unauthorised run).
- Fix: drop the real run from T4; T4 = fixture-run evidence only (clearly labelled synthetic) plus the Kenneth follow-up item with the exact SELECT-only command; verdicts stay "pending real run" until Kenneth runs it.

### F4. "Neutral" event/vol sub-scores are not neutral; the score-floor funnel, floor sweep and outcomes are computed on a different score than the live scan
- Evidence: backend/app/scoring/stock_scorer.py `_rule_event` (about 940-945): no earnings date returns PASS 90 (full marks, weight 0.15 Swing / 0.20 Position), whereas live earnings inside reject_days returns REJECT 5; `_rule_vol` (about 1026) with no IV returns CAUTION 50 (vs PASS 90 when IV is low). The options router also caps cards on `earnings_unknown`.
- Failure: every bar entry gets event = 90 even right before earnings. Live, such an entry scores ~13-17 points lower (0.15-0.20 x 85) or is vetoed. So "count passing score >= 45", the score-floor sweep {35..65}, the ablation "drop the score gate" and the ATR outcome stats (which include earnings gaps the live scan would have excluded) are all measured on an inflated, differently-composed score. A "measured" recommendation on the 45 floor would be miscalibrated against live scores.
- Gate: (a) a verdict labelled measured that the data cannot support.
- Fix: state the real behaviour (event PASS 90, vol CAUTION 50), not "neutral"; compute and report the score with event/vol excluded and renormalised (or compare on trend+pullback+trigger only); cap the score-floor and event-related verdicts at `thin`/judgement-only; add this to the limits section.

### F5. IV-threshold and stop-premium verdicts rest on an IV that is a function of realised vol, yet are not blocked from `measured`
- Evidence: plan 2.3 (`IV = clip(rv20 x k)`) and 2.4 (modelled stock IV used to bucket entries against 34/55, 44/65, max_iv_abs 70); 2.5 only forbids `measured` for items flagged unmeasurable, and IV thresholds, the stop-premium fractions (0.8/0.7/0.6) and the delta bands are not in the judgement-only list (line 50). scoring_rules.yaml:129-130, 399-400.
- Failure: bucketing by rv-derived IV then reading proxy P&L by bucket reports a mechanical relation (rv drives both the bucket and the outcome ATR) as evidence on a real-IV threshold; with k in a fixed range the "pass share" is just the realised-vol distribution. A `measured` / "candidate change, held-out confirmed" label on an absolute-IV threshold or a stop-premium fraction is unsupported by option data.
- Gate: (a).
- Fix: registry rule: any value whose evidence passes through the modelled IV is capped at `thin` with reason "IV modelled from realised vol, no option data", and may only be called `measured` for underlying-only parameters (hold, ATR target/stop, trend floor).

### F6. Recommendation rule is statistically unsound and the held-out split leaks
- Evidence: plan 2.3 "Held-out": criterion (i) beat current by "more than 1 cluster-SE", (ii) same sign in 2025, (iii) neighbours within 1 SE; selection = entries dated <= 2024-12-31, held-out = 2025.
- Failure: (1) about 16% one-sided false-positive per comparison at 1 SE, times 7 delta x 3 DTE x 6 trend x 4 score x 9 stop/target sweeps over 18 profiles, no multiplicity control, then "same sign" in one year (a coin flip) yields several "held-out confirmed" candidate changes by chance. The SE is not stated to be of the paired difference (alternative and current use different entry sets/strikes). (2) Entries dated up to 2024-12-31 have outcome windows (up to 105 calendar days SemiAnnual, 40 trading days Position) reaching into 2025, so selection outcomes overlap the held-out year. No purge/embargo.
- Gate: (a) unsound SE logic and held-out leakage producing "confirmed" recommendations.
- Fix: paired-difference cluster SE; require >= 2 SE on selection and held-out lower bound > 0 (or the same sign with its own SE); apply a Bonferroni/Holm or cap on number of "confirmed" labels; purge selection entries whose outcome window reaches 2025-01-01 (embargo = max hold).

### F7. Under-specified bar mapping and sweep grid can silently corrupt Intraday and Position results
- Evidence: plan 2.2 "hold_max calendar days -> trading bars via calendar-date lookup"; Intraday hold 0-2 calendar days; Position target sweep {2,3,4} vs current Position target 2.5 (plan line 33, 43).
- Failure: with "last bar on or before entry+2d", a Friday entry maps to a Friday exit (zero-length hold, 0 ATR return, option return 0 less nothing) and Thursday maps to one bar, so about 40% of Intraday entries are 0-1 bar holds, diluting means and making stop/target first-touch impossible; the SE and `n` look large while the information is not. Separately, the Position current target 2.5 is not in the grid, so criterion (i) "beat the current value" and (iii) neighbours are undefined for that row.
- Gate: (a) wrong numbers for Intraday; "current value" comparison not computable for Position.
- Fix: define the exit as the first bar with date >= entry+hold_max (documented) or hold in trading bars; add a test with weekend entries; include each profile's actual current value in every sweep grid (2.5 for Position).

## Checked and found consistent
- bs_price/bs_delta exist with call/put delta sign convention (put delta = N(d1)-1), `RISK_FREE_RATE` 0.05 in stop_cost.py:60; stop-premium convention (reprice at stop, same dte, IV unchanged, fraction = loss/premium clamped) matches plan 2.3; thresholds 0.8/0.7/0.6 match scoring_rules.yaml.
- min_stock_score 45 (contract_rules.yaml:43), conviction floors Swing 30/30, Position 40/40, Intraday null/null (scoring_rules.yaml:201,312,444); Intraday dte_window 23-58 and Swing 36-71 correct; atrMult 2/3/2.5 and stop 1.5 match the profiles; Loose/Restrictive liquidity overrides and SemiAnnual 7/30 event windows match.
- Deliverable paths stay inside the issue's allowed write set; no edit to horizon_tuning, horizon_profiles, strategy YAMLs or horizonPresets planned; read-only test and DML-keyword test planned.

GATE FINDINGS: 7
