# Income Scanner T8 (#926) — Entry Timing and RSI Tier Plan

**Part of:** #915 (Income / Wheel scanner, stage 1: scan and display only)
**Ticket:** #926 (`INCOME-SCANNER-T8`)
**Branch:** `board/income-scanner-t8-b2ec4987`
**Door:** two-way (no orders, broker calls, deletions, schema changes, or messages)

## What the spec asks (Gates 4 and 5, #915)

- **Gate 4, entry timing:** a day change of -5% to -10%, or a 10-20% pullback from the recent high inside an intact weekly trend. Otherwise "wait for a red day" (kept visible, not hidden). Rank ties by lowest RSI (user stories 8, 9).
- **Gate 5, RSI tier router** on weekly RSI (daily shown too): 70 and above wait; about 60 out-of-the-money put; about 50 at-the-money put; about 40 and about 30 shown as other instruments, "different instrument, not an income setup", no put (stories 10, 11).
- A stock drops at the first failed gate and the gate is recorded. After a swap, the partner's candles decide gates 3, 4 and 5.
- Ticket: boundary tests at exactly -5% and RSI 70/60/50/40/30; fixture where a stock and its partner give different day-drop and RSI outcomes and the partner's candles decide.
- Out of scope: put ranking and the card's money numbers (T9 #927), non-monthly modes (T10 #928), earnings (T11 #929).

## Starting point (T3-T7 merged)

- Router, `safe` + `monthly_churn` branch: `qualify_universe` → `enrich_candidates_with_iv` → `apply_leveraged_swap` → `income_trend.apply_trend_gate` (T7). `candidate.symbol` is the post-swap symbol; `mapped_from` the original.
- `income_trend.fetch_daily_candles(cfg, symbol, *, now)`: uncached daily OHLCV (about 1137 calendar days). T7 decided, and Kenneth confirmed in chat on 2026-12-22, that **today's still-forming daily bar is ignored** (completed sessions only).
- `income_rules.yaml` already holds `entry_timing` (`day_drop_min_pct` 5, `day_drop_max_pct` 10, `pullback_min_pct` 10, `pullback_max_pct` 20) and `rsi_tiers` (lower bounds 70/60/50/40/30, validated 0-100 and strictly falling). `IncomeGate` already lists `entry_timing` and `rsi_tier`.
- `indicator_compute._wilder_rsi_last_two(closes, period)`: Wilder RSI, `None` under `period + 2` closes, a flat window reads 50. `income_indicators` already imports `_ema_seeded` from the same module (no DB import).

## Design

### 1. Config `backend/config/income_rules.yaml` + `income_config.validate`

Two new keys, both validated (error, scan refused, like every other key):

- `entry_timing.pullback_lookback_sessions: 63` — the "recent high" window: the highest daily **high** over the last 63 completed sessions (about three months), the latest session included. The note does not state the window: the comment marks it **PROPOSED**. Whole number 2-650 (the fetch holds about 780 sessions).
- `rsi_tiers.period: 14` — Wilder RSI length for weekly and daily RSI (the standard length; not stated in the note). Whole number 2-50. The existing tier check reads only `RSI_TIER_ORDER` keys, so `period` does not disturb it.

Also: `day_drop_min_pct < day_drop_max_pct` and `pullback_min_pct < pullback_max_pct` are validated (today only 0-100 each).

### 2. New module `backend/app/services/income_entry.py`

Stem contains `income`, so `test_income_never_reaches_orders.py` covers it. Imports only `app.schemas.income`, `app.services.income_config`, `income_indicators`, `income_market_safety`, `income_trend`, `history_gap_detector`, `indicator_compute` (`_wilder_rsi_last_two`), `scheduling_tz`.

