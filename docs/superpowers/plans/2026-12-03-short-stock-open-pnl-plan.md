# SHORT-STOCK-OPEN-PNL (#768) — open P&L of a short stock has the wrong sign

## Problem
`GET /api/portfolio` (`backend/app/routers/portfolio.py`) computes open `pnlDollar` / `pnlPct` as
`current - entry` for every row. A short stock (`is_short_stock_position`: `|STOCK` + `Bearish`)
gains when the price falls, so a losing short shows a gain. The close path in the same file already
flips both. A Bearish option is a long put and must not be flipped. Confirmed by reading the code;
not reproduced with a live position.

## Consumer map (origin/main ee0f1277)

| Site | Same fault? | Action |
|---|---|---|
| `routers/portfolio.py` open-row `pnlDollar` / `pnlPct` | yes | fix |
| same file, `open_pnl` sum → `equity_snapshots.open_pnl` → `openPnlCurve` | inherits | fixed by the row fix; no second flip |
| same file, `open_value` → `equity_snapshots.open_value` / `total_value` → `equityCurve` ("Total value" chart) | yes: a rising price on a short raises total value | fix (rule below) |
| `frontend/lib/portfolioStore.ts` `withFillEconomics` | yes (recomputes) | fix |
| `frontend/app/(frame)/portfolio/EditDrawer.tsx` manual "Current price" | yes (recomputes) | fix |
| `lib/portfolioTotals.ts` `openTotals` (Portfolio footer, Dashboard card, both rails, QuickLook), row tables, `lib/staleCurve.ts` | no: they sum / show `pnlDollar`, `pnlPct` | unchanged |
| `openTotals.deployed` / `costBasis`, `exposureMark`, risk metrics, backend risk checks | no: gross exposure, positive for a short by design | unchanged |
| `ClosePositionDrawer`, backend close path, history, realized curve, daily-loss budget | already direction-aware | unchanged |
| Premium-stop alerts (`alert_generator.py`, `lib/alertEngine.ts`) | no: compare prices, short rule exists; the short reason text does not quote `pnlPct` | stale "`pnlPct` is not direction-aware" comments corrected, no behaviour change |
| `board/mobile-p1-access-readonly-49e86595` phone screens | display the API values, no recompute | not touched |

## Change
1. `routers/portfolio.py`, enrichment: price move = `entry - current` when
   `is_short_stock_position(contract, direction)`, else `current - entry`; `pnlDollar` and `pnlPct`
   use that move. The subtraction order is swapped (not a negation) so a flat short reads `0.0`, not `-0.0`.
2. Same file, `open_value`: a short stock contributes `entry * mult * qty + pnlDollar`; every other
   row stays `current * mult * qty`.
   - Why this rule: a long's market value already equals cost + open P&L, so this is the same rule
     for both sides. The curve moves by the open P&L, and a close removes the entry cost from
     `open_value` for a short exactly as for a long.
   - Rejected alternative: signed market value (`-current * qty`). It also moves correctly, but
     with `total_value = realized_cum + open_value` (no cash balance) opening a short would drop
     "Total value" below zero. The two differ by the constant `2 * entry * qty`.
   - **This is a definition choice; Kenneth is asked to confirm it before merge.**
3. Frontend: one pure helper `markPnl(contract, direction, entry, price, qty)` in
   `lib/portfolioTotals.ts`, using `isShortStockPosition`; `withFillEconomics` and the EditDrawer
   override call it. The guards of both callers stay as they are.
4. No schema, migration or API-shape change. Browser-persisted rows with the old sign are rewritten
   by the next successful sync (`fromBackend`), as today.

## Tests (written first, must fail on main)
- Backend (`backend/tests/test_portfolio_short_open_pnl.py`): losing short stock → negative
  `pnlDollar` / `pnlPct` and negative snapshot `open_pnl`; winning short → positive; flat short →
  `0.0` without a minus sign; long stock, long call and long put (Bearish option) unchanged; mixed
  book snapshot sums and `total_value`; losing short lowers `total_value` between two reads; the
  open P&L equals the realized P&L of closing at the same price.
- Frontend (`lib/__tests__`): `markPnl` table; added fill on a short stock; EditDrawer manual price
  on a short stock.

## Stored data (out of scope)
`equity_snapshots` rows written while a short stock was open hold a wrong `open_pnl`, `open_value`
and `total_value`. They are not rewritten: the row stores no per-position detail, so an exact repair
is not possible from the table, and any rewrite needs Kenneth's yes. The report states this, with a
read-only check of whether any short stock position exists.
