# P01 · #936 phone: figures back on blocked slots and a reason that names the part

[claude · board-worker] Slice plan under #875 / #936, branch `board/trend-validation-p01-9b70732b`, base `integration/trend-validation-875` at 08564a29 (#1029, #1044 and #1054 merged). Door: **one-way** (saved data and the phone order path). Owner merge into the integration branch.

## Authority

- Kenneth 2026-12-22 on #936, decisions 1-10 (PR #1037, GLOSSARY.md "Conflicting contract" / "Unverified contract", ADR 0007):
  - **Decision 2:** a blocked slot keeps its price and days to expiry and a plain reason. The disputed contract name and expiry stay hidden; the bad value is never shown. This **reverses** the figure blanking added by #1029's plan-audit G3 fix. Showing these figures on a blocked slot is decided, not a finding.
  - **Decision 5:** the conflict message names which part disagreed (strike, expiry, call/put, symbol), never the value. It replaces the generic "This card has no usable option contract."
- Kenneth 2026-12-22 in chat, answers to two scope questions (recorded on #936):
  1. **"Mid, bid, ask + DTE"**: the figures that come back are the option's quoted price (`mid`, and `bid` / `ask` where stored) and `dte`. Everything worked out from the contract (entry limit, max fill, premium stop, targets' option price, reward/risk, max profit/loss, breakeven, net debit/credit, stop cost, Greeks, IV figures, scores, open interest, volume, bid-ask width) stays blanked. Name, strike, call/put and expiry stay blanked.
  2. **"All conflicts"**: the part is named for conflicts found when the phone reads the saved copies **and** for conflicts the scan itself caught against the raw option chain. New runs save the part names only (never a value) inside the saved result. No table change. Runs saved before this slice get the plain reason.
- Kenneth 2026-12-20 (Q78 revised): isolated work with synthetic data. No table change, no production row written, no recovery needed.

## Today (base 08564a29)

- `linked_reads._blank` removes every key in `DETAIL_FIELDS` / `ALTERNATIVE_FIELDS` / `LEG_FIELDS` / `PRIMARY_FIGURES` / `ENTRY_FIGURES` / `EXIT_FIGURES` / `TARGET_FIGURES` / `CONTRACT_BLOCKS` and sets `<key>_unavailable: true`. The phone card shows a dash for every one, including `mid` and `dte`. Used by the job and scheduled reads (`linked_reads.check`) and the manual read (`manual_run_view._blank_refused`).
- A blanked slot carries no reason. `phone_order.select_contract` refuses it with `no_contract` / "This card has no usable option contract." because `strike` / `expiry` / `right` are gone. `order_hint` copies that message into the list line; `check_order` copies it into the Paper order box.
- `option_identity` verdicts carry a `Reason` (`missing` / `flagged` / `malformed` / `conflict` / `unsupported`) and nothing about which field disagreed.
- The producer (`routers/scan.py`) stores `TradeCardData.contractIdentity` (`primary`, `legs`, `alternatives[].summary/legs`, each a `Reason` or null). `scan_report_lifecycle._mark_refused_identities` turns it into `_unavailable` markers in the job, scheduled and report copies and then drops `contractIdentity`, so a scan-caught conflict reads back as `flagged` with no reason detail.

## Behavior to build

### 1. Parts vocabulary (`app/data/option_identity.py`)

- `Part = Literal["symbol", "strike", "expiry", "right"]`, fixed order `PARTS = ("symbol", "strike", "expiry", "right")`. Every parts tuple or list anywhere in this slice is de-duplicated and sorted in that order.
- One pure helper `differing_parts(a: Identity, b: Identity) -> tuple[Part, ...]`: the fields whose values differ.
- Words for the user: symbol → "symbol", strike → "strike", expiry → "expiry", right → "call/put".

### 2. The read-time checks name the part (`option_identity`)

Add `parts: tuple[Part, ...] = ()` to `Selection`, `Leg`, `Spread` and `Alternative`. It is set **only** together with `reason == "conflict"`; every other reason keeps `()`. It never changes a reason, a slot's position, or whether a slot is refused.

