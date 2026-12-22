# CHART-PANE-PROPORTIONS — Implementation Plan (#1016)

**Phase id:** `CHART-PANE-PROPORTIONS`  
**Issue:** #1016  
**Branch:** `board/chart-pane-proportions-e0f73898`  
**Door:** `two-way` (UI chart layout/sizing only)  
**Unblocked:** `#890` (`CHART-DRAWINGS-FUTURE-B`) merged via PR `#1014` (`460e4c574`).

## Goal
1. Replace sequential `panes[i].setHeight(...)` calls in `ChartPane` (which distort `lightweight-charts` v5 stretch factors before layout settles and crush Volume down to `MIN_PANE_HEIGHT = 30` px) with `panes[i].setStretchFactor(...)`.
2. Provide sensible default proportions per pane count (`1`: `[100]`, `2`: `[72, 28]`, `3`: `[58, 21, 21]`, `4+`: main `50` + remainder split evenly).
3. Persist user-resized proportions from dragging `lightweight-charts`'s built-in `PaneSeparator` handles separately per pane count (`1`, `2`, `3`, `4+`) in `chartStore` (`bamendjou:chart`, `version: 2 -> 3` migration).

## Non-goals
- Changing drawing tools, overlays, indicators math, or `InlineChartPanel`.
- Renaming the `bamendjou:chart` storage key.
- Changing backend endpoints or database schema.

## Pure helpers (in `frontend/lib/chartStore.ts` — single source of truth)
- `export function defaultPaneRatios(count: number): number[]`
  - `count <= 1`: `[100]`
  - `count === 2`: `[72, 28]`
  - `count === 3`: `[58, 21, 21]`
  - `count >= 4`: `[50, ...Array(count - 1).fill(50 / (count - 1))]` (rounded to 1 decimal, with final element adjusted so sum is exact `100` — or `Math.round` only for storage, always positive and finite).
- `export function normalizePaneRatios(raw: readonly number[] | undefined, count: number): number[]`
  - Returns `defaultPaneRatios(count)` if `count <= 0` (Wait: `count <= 1` → `[100]`), or if `!Array.isArray(raw)` or `raw.length !== count` or any entry is not finite or `<= 0`.
  - Computes `sum = raw.reduce((a, b) => a + b, 0)`. If `!Number.isFinite(sum) || sum <= 0`, returns `defaultPaneRatios(count)`.
  - Scales each entry to `100 * v / sum` (rounded to 1 decimal via `Math.round((v / sum) * 1000) / 10`, adjusting the last positive entry if needed so all remain `> 0` and sum ≈ `100`; if rounding ever hits `<= 0` for a very tiny pane, keep unrounded `100 * v / sum`).
- `export function sanitizePaneLayoutsByCount(raw: unknown): Record<number, number[]>`
  - Returns `{}` unless `raw` is a non-null plain object.
  - For each `[k, v]` entry: parses `count = Number(k)`; keeps only safe integers `count >= 2` where `Array.isArray(v)`, `v.length === count`, and every element is a finite number `> 0`; stores `normalizePaneRatios(v, count)`.

## Tasks

### Task 1 — `frontend/lib/chartStore.ts` + `frontend/lib/__tests__/chartStore.test.ts`
- Add `paneLayoutsByCount: Record<number, number[]>` to `ChartState` (initial `{}`).
- Add `setPaneRatios: (paneCount: number, ratios: number[]) => void`:
  - Only persists for `Number.isInteger(paneCount) && paneCount >= 2`.
  - Stores `normalizePaneRatios(ratios, paneCount)` under `paneLayoutsByCount[paneCount]` (creating a new object so subscribers re-render).
