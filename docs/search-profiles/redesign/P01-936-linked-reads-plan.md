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
   - *Linked, report row absent* (pruned or never written): unchanged behavior as well, because absence is not a contradiction; the existing `stale_run` gate already refuses orders from an earlier trading day. Tested explicitly, and the choice is stated in the code comment.
   - *Linked, report present*: call `read_linked_option_identity(source, envelope, run_id=..., generation=...)`.
3. **Verdicts.**
   - A whole-result refusal (`reason` set: malformed envelope, wrong category/run/generation/status, `scan_id` or persistence mismatch, unsupported version, candidate count mismatch) makes **every** candidate's selected contract, legs and every alternative unavailable. Scores, prices, status and other non-identity fields stay as they are.
   - Per candidate: a selected identity with reason `conflict` (or any reason) makes the primary contract unavailable; a spread or leg conflict makes that spread and those legs unavailable; an alternative conflict makes that alternative unavailable **at its own position** (no compaction, no reindexing); an `alternatives_reason` conflict makes all of that candidate's alternatives unavailable. Agreeing slots are untouched.
4. **How "unavailable" is applied.** On a private deep copy of the trusted result only (never the stored bytes, never a write): remove the identity values (`contract`, and `strike`, `expiry`, `right` in `contractDetails` / the alternative / the leg; `qty`, `action` on legs) and set the matching `<key>_unavailable: true` flags that `phone_trade_card` already reads as a dash. Removing the values (not only flagging) is what makes `phone_order.select_contract` refuse with `no_contract`, because it reads `strike` / `expiry` / `right` directly.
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
  4. 115/120 call spread leg disagreement → that leg and spread unavailable, sibling leg untouched;
  5. envelope for another run id / generation / `scan_id`, malformed envelope, unsupported version, candidate count mismatch → every candidate's identity unavailable, non-identity fields intact;
  6. unlinked result and linked-but-pruned report → behavior identical to today (pinned);
  7. report read raises → fail closed.
- Fresh reads confirm job, scheduled and report bytes are byte-identical before and after every request.
- Sabotage (must each turn a test red): skip the linked check in `_load_result`; flag without removing values; compact a conflicting alternative; treat a report read error as unlinked.

## Out of scope

Producer conversion at `scan.py`, startup/manual restore, desktop routes and desktop order path, the #996 authentication and manual-intent workflow, browser/phone visual parity, #937, any production database or broker operation. `waiting-merge` on #936 is stale after #1025 but only Kenneth clears it.

## Done when

All tests above pass on Python 3.11 with the full backend suite and frontend typecheck green; one `/pocock-code-review` fixed; a clean independent gate-audit round on `origin/integration/trend-validation-875..HEAD` including the sabotage check; PR into `integration/trend-validation-875` with `Door: one-way (broker orders)`, labelled `door:one-way` + `waiting-merge`, for Kenneth to merge.
