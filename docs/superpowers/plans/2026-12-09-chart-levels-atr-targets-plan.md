# CHART-LEVELS-ATR - plan (draft 4)

**Status: draft 4 + hardening, PLAN AUDIT CLEAN. Round 1 NOT CLEAN (7 gate findings F1-F7, fixed in draft 2). Draft 3 changed D3/D11 from "drop a broken zone" to "a broken zone flips" (Kenneth, 2026-12-09). Round 2 (reviewed draft 3) NOT CLEAN: 5 gate findings G1-G5, fixed in draft 4. Round 3 (fresh gate-auditor, draft 4): 0 gate findings; its six non-gate notes are folded in as hardening (O4 default, T0, D14 ticker pattern, D15 read-error guard, D16 known limit, logged cache note) with no new gate behaviour. Plan stage: 3 rounds, clean. Tickets T0-T5 cut from this text.**

Scope: on the `/chart` page only, (1) support/resistance zones and (2) ATR/target lines that say whether a price target sits above or below the nearest zone. Decisions D1-D8 come from a grilling session with Kenneth on 2026-12-09 (Q1-Q13, all agreed). D9-D16 are the rules the round 1 audit required; they do not change D1-D8 except where noted.

Logged, not in this phase (round 3 note): on a server west of US Eastern time the sync candles route's same-day cache is keyed on the host date and can keep a mid-day bar into the next evening; D9 already excludes today's bar, so only a one-day-late edge remains.

Out of version 1: alerts when price crosses a level; any chart other than `/chart` (screener Step 4 chart, Analysis page); Monte Carlo auto-push; remembering multiple-based ATR lines.

## Decisions agreed with Kenneth

| Id | Decision |
|---|---|
| D1 | S/R means swing-pivot zones only (bands, not single lines). Prior-period highs/lows already exist as the `KEYLEVELS` indicator and are not duplicated. |
| D2 | Zones are computed from **daily bars**, about 1 year back, on every interval, so they do not change when the interval changes. |
| D3 | A pivot is the extreme of 5 bars on each side. Pivots within 0.5 ATR of the cluster's first pivot merge into one zone. A zone needs at least 2 pivots. Strength = recency-weighted pivot count. A zone is never dropped for being crossed: it flips (a broken resistance below price becomes support and the reverse, see D11). All numbers adjustable in a small popover. |
| D4 | Anti-clutter default: the 2 nearest zones above price and the 2 nearest below, within about 5 ATR. Weaker zones are fainter. A "Levels" toggle separate from Structure. Its tooltip says how many zones are hidden. |
| D5 | "ATR" = daily ATR, period 14, Wilder smoothing (the existing `calcATR` in `lib/indicators.ts`), always computed from daily bars, whatever interval the chart shows. If Kenneth's Monte Carlo uses a different period, this changes (open point O1). |
| D6 | An ATR/target line is added by picking a multiple (1, 2, 3, custom) or by typing a price. A multiple is measured from the last close (or from the entry price when the symbol is an open portfolio position) and draws one line up and one line down. |
| D7 | Each line carries a label with its distance in ATR units and its relation to the nearest zone. At most 4 entries at once (a multiple is one entry with two lines), each removable. |
| D8 | Typed-price lines are remembered per symbol. Multiple-based lines are not. Remembered lines show a "saved" mark and their ATR distance is recomputed on every load. |

## Rules added by the round 1 audit

