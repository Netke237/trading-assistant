# P01 · #936 restore: the "checked" stamp, the restored desktop scan and the phone's manual run

[claude · board-worker] Slice plan under #875 / #936, branch `board/trend-validation-p01-8da2f03b`, base `integration/trend-validation-875` at bad8b8aa (#1029 and #1044 merged). Door: **one-way** (saved data and the phone order path). Owner merge into the integration branch.

## Authority

- Kenneth 2026-12-22 on #936 (decisions 1-10, glossary + ADR 0007): conflicting and unverified contracts are blocked and explained, never repaired; refused for quote, track and order. **Decision 4:** runs saved before the check read as unverified ("rescan to trade"). New runs carry a "checked" stamp inside the saved result. No table change, no rewrite of old data.
- Kenneth 2026-12-22 in chat, scope of this slice, verbatim: **"Backend and phone"**. The desktop screens and the browser-stored scan wait for the desktop-block slice (screenshots to Kenneth first, decision Q23).
- Kenneth 2026-12-20 (Q78 revised): isolated work with synthetic data. This slice changes no table, writes no production row, needs no recovery.

## Problem

The producer check from #1044 keeps its result only in private attributes (`TradeCardData._identity_verdict`, `ScanResult._identity_checked`). Those are never serialized, so:

1. **The phone's "Manual run on the PC" card can order a conflicting contract.** `manual_run_view.manual_view` reads the in-memory `scan._last_result` through `model_dump`. The typed card is the coerced, coherent-looking one, and the verdict is invisible. `phone_order._load_result("manual")` loads the same view. A put row on a bullish scan is orderable from the manual origin today.
2. **After a backend restart the check is gone.** `_upsert_session` saves `model_dump_json()` to `scan_sessions.last_result_json`. `restore_from_db` and `/api/tradecards` read it back with no verdict. A restored conflicting contract is indistinguishable from a checked one, and so is a run saved before the check existed.
3. **Phone job and scheduled runs saved before the check are still orderable.** `linked_reads.check` sees no markers in a pre-check copy, so a linked pre-check copy agrees with its report and is orderable, and an unlinked pre-check copy "reads exactly as before". Decision 4 says such runs are unverified.

