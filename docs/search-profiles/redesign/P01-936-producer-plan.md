# P01 · #936 producer: check the original Options candidate before coercion

[claude · board-worker] Slice plan under #875 / #936, branch `board/trend-validation-p01-e8ea3b2a`, base `integration/trend-validation-875` at dc8dc3d8 (#1029 merged). Door: **one-way** (saved data and the phone order path). Owner merge into the integration branch.

## Authority

- Kenneth 2026-12-18 on #936: if contract information contradicts itself, mark the contract unavailable; prevent quoting, tracking or ordering that ambiguous contract; preserve the original saved evidence; keep valid contracts and existing safeguards working.
- Kenneth 2026-12-20 on #936 (Q78 revised): isolated implementation and testing with synthetic data may proceed. This slice changes no schema, writes no production row and needs no recovery.
- Not authorized here: desktop authentication, manual intent ceremonies, the #996 action workflow, any change to the desktop typed scan response or desktop order path, startup/manual restore, any production database, broker or recovery operation.

## Problem

`routers/scan.py` `_process_symbol` builds each Options trade card from raw option-chain rows (`contract` for the primary, `alt_c` for runner-up alternatives) and from `SpreadLeg` objects returned by `_build_spreads`. Before any check runs, it coerces those originals:

- strike: `float(contract["strike"])` then `canonical_strike(...)` rounds to 3 dp, so a raw `110.0004` (or a numeric string `"110"`) becomes a valid-looking `110`;
- expiry: `contract.get("expiry", "TBD")` invents a placeholder;
- right: always derived from `direction` (`"C" if Bullish else "P"`); the row's own `right` is ignored;
- symbol and the row's own `id` label are ignored; the label is rebuilt from the scan symbol;
- legs: `OptionLeg(...)` (Pydantic lax mode) turns an int strike into a float and accepts `True` or `1.0` as `qty`.

The `contract` label and `contractDetails` are then built from the **same** coerced values, so the existing post-coercion check (`option_identity.projection_text` inside `scan_report_lifecycle.persisted_result`) always sees an agreeing pair. A chain row that contradicts itself, or the scan direction, is saved as a coherent contract in the report envelope, the phone job row and the scheduled row, and stays orderable from the phone. All three copies are produced by separate `persisted_result` calls on the same typed result (`run_reported_scan`, `scan_job_runner._execute`, `scan_schedule_scheduler.run_scheduled_entry`), so whatever the producer loses, all three lose identically.

## Behavior to build

### 0. Prerequisite: keep the real scan id in saved copies (amendment after plan round 1)

Found by the implementer before any production change, reproduced by the coordinator at dc8dc3d8: the producer's scan id comes from `audit.new_rec_id()` and looks like `REC-20261222-8BD7BD27`, but `scan_report_lifecycle._safe_string` only accepts `[a-fA-F0-9\-]{8,64}` for `scan_id`, `previous_run_id` and `report_run_id`. Every real Options result is therefore saved with `scan_id: ''` and `scan_id_unavailable: true` in the report envelope, the job row and the scheduled row. `option_identity.read_linked_option_identity` then refuses the whole result (`scan_id` empty → `malformed`), so `linked_reads` (#1029) blanks every contract on every real linked phone job and scheduled card and the phone refuses every order, coherent ones included. It fails closed (no wrong contract is orderable), but it makes this slice's "valid slots stay orderable" unreachable, and `tests/test_linked_reads.py` missed it because it uses a hex id.

Fix: `_safe_string` also accepts the exact `new_rec_id()` shape `REC-[0-9]{8}-[0-9A-F]{8}` (full match) for `scan_id` and `previous_run_id`. `report_run_id` (a UUID from `scan_reports.begin_run`) keeps its current rule. Nothing else changes: rows already saved with a blank `scan_id` stay refused by the linked check (no rewrite, no fallback). Tests: a real `new_rec_id()` survives `persisted_result`; a coherent real producer run is linked and orderable from the phone job and scheduled cards (primary and alternative 0 select); a stored row with `scan_id: ''` / `scan_id_unavailable: true` is still refused; hex ids still pass; lowercase, decorated (`REC-20261222-8BD7BD27;x`, trailing newline), wrong-length and non-ASCII-digit variants are still refused. Sabotage: revert the regex → the coherent linked phone test goes red.

### 1. Pure checks on the originals (`app/data/option_identity.py`)

Two new read-only functions, no coercion, bounded `Reason` vocabulary only (`missing`, `malformed`, `conflict`):

