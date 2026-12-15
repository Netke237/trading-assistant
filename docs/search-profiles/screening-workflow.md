# Screening workflow — current vs proposed

Design discussion · 15 December 2026 · [Agreed decisions](../adr/0002-horizon-trend-and-setup-maturity.md) · [Glossary](../../GLOSSARY.md)

**The seven Options screens stay in the same order.** The main change is that you could see a promising pullback before the entry signal fires and tell what evidence is still missing. PASS, CAUTION and REJECT remain the three decision grades.

The proposed column describes a design awaiting validation. Items marked **Open** still need a decision.

## What changes on screen?

| Step | Current | Proposed |
|---|---|---|
| 1. Market regime | Check the broader market. | Keep the market check. |
| 2. Universe | Choose securities and filters. | Keep the same selection. |
| 3. Direction | Choose direction, hold and scoring settings. | Add Multi-Factor Trend, timeframes and settings for each holding period. |
| 4. Ranking | Compare grades, stock scores and contracts. | Show setup maturity and conflicting trends. **Open** — how early setups share space with confirmed ones. |
| 5. Volatility and events | Check implied volatility and upcoming events. | Keep these checks visible, including earnings during the hold. |
| 6. Contracts | Inspect eligible contracts and their scores. | Allow inspection for early setups when eligible contracts exist. |
| 7. Trade card | Review qualification, entry, exit and risk. | Explain which confirmations are missing. **Open** — show how readings changed since the previous scan. |

## What changes inside the screening engine?

Read down either column to follow a candidate. Rows group related checks. The backend performs multiple passes and can reject a candidate early.

| Check | Current engine | Proposed engine |
|---|---|---|
| Holding period | Six presets map to three scoring horizons. | Give each preset independent settings. Resolve Custom from the chosen range. |
| Trend | Apply one of three methods. The baseline uses Additive. | Add a fourth method comparing direction across timeframes. Keep all existing methods. |
| Market structure | Additive checks price, average slope and ADX strength. | Evaluate confirmed swing highs and lows. Check that directional movement supports the trade before rewarding ADX strength. |
| Pullback | Score retracement, volatility and price gaps. | **Open** — give more weight to intact support or resistance, correction depth and volume. |
| Reversal warning | No dedicated reversal assessment in the baseline. | **Open** — explain evidence that the original trend may be breaking down. |
| Entry trigger | A weak trigger lowers the weighted score. | Keep promising early setups visible. An unconfirmed entry cannot earn PASS. |
| Events and volatility | Both contribute to the Options stock score. | Retain both categories and show their contributions. |
| Stock qualification | Combine five weighted scores and apply risk checks. | Preserve the breakdown. Show trend direction, strength and setup maturity separately. |
| Contract qualification | Check each option against contract rules. | Keep contract checks independent of setup maturity. |
| Ranking | Rank by final grade, then stock and contract scores. Apply the shortlist cap. | **Open** — let users find early opportunities even when confirmed candidates fill the shortlist. |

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

These are illustrations. A reading of 70 out of 100 would **not** imply a 70% chance of reversal. Whether to display a label, a score or both is still open. No warning creates a fourth decision grade.

## Where to check the current behavior

[Holding periods](../../frontend/lib/horizonPresets.ts) · [Stock scoring](../../backend/app/scoring/stock_scorer.py) · [Weights](../../backend/config/scoring_rules.yaml) · [Options qualification and ranking](../../backend/app/routers/scan.py)
