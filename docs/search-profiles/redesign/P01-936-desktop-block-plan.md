# P01 · #936 desktop block: conflicting and unverified contracts on the desktop screens

[claude · board-worker] Slice plan under #875 / #936, branch `claude/fervent-curie-7ua3hr`, base `integration/trend-validation-875` at cd307a1a (#1029, #1044, #1054 and #1058 merged). Claim `936-DESKTOP-BLOCK`. Door: **one-way** (broker orders). Owner merge into the integration branch.

**Status: screens approved by Kenneth 2026-12-23 with one change (identity stays visible on the desktop, see Authority). Plan audit next.**

## Authority

- Kenneth 2026-12-22 on #936, decisions 1-10 (PR #1037, GLOSSARY.md, ADR 0007): conflicting and unverified contracts are blocked and explained, never repaired, **desktop and phone alike** (1); the slot keeps price and days to expiry and a plain reason, name and expiry hidden (2); refused: quote, track, order, Step 7 / basket, auto-trader arming; never blocked: exits, closes, cancels, emergency controls, risk monitor (3); runs saved before the check read as unverified ("rescan to trade"), including the desktop's restored and browser-stored scan (4); the reason names the part (5); **the desktop block is screen-level** until the desktop login redesign (#1039, on hold) (6).
- Kenneth 2026-12-22, phone scope answer reused for the desktop: figures kept on a blocked slot are **"Mid, bid, ask + DTE"**.
- Q23: screenshots to Kenneth before building. **Kenneth 2026-12-23 in chat, on screenshot 1, verbatim: "even is blocked still show its name and strike etc. Beside it all good go ahead".** So on the desktop a blocked contract **keeps showing its name, strike, call/put, expiry and contract id**, as saved by the scan, next to the BLOCKED reason. This reverses decision 2's "name and expiry stay hidden" **for the desktop screens only**; the phone keeps hiding them until #937 (parity) decides. Everything else in screenshots 1-4 is approved as shown, and "all good" answers questions 2 and 3 with the recommendations (Final Status BLOCKED; Step 6 live picks stay allowed).
- Q78 revised (2026-12-20): isolated work, synthetic data. No table change, no backend data change in this slice.

## Today (base cd307a1a)

- The desktop JSON (`/api/scan/last`, `/api/tradecards`, the run response, `scan_sessions.last_result_json`) carries `identity_checked` and each card's `contractIdentity` (`primary`, `legs`, `alternatives[].summary/legs`, `primaryParts`, `alternatives[].summaryParts`) since #1054 / #1058. Each card also still carries the producer's own values, including a refused contract's name and expiry.
- The frontend has no type for either field and reads neither. `scanStore` keeps the scan object as it arrives (persisted, `version: 19`), so a new scan stored in the browser keeps both keys; a scan stored before #1054 has neither.
- So every desktop screen shows a conflicting contract as normal, and Step 7 can quote, pin, track, send (Place Limit, Right Now — Market, SendToBrokerDialog) and arm it.

## Behavior to build (after approval)

### 1. One pure gate (`frontend/lib/contractIdentityGate.ts`)

Modelled on `lib/earningsGate.ts`. Input: the scan result's `identity_checked` and one card's `contractIdentity`. Output per slot (primary, each alternative):

