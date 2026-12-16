# 0005 - Separate Pullback Stage from the screening decision

Originally drafted as 0002 in PR #863. The audit policy already holds that number on main.

Accepted design direction, 2026-12-15. See the [formal specification](../search-profiles/redesign/README.md). Validation pending.

UPS scored 72 on the underlying with a trigger of 10 and a final CAUTION. Traders need to see early opportunities while scan rankings, saved reports, phones and order checks retain a consistent decision.

1. Options and Stocks share the underlying trend assessment for identical data, direction, horizon and settings. Each retains its own qualification and risk rules.
2. Give Intraday, Swing, Position, Quarterly, SemiAnnual and Annual independent trend, pullback and trigger settings. Preserve the holding ranges and resolve Custom from the chosen range.
3. Keep PASS, CAUTION and REJECT. Show Pullback Stage separately as Early, Developing, Confirmed or Invalidated. Watching a candidate is an action.
4. Keep promising unconfirmed setups visible for monitoring, alerts and contract inspection where available. An unconfirmed entry cannot earn PASS. Preserve existing restrictions on manual and automatic orders.
5. Retain the five categories, numeric scores, weights and explanations. Allow horizon-specific weights and show trend direction across timeframes, pullback health, reversal risk and entry readiness separately.
6. Cover bullish and bearish setups from the outset. Validate direction-specific thresholds independently.
7. Compare each proposed configuration with the existing engine across market conditions, including early versus confirmed entries. Keep the existing default pending sufficient historical evidence.

## Round 2 — Trend validation

8. Evaluate primary trend, pullback and trigger separately using the following timeframes. Some roles share a timeframe. Historical coverage must be verified before adoption, particularly for intraday bars.

| Holding preset | Primary | Pullback | Trigger |
|---|---|---|---|
| Intraday | 1 hour | 15 minutes | 5 minutes |
| Swing | Daily | 4 hours | 1 hour |
| Position | Weekly | Daily | 4 hours |
| Quarterly | Weekly | Daily | Daily |
| SemiAnnual | Weekly and monthly | Daily | Daily |
| Annual | Monthly and weekly | Weekly | Daily |

9. Add Multi-Factor Trend as a selectable fourth method alongside Additive, Crossover and Relative Strength. Starting weights for historical comparison are moving-average alignment 20%, slopes 15%, market structure 25%, directional strength 15%, relative strength 15% and higher-timeframe confirmation 10%.
10. Use confirmed swing highs and lows with horizon-specific sensitivity. Distinguish rising, falling, expanding and consolidating structures. Flag potential reversals at broken support or resistance. Only use information available at scan time, including the time a swing became confirmed.
11. Award directional strength credit only when the directional indicators support the search (+DI above −DI for bullish, reversed for bearish). Treat weak or changing direction cautiously.
12. Compare each stock with the broad market, its sector and its own history. Relative weakness affects the score and remains visible.
13. In Step 3, expose advanced profile settings for moving-average types and periods, timeframes, slope lookbacks, ADX and directional thresholds, structure sensitivity, benchmarks, weights and minimum trend qualification. Show overrides and allow reset to validated defaults.
14. Display primary and secondary direction, short-term momentum, directional qualification, strength, alignment, structural integrity, Pullback Stage and final status separately.

## Round 3 — Pullback health and recovery

15. Distinguish trend continuation, healthy pullback, recovery, potential reversal and confirmed reversal. These conditions explain the setup independently of its decision grade.
16. Score pullback health inside the existing Pullback category. Starting weights for validation are structural integrity 30%, volatility-adjusted depth 20%, volume 15%, Fibonacci retracement 10%, momentum deterioration 10%, relative strength preservation 10% and fair value gap 5%.
17. Use average true range (ATR) from before the correction on the pullback timeframe. Test these normal upper bounds and warning thresholds in ATR units. Exceeding a warning threshold prompts scrutiny without automatic rejection.

| Horizon | Normal up to | Warn above |
|---|---:|---:|
| Intraday | 1.5 | 2 |
| Swing | 2 | 2.5 |
| Position | 2.5 | 3 |
| Quarterly | 3 | 3.5 |
| SemiAnnual | 3.5 | 4 |
| Annual | 4 | 5 |

18. Invalidate the setup on a confirmed structural break beyond a volatility-adjusted tolerance or a failed recovery after a breach. A first touch alone is insufficient. Existing protective stops remain independent.
19. Show reversal risk as Low, Moderate, Elevated or Severe with supporting evidence. Omit a separate numerical risk score.
20. Keep attractive early setups visible even at zero trigger points. Allow inspection of eligible contracts, alerts and discretionary consideration under existing safeguards. Confirmation remains necessary for PASS.
21. Require evidence from at least two independent groups for recovery, including price action or market structure. The other groups are momentum, volume and relative strength. Multiple momentum indicators count as one group.
22. Retain prior assessments and show changes only across comparable profiles, horizons and scoring versions.

## Preservation, ranking and reward/risk — accepted

23. Before implementation, inventory every affected feature, calculation, indicator, parameter, export and safeguard. Require evidence of preservation during acceptance and independent review. Any removal requires explicit owner approval.
24. Keep the existing Step 4 Overview and add selectable Technical Qualification and Trade Economics views. Synchronize selection, chart, filters and navigation. Show stock score, contract score and projected reward/risk (R/R) together in Trade Economics.
25. Preserve the current Options R/R calculation and checklist behavior. Evaluate horizon-specific thresholds historically before considering any change to final qualification. No threshold change or new order restriction is approved.

See the [preservation checklist](../search-profiles/screening-workflow.md#preservation-checklist). See [later decisions](../search-profiles/redesign/decisions.md) for allocation and adoption. Trial values need calibration. No live behavior changes with this decision.