| Id | Rule (finding it closes) |
|---|---|
| D9 | **One daily source, no forming bar (F2).** Daily bars for zones, ATR and the sanity check come from `api.getCandles(symbol)` on **every** interval, including `1D`; the chart's WebSocket candles are never used for them. The sync backend path keeps today's partial bar, so the backend also serves a same-day cache that is never refreshed (`market.py:378-382`), so a bar fetched mid-day can be reused after the close and cannot be trusted to be final (G1). The plan therefore **always excludes the bar dated today in US Eastern time**, at any hour; levels are one day late, which is harmless. Pure function `completedDailyBars(bars, todayEt)` also drops any bar with a non-finite open/high/low/close (the yfinance path does not filter them). Tested: today's bar present at 10:15 and at 17:00 (both excluded), a cache fetched at 10:15 and queried at 17:00, a weekend (Friday's bar kept), non-finite rows. |
| D10 | **Pivot and cluster rules, written down (F6).** A bar `i` is a pivot high when its high is strictly greater than the highs of the 5 bars before it and greater than or equal to the highs of the 5 bars after it (the first of equal highs wins); pivot low is the mirror. The last 5 bars can have no pivot. At least 11 completed daily bars are needed, else "levels unavailable". Clustering is **anchored, never chained**: sort pivots by price; a cluster starts at the lowest unclustered pivot price `p0` and takes every pivot with price at most `p0 + 0.5 ATR`. Zone `low`/`high` = min/max of members; a zone narrower than 0.1 ATR is widened symmetrically to 0.1 ATR. Strength = sum over member pivots of `0.5 ^ (ageInBars / 126)`, where `ageInBars` is the number of completed daily bars between the pivot bar and the last completed bar (0 for the last one). A zone needs at least 2 member pivots. A zone is named by its position against the current price (D12), never by its member kind, so a crossed zone changes name by itself. |
| D11 | **Broken zones flip (replaces the "drop" rule of D3; Kenneth, 2026-12-09).** No zone is removed because price closed through it. Because zones are named by position against the current price (D10, D12), a resistance that price now trades above is simply an S zone, and the reverse. There is no resistance-type or support-type distinction and no "3 closes" test. Old zones fade by the recency weighting of D10; the anti-clutter selection of D4 still limits what is drawn. |
| D12 | **"Clear / blocked" is measured from the current price, not the anchor (F4).** Let `P` = live last close of the chart, `T` = target price, zones sorted by distance from `P`. (a) If `P` lies inside a zone (`low <= P <= high`) the relation is `inside <zone>` whatever `T` is. (b) Else if `T > P`: the blocker is the nearest zone with `low > P` and `low <= T` (a target exactly on the edge counts as reaching it); relation `blocked by <zone>`; if there is none, `clear`, with the gap in ATR to the nearest zone with `low > T` when one exists. (c) Else if `T < P`: mirror using `high < P` and `high >= T`. (d) `T == P`: relation `at price`. **The verdict and the R/S numbering run over ALL zones, before the D4 display filter (G4)**; D4 only decides what is drawn. If the zone named in the verdict is not drawn, the label says so, for example `blocked by 111-112 (not drawn)`. Zones never expire (D11), so an old faded zone still counts. Zones above `P` are named R1, R2 ... by distance; zones below are S1, S2 ...; a zone containing `P` is named R or S by whether its midpoint is above or below `P`. The entry-price anchor only affects how a **multiple** becomes a price; it never enters the verdict, so a zone already behind price is never reported as blocking, and a short position needs no separate case (direction is whichever side `T` lies). |
| D13 | **Same symbol everywhere, else "unavailable" (F3).** The chart's `candles` state is not cleared when the symbol changes. The Levels code therefore only uses an anchor when the chart's candle set is tagged with the current symbol (ChartWorkspace passes `candlesSymbol`, set in the same `history` handler), and shows "levels unavailable" until the daily bars, the ATR and the anchor all belong to the current symbol. Multiple-based lines are cleared on every symbol change. |
| D14 | **Inputs and persisted values are validated (F5).** `dailyAtr` returns `null` unless the value is finite and greater than 0; with a null ATR everything that needs it shows "unavailable" (never 0, `Infinity` or `NaN`; a saved line shows "n/a"). A typed price must parse as a finite number greater than 0 (an empty field is rejected explicitly, not read as 0), is rounded to 0.01, and must lie between 0.2 and 5 times the last close. A custom multiple must be finite, greater than 0 and at most 20. **A price computed from a multiple is validated like a typed price (G3):** `priceFromMultiple` returns `null` unless the result is finite, greater than 0 and inside the same 0.2-5x window; a `null` line is not drawn and counts in the "hidden" note (example: close 8.00, ATR 3.50, 3x down = -2.50, not shown). **Entry-price anchor (G2):** for a stock position use `entryPrice`; for an option position use `entryStockPrice` (the underlying at entry, `types/domain.ts:473-476`), never the premium in `entryPrice`; the entry option is offered only when that value is finite, greater than 0 and inside the 0.2-5x window of the last close (it is null on legacy rows). The symbol key is upper-cased and must match `^\^?[A-Z][A-Z0-9.\-]{0,9}$` (accepts `BRK.B`, `BF-B`, `^SPX`; anything else is dropped). At most 4 saved prices per symbol and 40 symbols in total (oldest dropped). Zustand calls `migrate` only when the stored version differs from the code version, so the same check also runs in the store's `merge` (or `onRehydrateStorage`) at the current version; both drop any stored entry that is not a finite number greater than 0 or whose key is not a plain ticker; at draw time a saved price outside the 0.2-5x window is hidden and counted in the "hidden" note. The 4-entry cap of D7 counts saved prices and multiples together. |
| D15 | **Persisted store is hydrated and cannot overwrite itself (F1).** `levelsStore` uses `skipHydration`, so it is registered in `components/StoreHydration/index.tsx` (the `persist.rehydrate()` list, next to structure). The store has a non-persisted `hydrated` flag set in `onRehydrateStorage`; `hydrated` is set to true unconditionally when hydration ends, even if the storage read throws, **but** the store's storage wrapper refuses every `setItem` for the rest of the session after a failed read, so saved targets are never overwritten with defaults by a read error; **every** store action does nothing until `hydrated` is true (any `set()` rewrites the persisted slice), and the Levels button and add-line form are disabled until then. Tested: stored `savedTargets` survive a toggle made right after startup. |
| D16 | **Prices from the two sources must agree (F7).** The live close must lie within 25% of the last completed daily close, otherwise "levels unavailable (price scale mismatch)". This catches a split that one source adjusted and the other did not; it is a sanity check, not an adjustment. **It cannot see dividend-adjusted vs raw bars (G5):** the last bar is never changed by adjustment, and the yfinance fallback (`market.py:325`, yfinance 1.5.2, `auto_adjust` default true) adjusts older bars while Tradier does not. Two added guards. (a) In-series scale-break check: if any close-to-close ratio inside the daily series is below 0.6 or above 1.6, show "levels unavailable (scale break)"; this also catches an unadjusted split. (b) Ticket T0 tags the fallback's data at its source (see O4). **Known limit:** the 0.6/1.6 check catches a 2:1 split or a bad tick but not a small split such as 3:2 (ratio 0.667), 4:3 or 5:4; the T1 fixture records that this passes, and the adjusted-data header (T0) plus the Tradier source are the main protection. |

