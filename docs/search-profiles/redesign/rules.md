# Operational and research rules

[Specification](README.md) · [Register](decisions.md). Approved behaviors are requirements. Numbers labelled trial below and in [ADR 0005](../../adr/0005-horizon-trend-and-setup-maturity.md) require calibration. Implementation proposals resolve interactions conservatively. Any proposal that changes a decision requires owner review before activation.

## Assessment

Preserve Classic calculations, cutoffs, single-list behavior and execution rules for existing profiles. Pullback Stage constraints govern Enhanced. Never infer a historical stage from a Classic trigger total. Classic in Comparison retains its own behavior. Missing comparison evidence is explicitly unavailable. One immutable active engine per run. Secondary results are read-only and use separate identities, including in caches, exports, links and comparisons.

Use ADR 0005 Q8–22 for all six timeframes, trend weights (20/15/25/15/15/10 in ADR order), health components, independent recovery groups and ATR bands. Use the actual hold preset, range and trading calendar, never collapse long presets to a Classic scoring bucket. Separate weekly and monthly primary readings. Weekly leads SemiAnnual, monthly leads Annual. For other horizons a counterdirectional pullback can be healthy. Classify relative to requested direction.

| Dominant / supporting | Display | Enhanced eligibility ceiling |
|---|---|---|
| supports / supports | Fully aligned | Usual checks |
| supports / neutral | Partially aligned | Conditional on validated profile rules |
| supports / opposes | Conflicting | No PASS for conflicting primary frames |
| neutral / supports | Emerging | Review only |
| opposes / supports | Countertrend | Diagnostics |
| opposes / opposes | Opposite | Diagnostics |

Other neutral combinations cannot establish direction. Missing data never becomes neutral. Q43 describes ceilings. Q28 and Q34 still require directional qualification for list membership. A failure stays inspectable even when it cannot enter any list.

Use only bars available by assessment time, including adjustment and publication availability. Finalized sessions supply confirmation. A forming bar has its own timestamp and provisional status. It can warn or restrict under validated criteria, never confer confirmation. Calendar tests include early close, holidays, DST and weekly/monthly boundaries. Calibration must specify corporate actions, benchmark membership, prehistory and swing confirmation times.

**Proposed transition contract.** Early requires a valid thesis before sufficient recovery. Developing requires a qualifying recovery without the complete entry signal. For recovery require at least two groups from price/structure, momentum, volume and relative strength, including price/structure. Confirmed requires the strategy's completed trigger and recovery where applicable. A confirmed structural failure overrides every score and ends that setup. A withdrawn signal is recorded against its entry, preserving earlier evidence. Do not equate missing proof with an adverse event.

Judge reversal evidence by structure, ATR depth, volume, momentum, relative strength, alignment and recovery behavior. Deduplicate correlated indicators. Trial bands are no material warnings → Low, one or two groups → Moderate, three or more or significant structural warning → Elevated, confirmed structural failure or confirmed reversal → Severe. Record reasons without a probability. Intact → Under Pressure on test, Breached on settled close strictly beyond the tolerance, Broken on confirmed failure. Mirror directions. Trial confirmation is two consecutive closes beyond the boundary, failed reclaim or an independently validated decisive breakdown. Reclaim needs a completed close back through the original level, intact primary thesis and independent recovery evidence. Keep protective exits independent.

2026-12-31: Kenneth's answer to [#941](https://github.com/Netke237/trading-assistant/issues/941) Q1 narrows the recovery rule above: price/structure needs volume or relative strength beside it. Momentum is still recorded but, with price/structure alone, no longer qualifies.

## Routing, scores and comparison