(Correction to the summary table given to Kenneth in chat: it listed the phone job and scheduled cards as "unchanged". Under decision 4 their **pre-check** runs become unverified too. Runs checked by the producer read exactly as after #1029 / #1044.)

## Behavior to build

### 1. A serialized stamp and per-contract status (`app/schemas`, `routers/scan.py`)

Replace the two private attributes with serialized fields. These become the single source of the check result:

- `ScanResult.identity_checked: bool = False`.
- `TradeCardData.contractIdentity: Optional[ContractIdentity] = None`, where `ContractIdentity` has `primary: Optional[Reason]`, `legs: list[Optional[Reason]]` and `alternatives: list[AlternativeIdentity]`. `AlternativeIdentity` has `summary: Optional[Reason]` and `legs: list[Optional[Reason]]`. `Reason` is the existing `option_identity.Reason` literal. Same shape and alignment as `ProducerVerdict` / `AltVerdict`.
- `_process_symbol` converts the `ProducerVerdict` it already builds into `contractIdentity`, at the same place and with the same alignment. The skip and append rules are unchanged.
- `_execute_scan_core` sets `result.identity_checked = True` where it now sets `_identity_checked`.
- Nothing else ever sets `identity_checked = True`. `restore_from_db`, `/api/tradecards` and every reader only read it. No request body accepts `ScanResult` or `TradeCardData` (checked at plan time: the only inputs are the scan request models). A test pins that `identity_checked` is set by `_execute_scan_core` alone.
- `ProducerVerdict` / `AltVerdict` may stay as the producer's internal type, or be replaced by the models. Either way there is one serialized carrier, and no private copy left that could disagree with it.

This intentionally changes the desktop JSON (`/api/scan/last`, `/api/tradecards`, the run response) by adding these two fields. It reverses the producer slice's "desktop JSON byte-identical" pin, as decided ("desktop data carries each contract's status"). The frontend is **not** touched: no TS type, no store change, no screen change. The browser store keeps the scan object as it arrives, and the extra keys are ignored until the desktop-block slice.

### 2. The desktop saved scan keeps the stamp (`_upsert_session`, `restore_from_db`, `/api/tradecards`)

- `_upsert_session` already dumps the whole result, so the two fields reach `last_result_json` with no code change there. Pinned by a round-trip test: a checked producer result, saved and restored, has `identity_checked: true` and every card's `contractIdentity` exactly as before saving.
- A blob saved before this slice (no `identity_checked` key) restores with `identity_checked: false` and `contractIdentity: null`. It is **still served** (cards visible on the desktop and phone). It is not discarded, and `SCAN_RESULT_SCHEMA_VERSION` is **not** bumped, because a bump would discard old runs instead of showing them as unverified.
- The existing schema-version refusal in `restore_from_db` and `/api/tradecards` is unchanged.

### 3. The phone's manual run reads the stamp (`manual_run_view.manual_view`)

`manual_view` is the one function behind the manual summary, the manual card routes, their order hints and `phone_order._load_result("manual")`. For `mode == "options"`, when the result is trusted, it applies the check to a private copy of the trusted dict:

- `identity_checked` is not `True` → the copy gets `linked_reads.IDENTITY_UNVERIFIED: True` with cause `unchecked` (see 5). Contracts stay visible, and `order_hint` and `load_card` refuse with `identity_unverified`, exactly as for a replaced report.
- Checked → for each card, each slot whose `contractIdentity` entry carries a reason is blanked at its own position with the `linked_reads` blank helpers (`_blank_primary`, `_blank_legs`, `_blank_alternative`; make them public or move them to a shared pure module). A primary-leg reason blanks that leg. A spread primary with any leg reason blanks the primary and every leg, matching the linked-reads structure rule; `spreadType` stays. An alternative summary or alternative-leg reason blanks that alternative.
- **Fail closed:** a checked result whose card has no `contractIdentity`, or one whose `legs` / `alternatives` lengths differ from the card's, has every contract on that card blanked. Other cards are unaffected.
- The two identity fields are removed from the copy the phone sees (the phone card views whitelist keys anyway; this keeps the order path's raw card free of them).
- Stocks mode is untouched.

The blanking is the same as #1029's linked reads (identity and figures). Putting the figures back on blocked slots is the next phone slice (decision 2) and is not part of this one.

### 4. Phone job and scheduled copies carry the stamp (`scan_report_lifecycle.persisted_result`, `linked_reads.check`)

- `persisted_result`: when `mode == "options"` and `result.identity_checked is True`, mark refused slots from `contractIdentity` exactly as `_mark_refused_identities` does now, with the same fail-closed shape check. Then remove `identity_checked` and every card's `contractIdentity` from the private `raw` dump before projection, so the markers stay the only per-slot carrier in saved copies. Then set `identity_checked: True` on the returned dict.
- An unchecked typed result keeps today's persisted output byte for byte: both keys are removed, and no stamp is added. Pinned.
- `linked_reads.check`, for Options: a trusted copy whose top-level `identity_checked` is not `True` gets `IDENTITY_UNVERIFIED` with cause `unchecked`. This covers linked and unlinked copies alike: a pre-check run is unverified whether or not its report survives. **Amended after the code review:** the unchecked copy still runs through today's linked logic first and only adds the marker afterwards. So a linked pre-check copy that disagrees with its report still has the disputed slots blanked, and a failed report read or a non-text source still blanks everything, exactly as #1029 does. The stamp only ever adds a block; it never skips one. A stamped copy goes through today's logic unchanged: unlinked reads as before, linked is compared, and a gone report is unverified with cause `replaced`. When both apply (unchecked, and the report is gone), the cause is `unchecked`.
- `check` already pops `IDENTITY_UNVERIFIED` from the stored copy before deciding. It pops the cause key too, so a stored row can never pre-set either.

### 5. Two plain messages

- The private marker gets a companion private key, `identity_unverified_cause`, set to `"replaced"` (#1029's case) or `"unchecked"` (new). Refusal code `identity_unverified` is unchanged for both, so the phone client needs no change.
- `phone_order.load_card` refusal, `order_hint` text and the `identity_unverified` next-step text become cause-specific:
  - replaced (unchanged wording): "This scan's saved report was replaced by a newer scan, so its contracts cannot be verified. Use the newest run." / "Open the card from the newest run: only its contracts can be checked."
  - unchecked (new): "This scan was saved before contracts were checked, so its contracts cannot be verified. Run a new scan to trade." / "Run a new scan: only checked contracts can be ordered."
- A missing or unknown cause reads as `unchecked`'s wording. It never unblocks.
- No rejected value appears in either message.

## Tests (Python 3.11, synthetic only, written red first)

Reuse the producer fixtures (`tests/test_producer_identity*.py` or wherever #1044 put the UPS / BRK.B runs with the fake chain), `tests/test_linked_reads.py`, and the manual-run tests (`tests/test_manual_run*.py`, `tests/test_phone_order*.py`).

1. **Producer stamp:** a coherent UPS run has `identity_checked: true` and every card's `contractIdentity` all `None`, with lengths equal to its legs and alternatives. The 2(b) primary-right conflict gives `primary: "conflict"`; 2(d) missing runner-up expiry gives `alternatives[1].summary: "missing"`, with alternative 0 and the primary `None`. Both fields appear in the `/api/scan/last` JSON and in `run_scan`'s response. A typed result built directly has `identity_checked: false`.
2. **Desktop round trip:** checked result → `_upsert_session` → `restore_from_db` → `/api/scan/last` and `/api/tradecards` carry the stamp and verdicts unchanged. A pre-stamp blob (current-version JSON with the two keys removed) restores, is served with `identity_checked: false` and `contractIdentity: null`, and is not discarded. A blob below the schema version is still refused, as today.
3. **Phone manual, fresh scan:** 2(b) held in `_last_result` → the manual card shows the primary unavailable, `order_hint` not orderable, and `load_card` + `select_contract("auto")` refuse (`no_contract`). 2(d) → alternative 1 refuses, alternative 0 selects UPS 115 C. Coherent run → orderable as today.
4. **Phone manual, after restart:** the same through `_upsert_session` + `restore_from_db` gives the same results as 3. A pre-stamp blob → the manual summary and card show the contracts and carry `identity_unverified: true`, `order_hint` is blocked with the unchecked text, and `load_card` refuses `identity_unverified` with the unchecked message.
5. **Manual fail closed:** a stamped result with one card whose `contractIdentity` is `null`, and one with one alternative entry too few → every contract on those cards blanked, other cards unchanged.
6. **Job and scheduled copies:** a checked producer run through the job runner and scheduler → the stored copies carry `identity_checked: true` and the existing markers, and no `contractIdentity` key. Linked reads behave exactly as after #1044 (coherent orderable, conflicting refused). The same copies with `identity_checked` removed (pre-check runs) → unverified with the unchecked cause, for both a linked copy whose report is present and an unlinked copy. A stored row that carries `identity_unverified` / `identity_unverified_cause` keys itself → popped and recomputed.
7. **Unchanged paths:** an unchecked typed result through `persisted_result` → output identical to today (pinned). Stocks manual, job and scheduled reads unchanged. The #935 regressions, the #1029 linked-reads tests and the #1044 producer tests pass. Fixtures that stand for **post-check** runs are stamped; fixtures that stand for pre-check runs switch to the unverified expectation. No assertion is weakened or deleted to make a test pass, and every changed expectation is listed in the implementer's report.
8. **No leaks:** with the producer's sentinel expiry `"2027-06-18Z-LEAK"` and sentinel id, nothing reaches the manual card, manual order hint, refusal message, `contractIdentity`, `last_result_json` or a log line beyond the bounded reason words.
9. **Bytes:** `scan_sessions.last_result_json`, job and scheduled rows are byte-identical before and after manual, job and scheduled card and order reads.

Sabotage (each must turn a test red):
- `manual_view` ignores `identity_checked`.
- `manual_view` ignores `contractIdentity`.
- A missing `contractIdentity` in a checked result treated as valid.
- `linked_reads.check` skips the stamp test.
- `persisted_result` stamps unchecked results.
- `_upsert_session` drops the stamp, by excluding the field.
- The unchecked message swapped for the replaced one.
- `restore_from_db` discards pre-stamp blobs.

## Out of scope (stays open on #936 / #937)

- The desktop screens, the browser-stored scan (`scanStore.ts`) and every desktop action (TradeCard quotes, Step 7 / basket, send to broker): the desktop-block slice, screenshots to Kenneth first.
- **The auto-trader.** `run_scan` → `auto_trader.maybe_fire_on_scan` acts on PASS cards of a fresh manual scan, with no identity check. Decision 3 lists "auto-trader arming" as refused. This slice adds the data the auto-trader would need (`contractIdentity`), but does not change the auto-trader. It is reported to Kenneth as an open order path for the desktop-block slice.
- Phone figures back on blocked slots and the specific conflict message (decision 2 and decision 5): the next phone slice.
- #1039 desktop login, #937 parity. Any production database, broker or recovery operation.

## Done when

- All tests above pass on Python 3.11, with the touched suites and the full backend suite (known base failures listed separately), and frontend typecheck is green (no frontend change expected).
- One `/pocock-code-review`, fixed once.
- A clean independent gate-audit round on `origin/integration/trend-validation-875..HEAD`, including the sabotage check.
- A PR into `integration/trend-validation-875` with `Door: one-way (saved data, broker orders)`, labelled `door:one-way` + `waiting-merge`, for Kenneth to merge.
