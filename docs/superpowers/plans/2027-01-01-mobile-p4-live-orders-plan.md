# MOBILE-P4-LIVE-ORDERS: live option orders from the phone (#722)

Builds on MOBILE-P3-PAPER-TRADE (`docs/superpowers/plans/2026-12-11-mobile-p3-paper-trade-plan.md`, shipped).
Line numbers are those of `origin/main` at d5a077d6.
**Door: one-way** (money, broker orders). The PR waits for Kenneth's merge.

## 0. Scope (Kenneth's answers, #722 comment of 2027-01-01)

In:
1. **Tradier live only** (`tradier_live`). `ibkr_live`, `alpaca_live` and `tastytrade_live` stay refused everywhere.
2. **Off by default**. Switched on and off per broker **only on the PC** (Settings), never from the phone.
3. **At most 1 live phone order a day.** The existing limit of 5 new positions a day still applies on top.
4. **At most 1% of `portfolio_value` of live premium a day** from the phone (= $1,000 at $100,000).
5. **Proof gate:** the Tradier live switch cannot be turned on until **10 phone paper orders on Tradier paper were
   filled and their books match, with no mismatch** (section 3.3).
6. **Extra safeguards** (2026-11-29, confirmed 2027-01-01): a **10-second cancel window** after the fingerprint (order
   held, big Cancel button), a **red LIVE banner on every phone screen** while live is on, **limit orders only** for
   live, no second device.
7. From the item body: a **second confirmation step**, an **audit trail** of every live order (who, when, what), a
   **live-vs-paper indicator** on every order screen.

Out: live orders from the PC, the auto-trader or any other path (they stay refused, and tests pin that); other live
brokers; market orders live; stocks, spreads, bearish, closing positions (unchanged from P3); showing live/paper on
the PC Portfolio rows (follow-up); changing the proof bar from the UI.

Kenneth's real Tradier live check is his own (section 7). The PR may merge on automated tests.

## 1. The safety rules

1. **Live is impossible by default.** `BrokerRouter.resolve` keeps refusing every key in `LIVE_BROKER_KEYS`
   (`services/broker_router.py:37-41`) for every caller. The only way through is a **live grant** (3.2): an in-memory,
   single-use token that only the phone live confirm can mint, bound to one attempt id and one exact order, and checked
   again against the switch file immediately before dispatch.
2. **The phone still sends references and choices only** (P3 section 1). The only new choices are
   `account: "paper" | "live"` and `confirm_live: true`. Every number that reaches the broker comes from the server.
3. **Fail closed.** A missing, unreadable or malformed switch file means every live broker is off. A cap that cannot
   be computed refuses the order. A proof check that cannot read the broker counts nothing.
4. **The live path reuses the paper path** (`phone_order.build_preview`, `confirm_order`, `_save_row`, `_send`,
   `broker._submit`, exposure admission, daily risk budget). It adds checks in front of them and does not copy them.

## 2. Facts the build depends on

1. `OptionOrderRequest.broker` is the literal `BrokerKey` of the four paper keys (`routers/broker.py:183, 374`), so
   the desktop `/broker/option-order` refuses `tradier_live` with 422 before any code runs. It stays that way.
2. `broker._submit` (:621) → `_lead_submission` (:566) → `build_router_from_credentials()` → `_dispatch_order` (:87) →
   `_selected_adapter` (:43) → `router.resolve(broker)`. A `ValueError` there becomes `OrderPreflightRefusedError`
   (:104-106) → state `proven-not-submitted`, HTTP 400 (`_failure_response`, :609-618). `_dispatch_order` already
   takes a per-order token the same way (`cell_grant`, :88, :102, :593, `getattr(req, "cell_grant", None)`).
3. `build_router_from_credentials` (`broker_router.py:58-92`) builds only paper adapters. `TradierPaperAdapter`
   (`data/tradier_paper.py:72`) hard-codes `_SANDBOX_BASE` (:16), the governor key `"tradier_paper"` (:112, :208) and
   `broker="tradier_paper"` in its `OrderResult` (:161); its error wording talks about the sandbox (:126-135).
4. The durable attempt store accepts only the four paper brokers (`services/broker_attempts.py:41`, checked at :168).
5. The governor has a `"tradier_paper"` budget (`data/governor.py:432`) and none for live.
6. The credential store already has a `tradier_live` slot (`services/credential_store.py:66`) and the PC Settings page
   already saves it (`frontend/app/(frame)/settings/page.tsx:2170, 2210-2212`).