## Gate exposure (`audit_rule`)

- **A wrong number in front of the user.** Zone prices, ATR, ATR distance and the clear/blocked claim all drive a trade decision. They come from pure functions with fixture tests, not rendering code (D9-D14, D16). Every doubtful input state shows "unavailable"/"n/a", never a partial value or 0.
- **Corrupt persisted data.** One new persisted store (localStorage `bamendjou:levels`, version 1, `migrate`, `partialize` to visibility, settings and `savedTargets`), registered for hydration and write-guarded (D15), validated on load (D14). No backend change, no migration.
- **A broker order.** None. Display only.
- Not gate-level: colours, label wording, popover layout.

## Round 1 fixes (what changed)

| Finding | Fix |
|---|---|
| F1 hydration | D15, ticket T2 edits `StoreHydration` and tests it |
| F2 forming bar, two sources | D9, one source, `completedDailyBars`, T1 and T3 tests |
| F3 stale anchor | D13, `candlesSymbol` tag in T3 and T4 |
| F4 clear/blocked | D12, table-driven test list in T1 |
| F5 validation | D14, T1 (pure checks) and T2 (migrate) |
| F6 pivot/cluster edges | D10, D11 (flip, so no break rule to specify), T1 fixtures |
| F7 scale mismatch | D16, T3 |
| Non-gate | Saved line with no ATR shows "n/a" (D14); new storage key added to the CLAUDE.md list (T5); the new UI lives in its own `LevelsPanel` and `ChartLevels` files so `ChartWorkspace` only gains a few lines (T4) |

