# MOBILE-P3-PAPER-TRADE: paper option orders from the phone (#721)

Design: `docs/superpowers/specs/2026-12-06-phone-order-workflow/` (screens C, C2, C3, D, E).
Line numbers are those of `origin/main` at 526f6dbb.

## 0. Scope (Kenneth, 2026-12-10/11)

In: **Options only**, **Tradier paper only**, bullish single-leg calls (bearish opens are already refused by
`routers/broker.py:97-99`). One card → exit method → review → passkey → order sent → Portfolio row → order status →
cancel of an unfilled order. "Track only" (row, no order). Limit by default, market under Details.

Out: stocks, spreads, live orders, other brokers, closing positions, changing stops, auto-trade, basket,
editing the limit price or the stop on the phone.

Kenneth's real sandbox send is his own check; the PR may merge on automated tests.

## 1. The safety rule

The phone sends **references and choices, never numbers that reach a broker or the database**: which stored run and
symbol, which contract of that card, a quantity (only at or below the server's maximum), `LMT`/`MKT`, which computed
exit-method row, and a passkey assertion. Every price, stop, target, contract name and cap is read or computed by the
server.

The phone path **reuses** the two existing write paths and adds checks in front of them. It does not copy or bypass
them: `services/position_writer.create_position` (save-time caps, duplicate contract, review fingerprint) and
`routers/broker._submit` (durable attempt, exposure admission, daily risk budget, bearish refusal).

## 2. Facts the build depends on

1. The guard denies `/broker` and every non-listed write for phone requests (`mobile_auth_guard.py:74-82, 336-349`).
2. Background runs (phone job, scheduled) drop `expiry` and `contract`: `scan_report_lifecycle._safe_string`
   (:99-115) keeps only listed string keys. Without expiry there is no contract to order.
3. `/broker/option-order` creates no Portfolio row and checks neither earnings, quote freshness, scan age, stop
   presence nor exit-method pick. Those are browser-only today (`step-7-trade-card/page.tsx:1091-1236`).
4. No broker order-status or cancel code exists. `data/tradier_paper.py` has only `place_order`.
5. `opening_price` accepts only an OCC symbol (`services/daily_risk_hooks.py:28`), while the instrument that must
   match the saved row is the pipe form `SYMBOL|STRIKE|YYYY-MM-DD|C`; `TradierPaperAdapter` converts with `to_occ`.
6. The manual exposure gate does not enforce max concurrent / same symbol (`portfolio_exposure.py:200-213, 316`);
   `create_position` does. So the row must be created first, as on the PC.
7. A hold left behind after its row is deleted counts at full notional (`capacity_positions`).

## 3. Server design

New router `backend/app/routers/phone_orders.py` (prefix `/api/phone-orders`), logic in
`backend/app/services/phone_order.py`. Mounted under the same condition as the mobile-auth router (`main.py:485`).
**Every** route (reads too) resolves the passkey session itself (`svc.lookup_session`), so a direct LAN request without
a session gets 401. Every POST checks the origin like `routers/mobile_auth.py:59-63`.

### 3.1 Card reference

`{origin: "manual"|"phone"|"schedule", id, symbol}`, loaded with the same trust rules as the card routes in
`routers/scan_jobs.py:143-173` (manual: scan id must still be the current one). Mode must be `options`. The loader
returns the raw stored candidate (server side only) and the run's `finished_at`.

`contract`: `"auto"` (the card's own) or the index of an entry in the stored card's `alternatives` that has
`strike`, `expiry`, `right` and no spread legs. For an alternative the trade plan is recomputed server-side with the
function behind `POST /contracts/recompute-plan` (`routers/contracts.py:491`), with the inputs the PC sends
(`step-7-trade-card/page.tsx:914-932`), including the card's `finalStop`.

### 3.2 Gates (one function, run at preview AND again at confirm)

Refuse with a stable `code` and a plain message:

| code | rule |
|---|---|
| `stale_run` | `scan_job_results.is_stale(finished_at)` is true, or `finished_at` is missing |
| `bearish` | card direction is not `Bullish`, right is not `C`, or `spreadType` is a spread |
| `no_contract` | strike, expiry or right missing, or expiry is before today (New York) |
| `earnings_red` | see below |
| `earnings_unverifiable` | the stored card has no usable event window (`event_window.veto_days`) |
| `no_stop` | no finite stock stop > 0 below the live stock price |
| `no_live_quote` | `fetch_contract_quote_async` does not return a live quote (no override on the phone) |
| `reject_unconfirmed` | card `finalStatus` is `REJECT` and the request lacks `confirm_reject: true` |
| `daily_count` | rows created today (UTC) ≥ `max_daily_recommendations` |

Earnings: take the stricter of (a) the scan's value aged by calendar days since the run, as
`frontend/lib/earningsGate.ts:113-148` does, including `card.earningsVeto`; and (b) a fresh earnings-date fetch using
the same source `auto_trader._apply_event_veto` (:288) uses. Red = `0 <= days < veto_days` (veto_days derived as in
`earningsGate.ts:194-203`). Red blocks order **and** Track only (no override on the phone). Yellow and unknown are
shown as warnings and do not block.

### 3.3 Exit methods

`POST /api/phone-orders/exit-methods {ref, contract, method}` with method `ladder|arithmetic|monte_carlo|barrier_race`.
The server builds the inputs the PC builds (`TradeCard/index.tsx:1049-1076` arithmetic, `:1162-1405` Monte Carlo and
race, including the structural-stop step) and calls the functions behind `/contracts/exit-plan`,
`/contracts/first-passage`, `/contracts/structural-stop`. Ladder = the card's own exit targets. Rows follow
`TradeCard/index.tsx:2238-2327`. The result is kept in memory for 15 minutes under a random `result_id` bound to the
session credential, ref and contract. A pick is `{result_id, method, row, stop_basis: "stock"|"premium"}`; `row` may be
null (method alone is valid, as on the PC). A pick is **required** for order and Track only (`pick_required`).

### 3.4 Preview (review screen D)

`POST /api/phone-orders/preview {ref, contract, order_type, quantity|null, pick, confirm_reject, action: "order"|"track"}`

1. Run the gates.
2. Mint `recId` (same shape as the PC's).
3. Build the `PortfolioPositionCreate` body **field for field as the PC does** (`lib/submissionDraft.ts:371-413`,
   `lib/portfolioStore.ts:348-439, 539-544`): stop, structuralStop, targets, exitPlan, dteTotal, scanStockPrice,
   `stopIsUserSet` false, `premiumStopDollar`/`premiumStopPct` null (server global applies), holdMaxDays, picked_* from
   the pick, and for orders `orderType` + `orderLimitPrice`. Limit = the plan's `entry.limit`.
4. Maximum quantity = the smaller of (a) the quantity `preview_position` allows when asked for
   `max_contracts_per_trade`, and (b) for orders, what fits in today's remaining daily risk budget at the order price
   (new read-only `remaining()` on `DailyRiskService`, same arithmetic as `reserve`). Below 1 → refused
   (`over_limit`, with the server's reason). `quantity` null = the maximum; a larger quantity → `over_limit`, never
   silently resized.
5. `preview_position` again with the final quantity; keep its fingerprint.
6. Store a draft in memory (5 min, single use, bound to the session credential) and create a WebAuthn challenge bound
   to the draft.
7. Return: the review numbers (contract, order type, limit, quantity, max quantity, stock stop, max loss = premium ×
   quantity × 100, scan price vs live price, earnings state and warnings, the pick's rows, broker "Tradier paper"),
   `draft_id`, `rec_id`, and the passkey request options.

For market orders `opening_price` is extended to accept the pipe form (converted with `to_occ`) so the same instrument
string passes the daily-risk and row-matching checks.

### 3.5 Passkey on every order

New in `services/mobile_auth.py`: `begin_step_up(credential_id, binding)` and
`finish_step_up(db, assertion, credential_id, binding)`. Challenge kind `"order"` in the existing `ChallengeStore`,
single use, bound to the draft id; `user_verification` REQUIRED at both ends; `allow_credentials` = the session's own
passkey and the asserted id must equal it; sign-count rule as in `finish_login`. It creates no session. Failures return
403 `passkey_failed` (not the login route's 400, which makes the phone wipe its saved data, `passkey.ts:246-248`) and
use their own rate-limit bucket.

### 3.6 Confirm

`POST /api/phone-orders/confirm {draft_id, assertion}`

1. Consume the draft (unknown, expired, used, other credential → 409 `draft_gone`). Verify the passkey. Nothing is
   written before this succeeds.
2. Run the gates again.
3. `create_position(body, db, …, review_fingerprint=draft.fingerprint)`. `ReviewRequired` → 412 `review_changed`, nothing
   saved or sent; the phone previews again. 409/422 from the writer → returned, nothing sent.
4. `action == "track"` → done.
5. Else call `broker._submit("option", OptionOrderRequest(broker="tradier_paper", action="BUY", effect="OPEN",
   quantity=<saved qty>, order_type, limit_price (LMT only), tif="DAY", symbol, option_symbol=<pipe contract>,
   attempt_id="phone-"+recId, saved_rec_id=recId))`. All values come from the draft and the saved row.
6. Classify exactly as `frontend/lib/directOrder.ts:90-116` (port, with the same fixtures): provably not sent → delete
   the row (the existing delete logic) and answer `not_sent` with the broker's reason; accepted → `sent`; anything else →
   keep the row and answer `unknown`. An unhandled exception after the row is saved answers `unknown`, never `not_sent`.
   The phone offers no resend for `unknown`.

Re-posting a consumed draft never places a second order (the draft is gone; the attempt id is unique per recId).

### 3.7 Status and cancel

- `data/tradier_paper.py`: `get_order(order_id)` → `GET /accounts/{acct}/orders/{id}` returning
  `{status, quantity, exec_quantity, avg_fill_price}`; `cancel_order(order_id)` → `DELETE` same URL. Both go through the
  `tradier_paper` governor. Any transport error, non-2xx or unparsable body raises; nothing is inferred.
- `GET /api/phone-orders/{rec_id}`: never reports "no order" while one can still be sent. The GET changes nothing.
  Evaluate in this order:
  1. A **sending marker** for `rec_id` is set (in memory; set by confirm before the draft is consumed, cleared only
     when the confirm handler has finished, in a `finally`) → `sending`.
  2. An unconsumed, unexpired draft holds this `rec_id` (the confirm request may still be on its way) → `sending`.
  3. The attempt `phone-{rec_id}` exists: state `proven-not-submitted` → `not_sent`; preparing, dispatching,
     outcome-unknown, or no usable order id → `unknown`; otherwise ask Tradier and report
     `working|partially_filled|filled|canceled|rejected|expired`, or `unreadable` when the broker query fails.
  4. No attempt, but the row has `prepared_order` set (saved for an order, e.g. the backend stopped between saving and
     claiming) → `unknown`.
  5. No attempt, row without `prepared_order` → `tracked`.
  6. No attempt and no row → `not_sent`.
  The phone shows `sending` as "Still sending", polls, and offers no resend.
- `GET /api/phone-orders`: phone attempts of the last 7 days (rec id, label, quantity, order type, limit, created), no
  broker calls.
- `POST /api/phone-orders/{rec_id}/cancel`: requires the session, no passkey (it only removes risk). Calls
  `cancel_order`, then `get_order`. If the order is not yet terminal → `cancel_requested`, nothing changed.
- `POST /api/phone-orders/{rec_id}/reconcile`: re-reads the order and applies the books. Cancel calls the same function.
  Tradier sends quantities as decimals. `exec_quantity` must be a whole number (`float(x).is_integer()`, else the
  order is `unreadable` and nothing changes) and is converted with `int()` **before** it is compared, stored in `qty`
  or passed to `_cap_rungs_to_qty` (a float there raises `TypeError`).
  It acts **only** on a terminal broker status (`canceled|expired|rejected`) with a finite `exec_quantity` in
  `[0, ordered)`. What is released depends on that **broker evidence**, not on the row still existing. The row change
  and the `ExposureHold` delete happen **in one transaction under the exposure lock** (`lock_exposure`, deleting the
  hold in that session, not through `release_hold`, which opens its own):
  - `exec_quantity == 0`: row still linked (`order_attempt_id == "phone-{rec_id}"`) with the ordered quantity → delete
    it (with its audit events, as the delete route does) and the hold. Row already gone (removed or closed on the PC,
    or deleted by an earlier run) → delete the hold. Then release the daily reservation
    (`daily_risk.resolve(..., definitely_not_submitted=True, outcome="canceled-unfilled")`), on **every** run that
    reaches this branch, so a run that failed after the first transaction is repaired by the next one (`resolve` is
    idempotent for a released attempt; a "not reserved" error is ignored as `broker.py:834` does).
  - `0 < exec_quantity < ordered`: row still linked with the ordered quantity → set `qty = exec_quantity` and, if
    `avg_fill_price` is finite and > 0, `entry_price` to it, cap the take-profit rungs to the new quantity
    (`targets = _cap_rungs_to_qty(targets, exec_quantity)`, `routers/portfolio.py:300`, as every quantity edit does at
    `:469-473`), and delete the hold. Row already adjusted to
    `exec_quantity` or gone → delete the hold. The daily reservation is kept (over-counts for today, never under).
  - A row that exists but was edited to anything else is left alone, nothing is released, and the answer says so.
  Running it twice is harmless. A filled order is never touched.

Known limit (same as on the PC): a DAY order that expires while nobody opens it on the phone leaves its row until the
status screen is opened or the row is removed on the PC.

### 3.8 Guard

Extend the phone write allowlist in `mobile_auth_guard.py` with exactly: `POST /api/phone-orders/exit-methods`,
`/preview`, `/confirm`, and `/{rec_id}/cancel`, `/{rec_id}/reconcile` where `rec_id` is `REC-<13 digits>-<4 [A-Z0-9]>`
(the exact shape minted in 3.4). Update `PHONE_WRITES_TEXT` and the pinned tests. `/broker`, `/auto-trade`,
`/settings/credentials`, `/api/stock-scan`, `/api/portfolio` writes stay refused.

### 3.9 Stored results and card

`_safe_string` keeps `expiry` (strict `YYYY-MM-DD`) and `contract` (strict option label). The phone card whitelist
(`services/phone_trade_card.py:108`) adds `earningsHold`, `earningsReason`, `alternatives` (strike, expiry, right, dte,
mid, delta, score, contractConfidence, rrRatio, reason) and `exit.finalStop`. `cell_grant` and every other excluded
field stay excluded. Runs stored before this change have no expiry: the order screen says "Run the scan again".

## 4. Phone UI

New writer module `frontend/lib/mobile/phoneOrders.ts` (the fourth; update both mobile read-only tests so exactly the
new calls are allowed). Screens under `components/mobile/Order/`, hash routes
`#/order/<origin>/<id>/<SYM>[/exit|/contract|/review]` and `#/order/status/<recId>`.

- The existing read-only card screen stays as it is and gains one button, "Prepare paper order", for bullish options
  cards. It is the "Details" view.
- **C**: contract, delta / IV rank, limit, stock stop, quantity, max loss, event checks, "Exit method" row, "Change
  contract", "Details", Market-order toggle. Main button disabled until a method is picked. "Track only (no order)".
  Fits 375×667 with the main button reachable at every size.
- **C2**: the four methods, Calculate buttons, selectable rows, "Judged on".
- **C3**: the card's contract plus alternatives; choosing another clears the pick.
- **D**: "Re-checked just now", broker Tradier paper, order table, quantity with a minus button only, pick, warning "No
  stop-loss order is sent to the broker. The stop is an alert only.", REJECT confirmation checkbox when needed,
  "Confirm with fingerprint".
- **E / status**: Working / Filled / Partly filled / Cancelled / Not sent / Unknown ("Order status unknown - check your
  broker before sending again"), "Cancel order" while working, "Done". "My phone orders" list reachable from the Scan tab.
- Offline: all order controls are disabled and nothing is queued or retried. A lost confirm response sends the phone to
  the status screen for that `rec_id`; it never re-posts.

## 5. Tickets

| # | Ticket | Blocked by | Main files |
|---|---|---|---|
| T1 | Stored results keep expiry/contract; card whitelist additions | – | `scan_report_lifecycle.py`, `phone_trade_card.py` |
| T2 | Tradier `get_order`/`cancel_order`; `opening_price` accepts pipe form | – | `data/tradier_paper.py`, `daily_risk_hooks.py` |
| T3 | Passkey step-up | – | `services/mobile_auth.py` |
| T4 | Card loading, gates, exit methods, preview, daily `remaining()` | T1, T2, T3 | `services/phone_order.py`, `routers/phone_orders.py`, `daily_risk.py`, `main.py` |
| T5 | Confirm, status, list, cancel, reconcile; guard allowlist | T4 | same + `mobile_auth_guard.py` |
| T6 | Phone writer module; screens C, C2, C3 | T5 | `lib/mobile/`, `components/mobile/Order/` |
| T7 | Screens D, E, status, order list; offline rules | T6 | same |
| T8 | Docs: `docs/mobile/SETUP.md`, `CLAUDE.md` mobile section | T7 | docs |

## 6. Tests that must exist

- Every gate code: one refusing and one passing case, at preview and again at confirm (state changed between them).
- Confirm writes nothing without a valid passkey: missing, wrong credential, replayed, expired, challenge of another
  draft, user verification absent.
- An order over each limit is refused by the backend (single trade, total exposure, concurrent, same symbol, daily
  money budget, daily count, quantity above maximum), whatever the request body says; extra body fields are rejected.
- Portfolio row and order request agree (contract, quantity, limit, order type) for LMT and MKT.
- Each classification outcome leaves the right row/hold/reservation state.
- A partial reconcile fed the broker value as a float (`2.0`) leaves an integer `qty` and integer rung shares summing
  to no more than it; a fractional value changes nothing.
- Reconcile: unfilled, partial, filled, non-terminal, broker unreadable, row edited on PC, row already deleted on PC
  (hold still released), run twice, daily release failing after the row/hold commit and repaired by a rerun.
- Status while confirm is blocked before `create_position`, and again between the row commit and the claim: `sending`.
  Each rule 1-6 of 3.7.
- Parity fixture: for one stored card the server's create body equals the body the PC's TypeScript builds.
- Guard: the new writes pass with a session; near misses, `/broker` and `/api/portfolio` stay 403.
- Frontend: no order request while offline; no second confirm request; the static and network read-only tests allow
  exactly the new calls.

## 7. Kenneth's checks after merge (not automated)

Tradier sandbox: send a limit order well below the market, see "Working", cancel it, see the Portfolio row disappear;
send one that fills and compare quantity and price with the Portfolio row; confirm the fingerprint prompt on the real
phone.