7. The phone paper flow: `phone_order.build_preview` (:930), `confirm_order` (:1076), `_send` hard-codes
   `broker="tradier_paper"` (:1162), `_broker_adapter()` resolves `"tradier_paper"` for status and cancel
   (:1222-1225), `list_orders` reads attempts `phone-REC-%` (:1278). Attempt id = `phone-<recId>` (:1023).
8. The canonical attempt payload stores `broker`, `instrument`, `quantity`, `order_type`, `limit`
   (`broker.py:422-446`); `_prepared_matches` compares `broker` only when the row's marker has it
   (`broker_attempts.py:316-318`), and the phone's marker has none (`position_writer._prepared_marker`, :401).
9. Days are UTC days in the daily risk service (`services/daily_risk.py:107, 150`) and in the phone's daily count
   (`phone_order._rows_today`, :463).
10. Settings > Risk saves read-modify-write (`routers/risk_settings.py:183-213`). `risk_rules.yaml` is a hashed member
    of the horizon evidence, so the caps do not go there (3.4).
11. The phone guard denies `/settings/credentials`, `/broker`, `/auto-trade`, `/api/stock-scan` for every method
    (`mobile_auth_guard.py:78`) and allows only the listed writes. A read (`GET`) under `/api/phone-orders` passes
    with a session.
12. A closed trade keeps the open row's `rec_id` (`models/closed_position.py:14`, not unique, `qty_closed` :22); a
    partial close leaves the open row with a smaller `qty`.

## 3. Server design

### 3.1 Tradier live adapter

- `data/tradier_paper.py`: the adapter takes `base_url`, `governor_key` and `broker_key` (defaults keep today's sandbox
  values, so every existing caller and test is unchanged). `TradierPaperAdapter` stays the name for paper. New
  `TradierLiveAdapter(token, account_id)` = the same class with `https://api.tradier.com/v1`, governor key
  `"tradier_live"`, broker key `"tradier_live"`, and its own error wording (no sandbox advice). Same `place_order`,
  `get_order`, `cancel_order`, same parsing.
- `data/governor.py`: a `"tradier_live"` budget with the same numbers as `"tradier_paper"`.
- `services/broker_attempts.py:41`: `_BROKERS` adds `"tradier_live"` (the other live keys stay out).
- `services/broker_router.py`: new `build_live_tradier_adapter()` returns a `TradierLiveAdapter` from the
  `tradier_live` credentials (token and account id both non-empty; no environment-variable fallback), else raises
  `LiveBrokerUnavailable`. **`build_router_from_credentials` does not add it** (no router ever holds a live adapter
  unless 3.2 puts it there for one order).

### 3.2 Live switch and live grant — new `services/live_trading.py`

**Switch file**: `backend/config/local_live_trading.yaml`, gitignored (root `.gitignore` and `backend/.gitignore`
next to `local_credentials.yaml`), written atomically with owner-only permissions (as `credential_store`):

```yaml
tradier_live:
  enabled: true
  changed_at: "2027-01-02T10:00:00Z"
  proof: {clean: 10, mismatches: 0, checked_at: "2027-01-02T09:59:58Z"}
```

- `is_enabled(broker_key) -> bool`: read the file fresh on every call (no cache). True only for
  `broker_key == "tradier_live"` with `enabled is True` (a real boolean). Missing file, parse error, wrong types → False.
- `enable(broker_key)`: refuses every key but `tradier_live`; runs the proof check (3.3) and refuses
  (`LiveProofNotMet`, with the counts) unless it passes; refuses when `build_live_tradier_adapter()` raises (no live
  credentials); then writes `enabled: true` with the proof counts. `disable(broker_key)` always succeeds and writes
  `enabled: false`. Both write an audit event (`AuditEventModel`, event `live_trading_enabled` /
  `live_trading_disabled`, with the proof counts).

**Live grant** (in memory, single backend process, like the phone drafts):

- `mint_grant(attempt_id, instrument, quantity, limit) -> str`: a random token stored with those four values and a
  60-second expiry.
