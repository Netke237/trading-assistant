# MOBILE-ORDER-BLOCK-REASONS: say on the phone why a trade cannot be ordered

Spec (Pocock `/to-spec` template), 2026-12-18. Phase id `MOBILE-ORDER-BLOCK-REASONS`. Builds on MOBILE-P3-PAPER-TRADE (PR #864, merged) and MOBILE-SCAN-RESULTS-812 (PR #838, merged); both are finished, so there is no overlap with open work. Code was read at `cd0023a6`.

Ratings: **size:L** (backend check + list line + phone card box + order-flow hand-over, each with tests; 8-16 h), **complexity:3** (one new read-only API contract shared by three screens and three list builders; no persistence, no new numbers), **P2** (Kenneth is confused by a silent missing button; no wrong number is shown and no order is at risk). **Door: one-way (broker orders)**, see "Door call" below: tickets wait for Kenneth's ok.

## Problem Statement

Kenneth ran a scan on his phone in a Bear regime. The result list showed CAUTION cards. He opened one: there was no way to place a paper order and nothing said why. On the PC, a blocked card says in red why it is blocked and, where allowed, offers an override.

Root cause, from the code at `cd0023a6`:

1. **The phone hides the button without a word.** The trade card screen shows "Prepare paper order" only when the phone's own check `blockReason(card)` finds nothing. That check blocks any card that is not Bullish, is a spread, or has a put. In a Bear regime most cards are Bearish, so the button simply is not drawn. The sentence for this case (`NOT_ORDERABLE`, "Only bullish call options can be ordered from the phone.") exists but is never shown on the trade card screen; it appears only if the user reaches the order screens by another way.
2. **CAUTION was never the reason.** CAUTION does not block an order on the phone or on the PC. The block was the card's direction.
3. **Every other reason is only said late.** The server's gates (stale scan, no contract, earnings red, earnings window not stored, no live quote, no stock stop, REJECT needs confirming, daily position limit) are checked only after the user has pressed Prepare, picked an exit method and reached the review. A card the phone blocks itself never gets that far, so its reason is never seen.
4. **The result list says nothing about ordering.** List cards show status, price, score, regime fit, IV rank, event and reward/risk, but not the direction and not whether an order is possible.
5. **Stock cards** cannot be ordered from the phone at all (paper orders are options-only, Tradier only). The stock trade card says nothing about this either.

## Solution

1. **Every phone trade card gets a "Paper order" box at the top**, above the card's figures. It always says one of these, in plain words:
   - **Ready**: the "Prepare paper order" button, a line saying when this was checked, and that everything is checked again before the fingerprint confirm, with size, daily budget and duplicates checked on review. Earnings "hold through" or "date unknown" warnings are shown here as caution lines.
   - **Needs your OK**: the scan rated it REJECT. The box shows the reason and the checkbox "The scan rated this REJECT. I want to order it anyway." Ticking it shows the button, and the review starts already confirmed (no second surprise refusal).
   - **Blocked**: no contract on the card can be ordered now, neither the card's own nor any listed alternative. The reason in red, plus one line on what you can do ("Run a new scan", "Order it from the PC", "Nothing to do: the rule cannot be overridden"). No button.
   - **Own contract not orderable, another one is**: the card's own contract is refused, but the server ran the same gates for the card's alternatives and at least one passed. The box says "The card's own contract: <reason>", says that another contract on the card passed the same checks (the check stops at the first that passes, so it gives no count), and links to the existing contract step ("Choose another contract"). Every gate runs again for the contract chosen there.
   - **Checking…**, **Needs a connection**, or **Could not check** (with a "Check again" button).
   - On a **stock card**: "Stock orders are not placed from the phone." No request is made.
2. **The box asks the server**, through a new read-only "order check" that runs the same gates the order uses, without creating a draft, writing anything or contacting a broker. So the box reports everything the phone used to find out only at the review: stale scan, red earnings, missing earnings window, no live quote, no stock stop, REJECT, daily limit.
3. **Each list card gets one line**: "Order: blocked: <reason>", "Order: needs your OK: rated REJECT", "Order: own contract: <reason>; open the card to check the other contracts", "Order: open the card for the live check", or "Order: not from the phone" for stock cards. It comes from the stored scan only (no live data), so a list of 30 cards does not make 30 live quote calls.
4. **One set of reasons**: the server owns the reason codes and their plain text. The phone prints the server's words and keeps no reason sentences of its own, so the list line, the card box and the review cannot say different things.

## User Stories

1. As Kenneth on the phone, I want every trade card to say at the top whether I can order it, so that I never wonder whether a button is missing or broken.
2. As Kenneth, I want a Bearish card to say that bearish setups are not validated yet and cannot be ordered, so that I understand it is a rule, not a fault.
3. As Kenneth, I want the Bearish wording to match what the PC says, so that I trust both apps follow the same rule.
4. As Kenneth, I want a spread card to say that only a single call can be ordered from the phone, so that I know to use the PC for spreads.
5. As Kenneth, I want a card whose contract is a put to say puts cannot be ordered from the phone, so that the reason is exact.
6. As Kenneth, I want a card from an earlier trading day to say "Run a new scan" on the card itself, so that I do not walk through the order steps first.
7. As Kenneth, I want a card with earnings inside the reject window to say so, with the days, and to say this cannot be overridden, so that I stop looking for an override.
8. As Kenneth, I want a card whose scan stored no earnings window to say earnings risk cannot be checked and to run a new scan, so that I know what to do.
9. As Kenneth, I want a card with no live quote to say "Try again in market hours", and, when only the card's own contract lacks a quote but another contract has one, to offer that other contract, so that I know whether it is temporary or just this contract.
10. As Kenneth, I want a card with no stock stop below the current price to say so, so that I know the setup has run past its stop.
11. As Kenneth, I want a card that hits the daily new-position limit to say the limit and that it is reached, so that I know why nothing can be ordered today.
12. As Kenneth, I want a REJECT card to ask for my OK on the card, so that the override is where I decide, as on the PC.
13. As Kenneth, I want my REJECT OK on the card to carry into the review, so that the review does not refuse me again for the same thing.
14. As Kenneth, I want the review to keep its own REJECT checkbox if I got there without the card, so that an old link still works safely.
15. As Kenneth, I want a CAUTION card that passes every gate to show the button normally, so that CAUTION is not mistaken for a block.
16. As Kenneth, I want the box to show earnings "hold through" and "date unknown" warnings before I start, so that I see them early.
17. As Kenneth, I want the box to say when the check ran, so that I know it can go out of date.
18. As Kenneth, I want to be told that size, daily budget and duplicate positions are checked at the review, so that a later refusal for those is expected.
19. As Kenneth, I want a "Check again" button when the check failed or I came back later, so that I can refresh it without reloading.
20. As Kenneth, offline, I want the box to say the order check needs a connection, so that I do not read "no button" as "blocked".
21. As Kenneth, I want a stock trade card to say stock orders are not placed from the phone, so that I stop looking.
22. As Kenneth, scanning a result list, I want each card to show "Order: blocked: <reason>" or "needs your OK" or "open the card", so that I can skip blocked ones without opening each.
23. As Kenneth, I want the list line to never say "ready" when it only checked stored data, so that it does not promise an order the live check may refuse.
24. As Kenneth, I want a whole stale run's list to say blocked "earlier trading day" on every card, so that I know to run the scan again.
25. As Kenneth, I want the same wording in the list line, the card box and the review for the same reason, so that the app does not contradict itself.
26. As Kenneth, I want the order screens reached by a direct link to show the same block box instead of the order steps when the whole card is blocked, and to keep the contract step open when only the card's own contract is the problem, so that no path lets me fill in steps for a blocked card and no orderable alternative is hidden.
32. As Kenneth, I want "Choose another contract" offered only when the server has checked that another contract passes, and "blocked" only when none does, so that I am never sent down a path that cannot work nor told "blocked" for a card the server would accept with another contract.
27. As Kenneth, I want the check to never place, draft or record anything, so that opening a card is always safe.
28. As Kenneth, I want the final review and confirm to keep checking every gate as today, so that this change cannot let a blocked order through.
29. As a future agent, I want one table of reason codes with their "what you can do" line, so that a new gate is added in one place.
30. As a future agent, I want a test that fails if the phone gains its own reason sentence, so that phone and server cannot drift.
31. As Kenneth, I want older scan results (from before this change, or a result the app cannot trust) to show "open the card" in the list rather than a guess, so that nothing invented is shown.

## Implementation Decisions

### The reason vocabulary (backend, one table)

- A single table next to the phone order gates maps each refusal code to a short **"what you can do"** line, and marks `reject_unconfirmed` as the one code that asks for the user's OK instead of blocking. The table only words a reason; it never decides whether a card is orderable. That verdict comes only from running the unchanged gate function (below).
- Why the verdict cannot come from the code alone: whether a refusal also applies to other contracts depends on the card, not on the code. For example `no_stop` holds for every contract when the scan stored a structural stop (`exit.finalStop`, which the alternative's plan recompute keeps at the same stock level), but not when it did not (an alternative then gets a flat stop below the price); `no_live_quote` holds for every contract when the stock price cannot be read, but not when only one option quote is missing; and a refusal from the contract gate (`no_contract`, `put_contract`) stops `run_gates` before the earnings, REJECT and daily-limit gates are reached. The refusal's own message (which may carry live figures such as earnings days or the daily limit) stays where the gate builds it today.
- Codes covered: `card_not_found`, `stale_run`, `bearish`, `spread_card` (new), `put_contract` (new), `no_contract`, `earnings_red`, `earnings_unverifiable`, `no_live_quote`, `no_stop`, `reject_unconfirmed`, `daily_count`. Review-only codes (`over_limit`, `duplicate_contract`, `pick_required`, `method_unavailable`, `draft_gone`, `review_changed`, `too_many_attempts`, `passkey_failed`) are not produced by the check; the table may list them for completeness but the check never returns them.
- **Split of `bearish`**: today one code and one sentence cover three different cases. The contract gate keeps the same refusals in the same order and with the same HTTP status, but names them apart: `bearish` (direction is not Bullish), `spread_card` (a spread), `put_contract` (the chosen contract is a put). Only the codes and sentences change; which cards are refused does not. The Bearish sentence says the same rule as the PC: bearish setups are not validated yet, so no opening order is placed for them.
- A test lists every code the gates can raise and fails if one has no table row.

### The order check (backend, read-only)

- New route: `GET /api/phone-orders/checks/{origin}/{id}/{symbol}` (origin one of manual/phone/schedule; id and symbol with the same limits as the existing card reference). Several path segments, so it cannot be caught by the existing `GET /{rec_id}` route; a test pins that the route is reached and that `GET /{rec_id}` still answers `not_found` for a bad id. It needs the passkey session like every other phone-order route. It is a GET, so the edge guard already lets it through and the list of nine allowed phone writes does not change.
- It answers with the **existing** gate function only, unchanged. "Try contract C" below means: run `run_gates` for choice C with REJECT not confirmed; if it refuses with `reject_unconfirmed`, run it once more for C with REJECT confirmed. C **passes** if either run passes; it **needs the OK** if only the second passed; otherwise its result is the refusal of the last run.
  1. Try the card's own contract (`auto`). If it passes without the OK: `ready`. If it passes with the OK: `confirm`.
  2. Otherwise, if the refusal is one that cannot depend on the contract because it is raised before the contract is chosen (`card_not_found`, `stale_run`, `bearish`, `spread_card`: `load_card` and the first checks of `select_contract`, which run for every choice), the answer is `blocked` with that reason; no alternative is tried (each would be refused the same way at the same step).
  3. Otherwise try each alternative the card lists, in the card's order (the same list and indexes the contract step and the server use), and stop at the first that passes. If one passes: `contract`, with the own contract's refusal as the reason, that alternative's index in `orderable_alternative`, and `needs_ok` true when it passed only with the OK. If none passes (or the card lists none): `blocked`, with the own contract's refusal first and then each alternative's refusal code and message.
- So `blocked` means exactly "the preview gates would refuse every contract on this card right now", and `contract` means "the preview gates would accept this alternative right now". Neither claim is worked out by the check itself; both are `run_gates` answers. The review still re-runs every gate for the contract actually chosen, so a later change (quote gone, limit reached) is still refused there.
- Cost: at most 2 × (1 + number of listed alternatives) gate runs, each with the live reads the gates already make; the router's contract choice is already capped at 20. The check runs them one after another and stops at the first pass; it runs only when a card is opened or "Check again" is pressed.
- The gate function is **not refactored**. For each contract tried, the check reports the first blocking reason (the order the gates already run in). Showing every reason at once would mean changing the gate function that stands in front of real paper orders; that is not worth the risk for this phase.
- Response (200 for every check outcome, including `card_not_found`, so the phone always has words to print):
  ```
  { state: "ready" | "confirm" | "contract" | "blocked",
    reasons: [{ code, message, fix }],         // empty for ready/confirm-only; own contract first
    alternatives_tried: [{ index, code, message }],  // only when alternatives were tried and refused
    orderable_alternative: number | null,      // state "contract" only
    needs_ok: boolean,                         // the passing contract needs the REJECT OK
    warnings: [string],                        // earnings hold-through / date unknown; only when the gates passed
    contract: "SYM|STRIKE|YYYY-MM-DD|C" | null,   // the card's own contract, when it could be read
    checked_at: ISO time,
    later: "Size, daily budget and duplicate positions are checked on review." }
  ```
  `warnings` come from the passing run (own contract for ready/confirm, the alternative for contract). Session problems keep today's 401/403 shape; a malformed path is 422.
- It writes nothing and calls no broker: no draft, no exit-method result, no database row, no audit event, no step-up challenge. It does make the same live reads the gates make (per gate run: one option quote, one stock price, one earnings lookup).

### The list line (backend, stored data only)

- Each options candidate in the three result lists (the PC's last manual run, a phone job, a scheduled run) gets an `order_hint`: `{ state: "blocked" | "confirm" | "open_card", code | null, text }`. Stock candidates get `{ state: "not_phone", code: null, text }`.
- It reuses the gates that need no live data, with the same functions the order uses, on the same stored card: the stale/direction/spread/put/contract gate (`select_contract` for `auto`, with the run's finish time), the scan's own earnings value (`scan_earnings`, red zone or window not stored), and the stored REJECT status. `blocked` is given only for reasons that hold for every contract and are at least as strict live: `stale_run`, `bearish`, `spread_card` (raised by `select_contract` before the contract is read, so the same for every choice), and the scan's own earnings value in the red zone or with no window stored (the live `_earnings` is never less strict than `scan_earnings`, and it runs for every choice). Any other refusal from `select_contract` for `auto` (`no_contract`, `put_contract`) never gives `blocked`: it gives `open_card` with that code and the text "own contract: <reason>; open the card to check the other contracts". Otherwise REJECT gives `confirm`; otherwise `open_card` with no code. It never says "ready" and never says another contract will work; only the card's check does. The list builder still evaluates `scan_earnings` and REJECT after a `select_contract` refusal, so a stale or red-earnings card is `blocked` whatever its contract.
- It is computed only for a result that passes the same trust rule the order path uses for that origin; otherwise `order_hint` is null and the phone prints "Order: open the card for the live check". (The phone-job list today does not apply the trust check; the hint must, so an untrusted job result never gets a hint.)
- The scheduled-run and manual-run lists pass candidates through the existing sanitiser; it must keep `order_hint` only when `state` and `code` are from the known sets and `text` is a string, and drop it otherwise.
- Import order: the gates module already imports the run views, so the hint is attached where the lists are assembled without making the run views import the gates module at load time (a late import or assembly in the router is fine; the ticket chooses).

### The phone (frontend)

- **Order check box** on the trade card screen, at the top, for every card: states loading / offline / could-not-check / ready / confirm / contract / blocked / stock, as in Solution 1. The box prints the server's `message`, `fix`, `warnings`, `later` and `checked_at` as sent. It asks once when the card opens and again on "Check again"; it never polls. The order screens reached by a link ask once per card and reuse that answer while moving between steps (in memory only); the review re-runs every gate anyway.
- The phone's own `blockReason` check and its `NOT_ORDERABLE` sentence are removed. The order screens reached by a direct link use the same check: they show the box instead of the steps only for `blocked`; for `contract` they show the box above the steps and keep "Change contract" and the contract step working (the phone does not pre-select the alternative).
- The REJECT checkbox on the card stores the OK in the in-memory order choice (a new `confirmReject` field, default false; nothing is persisted, so no store version or migration is involved). The review's first check sends it. The review keeps its own REJECT checkbox for when the server still answers `reject_unconfirmed`.
- **List line** on each list card from `order_hint` (or "open the card" when it is null).
- The phone's paper-order data module gains one GET function for the check. No other module gets a request method (the existing read-only static and network tests must stay green, updated only to list the new GET).
- The screens print the direction already shown; no number is worked out on the phone.

### Docs

- `docs/architecture.md` "Paper orders": the check route, the new codes, the list line. `docs/mobile/SETUP.md` "Paper orders": what the box says. `GLOSSARY.md`: "order check" (the read-only gate run that says whether a card can be ordered and why).

## Door call

**One-way (broker orders).** The check itself only reads, but the phase touches the paper-order path in three ways: it renames refusal codes produced by the gate that stands in front of real Tradier paper orders, it adds a route to the phone-orders router, and it changes how the REJECT confirmation reaches the order preview. None of these should change which orders go through, and the tests below pin that; but by `board.md` "When unsure, it is one-way", this waits for Kenneth's ok before tickets are cut, and the PR waits for his merge.

## Testing Decisions

- Tests check what a caller or user sees: the check's JSON for a known stored card, the words and controls on screen for a known check answer. No test asserts that one function calls another.
- **Red before green**: each new test is run against the current code first and must fail for the predicted reason (route missing, button absent with no text, codes not yet split, no `order_hint`).
- **Backend, check route** (prior art `backend/tests/test_phone_orders.py`, which already builds stored cards for each origin and fakes the live quote and earnings lookups):
  - One known-answer test per reason: a stored card built to hit exactly that gate returns `blocked` (or `confirm`) with that code, the gate's own message and the table's `fix`.
  - A Bearish CAUTION card from a Bear-regime run returns `blocked` / `bearish` (Kenneth's case), and a Bullish CAUTION card that passes every gate returns `ready` with no reasons.
  - REJECT + daily limit reached returns `blocked` / `daily_count` and lists `reject_unconfirmed`.
  - Own contract with no live option quote, alternative #0 with one (stock price readable): the check returns `contract` / `no_live_quote` with `orderable_alternative` 0; the phone shows "Choose another contract"; exit-methods and preview with alternative 0 pass.
  - Stock price unreadable: `blocked` / `no_live_quote`, with every alternative tried and refused.
  - Card with a stored `exit.finalStop` above the live stock price and alternatives: `blocked` / `no_stop` (every alternative keeps that stop). Card with no `finalStop` whose own stop is above the price: `contract` when an alternative's flat stop passes.
  - Own put contract with red scan earnings and alternatives: the check gives `blocked` (own `put_contract`, alternatives `earnings_red`) and the list line gives `blocked` / `earnings_red`; same with no earnings window stored (`earnings_unverifiable`).
  - Own put contract, daily limit reached, alternatives: `blocked` (alternatives `daily_count`).
  - Bearish or stale card with alternatives: `blocked` and no alternative is tried (counted through the faked live readers).
  - REJECT card whose only passing contract is an alternative: `contract` with `needs_ok` true; the box shows the REJECT checkbox.
  - Nothing is written: position rows, audit events, the draft store, the exit-method store and the broker adapter are unchanged / not called after a check of every state.
  - The route needs the session; a bad origin/id/symbol is 422; `GET /api/phone-orders/<bad id>` still answers `not_found`.
- **Backend, gate parity**: the existing gate tests stay green unchanged except where they assert the old `bearish` code for a spread or a put; those assertions move to the new codes, and the refusal and status must be identical. A test per new code shows the preview and exit-methods routes still refuse those cards.
- **Backend, vocabulary**: every code the gates raise has a table row; the check never returns a review-only code.
- **Backend, list line** (prior art `test_scheduled_run_view.py`, `test_manual_runs.py`, `test_scan_jobs.py`): known stored cards give the expected `order_hint` in each of the three lists; a stale run gives `stale_run` on every card; an untrusted result gives null; a stock run gives `not_phone`; the sanitiser drops a hint with an unknown code. No live fetch is made while building a list (the fakes fail the test if called).
- **Frontend** (prior art `components/mobile/__tests__/TradeCardScreen.test.tsx`, `OrderScreens.test.tsx`, `OrderReview.test.tsx`, `ScanRunScreen.test.tsx`): for each check answer the box shows the right words and only the right control; offline shows the connection line and makes no request; a stock card shows its line and makes no request; ticking the REJECT box shows the button and the review's first preview body carries `confirm_reject: true`; a list card shows each `order_hint` state and the null fallback; the order screens by direct link show the box for a blocked card.
- **No drift**: a static test fails if any phone source file contains its own reason sentence for a gate code (for example the old `NOT_ORDERABLE` text), and the mobile read-only static/network tests stay green.
- **Sabotage check before the PR**: remove the REJECT second pass, flip `blocked` to `ready`, drop the trust check on the job list; the tests above must go red. Recorded in the PR evidence.
- The screen change needs a screenshot or Playwright run in the PR (CI `pr-evidence`).

## Out of Scope

- Ordering Bearish cards, spreads or puts from the phone. The rule stays; only the explanation is new.
- Stock orders from the phone.
- Changing any gate's logic, order or thresholds, or the review/confirm/cancel flow beyond carrying the REJECT OK.
- Showing all failing reasons at once (needs the gate function refactored; possible later phase).
- Moving the PC's trade card onto the server's reason table. The PC keeps its own sentences; this phase only makes the phone's Bearish wording say the same rule. Making the PC read the same table is a separate follow-up.
- The earnings override the PC offers for Pin/Track basket: the phone has no basket.
- Live-checking every card in a list.

## Further Notes

- `PROJECT_STATE.json` still lists MOBILE-P3-PAPER-TRADE and MOBILE-SCAN-RESULTS-812 as `built`, though PRs #864 and #838 are merged. Not changed here; logged as a follow-up.
- Seams: one backend seam (the check route, plus the list builders' output) and one phone seam (the trade card screen and list card rendering a given server answer). Kenneth was not asked to confirm the seams (this session runs without an interview, by brief); they are listed for his ok together with the door question.