## Round 2 fixes (what changed in draft 4)

| Finding | Fix |
|---|---|
| G1 stale mid-day bar | D9: always exclude today's bar; test with a cache older than 16:00 queried after 16:30 |
| G2 entry anchor | D14: `entryStockPrice` for options, offered only when valid; T4 test with an option row |
| G3 multiple price not validated | D14: `priceFromMultiple` returns null outside the window; T1 tests (ATR above price, 20x) |
| G4 zone set for D12 | D12: all zones, "(not drawn)" label; T1 test for a target beyond the 5 ATR window |
| G5 adjusted vs raw | D16 scale-break check plus ticket T0 and O4 |
| Non-gate | `markBroken` deleted from the design; `ageInBars` defined (D10); non-finite bars dropped (D9); `hydrated` unconditional and on every action (D15); version-1 corrupt-entry check in `merge` (D14); early-close days stay conservative (accepted) |

## Facts found in the code (main, 2026-12-09)

- `/chart` is `components/organisms/ChartWorkspace/index.tsx` (873 lines). Its WebSocket `history` and `tick` messages feed a `candles` state that is not cleared on a symbol change.
- Structure overlays: `ChartOverlays` attaches series primitives from `lib/chartPrimitives/*`; `lib/structureStore.ts` (`bamendjou:structure`, version 2, `migrate`, `skipHydration`) is rehydrated in `components/StoreHydration/index.tsx`.
- `calcATR(candles, 14)` (`lib/indicators.ts:124`): SMA seed over the first 14 true ranges, then Wilder smoothing; returns `[]` under 15 bars.
- `api.getCandles(symbol)` (`lib/api.ts:673`) → `/api/candles/{symbol}` (`backend/app/routers/candles.py`) → sync `fetch_candles(symbol)` (`backend/app/data/market.py:371-437`): daily bars only, default 252 (about 1 year), non-finite rows filtered, today's partial bar kept.
- `HorizontalLinePrimitive` and `FVGPrimitive` show the primitive pattern (`priceToCoordinate`, `useMediaCoordinateSpace`).
- User drawings are separate and backend-synced per symbol and interval; not reused.

## Design

1. **`lib/chartLevels.ts`** (pure): `completedDailyBars`, `dailyAtr`, `findPivots`, `buildZones`, `selectVisible` returning `{ shown, hiddenCount }`.
2. **`lib/chartTargets.ts`** (pure): `priceFromMultiple`, `validateTypedPrice`, `describeTarget(P, T, atr, zones)` returning `{ atrFromPrice, relation }` per D12.
3. **`lib/levelsStore.ts`**: `levelsVisible`, `settings`, `lines` (ephemeral), `savedTargets`, `hydrated`. Key `bamendjou:levels`, version 1.
4. **Data hook** (`useDailyLevels(symbol, livePrice, candlesSymbol)`): one `api.getCandles` fetch per symbol, cached in memory; returns `unavailable` with a reason (too few bars, null ATR, symbol mismatch, scale mismatch).
5. **Drawing**: `LevelZonePrimitive` and `TargetLinePrimitive` in `lib/chartPrimitives/`, attached by `ChartLevels` (mirrors `ChartOverlays`, which is not edited).
6. **Controls**: "Levels" button beside Structure and a `LevelsPanel` (toggle, settings, "+ ATR line" with multiple or typed price, hidden-zone count, a remove button per line, the entry-price option when `portfolioStore` has an open position for the symbol).

## Tickets (cut only after the plan audit is clean)