- `consume_grant(token, order, attempt_id) -> None`: pops the token (single use, whatever the outcome) and raises
  `LiveGrantRefused` unless: it exists and has not expired; `attempt_id`, `order.option_symbol`, `order.quantity`
  and the limit (as `Decimal(str(order.limit_price)).normalize()`) equal the minted values; `order.sec_type == "OPT"`,
  `order.action == "BUY"`, `order.effect == "OPEN"`, `order.order_type == "LMT"`, `order.tif == "DAY"`; and
  `is_enabled("tradier_live")` is True **at this moment**.

**Dispatch unlock** (`routers/broker.py`):

- New `PhoneLiveOptionOrder(OptionOrderRequest)` with `broker: Literal["tradier_live"]` and `live_grant: str`.
  It is **not** the body type of any route; only `phone_order._send` builds it. `OptionOrderRequest` and
  `/broker/option-order` are unchanged (still paper only).
- `_lead_submission` passes `getattr(req, "live_grant", None)` to `_dispatch_order` (as it does `cell_grant`).
- `_dispatch_order(..., live_grant=None)`: when `broker` is in `LIVE_BROKER_KEYS`, **before** the adapter is chosen,
  exposure admitted or budget reserved: `live_grant` missing → `OrderPreflightRefusedError("live trading via
  '<key>' is not yet activated. ...")` (same text as today, so `phone_order.classify_failure` and the desktop keep
  treating it as provably not sent); grant refused → `OrderPreflightRefusedError("live order refused: <reason>")`.
  Only when the grant is consumed does `_selected_adapter` return `build_live_tradier_adapter()` for
  `tradier_live`; if that build raises (credentials cleared or rotated after the switch went on), `_dispatch_order`
  raises `OrderPreflightRefusedError("live order refused: live credentials missing")` (proven not sent, nothing
  admitted or reserved). Every other live key raises as today. Paper brokers are untouched.
- `phone_order.classify_failure` (:1034) adds `status == 400 and detail.startswith("live order refused")` to the
  pre-submit list (row deleted, `not_sent`).
- **The durable attempt decides first** (round 1 F1). In `phone_order._send`, after `_submit` returns or raises,
  read the attempt `phone-<recId>` fresh (`populate_existing=True`). State `proven-not-submitted` → delete the row
  and answer `not_sent`, whatever the HTTP status or text (this also covers a governor refusal,
  `OrderAdmissionRefusedError` → 502 `proven-not-submitted`, for paper and live alike). State `submitted` / `filled`
  → `classify_reply` on the reply body as today. No attempt row (the claim itself failed: 409/422/503 from
  `_submit` before dispatch) or any other state → the existing text classification (`classify_failure` /
  `classify_reply`) as today. The row is never deleted on text alone when the attempt says `outcome-unknown`,
  `preparing` or `dispatching`.

**PC routes** (new, in `routers/broker.py`, so the guard's `/broker` deny covers them for the phone without a guard
change; a guard test pins 403 for each from the phone):

- `GET /broker/live/tradier` → `{enabled, changed_at, credentials_present, proof: {clean, mismatches, needed: 10,
  checked_at, inspected}, caps: {max_daily_orders, max_daily_notional_pct, max_daily_notional}, used_today: {orders,
  notional}}`. Runs the proof check live (3.3) only when `?check=1`; otherwise returns the stored proof.
- `POST /broker/live/tradier/enable` and `POST /broker/live/tradier/disable` (no body). Enable answers 409 with the
  counts when the proof is not met, 409 when live credentials are missing.

### 3.3 Proof check — `live_trading.paper_track_record(db)`

Reads the newest 50 phone paper attempts (`BrokerAttempt.id LIKE 'phone-REC-%'`, payload `broker == "tradier_paper"`,
state `submitted` or `filled`, usable broker order id). For each, `TradierPaperAdapter.get_order(order_id)` (built
from the paper credentials as today; broker errors make that attempt **unreadable**, it counts neither way):

Let **books** = open row `qty` (0 if no open row) + sum of `ClosedPositionModel.qty_closed` for that `rec_id`.

- **clean**: broker status `filled`, `exec_quantity` a whole number equal to the payload `quantity`, and
  books == `exec_quantity`.