- Keep existing `paneLayout` field and `setPaneLayout` untouched (no breaking removal for any legacy reader).
- Include `paneLayoutsByCount` in `partialize`.
- Bump `version` from `2` to `3` in `persist(...)` config.
- Never rename `'bamendjou:chart'`.
- Update `migrateChartStore(persistedState, version)` so migrations **chain** cleanly (`v0 -> v1 -> v2 -> v3`):
  - `let next = { ...prev } as Partial<ChartState>;`
  - `if (version < 1) { ...existing v0 defaults... }`
  - `if (version < 2) { next.symbolName = next.symbolName ?? next.symbol ?? 'AAPL'; }`
  - `if (version < 3) { next.paneLayoutsByCount = sanitizePaneLayoutsByCount(next.paneLayoutsByCount); }`
  - Return `next as ChartState`.
- Note: for `version === 2` calling `migrateChartStore(state, 2)`, `v2 -> v3` adds `paneLayoutsByCount: {}` while preserving `symbol`, `symbolName`, `interval`, `chartType`, `activeIndicators`, `paneLayout`. (Update the existing `v2 -> v2` test in `chartStore.test.ts` to assert `version === 3` passthrough and add `v2 -> v3`, `v1 -> v3`, `v0 -> v3`, plus corrupted `paneLayoutsByCount` tests.)
- Add unit tests for `defaultPaneRatios` (1, 2, 3, 4, 5 panes), `normalizePaneRatios` (wrong length, zeros, negatives, NaN/Infinity, arbitrary weights summing to 100), and `setPaneRatios`.

### Task 2 — `frontend/__mocks__/lightweight-charts.js`, `frontend/components/organisms/ChartPane/index.tsx`, `frontend/components/organisms/ChartWorkspace/index.tsx`, and `frontend/components/organisms/ChartPane/__tests__/ChartPane.test.tsx`
1. **`frontend/__mocks__/lightweight-charts.js`**:
   - In `makePaneApi(seriesList)`, track `let stretchFactor = 1;` and add:
     - `setStretchFactor: jest.fn((v) => { stretchFactor = v; })`
     - `getStretchFactor: jest.fn(() => stretchFactor)`
   - Keep `setHeight: jest.fn()` and live `getSeries`.
2. **`frontend/components/organisms/ChartPane/index.tsx`**:
   - Add optional props:
     - `paneRatios?: number[]`
     - `onPaneRatiosChange?: (ratios: number[]) => void`
   - Keep refs for `paneRatiosRef`, `onPaneRatiosChangeRef`, and `lastEmittedKeyRef` (so a callback updating store state with the exact ratios just emitted does not re-trigger `setStretchFactor`).
   - Replace the `setHeight()` block (lines 291–306) with a helper `applyPaneStretchFactors(chart, ratios)` using `normalizePaneRatios(ratios, panes.length)`:
     - Only call `panes[i].setStretchFactor(target[i])` when `panes.length > 1`.
     - Run it when `currentPaneCount !== prevPaneCountRef.current`, OR in a dedicated `useEffect([paneRatios])` when `paneRatios` changes externally (e.g. after Zustand `rehydrate()` completes post-mount) and `ratiosKey !== lastEmittedKeyRef.current`.
     - Note: if `currentPaneCount` drops back to `1`, reset `prevPaneCountRef.current = 1` and `lastEmittedKeyRef.current = ''` (single pane fills 100% automatically).
     - Reset `lastEmittedKeyRef.current = ''` on unmount/chart recreate (`initChart` cleanup).
   - Drag-release persistence:
     - On `pointerdown` on `containerRef.current`, snapshot `before = chart.panes().map(p => p.getStretchFactor())` into a ref (only if `before.length > 1`) and attach a one-shot `pointerup` (and `pointercancel`) listener on `window`.
     - On `pointerup`, read `after = chart.panes().map(p => p.getStretchFactor())`. Only if `chartRef.current` is alive, `after.length === before.length`, every entry in `after` is finite `> 0`, and `after.some((v, i) => Math.abs(v - before[i]) > 1e-4)` — Wait: what if `lightweight-charts` rescales all factors uniformly without changing ratios? Compare **normalized** `normBefore` vs `normAfter` (`Math.abs(normAfter[i] - normBefore[i]) > 0.05`)! That guarantees panning/zooming/clicking/drawing never persists a bogus change, and only real proportional resizes call `onPaneRatiosChange(normAfter)`.
     - Store `lastEmittedKeyRef.current = normAfter.join(',')` before calling `onPaneRatiosChange(normAfter)`.
     - Clean up any dangling `window` `pointerup`/`pointercancel` listener in the chart lifecycle cleanup.
