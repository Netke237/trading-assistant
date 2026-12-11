# Earnings hold tiers — Implementation Plan (`EARNINGS-HOLD-TIERS`)

> Built through `k-ticket-coordinator` as a board phase (tracking issue #813). One ticket per task, one fresh
> implementer per ticket, test-first. The coordinator owns `PROJECT_STATE.json`, the tracking issue and the audits.
> Implementers never edit audit fields and never put `round N` in a commit subject.

**Origin.** Kenneth saw a red REJECT on Step 7 (CMG, Semi-annual, 90-105d hold, earnings in 63d) with no flag on
Steps 4-6. Cause: `STOCKS-HORIZON-P0B` (decision `STOCKS-HORIZON-P0-SCOPE-2026-10-05`) made the earnings veto window
`max(reject_days, hold_max)`. With a 90-105d hold almost every stock is vetoed. Step 5 reads only `reject_days` and
shows PASS; Step 7's Final Status tooltip never mentions earnings.

**Decision `EARNINGS-HOLD-TIERS-2026-12-09` (Kenneth, chat).** For holds with `hold_max >= 90` days this **reverses** the
veto-over-hold part of `STOCKS-PARAMS-PER-HORIZON-2026-10-05` / `STOCKS-HORIZON-P0-SCOPE-2026-10-05`. Holds `< 90`
days keep `max(reject_days, hold_max)` exactly as today. Not reopened by this plan.

## The rule (one definition, used by every ticket)

Let `reject` = the scan's `reject_days` (follows Step-3 overrides), `hold` = the scan's `hold_max_days` (the request's
value, else the scoring horizon's `DEFAULT_HOLD_MAX`), `LONG_HOLD_DAYS = 90`, `d` = days to the next earnings.

| hold | red (REJECT, "veto") | yellow (CAUTION, "hold through earnings") |
|---|---|---|
| `hold < 90` | `0 <= d < max(reject, hold)` | none |
| `hold >= 90` | `0 <= d < reject` | `reject <= d < hold` |

Everything else (`d` null, `d < 0`, `d >= red end and >= hold`) is not a zone. Unknown-earnings handling (D4) is untouched.
`veto_days` (what the wire already calls the red threshold) keeps that meaning: it is the number below which earnings is red.
New echo `hold_caution_days` = `hold` when `hold >= 90 and hold > veto_days`, else `None` = the number below which earnings is
yellow. So a client needs no new constant: red `d < veto_days`; yellow `veto_days <= d < hold_caution_days`.

Yellow text (one constant per side, same words): `"You will hold through earnings"`.
Red text is chosen **from the numbers, never from which side produced it**, by one pure function (backend and frontend
mirror, same words): if `d < reject` -> `"Earnings in {d}d, inside the {reject}d reject window"`; otherwise (red only because
`veto_days` is the larger, short-hold, or an **old stored result whose `veto_days` was echoed as `max(reject, hold)`**) ->
`"Earnings in {d}d, inside your {veto_days}d hold"`. A stored result from before this change with `veto_days` 105, `reject_days`
21, `earningsVeto` true, `d` 63 therefore reads "inside your 105d hold" and never names 21. The server `earningsReason` is a
fallback only; every client surface derives the sentence from `earningsGateFor` (below).

**Override (red only, options).** Per symbol, one confirmation naming the reason (`"Earnings in 63d, inside your 105d hold"`
style: the same reason sentence the card shows), valid only for the scan result it was made on (cleared whenever a new scan
result is stored), unlocks **only** Pin to basket and Track basket on Step 7. Place Limit, Place Market, Arm, Fire now and
the backend auto-trade refuse stay blocked. Recorded as an `earnings override` mark on the Portfolio position.

**Yellow.** Pin, Track basket, Place Limit/Market all work, with a visible warning. Arm / Fire now / auto-trade stay blocked
(the backend `_apply_event_veto` already refuses everything below `max(reject, hold)`; unchanged, wording only).

## Global constraints

- Backend Python **3.11** (Windows `.\.venv\Scripts\python.exe -m pytest` or the prepared 3.11). Frontend `cd frontend && npm run typecheck && npm run test`.
- TDD per ticket. No YAML value changes. **No score changes anywhere**: only status caps, flags, texts and what is enabled.
- Numeric golden pins: any pin that moves is listed by the implementer with the reason (long-hold cards that were REJECT/
  vetoed become CAUTION in the yellow band; `event_window.veto_days` for hold >= 90 becomes `reject_days`). Any other moved
  pin is a defect.
- Frontend and backend deploy together. New wire fields are optional with safe defaults so persisted scan results from before
  this change still render (`scanVetoDays` fallback below).
- Commit trailer: `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Ticket graph (sequential build)

```
E1 backend options scan  ->  E2 backend stocks  ->  E3 portfolio override mark (backend + writer API)
E4 frontend shared gate lib + override store  ->  E5 Step 7 + rail  ->  E6 Steps 4-6 flags  ->  E7 stocks UI + prebreakout wording
```

---

## E1 — Options scan: zones, echo, final status

**Mechanism today.** `scoring/stock_scorer.py::effective_veto_days` returns `max(reject, hold)`; `routers/scan.py` has
`_earnings_veto(card, veto_days)` (REJECT + `earningsVeto`) and `_resolve_earnings_veto_days`; the scan echoes
`EventWindow(reject_days, caution_days, veto_days)` (`schemas/__init__.py`).

**Change.**
- `stock_scorer.py`: constant `LONG_HOLD_DAYS = 90`; `effective_veto_days` becomes the red threshold of the table above;
  new `effective_hold_caution_days(horizon, overrides, hold_max_days) -> int | None`. Both are the only place the rule lives
  in the backend (E2 and the auto-trader reuse them or their constant).
- `routers/scan.py`: `_resolve_earnings_veto_days` keeps its fail-toward-vetoing fallback; a parallel resolved
  `hold_caution_days` is computed once per scan, passed with `veto_days`, echoed on `EventWindow.hold_caution_days`
  (optional, default `None`) and `EventWindow.hold_max_days` (optional, the hold the scan applied, for display).
  New card fields `earningsHold: bool = False` (yellow) and `earningsReason: Optional[str]` (the sentence a client shows for
  red or yellow, computed server-side from the same numbers). `finalStatus` gains `"CAUTION" if yellow else "PASS"`;
  `earningsVeto` (red) behaves as before. The card `status` and scores are untouched.
- `services/auto_trader.py::_apply_event_veto`: blocking window stays `max(reject, hold)` (so red and yellow both refuse);
  only the message distinguishes `holding through earnings` (hold >= 90 and `d >= reject`) from the reject-window text.
  `EventVetoError` type and the history status `event_veto_blocked` are unchanged.

**Tests first.** `backend/tests/` new module: table-driven zone tests for hold 15/45/60/89 (unchanged), 90/105/199 (new);
Step-3 override `event_reject_days=7` + hold 105 + `d=63` is yellow, `d=5` red; echo fields on a scan result and absence for
a result saved before; `finalStatus` CAUTION for yellow and REJECT for red with `earningsVeto` true only for red; scores
identical to a control run; auto-trader refuses in both zones with the right text and passes at `d >= hold`. Update the
existing P0B pins that assume `veto = max` for hold >= 90 and list them.

**Commit:** `feat(scan): two-tier earnings gate for holds >= 90d, options (EARNINGS-HOLD-TIERS)`

---

## E2 — Stocks scan: same split

**Mechanism today.** `routers/stock_scan.py::_resolve_stock_veto_days`, `_stock_earnings_veto(status, earnings_days, veto_days)`
caps at CAUTION and returns an `earnings` gate flag; cards carry `earnings_days` and `earnings_veto = flag is not None`
(`PositionCardOut`, `schemas/stock_scan.py`). The scan echoes `veto_days`.

**Change.** `_stock_earnings_veto` takes `(status, earnings_days, veto_days, hold_caution_days)`. Red: as today (CAUTION cap,
flag, `earnings_veto = True`; blocks the send paths). Yellow: CAUTION cap and a gate flag
`{"gate": "earnings", "status": "CAUTION", "detail": "holding through earnings (in {d}d)"}`, `earnings_veto = False`, new
`earnings_hold = True` field on `PositionCardOut`/`PositionCardData` (optional, default False). The stock scan echoes
`hold_caution_days` next to `veto_days`. Unknown earnings is still never a block on stocks. A REJECT status stays REJECT.

**Tests first.** Both call sites (scan + analyze) for hold 60 (unchanged) and 105 (red < reject, yellow after, none at/after
hold); `/analyze-stock` equals the scan's card for the same inputs; saved cards without the new field read as not-hold.

**Commit:** `feat(stock-scan): two-tier earnings gate for holds >= 90d (EARNINGS-HOLD-TIERS)`

---

## E3 — Portfolio `earnings override` mark (backend)

Follow the `PORTFOLIO-EXIT-RECORD` pattern (additive, reversible Alembic migration; model, schema, route, CSV/History if cheap).
Add to the portfolio position: `earnings_override: bool` (default false, server default false) and
`earnings_override_reason: str | None` (nullable). Accepted on the existing create/merge path used by Step 7 track and the
Portfolio write, ignored for any position that did not set it; `addPosition` merge of duplicates keeps a set mark. Migration
tested up and down on SQLite and Postgres like the exit-record one. CSV export gains the two columns **only if** the existing
exit-record CSV code makes it a few lines; otherwise logged as a follow-up (not a gate item).

**Tests first.** Model/schema round-trip, migration up/down (existing migration test pattern), old rows read false/null,
duplicate-merge keeps the mark, an unrelated update does not clear it.

**Commit:** `feat(portfolio): earnings override mark on positions (EARNINGS-HOLD-TIERS)`

---

## E4 — Frontend shared gate (one reading for every surface)

`frontend/lib/earningsGate.ts`: `earningsGateFor(card, scanTimestamp, { rejectDays, vetoDays, holdCautionDays }, now)` (the scan's three window numbers as one `window` argument: `rejectDays` = `event_window.reject_days`, needed by the red-sentence rule; `vetoDays` = `scanVetoDays`; `holdCautionDays` = `scanHoldCautionDays`) returns the existing
fields plus `zone: 'red' | 'yellow' | 'none'`, `hold: boolean` (yellow), `reason: string | null` (the sentence from the table),
`holdThrough: boolean`. Ageing is unchanged (the distance only shortens; passed → unknown). `veto` stays "red". `scanVetoDays`
keeps its signature and meaning (red threshold) and gains the long-hold rule in its persisted-result fallback; new
`scanHoldCautionDays(eventWindow, context)` mirrors the backend rule (echo first, else derive from `ScanContext.holdMax` via
`sanitizeHoldDays` and `LONG_HOLD_DAYS`, else `null`). `stockEarningsGate` gets the same parameter. `armBlockedReason` covers
red **and** yellow (yellow text: `Holding through earnings — auto-trade will not fire`).

Override store: new `lib/earningsOverrideStore.ts` (Zustand, **no `persist()`**, module-level): `overrides: Record<symbol,
{reason, scanTimestamp}>`, `confirm(symbol, reason, scanTimestamp)`, `isActive(symbol, scanTimestamp)`; `isActive` is true only
when the stored `scanTimestamp` equals the current scan result's timestamp, and `scanStore` clears it where it stores a new scan
result. One helper `earningsActionsFor(gate, overrideActive)` returns `{canPin, canTrack, canPlace, canArm}` so no surface
re-derives it: red → pin/track only with an active override, place/arm never; yellow → pin/track/place yes, arm no; none → all.

**Tests first.** `lib/__tests__/earningsGate.test.ts` extended (zone table, ageing across the yellow/red boundary,
passed-since-scan, old-result fallback with `holdMax` 105 vs Custom, the Step-3 override case); store tests (expires on a new
scan, per-symbol, not persisted); `earningsActionsFor` table.

**Commit:** `feat(earnings-gate): zones, reason text and override store (EARNINGS-HOLD-TIERS)`

---

## E5 — Step 7 and its rail

`step-7-trade-card/page.tsx` and `@contextRail/.../step-7-trade-card/page.tsx` read `earningsGateFor` + `earningsActionsFor`
(already one helper; both receive the same inputs: card, scan timestamp, window `{ rejectDays: event_window.reject_days, vetoDays: scanVetoDays, holdCautionDays: scanHoldCautionDays }`).
- Reason line directly under Final Status (red or yellow); fix the Final Status tooltip so it names earnings when earnings
  is the capping or rejecting component.
- Red: a **Confirm earnings override** control naming the reason ("Earnings in 63d, inside your 105d hold"); after the
  confirmation `togglePin`, `CandidateNav pinDisabled` and the `SendToBrokerDialog` track path unlock for that symbol; Place
  Limit/Market, Arm, Fire now stay disabled with `EARNINGS_VETO_MESSAGE`. The dialog's tracked Portfolio write sends
  `earnings_override: true` plus the reason (E3). Yellow: everything but Arm/Fire works with the warning visible in the
  Place and Track areas.
- `AutoTradeArm` `armBlockedReason` covers both zones.

**Tests first.** Extend `direct-send-stop-gate.test.tsx`, `rail.test.tsx`, `broker-review.test.tsx`: red blocks Place and Arm
even after override, override unlocks only Pin and Track, override disappears on a new scan, yellow allows Place/Pin/Track
and blocks Arm, the rail and Step 7 show the same verdict and text for the same card (a shared fixture asserted on both),
the tracked row carries the mark.

**Commit:** `feat(step-7): earnings reason, yellow warning and red override (EARNINGS-HOLD-TIERS)`

---

## E6 — Steps 4, 5, 6

- **Step 5** (`step-5-vol-events/page.tsx` ~line 233 and `gateSummary.ts`): the Earnings row and gate summary use
  `earningsGateFor` with the same inputs as Step 7 (red threshold from `event_window.veto_days`, yellow end from
  `hold_caution_days`), not `reject_days` alone. Same reason text. A Step 5 test builds one card and asserts Step 5, Step 7,
  the rail, Step 4 and Step 6 agree (zone, day count, sentence), including an **aged** fixture that crosses the yellow/red boundary
  (yellow at scan, red today) and an old-style result (`veto_days` 105, `reject_days` 21, `earningsVeto` true, d 63).
- **Step 4** (`step-4-ranking`) and **Step 6** (`step-6-contracts`): a warning **flag only**. The flag, its zone and its
  title come from `earningsGateFor` with the same window inputs as Step 7 (card, scan timestamp, `scanVetoDays`,
  `scanHoldCautionDays`), **never** from the frozen card fields `earningsHold` / `earningsVeto` / `earningsReason` (those are
  scan-day values and the result is persisted). Step 4 and 6 get the inputs from `scanStore`'s result and context the same
  way Step 7 does. No change to scores, the contract quality score, row status, sorting or the shortlist.

**Tests first.** Step 5 gate tests for red/yellow/none and the old-result fallback; Step 4 and Step 6 render the flag and
leave scores/status byte-identical (a snapshot of the score cells).

**Commit:** `feat(screener): earnings hold flag on Steps 4-6, Step 5 shares Step 7's verdict (EARNINGS-HOLD-TIERS)`

---

## E7 — Stocks UI and Pre-Breakout wording

- `stockEarningsGate` consumers (`StockPositionCard`, `StockSendDialog`/`stockDirectSend.ts`, `PositionEvidence`, Steps 6/7 of
  the stocks path): red blocks the send paths (Place buttons, `StockSendDialog` autoSend), research save and Pin stay open as
  today; yellow shows `You will hold through earnings` and does **not** block sending. Stock broker sending is currently
  blocked by `stockExecutionBlock`; that block is untouched.
- `step-4-prebreakout/SelectedStockContext.tsx`: replace the bare `Earnings days: X · Veto: Y` line with the same wording
  (`Earnings in Xd — <reason>` / `Earnings date not on file`); only the Pullback sub-mode carries earnings fields; Breakout and
  Fib get no earnings data in this phase (separate decision).

**Tests first.** `stockDirectSend*.test.tsx`, `StockPositionCard` and prebreakout tests: red blocks sends, yellow does not and
shows the text, the prebreakout line wording.

**Commit:** `feat(stocks-ui): earnings tiers on stock send paths and Pre-Breakout wording (EARNINGS-HOLD-TIERS)`

---

## Records (coordinator)

`PROJECT_STATE.json`: decision `EARNINGS-HOLD-TIERS-2026-12-09` (reverses the veto-over-hold part of
`STOCKS-PARAMS-PER-HORIZON-2026-10-05` / `STOCKS-HORIZON-P0-SCOPE-2026-10-05` for holds >= 90d); phase entry with the moved
pins; ADR 0001 gets a one-line pointer; `CLAUDE.md` gets one line each for the new store. Audit target: the integrated diff
`origin/main..<branch>`, gate = wrong number in front of a user or on a broker order, or corrupted persisted data
(a zone mis-labelled, a send enabled that must be blocked, an override surviving a new scan, a migration that loses data).
