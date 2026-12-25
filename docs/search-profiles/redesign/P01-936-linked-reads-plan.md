# P01 · #936 linked reads: cross-copy check on phone job and scheduled reads, and order block

[claude · board-worker] Slice plan under #875 / #936, branch `board/trend-validation-p01-84d9b3d7`, base `integration/trend-validation-875` at d1b72bd8 (#1025 merged). Door: **one-way** (order-adjacent). Owner merge into the integration branch.

## Authority

- Kenneth 2026-12-20 on #936: isolated implementation and testing with synthetic data may proceed; production database changes need verified recovery first (Q78 revised). This slice changes no schema, writes no row and needs no recovery.
- Kenneth 2026-12-21 in chat, asked whether this slice should also block orders on a disagreement: **"Block orders too"**. This is the "prevent quoting, tracking or ordering that ambiguous contract" rule from his #936 comment, applied to the phone order path. It only removes a capability; it adds none.
- Not authorized here: desktop authentication, manual intent ceremonies, the #996 action workflow, producer conversion, startup restore, any production operation.

## Problem

A phone job row (`scan_jobs.result`) and a scheduled row (`scheduled_scan_runs.result_json`) each hold a copy of an Options result that also lives, for the same run, in a saved scan report envelope (`scan_reports`, linked by the result's top-level `report_run_id` / `report_generation` / `report_persistence == "saved"` and `scan_id`). Today the phone card routes and the phone order path read only the job or scheduled copy. If the two copies disagree on a contract (strike, expiry, right, legs, alternative positions), the phone shows and orders whichever copy it happens to read. `app/data/option_identity.read_linked_option_identity` (from #996) already compares the two original byte copies and returns per-slot agreement, but it has no application caller.

## Behavior to build

One shared, read-only function applies the linked check to a trusted Options result for origins `phone` and `schedule`. Every consumer below uses it, so the card the phone shows and the card the order path loads are the same.

1. **Inputs.** The original stored bytes of the job or scheduled result (not the parsed/coerced dict; for a job, the raw stored JSON text as `scan_job_store` holds it), and the raw envelope bytes of the linked report row (not `present_options_report`, not the display reader).
2. **Link states.**
   - *Unlinked*: the original result has no `report_run_id`, or `report_persistence` is not `"saved"`. No cross-copy evidence exists: behavior unchanged (legacy and unsaved runs keep working exactly as today). Tested explicitly.
   - *Linked, report row absent* (pruned or never written). **Correction after plan audit round 1 (G1):** `scan_reports._prune` keeps only `latest_id` and `usable_id` per category, so any later completed Options scan (desktop, phone job or scheduled) deletes the earlier run's report on the same trading day; `stale_run` does not cover that. "Unchanged behavior" would let a contradiction caught in the morning become orderable an hour later. **Kenneth decided 2026-12-21 in chat: "Block them"** (option a, fail closed on the order path). For this state: the card and compact rows still show the stored contracts and figures, and every card/job/scheduled response carries `identity_unverified: true`; `order_hint` returns `blocked` with code `identity_unverified` and the text "blocked: this scan's saved report was replaced by a newer scan, so its contracts cannot be verified. Use the newest run." (the phone already renders hint text, so this is the visible marking); `load_card` raises `PhoneOrderRefused("identity_unverified", <same sentence>)` so every quote, preview, order and tracking flow refuses. In practice only the newest completed Options run stays orderable from the phone. A report-row read error is a whole-result refusal (step 7), not this state. Tested with a real `begin_run`/`finish_run` → `_prune` sequence on the same trading day (a newer completed Options scan prunes the job's report), not a never-written row.
   - *Linked, report present*: call `read_linked_option_identity(source, envelope, run_id=..., generation=...)`.
3. **Verdicts.**
   - A whole-result refusal (`reason` set: malformed envelope, wrong category/run/generation/status, `scan_id` or persistence mismatch, unsupported version, candidate count mismatch) makes **every** candidate's selected contract, legs and every alternative unavailable. Scores, prices, status and other non-identity fields stay as they are.
   - Per candidate: a selected identity with reason `conflict` (or any reason) makes the primary contract unavailable; an alternative conflict makes that alternative unavailable **at its own position** (no compaction, no reindexing); an `alternatives_reason` conflict makes all of that candidate's alternatives unavailable. Agreeing slots are untouched.
   - **Structure conflict (audit G2).** When a candidate-level spread verdict carries any reason (including a leg-count mismatch, where `_agree_spread` returns `legs=()`, or single in one copy and a spread in the other), the **primary contract is unavailable too**, even if the two `selected` identities match, and **every leg in the loaded copy** is blanked whatever legs the verdict carries. The same applies to an alternative whose own spread verdict carries a reason. `spreadType` is **never** removed or neutralised (removing it would let the `spread_card` gate pass). A structure the saved report contradicts can never become a single-call order.
4. **How "unavailable" is applied.** On a private deep copy of the trusted result only (never the stored bytes, never a write): remove the identity values (`contract`, and `strike`, `expiry`, `right` in `contractDetails` / the alternative / the leg; `qty`, `action` on legs) and set the matching `<key>_unavailable: true` flags that `phone_trade_card` already reads as a dash. Removing the values (not only flagging) is what makes `phone_order.select_contract` refuse with `no_contract`, because it reads `strike` / `expiry` / `right` directly.
   - **Contract-derived figures go too (audit G3).** For every unavailable slot, also remove and flag the numbers computed for that contract, so no figure for a disputed contract (and no DTE from which its expiry could be read back) is shown: for the primary, `contractDetails` `mid`, `bid`, `ask`, `delta`, `gamma`, `theta`, `vega`, `iv`, `ivRank`, `ivPercentile`, `dte`, `openInterest`, `volume`, and the candidate's `breakeven`, `maxProfit`, `maxLoss`, `netDebitCredit`, the entry `limit` and the option-price exit figures (`premiumStop`, `estimatedOptionPrice` targets) that `phone_trade_card` renders; for an alternative, its `dte`, `mid`, `bid`, `ask`, `delta`, `score`, `rrRatio`; for a leg, its `bid`, `ask`. The implementer enumerates the exact keys from `phone_trade_card.py` and `compact_candidate` (every option-contract number either renders) and pins the list in a test. Stock-level fields (stock price, stock score, status, direction, regime, events) stay. Under a whole-result refusal this applies to every candidate.
5. **Consumers (all must use the same function):**
   - `routers/scan_jobs.py`: `get_job_card`, `get_scheduled_card`, `get_job` (its `compact_candidate` rows **and** its `order_hint` input), and `get_scheduled_run` via `scheduled_run_view.run_detail` if that detail shows contract identity.
   - `services/phone_order._load_result` for `phone` and `schedule`. Every phone quote, preview, order and tracking flow goes through `load_card` → `_load_result`, so a conflicting contract is refused there (`no_contract`, or `card_not_found` if the whole card can no longer be loaded) and `order_hint` never says the contract is orderable.
   - Manual origin (`_manual_view`) is out of scope: it is an in-memory copy with no job or scheduled sibling. Unchanged.
6. **No new leaks.** Rejected text and arbitrary keys from either copy are never copied into responses, refusal reasons or logs. A refusal carries only the existing bounded reason vocabulary.
7. **Failure of the check itself** (database error reading the report row, decode error): fail closed for that run, i.e. treat as a whole-result refusal for identity, never as "unlinked".

## Tests (synthetic SQLite + in-process ASGI, Python 3.11; written red first)

- Same frozen UPS 110.125 call result stored as job, scheduled row and linked report:
  1. all copies agree → card, compact row, order hint and `load_card` unchanged versus today (pin the current output);
  2. job copy expiry differs from report → job card and compact row show the primary contract as unavailable, `order_hint` is not orderable, `load_card` + `select_contract("auto")` refuse with `no_contract`; the scheduled sibling that agrees is unaffected;
  3. alternative #1 differs only → alternative 0 and 2 keep their identity at their positions, alternative 1 unavailable, choosing it on the order path refuses, choosing 0 still selects;
  4. 115/120 call spread leg disagreement → spread, all legs and the primary unavailable; `spreadType` still present and the order path still refuses;
  4b. job copy `single` 110 call vs report `bear_call` with two legs (same contractDetails) → primary unavailable, `select_contract("auto")` refuses; and the reverse (job spread, report single) with a different leg count → every job leg blanked;
  - tests 2, 3, 4 and 5 also pin that the contract-derived figures listed in step 4 are dashes on the card and absent from the compact row;
  5. envelope for another run id / generation / `scan_id`, malformed envelope, unsupported version, candidate count mismatch → every candidate's identity unavailable, non-identity fields intact;
  6. unlinked result → behavior identical to today (pinned); linked report pruned by a real later scan the same trading day → contracts still shown, `identity_unverified: true`, `order_hint` blocked with `identity_unverified`, `load_card` refuses with `identity_unverified` (G1 decision);
  7. report read raises → fail closed.
- Fresh reads confirm job, scheduled and report bytes are byte-identical before and after every request.
- Sabotage (must each turn a test red): skip the linked check in `_load_result`; treat a pruned report as unlinked; flag without removing values; compact a conflicting alternative; treat a report read error as unlinked.

## Out of scope

Producer conversion at `scan.py`, startup/manual restore, desktop routes and desktop order path, the #996 authentication and manual-intent workflow, browser/phone visual parity, #937, any production database or broker operation. `waiting-merge` on #936 is stale after #1025 but only Kenneth clears it.

## Done when

All tests above pass on Python 3.11 with the full backend suite and frontend typecheck green; one `/pocock-code-review` fixed; a clean independent gate-audit round on `origin/integration/trend-validation-875..HEAD` including the sabotage check; PR into `integration/trend-validation-875` with `Door: one-way (broker orders)`, labelled `door:one-way` + `waiting-merge`, for Kenneth to merge.
