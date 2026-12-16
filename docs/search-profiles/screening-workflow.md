# Screening workflow — current vs proposed

[Explore the scan log and Step 4 mockup, screenshots and Q35-Q37 decisions](scan-preview/README.md)

**Required before acceptance** - [Independently audit Scan Log and Step 4 preservation](scan-preview/PRESERVATION.md), including chart access for every symbol. The mockup does not authorize removal of existing information or controls.

Design discussion · 15 December 2026 · [Agreed decisions](../adr/0002-horizon-trend-and-setup-maturity.md) · [Glossary](../../GLOSSARY.md)

**The seven Options screens stay in the same order.** The main change is that you could see a promising pullback before the entry signal fires and tell what evidence is still missing. PASS, CAUTION and REJECT remain the three decision grades.

The proposed column describes a design awaiting validation. The [closed interview register](redesign/decisions.md) and [implementation plan](redesign/plan.md) govern the redesign.

## What changes on screen?

| Step | Current | Proposed |
|---|---|---|
| 1. Market regime | Check the broader market. | Keep the market check. |
| 2. Universe | Choose securities and filters. | Keep the same selection. |
| 3. Direction | Choose direction, hold and scoring settings. | Add Multi-Factor Trend, timeframes and settings for each holding period. |
| 4. Ranking | Compare rank, stock score, confidence, stop cost and next event. | Keep Overview and add Technical Qualification and Trade Economics. Allocate independent lists for confirmed and early candidates. |
| 5. Volatility and events | Check implied volatility and upcoming events. | Keep these checks visible, including earnings during the hold. |
| 6. Contracts | Inspect eligible contracts and their scores. | Allow inspection for early setups when eligible contracts exist. |
| 7. Trade card | Review qualification, entry, exit and risk. | Explain which confirmations are missing. Show changes from prior comparable scans. |

## Step 4 — three views of the same candidate

Switching views keeps the selected symbol, chart, filters and navigation in sync. The views below describe the approved design. The two additional views have not shipped.

| View | What you can compare |
|---|---|
| **Overview** (existing table) | Rank, symbol, company, horizon, rank change, score change, stock score, historical confidence, stop cost and next event |
| **Technical Qualification** | Symbol, stock score, primary trend, pullback, trigger, reversal assessment and Pullback Stage. Show the reversal risk label and supporting evidence. |
| **Trade Economics** | Symbol, stock score, contract score, **R/R**, premium, delta, days to expiry and final status |

### Trade Economics example from the UPS scan

| Symbol | Stock score | Contract score | R/R | Premium | Delta | Days to expiry | Final status |
|---|---:|---:|---:|---:|---:|---:|---|
| UPS | 72 | 59 | **1.61×** | $8.65 | 0.5025 | 185 | CAUTION |

For the selected long option, projected R/R is the estimated gain in premium at the target divided by the full premium at risk. The [Step 7 checklist](../../frontend/app/%28frame%29/%40contextRail/screener/step-7-trade-card/page.tsx) grades a current full-premium ratio as PASS at 2.0× or higher, CAUTION from 1.5× to below 2.0×, and REJECT below 1.5×. Pending, stale or incompatible calculations receive CAUTION.

UPS's 1.61× falls in the checklist's CAUTION band. The [Options scanner](../../backend/app/routers/scan.py) determines final status separately. The checklist threshold does not directly set that status. Keep this distinction while comparing alternative thresholds against the current rules for each holding period using historical data.

## Preservation checklist

This is the starting checklist. Before implementation, complete an inventory for every affected screen and workflow. Record where each item works today, where it will be available afterward, and the evidence an independent reviewer can use to verify it. Obtain explicit owner approval for any removal.

