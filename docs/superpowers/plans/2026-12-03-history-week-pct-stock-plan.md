# HISTORY-WEEK-PCT-STOCK — weekly % return of closed stock trades (#770)

Date 2026-12-03. Base: `origin/main` at `2f285b9c`. One build unit, no sub-tickets.

## Fault

`frontend/lib/portfolioHistory.ts` `aggregateWeeks` computes each closed row's cost basis as
`h.entryPrice * 100 * h.qtyClosed`. A stock row (`contract` ends `|STOCK`) has multiplier 1, so its
cost is 100 times too large. `PnlHeatmap` shows `totalDollar / totalCost * 100` as "% Ret".
For rows closed since commit `b8819f38` (2026-07-16) `totalDollar` is right: the backend's
`realized_pnl` (`backend/app/services/portfolio_performance.py`) uses multiplier 1 for `|STOCK`,
100 otherwise.

## Rows closed before `b8819f38` (plan audit round 1, finding G1)

Before that commit the close path stored `(exit - entry) * 100 * qty` for every contract, and no
migration rewrote old rows. Such a stock row has a stored dollar 100 times too large, which today's
×100 cost basis happens to cancel in the percent; the new rule would show its percent 100 times too
large.

Checked on 2026-12-03 with a read-only query of the database `DATABASE_URL` points at (Postgres):
`closed_positions` holds 8 rows, all options (exit dates 2026-07-30 to 2026-11-11), and **no
`|STOCK` row at all**. The SQLite fallback file `backend/dev.db` has no `closed_positions` table.
No other stock-id shape is present. The current backend cannot create such a row. So no row of this
kind exists and no legacy detection is added; a heuristic for rows that do not exist would be a new
branch to get wrong. Query to repeat the check:

```sql
SELECT count(*) FROM closed_positions WHERE contract LIKE '%|STOCK';
```

If such rows ever surface (an old database restored), their stored dollars are wrong in every
consumer and need a data repair, which is Kenneth's decision, not part of this change.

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

No write: the weekly percent is computed on read; no schema, API or stored value changes. Old
stored rows: see the section above.

## Verification

`npm run typecheck`, full `npm test`. No backend file changes, so the backend suite is left to CI.
