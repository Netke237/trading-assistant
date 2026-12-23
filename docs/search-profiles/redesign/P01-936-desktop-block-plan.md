# P01 · #936 desktop block: conflicting and unverified contracts on the desktop screens

[claude · board-worker] Slice plan under #875 / #936, branch `claude/fervent-curie-7ua3hr`, base `integration/trend-validation-875` at cd307a1a (#1029, #1044, #1054 and #1058 merged). Claim `936-DESKTOP-BLOCK`. Door: **one-way** (broker orders). Owner merge into the integration branch.

**Status: screens approved by Kenneth 2026-12-23 with one change (identity stays visible on the desktop, see Authority). Plan audit round 1: 7 findings, fixed; round 2: 0 gate findings — plan stage clean. Round 2's below-gate notes are folded in as "Implementer clarifications" at the end (no behaviour change beyond them).**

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
- Reason text: the same template as the backend `linked_reads.blocked_reason` (parts named in the fixed order symbol, strike, expiry, call/put; never a value). Parts follow `linked_reads.known_parts`: a list holding any unknown word reads as no parts. A Jest test and a backend test pin the same example sentences, so the two wordings cannot drift.
- `actions`: `canQuote`, `canPin`, `canTrack`, `canPlace`, `canArm`, all `false` unless the slot is `clear`.

### 2. What the screens show (screenshots 1-4)

