# Bamendjou screening redesign

**Formal specification · design closed · implementation pending.** Scope covers Q1–Q83 including Q48A–D. The register records approvals, including amendments. Research values are hypotheses. No activation, trade, notification, deletion, migration or new permission follows from this document.

[87 decisions and acceptance cases](decisions.md) · [Decision rules](rules.md) · [Architecture and delivery plan](plan.md) · [Existing capabilities](inventory.md) · [Audit and preview requirements](acceptance.md) · [Design preview](../scan-preview/README.md)

## Problem statement

A bullish phone scan returned UPS with a stock score of 72 and trend score of 100 despite a trigger of 10 and recent deterioration. Strength could receive credit without directional confirmation. The chosen contract's identity and expiry also disappeared from the stored result. A trader needs to distinguish an opportunity worth watching from a confirmed entry, inspect the evidence available at the time and continue the investigation on another device.

## Solution

Keep Classic as the default. Add horizon-specific Enhanced assessment and controlled Comparison. Save each run once with attributable assessments, including unavailable evidence. Let the trader inspect all outcomes in the log, compare qualified subsets on Step 4, investigate one symbol in Analysis, and follow changes through authorized monitoring. Protect existing holdings, configuration, orders and personal performance. Use isolated research to decide whether any horizon should change defaults.

## User stories

As a trader, I want to…

1. Recover every symbol from an old run so I can tell rejection, missing evidence and a full list apart.
2. See the saved contract identity, expiration, premium and legs on my phone so I can verify the exact instrument.
3. Choose a holding period and direction so technical evidence matches my intended trade.
4. Understand whether an apparent trend reflects alignment or only strength.
5. Spot healthy pullbacks before entry confirmation without mistaking attention for permission to trade.
6. See what threatens or invalidates a setup and what would confirm recovery.
7. Compare finalized bars with emerging warnings without future prices leaking into a past decision.
8. Keep independent shortlists so confirmed candidates cannot hide early candidates.
9. Investigate shares when contracts are unsuitable without changing scanning modes automatically.
10. Inspect contribution arithmetic, filters, benchmarks and thresholds behind a score.
11. Compare Classic and Enhanced on one universe and identify changes caused only by ranking limits.
12. Compare the same selected stock across three ranking views without losing my place.
13. Open any scanned symbol's graph, including an excluded symbol, then return to the same report.
14. Review original, current and experimental assessments without overwriting my saved profile.
15. Track an opportunity across profiles and distinguish new entries from later scans of the same signal.
16. Receive a single useful alert for a meaningful transition, with a link back to its evidence.
17. Know when monitoring has stopped, a source is stale or no delivery channel succeeded.
18. Renew a watch or let it expire without disturbing the management of an open position.
19. See existing and projected exposure and examine concentrated holdings without changing qualification.
20. Register a trade independently or deliberately associate it with an assessment, keeping personal returns actual.
21. Launch a verified profile from a phone and see exactly which approved version ran.
22. Preview parameter changes, compare a proposed configuration and keep deliberate overrides.
23. Restore an earlier configuration without losing subsequent assessment history.
24. See how representative historical data is before trusting a proposed improvement.
25. Compare timing, entry assumptions, screening filters and objectives without historical hindsight.
26. Schedule, pause and recover expensive studies while daily operational work takes priority.
27. Inspect real before/after workflows, accept each substantial interface and authorize adoption per horizon.
28. Retain all established paths, including Classic, if the new engine is disabled.

## Implementation decisions

Use a frozen request and market snapshot shared by both engines. Produce separate evidence and rankings with one named operational authority. Persist a versioned, typed projection before applying view limits. Resolve current risk and order permissions only through existing authorities. Distinguish observation time, publication time, assessment time and action time. The comparison engine, historical replay and experiments have no execution authority. Migrate additively and preserve original readers. See [detailed rules](rules.md) and [implementation sequence](plan.md).

## Testing decisions

Verify externally observable behavior at four boundaries.

1. **Run to saved result.** Replay fixed inputs through desktop, authorized phone and scheduled dispatch. Compare with the raw safe response and a fresh read of the saved report. Extend existing report lifecycle, terminal outcome, job and mobile card fixtures.
2. **Saved result to investigation.** Drive a browser through log, ranking, chart, comparison and Analysis, then back. Compare exports, accessible controls, scores, chart identity and return location. Reuse ranking, saved-report and cross-mode regression tests.
3. **Observation to delivery.** Advance a simulated exchange calendar with provider failures and duplicate jobs. Observe persisted changes and fake channel receipts. Confirm no broker effects and no private data in unauthorized projections.
4. **Frozen history to proposal.** Replay a pinned strategy and sample. Reproduce existing fills and cost treatment before enabling extensions. Verify untouched holdout, persisted checkpoint and rollback. Reconcile numerical examples independently at boundaries, including nulls, non-finite values, quote units and rounding.

For each phase, require positive, negative, missing, stale, interrupted and prior-version cases where applicable. Unit checks supplement these observable results. [Acceptance](acceptance.md) defines evidence, visual signoff and release gates.

## Out of scope

No automatic dual-instrument qualification, automatic attribution or automatic position increase. No new order permissions, changes to protective exits, risk limits, checklist or R/R formula. No simulation results in personal P&L. No silent defaults, retrospective assessment rewrites, unapproved removals, new external backup destinations or live delivery tests. No inferred results for old scans missing evidence.

## Further notes

The original UPS example is a regression investigation. Its historical grade cannot be used to manufacture an Enhanced verdict. Preserve [the existing workflow comparison](../screening-workflow.md) and [original technical decision](../../adr/0002-horizon-trend-and-setup-maturity.md). If a phase lacks data or approval, leave that capability disabled and continue independent verification. Changes to frozen functionality require explicit owner approval.