- **mismatch** (round 1 F3): the broker order has **ended** (`filled`, `canceled`, `expired`, `rejected`) and either
  `exec_quantity` is not a whole number, or books != `exec_quantity`; or status `filled` with `exec_quantity` !=
  payload `quantity`. An expired or cancelled DAY order with 0 filled whose row was never reconciled (books 2, broker
  0) is a mismatch; the same order after reconcile removed the row (books 0) counts neither way.
- **not counted**: working / pending / `partially_filled` (not ended), and unreadable (broker read failed).

Passes when `clean >= 10` and `mismatches == 0`. `MIN_CLEAN_PAPER_ORDERS = 10` is a code constant in
`live_trading.py` (changing the bar is a code change, audited). Returns `{clean, mismatches, inspected, unreadable,
passed}`.

### 3.4 Caps — `backend/config/phone_live.yaml`

**Changed during the build (Kenneth in chat, 2027-01-02, #722 comment 8304202535).** The caps were first planned as a
`phone_live` section of `risk_rules.yaml`. That file is hashed into the published horizon evidence
(`config/verdict_files.lock.json` `data_files`), so any change to it makes every adopted cell stale. The caps live in
their own committed file instead, read only by `live_trading.load_caps`, outside the horizon evidence:

```yaml
max_daily_orders: 1
max_daily_notional_pct: 0.01
```

Read fresh on each call (no cache). Missing file or key, unparsable, non-finite,
`max_daily_orders` not an integer ≥ 0, `max_daily_notional_pct` outside `[0, 1]` → live refused (`live_config`), paper
unaffected. `max_daily_notional = max_daily_notional_pct × account_value(config)` (the existing
`portfolio_risk.account_value`).

**Used today** (`live_trading.used_today(db, now)`): attempts with id `phone-REC-%`, payload `broker ==
"tradier_live"`, `created_at` on today's UTC date, state **not** `proven-not-submitted`. `orders` = their count;
`notional` = sum of `quantity × limit × 100` (Decimal). A cancelled or unknown live order still counts (it may have
filled; over-count, never under).

Settings > Risk (`routers/risk_settings.py` model, load and save; the PC Risk form) gains
`phoneLiveMaxDailyOrders` (int ≥ 0) and `phoneLiveMaxDailyNotionalPct` (0–1), saved atomically into
`phone_live.yaml` (never into `risk_rules.yaml`). `account_value` still comes from `risk_rules.yaml`.

### 3.5 Phone preview and confirm with `account`

`routers/phone_orders.py` preview body gains `account: Literal["paper", "live"] = "paper"` and
`confirm_live: bool = False` (strict model; unknown fields still refused). Track only ignores `account` (must be
`"paper"`, else 422).

`build_preview` for `account == "live"` refuses, with these new gate codes, **after** the existing gates:

| code | rule |
|---|---|
| `live_off` | `live_trading.is_enabled("tradier_live")` is False |
| `live_credentials` | `build_live_tradier_adapter()` raises (no live token or account) |
| `live_market` | `order_type != "LMT"` |
| `live_unconfirmed` | `confirm_live` is not True |
| `live_config` | the `phone_live` caps are missing or invalid (3.4) |
| `live_daily_count` | `used_today.orders >= max_daily_orders` |
| `live_over_notional` | fewer than 1 contract fits in `max_daily_notional − used_today.notional` at the limit |

Maximum quantity for live = the smaller of the paper maximum (P3 3.4 step 4) and
`floor((max_daily_notional − used.notional) / (limit × 100))` (Decimal). `quantity` above it → `over_limit` as today.
The review adds `account`, `broker: "Tradier LIVE"` (paper stays `"Tradier paper"`), `live_caps` (count left, notional
left) and the warning "This is a real-money order." Each new code gets an `ORDER_REASON_FIX` row (the existing test
fails without one). The draft stores `account`.

`check_order` and `order_hint` are unchanged (they judge the trade, not the account).

**Confirm** (`confirm_order`) for a live draft:

1. As today: consume the draft, verify the passkey, run the gates again.
2. Take `live_trading.confirm_lock` (one `asyncio.Lock`), held until `_send` returns.
3. Under the lock, re-check `live_off`, `live_credentials`, `live_config`, `live_daily_count`, `live_over_notional` with the draft's
   quantity and limit (a fresh `used_today`). Refused → answer with that code, nothing saved or sent.
4. `_save_row` as today.
5. `_send` with `account == "live"`: `attempt_id = phone-<recId>`; `grant = mint_grant(attempt_id, option_symbol,
   quantity, limit)`; request `PhoneLiveOptionOrder(broker="tradier_live", live_grant=grant, ...)`, all other fields
   as the paper send. Classification unchanged.
6. Audit trail: after `_send` returns (any result), write `AuditEventModel` event `phone_live_order` for the rec id
   with `{credential_id, account: "live", contract, quantity, limit, result, order_id, reason, at}`, and the same
   payload to the JSONL audit log (`services/audit.log_event`). Never fatal (logged on failure, as `log_approval`).
   The durable attempt row is the primary record; this is the readable one. **It survives the rec-id cascades**
   (round 1 F2): the three deletes of `AuditEventModel` by `rec_id` (`phone_order._apply_books` :1325-1328,
   `routers/portfolio.delete_position` :576, `services/history_cleanup.py:64`) add
   `AuditEventModel.event_type != "phone_live_order"`. Nothing else in them changes.

Because the cap re-check and the attempt claim (inside `_submit`) both happen under `confirm_lock`, two live confirms
cannot both pass a cap of 1.

### 3.6 Status, list, cancel, reconcile

- `_broker_adapter()` → `_broker_adapter(broker_key)`: `"tradier_paper"` as today; `"tradier_live"` →
  `build_live_tradier_adapter()` (no switch check: reading and cancelling only remove risk and must work after live is
  turned off). `_read_order`, `cancel_order` and `reconcile_order` pass the attempt payload's `broker`.
- Status and list answers add `account: "paper" | "live"` (from the payload broker).
- New read `GET /api/phone-orders/live` (session like every route; no guard change, it is a GET):
  `{enabled, max_daily_orders, orders_left, notional_left}` for the phone's banner and review screen. No broker call.

### 3.7 Guard

No new phone write. Tests pin: `POST /broker/live/tradier/enable` and `/disable` and `GET /broker/live/tradier` are
403 from the phone; `GET /api/phone-orders/live` passes with a session and is 401 without one; a preview body with
`account: "live"` is still the same allowed write.

## 4. UI

### 4.1 PC Settings

New section "Live orders from the phone" on the Settings page (next to the Tradier Live credentials):
- State: Off / On (since …), credentials present or missing.
- Proof: "Clean paper orders: N of 10 · Mismatches: M", with "Check now" (`GET ?check=1`).
- Switch "Enable Tradier live for the phone": disabled until the proof passes and credentials are present; turning it
  on asks a browser confirm ("Real-money orders from the phone will be possible."). "Turn off" always works.
- Caps today: orders used / limit, notional used / limit, with a link to Settings > Risk where the two caps are edited.

### 4.2 Phone

- **Red LIVE banner** on every screen while `GET /api/phone-orders/live` says enabled (in the mobile shell, above the
  screen frame): "LIVE orders on". Fetched with the other mobile data; unknown (offline, error) shows nothing new.
- **Review (D)**: an account choice Paper / Live (Live shown only when enabled; default Paper). Live shows:
  "Tradier LIVE" in red, "This is a real-money order", the caps left, a checkbox "I understand this is a real-money
  order of $<max loss>" (the second confirmation; sends `confirm_live`), market order unavailable.
  Every order screen shows a chip "PAPER" or "LIVE".
- **10-second cancel window**: after the fingerprint returns the assertion, a live order shows a full-screen
  countdown "Sending in 10 s" with a big "Cancel" button. Cancel (or leaving the screen) drops the assertion and posts
  nothing. At 0 the phone posts `confirm` once. Offline at 0 → nothing is posted, the screen says so. Paper is
  unchanged (no countdown).
- **Status and "My phone orders"** show Paper / LIVE per order.

The phone's writer module stays `lib/mobile/phoneOrders.ts` (one new read `fetchLiveState`; `previewOrder` gains the
two fields). The static and network read-only tests are updated to allow exactly this.