- `check_chain_row(row, *, symbol, right) -> Reason | None` for a primary or runner-up chain row, given the candidate's scan symbol and the right the producer is about to write:
  - `row` must be a `dict` (else `malformed`);
  - `strike` present (`missing`), and `_valid_strike` exactly as it stands (type `int`/`float`, not `bool`, finite, in range, `parse_strike_text(format_strike(s)) == s`); a non-round-tripping value like `110.0004`, a string, `True`, `0`, negative or NaN is `malformed`. The check never calls `float()` or `canonical_strike` first;
  - `expiry` present (`missing`; the producer's `"TBD"` default is never accepted), a `str` matching `YYYY-MM-DD` that round-trips through `date.fromisoformat` (`malformed`);
  - `right` present (`missing`: never inferred from direction), in `C`/`P` (`malformed`), equal to the `right` argument (`conflict`);
  - `symbol`, when present, must equal `symbol` (`conflict`); `id`, when present, must equal `f"{symbol}|{format_strike(strike)}|{expiry}|{right}"` built from the already validated values (`conflict`; a non-`str` id is `malformed`). Absent `symbol`/`id` is not a defect: the chain was fetched for this symbol, and the stored label is built from the validated fields only. Pinned by a test.
- `check_spread_leg(leg, *, right) -> Reason | None` for a `SpreadLeg` (dataclass) before `OptionLeg` construction: same strike and expiry rules on the leg's own attributes, `right` equal to the spread's right (`conflict`), `action` in `BUY`/`SELL`, `qty` of type `int` (not `bool`) and `> 0` (`malformed`).

Neither function returns, logs or formats the rejected value.

### 2. Producer verdict (`routers/scan.py`, `app/schemas`)

- `TradeCardData` gets one Pydantic `PrivateAttr` `_identity_verdict` (default `None`), and `ScanResult` one `PrivateAttr` `_identity_checked` (default `False`). Private attributes are never serialized: the desktop JSON response, `ScanSession.last_result_json` and `_last_result` stay byte-identical (pinned).
- A small frozen dataclass `ProducerVerdict` (in `option_identity`): `primary: Reason | None`, `legs: tuple[Reason | None, ...]` (aligned with `card.legs`), `alternatives: tuple[AltVerdict, ...]` (aligned with `card.alternatives`), where `AltVerdict` has `summary: Reason | None` and `legs: tuple[Reason | None, ...]`.
- In `_process_symbol`, computed from the originals **before** they are coerced, then attached to the finished card:
  - primary: `check_chain_row(contract, symbol=symbol, right=<the right written>)`;
  - primary legs: `check_spread_leg` on each `_primary_sp.legs[k]` with the spread's right (`C` for `bear_call`, `P` for `bear_put`);
  - each runner-up alternative that is appended (the existing skip for missing price/strike/dte is unchanged, and the verdict list is appended in the same loop iteration so positions cannot drift): `check_chain_row(alt_c, ...)`;
  - the bearish alternative spread: its summary is derived from `_alt_sp.legs[0]`, so its `summary` verdict is the first leg's verdict, and its `legs` verdicts are `check_spread_leg` per leg.
- `_execute_scan_core` sets `result._identity_checked = True` on the `ScanResult` it returns. Pydantic v2 keeps model instances in lists without revalidation, and `model_copy` copies private attributes; the implementer verifies both with a real `run_reported_scan` round trip (it returns `result.model_copy(update=...)`).
- The producer itself does **not** change any card value, status, order, count or skip rule. The verdict only affects persisted copies (step 3).

### 3. Persisted copies (`scan_report_lifecycle.persisted_result`)

When `mode == "options"` and the typed `result` has `_identity_checked is True`, before `projection_text` runs on the private `raw` dump, apply the verdicts to that private dump by setting inline markers that `_apply_paths` already honors (a marker `is not False` is kept and its path recorded in `fields_unavailable`):

- primary refused → `contract_unavailable` on the candidate and `contractDetails_unavailable` (which marks `strike`, `expiry`, `right` through `parent_blocked`);
- primary leg `k` refused → `strike_unavailable`, `expiry_unavailable`, `right_unavailable`, `qty_unavailable`, `action_unavailable` on `legs[k]`;
- alternative `j` summary refused → `strike_unavailable`, `expiry_unavailable`, `right_unavailable` on `alternatives[j]`; alternative leg refusals as for primary legs. The alternative dict stays at position `j` with its scores and other fields (no compaction, no reindexing);
- **fail closed**: in a checked result, a candidate with `_identity_verdict is None`, or whose verdict tuple lengths differ from its `legs` / `alternatives` lengths, gets every identity marker above on the primary, every leg and every alternative;
- a result that is not checked (typed results built directly by tests or other callers) keeps today's behavior exactly. Only `_execute_scan_core` results are checked; a test pins that a real producer run reaches all three stores as checked.

Then the existing `projection_text` / `project` flow runs unchanged: a flagged `contract` / `expiry` is not authorized, so its text is omitted with `<key>_unavailable: true`; numeric strike/qty values stay as stored evidence next to their markers, as today for flagged paths. Non-identity figures (scores, prices, greeks, `dte`) are not removed at write time; the phone read layer from #1029 already blanks figures of any slot that carries an identity reason in a linked run, and `phone_order.select_contract` refuses because `expiry` is absent. Stocks mode is untouched.

### 4. No new leaks

Only fixed paths and the existing bounded vocabulary reach `fields_unavailable`, the report diagnostics, the job/scheduled rows and logs. A rejected strike, expiry, right, symbol or id text never appears in any stored copy, response or log line (tested with a sentinel value).

## Tests (Python 3.11, synthetic only, written red first)

Fixture: a frozen Bullish UPS run whose chain rows are coherent `UPS|110.125|2027-06-18|C` (primary) plus two runner-ups (`115` 2027-06-18 C and `120` 2027-07-16 C); a Bearish BRK.B fixture with a coherent `22.5 P` primary, a `bear_call` 25/30 primary spread and a `bear_put` alternative spread. Fake chain provider, fake candles, no network, fake notifications (reuse the `_scan` seam in `tests/test_exact_strike_wire.py`, the `lifecycle` fixture in `tests/test_scan_report_lifecycle.py`, the `env` fixture in `tests/test_scan_job_runner.py`, and the scheduler fixtures in `tests/test_scan_schedule.py`).

1. **Unit, `check_chain_row` / `check_spread_leg`:** coherent rows pass; each defect gives its reason: strike `110.0004`, `"110"`, `True`, `0`, `-1`, NaN; expiry missing, `"TBD"`, `"2027-6-18"`, `"2027-02-30"`; right missing, `"call"`, `P` on a call scan; symbol `MSFT`; id with a different strike, date or right; id not a string; leg qty `True`, `1.0`, `0`, `"1"`; leg action `"buy"`; non-dict row. Absent `symbol`/`id` passes.
2. **Producer, end to end through `_execute_scan_core`** with the fake chain: (a) coherent fixture → every card has a verdict of all `None`, `result._identity_checked` is true, and the desktop `model_dump(mode="json")` / route JSON equals the pre-change output pinned from the same fixture (no private names in it); (b) primary row with right `P` on the Bullish scan → the desktop typed card is unchanged versus today (pinned), the verdict says `conflict` for the primary only; (c) primary strike `110.0004` → `malformed`; (d) runner-up 1 expiry missing → alternative 1 refused at its own position, alternative 0 and the primary unaffected; (e) BRK.B with a primary spread leg `qty=True` → that leg refused, the other leg and the put primary unaffected.
3. **All three copies, same run:** the producer result from 2(b) and 2(d) through `run_reported_scan` (report envelope), `scan_job_runner._execute` (job row) and `scan_schedule_scheduler.run_scheduled_entry` (scheduled row) → in all three stored copies the refused slot has no `contract` / `expiry` text and carries its markers, its path is in `fields_unavailable`, valid slots keep their exact label, strike `110.125` and expiries, and identity availability is identical across the three. The job runner's two `persisted_result` calls (report and job) agree.
4. **Phone:** for the job and the scheduled copy of 2(b): the card shows the primary contract as unavailable, `order_hint` is not orderable, `load_card` + `select_contract("auto")` refuse (`no_contract`); for 2(d): choosing alternative 1 refuses, choosing alternative 0 still selects `UPS` 115 2027-06-18 C.
5. **Fail closed:** a checked result with one card whose `_identity_verdict` is `None`, and one whose verdict has fewer alternative entries than the card → every identity on those cards unavailable in the persisted copy; the other cards unchanged.
6. **Unchanged paths:** an unchecked typed result (built directly) → `persisted_result` output identical to today (pinned); Stocks mode identical; existing #935 regressions and #1029 linked-reads tests still pass.
7. **No leaks:** a sentinel expiry `"2027-06-18Z-LEAK"` and sentinel id text never appear in any stored copy, `fields_unavailable`, report diagnostics, HTTP response or captured log.
8. **Bytes:** stored report, job and scheduled bytes are byte-identical before and after card and order reads.

Fixture dates may be relative to today (so phone freshness checks do not expire the fixture) as long as they stay exact ISO calendar dates; the producer run uses the real `new_rec_id()`. Because a newer completed Options run prunes the earlier run's report, the job and scheduled copies of test 3/4 are each written and read before the next run starts.

Sabotage (each must turn a test red): revert the step 0 regex; skip the verdict in `_process_symbol`; ignore `_identity_checked` in `persisted_result`; treat a missing verdict in a checked result as valid; call `canonical_strike` before the strike check; ignore the row's `right`; drop the verdict of a skipped runner-up so later alternatives shift.

## Out of scope (stays open on #936)

Desktop typed response and desktop order path, startup/manual restore (`restore_from_db`, `/api/scan/last`, `/api/tradecards`, `manual_run_view`) and the phone manual origin, the #996 authentication and manual-intent workflow, browser/phone visual parity, #937, any production database or broker operation. The verdict is not persisted beyond the inline markers, so a restored desktop session cannot re-check its producer evidence; that is the restore slice's problem.

## Done when

All tests above pass on Python 3.11 with the touched suites and the full backend suite (known base failures listed separately) and frontend typecheck green; one `/pocock-code-review` fixed once; a clean independent gate-audit round on `origin/integration/trend-validation-875..HEAD` including the sabotage check; PR into `integration/trend-validation-875` with `Door: one-way (saved data, broker orders)`, labelled `door:one-way` + `waiting-merge`, for Kenneth to merge.