- `status: 'clear' | 'conflicting' | 'unverified'` and `reason: string | null`.
- `identity_checked !== true` → every slot of every card `unverified`, reason: "This scan was saved before contracts were checked, so its contracts cannot be verified. Run a new scan to trade." (the backend's `unchecked` wording).
- Checked → the primary is `conflicting` when `primary` or any `legs` entry carries a reason; an alternative when its `summary` or any of its `legs` does. **Fail closed:** a checked card with no `contractIdentity`, or whose `legs` / `alternatives` lengths differ from the card's, has every slot `conflicting` with the empty-parts reason.
- Reason text: the same template as the backend `linked_reads.blocked_reason` (parts named in the fixed order symbol, strike, expiry, call/put; never a value). Unknown part words are dropped. A Jest test and a backend test pin the same example sentences, so the two wordings cannot drift.
- `actions`: `canQuote`, `canPin`, `canTrack`, `canPlace`, `canArm`, all `false` unless the slot is `clear`.

### 2. What the screens show (screenshots 1-4)

- **Step 7 header (conflicting primary):** a "Contract blocked" heading above today's strike/right and expiry lines, which stay as saved; days to expiry and option mid stay. Final Status shows a red **BLOCKED** badge in place of PASS / CAUTION / REJECT (question 2). A red "BLOCKED — <reason>" line under Final Status (same place as the earnings note).
- **Contract Details:** Strike, Expiry, Right, Mid (and Bid / Ask where shown), DTE and the contract snapshot id stay; Delta, Theta, IV and Capital at risk show a dash.
- **Every contract-derived figure** on the card (entry limit, max fill, premium stop, stop cost, targets' option prices, R/R, max profit/loss, breakeven, net debit/credit, Greeks, IV, scores) shows a dash. Stock-level figures (stock price, invalidation, stock stop, ATR, stock targets) stay.
- **Alternative contracts:** a blocked alternative row keeps its name (symbol, strike, call/put, expiry), its DTE and Mid, a "BLOCKED" tag in place of the score badge, dashes for Δ, θ, IV and R/R, and the reason in red in place of the alternative's note.
- **Unverified scan (saved before the check):** an amber banner at the top of the Options steps: "Unverified scan — saved before contracts were checked. Its contracts are shown for reference only and cannot be quoted, tracked, pinned, sent or armed. Run a new scan to trade." Contracts stay fully visible (nothing to hide: there is no conflict, only no check). Amber "UNVERIFIED — <reason>" under Final Status.
- **Step 5:** a blocked primary's IV / IV percentile cell shows a dash. **Step 6:** the card's own blocked contract is not fetched and appended to the table (`missingCardContracts` skips it) and is never preselected, so it cannot be picked into Step 7 from there. Other live rows stay pickable (question 3).

### 3. What the screens refuse

On a slot that is not `clear` (the shown card's effective contract):

- **Quote:** Step 7 does not request `/api/quote/option` for it; the Monte Carlo, Arithmetic and estimate buttons that price the contract are disabled with the reason.
- **Pin to basket** disabled, reason as its title and a short line beside it; a basket that already holds such a card refuses it at Track basket (same path as the earnings veto, `resolveBasketCards` / the Track dialog's reject list).
- **Track basket**, **Place Limit**, **Right Now — Market** disabled with the reason; the click handlers also return early (a disabled button is not the only guard); SendToBrokerDialog refuses the row.
- **Auto-trade arm:** `AutoTradeArm` gets the reason through its existing `armBlockedReason` prop.
- **Never touched:** exits, closes, cancels, emergency controls, the risk monitor, Portfolio rows, already-armed strategies (decision 3). Armed strategies are listed for Kenneth in the PR, not changed.
- The user's own Step 6 pick of a different live chain row stays allowed (question 3, answered yes): the gate applies to the scan's own contract only, i.e. when the shown card's effective contract is the scan's primary (no Step 6 pick, or a pick whose id equals the blocked primary's `contract`). A pick that is a different live row is `clear` for the actions, and the header's BLOCKED note does not show for it.

### 4. Types and store

- `types/domain.ts`: `ScanResult.identity_checked?: boolean`, `TradeCardData.contractIdentity?: ContractIdentity | null` with the backend shape. No store `version` bump and no `migrate()` branch: no field is added to what the store writes, the keys already travel inside `scanResult`, and a missing key **is** the "unverified" signal (decision 4). `normalizePersistedScanResult` is checked to keep both keys; a test pins that a stored new-shape scan round-trips them and an old one reads as unverified.

## Tests (Jest, synthetic only, written red first)

1. Gate: clear, conflicting (primary, primary leg, alternative summary, alternative leg), unverified (missing and `false` stamp), fail closed (missing block, short `legs`, short `alternatives`), reason wording per parts set, unknown words dropped, no value ever in the **reason** text (sentinel expiry `2027-06-18Z-LEAK`; the saved identity itself may be shown, per Kenneth).
2. Step 7 page: conflicting primary shows "Contract blocked", the BLOCKED Final Status badge, the saved strike, expiry, right and contract id, Mid and DTE, and dashes for every contract-derived figure; Pin, Track basket, Place, Market, arm disabled and their handlers do nothing; no `/api/quote/option` request. A Step 6 pick of a different live row on the same card is actionable as today; a pick equal to the blocked primary is not.
3. Alternative row: blocked shows its name, Mid, DTE, the BLOCKED tag and the reason, and dashes for Δ, θ, IV, R/R and score.
4. Unverified: banner shown, contract visible, every action refused with the unverified reason.
5. Step 6: a blocked card's own contract is not requested.
6. Store: new-shape scan round-trips both keys; old scan reads as unverified.
7. Unchanged: a clear card behaves exactly as today (existing Step 7, Step 6, basket, send and arm tests pass unchanged). Exits, closes and the risk monitor have no new code path.

Sabotage (each must turn a test red): gate ignores `identity_checked`; Final Status keeps PASS on a blocked card; a Step 6 pick equal to the blocked primary unblocks it; gate ignores alternative legs; fail-closed branch removed; Place handler guard removed (button only); quote fetch not gated; reason built with the value; `missingCardContracts` appends a blocked contract.

## Out of scope

- Server enforcement on the desktop (#1039, on hold): a hand-crafted request can still reach the order endpoints; decision 6 accepts that until the login redesign.
- Backend changes, #937 parity, any production database, broker or recovery operation.

## Questions for Kenneth (answered 2026-12-23)

1. Screenshots 1-4 — approved, except: keep showing the blocked contract's name, strike etc. (Authority).
2. Final Status on a blocked contract shows **BLOCKED** — yes ("all good").
3. A **different** live Step 6 row stays pickable and tradable on a blocked or unverified card — yes ("all good").

## Done when

- Kenneth approved the screens and answered 1-3; plan audit clean.
- All tests above pass, Jest and typecheck green.
- One `/pocock-code-review`, fixed once; a clean independent gate-audit round on `origin/integration/trend-validation-875..HEAD` with the sabotage check.
- A PR into `integration/trend-validation-875`, `Door: one-way (broker orders)`, labelled `door:one-way` + `waiting-merge`, for Kenneth to merge.
