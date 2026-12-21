# CHART-DRAWINGS-FUTURE (#890) — Implementation Plan

- **Phase ID:** `CHART-DRAWINGS-FUTURE` (split into **Phase A** `CHART-DRAWINGS-FUTURE-A` and **Phase B** `CHART-DRAWINGS-FUTURE-B` — approved by Kenneth 2026-12-20)
- **Tracking Issue:** `#890` (`https://github.com/Netke237/trading-assistant/issues/890`)
- **Branch:** `board/chart-drawings-future-1b9bc15f` (plan branch; Phase A and Phase B build on their own branches after ticket cutting)
- **Base:** `origin/main` at `32b11c5e` (includes merged PR #997 / `#827` `CHART-LEVELS-ATR`)
- **Door:** **two-way** (no money, no broker orders, no deleting stored data permanently, no database schema change, no messages to people, no safety rules; localStorage key `'bamendjou:drawings'` and store version `1` unchanged)
- **Ratings (after Kenneth-approved split into Phase A & Phase B, removing D8 & D9):**
  - **Phase A (`CHART-DRAWINGS-FUTURE-A`):** Tickets `D10, D1, D2, D3, D4-A` (~10–14h) → `size:L` · `complexity:4` · `P2`
  - **Phase B (`CHART-DRAWINGS-FUTURE-B`):** Tickets `D5, D6, D7, D4-B` (~8–10h) → `size:L` · `complexity:3` · `P2`
- **Decisions folded in:**
  - `#892` (closed 2026-12-17): Future drawing on all intervals (`1min`–`1W`); regular US session hours weekdays only (`09:30–16:00 America/New_York`); daily by trading day, weekly by week; drawings pinned to date/time as new candles arrive; single holiday-list file with expiry test; reach caps snapped at boundary (`1min`/`5min`/`15min`: 5 trading days, `1h`/`4h`: 20 trading days, `1D`: 1 year, `1W`: 2 years); right-edge space added only while a drawing tool or selected shape needs it.
  - `#893` (closed 2026-12-17): **D8 (cross-interval shared drawings) is OUT of scope** — built in its own later spec.
  - `#894` (open): **D9 (Fibonacci retracement, measure, parallel channel) is OUT of scope** — waits for `#894` prototype/ranking.
  - `#827` (closed): `CHART-LEVELS-ATR` is already merged on `origin/main`; D10 no longer blocks `#827`, but still extracts drawing logic from the 913-line `ChartWorkspace/index.tsx` before D1–D7 land.
  - **2026-12-20 (Kenneth in session chat):** Approved applying `R3-F1` and `R3-F2`, opening one authorized fresh plan-audit round to close the plan stage cleanly, and splitting into **Phase A** (`D10, D1, D2, D3, D4-A`) and **Phase B** (`D5, D6, D7, D4-B`).

---

## 1. Facts Verified in Code

### 1.1 Open factual checks from `#892`
1. **How `4h` bars are cut:**
   - Both `backend/app/data/market.py:581-583` (`_fetch_intraday_yf`) and `backend/app/data/ibkr.py:249-251` (`fetch_intraday_ibkr`) fetch `1h` bars and resample via `_resample_bars(bars, target_minutes=240)` (`backend/app/data/market.py:528-551`).
   - `_resample_bars` uses `df.resample("240min", origin="epoch")` — **4-hour UTC epoch-aligned buckets**: `00:00`, `04:00`, `08:00`, `12:00`, `16:00`, `20:00` UTC.
   - Regular US session (`09:30–16:00 America/New_York`) overlaps:
     - **EST (UTC−5, `14:30–21:00 UTC`):** buckets `12:00`, `16:00`, `20:00` UTC (3 buckets/session).
     - **EDT (UTC−4, `13:30–20:00 UTC`):** buckets `12:00`, `16:00` UTC (2 buckets/session; `20:00 UTC` starts at `16:00 ET`, outside `[09:30, 16:00)`).
   - Therefore D1's `4h` future slot grid emits every UTC epoch-aligned 240-min bucket `[bucketStart, bucketStart + 14400)` that overlaps `[09:30 ET, 16:00 ET)` on a trading day — matching the backend's exact bucket timestamps.
2. **Pre-market / after-hours bars on `/chart`:**
   - **Tradier** (`1min`, `5min`, `15min`, `backend/app/data/market.py:665`): sends `"session_filter": "all"`, so extended-hours bars **do appear** on `1min`/`5min`/`15min` when Tradier serves them.
   - **yfinance** (`backend/app/data/market.py:592-597`): omits `prepost` (defaults to `False`), regular session only.
   - **IBKR** (`backend/app/data/ibkr.py:218`): sends `"outsideRth": "false"`, regular session only.
   - Per `#892`, **future slots** always follow regular US session hours (`09:30–16:00 America/New_York`, weekdays, skipping holidays). Historical bars in `candles[]` are indexed directly by their actual array position, so Tradier extended-hours bars in history remain mapped 1:1 with zero distortion.

### 1.2 Time representation on `/chart`
- `backend/app/routers/chart.py` serves `candles` from `chart_cache.get_intraday` → `market.fetch_intraday_candles`.
- **All intervals** (`1min`, `5min`, `15min`, `1h`, `4h`, `daily`/`1D`, `weekly`/`1W`) emit integer **unix epoch seconds** (`int(ts.timestamp())` in `market.py:543,609,681` and `int(t / 1000)` in `ibkr.py:240`).
- `backend/app/routers/chart_drawings.py:24` enforces `DrawingPoint.time: int`.
- `frontend/lib/chartStore.ts:6` defines `Interval = '1min' | '5min' | '15min' | '1h' | '4h' | '1D' | '1W'`.

### 1.3 Verified bugs in current drawing code (root causes of Kenneth's report + persistence defect)
1. **Placement drops future clicks:** `ChartWorkspace/index.tsx:706` returns early when `param.time == null` for `trendline`, `rect`, `arrow`, `circle`, `path`; lines `663` sets `time = Number(param.time ?? 0)` (silently writing epoch `0` for `hline`, `arrow_up`, `arrow_down`, `text` clicked in empty space!).
2. **Drag-to-move stops at last candle:**
   - `ChartWorkspace/index.tsx:534`: `chart.timeScale().coordinateToTime(x)` returns `null` right of the last bar → `calcUpdatedPoints` returns `null`.
   - `ChartWorkspace/index.tsx:553`: `coordinateToTime(origX + dx)` returns `null` past the last bar → falls back to `p.time`.
   - `ChartWorkspace/index.tsx:558-561`: `toX` calls `timeToCoordinate(t)`, which returns `null` for any timestamp not in the series data.
3. **Primitives cannot render future timestamps:** Every primitive except `HorizontalLinePrimitive` (`TrendLinePrimitive`, `RectanglePrimitive`, `ArrowPrimitive`, `ArrowUpPrimitive`, `ArrowDownPrimitive`, `CirclePrimitive`, `TextPrimitive`, `PathPrimitive`) calls `chart.timeScale().timeToCoordinate(t)` directly, returning `null` for future timestamps and drawing nothing.
4. **Silent edit-loss persistence bug (`created_at` vs `createdAt`):**
   - `backend/app/routers/chart_drawings.py:44` (`DrawingIn`) **requires** `createdAt: str` (camelCase).
   - `backend/app/routers/chart_drawings.py:87` (`_row_to_dict`) **returns** `'created_at': row.created_at` (snake_case).
   - `frontend/lib/drawingStore.ts:77` (`syncFromBackend`) stores the raw server JSON with no normalization, so reloaded drawings have `createdAt === undefined`.
   - Any subsequent `updateDrawing` (move, resize, recolour, width, text edit) calls `pushDrawingToAPI(d)`, which omits `createdAt` in `JSON.stringify` → **HTTP 422** silently swallowed by `catch {}`. The edit disappears on the next page reload!
5. **High-frequency API spam during drag:** `ChartWorkspace/index.tsx:601-604` calls `updateDrawing` every 50 ms during `pointermove`, firing a `POST /chart/drawings` every 50 ms throughout a drag.
6. **Missing `circle` / `path` / opposite-corner `rect` resize handles:** `frontend/lib/chart/hitTest.ts:64-74` hardcodes `handle: 'whole'` for `circle`; `path` hardcodes `'whole'` (no vertex handles); `rect` only exposes `p0` and `p1` (2 of 4 corners).
7. **Live `tick` check in `ChartWorkspace/index.tsx:372-384`:** `msg.data.timestamp` vs `last.time` is outside drawing scope — do not touch; noted as separate issue if needed.
8. **Global `DrawingTool` union** in `DrawingToolbar/index.tsx:4-10` includes unused `'fib' | 'measure' | 'zoom'` — leave untouched (D9 deferred to `#894`).

### 1.4 `lightweight-charts` v5 API verified (`frontend/node_modules/lightweight-charts/dist/typings.d.ts`)
- `ITimeScaleApi.logicalToCoordinate(logical: Logical): Coordinate | null` (line 2925)
- `ITimeScaleApi.coordinateToLogical(x: number): Logical | null` (line 2932)
- `ITimeScaleApi.timeToCoordinate(time: HorzScaleItem): Coordinate | null` (line 2946)
- `ITimeScaleApi.coordinateToTime(x: number): HorzScaleItem | null` (line 2953)
- `HorzScaleOptions.rightOffset: number` (line 1354)
- `HorzScaleOptions.fixRightEdge: boolean` (line 1393; default `false` — `ChartPane/index.tsx:103` does not set it, so panning past the last bar is allowed).

---

## 2. Architecture & Module Layout

Keep changes minimal, layered, and auditable. No backend DB schema changes and no Zustand persistence schema changes (`useDrawingStore` stays on `'bamendjou:drawings'` v1).

| File | Responsibility | Ticket |
|---|---|---|
| `frontend/lib/chart/useChartDrawings.ts` | React hook extracted from `ChartWorkspace/index.tsx` owning drawing tool/color/selection state, preview primitive lifecycle, `syncFromBackend`, click-to-draw, pointer drag/resize, keyboard shortcuts, undo/redo, and `rightOffset` toggle | D10, D2, D3, D5, D7 |
| `frontend/lib/chart/marketHolidays.ts` | Single US full-day NYSE holiday list (`2026`, `2027`, `2028`) + helpers | D1 |
| `frontend/lib/chart/marketHolidays.test.ts` | Holiday lookup tests + expiry test (`US_MARKET_HOLIDAY_MAX_YEAR >= currentYear + 2`) | D1 |
| `frontend/lib/chart/futureTime.ts` | DST-safe `America/New_York` regular-session slot generator, reach caps, cached `futureSlots`, `logicalToTime`, `timeToLogical`, and `buildChartTimeMapper` | D1 |
| `frontend/lib/chart/futureTime.test.ts` | Exhaustive tests across all 7 intervals, weekends, holidays, DST transitions, 4h UTC buckets, caps, new-candle pinning, extended-hours history | D1 |
| `frontend/lib/chart/drawingGeometry.ts` | Pure point-update helpers for drag/resize (shared clamped `deltaLogical` for whole-body moves, `p0`/`p1`/`c01`/`c10`/`vertex:<i>` updates, duplicate offset) | D3, D6, D5 |
| `frontend/lib/chart/drawingGeometry.test.ts` | Unit tests for move, cap-clamping without squashing, resize handles, duplicate offset | D3, D6, D5 |
| `frontend/lib/chart/drawingHistory.ts` | Pure bounded in-memory undo/redo stack (50 entries, session-only, cleared on symbol/interval change) | D7 |
| `frontend/lib/chart/drawingHistory.test.ts` | Unit tests for create/delete/update/clearAll undo & redo, cap eviction | D7 |
| `frontend/lib/drawingStore.ts` | Normalize `created_at` → `createdAt` in `syncFromBackend`; optional `{ persist?: boolean }` on `updateDrawing` (defaults `true`) so drags don't POST every 50 ms; per-`id` mutation queue (`pendingById: Map<string, Promise<void>>`) + monotonic per-`id` counter (`mutationSeqById: Map<string, number>`) with `syncFromBackend` coordination | D3 (Phase A) |
| `frontend/lib/drawingStore.test.ts` | Add regression tests for `created_at` normalization, `persist: false`, per-`id` `DELETE`→`POST` serialization, error isolation, and `syncFromBackend` awaiting/seq-guarding mutations | D3 (Phase A) |
| `frontend/lib/chartPrimitives/*.ts` | Optional `toX?: (time: number) => number | null` injected by `DrawingOverlays` so primitives draw future coordinates without whitespace series pollution | D2 |
| `frontend/lib/chartPrimitives/SelectionPrimitive.ts` | Dedicated selection overlay drawing handle dots (`p0`/`p1`, 4 `rect` corners, `circle` center + perimeter handle + dashed radius, `path` vertices, `hline` highlight, marker/text box outline) without mutating persisted `Drawing` | D5, D6 |
| `frontend/components/organisms/DrawingOverlays/index.tsx` | Accept optional `toX` and `selectedId`; pass `toX` to all primitives; mount/update `SelectionPrimitive` | D2, D5, D6 |
| `frontend/lib/chart/hitTest.ts` | Add `'c01' \| 'c10' \| 'vertex:${number}'` handles; `circle` perimeter handle `'p1'`; `path` vertex handles; `rect` opposite corners | D6 |
| `frontend/components/molecules/DrawingEditBar/index.tsx` + `.module.css` | Floating edit bar inside `.mainPane` (colour, thickness 1–4, edit text for `text`, duplicate, delete) following `CODING_STANDARDS.md` CSS Module rules | D5 |
| `frontend/components/organisms/ChartWorkspace/index.tsx` | Slimmed caller wiring `useChartDrawings`, `DrawingEditBar`, `DrawingOverlays` | D10, D5 |

**Why `toX`/`toTime` logical-index mapping instead of whitespace series:**
- Adding whitespace points to `ChartPane` would inject up to 1,950 fake future timestamps (`1min` × 5 days × 390), affecting `fitContent()`, `scrollToRealTime()`, and crosshair handlers.
- Logical-index mapping keeps `ChartPane`'s series data untouched, supports every interval including `1min` and `1W` in <2 ms with an `O(log N)` cached slot array, and still renders existing future drawings even after switching away from a drawing tool (when `rightOffset` collapses back to `0`).

---

## 3. Phases & Tickets (Build Order & Dependencies)

```text
Phase A — CHART-DRAWINGS-FUTURE-A (draw, move & resize in empty area + persistence fix)
D10 (extract hook)
 └──► D1 (holiday list + futureTime math)
       └──► D2 (place drawings in empty area + primitive toX + rightOffset)
             └──► D3 (move/resize in empty area + createdAt fix + persist:false drag + R3-F1/R3-F2)
                   └──► D4-A (browser check on 1D + intraday for Phase A)

Phase B — CHART-DRAWINGS-FUTURE-B (select, edit bar, handles & undo/redo; blocked by Phase A)
D5 (click-to-select + DrawingEditBar + duplicate)
 ├──► D6 (circle/path/rect-corner handles + SelectionPrimitive)
 └──► D7 (Delete key + undo/redo stack)
       └──► D4-B (browser check on 1D + intraday for Phase B)
```

### Ticket D10 — Extract drawing logic out of `ChartWorkspace/index.tsx`
- **Scope:** Move lines 156–159, 165, 192, 194, 196–216, 257–266, 273–276, 525–775, and the `TextInputPopover` save/cancel logic into `frontend/lib/chart/useChartDrawings.ts`.
- **Behaviour:** **Strictly unchanged.** Do not fix `created_at`, `param.time == null`, or add selection/undo here.
- **Interface:** Returns `{ drawingTool, setDrawingTool, drawingColor, setDrawingColor, textDraft, saveTextDraft, cancelTextDraft, clearDrawings, filteredDrawings }`. Accepts `{ chartApi, mainSeries, symbol, interval, onToolPopover }`.
- **Tests:** Existing `ChartWorkspace.levels.test.tsx`, `drawingStore.test.ts`, `hitTest.test.ts`, `primitives.test.ts` all pass unchanged; `npm run typecheck` clean.
- **Ratings:** `size:S` · `complexity:2` · `P2`.

### Ticket D1 — US market holidays + pure future-time slot mapping
- **Scope:**
  1. `frontend/lib/chart/marketHolidays.ts`: full-day observed NYSE holidays for `2026`, `2027`, `2028` (exact match verified against `backend/app/services/history_gap_detector.py:get_nyse_holidays_for_year`):
     - **2026:** `01-01`, `01-19`, `02-16`, `04-03`, `05-25`, `06-19`, `07-03`, `09-07`, `11-26`, `12-25`
     - **2027:** `01-01`, `01-18`, `02-15`, `03-26`, `05-31`, `06-18`, `07-05`, `09-06`, `11-25`, `12-24`
     - **2028:** `01-17`, `02-21`, `04-14`, `05-29`, `06-19`, `07-04`, `09-04`, `11-23`, `12-25` *(no Jan 1 holiday: 2028-01-01 is Saturday; NYSE Rule 7.2)*
     - Early-close half days are intentionally omitted (matches `market_session.py`).
     - Export `US_MARKET_HOLIDAYS`, `US_MARKET_HOLIDAY_MAX_YEAR = 2028`, `isUsMarketHoliday(ymd)`, `isUsTradingDay(ymd)`.
     - **Expiry test:** `US_MARKET_HOLIDAY_MAX_YEAR >= new Date().getUTCFullYear() + 2` (covers the 2-year `1W` reach cap even in late December).
  2. `frontend/lib/chart/futureTime.ts`:
     - DST-safe NY helpers using `Intl.DateTimeFormat` with `timeZone: 'America/New_York'` (`unixToNyParts`, `nyWallToUnix`) for **intraday** intervals (`1min`, `5min`, `15min`, `1h`, `4h`), plus **UTC** helpers (`utcDateKey`, `utcIsoWeekKey`, `utcDateParts`, `utcWallToUnix`) for **`1D` and `1W`**.
     - Why UTC for `1D` and `1W` (**Plan Audit R1-F1**): `yfinance` returns timezone-naive midnight indexes for `1d`/`1wk`, which `market.py:609` turns into `00:00 UTC` (e.g. Fri `2026-12-18T00:00:00Z` = NY Thu `19:00 EST`; Mon `2026-12-21T00:00:00Z` = NY Sun `2026-W50`). All four timestamp conventions noted in `market_session.py:247` (`00:00 UTC`, `00:00 ET`, `09:30 ET`, `16:00 ET`) share the exact same **UTC calendar date** and **UTC ISO week**, so keying `1D`/`1W` in UTC aligns both holidays and future bars with every feed.
     - `FUTURE_REACH_CAPS`:
       - `'1min' | '5min' | '15min'`: `5` trading days
       - `'1h' | '4h'`: `20` trading days
       - `'1D'`: `1` calendar year from last bar's UTC date
       - `'1W'`: `2` calendar years from last bar's UTC date
     - Slot rules strictly after `lastBarTime`:
       - `1min`/`5min`/`15min`: step `60`/`300`/`900` s inside `[09:30, 16:00)` ET on trading days (last slot starts at `15:59`/`15:55`/`15:45` ET).
       - `1h`: trading-day slots at `09:30, 10:30, 11:30, 12:30, 13:30, 14:30, 15:30` ET strictly after `lastBarTime`.
       - `4h`: UTC epoch-aligned 240-min buckets (`bucket % 14400 === 0`) strictly after `lastBarTime` whose `[bucket, bucket + 14400)` overlaps `[09:30 ET, 16:00 ET)` on a trading day (`12:00`, `16:00` UTC in EDT; `12:00`, `16:00`, `20:00` UTC in EST).
       - `1D`: one slot per US trading day strictly after `utcDateKey(lastBarTime)`, preserving the last bar's **UTC** hour/minute (e.g. `00:00 UTC` for `yfinance` bars; never shifted into NY evening).
       - `1W`: one slot per week (+7 calendar days in UTC from `lastBarTime`, preserving UTC hour/minute, skipping duplicates) up to +2 calendar years.
     - Cache `buildFutureSlots(lastBarTime, interval)` keyed by `${interval}:${lastBarTime}` (bounded LRU, e.g. 16 entries). Max size is 1,950 numbers (`1min` × 5 × 390).
     - `logicalToTime(logical, candleTimes, interval)`:
       - Returns `null` if `candleTimes.length === 0` or `Math.round(logical) < 0`.
       - For `0 <= idx < candleTimes.length`: returns `candleTimes[idx]`.
       - For `idx >= candleTimes.length`: returns `futureSlots[Math.min(idx - candleTimes.length, futureSlots.length - 1)]` (snaps to cap per `#892`).
     - `timeToLogical(time, candleTimes, interval)`:
       - Returns `null` if `candleTimes.length === 0`.
       - Exact binary search in `candleTimes` first; for `'1D'` match by **UTC** `YYYY-MM-DD` (`utcDateKey`), for `'1W'` match by **UTC** ISO week `YYYY-Www` (`utcIsoWeekKey`).
       - If `time > lastBarTime`: search `futureSlots` (exact, or UTC date/ISO week for `1D`/`1W`; for intraday, nearest slot within `< stepSeconds` so real bars arriving with minor second skew stay pinned without crossing a weekend/session gap) → `candleTimes.length + futureIdx`.
       - **Important:** When a future bar arrives in `candleTimes`, step 1 finds it inside `candleTimes` directly — drawings stay pinned to date/time, not bar offset.
       - Never silently returns `0` for an unresolvable time — returns `null`.
       - **Gap/out-of-cap handling:** if `time` exceeds the last future slot, clamp to `candleTimes.length + futureSlots.length - 1` ONLY when rendering? No — returning `null` for truly unresolvable past-gap times avoids stacking unrelated drawings on one bar; for `time > lastFutureSlot`, return `null` (cannot happen for drawings placed through the cap, and prevents silent misplacement).
     - `buildChartTimeMapper(timeScale, candleTimes, interval)` returning `{ toX(time), toTime(x), toLogical(time), logicalToTime(logical) }`:
       - `toX(t)`: calls `timeScale.timeToCoordinate(t as Time)`; if `null`, calls `timeToLogical(t, candleTimes, interval)` and `timeScale.logicalToCoordinate(logical as Logical)`.
       - `toTime(x)`: calls `timeScale.coordinateToTime(x)`; if `null`, calls `timeScale.coordinateToLogical(x)` and `logicalToTime(Math.round(logical), candleTimes, interval)`.
- **Guards / Edge cases to test (red-before-green):**
  - Empty `candleTimes` → returns `null`.
  - Unsorted/duplicate timestamps handled safely (last bar = max/final sorted element — assume WS candles are ascending, assert/guard against non-ascending or handle `lastBarTime = candleTimes[candleTimes.length - 1]`).
  - Friday `16:00` ET → next `15min` slot is Monday `09:30` ET (or Tuesday `09:30` ET across MLK/Presidents/Memorial/Labor Day!).
  - `1D` `00:00 UTC` timestamps: Fri `2026-12-18T00:00:00Z` → next slot is Mon `2026-12-21T00:00:00Z` (not Sat); Wed `2026-11-25T00:00:00Z` → next slot skips Thanksgiving `2026-11-26` to Fri `2026-11-27T00:00:00Z` (matching real `yfinance` bars!).
  - `1W` `00:00 UTC` timestamps: Mon `2026-12-21T00:00:00Z` and Mon `2026-12-21T09:30:00-05:00` both map to UTC ISO week `2026-W52`.
  - Spring-forward (`2026-03-08`, EST → EDT) and fall-back (`2026-11-01`, EDT → EST) preserve `09:30–16:00` ET wall-clock hours and exact UTC `4h` bucket overlap (2 buckets in EDT, 3 in EST).
  - Click beyond reach cap snaps to last slot for every interval.
  - New candle arrival keeps a future drawing pinned to its original date/time at its new bar index.
  - Extended-hours bars in `candleTimes` map 1:1 to their real indices while future slots follow RTH.
  - Holiday list expiry test passes for `2026–2028` and fails if `maxYear < currentYear + 2`.
- **Ratings:** `size:M` · `complexity:4` · `P2`.

### Ticket D2 — Place all drawing tools in empty future area + primitive `toX` + conditional `rightOffset`
- **Scope:**
  - Add optional `toX?: (time: number) => number | null` constructor parameter (defaulting to `timeScale.timeToCoordinate`) to:
    `TrendLinePrimitive`, `RectanglePrimitive`, `ArrowPrimitive`, `ArrowUpPrimitive`, `ArrowDownPrimitive`, `CirclePrimitive`, `TextPrimitive`, `PathPrimitive`.
    *(Note: `HorizontalLinePrimitive` spans the full pane width and needs no `toX`.)*
  - `DrawingOverlays`: accept `toX?: (time: number) => number | null` and pass it into `makePrimitive`. Keep `toX` stable via a ref wrapper in `useChartDrawings` so primitives always read the latest `candleTimes` and `interval` without detaching/re-attaching on every live tick!
  - `useChartDrawings`:
    - Pass `candles` (specifically `candleTimes: number[]` memoized) into `useChartDrawings`.
    - Replace `Number(param.time ?? 0)` and the `if (... && param.time == null) return;` guard with `const time = mapper.toTime(param.point.x); if (time == null) return;` for **all drawing tools** (`hline`, `arrow_up`, `arrow_down`, `text`, `trendline`, `rect`, `arrow`, `circle`, `path`).
    - For `'alert'` and `'buy'`, keep existing `param.time` handling untouched (only drawing tools place in the future; do not pass `null` into order/alert popovers unless safe).
    - Preview cursor snaps to `snappedX = mapper.toX(snappedTime) ?? param.point.x` so the rubber-band preview stops visibly at the reach cap.
    - **Conditional right-edge space (`#892` item 6):**
      - `needsRightSpace = DRAWING_PLACEMENT_TOOLS.has(drawingTool) || selectedId != null` where `DRAWING_PLACEMENT_TOOLS = new Set(['trendline', 'hline', 'rect', 'arrow', 'arrow_up', 'arrow_down', 'circle', 'path', 'text'])`.
      - When `needsRightSpace` transitions `false → true`, save current `rightOffset` (default `0`) and apply `chart.timeScale().applyOptions({ rightOffset: 20 })`.
      - When `needsRightSpace` transitions `true → false`, restore saved `rightOffset`.
      - Does NOT touch `fixRightEdge` (remains `false`), so users can pan arbitrarily further right up to the reach cap.
- **Note on `path` commit on unmount/tool-switch:** Keep existing `useEffect` cleanup commit for `pendingPtsRef.current.length >= 2` (and verify switching away doesn't drop a future-placed path!). Track `activeKeyRef.current = `${symbol}:${interval}`` updated **synchronously during render** so the cleanup can tell whether it fired from a tool switch on the same chart vs a `(symbol, interval)` change (used by D7 to prevent cross-symbol undo pollution — **Plan Audit R1-F4**).
- **Tests:**
  - Primitive tests verify custom `toX` is used when provided and fallback to `timeToCoordinate` when omitted.
  - Hook/unit test verifies clicking right of the last candle (where `param.time == null` and `coordinateToLogical` returns a future index) creates a drawing with the expected future timestamp, never epoch `0`.
  - Verify `rightOffset` applies only when a drawing tool is active (and later in D5 when a shape is selected) and resets when switching back to `cursor` with no selection.
- **Ratings:** `size:M` · `complexity:3` · `P2`.

### Ticket D3 — Move & resize into the empty area + fix `created_at` persistence bug + drag commit hygiene
- **Scope:**
  1. **`frontend/lib/drawingStore.ts`:**
     - Add `normalizeServerDrawing` in `syncFromBackend` so `created_at` returned by `backend/app/routers/chart_drawings.py:87` is mapped to `createdAt` (`raw.createdAt ?? raw.created_at ?? ''`).
     - Add optional `opts?: { persist?: boolean }` to `updateDrawing(id, patch, opts)` (default `{ persist: true }`). When `persist === false`, update Zustand state without POSTing.
     - **Per-ID mutation serialization & `syncFromBackend` coordination (`Plan Audit R1-F3, R2-F2, R3-F2`):** Moved into D3 so both Phase A drags and Phase B undo/redo are protected.
       - Maintain module-level `pendingById = new Map<string, Promise<void>>()` and monotonic `mutationSeqById = new Map<string, number>()`.
       - `enqueueMutation(id, fn)`: synchronously increment `mutationSeqById.set(id, (mutationSeqById.get(id) ?? 0) + 1)`; chain `const tail = (pendingById.get(id) ?? Promise.resolve()).catch(() => {}).then(fn); pendingById.set(id, tail); void tail.finally(() => { if (pendingById.get(id) === tail) pendingById.delete(id); });`. Errors never stall later mutations for that `id`, and the map entry remains until the newest tail settles. Do **not** rely on `POST` upsert idempotency to order a concurrent `DELETE`.
       - In `syncFromBackend`: (1) await all currently queued mutations via `await Promise.allSettled([...pendingById.values()])`; (2) **immediately before issuing `fetch(GET)`**, snapshot `const inFlightBeforeGet = new Set(pendingById.keys())` and `const seqBeforeGet = new Map(mutationSeqById)`; (3) after `await res.json()`, preserve local state (keep local drawing if present; do **not** resurrect it from `serverDrawings` if deleted locally; do **not** overwrite it if present locally) for any `id` where `inFlightBeforeGet.has(id) || (mutationSeqById.get(id) ?? 0) !== (seqBeforeGet.get(id) ?? 0)`. Only merge `serverDrawings` for IDs unaffected before and during the `GET`.
  2. **`frontend/lib/chart/drawingGeometry.ts`:**
     - `shiftDrawingPointsByLogicalDelta(points, deltaLogical, candleTimes, interval)`:
       - Computes each point's starting logical index via `timeToLogical`.
       - Computes `minLogical = Math.min(...starts)`, `maxLogical = Math.max(...starts)`, `maxAllowed = candleTimes.length + futureSlots.length - 1`.
       - Clamps `deltaLogical` to `[-minLogical, maxAllowed - maxLogical]` so moving a multi-point shape against the right reach cap **preserves its bar width instead of squashing it**.
       - Maps each shifted logical index back to unix time via `logicalToTime`.
       - If any point cannot resolve its starting logical index (returns `null`), returns `null` (fail closed, never corrupts points).
     - `updateDrawingHandlePoint(startDrawing, handle, targetTime, targetPrice, priceDelta)`:
       - Handles `'p0'`, `'p1'`, `'c01'` (`p0.time = targetTime`, `p1.price = targetPrice`), `'c10'` (`p1.time = targetTime`, `p0.price = targetPrice`), `'vertex:<i>'` (updates `points[i]`), `'whole'` (`hline` shifts price only; callers use `shiftDrawingPointsByLogicalDelta` for others).
  3. **`frontend/lib/chart/useChartDrawings.ts`:**
     - Update drag `toX` and hit-test `toX` (including eraser!) to use `mapper.toX`.
     - Replace `coordinateToTime` in `calcUpdatedPoints` with `mapper.toTime` + `shiftDrawingPointsByLogicalDelta`.
     - On `pointerdown` (**Plan Audit R2-F1, R3-F1**): **guard before resetting `wasDragRef.current`:** return immediately if `e.button !== 0` (non-primary button, e.g. right-click) or if `dragRef.current != null` (active drag already in progress, e.g. second touch). Record `pointerId: e.pointerId` on `DragState`. Attach `pointermove`/`pointerup`/`pointercancel` listeners on `window` for the active drag (removed in `onPointerUp`/`onPointerCancel`/cleanup) so releasing the pointer outside the chart pane still ends the drag and commits or restores.
     - On `pointermove` (**Plan Audit R2-F3, R3-F1**): ignore events when `drag == null || e.pointerId !== drag.pointerId`. Update `wasDragRef.current = true` once `Math.hypot(x - drag.startX, y - drag.startY) > 4`. **Return immediately while `!wasDragRef.current`** so a 1–4px click jitter never moves a shape or writes `lastValidPoints`. Once `wasDragRef.current === true`, call `updateDrawing(id, { points }, { persist: false })` and save `drag.lastValidPoints = points` on `dragRef.current` (smooth 60fps local preview, zero API spam).
     - On `pointerup` (**Plan Audit R1-F2, R2-F3, R3-F1**): ignore events when `drag == null || e.pointerId !== drag.pointerId`. Remove `window` drag listeners, re-enable scroll/scale, and clear `dragRef.current`. **If `!wasDragRef.current`, return immediately without calling `updateDrawing` or pushing an undo entry** (`startDrawing.points` stays untouched). Otherwise resolve `const finalPoints = calcUpdatedPoints(...) ?? drag.lastValidPoints`. If `finalPoints != null`, commit with `updateDrawing(id, { points: finalPoints }, { persist: true })` (1 POST) and (in D7) record one undo entry `startDrawing -> finalPoints`. If `finalPoints == null`, restore `drag.startDrawing.points` with `{ persist: false }` so `localStorage` and the backend DB never diverge.
     - On `pointercancel` (**Plan Audit R3-F1**): ignore events when `drag == null || e.pointerId !== drag.pointerId`. Remove `window` drag listeners, restore `drag.startDrawing.points` with `{ persist: false }` (only if `wasDragRef.current`), re-enable scroll/scale, and clear `dragRef.current`.
     - On drag `useEffect` cleanup (**Plan Audit R2-F1**): remove any active `window` drag listeners, and if `dragRef.current != null && wasDragRef.current`, restore `dragRef.current.startDrawing.points` with `{ persist: false }` before setting `dragRef.current = null` so mid-drag symbol/tool/chart-type switches or unmounts never leave unpersisted coordinates in `localStorage`.
- **Tests:**
  - `drawingStore.test.ts`: `syncFromBackend` maps `created_at` → `createdAt`; subsequent `updateDrawing` POSTs valid `createdAt`; `persist: false` updates local state without calling `fetch`; calling `removeDrawing('d1')` followed immediately by `addDrawing(d1)` while the `DELETE` fetch promise is unresolved does **not** issue the `POST` until the `DELETE` settles; a rejected first request does not stall the second; `syncFromBackend` awaits queued mutations before `GET`, does not resurrect a locally deleted `id`, and does not overwrite a locally edited `id` for mutations in flight at `GET` **or** mutations that both started and settled between `GET` send and `res.json()` (`R2-F2`, `R3-F2`).
  - Drag `pointerup` fallback test: releasing outside valid bounds after a valid `pointermove` (`> 4px`) persists `lastValidPoints` to backend (or restores `startDrawing.points` if no valid move occurred) so `localStorage` and DB stay in sync.
  - Non-drag click jitter test (`R2-F3`): pointerdown + 3px pointermove + pointerup leaves `startDrawing.points` untouched with zero `updateDrawing` calls and zero `POST`s.
  - Mid-drag cleanup & release-outside-pane tests (`R2-F1`): `pointerup` dispatched on `window` commits/restores the drag; unmounting or changing tool/symbol mid-drag after a `> 4px` `pointermove` restores `startDrawing.points` with `{ persist: false }`.
  - Multi-pointer / right-click mid-drag test (`R3-F1`): while dragging drawing `A` (`pointerId=1`, `button=0`, moved `> 4px`), a right-click `pointerdown` (`button=2`), a second touch `pointerdown` (`pointerId=2`), or a `pointerup` from `pointerId=2` is ignored — `dragRef.current` stays `A`, `wasDragRef.current` stays `true`, and `pointerId=1`'s `pointerup` commits cleanly.
  - `drawingGeometry.test.ts`: dragging a 5-bar rect across the last candle lands on valid future session timestamps; dragging against the reach cap clamps `deltaLogical` without collapsing width; `hline` drag updates price only.
  - `hitTest` integration with `mapper.toX` finds a future drawing so it can be dragged back onto historical bars.
- **Ratings:** `size:M` · `complexity:4` · `P2`.

### Ticket D5 — Click-to-select + floating `DrawingEditBar` (colour, thickness, edit text, duplicate, delete)
- **Scope:**
  1. Selection state `selectedId: string | null` in `useChartDrawings`:
     - In `'cursor'` mode, clicking a drawing (pointer moved `<= 4px`) selects it. Clicking empty space clears `selectedId`.
     - Switching away from `'cursor'`, changing `symbol` or `interval`, or deleting the selected drawing clears `selectedId`.
     - For `'text'` drawings in `'cursor'` mode: single-click selects it (edit bar provides "Edit" button); double-click opens `TextInputPopover`. (Clicking an existing `'text'` drawing while using the `'text'` tool still opens `TextInputPopover` immediately.)
     - `needsRightSpace` includes `selectedId != null` (`#892` item 6).
  2. `frontend/components/molecules/DrawingEditBar/index.tsx` + `DrawingEditBar.module.css`:
     - Rendered inside `.mainPane` (top-center, `position: absolute; top: 8px; left: 50%; transform: translateX(-50%); z-index: 20`) when `selectedDrawing != null`.
     - Follows `CODING_STANDARDS.md`: CSS Modules only, `border: 1px solid var(--border-subtle)`, no box-shadow, `weight={400}` on labels, theme tokens (`--bg-surface`, `--bg-surface-2`, `--text-primary`, `--text-secondary`, `--border-subtle`, `--reject`).
     - Controls:
       - Colour picker (`<input type="color">`) → calls `updateDrawing(id, { color })` (and records undo in D7).
       - Thickness selector (`1`, `2`, `3`, `4`) → calls `updateDrawing(id, { width })` (backend `DrawingIn.width: int` and DB column `width` already support integers!).
       - "Edit" button (shown only when `selected.kind === 'text'`) → opens `TextInputPopover`.
       - "Duplicate" button → calls `duplicateDrawing(selected)` using `buildDuplicateDrawing` helper in `drawingGeometry.ts` (new `rid()`, copies `kind`/`color`/`width`/`text`, shifts `+1` logical slot if within cap else `-1`, or slight price offset for `hline`, new `createdAt`). Selects the duplicate.
       - "Delete" button → calls `removeDrawing(id)` (recorded in undo in D7), clears `selectedId`.
  3. Selection highlight via `SelectionPrimitive` (minimal outline/glow in D5; full interactive handle dots completed in D6 — or build `SelectionPrimitive` here for selected visual feedback and extend handle dots in D6).
- **Tests:**
  - `DrawingEditBar.test.tsx`: renders colour/thickness/duplicate/delete; hides "Edit" for non-text and shows it for `text`; triggers callbacks with exact values.
  - `drawingGeometry.test.ts`: `buildDuplicateDrawing` preserves attributes, creates distinct id, shifts +1 slot when room exists, shifts -1 (or keeps time + shifts price) at the cap, and shifts price only for `hline`.
- **Ratings:** `size:M` · `complexity:3` · `P2`.

### Ticket D6 — Resize handles for `circle`, `path`, and all 4 `rect` corners + `SelectionPrimitive`
- **Scope:**
  1. `frontend/lib/chart/hitTest.ts`:
     - Extend `Handle = 'p0' | 'p1' | 'c01' | 'c10' | `vertex:${number}` | 'whole' | null`.
     - `circle`: check `near(x1, y1)` **first** → `{ hit: true, handle: 'p1' }` (resizes radius while keeping `p0` centre fixed); otherwise `dist <= radius + tol` → `{ hit: true, handle: 'whole' }`.
     - `rect`: check `p0`, `p1`, opposite corners `(x0, y1)` → `'c01'`, `(x1, y0)` → `'c10'`, then borders → `'whole'`.
     - `path`: check every vertex `i` (`near(vx, vy)`) **first** → `{ hit: true, handle: `vertex:${i}` }`, then segment distance → `'whole'`.
  2. `frontend/lib/chartPrimitives/SelectionPrimitive.ts`:
     - Renders selection chrome using injected `toX` + `series.priceToCoordinate`:
       - `trendline`, `arrow`: handle dots at `p0`, `p1`.
       - `rect`: handle dots at all 4 corners.
       - `circle`: small centre dot (`p0`), larger resize handle dot (`p1`), dashed radius line between them.
       - `path`: handle dots at every vertex.
       - `hline`: subtle dashed highlight line.
       - `text`, `arrow_up`, `arrow_down`: subtle dashed bounding rectangle matching `hitTestDrawing` geometry.
     - Attached/detached cleanly in `DrawingOverlays` keyed on `selectedDrawing` (never mutates persisted `Drawing`).
  3. Wire `'c01'`, `'c10'`, `'vertex:<i>'` and `circle` `'p1'` through `updateDrawingHandlePoint` in `useChartDrawings`.
- **Tests:**
  - `hitTest.test.ts`: circle perimeter handle returns `'p1'`, circle interior returns `'whole'`, rect opposite corners return `'c01'`/`'c10'`, path vertices return `'vertex:0'`, `'vertex:1'`, `'vertex:2'`, degenerate shapes stay safe.
  - `drawingGeometry.test.ts`: dragging `c01` moves `p0.time` and `p1.price` only; dragging `c10` moves `p1.time` and `p0.price` only; dragging `vertex:1` updates only `points[1]`; dragging circle `p1` updates perimeter only while keeping `p0` centre unchanged.
  - `SelectionPrimitive` unit test: `update()` calls `requestUpdate()`, `update(null)` clears views without throwing.
- **Ratings:** `size:S` · `complexity:2` · `P2`.

### Ticket D7 — Delete key, Undo and Redo (session-scoped, in-memory)
- **Scope:**
  1. `frontend/lib/chart/drawingHistory.ts`:
     - Pure immutable reducer/helpers, capped at `MAX_HISTORY = 50`:
       - `type HistoryEntry = { kind: 'create'; drawing: Drawing } | { kind: 'delete'; drawing: Drawing } | { kind: 'update'; before: Drawing; after: Drawing } | { kind: 'clear'; drawings: Drawing[] }`
       - `pushHistory(state, entry)`, `undoHistory(state)`, `redoHistory(state)`, `EMPTY_HISTORY`.
       - Pushing a new entry clears `future` (standard undo/redo semantics).
  2. Wire into `useChartDrawings`:
     - Clear history stack when `symbol` or `interval` changes (prevents cross-symbol undo surprises).
     - Record:
       - `create` on new drawing placement and duplicate. For the `path` `useEffect` cleanup commit (**Plan Audit R1-F4**), push the `create` entry **only** if `activeKeyRef.current === capturedKey` (i.e. a tool switch on the same `(symbol, interval)`, never a `symbol`/`interval` change or unmount).
       - `delete` on edit-bar Delete, Delete/Backspace key, and eraser click.
       - `update` on drag/resize `pointerup` (only when `points` actually changed from `startDrawing`, using `finalPoints` including `lastValidPoints` fallback), colour change, thickness change, and text edit.
       - `clear` on Clear All (only when non-empty).
     - Apply undo/redo via existing store actions (serialized per ID by D3's `enqueueMutation` + `mutationSeqById` in `drawingStore.ts`):
       - undo `create` / redo `delete` / redo `clear` → `removeDrawing(id)` (for each id).
       - undo `delete` / redo `create` / undo `clear` → `addDrawing(drawing)` (enqueued after any in-flight `DELETE` for that `id`).
       - undo `update` → `updateDrawing(before.id, before)`.
       - redo `update` → `updateDrawing(after.id, after)`.
     - **Important:** Undo/redo replay must NOT push a new history entry!
     - **Keyboard listener** on `window` (`keydown`):
       - Ignore when `textDraft != null`, or when `e.target` is `input`, `textarea`, `select`, or `isContentEditable`.
       - `Delete` / `Backspace` (when `selectedId != null`): delete selected drawing (push `delete` entry), clear `selectedId`, `e.preventDefault()`.
       - `(e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === 'z'`: undo, `e.preventDefault()`.
       - `((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === 'z') || (e.ctrlKey && e.key.toLowerCase() === 'y')`: redo, `e.preventDefault()`.
       - `Escape`: cancel pending `path` (existing behaviour) else clear `selectedId`.
  3. **No persistence change:** `useDrawingStore` remains `version: 1`, key `'bamendjou:drawings'`.
- **Tests:**
  - `drawingHistory.test.ts`: create/delete/update/clearAll undo & redo; new push clears redo stack; cap of 50 evicts oldest entries.
  - Cross-symbol cleanup test: switching `symbol` while a 2-point `path` is pending commits the `path` to the old symbol without pushing a `create` entry onto the new symbol's undo stack.
  - Keyboard guard test: typing `Backspace` inside an `<input>` or while `TextInputPopover` is open does NOT delete the selected drawing.
- **Ratings:** `size:S` · `complexity:2` · `P2`.

### Ticket D4-A — Browser verification for Phase A (`1D` + intraday)
- **Scope:** Run Playwright against desktop `/chart` and verify:
  1. Place `rect`, `trendline`, `circle`, `arrow`, `path`, `text`, `hline` in the empty area right of the last candle on both `1D` and an intraday interval (`1h` or `15min`).
  2. Click beyond the reach cap and verify it snaps to the cap.
  3. Right-edge space appears while a drawing tool is active and collapses on `cursor`.
  4. Drag-move and resize a shape into the empty area; reload page and confirm the updated position persists (`created_at` → `createdAt` fix verified live).
  5. Confirm `CHART-LEVELS-ATR` zones/ATR lines render unaffected.
- **Evidence:** Screenshots saved and attached/linked in Phase A PR body (`pr-evidence` CI check).
- **Ratings:** `size:XS` · `complexity:2` · `P2`.

### Ticket D4-B — Browser verification for Phase B (`1D` + intraday)
- **Scope:** Run Playwright against desktop `/chart` and verify:
  1. Click-to-select opens `DrawingEditBar`; test colour change, thickness `1`→`3`, edit text, duplicate, delete; confirm right-edge space appears while selected and collapses on deselect.
  2. Resize `circle` via perimeter handle, `path` via vertex handle, `rect` via opposite corner; reload and confirm edits persist.
  3. Press `Delete`, `Ctrl+Z`, `Ctrl+Shift+Z`, and undo after `Clear all`.
- **Evidence:** Screenshots saved and attached/linked in Phase B PR body (`pr-evidence` CI check).
- **Ratings:** `size:XS` · `complexity:2` · `P2`.

---

## 4. Risks & Mitigations

| Risk | Mitigation |
|---|---|
| `lightweight-charts` v5 `logicalToCoordinate` returns `null` if called before series has data or during series swap (`chartType` change) | Check `candleTimes.length === 0` and return `null`; guard with `try/catch` only if chart disposed on unmount. |
| Drawings placed on future `1D` / `1W` slots vs slightly different provider timestamps (`00:00 UTC`, `00:00 ET`, `09:30 ET`, `16:00 ET`) | Key `1D` by **UTC** `YYYY-MM-DD` and `1W` by **UTC** ISO week `YYYY-Www` in `timeToLogical`, and generate future `1D`/`1W` slots in UTC (matches `yfinance` naive-midnight timestamps converted to `00:00 UTC` by `market.py:609`). |
| Moving a multi-point shape against the reach cap could flatten its width | Shift all points by a single clamped `deltaLogical` in `shiftDrawingPointsByLogicalDelta`. |
| `created_at` vs `createdAt` silently drops edits after reload | Normalize in `syncFromBackend` (Ticket D3) + regression test + reload check in D4. |
| Undo of `clearAll` or `delete` races with an in-flight `DELETE` or `syncFromBackend` | Serialize `POST`/`DELETE` per `drawing.id` via error-isolated `pendingById` promise queue + monotonic `mutationSeqById` counter in `drawingStore.ts`; `syncFromBackend` awaits `pendingById` before `GET`, snapshots `inFlightBeforeGet` + `seqBeforeGet` immediately before `fetch(GET)`, and preserves local state for any ID affected before or during `GET` (Ticket D3, Phase A — `R1-F3`, `R2-F2`, `R3-F2`). |
| `path` cleanup commit on symbol switch pollutes new symbol's undo stack | Update `activeKeyRef.current = `${symbol}:${interval}`` during render and skip history push when `activeKeyRef.current !== capturedKey` (Ticket D2/D7). |
| `pointerup` outside chart pane, mid-drag cleanup, accidental right-click/second touch, or `pointerup` returning `null` leaves `localStorage` ≠ DB | Guard `onPointerDown` (`e.button !== 0` or `dragRef.current != null`), track `pointerId` + `lastValidPoints` on `DragState`, ignore events from other pointers, bind active drag `pointermove`/`pointerup`/`pointercancel` listeners on `window`, gate mutations/commits on `wasDragRef.current === true`, commit `lastValidPoints` with `persist: true` on `pointerup` (else restore `startDrawing.points`), and restore `startDrawing.points` in drag effect cleanup when `dragRef.current != null && wasDragRef.current` (Ticket D3, Phase A — `R1-F2`, `R2-F1`, `R2-F3`, `R3-F1`). |
| Holiday list goes stale before `1W` 2-year cap expires | Include `2026–2028` verified against `history_gap_detector.py` + automated test failing when `US_MARKET_HOLIDAY_MAX_YEAR < currentYear + 2`. |
| High-volume `POST` requests while dragging | Pass `{ persist: false }` on `pointermove`; persist once on `pointerup` and revert on `pointercancel`. |
| Batch size vs auditability | Split into **Phase A** (`CHART-DRAWINGS-FUTURE-A`: `D10, D1–D3, D4-A`) and **Phase B** (`CHART-DRAWINGS-FUTURE-B`: `D5–D7, D4-B`), approved by Kenneth on 2026-12-20 (D8 & D9 excluded). Each phase ships in its own PR and stays auditable within the 3-round code-audit cap. |

---

## 5. Verification Plan

- **Frontend unit/component checks (every ticket):**
  - `cd frontend && npm run typecheck`
  - `cd frontend && npm run test`
- **Sabotage checks before PR:**
  - Flip/remove future-time fallback in `buildChartTimeMapper` → `futureTime.test.ts` & placement tests go red.
  - Remove `created_at` → `createdAt` normalization in `drawingStore.ts` → `drawingStore.test.ts` goes red.
  - Remove clamped `deltaLogical` → cap-clamping test in `drawingGeometry.test.ts` goes red.
  - Remove input-focus guard in keyboard handler → keyboard guard test goes red.
- **Browser check (D4):** Playwright run on `1D` and `1h`/`15min` with screenshots attached to PR.
- **Backend:** No backend code changes planned (all fixes live in frontend; `backend/app/routers/chart_drawings.py` already supports `width`, `color`, `text`, upsert by `id`). Re-run `pytest tests/test_chart_drawings.py` only if backend files are touched.
- **Required audits:**
  - Plan audit loop (fresh independent auditor per round, cap 3) before requesting Kenneth's ok to cut tickets.
  - After all tickets are built: one `/pocock-code-review`, then gate audit loop on `origin/main..<branch>` (cap 3, includes sabotage check) before PR.