- **Step 7 header (conflicting primary):** a "Contract blocked" heading above today's strike/right and expiry lines, which stay as saved; days to expiry and option mid stay. Final Status shows a red **BLOCKED** badge in place of PASS / CAUTION / REJECT (question 2). A red "BLOCKED — <reason>" line under Final Status (same place as the earnings note).
- **Contract Details:** Strike, Expiry, Right, Mid (and Bid / Ask where shown), DTE and the contract snapshot id stay; Delta, Theta, IV and Capital at risk show a dash.
- **Every contract-derived figure** on the card (entry limit, max fill, premium stop, stop cost, targets' option prices, R/R, max profit/loss, breakeven, net debit/credit, Greeks, IV, scores) shows a dash. Stock-level figures (stock price, invalidation, stock stop, ATR, stock targets) stay.
- **Alternative contracts:** a blocked alternative row keeps its name (symbol, strike, call/put, expiry), its DTE and Mid, a "BLOCKED" tag in place of the score badge, dashes for Δ, θ, IV and R/R, and the reason in red in place of the alternative's note.
- **Unverified scan (saved before the check):** an amber banner at the top of the Options steps: "Unverified scan — saved before contracts were checked. Its contracts are shown for reference only and cannot be quoted, tracked, pinned, sent or armed. Run a new scan to trade." Contracts stay fully visible (nothing to hide: there is no conflict, only no check). Amber "UNVERIFIED — <reason>" under Final Status.
- **Step 7 pre-trade checklist (context rail, G3):** the page publishes the shown card's identity status with the rail card. For a blocked scan primary the contract gates (IV acceptable, contract score, R:R, spread) show BLOCKED with the reason and no figure; stock gates are unchanged. For an unverified run they show the unverified reason.
- **Step 4 Ranking (G6):** a blocked primary's STOP cell (`stopCostPct` / `stopCostStatus`) shows a dash and sorts as not computed.
- **Step 5 (G7):** a blocked primary's `iv` and `pctl` are nulled at the source (the `gatedRows` memo), so the IV cell, IV bar, IV badge, the gate badge tooltip and the DETAILS text all read "no reading".
- **Step 6 candidate spread snapshot (G5):** for a blocked spread primary, Net D/C, Max Gain, Max Loss and Breakeven show a dash with the reason.
- **Step 6 table:** the card's own blocked contract is not fetched and appended to the table (`missingCardContracts` skips it) and is never preselected, so it cannot be picked into Step 7 from there. Other live rows stay pickable (question 3).

### 3. What the screens refuse

On a slot that is not `clear` (the shown card's effective contract):

- **Quote:** Step 7 does not request `/api/quote/option` for it: not the page's live-quote effect, not the send-time quote in `reviewDirectOrder`, not any TradeCard caller. The Monte Carlo, Arithmetic and estimate buttons that price the contract are disabled with the reason. **Check structure (G2)** and the estimate's automatic structural fetch run stock-only on a blocked slot: no option quote and no contract fields (strike, dte, premium) sent to `getStructuralStop`, so no contract-priced stop cost comes back; the stock stop stays visible.
- **Draft panels:** on a blocked slot `activeDraft` is null, so `SubmissionReview` shows no entry limit, premium stop or other contract figure. `BrokerOrderReview` renders from the page's `brokerReview` state, not `activeDraft`: a review opened before the block cannot reach the broker because `confirmBrokerReview` refuses a blocked slot, and `brokerReviewStaleness` does not build a draft from a blocked card.
- **Pin to basket** disabled, reason as its title and a short line beside it; a basket that already holds such a card refuses it at Track basket (same path as the earnings veto, `resolveBasketCards` / the Track dialog's reject list).
- **Track basket**, **Place Limit**, **Right Now — Market** disabled with the reason; the click handlers also return early (a disabled button is not the only guard), in `placeLimitPaper`, `placeMarketNow`, `reviewDirectOrder` **and** `confirmBrokerReview`, like the earnings veto; SendToBrokerDialog refuses the row.
- **Auto-trade arm:** `AutoTradeArm` refuses **Arm** with the reason. Its existing `armBlockedReason` prop also refuses Fire now for an already-armed order of the same symbol, which decision 3 forbids ("already-armed strategies untouched"), so the identity reason goes through a new prop that refuses Arm only; Fire now and Disarm behave as today.
- **Never touched:** exits, closes, cancels, emergency controls, the risk monitor, Portfolio rows, already-armed strategies (decision 3). Armed strategies are listed for Kenneth in the PR, not changed.
- The user's own Step 6 pick of a different live chain row stays allowed (question 3, answered yes). **Amended after plan round 1 (G1):** the test is made on the **resolved** card, never on the stored pick id. The scan's own contract is shown, and the gate applies, whenever `!card._userOverride` (`applyPickedContract` leaves it unset for no pick, a pick equal to the primary, and a saved pick whose row is not loaded, e.g. after a reload or a Step 6 refresh). Only a resolved card with `_userOverride: true` is `clear` for the actions, and the header's BLOCKED note does not show for it. The same rule applies to each basket card from `resolveBasketCards` and to the Track dialog's reject list.
- **Spread legs after a pick (G4):** `applyPickedContract` keeps the scan card's `spreadType`, `legs`, `netDebitCredit`, `maxProfit`, `maxLoss` and `breakeven`. When the scan primary is blocked (any primary or leg reason, fail closed included), those keep their block **whatever the pick**: the Spread Legs panel marks each leg BLOCKED with the reason and dashes Net debit / credit, Max profit, Max loss and Breakeven; SendToBrokerDialog and the submission draft refuse a spread card whose scan legs are blocked (`canPlace` / `canTrack` false). A user pick on a blocked spread card therefore cannot carry the scan's legs into a track or send.

### 4. Types and store

- `ScanResult.identity_checked?: boolean` (in `lib/scanStore.ts`, where `ScanResult` lives) and `TradeCardData.contractIdentity?: ContractIdentity | null` (`types/domain.ts`) with the backend shape. The fail-closed length check compares `(card.legs ?? []).length` (single cards have no `legs` key and an empty verdict list). No store `version` bump and no `migrate()` branch: no field is added to what the store writes, the keys already travel inside `scanResult`, and a missing key **is** the "unverified" signal (decision 4). `normalizePersistedScanResult` is checked to keep both keys; a test pins that a stored new-shape scan round-trips them and an old one reads as unverified.

## Tests (Jest, synthetic only, written red first)

1. Gate: clear, conflicting (primary, primary leg, alternative summary, alternative leg), unverified (missing and `false` stamp), fail closed (missing block, short `legs`, short `alternatives`), reason wording per parts set, a parts list with any unknown word reads as no parts, no value ever in the **reason** text (sentinel expiry `2027-06-18Z-LEAK`; the saved identity itself may be shown, per Kenneth).
2. Step 7 page: conflicting primary shows "Contract blocked", the BLOCKED Final Status badge, the saved strike, expiry, right and contract id, Mid and DTE, and dashes for every contract-derived figure; Pin, Track basket, Place, Market, arm disabled and their handlers do nothing; no `/api/quote/option` request. A Step 6 pick of a different live row on the same card is actionable as today; a pick equal to the blocked primary is not.
3. Alternative row: blocked shows its name, Mid, DTE, the BLOCKED tag and the reason, and dashes for Δ, θ, IV, R/R and score.
4. Unverified: banner shown, contract visible, every action refused with the unverified reason.
5. Step 6: a blocked card's own contract is not requested; the spread snapshot dashes its four figures.
5a. G1: `pickedContracts = {S: 'OTHER'}` with no loaded rows → the blocked primary shows and every handler does nothing; a loaded different row (`_userOverride`) is actionable; the same for a basket card.
5b. G2: on a blocked card, clicking every pricing button (Check structure, estimate, Monte Carlo, Arithmetic) and every send button sends zero `/api/quote/option` requests and no contract fields to `getStructuralStop`.
5c. G3: the rail's contract gates show BLOCKED with no figure. G4: a pick on a blocked spread card leaves the legs BLOCKED, the four spread figures dashed, and Track / send refused. G6: the Step 4 STOP cell is a dash. G7: the Step 5 tooltip and DETAILS text carry no IV number.
5d. Fire now for an already-armed order stays available while Arm is refused.
6. Store: new-shape scan round-trips both keys; old scan reads as unverified.
7. Unchanged: a clear card behaves exactly as today (existing Step 7, Step 6, basket, send and arm tests pass unchanged). Exits, closes and the risk monitor have no new code path.

Sabotage (each must turn a test red): the own-contract test uses the stored pick id instead of `_userOverride`; Check structure sends the contract; the rail ignores the status; a pick clears the spread-leg block; gate ignores `identity_checked`; Final Status keeps PASS on a blocked card; a Step 6 pick equal to the blocked primary unblocks it; gate ignores alternative legs; fail-closed branch removed; Place handler guard removed (button only); quote fetch not gated; reason built with the value; `missingCardContracts` appends a blocked contract.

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

## Implementer clarifications (from plan round 2, below the gate)

1. Step 5: `pctl` is read at render time from `c?.contractDetails?.ivPercentile`, not from `gatedRows`. Null it with `iv` for a blocked primary (move it into the memo or return a cleaned row), so the "IV PCTL" cell (`data-cell="pctl"`) and the DETAILS text (`pctlFormatted`) show no reading. Test 5c checks that cell.
2. The Place Limit label prints `Place Limit @ $<entry limit>`; on a blocked slot it reads `Place Limit` with no figure. Test 2 names it.
3. Handlers check the gate's `canPlace` / `canTrack` / `canPin` / `canArm` / `canQuote`, never `status === 'clear'`: G4 keeps Track and send refused for a **spread** card whose scan legs are blocked even after a different Step 6 pick. This is stricter than question 3's answer for that one case (the scan's legs would otherwise travel with the pick); the PR says so for Kenneth. For the refusals, "blocked" in G4 means conflicting or unverified; for the display (legs marked BLOCKED, four figures dashed) only conflicting, as §2 keeps unverified contracts fully visible.
4. Fail closed: compare `(card.legs ?? []).length` with `legs`, `(card.alternatives ?? []).length` with `alternatives`, and each alternative's `(alt.legs ?? []).length` with its verdict `legs`; any mismatch blocks every slot on that card.
