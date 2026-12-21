# CHART-DRAWINGS-D8D9: shared drawings, hide, lock, and three new tools (plan)

**Phase id (spec / plan audit):** `CHART-DRAWINGS-D8D9` · **Map:** #891 · **Parent spec:** #890 (CHART-DRAWINGS-FUTURE, shipped)
**Decisions this plan builds on (read them, they win over this file if the two ever differ):**
- #893: share drawings across intervals of the same stock (D8).
- #891 body, "Decisions so far": hide and lock (decided 2026-12-21).
- #894 comments: Measure, Fibonacci, Channel behaviour and build order (decided 2026-12-22).
- Q1 below (where tool switches are saved): **pending Kenneth**; the plan is written for the recommended answer A and lists what changes under B.

Reference only, never merged or copied: the throwaway prototype on branch `prototype/894-drawing-tools`, file `frontend/prototypes/894-drawing-tools/index.html`.

## 1. Goal (Kenneth's words, condensed)

- A drawing made on one interval of a stock shows on every interval of that stock (D8).
- One eye button hides or shows all drawings on the current stock (hide).
- A drawing can be locked so it cannot be moved, resized or erased by accident (lock).
- Three new drawing tools, in this order: Measure, Fibonacci retracement, Parallel channel (D9).

## 2. Shape of the build: five stages, five PRs

`CODING_STANDARDS.md` §1 asks for roughly 500 lines or one layer per audited change, and #894 asks that Measure and Fibonacci can ship even if Channel runs long. So the spec is one, the build is five stages. Each stage is its own phase entry, branch, code-audit target (cap 3 rounds per stage) and PR:

| Stage | Phase id | Tickets | Door | Blocked by |
|---|---|---|---|---|
| S1 | `CHART-DRAWINGS-D8D9-S1` | T1 D8 shared across intervals, T2 Hide | two-way | none |
| S2 | `CHART-DRAWINGS-D8D9-S2` | T3 Measure | two-way | S1 |
| S3 | `CHART-DRAWINGS-D8D9-S3` | T4 Fibonacci | two-way | S2 |
| S4 | `CHART-DRAWINGS-D8D9-S4` | T5 Channel | two-way | S3 |
| S5 | `CHART-DRAWINGS-LOCK` | T6 Lock | **one-way (database schema)** | S4 |

