# PHONE-ORDER-CHECK-NO-ALTS plan (#985)

**Branch:** `board/phone-order-check-no-alts-a64ec9aa` · **Door:** two-way (read-only check; order gates' verdicts unchanged) · size XS · complexity 2 · P3

## Problem (verified on main at the branch point)

`phone_trade_card._items(card, "alternatives")` returns `None` when the stored card has no `alternatives` list (key missing, or not a list). Two callers in `backend/app/services/phone_order.py` take `len()` of it:

1. `check_order` (the loop `for index in range(len(phone_trade_card._items(loaded.card, "alternatives")))`): reached whenever the card's own contract is refused for a reason that is not card-wide. `len(None)` raises `TypeError`, the route answers 500, and the phone shows "Could not check" instead of the real reason.
2. `select_contract` for an index choice (`listed = ...; if not 0 <= choice < len(listed)`): reached from `run_gates` / exit-methods / preview when the phone sends `contract: <index>` for such a card. Same `TypeError` → 500 instead of the `no_contract` refusal.

## Change

- In both places treat a missing list as empty: `phone_trade_card._items(card, "alternatives") or []`.
  - `check_order`: no alternatives are tried; the answer keeps the own contract's real reasons, `alternatives_tried == []`, state `blocked`.
  - `select_contract` with an index: `0 <= choice < 0` is false → `no_contract` refusal (same as an index past the end of a list today).
- No change to `_items`, `run_gates`' gate order or any gate's verdict, `order_hint`, the phone UI, or persisted data.

## Tests (red first, in `backend/tests/test_phone_order_check.py` and `test_phone_orders.py`)

1. Check route: a card stored **without** the `alternatives` key whose own contract has no live quote → 200, `state == "blocked"`, `reasons[0].code == "no_live_quote"` with the gate's message, `alternatives_tried == []`, `orderable_alternative is None`. Fails today with a 500.
2. Same with `alternatives` set to a non-list value (e.g. `None`) → same answer.
3. Order path: `exit-methods` with `contract: 0` on a card without `alternatives` → 422 `no_contract` (today 500).
4. Existing suites stay green (`pytest backend/tests/test_phone_order_check.py test_phone_orders.py test_order_hint.py`, then full `pytest`).

## Acceptance (from #985)

- Regression test fails before the fix, passes after.
- The "Paper order" box shows the reason: the route now returns the reasons body the box already renders (no frontend change needed; the box shows "Could not check" only on a failed request).
- `run_gates` unchanged: its body is not edited; only `select_contract`'s index branch gains the empty-list guard, which turns a crash into the existing `no_contract` refusal.