```
rsi_tier(cfg, weekly_rsi: float) -> IncomeRsiTier
    # highest tier whose lower bound <= rsi, in RSI_TIER_ORDER:
    # "wait" (>= wait_at_or_above), "otm_put", "atm_put", "buy_shares", "long_call";
    # under long_call's bound -> "below_tiers"

evaluate_entry(cfg, daily_candles, *, now) -> dict
    # pure; {"verdict": "pass" | "wait_red_day" | "wait_rsi" | "other_instrument" | "no_data",
    #        "gate": "entry_timing" | "rsi_tier" | None, "reason": str | None,
    #        "day_change_pct", "pullback_pct", "recent_high", "entry_triggers",
    #        "weekly_rsi", "daily_rsi", "rsi_tier"}

apply_entry_gate(cfg, candidates, *, now, candles_fn=None)
    -> tuple[list[IncomeCandidate], list[WaitingStock], list[DroppedStock]]
```

**Completed bars, the same as T7.** Two small helpers move into `income_trend` and T7's `evaluate_stock_trend` uses them unchanged in behaviour: `completed_weekly_bars(daily, now) -> (weeks, expected_last_day)` (build + keep ISO weeks `<=` the expected completed week; raises `ValueError` on corrupt rows) and `completed_daily_bars(daily, now) -> (days, expected_session)` (dedupe by date, keep `<=` the expected session). T8 uses the same two, so both gates see exactly the same bars.

`evaluate_entry`, first failure wins:

1. **Data** (gate `entry_timing`, verdict `no_data`; reachable only if the data changes between gates, since the trend gate already demands the same bars): empty → "daily candles unavailable"; corrupt → "daily candles invalid: <msg>"; latest completed bar ≠ expected session → "daily bars are stale (...)"; the bar before it must be the previous NYSE trading day (`is_nyse_trading_day` stepping back) or "previous session bar missing (...)", so a gap never shows a multi-day move as a day change; either close ≤ 0 → "daily candles invalid: close must be > 0"; fewer than `pullback_lookback_sessions` completed sessions → "daily history shorter than the N-session pullback window".
2. **Numbers**, rounded to 2 decimals, and the triggers are decided on the rounded values (what Kenneth sees is what was tested; exactly -5.00% qualifies):
   - `day_change_pct = round((last_close / prev_close - 1) * 100, 2)` — last completed session vs the one before.
   - `recent_high = max(high)` over the last N completed sessions; `pullback_pct = round((1 - last_close / recent_high) * 100, 2)`.
   - `day_drop` trigger: `day_drop_min_pct <= -day_change_pct <= day_drop_max_pct`. `pullback` trigger: `pullback_min_pct <= pullback_pct <= pullback_max_pct`. Either one passes Gate 4; `entry_triggers` lists the ones that hit. The weekly trend is intact by construction: only candidates that passed Gate 3 reach Gate 4.
   - Neither → `wait_red_day`, gate `entry_timing`: "Wait for a red day: last session -1.20%, 3.40% below the 63-session high (entry needs a 5-10% one-day drop or a 10-20% pullback)". A one-day drop over 10% or a pullback over 20% is not an entry and waits with the same wording.
3. **RSI**: `weekly_rsi` = Wilder RSI (`rsi_tiers.period`) on the completed weekly closes; `daily_rsi` the same on completed daily closes (display only; `None` if too short). Both rounded to 2 decimals; the tier is decided on the rounded weekly value. Weekly `None` → `no_data`, gate `rsi_tier`, "weekly RSI unavailable (need P+2 completed weekly bars, got M)".
4. **Tier** (gate `rsi_tier`):
   - `wait` → `wait_rsi`: "Weekly RSI 72.92 is 70 or above: wait (daily RSI 34.84)".
   - `otm_put`, `atm_put` → `pass`.
   - `buy_shares` → `other_instrument`: "Weekly RSI 47.70 (40 to under 50): buy the shares; different instrument, not an income setup".
   - `long_call` → `other_instrument`: "Weekly RSI 33.82 (30 to under 40): long-dated call; different instrument, not an income setup".
   - `below_tiers` → `other_instrument`: "Weekly RSI 25.10 (under 30, below every tier): not an income setup".
   Bounds in the text come from the config. "daily RSI —" when daily RSI is `None`.

`apply_entry_gate`: for each candidate, `candles_fn(cfg, candidate.symbol, now=now)` (default `income_trend.fetch_daily_candles`) — the post-swap symbol only. A raised exception → dropped, gate `entry_timing`, "daily candles unavailable". Placement:

- `pass` → kept, with `day_change_pct`, `pullback_pct`, `recent_high`, `entry_triggers`, `weekly_rsi`, `daily_rsi`, `rsi_tier` set.
- `wait_red_day`, `wait_rsi` → `WaitingStock(symbol, reason)` (the same visible list as T7's "hold off today").
- `other_instrument`, `no_data` → `DroppedStock(symbol, gate, reason)` with the gate from the verdict.
- A swapped row's reason ends `; mapped from <original>` (as T7).
- **Order:** kept candidates are sorted by `weekly_rsi` ascending (stable, so equal RSIs keep their order). T8 has no put ranking yet, so every candidate is "tied"; T9 ranks by its put numbers and must keep weekly RSI ascending as the tie-break.

### 3. Schema `backend/app/schemas/income.py`

`IncomeRsiTier = Literal["wait", "otm_put", "atm_put", "buy_shares", "long_call", "below_tiers"]`. `IncomeCandidate` gains (additive, `None` / `[]` = not checked): `day_change_pct: float | None`, `pullback_pct: float | None`, `recent_high: float | None`, `entry_triggers: list[Literal["day_drop", "pullback"]]`, `weekly_rsi: float | None`, `daily_rsi: float | None`, `rsi_tier: IncomeRsiTier | None`.

### 4. Router `backend/app/routers/income.py`

One fetch per symbol for both gates: a per-request memo wraps `income_trend.fetch_daily_candles` (looked up at call time, so test stubs still apply; exceptions are not cached) and is passed as `candles_fn` to `apply_trend_gate` and `apply_entry_gate`. One `now = income_market_safety._now_et()` for both. After the trend gate:

```python
candidates, entry_waiting, entry_dropped = income_entry.apply_entry_gate(
    cfg, candidates, now=now, candles_fn=candles)
waiting = waiting + entry_waiting
dropped = dropped + entry_dropped
```

Other modes: unchanged (no trend, entry or RSI gate); the warning becomes "Chain fetch, IV gate, trend, entry timing and RSI tier currently run for monthly_churn only; <mode> lands in T10 (#928)."

### 5. Frontend

- `frontend/lib/incomeScan.ts`: `IncomeRsiTier` type; the seven candidate fields (optional).
- `step-1-income/page.tsx`: the candidate row adds `Entry: <triggers>` (`last session -6.00%` for `day_drop`, `12.00% below the recent high` for `pullback`, joined with " and ") and `RSI: weekly 53.52 (ATM put) · daily 18.09` (tier labels: OTM put, ATM put; "—" for a missing value, never 0). Waiting and dropped rows already show their reasons.
- Test in `page.test.tsx`: a candidate with both values renders the entry text and the tier; a candidate without them shows no `Entry:` / `RSI:` (other modes).

### 6. Docs and state

- `docs/architecture.md` Income section: one sentence naming `income_entry.py` and the two gates.
- `PROJECT_STATE.json`: a `phases[]` entry `INCOME-SCANNER-T8` (presence probe on `def apply_entry_gate` in `income_entry.py`), `active_phase` set to it, so the audit records and self-merge conditions in `board.md` step 7 have a home (T1-T7 had none and waited for Kenneth's merge).

## Test plan (red before green)

Series built in the tests: 650 NYSE sessions ending 2026-12-18, `now` = 2026-12-20 15:00 ET (Sunday: expected session 2026-12-18). Values below were measured once with the real code; the tests assert the outcome (tier, trigger, list) and the exact rounded day change / pullback, and pin the RSI only through its tier.

| Name | Shape | Trend | Day change | Pullback | Weekly RSI | Outcome |
|---|---|---|---|---|---|---|
| `NO_ENTRY` | linear rise (+0.3/day) | pass | +0.10% | 0.00% | 100 | waiting, red day |
| `ENTRY_ATM` | linear rise, last day ×0.94 | pass | -6.00% | 6.00% | ≈53.5 | candidate, `atm_put` |
| `ENTRY_OTM` | ×1.002/day, last day ×0.93 | pass | -7.00% | 7.00% | ≈64.1 | candidate, `otm_put` |
| `RSI_WAIT` | ×1.003/day, last day ×0.94 | pass | -6.00% | 6.00% | ≈76.5 | waiting, RSI wait |
| `BUY_SHARES` | rise + 60-day wave (amp 5), last day ×0.94 | pass | -6.00% | ≈6.2% | ≈47.7 | dropped `rsi_tier`, buy shares |
| `PULLBACK_LONG_CALL` | rise + 40-day wave, then 6 days −2.5% each | pass | ≈-2.9% | 15.00% | ≈33.8 | dropped `rsi_tier`, long call (pullback trigger) |

New `backend/tests/test_income_entry.py`:

1. Day drop at exactly -5% (`..., 100, 95`) → `day_drop` trigger; -4.99% → no trigger; -10% → trigger; -10.01% → no trigger (pure `evaluate_entry` on short synthetic series with `pullback_lookback_sessions` honoured; trend not involved).
2. Pullback at exactly 10% and 20% → trigger; 9.99% and 20.01% → none; the high is the highest `high` in the window, not a close.
3. Pullback window from config: a high older than N sessions is ignored.
4. `rsi_tier` boundaries: 70 → wait, 69.99 → otm_put, 60 → otm_put, 59.99 → atm_put, 50 → atm_put, 49.99 → buy_shares, 40 → buy_shares, 39.99 → long_call, 30 → long_call, 29.99 → below_tiers; bounds read from config (a changed bound moves the boundary).
5. `apply_entry_gate` on the table's series: placement, list, gate and reason text per row; candidate fields set; candidates ordered by weekly RSI ascending (`ENTRY_ATM` before `ENTRY_OTM` whatever the input order).
6. **Partner decides (ticket fixture):** candidate `NVDL` (`mapped_from="NVDA"`); `candles_fn` gives `RSI_WAIT` for NVDL and `ENTRY_ATM` for NVDA → NVDL waits, reason ends `; mapped from NVDA`, only `NVDL` fetched. Reverse (NVDL `NO_ENTRY`, NVDA `ENTRY_ATM`) → NVDL "wait for a red day". Third: NVDL `ENTRY_OTM`, NVDA `RSI_WAIT` → NVDL candidate `otm_put`.
7. Today's forming bar ignored: `now` Monday 2026-12-21 12:00 ET and a bar dated 2026-12-21 at −8% appended to `NO_ENTRY` → still waits for a red day with day change +0.10% (the -8% is not seen).
8. Data failures: fetch raises → dropped `entry_timing` "daily candles unavailable"; a missing previous session (delete 2026-12-17) → dropped `entry_timing` "previous session bar missing"; history shorter than the window → dropped `entry_timing`.

Config tests (`test_income_config.py`): the two new keys exist with their values; a bad value of each (0, 1.5, `true`, over the cap) is an error; `day_drop_min_pct >= day_drop_max_pct` is an error.

Endpoint (`test_income_scan_endpoint.py`):
- The `client` fixture's default candles become `ENTRY_ATM` (passes trend, entry and RSI), so the earlier tests keep their candidates; T7's endpoint test moves TSLA to `ENTRY_ATM` and its daily green count to the value that series gives (2).
- New end-to-end safe `monthly_churn` scan: NVDA 45% swapped to NVDL; NVDL `ENTRY_OTM`, NVDA `RSI_WAIT` → NVDL candidate `otm_put` with `mapped_from` NVDA and NVDA never fetched; TSLA `NO_ENTRY` → waiting "Wait for a red day"; QQQ `BUY_SHARES` → dropped `rsi_tier`; each symbol fetched once (memo); no symbol in two lists.
- Non-monthly mode: no candles fetch; warning names entry timing.

Frontend test as in §5.

Standing: `test_income_never_reaches_orders.py` stays green (covers the new module by stem); all T3-T7 tests unchanged except the fixture move above.

## Non-goals

- No change to `income_indicators.py`, `income_market_safety.py`, `income_chain.py`, `income_swap.py`, `market.py`, contract rules or shared chain rows. `income_trend.py` changes only by the two extracted helpers (same behaviour; its tests stay as they are).
- No put selection, card money numbers or put ranking (T9), other modes (T10), earnings (T11).

## For Kenneth (design choices, not defects)

1. **Day change is the last completed session**, consistent with T7 (today's bar ignored): a stock that falls 7% today shows up after the close / next morning, not during the session.
2. **"Recent high" window**: 63 sessions (about three months), highest daily high; proposed, in the config file.
3. **RSI length 14** (standard), in the config file.
4. **Under 30** weekly RSI is "below every tier: not an income setup" (the note lists 30 as the lowest tier).
5. The 40 and 30 tiers are listed under Dropped with gate `rsi_tier` and the "different instrument, not an income setup" text; the 70+ tier and "wait for a red day" go to Waiting.

## Plan audit record

- **Round 1** (fresh `gate-auditor`, plan at `e18cb36cc`): **0 gate findings, clean.** Checked: completed-session and completed-week filters shared with T7, post-swap symbol only, previous-session gap check (equivalent to `_are_adjacent_trading_days`), inclusive boundaries after 2-decimal rounding (-5.000000000000004 -> -5.0, 19.999999999999996 -> 20.0), tier mapping vs the lower bounds, `period` key not disturbing the tier check, Wilder RSI `None`/flat behaviour, router memo (stubs still apply, exceptions not cached, one `now`), one list per stock, ordering, helper extraction identical to T7, fixture values re-measured (ENTRY_ATM 53.52, ENTRY_OTM 64.10, RSI_WAIT 76.48, BUY_SHARES 47.70). Logged, not gate-level: a bar missing inside the 63-session window would understate the pullback (no evidence Tradier drops bars; T3/T7 accept the same data); whether Tradier history is split-adjusted is shared with merged T7.

## Code review record

- **`/pocock-code-review`** (`origin/main...4ec0fd34c`): no blocking findings on either axis. Fixed before the audit: daily RSI was missing from the 40 / 30 / under-30 dropped reasons (spec: "daily shown too"), so every RSI-tier reason now starts "Weekly RSI W, daily RSI D: ..." (e.g. "...: 40 to under 50 tier, buy the shares; different instrument, not an income setup"; "...: 70 or above, wait"); the previous-session check reuses `income_market_safety._are_adjacent_trading_days` instead of a copy; `_num` renamed `_fmt_bound`. Logged, not fixed: the fetch / mapped-from loop repeats `apply_trend_gate`'s (a shared helper would touch T7 again); the seven Gate 4/5 values travel as a dict (sibling convention); the tier value is branched on in three places (a per-tier table would fit); `wait_red_day` and `wait_rsi` are placed alike; some tests assert fetch calls (the one-fetch and partner-only rules are real contracts) and the config test copies the shipped values; the change spans backend + frontend (about 930 lines, roughly 400 tests and 160 plan).

## Code audit record

- **Round 1** (fresh `gate-auditor`, diff `origin/main...11a9b9776`, whole target): **0 gate findings, clean.** Checked: day change / pullback / recent high from completed sessions and the post-swap symbol, rounding then inclusive comparison at the boundaries, previous-session check via `_are_adjacent_trading_days`, fail-closed data paths, weekly/daily Wilder RSI on completed bars, tier mapping and reason bounds, one list per stock, memoised fetch (exceptions not cached, cached list never mutated, one `now`), T7 helpers line-for-line, config validation, frontend dash for missing values and signs, docs. 114 backend Income tests and 16 screen tests passed. Noted, not gate-level: every candidate is sorted by weekly RSI (no other ranking exists until T9); a session missing inside the window widens the high's span (data-source question shared with T3/T7); a zero bound could show "-0.00%". Sabotage check (coordinator, 9 breaks, each turned 1+ tests red): router not calling the gate; original's candles fetched; forming bar counted; day drop exclusive at 5%; no rounding before compare; tier from daily RSI; RSI ordering removed; gap check removed; pullback measured from closes instead of highs.