| # | Ticket | Blocked by |
|---|---|---|
| T0 | Backend, small: list every caller of `_fetch_daily_yf` / `fetch_candles` and `_candles_cache`; add a source/adjusted tag to the cache entries; `GET /api/candles/{symbol}` sends `X-Candles-Adjusted` (O4); the scanner, sectors and every other caller keep their current numbers (tests pin this). Tests for the header on a Tradier-served and a yfinance-served response | none |
| T1 | `chartLevels.ts` and `chartTargets.ts` with tests: `completedDailyBars` (today's bar excluded at any hour, a cache fetched at 10:15 and read at 17:00, weekend, non-finite rows), scale-break check (ratio below 0.6 / above 1.6; a 2:1 split and a bad tick are caught, a 3:2 split is recorded as passing), ticker pattern (`BRK.B`, `BF-B`, `^SPX` accepted; junk dropped), `priceFromMultiple` (ATR above price, 20x, null outside 0.2-5x), a D12 row for a target beyond the 5 ATR display window ("not drawn"), pivot plateaus and fewer than 11 bars, anchored clustering (a chain that must not merge), minimum zone width, 2-pivot rule, strength ordering, D11 flip (a zone that price has crossed changes name R to S and is still drawn), selection and hidden count, D12 table (up/down, inside, edge tie, zone behind price, `T == P`, no zones), D14 validation (NaN, empty, 0, negative, huge, null ATR) | none |
| T2 | `levelsStore.ts` (persist, migrate, partialize, `hydrated` guard, caps, symbol upper-casing) **and** the `StoreHydration` registration; tests: migrate and `merge` both drop bad entries (including at the current version), multiples never stored, stored targets survive an early toggle, every action is ignored before hydration, `hydrated` becomes true even when the storage read throws and `setItem` is then refused, so stored targets are not overwritten | T1 (types) |
| T3 | Primitives, `ChartLevels`, `useDailyLevels` (one fetch, cache, D13 symbol tag via `candlesSymbol`, D16 scale check, adjusted-data flag from T0, unavailable reasons), primitive tests | T0, T1, T2 |
| T4 | Levels button and `LevelsPanel` in their own files, small `ChartWorkspace` edit (button, `candlesSymbol`, mount `ChartLevels`), "+ ATR line" form, entry-price option (`entryStockPrice` for options, test with an option row and a legacy row without it), clear multiples on symbol change, component tests | T2, T3 |
| T5 | Browser check on `/chart` (daily and 1h, zoomed out, Structure on at the same time, symbol switch, split-mismatch simulated), CLAUDE.md folder/store/key lines, phase record | T4 |

## Open points for Kenneth

- **O1** ATR period: daily ATR(14). Tell me if your Monte Carlo uses another period.
- **O2** Closed: `/api/candles` returns 252 daily bars, enough for about 1 year.
- **O3** Closed: broken zones flip (D11), decided by Kenneth on 2026-12-09.
- **O4** Dividend adjustment on the yfinance fallback. Round 3 found that `_fetch_daily_yf` also feeds the scanner (`market.py:1793`) and the sectors router (`sectors.py:129`) through the same `_candles_cache`, so `auto_adjust=False` would change their numbers. **Default (decided in draft 4 hardening): do not change adjustment behaviour.** T0 adds a source tag to the cache entries (today they hold only `(rows, date)`), the candles route returns `X-Candles-Adjusted: true|false` as a response header (the body stays a plain `Candle[]`), and the Levels hook shows "levels unavailable (adjusted data)" when it is true. T0 reports its caller list before building.

## Verification the coordinator runs

`npm run typecheck`, `npm run test` in `frontend/`, then a live look at `/chart` on a dev port other than 3001. Independent plan audit (fresh subagent, `bmad-review-adversarial-general`): round 1 done (not clean), round 2 over the draft 2 fixes and the draft 3 flip change, cap three rounds per stage. Independent code audit after the last ticket, three-round cap per stage.