## 5. Tickets

| # | Ticket | Blocked by | Main files |
|---|---|---|---|
| T1 | Tradier live adapter, governor budget, attempt broker allowlist, `build_live_tradier_adapter` | – | `data/tradier_paper.py`, `data/governor.py`, `services/broker_attempts.py`, `services/broker_router.py` |
| T2 | Switch file, proof check, live grant, dispatch unlock, PC `/broker/live/tradier` routes, caps config + Settings > Risk backend fields | T1 | `services/live_trading.py`, `routers/broker.py`, `routers/risk_settings.py`, `.gitignore`s |
| T3 | Phone live preview/confirm, caps, lock, attempt-state classification, audit event (cascade-proof), status/list/cancel/reconcile by broker, `GET /api/phone-orders/live`, guard tests | T2 | `services/phone_order.py`, `routers/phone_orders.py`, `routers/portfolio.py` (audit delete filter), `services/history_cleanup.py`, guard tests |
| T4 | PC Settings section and Risk form fields | T2 | `frontend/app/(frame)/settings/`, `frontend/lib/api.ts` |
| T5 | Phone: LIVE banner, account choice, second confirmation, countdown, Paper/LIVE chips | T3 | `frontend/lib/mobile/phoneOrders.ts`, `frontend/components/mobile/` |
| T6 | Docs: `docs/mobile/SETUP.md` (Live orders), `docs/architecture.md` (mobile + risk rules) | T3, T4, T5 | docs |