Why this order: D8 first so every tool is built on the shared model (#894). The stages all edit `useChartDrawings.ts`, `hitTest.ts`, `DrawingOverlays` and the edit bar, so they form one chain (board rule: stages touching the same files need a blocked-by edge). Lock goes last because it is the only one-way door: placing it earlier would make every tool wait for Kenneth's merge. Lock is generic over drawing kinds, so building it last covers the new tools for free.

Each stage starts from `origin/main` after the previous stage has merged (not stacked on an unmerged branch), takes its own claim, and runs the build route in `docs/agents/board.md` (implement with `/tdd`, one `/pocock-code-review`, gate audit loop with sabotage check, `/pr`, door rule).

**Q1 under answer B** (one general "drawing settings" database column, added by the lock stage): the order becomes S1, S2, S3, S5 (lock, adds the column), S4 (channel uses it). Channel then ships only after Kenneth merges the lock PR. Sections 6.3 and 6.4 change as noted there.

## 3. What exists today (checked in code, 2026-12-22)

- `Drawing` (`frontend/types/overlays.ts`): `id, symbol, interval, kind, points[{time, price}], color, width, text?, createdAt`. Kinds: `trendline hline rect text arrow arrow_up arrow_down circle path`.
- Store `frontend/lib/drawingStore.ts`, key `bamendjou:drawings`, `version: 1`, `migrate: migrateDrawings` (identity today), `partialize` keeps only `drawings`. `clearForSymbol(symbol, interval)` and `syncFromBackend(symbol, interval)` are scoped to symbol + interval. Mutations are serialised per id (`enqueueMutation`) and `syncFromBackend` preserves locally mutated ids.
- Hook `frontend/lib/chart/useChartDrawings.ts` (the D10 extraction): filters `d.symbol === symbol && d.interval === interval` in six places (drag candidates, double-click text, eraser, text placement lookup, `filteredDrawings`, `clearDrawings`). Undo history and selection reset on symbol or interval change. Delete/Backspace, Ctrl+Z / Ctrl+Shift+Z / Ctrl+Y, Escape handled globally.
- Time mapping `frontend/lib/chart/futureTime.ts`: `buildChartTimeMapper(timeScale, candleTimes, interval)` tries the library's `timeToCoordinate` first, then `timeToLogical`. `timeToLogical` matches 1D by UTC date key and 1W by ISO week key, but for intraday intervals returns `null` for any historical time that is not exactly a candle time, and in the future area accepts only the nearest future slot within one step. So today a 15-minute point viewed on 1h, or a daily point viewed on 1h, does not map: the drawing would vanish.
- Dragging (`shiftDrawingPointsByLogicalDelta`, `updateDrawingHandlePoint` in `drawingGeometry.ts`) writes point times from the current interval's grid.
- Rendering `frontend/components/organisms/DrawingOverlays/index.tsx`: `makePrimitive` switch over kinds with an exhaustive `never` check. `FibPrimitive.ts` already exists but is the market-structure auto-Fibonacci overlay; the new drawing tool gets its own primitive.
- Toolbar `DrawingToolbar`: the `DrawingTool` type already lists unused `'fib' | 'measure' | 'zoom'`; no button for them. Clear all (`✕`) clears without confirmation today.
- Edit bar `frontend/components/molecules/DrawingEditBar`: colour, width, edit text, duplicate, delete.
- Backend `backend/app/routers/chart_drawings.py`: upsert by id, list with optional `symbol` and `interval` filters, delete by id. `DrawingIn.kind` is a `Literal` of the nine kinds with a point-count validator. Model `backend/app/models/drawing.py`, table `drawings`, `kind String(20)`, `text String nullable`. Schema changes go through Alembic (`backend/migrations/versions/`, e.g. `3a503885d759_drawings_text_column.py`).
- A confirm dialog exists: `frontend/components/molecules/ConfirmDialog`.

## 4. Stage S1 (two-way)

### T1 — D8: drawings shared across intervals of the same stock

Behaviour (#893):
1. Every drawing of the current stock shows on every interval, all kinds. `interval` keeps its value and now means "drawn on"; new drawings record the interval they were drawn on. No saved drawing is rewritten, copied or migrated.
2. **Loading**: `syncFromBackend(symbol)` asks `GET /chart/drawings?symbol=<symbol>` (no interval) and replaces the local set **for that symbol** (all intervals), keeping the existing rules: drawings of other symbols untouched, locally mutated ids preserved, local-only ids kept. It runs on symbol change only, not on interval change.
3. **Every in-view filter** in `useChartDrawings.ts` becomes symbol-only (the six places in §3). Selection, eraser, drag, double-click edit and Delete then work on drawings from any interval.
4. **Clear all** removes every drawing of the stock on every interval, after a confirmation through `ConfirmDialog` naming the count and the stock, e.g. "Remove all 7 drawings on AAPL, on every interval?". Cancel changes nothing. With zero drawings, no dialog and nothing happens. `clearForSymbol(symbol)` drops its `interval` argument. Undo restores the whole cleared set.
5. **Eraser** removes the drawing under the click whatever interval it was drawn on.
6. **Showing a drawing on another interval (the snapping rule)**. A point is pinned to its real date/time and price. On the viewed interval it is drawn at **the candle that contains that moment**:
   - exact candle time → that candle;
   - 1D and 1W → unchanged rule (same UTC date / ISO week);
   - intraday, historical: the latest candle `c` with `c ≤ t` and `t − c < step(interval)` (so 10:15 on 1h, candles at 9:30 and 10:30, maps to the 9:30 candle);
   - intraday, `t` outside trading hours (overnight, weekend, holiday, i.e. no candle contains it): the **next** candle after `t`, which is the next session's first candle (so a daily point dated D maps to D's first intraday candle);
   - future area: the same two rules applied to the future slots from `buildFutureSlots` (replacing today's "nearest slot within one step" for off-grid times; exact slot times are unchanged);
   - before the first loaded candle, or beyond the future reach cap → not mappable; the drawing is not drawn, as today for out-of-range points.
   This lives in `timeToLogical` (one rule, used by display, hit-testing and the mapper). The mapper must not let the library's `timeToCoordinate` give a different answer for an off-grid time; T1 pins with a test what `timeToCoordinate` returns for an off-grid time in the installed lightweight-charts v5 and routes off-grid times through `timeToLogical` if it is not `null`.
   Result: a 15-minute box from 10:15 to 10:45 is drawn on 1h from the 9:30 candle to the 10:30 candle (whole candles), never as a quarter candle.
7. **Editing on another interval** (a saved time must never change unless the user moved that point in time; #893 "no per-interval resizing"):
   - **Handle drag** (resize): only the point being dragged is written, from the viewed interval's candle under the cursor (as today). The other points keep their stored times exactly.
   - **Whole-body drag** with a time shift of zero candles (a price-only nudge): every stored time stays exactly as it was; only prices change. Today's `shiftDrawingPointsByLogicalDelta` rewrites every time even at delta 0; T1 changes that.
   - **Whole-body drag** by δ ≠ 0 candles on the viewed grid, for each point with mapped index `L`: if the point lies inside its candle (exact time, 1D/1W key match, or the intraday containing-candle rule), it keeps its offset into the candle: `newTime = time(L+δ) + (t − time(L))`; if that result does not map back to `L+δ` (for example a shorter last 4h bucket or a half-day session), `newTime = time(L+δ)`. A point mapped by the next-candle rule (outside trading hours) takes `newTime = time(L+δ)`. The existing clamp at the left edge and the future reach cap is kept.
   - `interval` ("drawn on") is not changed by an edit. Undo restores the exact previous points. Duplicate records the current interval as "drawn on".
8. Undo history and selection still reset on symbol **and** interval change (unchanged).

Not changed: backend (the list endpoint already filters by symbol alone), the stored shape, the local store version (no persisted field added).

Tests (behaviour, red first):
- `timeToLogical` known answers: 15min point 10:15 on 1h → index of 9:30; 10:30 1h point on 15min → its exact candle; daily point dated D on 1h → D's first 1h candle; Saturday time on 1h → Monday's first candle; a future off-grid 15min time on 1h → the containing future slot; a time before the first candle → `null`; existing 1D/1W/exact cases unchanged.
- Store: `syncFromBackend('AAPL')` requests without `interval`, replaces AAPL drawings of all intervals, keeps MSFT drawings and locally mutated ids. `clearForSymbol('AAPL')` removes AAPL drawings of every interval and sends one DELETE per id.
- Geometry: a 1h drawing (Mon 10:30 ET → Wed 14:30 ET) nudged in price only on 1D keeps both stored times exactly; the same drawing dragged one candle right on 1D lands at Tue 10:30 ET → Thu 14:30 ET (offset into the day kept); a 15min point at 10:15 dragged one candle right on 1h lands at 11:15; a daily point (00:00 UTC, next-candle rule) dragged one candle right on 1h lands at that day's second 1h candle time; a resize on 1D changes only the dragged point.
- Hook: a 1D drawing is in `filteredDrawings` on 1h; the eraser on 1h removes a 1D drawing; Clear all opens the confirm dialog, Cancel keeps everything, Confirm removes all intervals' drawings and Undo brings them back.
- Backend: `GET /chart/drawings?symbol=AAPL` returns drawings of every interval (pins the endpoint D8 relies on).

### T2 — Hide

Behaviour (#891 decisions):
1. One eye button in `DrawingToolbar` hides or shows every drawing on the current stock (all intervals, after T1). Nothing is deleted, nothing is saved. No per-drawing hide.
2. Hidden means: nothing drawn, nothing hit-testable (cursor cannot select, eraser cannot hit), the selection is cleared, the edit bar closes.
3. Hide is not remembered: switching stock or reloading the page shows drawings again. Switching interval on the same stock keeps the current hide state (hide is per stock, and after T1 drawings are per stock). *(Assumption: #891 names stock switch and reload only; this follows from "every drawing on the current stock". Flagged in the tracking issue.)*
4. While hidden, picking any drawing tool (trendline, hline, rect, arrow, arrow up/down, circle, path, text, and the new measure, fib, channel) or the eraser shows all drawings again first. By the same "no drawing or erasing blind" rule, Clear all, Undo and Redo also show drawings first. Cursor, Set alert and Paper buy do not change the hide state.
5. The button shows its state (eye / eye crossed out) and its title says "Hide drawings" / "Show drawings".

Tests: hidden → `filteredDrawings` empty and a click on a drawing's position selects nothing; picking the eraser or any drawing tool while hidden un-hides; Undo while hidden un-hides; switching symbol un-hides; switching interval keeps it hidden; nothing about hide is written to localStorage or the backend.

## 5. Stage S2 (two-way): T3 — Measure

Behaviour (#894, Measure comment):
1. New kind `measure`, two points: first click = start, second = end. Toolbar button "Measure". Stays on the chart as a normal drawing: select/edit, undo, eraser, Delete, D8 sharing, and later lock, all apply unchanged.
2. Look: light shaded box over the measured area, a vertical and a horizontal arrow (start → end), and a two-line label.
3. Colour: green when end price > start price, red when below, using the chart's own up/down candle colours (not the colour picker). Equal prices use the up colour. The stored `color` field keeps the picker value and is ignored when drawing.
4. **Line 1**: `Δ = end.price − start.price`, `pct = Δ / start.price × 100`, shown as `+21.74 (+6.68%)`: sign always shown (`+`, or ASCII `-`), both to 2 decimals. If `start.price ≤ 0` or is not finite, the percent shows `—` (missing, never zero).
5. **Line 2** on 1D and 1W: `N candles, D days`.
   - `N = |logical(end) − logical(start)|` on the **viewed** interval's grid, using the T1 mapping (so past the last candle it counts trading sessions on the future grid, holidays skipped). Singular "1 candle".
   - `D = |calendar date(end) − calendar date(start)|` in whole days, using the same UTC date key as the daily grid (calendar days, like option DTE). Singular "1 day".
   On intraday intervals line 2 is `N candles, Hh Mm`: the elapsed clock time `|end.time − start.time|` as hours and minutes (e.g. `6h 30m`, `45m`, `30h 15m`; no days unit).
6. Viewed on another interval (D8), N is recounted on that interval's grid; D or the time figure comes from the stored times, so they do not change. If either point cannot be mapped, the measure is not drawn.
7. Handles: start and end points, like a trendline; whole-body drag moves both.
8. Backend: `measure` added to both `kind` Literals with exactly 2 points.

Known-answer tests: start 325.50, end 347.24 → `+21.74 (+6.68%)`; start 347.24, end 325.50 → `-21.74 (-6.26%)` and red; start price 0 → `—`; on 1D, two points 20 candles apart spanning 28 calendar days → `20 candles, 28 days`; on 1h, 9:30 → 16:00 next day → `N candles, 30h 30m`; a measure from the last candle to a future date across a market holiday counts sessions without the holiday and calendar days with it. Backend: `measure` with 2 points accepted, with 3 rejected (422).

## 6. Stages S3–S4 (two-way)

### 6.1 T4 — Fibonacci retracement (S3)

Behaviour (#894, Fibonacci comment):
1. New kind `fib`, two points: first click = swing start = **100%**, second click = swing end = **0%**.
2. Level price: `price(L) = p1.price + (p0.price − p1.price) × L`. Known answer: p0 = 100, p1 = 200 → 38.2% at 161.80, 61.8% at 138.20, 100% at 100.00, 0% at 200.00; with extra levels, 161.8% at 38.20.
3. Default levels 0, 23.6, 38.2, 50, 61.8, 78.6, 100%. Extra levels 127.2% and 161.8% only when the "extra levels" switch is on (off by default). 261.8% not offered.
4. Labels: percent and price together, on the **left** end of each line, e.g. `61.8%  138.20`. Percent shown with one decimal when not whole (`23.6%`), none when whole (`50%`); price to 2 decimals.
5. One colour from the colour picker. 50% and 61.8% lines drawn 1 px thicker than the others. No shading between levels; one light band between 50% and 61.8% when the "zone highlight" switch is on (on by default).
6. Lines run from the left point's x to the right point's x. No extend-right in this build (#894: off by default, and the build's only switches are extra levels and zone highlight).
7. Handles at the two points; hit on any drawn level line or a handle; whole-body drag moves both points.
8. **Switches (Q1 answer A)**: the two switches are one setting for all Fibonacci drawings, saved in the browser in a new persisted store `bamendjou:drawing-prefs` (colon form, `version: 1`, `migrate` written from the start). They are shown in the edit bar when a Fibonacci drawing is selected, labelled as applying to all Fibonacci drawings. *Under B*: they are per drawing, saved in the lock stage's settings column, and the edit bar label drops "all".
9. Backend: `fib` added to both Literals with exactly 2 points. New primitive `FibRetracementPrimitive` (the existing `FibPrimitive` is the auto-structure overlay and is not reused or changed).

Tests: the known answers in 2 (pure function); label text for 23.6 / 50 / 100; extra levels off → 7 lines, on → 9; zone highlight default on; the switches survive a reload (store) and a missing or corrupt stored value falls back to the defaults; backend accepts 2 points, rejects 1.

### 6.2 T5 — Parallel channel (S4)

Behaviour (#894, Channel comment):
1. New kind `channel`, placed with **three clicks**: clicks 1–2 draw the main line, click 3 sets the width (the parallel line passes through it). No two-clicks-and-drag mode. If clicks 1 and 2 land on the same candle, click 2 is ignored (the main line needs two different candles).
2. **Stored points**, chosen so the channel looks the same on every interval (D8): `points[0]`, `points[1]` = the main line; `points[2] = {time: points[0].time, price: points[0].price + offset}`, where `offset = click3.price − mainLineAt(click3)` and `mainLineAt(x) = p0.price + (p1.price − p0.price) × (x − x0)/(x1 − x0)` in **logical (candle) units** of the interval it was placed on. The parallel line is the main line shifted by `offset` in price; the width is therefore interval-independent.
3. Middle line: thin and dashed at `offset / 2`. Light fill between the two outer lines in the channel's colour. One colour from the picker.
4. **Extend right**: off by default; one per-channel switch in the edit bar turns it on, extending all three lines to the right edge of the chart along their slope. Off: the channel ends at `points[1]`, which can be dragged into the future area (D2/D3).
5. Handles: `p0`, `p1` (move the main line's ends; `points[2].time` always follows `points[0].time`, the offset is kept), and a **width** handle on the parallel line in the D6 handle style, which sets `offset = cursor price − mainLineAt(cursor)`. Whole-body drag moves all three points (time and price), keeping the offset. Hit: any of the three lines or a handle.
   **Same-candle guard** (the slope divides by `x1 − x0`): a `p0` or `p1` handle drag that would put both main points on the same candle of the viewed grid is refused (the drawing keeps its last valid points, as `updateDrawingHandlePoint` already fails closed on bad input). With D8 a channel can still show both main points on one candle (e.g. drawn on 15min within one day, viewed on 1D): then it is drawn without slope-based parts (no extend-right), and the width handle does nothing. No code path may write a non-finite price or time.
   **One save check on every write path** (closes the whole-drag and duplicate routes too): T5 adds `isSavableDrawing(d)` in `frontend/lib/chart/drawingGeometry.ts`, mirroring the backend validator exactly: point count per kind, every time and price finite, and for `channel` `points[0].time != points[1].time` and `points[2].time == points[0].time`. Every place that writes a drawing calls it first: placement, handle drag, width handle, whole-body drag (every pointer move and the final drop), duplicate, undo/redo replay, the extend switch. A result that fails is refused: drags keep the last valid points (on drop, the start points), duplicate is not created, the edit is not applied. So the frontend can never save locally a drawing the backend would reject with 422.
6. **Saving the switch (Q1 answer A)**: in the drawing's existing `text` field, which channels never use, as a small JSON object `{"extendRight": true}`; `null`/missing/unreadable means off. The backend validates that for kind `channel`, `text` is `null` or exactly that object shape (else 422), and the frontend parses it in one helper; no other code reads `text` for channels. *Under B*: the switch is a key in the lock stage's settings column instead, and S4 is built after S5.
7. Backend: `channel` added to both Literals with exactly 3 points, `points[2].time == points[0].time` enforced and `points[0].time != points[1].time` enforced (422 otherwise). New `DrawingHandle` value `'width'`.

Known-answer tests: main line from (logical 10, 100) to (logical 20, 110), click 3 at (logical 15, 101) → `mainLineAt = 105`, `offset = −4`, `points[2] = {time of logical 10, 96}`; middle line at offset −2; moving `p0` keeps offset −4 and `points[2].time` follows; width handle dragged to (logical 20, 116) → offset +6; extend switch saved and read back through a reload and a sync; a 1h channel viewed on 1D keeps the same price gap at the same dates. Same-candle case: a 15min channel from 10:15 to 12:15 viewed on 1D: width-handle drag and extend-right leave every stored value unchanged and finite; on its own interval, dragging `p1` onto `p0`'s candle leaves the points unchanged. Whole-drag collapse: on 1h, p0 mapped by the next-candle rule and p1 exactly on that same candle's time; a whole-body drag by one candle (and a duplicate) leaves the points unchanged and no POST is sent. `isSavableDrawing` agrees with the backend validator on the same fixtures (each backend 422 case is refused, each accepted case passes). Backend: 3 points accepted; 2 points, or `points[2].time ≠ points[0].time`, or `points[0].time == points[1].time`, or a non-conforming `text`, rejected.

## 7. Stage S5 (ONE-WAY, database schema): T6 — Lock

Behaviour (#891 decisions):
1. Per drawing, a lock button in the edit bar. Locked drawings can still be selected and unlocked.
2. A locked drawing cannot be dragged or resized: a click (no movement) selects it; press-and-drag on it pans the chart as if on empty space. No handles move.
3. The eraser does nothing on a locked drawing. The Delete key and the edit bar's Delete do nothing (Delete button disabled, title "Unlock to delete").
4. Clear all removes only unlocked drawings; the confirmation says how many locked drawings are kept (e.g. "Remove 5 drawings on AAPL? 2 locked drawings are kept."). If every drawing is locked, no dialog and nothing removed.
5. Colour, width, text edit and Duplicate stay available on a locked drawing (the decision restricts moving, resizing and removing only); a duplicate starts unlocked. *(Assumption, flagged in the tracking issue.)*
6. Lock/unlock is an undoable edit. Undo/Redo never moves, resizes or removes a drawing that is locked at that moment: such an entry is skipped.
7. The lock is saved with the drawing: survives reload, follows the drawing across intervals (D8), works for every kind including measure, fib and channel.

Data (the one-way part):
- Alembic migration adds `locked BOOLEAN NOT NULL DEFAULT false` (server default) to `drawings`; downgrade drops it. Existing rows read as unlocked. The SQLite development database must get the column too (verify how `drawings` is created there and cover that path).
- `DrawingIn.locked: bool | None = None`: on insert `None` means unlocked; **on update `None` keeps the stored value** (an older client that does not send `locked` must never unlock a drawing). `DrawingOut.locked: bool`.
- Frontend `Drawing.locked?: boolean`. `bamendjou:drawings` goes from `version: 1` to `version: 2` with a `migrate()` branch that sets `locked: false` on every v1 drawing; key unchanged. `normalizeServerDrawing` maps `locked`.
- *Under B*: the column is instead `options_json TEXT NULL` holding `{"locked": bool, ...tool switches}`, same "absent keeps stored value" rule.

Tests: migration up/down on a database with existing rows (rows unlocked after up); upsert without `locked` keeps a stored `true`; store migration v1 → v2; drag on a locked drawing pans and leaves points unchanged; eraser, Delete key and Delete button leave it; Clear all keeps locked ones and the dialog text counts them; undo of a lock is an unlock; a lock made on 1D shows locked on 1h.

Door: label the PR and its ticket `door:one-way` + `waiting-merge`; Kenneth merges.

## 8. Acceptance (whole spec)

- [ ] S1–S4 merged through the door rule, each with a clean independent code audit; S5's PR open with a clean code audit, `door:one-way`, waiting for Kenneth.
- [ ] Every known-answer example in §§4–7 is a test with exactly that input and output.
- [ ] `npm run typecheck`, `npm run test`, `pytest` (Python 3.11) green on each stage.
- [ ] Screen changes carry a screenshot or Playwright run in the PR (CI `pr-evidence`).
- [ ] `docs/architecture.md` "Zustand stores" rows updated for `bamendjou:drawings` v2 and the new `bamendjou:drawing-prefs`; `GLOSSARY.md` gets "drawn-on interval" if the glossary has a drawings section.

## 9. Out of scope

- CHART-LEVELS-ATR zones and target lines (#827); alerts when price touches a drawing.
- Per-drawing hide, a Shift-drag throwaway ruler, Fibonacci extend-right and 261.8%, two-click channel mode.
- Keeping undo history across interval switches.
- Phone app: it does not show drawings today; nothing changes there.

## 10. Risks the auditor should check

- The snapping rule (T1.6) is the one place a wrong number can reach the screen: a drawing drawn at the wrong candle, or a Measure candle count off by one. It must be one function with known-answer tests, used by display, hit-testing and the Measure count alike.
- `syncFromBackend` scope change: must still never resurrect a drawing deleted locally while the GET was in flight, now across intervals.
- Lock's "update without `locked` keeps the stored value" is the only guard against an older client silently unlocking drawings.
- Answer A stores a JSON object in `text` for channels only; any code path that renders `text` for every kind would show it. The backend shape check and the single parse helper contain this.

## 11. Open question for Kenneth

- **Q1** (asked 2026-12-22, pending): where the Channel's per-channel "extend right" switch is saved. A (recommended): in the drawing's existing note field, no database change, Channel stays two-way; Fibonacci switches are one browser setting for all Fibonacci drawings. B: one general settings column added by the lock stage; Channel waits for Kenneth's lock merge.