3. **`frontend/components/organisms/ChartWorkspace/index.tsx`**:
   - Compute `subPaneCount = activeIndicators.filter((i) => i.pane === 'sub').length`, `paneCount = 1 + subPaneCount`.
   - Select `paneLayoutsByCount` and `setPaneRatios` from `useChartStore`.
   - Memoize `paneRatios = useMemo(() => paneLayoutsByCount[paneCount], [paneLayoutsByCount, paneCount])`.
   - Memoize `handlePaneRatiosChange = useCallback((ratios: number[]) => { setPaneRatios(ratios.length, ratios); }, [setPaneRatios])`.
   - Pass `paneRatios={paneRatios}` and `onPaneRatiosChange={handlePaneRatiosChange}` to `<ChartPane ... />`.
4. **`frontend/components/organisms/ChartPane/__tests__/ChartPane.test.tsx`**:
   - Verify `ChartPane` calls `setStretchFactor` (never `setHeight`) for 2, 3, and 4 panes using default ratios when `paneRatios` is omitted.
   - Verify `ChartPane` applies custom `paneRatios` when passed and when updated (simulating post-mount rehydration).
   - Verify dragging (changing pane stretch factors between `pointerdown` and `window` `pointerup`) emits normalized ratios summing to 100, and that a click/pan with unchanged normalized ratios does NOT call `onPaneRatiosChange`.
   - Verify scaling all stretch factors by a constant factor (same proportions) does NOT call `onPaneRatiosChange`.

## Edge cases checked
- **Pre-hydration mount**: `useChartStore` uses `skipHydration: true`; when `rehydrate()` completes and delivers saved `paneLayoutsByCount[3]`, `ChartPane`'s `useEffect([paneRatios])` applies the saved ratios immediately.
- **Corrupted `localStorage`**: `sanitizePaneLayoutsByCount` and `normalizePaneRatios` reject non-objects, wrong-length arrays, zero/negative/NaN/Infinity entries, falling back to `defaultPaneRatios`.
- **Chart pane count change (e.g., toggle Volume off: 3 -> 2)**: `ChartPane` removes empty pane, detects `currentPaneCount !== prevPaneCountRef.current`, and applies `paneLayoutsByCount[2]` (or default `[72, 28]`).
- **Toggling Volume back on (2 -> 3)**: detects count `3`, restores saved `paneLayoutsByCount[3]` (or default `[58, 21, 21]`).
- **Window resize / banner collapse/expand**: `lightweight-charts` preserves `stretchFactor` automatically across `chart.applyOptions({ width, height })` — no `setHeight()` fights it.
- **Unmounting mid-drag**: `window` `pointerup`/`pointercancel` listener is removed in cleanup.

## Sabotage checks (before PR)
1. Revert `setStretchFactor` back to `setHeight` in `ChartPane/index.tsx` → new `ChartPane.test.tsx` tests go red.
2. Remove `if (version < 3)` in `migrateChartStore` → `chartStore.test.ts` `v2 -> v3` migration tests go red.
3. Skip `normBefore` vs `normAfter` comparison in `pointerup` handler → no-drag `pointerup` test goes red.

## Acceptance mapping
- Volume readable on 3-pane chart: `defaultPaneRatios(3) = [58, 21, 21]` via `setStretchFactor`.
- Survives window/banner resizes: `setStretchFactor` is proportional, independent of pixel height.
- Drag resize persists separately for 1, 2, 3+ panes: `pointerdown`/`pointerup` normalized diff + `paneLayoutsByCount`.
- Clean `v2 -> v3` migration without wiping state: chained `migrateChartStore`, key `'bamendjou:chart'` unchanged.
