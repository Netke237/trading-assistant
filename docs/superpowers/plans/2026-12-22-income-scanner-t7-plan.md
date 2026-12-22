# Income Scanner T7 (#925) — Stock Trend Gate Plan

**Part of:** #915 (Income / Wheel scanner, stage 1: scan and display only)
**Ticket:** #925 (`INCOME-SCANNER-T7`)
**Branch:** `board/income-scanner-t7-76c24db8`
**Door:** two-way (no orders, broker execution, deletions, schema changes, or messages)

## What the spec asks (Gate 3, #915)

- Ripster clouds 2, 3 and 4 (cloud 1 off) on **weekly** bars: at least `ripster.weekly_green_clouds_min` (2) of 3 green, or the stock goes to the **paused** list with the reason (user story 6).
- The same test on **daily** bars (`ripster.daily_green_clouds_min`, 2): if red, **hold off today** (user story 7).
- A stock drops at the first failed gate and the gate is recorded.
- After a swap (T6), the **partner's** candles decide the trend; the original is never fetched. Ticket fixture: the partner's candles, not the original stock's, decide the trend.
- Out of scope: day drop, pullback, RSI and the "wait for a red day" list (T8 #926), put ranking (T9), non-monthly modes (T10), earnings (T11).

## Starting point (T3, T5, T6 merged)

- `income_indicators` (T3): `build_weekly_bars(daily)` (validates every row, raises `ValueError` on corrupt data), `iso_week_key`, `expected_completed_week_last_trading_day(now)`, `evaluate_ripster_clouds(candles, ripster_cfg, min_green=)` (returns `green_count`, `complete`, `passed`, per-cloud `state`, `bar_count`, `min_bars_needed`; fails closed when a cloud lacks bars; neutral counts as not green).
- `income_market_safety` (T3): the QQQ weekly check is the template: build weekly bars, keep only **completed** ISO weeks (`<= expected completed week`), require the latest completed bar to be exactly the expected completed week's last trading day (else "stale"), then evaluate. `_expected_session_date(now_et)` gives the last completed NYSE session. `_fetch_history_uncached(symbol, calendar_days=, end_date=)` fetches Tradier daily history (split-adjusted, not dividend-adjusted, per Tradier's docs) with a yfinance fallback, bypassing `_candles_cache`. `_now_et()` is the scan clock (patched in endpoint tests).
- Router (T6): in the `safe` + `monthly_churn` branch, `qualify_universe` → `enrich_candidates_with_iv` → `apply_leveraged_swap`. After the swap `candidate.symbol` is the post-swap symbol and `mapped_from` the original. Other modes add a warning and skip the chain/IV gate. `paused` and `waiting` are returned empty today.
- Frontend already renders the `paused` and `waiting` lists (`Row` with the `reason` text, keyed by `symbol`).

## Design

### 1. New module `backend/app/services/income_trend.py`

Stem contains `income`, so `test_income_never_reaches_orders.py` covers it. Imports only `app.schemas.income`, `app.services.income_indicators`, `app.services.income_market_safety`, `app.services.scheduling_tz`.

```
fetch_daily_candles(cfg, symbol, *, now) -> list[dict]
    # same window as QQQ: bars = max(650, max_slow * 7); calendar_days = max(400, int(bars * 1.75));
    # income_market_safety._fetch_history_uncached(symbol, calendar_days=..., end_date=now_et.date())

evaluate_stock_trend(cfg, daily_candles, *, now) -> dict
    # pure; returns {"verdict": "pass" | "paused" | "hold" | "no_data", "reason": str | None,
    #                "weekly_green": int | None, "daily_green": int | None}

apply_trend_gate(cfg, candidates, *, now, candles_fn=None)
    -> tuple[list[IncomeCandidate], list[PausedStock], list[WaitingStock], list[DroppedStock]]
```

`evaluate_stock_trend`, in this order (first failure wins):