- Validate raw scores and finite nonnegative weights on the configured scale, positive applicable denominators and normalized allocations. Preserve original scoring and rounding conventions. Early quality is Σ(weight × raw) / Σ(weight) over Trend, Pullback, Event and Volatility, using unrounded operands. Exclude only Trigger. Missing required inputs or zero denominator yield unavailable, never renormalize away missing evidence. Example with 30/20/15/10 and scores 90/80/70/60 gives 5950/75 before rounding. Keep full five-factor score separate.
- Preserve terminal exclusion and veto reasons even when an underlying qualifies for research. Distinguish no matching contract after verified evaluation from failed retrieval, stale quotes or incomplete eligibility. A missing chain cannot enter No Eligible Contract. Early research cannot bypass fundamental or safety vetoes. Evaluate evidence before a trigger-dependent composite screen could erase a qualifying early setup.
- One primary display section per engine, instrument, assessment and direction. Proposed precedence for Options is technically qualified without an eligible contract first, with technical stage and risk still visible. Otherwise require eligible contract for Options lists. Stocks bypass this dimension. Failed essential gates remain diagnostic. Retain all reasons and membership evidence. Count a symbol once per distinct run universe for outcome reconciliation. Preserve separate occurrence records for duplicates and multiple legs.
- Confirmed PASS (default 10) and optional confirmed CAUTION (5) stay independent. Early or Developing needs valid structure, primary support, minimum trend strength, pullback health, trigger-independent quality and Low/Moderate risk. Early limit 10. Elevated with intact thesis enters optional Recovery Watch (5) for review. Severe or invalidated stays diagnostic. No Eligible Contract (10) retains qualifying confirmed or early underlying evidence. Independent profile limits, disabling, collapsible sections, visible overflow, no padding. Carry forward existing main limit. No options grade of PASS without an eligible contract.
- Grade first in confirmed results. Preserve original per-instrument Classic sort and stable ties. Rank complete qualified populations before caps. New rankings use Q30–32 choices. Disclose metric, order, missing values and ties. No contract input to no-contract ranks. Missing R/R is never infinity or zero. Version new formulas and verify sensitivity before enabling them. No score, grade or order change on a display sort.
- Comparison joins the frozen intended universe, including missing, unmatched, rejected and overflow. Keep independent pre-cap ranks, listed ranks, membership and exclusion causes. Compare only like metrics. The default comparison list is the union of both shortlists. Support all, both qualified, engine exclusive, both rejected, grade, material score/rank difference, limits and incomplete filters. Show summary → weighted categories → actual raw values, thresholds, formulas and points → evidence-based explanation and charts. Explanations must distinguish hard rules from weights.
- Log every requested outcome, explicitly mark unperformed steps, keep original report controls and chart access on every row. At Scan hides subsequent bars. Since Scan marks the decision and includes later evidence separately. Current refreshes without modifying history. Restore investigation state by run, version, symbol, setup and entry on return. Analysis defaults to Original from a run. Recompute Current on new data with original settings. What-If uses a private copy. Manual instrument switching only.

## Time, evidence and identity

Freshness and completeness are orthogonal. Record source timestamps, retrieval time, freshness policy, evaluation time and failures. Missing primary evidence cannot support PASS. Missing pullback evidence cannot qualify Early. Missing trigger bars cannot confirm. A measured zero is different. Missing supplementary evidence is disclosed. Refresh stale affected fields, suppress qualification dependent on unresolved data and respect stricter existing checks. Never fill frozen gaps from live sources. Suppress deltas across changed effective settings, versions, horizon, direction, mode or incompatible data. Show both timestamps, departed rows and reason. Distinguish market, data, cap and configuration changes.

Tie historical evidence to a stable underlying identity, direction, horizon and confirmed structural movement with recorded anchors and basis. Share only proven matches. Ambiguous movement stays separate pending evidence. A new independent pullback after recovery creates a new setup. A fresh qualifying pullback or consolidation within the same movement can produce a new Entry ID after independent confirmation, scoring, contract and risk reassessment. Store separate profile/run assessments. Do not count repeat scans as independent trades. Store price and time units, source and adjustment basis, effective config, version, stage, reasons, ranking, contributions, saved contract details and measured outcomes permanently where assessed. Personal history includes only executed trades. Link discovery, real execution snapshot and outcome only by explicit choice. No invented attribution or retrospective estimates.

## Monitoring trial settings

| Horizon | Break tolerance in ATR | Early / Developing / Recovery polling | Stagnation / expiration review | Entry review age / extension | Health check / optimization review |
|---|---:|---|---|---|---|
| Intraday | 0.25 | 5 / 5 / 5 min | 2 h / session end | 15 min / 0.5 ATR | Weekly / monthly |
| Swing | 0.50 | 60 / 15 / 30 min | 5 / 10 trading days | 2 trading days / 0.75 ATR | Monthly / quarterly |
| Position | 0.50 | 120 / 30 / 60 min | 10 / 20 trading days | 3 trading days / 1 ATR | Monthly / quarterly |
| Quarterly | 0.75 | 240 / 60 / 120 min | 15 / 30 trading days | 5 trading days / 1 ATR | Quarterly / twice yearly |
| SemiAnnual | 0.75 | 240 / 60 / 120 min | 20 / 40 trading days | 10 trading days / 1.5 ATR | Quarterly / twice yearly |
| Annual | 1.00 | Daily / 120 / 240 min | 30 / 60 trading days | 15 trading days / 1.5 ATR | Twice yearly / annual |