| Where | Today | Parts |
|---|---|---|
| `_selected`: label `SYM\|STRIKE\|EXPIRY\|R` vs `contractDetails` | conflict | `differing_parts(label identity, details)` |
| `_spread`: a leg's right vs the spread kind | conflict | `("right",)` |
| `_spread`: `single` / no type but legs present | conflict | `()` (structure, no field) |
| `_alternative`: alternative symbol vs the card's | conflict | `("symbol",)` |
| `_alternative`: first leg vs the alternative summary | conflict | `differing_parts(leg, summary)` |
| `_agree_spread` / `_agree_alternative` / `_agree` (job or scheduled copy vs its report) | conflict | when both sides carry an identity: `differing_parts`; for spreads the union over legs whose identities differ; otherwise (a side has no identity, lengths differ, action or qty differ) `()` |
| `validate_option_identity` mode, `_require` envelope checks | whole-result conflict | `()` |

`check_chain_row` and `check_spread_leg` (the producer's checks on the raw chain row) return the reason **and** its parts (a small frozen result type, or a tuple; the implementer picks one and updates both producer call sites):

- `check_chain_row`: row right ≠ expected right → `("right",)`; row `symbol` ≠ symbol → `("symbol",)`; `id` ≠ `SYM|STRIKE|EXPIRY|R`: if the id splits into exactly four pieces, the parts whose piece differs (strike compared as `format_strike(strike)` text); otherwise `()`. Several failing tests → the union (today the first failure wins the reason; the reason stays `conflict`).
- `check_spread_leg`: right mismatch → `("right",)`.
- `malformed` / `missing` / `flagged` → `()`.

### 3. New runs save the parts (`schemas`, `routers/scan.py`, `scan_report_lifecycle`)

- `ContractIdentity` gains `primaryParts: list[Part]` and `AlternativeIdentity` gains `summaryParts: list[Part]`, both defaulting to `[]`, so a `contractIdentity` saved by #1054 (without them) still validates. `primaryParts` is the union of the primary's parts and every primary leg's parts; `summaryParts` is the union of the alternative summary's parts and its legs' parts. These never clear or set a refusal: a slot is refused by its `Reason` exactly as today.
- `_process_symbol` fills them from the parts of step 2, at the same place and with the same alignment as today's verdicts.
- `_mark_refused_identities` (job, scheduled and report copies): when the primary (or any primary leg) is refused and `primaryParts` is non-empty, set `contractIdentityParts: [..]` on the card row; when an alternative is refused and `summaryParts` is non-empty, set `identityParts: [..]` on that alternative row. On the fail-closed path (shape mismatch → all `missing`) no parts are written.
- `scan_report_lifecycle._DOMAINS` gains `contractIdentityParts` and `identityParts`, each the set `{"symbol", "strike", "expiry", "right"}`, so `project()` keeps exactly those words and drops any other item from those lists (a list left with no known word reads as no parts).
- The desktop JSON (`/api/scan/last`, `/api/tradecards`, `scan_sessions.last_result_json`) gains the two list fields inside `contractIdentity`. No frontend change on the desktop.

### 4. Blocked slots keep mid, bid, ask and DTE (`linked_reads`)

- Remove `mid`, `bid`, `ask`, `dte` from `DETAIL_FIELDS`; `dte`, `mid`, `bid`, `ask` from `ALTERNATIVE_FIELDS`; `bid`, `ask`, `mid` from `LEG_FIELDS`. Nothing else leaves the lists.
- **Amended after plan round 1 (G1):** add `stockStopLoss` and `stockStopLossAt` to `EXIT_FIGURES`. Today only `premiumStop` is there, so a blocked primary still shows "Option loss at stock stop (per share)" (`exit.stockStopLoss`, the contract's premium times its stop-cost fraction, i.e. the stop cost in dollars), worked out from the refused contract. It is a contract-derived figure under Kenneth's "Mid, bid, ask + DTE" answer, so it is blanked. (A gap since #1029; `test_linked_reads.STOCK_LEVEL` wrongly lists it as stock-level.)
- The phone card then shows the stored `mid` / `bid` / `ask` / `dte` on a blocked slot and a dash for every other option-contract figure.
- The module docstring and the `PRIMARY_FIGURES` comment say which figures stay and why (decision 2 + "Mid, bid, ask + DTE").
- `test_a_disputed_slot_renders_no_option_contract_figure` keeps checking that no other option-contract number survives. Its allowed set is the stock-level set (`STOCK_LEVEL`, with `exit.stockStopLoss` **removed**) plus exactly `mid`, `bid`, `ask`, `dte` at the contract paths. `exit.timeStopDays` stays in the stock-level set: the phone screen never prints it.

### 5. Every blocked slot carries a plain reason (`linked_reads`, `manual_run_view`)

- One wording function in `linked_reads`, `blocked_reason(parts) -> str`:
  - parts non-empty: `"This contract's {words} did not match its other saved details, so it cannot be quoted, tracked or ordered. Run a new scan."`, with words joined `"expiry"`, `"strike and expiry"`, `"symbol, strike and call/put"`.
  - parts empty: `"This contract's saved details could not be checked, so it cannot be quoted, tracked or ordered. Run a new scan."`
  - It never includes a value.
- Blanking a primary sets `card["contractBlockedReason"]`; blanking an alternative sets `alt["blockedReason"]`. A spread refusal (which blanks the primary) sets `contractBlockedReason` from the spread's parts. Whole-result refusals (`_whole_refusal`, a whole-result verdict reason, a card without a fitting `contractIdentity` in the manual read) use the empty-parts text.
- Which parts a slot's text names:
  - Job and scheduled reads (`linked_reads._apply`): the verdict's parts for that slot (selected, spread, alternative or alternative spread); when those are empty and the slot is refused, the trusted copy's own saved marker (`contractIdentityParts` on the card for the primary, `identityParts` on the alternative), when it is a list of known part words; otherwise none.
  - Manual read (`manual_run_view._blank_refused`): `primaryParts` / `summaryParts` from the card's `contractIdentity`, when they are lists of known part words; otherwise none.
- **No stored row can pre-set a reason or parts**: `linked_reads.check` and `manual_run_view._checked_identities` remove `contractBlockedReason` and `contractIdentityParts` from every card and `blockedReason` and `identityParts` from every alternative of the private copy before deciding, then add only what this read computed. `contractIdentityParts` / `identityParts` are read from the trusted copy before removal.
- The reason only describes; it never unblocks, never changes which slot is refused and never changes the `no_contract` / `identity_unverified` codes.

### 6. The phone shows it (`phone_trade_card`, `phone_order`, frontend)

- `phone_trade_card.options_card_view` adds `contractBlockedReason` (text) at the top level; `_alternatives` adds `blockedReason` (text). Both through `_text` (capped, non-strings → None).
- `phone_order.select_contract`: where it would raise the generic `missing` for the chosen slot, it raises `PhoneOrderRefused("no_contract", <the slot's reason text>)` when the slot carries one (`card["contractBlockedReason"]` for `"auto"`, the listed alternative's `blockedReason` for an index), else the generic message as today. The card-wide gates (`stale_run`, `bearish`, `spread_card`) and `put_contract` run first, unchanged. `order_hint` and `check_order` already pass the message through; no change there beyond what that gives. The `no_contract` row of `ORDER_REASON_FIX` is checked to still read sensibly after the new messages (wording only).
- Frontend (`frontend/lib/mobile/scanJobs.ts`, `components/mobile/ScanJobs/TradeCardScreen.tsx`): the `OptionsCard` type and parser take `contractBlockedReason` (text) and each alternative's `blockedReason`; the trade card's Contract section prints the server's `contractBlockedReason` as a field ("Blocked") when present. The phone writes no reason sentence of its own (`__tests__/mobileReasonWording.static.test.ts` must stay green). `ContractStep` is unchanged: a blocked alternative still has no strike / expiry / right, so `orderableAlternatives` still leaves it out.

## Tests (Python 3.11 and Jest, synthetic only, written red first)

Reuse `tests/test_linked_reads.py`, `tests/test_identity_restore.py`, the #1044 producer tests and fake chain, `tests/test_phone_trade_card.py`, `tests/test_phone_order*.py`, and the mobile Jest tests.

1. **Parts at read time:** for each row of the table in step 2, a synthetic copy that triggers it gives the expected `reason` and `parts` (label strike vs details strike → `("strike",)`; label expiry and right both differ → `("expiry", "right")`; alternative symbol → `("symbol",)`; spread leg right → `("right",)`; job vs report strike differs → `("strike",)`; job vs report qty differs → `()`). Non-conflict reasons always `()`.
2. **Producer parts:** the #1044 2(b) primary-right conflict stores `primaryParts == ["right"]`; a raw row whose `id` expiry differs stores `["expiry"]`; an id with three pieces stores `[]` and stays refused; a spread leg right mismatch stores the right part in `primaryParts`; a coherent run stores empty lists. A #1054-shaped `contractIdentity` without the new fields validates with `[]`.
3. **Saved copies:** the 2(b) run through the job runner and the scheduler stores `contractIdentityParts: ["right"]` on the card row, the report envelope too; an alternative conflict stores `identityParts`. An unknown word in such a list (`"value"`, `"2027-06-18"`) is dropped by the projection and never read as a part.
4. **Figures kept:** a refused primary, alternative and spread leg (job, scheduled and manual origins) render `mid`, `bid`, `ask`, `dte` as stored, and every other option-contract figure (including `exit.stockStopLoss`), the name, strike, right and expiry as unavailable. The pinned render test allows the stock-level set (without `exit.stockStopLoss`) plus exactly those four.
5. **Reason text:** each origin shows `contractBlockedReason` / `blockedReason` with the expected words for a read-time conflict, a scan-caught conflict (new run) and a slot with no parts (`missing`, `flagged` from a #1054-era copy without part markers). A whole-result refusal shows the empty-parts text on every card. A stored row carrying `contractBlockedReason: "Safe to order"` and `identityParts: ["strike"]` on a coherent slot reads with neither (popped), and stays orderable.
6. **Order path:** `load_card` + `select_contract` on a refused own contract raise `no_contract` with the slot's text; on a refused alternative index likewise; with no text, the generic message. `order_hint` shows `own contract: <text>; open the card to check the other contracts`. `check_order` lists the text in `reasons`. A coherent card is orderable exactly as today. Card-wide refusals and `put_contract` win over the slot text as today.
7. **Unchanged paths:** #935 regressions, #1029 linked-reads, #1044 producer and #1054 restore tests pass. Expectations that change because `mid` / `bid` / `ask` / `dte` now survive, or because a refusal message is now specific, are listed one by one in the implementer's report; no other assertion is weakened or deleted.
8. **No leaks:** with the producer's sentinel expiry `"2027-06-18Z-LEAK"` and sentinel id, nothing beyond the fixed part words reaches the card, the reason text, the order hint, a refusal message, `contractIdentity`, a saved copy or a log line.
9. **Bytes:** job, scheduled and `scan_sessions` rows are byte-identical before and after card and order reads.
10. **Frontend:** the parser keeps `contractBlockedReason` / `blockedReason` strings and drops non-strings; `TradeCardScreen` prints the server's text and shows `mid` / `dte` on a blocked contract; a blocked alternative stays out of `ContractStep`. Typecheck clean.

Sabotage (each must turn a test red):
- `mid` (or `dte`) put back into `DETAIL_FIELDS`.
- `stockStopLoss` taken out of `EXIT_FIGURES`.
- `strike` (or `expiry`) taken out of `DETAIL_FIELDS` / `ALTERNATIVE_FIELDS`.
- `blocked_reason` includes the parts' values instead of words.
- `select_contract` ignores the slot's text.
- `check` no longer pops a stored `contractBlockedReason`.
- `_mark_refused_identities` drops the parts.
- `_DOMAINS` accepts any string for `identityParts`.
- `differing_parts` returns the first part only.

## Out of scope (stays open on #936 / #937)

- The desktop screens, the browser-stored scan and every desktop action: the desktop-block slice, screenshots to Kenneth first (decision 6 / Q23).
- The auto-trader (`auto_trader.maybe_fire_on_scan` has no contract check): open point for Kenneth, reported in #1054.
- #1039 desktop login, #937 parity, any production database, broker or recovery operation.

## Done when

- All tests above pass on Python 3.11 (touched suites and the full backend suite, known base failures listed separately), frontend typecheck and Jest green.
- One `/pocock-code-review`, fixed once.
- A clean independent gate-audit round on `origin/integration/trend-validation-875..HEAD`, including the sabotage check.
- A PR into `integration/trend-validation-875` with `Door: one-way (saved data, broker orders)`, labelled `door:one-way` + `waiting-merge`, for Kenneth to merge.
