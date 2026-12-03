# HISTORY-WEEK-PCT-STOCK — weekly % return of closed stock trades (#770)

Date 2026-12-03. Base: `origin/main` at `2f285b9c`. One build unit, no sub-tickets.

## Fault

`frontend/lib/portfolioHistory.ts` `aggregateWeeks` computes each closed row's cost basis as
`h.entryPrice * 100 * h.qtyClosed`. A stock row (`contract` ends `|STOCK`) has multiplier 1, so its
cost is 100 times too large. `PnlHeatmap` shows `totalDollar / totalCost * 100` as "% Ret".
`totalDollar` is right already: the backend's `realized_pnl`
(`backend/app/services/portfolio_performance.py`) uses multiplier 1 for `|STOCK`, 100 otherwise.

Example: 10 shares bought at $100, closed +$100: shown 0.1%, correct 10%.

## Change

1. `aggregateWeeks`: `cost = h.entryPrice * (h.contract.endsWith('|STOCK') ? 1 : 100) * h.qtyClosed`.
   Same case-sensitive rule as `markPnl` (`lib/portfolioTotals.ts`) and the backend's
   `_contract_multiplier`. Update the `totalCostBasis` comment.
   A short stock's basis is `entry × shares`, the base its stored `realizedPnlPct` already uses.
2. `components/organisms/PnlHeatmap/index.tsx`: the "P&L" and "% Ret" column tooltips state
   `× 100 × contracts` for every trade and "entry premium paid". Reword to cover both kinds
   (options × 100 × contracts, stocks × shares) and a short stock's sign.
3. Tests first, in `lib/__tests__/portfolioHistory.test.ts`: stock week (10 @ 100, +100 → cost 1000,
   10%), losing short-stock week, mixed week (stock 10 @ 100 +100 and option 1 @ 2.00 +100 →
   cost 1200, 16.67%). The existing option-week test stays unchanged.

## Other consumers of closed history (checked; no change)

| Place | Why it is not affected |
|---|---|
| `lib/tradeStats.ts` `returnPct` / `exitCheck` / `computeTradeStats` | Percent is the stored `realizedPnlPct` (price move over entry, no multiplier); sums are the stored dollars |
| Portfolio history rows (`app/(frame)/portfolio/page.tsx`) | Show stored dollars and `returnPct` |
| `toHistoryCsv` | Stored values only |
| Backend close (`routers/portfolio.py`, `realized_pnl`) | Applies the multiplier correctly; percent is price-based |
| `bucket_realized_by_calendar`, `cumulative_curve`, `_upsert_equity_snapshot` realized sum, `daily_risk` | Dollar sums only |
| `PnlHeatmap` day cells, week and year totals | Dollar sums only |

Not closed history, and out of scope: `EditDrawer` "contract cost" (guarded by `!isStock`),
`lib/trackingReview.ts` position value (options tracking flow).

## Persistence

None. The weekly percent is computed on read; no schema, API or stored value changes.

## Verification

`npm run typecheck`, full `npm test`. No backend file changes, so the backend suite is left to CI.