## 6. Tests that must exist

- Every live key but `tradier_live` is refused on every path; `tradier_live` is refused by `/broker/option-order`
  (422), by the auto-trader, and by `_submit` with no grant, a wrong grant, an expired grant, a reused grant, a grant
  for another quantity / instrument / limit / attempt, a MKT order, and with the switch off at dispatch time (switch
  turned off between mint and dispatch). Each leaves the attempt `proven-not-submitted` and places nothing (adapter
  double records no call).
- Switch file: missing, unparsable, `enabled: "true"` (string), other key → off. Enable refused below 10 clean, with a
  mismatch, without live credentials; succeeds at exactly 10 clean and 0 mismatches.
- Proof check: each clean / mismatch / not-counted case of 3.3, including a partial close on the PC (open 1 + closed 1
  = 2 filled → clean), a fractional `exec_quantity` (mismatch), a broker read error (unreadable), expired with 0
  filled and the row still there (mismatch), cancelled with 1 of 2 filled and the row not reduced (mismatch),
  cancelled with 0 filled and the row removed (not counted), `partially_filled` still working (not counted).
- Caps: refused at count 1 of 1; notional refused when one contract does not fit; maximum quantity limited by
  notional (known answer: account $100,000, 1% → $1,000 left, limit $3.40 → max 2 contracts; with $700 used → 0 →
  `live_over_notional`); a cancelled and an unknown live attempt both count; a `proven-not-submitted` one does not;
  yesterday's (UTC) does not.
- Two concurrent live confirms with a cap of 1: exactly one reaches `_submit`.
- Confirm re-checks: switch turned off between preview and confirm → `live_off`, nothing saved.
- Live order request agrees with the row (contract, quantity, limit, LMT) and carries `broker: "tradier_live"`.
- Status, cancel and reconcile of a live order use the live adapter, also with the switch off.
- Audit event written for sent, not sent and unknown live results, and still present after a zero-fill cancel
  (reconcile), a PC delete of the row, and history cleanup.
- Attempt-state classification: live credentials cleared after the switch went on → `not_sent`, row deleted,
  nothing placed; a governor refusal (`proven-not-submitted`, 502) → row deleted, paper and live; an
  `outcome-unknown` attempt with a 400 text → row kept, `unknown`; a claim failure with no attempt → today's text
  classification.
- Settings > Risk round-trip edits both caps in `phone_live.yaml` and leaves `risk_rules.yaml` byte-identical when
  only the caps change.
- Enable and disable share one lock: a Turn off pressed while an Enable's proof check runs ends with live off.
- Guard: 3.7.
- Frontend: banner shown only when enabled; Live choice hidden when off; `confirm_live` only with the checkbox; Cancel
  during the countdown posts nothing; exactly one confirm post at 0; offline at 0 posts nothing; read-only tests allow
  exactly the new calls. PC: switch disabled until proof passes.

## 7. Kenneth's checks after merge (not automated)

1. Enter the Tradier live token and account on the PC. Check the proof count; turn the switch on.
2. On the phone: see the red banner; send one live limit order well below the market; see "Working"; cancel it; see
   the Portfolio row disappear. Check the order in Tradier's own app.
3. Try a second live order the same day: refused (`live_daily_count`).
4. Turn the switch off on the PC: the banner goes; Live is no longer offered.