Use pre-correction ATR for structural tolerance. Entry extension needs a positive, frozen reference ATR and directional distance. Thresholds prompt reassessment. Recheck at market open, applicable trigger close, settled end of day, relevant higher-timeframe close and manual refresh. Coalesce coincident checks. Extended hours disabled by default. Share compatible input reads, avoid whole-universe polling. Record last success, next due and missed evaluations. Do not alter legacy subscriptions or activate delivery without approval.

Unconfirmed lifecycle starts Active. Warn on stagnation. Substantive structure, recovery, health, risk, stage or readiness progress can extend within configured limits. Manual extension or indefinite watch preserves original age. Separate entry review measures price, age, volatility, current technical conditions and economics. Expired entry can coexist with a monitored setup. Stop automatic monitoring on confirmed setup expiration or invalidation. Retain archived evidence and distinguish manual research from current eligibility. Review deadlines missed during outage need fresh evaluation, never synthetic transitions.

### Notifications

Defaults resolve opportunity override → profile → global within authorization. Critical covers confirmed structural invalidation and essential monitoring failures. High covers confirmed and provisional entries and PASS. Medium covers developing and recovery. Informational covers minor changes. Allow priority overrides without weakening mandatory alerts.

| Class | Mobile push | Telegram | Email | In-app | Desktop |
|---|---|---|---|---|---|
| Critical | Immediate | Immediate | Immediate | Yes | Immediate |
| High | Immediate | Immediate | Optional | Yes | Immediate |
| Medium | Optional | Grouped | Summary | Yes | Optional |
| Informational | Off | Off | Summary | Yes | Off |

Enabled catalogue for opted-in recipients includes new early/recovery candidates, developing, approaching, provisional/withdrawn/confirmed and subsequent triggers, CAUTION to PASS, eligible contract, structure recovery or new setup, Elevated/Severe escalation, pressure/breach/invalidation, PASS downgrade, contract loss, material timeframe conflict, trend improvement, lower reversal risk, confirmed recovery, premium/liquidity/R/R thresholds, earnings warning, expiry, essential missing data, interrupted/restored monitoring and scheduled completion. Optional events include relative strength, exceptional volume, crossovers, material health or score changes, better contracts, contract score, IV changes, stagnation and ranking exits. Consolidate related transitions without losing individual evidence. Quiet hours, critical exceptions, cooldown, privacy, test sends and fallback are configurable. Centre supports unread count, acknowledgement, archive, filters, source links, channel attempts and retry history. Never expose a trade action via notification.

## Research and adoption

Trial minimum / preferred years by horizon in table order are 1/3, 3/5, 5/10, 5/10, 10/15 and 10/20. Report Sufficient, Limited, Insufficient or Unavailable separately by layer, horizon, direction and regime. Missing historical chains or event publication times restrict dependent conclusions. Reconcile point-in-time universe, delistings, adjustments, benchmark availability, warm-up, data gaps, overlapping trades and regime coverage. Use chronological walk-forward with purged overlap, untouched final holdout and prospective parallel observation. Lock hypotheses, sample sizes, uncertainty, costs, error margins and adoption criteria before accessing the holdout. Account for repeated searches, nearby parameters and performance across regimes. Never reuse final evaluation for tuning.

Preserve prior simulator semantics in baseline runs. For new research use realistically executable prices after knowledge time, bid/ask, liquidity, gaps, spread, costs, slippage, multipliers, expiration and option repricing evidence where available. Separate estimated from observed. Resolve intrabar ambiguity with finer data or report both bounds. Evaluate strategy, technical layer, filters, trade economics and integrated workflow, timing variants and filter contributions. Never mix outcomes with personal returns. R/R alternatives remain research only.

Capital Preservation, High Probability, Maximum Expectancy, Opportunity Discovery and Balanced are selectable. Balanced trial weights are expectancy after costs 25%, drawdown control 20%, stability 15%, false signal reduction 15%, adverse excursion 10%, opportunity capture 10%, win rate 5%. Normalize to common benefit orientation using training-only parameters. Undefined measures prevent a full objective. Report alternatives and trade-offs, never optimize away risk limits.

System defaults → approved horizon/direction → explicit profile overrides. Review diffs, dependencies, affected profiles, apply selected, clone, compare, save or reject. Partial adoption loses validated status until independently revalidated. Rollback creates a new effective version. Existing monitors stay pinned with explicit migrate-all, selected, comparison, preserve and stop actions. Scheduled jobs explicitly follow approved versions or pin. Freeze on dispatch. Maintain a migration log. Distinguish configuration from market changes.