1. **No data**: empty candles → `no_data`, "daily candles unavailable".
2. **Weekly** (identical procedure to the QQQ check): `build_weekly_bars(daily)` (a `ValueError` → `no_data`, "daily candles invalid: <msg>"); keep completed weeks only; none → `no_data`, "completed weekly bars unavailable"; latest completed bar ≠ `expected_completed_week_last_trading_day(now)` → `no_data`, "weekly bars are incomplete or stale (latest bar X, expected completed week ending Y)"; evaluate with `min_green = ripster.weekly_green_clouds_min`; not `complete` → `no_data`, "weekly history insufficient for Ripster <clouds> (need N weekly bars, got M)"; not `passed` → `paused`, "Weekly trend red: G of 3 Ripster clouds green (need at least K)".
3. **Daily**: completed sessions only: keep bars dated `<= _expected_session_date(now_et)` (today's still-forming bar is ignored during the session, the same "completed bars only" rule the QQQ weekly check uses); none → `no_data`, "completed daily bars unavailable"; latest bar date ≠ expected session → `no_data`, "daily bars are stale (latest bar X, expected session Y)"; evaluate with `min_green = ripster.daily_green_clouds_min`; not `complete` → `no_data`, "daily history insufficient ..."; not `passed` → `hold`, "Daily trend red: G of 3 Ripster clouds green (need at least K); hold off today".
4. Otherwise `pass` with both green counts.

Why completed daily bars: a sharp intraday drop is exactly the entry signal of Gate 4 (day change −5% to −10%); counting today's half-formed bar would let that drop flip the daily clouds red and hide the very setups Gate 4 looks for, and it makes the verdict change through the day. The spec does not state it; this follows the T3 precedent (completed bars only) and is called out in the PR for Kenneth.

`apply_trend_gate`: for each candidate in order, `candles_fn(cfg, candidate.symbol, now=now)` (default `fetch_daily_candles`) — the post-swap symbol, so a swapped row fetches only the partner, never `mapped_from`. A raised exception → `no_data`, "daily candles unavailable" (one symbol never breaks the scan). Outcome:

- `pass` → stays in candidates (same order), with `weekly_green_clouds` and `daily_green_clouds` set.
- `paused` → `PausedStock(symbol, reason)`.
- `hold` → `WaitingStock(symbol, reason)` (the existing "waiting" list: kept visible, not hidden; T8 adds its own "wait for a red day" reasons to the same list).
- `no_data` → `DroppedStock(symbol, gate="trend", reason)` (fails closed).

For a swapped row, every reason ends with `; mapped from <original>` so the paused, waiting or dropped line still shows where the partner came from.

### 2. Schema `backend/app/schemas/income.py`

`IncomeCandidate` gains `weekly_green_clouds: int | None = None` and `daily_green_clouds: int | None = None` (additive; `None` = not checked). No other schema change.

### 3. Router `backend/app/routers/income.py`

Inside the `safe` + `monthly_churn` branch, after the swap:

```python
candidates, paused, waiting, trend_dropped = income_trend.apply_trend_gate(
    cfg, candidates, now=income_market_safety._now_et())
dropped = dropped + trend_dropped
```

`paused` and `waiting` are returned in the result (still empty in the unsafe path and in other modes). Other modes: the trend gate does **not** run, because Gate 3 runs only after Gate 2 is complete and the IV gate and swap run for `monthly_churn` only (T10 extends all of them together). The existing warning becomes "Chain fetch, IV gate and trend gate currently run for monthly_churn only; <mode> lands in T10 (#928)." Running trend in other modes now would judge pre-swap symbols that T10 may later swap.

### 4. Frontend

No code change: the paused and waiting lists are already rendered. One test in `frontend/app/(frame)/screener/step-1-income/__tests__/page.test.tsx` pins that a paused row and a waiting row show their reason text (never tested with content).

### 5. Docs

`docs/architecture.md` Income section: one sentence naming `income_trend.py` and the rule.

## Test plan (red before green)

New `backend/tests/test_income_trend.py`. Daily series are built in the test (weekdays that are NYSE trading days, ending on 2026-12-18), `now` = 2026-12-20 15:00 ET (Sunday: expected completed week ends 2026-12-18, expected session 2026-12-18). Shapes: `rising` (steady climb, all clouds green on both timeframes), `falling` (steady decline, weekly red), `rise_then_drop` (long climb then a short sharp decline: weekly still ≥ 2 green, daily < 2 green). Exact green counts asserted are the ones these series produce, checked once when the tests are written.

1. Rising → `pass`, candidate kept with `weekly_green_clouds == 3`, `daily_green_clouds == 3`.
2. Falling → paused, reason `Weekly trend red: 0 of 3 Ripster clouds green (need at least 2)`; not in candidates, waiting or dropped.
3. Rise then drop → waiting, reason starts `Daily trend red:` and ends `hold off today`; not paused.
4. Weekly red wins over daily red (falling series has both red) → paused only.
5. **Partner decides (ticket fixture):** candidate `NVDL` with `mapped_from="NVDA"`; `candles_fn` returns falling for NVDL and rising for NVDA → NVDL paused, reason ends `; mapped from NVDA`; `candles_fn` called only with `NVDL`. Reverse (NVDL rising, NVDA falling) → NVDL stays a candidate.
6. Short history (300 daily bars ≈ 60 weeks < 89) → dropped, gate `trend`, reason contains `weekly history insufficient`.
7. Stale history (last bar 2026-12-11) → dropped, gate `trend`, reason contains `stale`.
8. `candles_fn` raises for one symbol → that symbol dropped "daily candles unavailable"; the others unaffected.
9. Empty candles → dropped "daily candles unavailable".
10. Corrupt row (NaN close) → dropped, reason starts `daily candles invalid`.
11. Today's forming bar ignored: `now` = Monday 2026-12-21 12:00 ET and a crash bar dated 2026-12-21 appended to `rising` → still `pass` with the same green counts as test 1.
12. Threshold read from config: `rise_then_drop` with `weekly_green_clouds_min = 3` → paused, reason says `need at least 3`; with the shipped 2 → not paused.

Extend `backend/tests/test_income_scan_endpoint.py`:
- The safe-market stub also stubs `income_trend.fetch_daily_candles` with the rising series, so existing scans keep their candidates offline.
- New end-to-end safe `monthly_churn` scan: NVDA (45%) swapped to NVDL whose candles are falling while NVDA's are rising → NVDL in `paused` with `mapped from NVDA`, NVDA's candles never fetched; TSLA rising → candidate with green counts; QQQ `rise_then_drop` → in `waiting`; a symbol whose fetch raises → `dropped` with gate `trend`; no symbol appears in two lists.
- Non-monthly mode: the candles fetch must not run (asserting stub), and the warning names the trend gate.

Frontend test: a result with one paused and one waiting row renders both reasons.

Standing: `test_income_never_reaches_orders.py` stays green (covers the new module by stem).

## Non-goals

- No change to `income_indicators.py`, `income_market_safety.py` behaviour, `income_chain.py`, `income_swap.py`, `income_rules.yaml`, `market.py`, contract rules, shared chain rows.
- No day drop, pullback, RSI, tier router (T8), put ranking (T9), other modes (T10), earnings (T11).
- No candles cache: one uncached history call per candidate (scan time is #971's concern).

## Known limitations (stated, not fixed)

- Tradier daily history is split-adjusted but not dividend-adjusted (Tradier docs); the yfinance fallback is dividend-adjusted. The basis difference can flip a cloud only when its fast and slow EMAs are already within a dividend yield's width of each other (a crossover in progress); the same holds for the shipped QQQ check (T3).
- A leveraged ETF younger than about 89 completed weeks is dropped at the trend gate ("weekly history insufficient"), never guessed.

## Plan audit record

- **Round 1** (fresh `gate-auditor`, plan at `b3ca3658d`): **0 gate findings, clean.** Checked: partner-only candles after the swap, weekly procedure identical to the QQQ check with the stock threshold, completed-daily-bar filter and stale check, fetch window (1137 calendar days, about 162 weeks against 89 needed), config validation of both minimums, one-list-per-stock placement, router branch and single scan clock. Ignoring today's forming bar was judged a disclosed design choice, not a gate finding.

## Code review record

- **`/pocock-code-review`** (`origin/main...ba4ebd48d`): no blocking findings on either axis. Fixed before the audit: the fetch-failure catch no longer also wraps the evaluation (an evaluation error is no longer reported as "daily candles unavailable"); the verdict values are a `Literal` type; router docstring heading. Logged, not fixed: the weekly procedure and fetch window duplicate the QQQ check in `income_market_safety` (a shared helper would change T3 code; candidate follow-up); cross-module use of `income_market_safety` private helpers (matches sibling modules). For Kenneth: the daily check ignores today's still-forming bar (stated design choice; spec story 7 could be read the other way), and right after the close a candidate drops as "daily bars are stale" until the provider posts the day's bar.

## Code audit record

- **Round 1** (fresh `gate-auditor`, diff `origin/main...b136a1c24`, whole target): **0 gate findings, clean.** Checked: partner-only fetch after the swap, weekly procedure identical to the QQQ check with the stock threshold, completed-daily filter and stale check (half-day closes included), first-failure-wins placement in exactly one list, fetch window, unsafe and other-mode paths, schema additivity, comments and docs. Sabotage check (coordinator): router not calling the gate; original's candles fetched instead of the partner's; today's forming bar counted; weekly threshold read from the daily key; stale history accepted. Each turned 1-3 tests red.