- [ ] Preserve every Overview field, sorting, pagination, chart, candidate details, status indicators and Excel export.
- [ ] Account for every scoring method, indicator, weight, parameter, saved profile, override and qualification explanation.
- [ ] Preserve the [R/R calculation](../../backend/app/scoring/reward_risk.py), contract comparisons, recalculation after a contract change, stale and pending warnings, checklist grades, mobile displays and saved snapshots.
- [ ] Account for existing event, eligibility, entry, exit, sizing, order and automation safeguards. Verify that changing views cannot change eligibility.
- [ ] Document any approved differences and check the inventory at acceptance and during independent review.

## What changes inside the screening engine?

Read down either column to follow a candidate. Rows group related checks. The backend performs multiple passes and can reject a candidate early.

| Check | Current engine | Proposed engine |
|---|---|---|
| Holding period | Six presets map to three scoring horizons. | Give each preset independent settings. Resolve Custom from the chosen range. |
| Trend | Apply one of three methods. The baseline uses Additive. | Add a fourth method comparing direction across timeframes. Keep all existing methods. |
| Market structure | Additive checks price, average slope and ADX strength. | Evaluate confirmed swing highs and lows. Check that directional movement supports the trade before rewarding ADX strength. |
| Pullback | Score retracement, volatility and price gaps. | Assess structure, depth relative to pre-correction volatility, volume and other pullback evidence. |
| Reversal warning | No dedicated reversal assessment in the baseline. | Show Low, Moderate, Elevated or Severe with reasons. |
| Entry trigger | A weak trigger lowers the weighted score. | Keep promising early setups visible. An unconfirmed entry cannot earn PASS. |
| Events and volatility | Both contribute to the Options stock score. | Retain both categories and show their contributions. |
| Stock qualification | Combine five weighted scores and apply risk checks. | Preserve the breakdown. Show trend direction, strength and Pullback Stage separately. |
| Contract qualification | Check each option against contract rules. | Keep contract checks independent of Pullback Stage. |
| Ranking | Rank by final grade, then stock and contract scores. Apply the shortlist cap. | Rank each section independently before its cap. |

## Example — why UPS appeared

The December 14 SemiAnnual bullish Options scan returned UPS with **CAUTION**. The trend score reached 100 while the entry trigger scored only 10. The five contributions explain the apparent contradiction.

| Factor | Score out of 100 | Weight | Points |
|---|---:|---:|---:|
| Trend | 100 | 30% | 30 |
| Pullback | 63 | 20% | 12.6 |
| Trigger | 10 | 20% | 2 |
| Event | 90 | 20% | 18 |
| Volatility | 90 | 10% | 9 |
| **Total** | | **100%** | **71.6 → 72** |

The contract scored 59 separately. None of the three momentum checks confirmed recovery. Under the proposed design the card would explain that missing confirmation alongside the grade. The new method has not been run on UPS, so its revised trend and reversal readings are unknown.

## How to read a reversal warning

The warning asks whether the original trend is losing support. Entry readiness asks whether the expected move has started. A stock can have intact support and still lack a recovery signal.

| Possible warning | Example for a bullish setup |
|---|---|
| Low | Support holds as selling pressure eases. |
| Moderate | Price repeatedly tests support. |
| Elevated | Price breaks support as selling pressure increases. |
| Severe | A recovery fails and price makes a lower high and lower low. |

The four labels are agreed. The examples illustrate possible evidence. The warning carries no numerical probability and creates no fourth grade.

An attractive setup with zero trigger points stays visible for monitoring. Recovery requires two independent types of confirmation, including price action or market structure. MACD and RSI together count as one momentum signal group. A confirmed structural break invalidates the setup. [See the agreed rules and proposed calibration values](../adr/0002-horizon-trend-and-setup-maturity.md#round-3--pullback-health-and-recovery).

## Where to check the current behavior

[Holding periods](../../frontend/lib/horizonPresets.ts) · [Stock scoring](../../backend/app/scoring/stock_scorer.py) · [Weights](../../backend/config/scoring_rules.yaml) · [Options qualification and ranking](../../backend/app/routers/scan.py)
