# Architecture

Reference for how the app is built: folder tour, stack, stores, backend modules, screener steps, integrations, mobile app and risk rules. Moved here from `CLAUDE.md` on 2026-12-11, unchanged except for headings; `AGENTS.md` points here. Rules for writing code are in `CODING_STANDARDS.md`. **When this file and the code disagree, the code wins**: fix this file in the same change.

## Stack

| Layer | Choice |
|---|---|
| Framework | Next.js 15 (App Router, `'use client'` where needed) |
| Language | TypeScript 5.7 — strict, path alias `@/` → `frontend/` |
| Styling | CSS Modules only — no Tailwind, no inline style objects except one-offs |
| Charts | lightweight-charts v5 (TradingView) |
| Animation | framer-motion (minimal use) |
| State | Zustand v5 — one store per domain |
| Data | FastAPI backend via `frontend/lib/api.ts`; Jest mocks in `frontend/__mocks__/` |
| Typecheck | `npm run typecheck` (`tsc --noEmit`) — must be clean before every commit |

---

## Folder layout

```
frontend/
  app/
    (frame)/              # Persistent shell (TopBar, NavRail, ContextRail)
      layout.tsx          # Frame layout with parallel @contextRail slot
      screener/           # Multi-mode screener (Options / Stocks / Pre-Breakout / Income toggle in layout)
        layout.tsx        # Mode toggle + StepNavBar
        step-1-regime/    # Market regime (Markov/HMM, SPX/NDX charts, sector heatmap)
        step-2-universe/  # Universe picker + price/cap filters
        step-3-direction/ # Direction + horizon + Execution Parameters panel
        step-4-stocks/    # [Stocks mode] Strategy picker + scan + results table, StockPositionCard
        step-4-ranking/   # [Options mode] Sortable ranked candidates table
        step-1-income/      # [Income mode] Income / Wheel scanner (put selling), one screen, scan and display only, no order path
        step-4-prebreakout/ # [Pre-Breakout mode] Setup scanner (prebreakout/pullback/fib sub-modes) — self-contained, no steps 5-7
        step-5-vol-events/# [Options mode] IV rank, IV percentile, event proximity gate
        step-6-backtest/  # [Stocks mode] Backtest results + confidence gate
        step-6-contracts/ # [Options mode] 12-col sortable contracts table, ContractStar
        step-7-position-card/ # [Stocks mode] Position card + broker execution
        step-7-trade-card/    # [Options mode] CandidateNav, basket, SendToBrokerDialog
      dashboard/
      watchlist/
      portfolio/
      calendar/
      settings/
      alerts/           # Price/condition alert rules (AlertRuleBuilder) + composite watch summaries
      analysis/         # Single-symbol deep dive — regime alignment, fundamentals, candlestick chart
      chart/            # Standalone full-page chart workspace (ChartWorkspace; Levels: see "Chart levels")
      strategy-watch/   # Per-symbol strategy watch subscriptions (state-machine evaluator UI)
      validation/       # Scan candidate validation table + XLSX export
  components/
    primitives/           # Text, Title, Data — font/tone/size only
    atoms/                # Single-purpose UI: StatusBadge, WatchStar, RankDelta, EventFlag…
    molecules/            # Composed: TableRow, SymbolHeader, CandidateNav…
    organisms/            # Full sections: TopBar, StepNavBar, TradeCard, SendToBrokerDialog…
  lib/                    # Zustand stores + pure helpers
  types/
    domain.ts             # Shared domain types (WatchlistRow, PortfolioPosition…)
    stockDomain.ts        # Stock-mode types (PositionCardData, StockScoreCard…)
    chart.ts              # Candle type
```

---

## Primitives

```tsx
<Text size={10|11|12|13|14|16} tone="primary|secondary|dim|accent|pass|caution|reject" weight={400|500|600} />
<Title as="h1|h2|span|div" size={20|24|32} />  // Title.tsx's tag/size unions (TitleTag/TitleSize) aren't exported — literal values inlined here
<Data size={10|11|12|13|14|16|18|24} weight={400|500} tone="primary|secondary|dim|accent|pass|caution|reject" />  // monospace, tabular-nums
```

---

## Zustand stores (`lib/`)

| File | Purpose |
|---|---|
| `scanStore.ts` | Scan state, scan context (universe/direction/horizon), regime status, `screenerMode` ('options'\|'stocks'\|'prebreakout'\|'income') |
| `scanParamsStore.ts` | Execution parameters (strategy params, horizon preset) fed into stock scan |
| `settingsStore.ts` | Broker config (IBKR/Tradier/Alpaca/Tastytrade paper+live), `premiumStopPct`, `confidenceGate`, `fundamentalsGate`, `markov` config, shortlist/contract/price limits |
| `watchlistStore.ts` | Starred symbols — the backend (`/api/watchlist`) is the truth, **no `persist()`**; optimistic add/remove that reverts on failure; the old `bamendjou-watchlist-v1` copy is uploaded once by `lib/legacyUpload.ts` (merge by key) and then removed |
| `watchedContractsStore.ts` | Starred contracts (with grading) — backend is the truth, **no `persist()`**, same legacy upload as the watchlist |
| `portfolioStore.ts` | Open positions — `addPosition` merges duplicate contracts |
| `riskStore.ts` | Risk settings (position sizing, max loss per trade) — backend is the truth; `riskStatus` is `loading`/`ready`/`unavailable` and `limits` must only be read when `ready` (`readyLimits()`); limits are no longer persisted |
| `alertStore.ts` | Price/condition alerts |
| `chartAlertStore.ts` | Chart-drawn alert levels |
| `strategyWatchStore.ts` | Strategy watch subscriptions |
| `drawingStore.ts` | Chart drawings (`bamendjou:drawings`, version 2): persists `drawings`, mirrored to `/chart/drawings`. v2 added `locked` (a locked drawing cannot be moved, resized or removed); `migrate` sets `locked: false` on every v1 drawing. Every upsert sends `locked`; the backend keeps its stored value when a client omits it. `skipHydration` (rehydrated in `StoreHydration`) |
| `drawingPrefsStore.ts` | Browser-wide drawing settings (`bamendjou:drawing-prefs`, version 1): persists `fibExtraLevels` (127.2% and 161.8% lines, default false) and `fibZoneHighlight` (50-61.8% band, default true). One setting for all Fibonacci drawings, set from the edit bar. `skipHydration` (rehydrated in `StoreHydration`); `migrate` and `merge` both replace a missing or non-boolean value with that field's default |
| `chartStore.ts` | Active chart symbol + interval |
| `performanceStore.ts` | Portfolio performance history |
| `autoTradeStore.ts` | Auto-trade state |
| `universeStore.ts` | Selected universe + custom symbols |
| `structureStore.ts` | Market structure cache |
| `levelsStore.ts` | `/chart` support/resistance Levels (`bamendjou:levels`, version 1): persists `levelsVisible`, zone `settings` and `savedTargets` (typed target prices per upper-cased ticker; at most 4 entries per symbol, saved prices and multiple-based lines counted together; at most 40 symbols, oldest dropped). Multiple-based ATR `lines` and `hydrated` are not persisted. `skipHydration` (rehydrated in `StoreHydration`); every action is a no-op until `hydrated`, and after a failed storage read nothing is written for the rest of the session. `migrate` and `merge` both drop invalid stored entries |
| `analysisStore.ts` | Single-symbol Analysis page state (`/analysis`) — fetched `StockAnalysis` result, loading/error; non-persisted `openedFrom` (the scan's horizon and direction) set by `openFromScan` when Deep dive opens the page from a Step 5 row, cleared by a free search |
| `eventThresholdsStore.ts` | Per-horizon event-proximity reject/caution day windows, fetched from the backend at app start (mirrors `scoring_rules.yaml`'s `horizons.<horizon>.event` block; falls back to hardcoded values if the fetch fails) |
| `ivThresholdsStore.ts` | Per-horizon IV rank pass/caution thresholds, fetched from the backend at app start (same fetch-with-fallback pattern as `eventThresholdsStore`) |
| `searchProfilesStore.ts` | Saved scan-parameter search profiles (name + snapshot) — backend (`/api/search-profiles`, opaque JSON snapshot) is the truth, **no `persist()`**; CRUD via async `saveProfile`/`updateProfile`/`renameProfile`/`deleteProfile`; legacy `bamendjou:search-profiles` copy uploaded once via `lib/legacyUpload.ts` |
| `journalStore.ts` | Trade-journal entries — the backend is the sole source of truth from the first write, so **no `persist()`** and no localStorage key (a deliberate divergence from `chartAlertStore`). Optimistic local mutation + `syncEntries()` reconcile; the order of its error handling is load-bearing (a failed mutation must `await syncEntries()` *before* setting `error`) — read the file header before touching it |
| `notesStore.ts` | One overwritable free-text note per symbol, backend-synced (not localStorage). Shared by the Chart sidebar, the Portfolio EditDrawer and the Portfolio sidebar, so an edit in one is visible in the others without a refresh. Local edit applies instantly; the backend write is debounced 600ms via a module-level timer `Map` (not Zustand state — timers aren't serializable), mirroring `portfolioStore`'s patch-flush pattern |
| `portfolioUiStore.ts` | Ephemeral `selectedSymbol` for the Portfolio page, shared with its `@contextRail` sidebar — a separate parallel-route component that cannot read the page's local state. Not persisted |
| `watchlistUiStore.ts` | Ephemeral `selectedSymbol` for the Watchlist page, same `@contextRail` reason as `portfolioUiStore`. Deliberately **not** `chartStore.symbol`, which defaults to `'AAPL'` and is persisted and so can never represent "nothing selected" |
| `tradeCardUiStore.ts` | Ephemeral `activeCard` — the card Step 7 is showing (Step-6 pick applied, recomputed plan merged) plus `rrPending` and the shown contract's identity verdict (#936: a conflicting or unverified one is not graded), published by the page for its `@contextRail` pre-trade checklist, same parallel-route reason as `portfolioUiStore`. The rail must read this, never the raw scan candidate (that is the auto-pick). Not persisted; cleared on unmount |
| `directSendNotesStore.ts` | Step 7's direct-send notes (P1b-i): one note per rec_id when a Place Limit/Market send may have left a Portfolio row with no order, or an order whose status is unknown. Each note has a Remove button that hard-DELETEs exactly its rec_id after a confirm. **No `persist()`**, deliberately (decision `P1B1-NOTE-IN-MEMORY-2026-09-25`): module-level, so a note survives Prev/Next, other sends and leaving Step 7, and goes only on a full reload or a successful Remove |
| `earningsOverrideStore.ts` | Step 7 red-zone earnings override, per symbol, valid only for the scan it was confirmed on; unlocks Pin and Track basket, never Place or auto-trade. **No `persist()`**. Zones and reason text come from `lib/earningsGate.ts` (decision `EARNINGS-HOLD-TIERS-2026-12-09`) |
| `configHealthStore.ts` | DOCC-5 poll state for the frame-wide config-health banner and the TopBar chip (`GET /api/config/health`, every 30 s while visible). **No `persist()`**: a stored health verdict would be the stale green the slice prevents. Both components read the tier only through `useConfigHealthView()` → `lib/configHealth.ts` `tierOf` |

`scanStore.regime` (raw market-overall status) and `scanStore.combinedRegime`
(`alignmentVerdict(direction, descriptor)` — direction-aligned verdict) are kept in sync across
Steps 1-3 as the user progresses; StepNavBar reads `combinedRegime` for the REJECT gate.
`scanStore.screenerMode` switches between the Options path (steps 4-ranking → 5-vol-events → 6-contracts → 7-trade-card), the Stocks path (steps 4-stocks → 6-backtest → 7-position-card), the Pre-Breakout path (step 4-prebreakout only — self-contained, no steps 5-7), and the Income path (step-1-income only: scan and display, no send dialog, no broker; spec #915).

---

## Backend (`backend/`)

Connected to the frontend via `frontend/lib/api.ts`.

| Layer | Choice |
|---|---|
| Framework | FastAPI + Uvicorn |
| Validation | Pydantic v2 |
| ORM / migrations | SQLAlchemy v2 + Alembic |
| Database | PostgreSQL via AsyncPG; aiosqlite fallback |
| Tests | pytest + pytest-asyncio |

Key paths: `backend/app/main.py` (entry), `backend/app/routers/` (endpoints), `backend/app/services/` (business logic), `backend/app/scoring/` (scoring algorithms), `backend/app/data/` (data adapters), `backend/config/*.yaml` (contract_rules, risk_rules, scoring_rules, strategy_params, strategy_watches, valuation, settings).

Test fixtures live in `backend/tests/fixtures/` (OHLCV JSON files per symbol).

### Scan reports and evidence history

- **`scan_reports`** (`services/scan_reports.py`): the stored scan report of a run. Cleanup keeps the latest and the last usable report per category, plus running ones.
- **`scan_evidence_history`** (`services/scan_evidence_history.py`, table of the same name, migration `b6e1f4a8c2d7`): append-only copies of terminal scan reports and of the safe view of legacy scan sessions; no foreign keys. Setting `SCAN_EVIDENCE_HISTORY_ENABLED` (`config.py`, default `False`) is the kill switch; when on, a failed copy rolls back the whole report write (fail-closed). `python scripts/import_scan_evidence_history.py` (from `backend/`; dry run unless `--apply`) copies what already exists. Runbook: [P04-943-evidence-history-runbook.md](search-profiles/redesign/P04-943-evidence-history-runbook.md).

---

## Screener workflow

The screener has four modes toggled in the layout header: **Options**, **Stocks**, **Pre-Breakout** and **Income**.
Steps 1–3 are shared; step 4 onward diverges per mode. Options continues through steps 4–7; Stocks through steps 4–6;
Pre-Breakout is a single self-contained step 4 with no steps 5–7 (see below).

### Shared steps

| Step | Slug | Description |
|---|---|---|
| 1 | `step-1-regime` | Market regime — Markov/HMM banner, SPX/NDX charts, EMA/VIX metric grid, horizon regime card, sector heatmap, market news |
| 2 | `step-2-universe` | Universe picker (SP500, NDX100, DOW30, custom) + price/cap min-max filters |
| 3 | `step-3-direction` | Direction (Bullish/Bearish) + horizon preset, Execution Parameters panel (63 param definitions), Run Scan button |

### Options path (steps 4–7)

| Step | Slug | Description |
|---|---|---|
| 4 | `step-4-ranking` | Sortable ranked candidates table (Δrank, Δscore), right-panel candlestick chart, per-component score cards |
| 5 | `step-5-vol-events` | IV rank mini bar, IV percentile column, event proximity gate (per-horizon reject/caution window fetched from `/api/config/event-thresholds`, e.g. Swing reject <21d / caution <45d) |
| 6 | `step-6-contracts` | 12-col sortable contracts table, ContractStar |
| 7 | `step-7-trade-card` | CandidateNav (Prev/Next/Pin), basket, SendToBrokerDialog, AlternativeContractRow |

### Stocks path (steps 4–6)

| Step | Slug | Description |
|---|---|---|
| 4 | `step-4-stocks` | Strategy picker (7 strategies, StrategyParamsPanel, Pre-warm history) + Run + results table, StockPositionCard, StockSendDialog |
| 5 | `step-6-backtest` | Backtest results per candidate — confidence gate (pass/fail), win rate, expectancy |
| 6 | `step-7-position-card` | Position card with ConfidenceBadge + broker execution mode selector (IBKR/Tradier/Alpaca paper) |

### Income path (one screen; #915, stage 1)

Option SELLING (cash-secured puts), Unvalidated, research only. Backend: `routers/income.py` (`POST /api/income/scan`, `GET /api/income/config-health`, and the background job `POST /api/income/scan-jobs` (202, 409 while one runs) / `GET /api/income/scan-jobs/{id}` that the desktop screen starts and polls, INCOME-SCAN-JOB #971: `services/income_scan_jobs.py`, in memory only, one live job, no notification), `services/income_scan.py` (`run_income_scan`, the whole scan body shared by both endpoints), `schemas/income.py` (result: candidates, paused, waiting, dropped with the gate that dropped each), `services/income_config.py` (loader, `validate`, `health`) reading `backend/config/income_rules.yaml` (thresholds in 0-100 units; Ripster clouds 5/12, 34/50 and 72/89, the last two accepted by Kenneth on 2026-12-24; a cloud with `verified: false` is warned about on the screen; credit assumption defaults to the bid). The file is separate from `contract_rules.yaml`, whose long-premium rules are unchanged, and Income's health check is its own (`config_health.FILES` does not list it). `services/income_swap.py` runs after the IV check: a stock under `min_iv_pct` is replaced by its `leveraged_mapping` partner, whose own chain supplies the IV (card shows the partner's numbers, the original only as `mapped from`); no IV is never swapped, one swap only, no partner or partner also under the minimum drops at the `universe` gate. `services/income_trend.py` (Gate 3, after the swap) checks Ripster clouds 2-4 on each candidate's own (post-swap) completed weekly bars, then completed daily bars: weekly under `ripster.weekly_green_clouds_min` goes to `paused`, daily under `ripster.daily_green_clouds_min` goes to `waiting` ("hold off today"), missing, stale, short or corrupt history drops at the `trend` gate. `services/income_entry.py` (Gates 4 and 5, after the trend gate, same completed bars and the same one-per-symbol candles fetch) keeps a stock only if its last completed session fell `entry_timing.day_drop_min_pct`-`day_drop_max_pct` or its close sits `pullback_min_pct`-`pullback_max_pct` below the highest high of the last `pullback_lookback_sessions` sessions (otherwise `waiting`, "Wait for a red day"), then routes it by Wilder RSI (`rsi_tiers.period`) on completed weekly closes against the `rsi_tiers` lower bounds: 70+ to `waiting`, OTM/ATM put stays a candidate, the 40 and 30 tiers and below drop at `rsi_tier` as a different instrument; candidates are ordered by lowest weekly RSI. `services/income_put_selection.py` (Gate 6, T9 #927, after Gate 5) prices every put of the stock's own chain (credit = the bid, or `put_selection.credit_fill_pct_between_bid_and_ask` toward the ask rounded down; yield = credit / strike; chance of profit = 1 - |delta|, missing or 0 delta = "no delta"; price if assigned = strike - credit; breakeven distance; collateral = strike x 100 x `put_selection.contracts`; buy-back at `profit_take_pct`), keeps the puts that meet the mode's yield, chance-of-profit and breakeven floors (and ceilings, below) and `contract_rules.yaml`'s `hard_reject` open-interest and spread limits (read through `contract_validator.hard_reject_liquidity_limits`), picks live quotes first with the RSI tier steering the strike (ATM tier highest qualifying strike, OTM tier lowest), and ranks stocks live first, then by yield (per week for a `per_week` mode), then by lowest weekly RSI; a chain with no qualifying put drops at `put_selection`, a no-chain / no-IV stock stays listed, not ranked. `services/income_earnings.py` (Gate 7, T11 #929, after Gate 6) judges each put against the next report of its subject (a leveraged single-stock fund uses its company's via `leveraged_mapping`; an ETF subject has none), looked up in `app.data.market` from Tradier then the yfinance calendar; statuses `not_applicable`, `inside` (today to expiry day inclusive), `clear`, `unknown` and `not_checked` (no put); `earnings.action` `flag` keeps the rank and marks the card, `drop` moves an `inside` stock to `dropped` and renumbers the rest, and `unknown` is never dropped. All four modes run Gates 2-7 (T10 #928 for Gates 2-6; Gate 7 by T11 #929), each on its own DTE band: a `per_week` mode (`yield_basis`, Low-risk weekly) judges and ranks by yield x 7 / days to expiry, `max_yield_pct` / `max_chance_of_profit_pct` (and the breakeven maximum where `breakeven_buffer_is_ceiling`) are inclusive ceilings, and when no expiry lies in Set-and-forget's band `income_chain.fetch_mode_chain` fetches once more up to `dte_hard_max` (120 days), for the IV and the put alike, with the card saying it is beyond the band. `run_income_scan` memoises one chain and one spot fetch per symbol per scan, shared by the IV gate, the swap and the put. The macro events Gate 1 stops on (`market_safety.macro_events`: FOMC, CPI, jobs) are kept by hand up to `macro_events_valid_through`: add the next year's dates once a year, and after that date the scan warns that the list is out of date. Standing safety test `backend/tests/test_income_never_reaches_orders.py`: no Income module may import or load an order, broker, exposure, daily-risk or auto-trade module.

### Offline Income validation study (#1140)

Offline and read-only; not part of the live scan. `services/income_validation.py` (engine: synthetic put chains, replay of the Income gates, simulated trades, statistics and verdicts), `services/income_validation_data.py` (read-only loaders), `scripts/income_validation_study.py` (CLI). Protocol and run steps: `docs/superpowers/measurements/income-validation/PROTOCOL.md` and `RUNBOOK.md`.

### Pre-Breakout path (step 4 only)

| Step | Slug | Description |
|---|---|---|
| 4 | `step-4-prebreakout` | Setup scanner with an in-page sub-toggle between three scan modes — `prebreakout`, `pullback`, `fib` (`PreBreakoutParamsPanel`, `FibPullbackParamsPanel`) — surfacing per-symbol ATR/range/volume ratios, proximity to swing levels, and Fibonacci retracement hits. No separate contract/trade-card step; candidates are actioned inline via `WatchStar` and `CompositeAlertDialog` instead of a step 5–7 handoff. |

StepNavBar handles Back/Next navigation and keyboard shortcuts (←/→).
If `scanStore.combinedRegime === 'REJECT'`, clicking Next on Step 1 shows a confirmation overlay.

---

## Stock scanner pipeline

All stock-mode logic lives in `backend/app/`:

| Module | Path | Role |
|---|---|---|
| `stock_scorer` | `scoring/stock_scorer.py` | 5-rule weighted scorer (trend, pullback, trigger, event, vol) → `StockScoreCard` (0–100) |
| `trend_dispatch` | `scoring/trend_dispatch.py` | What the scan routers call to score a stock: `stock_scorer` for the classic trend methods, plus `multi_factor` (request override only) and the refusal of any other method. Kept out of the verdict-locked files with `services/horizon_request.py` (the `horizon_settings` checks, effective preset) and `data/confidence_settled.py` (the settled-bars cache write); no code hashed by `config/verdict_files.lock.json` may import them |
| `fundamentals_scorer` | `scoring/fundamentals_scorer.py` | EDGAR-sourced health score (growth 35%, quality 35%, risk 30%) → `FundamentalHealth` (0–100). A group with no usable metric has no score, and the overall score is withheld (null, shown as missing) when any group has none or equity is negative; missing numbers are never filled in |
| `signal_confidence` | `scoring/signal_confidence.py` | Backtest-based confidence layer |
| `entry_quality` | `scoring/entry_quality.py` | Entry quality sub-score |
| `reward_risk` | `scoring/reward_risk.py` | Reward/risk ratio scoring |
| `strategy_engine` | `services/strategy_engine.py` | 9 named signal functions: the 7 exposed by the `step-4-stocks` picker — `pullback_ema_signal`, `breakout_base_signal`, `ma_crossover_signal`, `mean_reversion_rsi_signal`, `mean_reversion_bb_signal`, `mean_reversion_vwap_signal`, `mean_reversion_vwap_daily_signal` — plus `breakout_setup_signal` and `_fibonacci_pullback_signal`, used by the `step-4-prebreakout` scanner instead |
| `strategy_backtest` | `services/strategy_backtest.py` | Vectorised backtest runner over OHLCV bars — returns win rate, expectancy, passes_gate |
| `walk_forward` | `services/walk_forward.py` | Rolling + anchored WFO fold construction over strategy_backtest |
| `strategy_param_optimizer` | `services/strategy_param_optimizer.py` | Grid-search param tuning driven by WFO |
| `strategy_watch_evaluator` | `services/strategy_watch_evaluator.py` | State-machine evaluator — emits transition events (idle→entry, armed→exit) for strategy watches |
| `fundamentals_gate` | `services/fundamentals_gate.py` | Applies `fundamentalsGate` thresholds (caution/reject/D-E cap) as a status cap. A withheld score caps to CAUTION in both directions; safety flags still REJECT first |
| `valuation` | `services/valuation.py` | Analysis-page valuation lines maths (TTM EPS steps, trailing P/E per bar, median and IQR bands). Pure; its `REASONS` are the codes of the `valuation` section |
| `valuation_section` | `services/valuation_section.py` | Builds the `valuation` section of `/api/analyze-stock` from raw-source `ohlcv_daily` closes, the cached SEC EPS series and splits. Read-only; never raises, a failure is an unavailable section with a reason |
| `analysis_sections` | `services/analysis_sections.py` | Other read-only Analysis-page sections: earnings detail, reward/risk, quarterly trend |
| `analysis_verdict` | `services/analysis_verdict.py` | Pure verdict engine (setup, valuation and timing lanes to Buy now / Short now / Watch / Avoid); never feeds back into score, status or gates |
| `verdict_history` | `services/verdict_history.py` | Appends a row to the `verdict_history` table after each `/api/analyze-stock` (FastAPI background task, own session, best effort: a failure is logged and never fails the analysis). Append-only; a row is skipped when the latest row of the same symbol/horizon/direction/strategy/scoring version has the same content hash (day-varying text is not hashed) |
| `valuation_coverage` | `cli/valuation_coverage.py` | Read-only command (`python -m app.cli.valuation_coverage [--fetch] [--symbols A,B]`): how many scan-universe symbols get a valuation reading, and how many per reason |

Config: `scoring_rules.yaml` (scorer weights/thresholds), `strategy_params.yaml` (strategy defaults), `strategy_watches.local.yaml` (per-symbol watch subscriptions, their schedule and each watch's progress; written by the app, gitignored; on first start it is copied once from the tracked `strategy_watches.yaml`, which the app never writes. `BAMENDJOU_STRATEGY_WATCHES_PATH` points it elsewhere, with no copy). `valuation.yaml` (valuation lines: windows, `min_bars`, cap, band width `k`; every key required, validated by `config_loader.load_valuation_cfg`, watched by config_health, restart to apply). `edgar_predecessor_ciks.yaml` (SEC CIK of a company's predecessor filer, read by `data/edgar.py`; any fault means no overrides; watched by config_health, restart to apply).

---

## Integrations

### Data adapters (`backend/app/data/`)

| Adapter | File | Notes |
|---|---|---|
| EDGAR | `edgar.py` | Pulls SEC XBRL fundamentals → `FundamentalsSnapshot`; nightly prefetch via `edgar_scheduler.py`; reader rules and stored-row versioning under "EDGAR fundamentals" below |
| Tradier | `tradier_paper.py`, `tradier_stream.py` | Paper trading + streaming quotes |
| IBKR | `ibkr.py`, `ibkr_paper.py` | Client Portal API paper trading |
| Alpaca | `alpaca.py`, `alpaca_paper_execution.py` | Paper trading |
| Tastytrade | `tastytrade_bridge.py`, `tastytrade_session.py`, `tastytrade_iv.py`, `tastytrade_paper.py` | Paper trading + real IV Rank/Percentile; `tastytrade_bridge.py` routes every sync-to-async tastytrade call through one persistent background event loop — the SDK itself is async, but three code paths reach it from sync code (`tastytrade_iv.py`'s module-level fetch wrapper, `tastytrade_paper.py`'s order adapter, and the `_probe_tastytrade` health probe in `routers/data_sources.py`), so the bridge composes with `asyncio.to_thread` in `market.py`'s IV fetches rather than replacing it. Order execution: `/broker/stock-order` and `/broker/option-order` run broker adapters in worker threads (`asyncio.to_thread`); the auto-trade `/fire` path still executes broker calls synchronously inside the endpoint (known limitation) |
| Tiingo | `tiingo.py` | EOD/intraday price data |

Credentials stored via `credential_store.py`; broker routing via `broker_router.py`.

### EDGAR fundamentals

**Reader** (`app/data/edgar.py`, annual figures from 10-K FY rows):

- *Fiscal year*: the newest FY end among all revenue tags and `NetIncomeLoss` (equity, then current assets, only when neither has one). Every number of a snapshot is read at that exact end.
- *Revenue*, first tag with a row: `Revenues`, `RevenueFromContractWithCustomer{Excluding,Including}AssessedTax`, `SalesRevenueNet`, `SalesRevenueGoodsNet`, `RevenuesNetOfInterestExpense`. The quarterly valuation series reads the same list. The annual snapshot alone then tries `RegulatedAndUnregulatedOperatingRevenue` (`_ANNUAL_ONLY_TAGS`: some utilities report revenue only there).
- *Fallbacks* (annual snapshot only): gross profit = revenue − the first cost-of-revenue tag (`_COST_OF_REVENUE_TAGS`); operating income = revenue − `CostsAndExpenses` (never `OperatingExpenses`); equity including noncontrolling interest when there is no `StockholdersEquity`.
- *Total debt* is long-term debt plus the short-term debt the filing's own tags show to be outside it. Long-term: the plain and the lease-inclusive (finance leases, not operating leases) tag families are each summed and the larger one wins; with neither, `DebtLongtermAndShorttermCombinedAmount` (which includes short-term debt) is used alone. A long-term figure with no current maturities gets `ShortTermBorrowings` (at most `DebtCurrent`), else `DebtCurrent`. Otherwise commercial paper, borrowings or bank loans are added only when, together with the current maturities, they make up `DebtCurrent`, and never more than what is not already in the figure. No proof, no addition. Exact rule: `_total_debt_at_end`.
- *Ticker*: exact match in the SEC ticker file, else `.` as `-` (`BRK.B`). A company whose own record has no fiscal year is read from `config/edgar_predecessor_ciks.yaml` (XOM, SYY); a failed fetch does not fall back.
- *Industry code*: `sic` comes from the SEC submissions record (`None` if that fetch fails). `not_applicable_for_sic` sets `not_applicable` to gross margin + current ratio for SIC 6000-6599 and 6798 (banks, brokers, insurers, real estate, REITs) and to gross margin for 4900-4949 and 4991 (utilities). The values are still computed; no scorer, gate, API or screen reads the flag.

**Stored rows** (`services/fundamentals_store.py`, table `fundamentals`). The reader version `sec_edgar:v4` (`edgar.READER_VERSION`) is written to `source`; bump it when a reader change must replace stored rows. A lookup is a cache hit only on a current-version row fetched within 90 days; otherwise it refetches, so the next nightly run replaces the old reader's rows. When the refetch yields nothing, the newest stored row of any version is returned (and fetched again on the next lookup); rows are never deleted. The `sic` column needs `alembic upgrade head` (from `backend/`) on an existing database.

**Measuring gaps** (read-only, no database): from `backend/`, `python scripts/measure_fundamentals_gaps.py [--symbols-file F] [--cache-dir D] [--json OUT] [--as-of YYYY-MM-DD]`. Default symbols: the nightly prefetch universe (S&P 500, Nasdaq-100, Dow 30). It counts missing metrics, both margins missing, gross margin above 1.0 and fiscal years older than 18 months, per class (fin, reit, util, other; an unknown SIC counts as other). Exit code 2: the SEC ticker file could not be loaded. Other failed requests only print a warning, so check it before comparing numbers. To compare two readers, run both with the same `--symbols-file`, `--cache-dir` and `--as-of`; for the older one, copy the script into that checkout's `backend/scripts/`.

**Measuring short-term debt** (offline, read-only): from `backend/`, `python scripts/measure_short_term_debt.py --cache-dir D [--symbols-file F]`, where `D` is a cache filled by the script above. It makes no request and opens no database; a symbol without a cached CompanyFacts file is counted and skipped. It prints markdown: each short-term rule and the reader against the filers' own `DebtLongtermAndShorttermCombinedAmount` (newest year per filer, and every year since 2021), then the companies whose latest total differs from long-term only, with debt-to-equity before and after and the scoring-band crossings. Exit code 2: no SEC ticker file in the cache.

**Index lists** (`app/data/index_lists.py`): the only code that reads or writes the S&P 500, Nasdaq-100 and Dow 30 member lists (columns `symbol,sector,liquidity,name,industry`). Runtime files live in `backend/data/index_lists/{sp500,ndx100,dow30}.csv` (git-ignored, with `retired.csv` for sectors of removed symbols); the committed seeds `app/data/{sp500,ndx100,dow30}.csv` are the fallback when a runtime file is missing or fails structural read validation (an error is logged, never a half-read). `universe_presets`, `sector_map` (order: sp500, ndx100, dow30, `retired.csv`, `sector_overrides.csv`; all in its mtime check), `routers/sectors.py`, `strategy_basket`, `sp500_update_service` and the scripts read through it; `NDX100` / `DOW30` are no longer constants. Tests never touch the real runtime directory (conftest pins it to an empty temp folder). `index_lists.member_name(symbol)` gives the list's company name, the fallback of the company-name lookups (`routers/symbols.py`, `data/market.py`) when `KNOWN_NAMES` has none. The seeds are refreshed every three months (8 Jan/Apr/Jul/Oct, or by hand) by `.github/workflows/index-seed-refresh.yml`, which runs `scripts/refresh_seed_lists.py` and opens a pull request that only Kenneth merges; it never writes to `main` and never edits `sector_overrides.csv` (stored verdict cells hash it), so its report names the removed symbols that are left without a sector. A list over its change limit is held (red run) until the workflow is started with `force`. It needs the repository setting "Allow GitHub Actions to create and approve pull requests", and CI on that pull request starts only after "Approve workflows to run".

**Index-list update (membership -> volume -> follow-up).** One run is `services/index_lists_pipeline.py`:

1. *Membership* (`services/index_membership_service.py`): fetches the three Wikipedia pages (`table#constituents`; User-Agent from `settings.yaml` `index_lists.user_agent`, default the GitHub repo string), validates each list on its own (ticker pattern, no duplicates, S&P 495-510 / Nasdaq 98-105 / Dow exactly 30 rows, every S&P sector mapped) and writes a list only when it passes. A change over the limit (S&P 20, Nasdaq 12, Dow 4 adds + removes) is **held**; a scheduled run also needs the identical whole member set seen on an earlier scheduled run at least 12 hours before (the *candidate* in `state.json`). Manual runs, Preview and Apply neither read nor replace the candidate. Every membership write keeps a dated `*.membak` backup (newest 14) and is atomic. A removed symbol's sector goes to `retired.csv`; a known sector, industry or name is never overwritten by nothing.
2. *Volume* (`services/sp500_update_service.run_volume_step`): yfinance dollar volume over the list as it is after step 1; re-reads the list and merges only the `liquidity` column. Runs even when step 1 failed or was held.
3. *Follow-up*: price-history ingestion for added symbols (scan exclusions applied, counted against the nightly Tiingo share) started on the app's event loop with `run_coroutine_threadsafe`, plus a fundamentals prefetch. A failure to start is recorded and fails nothing; if an ingestion is running, the next nightly run loads them.

**Writer lock** (`app/data/index_lists_lock.py`): an operating-system file lock on `backend/data/index_lists/.lock` (`msvcrt.locking` on Windows, `fcntl.flock` elsewhere, non-blocking), released by the system when the process ends, so a killed backend leaves nothing stale. Run, Apply, Preview, `scripts/update_index_lists.py` and `scripts/update_sp500_liquidity.py` all take it; the API answers 409 naming the holder, a scheduled run records "skipped, lock busy", a script exits 1. `/api/data/sp500/status` `in_progress` stays true for steps 1-2 (the restart guard reads it).

**Runtime files** (all in `backend/data/index_lists/`, git-ignored): the three lists, `retired.csv`, `state.json` (candidates, time of the last scheduled run, stored previews, notification markers, `last_report`), `last_skip.json` (the last run that never started, written without the lock), `.lock`.

**Report and notification.** Every run that got past the lock saves `last_report` (mode, times, per list status applied/updated/unchanged/held/waiting/rejected with adds, removes and reason, volume, follow-up, notification). `notify_enabled_channels` is used when a list changed, was held or was rejected; the same held change or rejection reason is sent once.

**Schedule** (`config/sp500_schedule.yaml`, `sp500_schedule_store.py`): `enabled`, `time` (default 04:00), `days_of_week` (0 = Monday, default every day), `timezone` (`Europe/Berlin`, `America/New_York` or absent = operator zone) and `membership_enabled` (default true). The job is a `CronTrigger(..., timezone=<zone>)`, so a named zone follows its own clock changes. A second scheduled run within 6 hours of the last is refused (the autumn change night can fire a 02:00-02:59 time twice); Run now, Apply and the script are not.

**Manual mode and API** (`routers/ingestion.py`, `routers/index_lists.py`):

| Call | Effect |
|---|---|
| `POST /api/data/sp500/update` | Run now: the full pipeline, same safety limits, no second-sighting wait. 202, or 409 when a run is going or the lock is held |
| `GET/POST /api/data/sp500/schedule` | The schedule fields above plus `next_run` |
| `POST /api/data/index-lists/preview` | Fetch + diff, writes no list; stores the fetched pages in `state.json` under a new id (kept 24 h, newest 5) with a hash of each current member set |
| `POST /api/data/index-lists/apply` `{preview_id}` | Same pipeline with step 1 replaced by the previewed membership (change limit and second sighting skipped, rules 1, 4 and 5 kept). 404 unknown id, 410 older than 24 h, 409 a list changed since the preview or the lock is busy; a refused apply keeps the id, a started one uses it up |
| `GET /api/data/index-lists/report` | `{last_run, last_skip}` |
| `GET /api/data/index-lists/status` | `{lists: {name: {count, source: runtime or seed, error}}}`; Step 2 reads its universe card counts here |
| `python backend/scripts/update_index_lists.py [--dry-run] [--force]` | Membership + volume under the same lock; `--force` skips the change limit; no follow-up (no app loop), the next nightly ingestion loads new symbols |

All the POSTs are desktop-only: the phone route guard (`mobile_auth_guard.py`) lets an edge session make only its four pinned writes. Removing a symbol from a list never deletes bars, positions, watches or alerts; `nightly_universe()` also keeps every symbol with an open position, watchlist entry, strategy watch or alert rule.

### Scheduled jobs

| Job | Scheduler | Trigger |
|---|---|---|
| EDGAR nightly prefetch | `edgar_scheduler.py` | Cron; prefetches SP500+NDX100+DOW30 fundamentals |
| Index lists and volume | `sp500_scheduler.py` | Cron in the chosen zone (default 04:00, Berlin or New York or operator zone); runs `index_lists_pipeline` (membership, volume, follow-up) |
| Strategy tuning | `tuning_scheduler.py` | Cron; runs WFO param optimizer |
| Strategy watch evaluation | `strategy_watch_scheduler.py` | Periodic; evaluates all enabled watches, dispatches notifications |
| Scan | `scan_scheduler.py` | On-demand + scheduled stock scans |
| Ingestion | `ingestion_scheduler.py` | Historical OHLCV ingestion |

### Notifications (`backend/app/services/notifications/`)

Dispatch layer (`notifications/dispatch.py`) sends Gmail + Telegram only. In-app websocket alerts are a separate path: `alert_service.broadcast` from `portfolio_alert_monitor.py` / `regime_monitor.py` via the `ws_alerts` router.

---

## Settings page

Sub-nav (`SECTIONS` in `app/(frame)/settings/page.tsx`): Appearance (theme + density), Scan
(continuous scan + cadence), Strategy scan (signal tolerances + backtest thresholds), Brokers
(paper trading accounts + live Tradier market-data token; other Live sections locked), Risk (exposure limits + portfolio value),
Regime (Markov/HMM preset parameters), Notifications (Gmail + Telegram alert delivery), Data
(nightly OHLCV ingestion schedule; EDGAR; "Index lists and volume": zone, days, membership switch, next run in Berlin and New York time, Run now, Preview and Apply behind a confirm dialog, last report), Strategy Tuning (walk-forward parameter optimization).

Score weights and indicator parameters are **not** configured here — they live in the Step 3
(`step-3-direction`) Execution Parameters panel. There is no separate "Score weights &
parameters" tab or `customW`/`customParams` horizon-strip UI in Settings today.

---

## Mobile access

Opt-in phone access behind a passkey, read-only except nine writes (scan start/cancel, push on/off, five paper-order calls): backend (MOBILE-P1A) and phone app (MOBILE-P1b, a PWA on `/m`). Setup, order of steps, smoke tests and how the phone app behaves offline: `docs/mobile/SETUP.md` (Caddy example: `docs/mobile/Caddyfile.example`).

### Backend

- **Guard**: `backend/app/mobile_auth_guard.py` (`MobileAuthGuard`, pure ASGI, added between `NonFiniteJsonGuard` and CORS in `create_app()`). A request through Caddy carries `X-Bamendjou-Edge` = `MOBILE_EDGE_SECRET`; edge requests need a passkey session, GET/HEAD/OPTIONS only except exactly nine writes (`POST /api/scan-jobs`, `POST /api/scan-jobs/{id}/cancel` with a 32-lowercase-hex id, `POST` and `DELETE /api/push/subscribe`, and `POST /api/phone-orders/exit-methods`, `/preview`, `/confirm`, `/{rec_id}/cancel`, `/{rec_id}/reconcile` with `rec_id` = `REC-<13 digits>-<4 of A-Z0-9>`; exact method and raw path, checked after the deny list), and `/settings/credentials`, `/broker`, `/auto-trade`, `/api/stock-scan` (its raw results carry the order token `cell_grant`) are denied for any method. Direct requests pass only from loopback or `MOBILE_TRUSTED_NETS`; proxy headers without the secret are refused 403.
- **Router / service**: `backend/app/routers/mobile_auth.py` (`/api/mobile-auth`, mounted only when the secret and `WEBAUTHN_*` are set), `backend/app/services/mobile_auth.py`. **CLI**: `cd backend && python -m app.cli.mobile_auth enrol|list|reset` (passkeys are created only with an `enrol` code and removed only by `reset`).
- **Variables**: `MOBILE_EDGE_SECRET` (32+ chars), `MOBILE_API_HOST`, `MOBILE_TRUSTED_NETS`, `WEBAUTHN_RP_ID`, `WEBAUTHN_ORIGIN`, `MOBILE_SESSION_DAYS`, plus `CORS_EXTRA_ORIGINS`. **Any** `MOBILE_*` / `WEBAUTHN_*` variable, even empty, switches the guard on and the backend refuses to start without a valid secret; with `WEBAUTHN_*` missing the guard is active but login is unavailable (fail-closed). Write `.env` and check the startup policy line before starting Caddy.

### Phone app (`frontend/`)

- **Where**: one hash-routed page `app/(mobile)/m/` (`#/home`, `#/portfolio`, `#/watch`, `#/scan`, `#/scan/<jobId>`, `#/more`, `#/chart/<symbol>`, `#/enrol`), `components/mobile/`, `lib/mobile/`, `public/m-sw.js`, `public/m/` (manifest and icons; `scripts/make-mobile-icons.mjs`). The root layout's `MinWidthGate`, `StoreHydration` and `ThemeProvider` skip `/m` (`lib/mobile/isMobilePath.ts`).
- **API address**: `MOBILE_API_BASE_URL`, set for the process that runs `next start`, read per request by the `/m` layout. Never put it in the repo-root `.env` or a system/user environment variable: the `MOBILE_` prefix switches the backend guard on. In frontend code call `getApiBase()` (`lib/apiBase.ts`) at use time; never keep it in a module constant.
- **Production build only**: the service worker registers only under `next build` + `next start`, not `next dev` (`start-frontend.bat`). It keeps the app shell, never an API answer; bump `CACHE_NAME` in `m-sw.js` when its caching rules change.
- **Own data layer, four writer modules**: no desktop store, `lib/api.ts` code (types only), `lib/syncStatus.ts` or order module under the mobile tree, and no request method outside `lib/mobile/passkey.ts`, `scanJobs.ts`, `pushSubscribe.ts` and `phoneOrders.ts` (the Scan tab: start/cancel a saved scan, which is a scan-schedule entry on the PC; the More notification switch; paper orders) (`__tests__/mobileReadOnly.static.test.ts` and `.network.test.tsx` enforce it). Screen values come from `useMobileData(part)` (`lib/mobile/mobileData.ts`): `asOf` is the request's start, `live` means younger than 90 s with no later failure; print the time beside the numbers. The chart (`lib/mobile/chartData.ts`) is the one exception: fetched on demand, never stored.
- **Stored on the phone**: IndexedDB `bamendjou:mobile`, one versioned record of six parts (positions, watchlist, watched contracts, regime, last scan, last 50 alerts); scan jobs and results are **not** stored offline. Cleared on Lock now and when the server rejects the passkey, **not** on a 401. A valid session opens the app without a passkey prompt; the offline unlock is a phone-only UI gate.
- **Push variables**: `PUSH_VAPID_PUBLIC_KEY`, `PUSH_VAPID_PRIVATE_KEY`, `PUSH_VAPID_SUBJECT` (`config.py`; all three or push is disabled and its routes answer 503; Telegram is unaffected). Never name them `MOBILE_*`. Subscriptions are limited to a fixed allowlist of push hosts (`services/push.py`). Jobs: `routers/scan_jobs.py`, `services/scan_job_runner.py` (one scan at a time, retention 14 days / 30 jobs). A saved scan may be Income (`mode: "income"`, ADR 0006): everything Income-specific is in `services/income_saved_scan.py`; its jobs and scheduled runs have no status counts, regime, order hint or trade card, and their detail carries the validated result as `income` (`components/mobile/ScanJobs/IncomeResult.tsx`).
- **Scheduled runs on the Scan tab**: each saved scan also shows its latest scheduled run next to its last phone job (`GET /api/scan-jobs` → `runsByEntry`, newest first, order decided by the server; `GET /api/scan-jobs/scheduled/{id}` opens one, phone route `#/scan/scheduled/<id>`). `services/scheduled_run_view.py` decides the order, the fixed error code and whether a stored result may be shown (older format or version → "Result unavailable", never zeros). A finished scheduled run sends a Web Push linking `#/scan/scheduled/<id>`. Read-only: the phone writes are unchanged.
- **Paper orders** (MOBILE-P3-PAPER-TRADE): bullish single-leg options, **Tradier paper only**, via `backend/app/routers/phone_orders.py` (`/api/phone-orders`, every route resolves the passkey session itself) and `services/phone_order.py`. The phone sends references and choices only (stored run + symbol, contract, quantity at or below the server's maximum, LMT/MKT, a computed exit-method row, a passkey assertion); the server computes every number and reuses `position_writer.create_position` and `broker._submit`. Flow: card → **Prepare paper order** → exit method → contract → review (gates re-run, then **Confirm with fingerprint**, a fresh single-use passkey check per order, 403 `passkey_failed`) → status/cancel. Gate codes: `card_not_found`, `stale_run`, `bearish` (direction not Bullish: bearish setups are not validated yet), `spread_card` (a spread), `put_contract` (the chosen contract is a put), `no_contract`, `earnings_red`, `earnings_unverifiable`, `no_stop`, `no_live_quote`, `reject_unconfirmed`, `daily_count`, `identity_unverified` (#936: an Options run saved before contracts were checked, or a linked job or scheduled run whose saved report was replaced; the message says which), `over_limit`, `pick_required`, `draft_gone`, `review_changed`. `ORDER_REASON_FIX` in `phone_order.py` gives each code `run_gates` raises (all but `over_limit`, `pick_required`, `draft_gone`, `review_changed`, which come later in the review) a "what you can do" line (wording only, never the verdict) and `NEEDS_OK` marks `reject_unconfirmed` as the one code that asks for the user's OK; a test fails if a gate code has no row. **Order check** (MOBILE-ORDER-BLOCK-REASONS): `GET /api/phone-orders/checks/{origin}/{id}/{symbol}` (session like every route; same limits as the card reference, 422 otherwise) answers 200 with `state` `ready` / `confirm` / `contract` / `blocked`, `reasons` (`code`, the gate's `message`, the table's `fix`; own contract first), `alternatives_tried`, `orderable_alternative`, `needs_ok`, `warnings`, `contract`, `checked_at`, `later`. The verdict is only `run_gates` (`phone_order.check_order`): the own contract (`auto`), run again with the REJECT OK only after `reject_unconfirmed`; unless the refusal is card-wide (`card_not_found`, `stale_run`, `bearish`, `spread_card`), each listed alternative in the card's order until one passes. It writes nothing, drafts nothing, starts no step-up and calls no broker; it makes the gates' live reads. The phone's trade card shows it in a **Paper order** box at the top (`components/mobile/Order/OrderCheckBox.tsx`, asked once per open and on Check again), and the order screens reached by a link show the box instead of the steps when blocked; the phone keeps no reason sentence of its own (`__tests__/mobileReasonWording.static.test.ts`). No stop-loss order is sent: the stop is an alert only. Status (`GET /{rec_id}`) never says "no order" while one can still be sent (`sending`, `unknown` offer no resend); `cancel` needs the session only, and `reconcile` acts only on the broker's terminal status. Routes `#/order/<origin>/<id>/<SYM>[/exit|/contract|/review]`, `#/order/status/<recId>`, `#/order/list`; offline every order control is off and nothing is queued or retried. Details and Kenneth's sandbox checks: `docs/mobile/SETUP.md` ("Paper orders").
- **Order line on list cards** (MOBILE-ORDER-BLOCK-REASONS T4): every candidate in the three result lists (`GET /api/scan-jobs/manual/{mode}`, `/{job_id}`, `/scheduled/{run_id}`) carries `order_hint` `{state, code, text}` from `phone_order.order_hint`, worked out from the STORED scan only (no live read, so a list of 30 cards makes no quote call) with the order's own functions: `select_contract` for the own contract, `scan_earnings` and the stored REJECT. `blocked` only for reasons that hold for every contract and are at least as strict live (`stale_run`, `bearish`, `spread_card`, scan earnings red or `earnings_unverifiable`, `identity_unverified`); an own-contract `no_contract` / `put_contract` is `open_card` with that code ("own contract: ...; open the card to check the other contracts"); otherwise REJECT is `confirm`, else `open_card` with no code; stock cards are `not_phone`. It never says "ready": only the order check does. A hint is built only for a result that passes the order path's trust rule for its origin (the phone-job and scheduled lists and the order path apply the linked-read check, `linked_reads.check` / `checked_job`, which marks a copy without the `identity_checked` stamp unverified and compares a stamped, linked Options copy with its saved report, blanking any disputed contract; the manual list shows trusted results only, checked from the held result's own `identity_checked` / `contractIdentity`), otherwise `null`. `scheduled_run_view._sanitise_card` (also used by the manual list) keeps it only with a state in `ORDER_HINT_STATES`, a code in `ORDER_HINT_CODES` or null, and a string text. The run views import `phone_order` late (it imports them). The phone list card (`components/mobile/ScanJobs/CandidateCard.tsx`) prints "Order: <text>" as sent, or "Order: open the card for the live check" for `null`; no request is made.
- **Manual runs and trade cards** (MOBILE-SCAN-RESULTS-812): `GET /api/scan-jobs/manual[/{options|stocks}]` lists the PC's last manual runs (a restored stocks run is "unavailable"; Pre-Breakout has none). `/manual` also carries `income`, and `GET /api/scan-jobs/manual/income` opens it: the newest succeeded desktop Income job (`income_saved_scan.latest_manual_job`, in memory, so none after a restart), with no trade card; `…/card/{symbol}` under a manual, job or scheduled run returns a trade card built only by the whitelist `services/phone_trade_card.py`, never the raw candidate. The scan producer saves each contract's status in the Options result (`identity_checked`, `TradeCardData.contractIdentity`), so it survives a restart: the phone's manual run blanks refused slots (see **Blocked contracts** below), and a result saved before the check is shown with `identity_unverified` and cannot be ordered; desktop Steps 4–7 also read and enforce these fields via `UnverifiedScanNotice`, `contractIdentityGate.ts`, `checklistIdentity.ts`, and `tradeCardUiStore.ts` (blocking quotes, pins, tracking, orders, and auto-trade arming on conflicting or unverified contracts). Phone routes `#/scan/manual/<mode>` and `…/<SYMBOL>`; no order control. Offline only the last options list.
- **Blocked contracts** (#936, ADR 0007): a slot the phone refuses (job, scheduled or manual read; `services/linked_reads.py`) loses its name, strike, expiry, call/put and every figure worked out from the contract, including the option loss at the stock stop. It keeps the quoted price (`mid`, and `bid` / `ask` where stored) and `dte`. It carries a server sentence, `contractBlockedReason` on the card or `blockedReason` on an alternative, naming the part that conflicted (symbol, strike, expiry, call/put), never a value, or saying the saved details could not be checked. The trade card prints the card's own as "Blocked", and the order path refuses with `no_contract` and that sentence. Scan-caught conflicts are named from the part words a new run saves: `contractIdentity.primaryParts` / `summaryParts`, carried into job, scheduled and report copies as `contractIdentityParts` (card) and `identityParts` (alternative). A stored copy can never pre-set the sentence. On job and scheduled reads, a slot the saved copy already flags as refused by the producer is blanked first, also when no saved report is compared with it (unlinked, replaced or pruned); one flagged leg of the card blanks the primary and every leg.
- **Shell check**: `npx playwright test --config=playwright.mobile.config.ts` (makes a production build in `.next`, serves it on port 3417).

---

## Key patterns

### Status system
```ts
type Status = 'PASS' | 'CAUTION' | 'REJECT' | 'PENDING' | 'NO_DATA'
// lib/status.ts — statusForScore(score: number): Status
```

### Rank / score deltas
`WatchlistRow` carries both `rankDelta` (position change) and `scoreDelta` (score pts change).
`RankDelta` component accepts a `context` prop for tooltip text ("rank" → "Up 2 ranks since last scan").

### Watchlist
`WatchStar` (stocks) and `ContractStar` (contracts) write to their respective Zustand stores.
Watchlist page has Stocks / Contracts tabs.

### Theme system
- Store: `lib/theme.ts` — `'dark' | 'light'`, persisted to `localStorage` as `'bamendjou:theme'`
- Applied via `<html data-theme="...">` attribute, set by `ThemeProvider/index.tsx`
- `app/layout.tsx` contains an inline no-flash script that reads localStorage before React hydrates — do not remove it

### @contextRail parallel route
- `app/(frame)/@contextRail/` is a Next.js parallel route slot; its segments mirror the main route tree
- Each segment has a `default.tsx` (shown when no page matches) and optionally a `page.tsx`
- The frame layout receives `{ children, contextRail }` and renders the rail in the right column

### AlternativeContract (FR-28)
- `TradeCardData.alternatives?: AlternativeContract[]` — runner-up contracts attached to each trade card
- Each entry carries all standard contract fields plus `reason: string` (plain-text trade-off explanation)
- Step 6 badge shows the count; Step 7 renders them in a collapsible section via `AlternativeContractRow`

### Domain type helpers
```ts
// lib/status.ts
statusForScore(score: number): Status      // 0–100 → PASS / CAUTION / REJECT
worstStatus(...statuses: Status[]): Status

// types/domain.ts
contractId(symbol, strike, expiry, right): string  // "AAPL|185|2025-05-16|C"
contractLabel(c): string                           // "AAPL 185C 05/16"
```

### Chart levels (`/chart`)
Daily support/resistance zones and ATR/target lines on the `/chart` main series (CHART-LEVELS-ATR; plan `docs/superpowers/plans/2026-12-09-chart-levels-atr-targets-plan.md`). Wired in `ChartWorkspace`.

| File | Role |
|---|---|
| `lib/chartLevels.ts` | Pure zone logic: completed daily bars (the bar dated today in US Eastern is always dropped), daily ATR(14) Wilder, pivots (5 bars each side), zones (pivots clustered within 0.5 ATR, at least 2 pivots, strength with a 126-bar half-life), names against the price, the shown subset (2 nearest per side within 5 ATR) and the scale check |
| `lib/chartTargets.ts` | Pure target logic: price window (0.2-5x the last daily close), multiple (above 0, at most 20) and typed-price checks, `priceFromMultiple` (anchor +/- multiple x ATR), `describeTarget` (ATR distance and the zone verdict, measured over all zones, drawn or not) |
| `lib/levelsStore.ts` | Settings, on/off and saved typed prices (row in "Zustand stores") |
| `lib/useDailyLevels.ts` | Fetches `api.getCandlesWithMeta(symbol)` once per symbol per ET day (module-level cache, never the chart's WebSocket candles) and returns either every number (`ok`) or a reason (`unavailable`), never a mix; adjusted or adjustment-unknown bars give `unavailable` |
| `lib/levelTargets.ts` | `entryAnchorFor` (stock: `entryPrice`; option: `entryStockPrice`; none when open positions disagree), `buildTargetInputs`, `useLevelTargets` (clears multiple-based lines on a symbol change) |
| `lib/chartPrimitives/LevelZonePrimitive.ts`, `TargetLinePrimitive.ts` | Drawing only: a full-width band per zone (red above price, green below, opacity by strength); a horizontal line with a right-end label (typed price solid, multiple dashed) |
| `components/organisms/ChartLevels` | Attaches the primitives (no DOM); `buildTargetLines` decides which lines draw and their labels |
| `components/organisms/LevelsPanel` | Toggle, zone settings, status ("levels unavailable (reason)" or hidden-zone count), "+ ATR line" form, the symbol's entries |
| `components/atoms/LevelsButton` | "Levels" button on the chart top bar; disabled until the store is hydrated |

Backend: `GET /api/candles/{symbol}` (`routers/candles.py`) sets `X-Candles-Adjusted: true|false` (yfinance fallback bars are dividend-adjusted, Tradier bars raw; `data/market.py` `candles_adjusted`), absent when nothing was cached; `main.py` lists it in CORS `expose_headers`.

### Zustand persistence

Versioning and storage-key rules: `CODING_STANDARDS.md` "Saved data in the browser".

### Min-width gate

Min-width gate: 1280px (`MIN_WIDTH` in `MinWidthGate/index.tsx`) — shows a "rotate / resize" message below that. (Documented as 1200px until 2026-09-18; the code has always said 1280.)

---

## Core components (original outline)

The initial architecture outline for the Options Screener and Recommendation Assistant.

- Backend: FastAPI service for scan orchestration, portfolio state, trade-card generation, and alert evaluation.
- Frontend: Next.js UI for scan control, ranked stock review, contract detail, trade cards, watchlist, and portfolio monitoring.
- Configuration: central settings file for all thresholds, risk limits, alert behavior, and workflow defaults.
- Persistence: state files for watchlist, portfolio, and audit trail.
- Testing: unit and integration tests for workflow correctness and reproducibility.

## Risk rules

Source of truth: `backend/config/risk_rules.yaml`, enforced by `check_position_risk` in `backend/app/services/portfolio_risk.py`. Settings > Risk rewrites that YAML on save and drops its comments, so rules are recorded here and in code comments, not in the YAML.

- **Option single-position cap = `min(max_single_position_pct, max_loss_per_trade_pct)`** (review fix #4, decision D5). The auto-trader and the direct send place no protective order, so a long option can lose its whole premium. The per-trade loss limit is therefore a premium cap too: with the shipped values (5% and 3.75%) an option is sized to at most 3.75% of the portfolio. `check_position_risk` shrinks `adjusted_size` to fit, and refuses with `single_trade_exposure_too_high` when one contract does not fit. The frontend mirror is `checkTradeRisk` in `frontend/lib/risk.ts`. The auto-trader fire goes through the same function (`AutoTrader._check_exposure`).
- **The premium cap assumes LONG premium** (max loss = premium paid). Credit and debit spreads would need `width - credit` as max loss; that is safe today only because spreads are not routable.
- **Stocks are unchanged**: they carry a stop and are judged against their own caps (`max_single_stock_position_pct`, `max_total_stock_exposure_pct`).
- The stop-based loss check (`max_loss_per_trade_exceeded`, loss at the exit-plan final stop) stays a separate, per-position-overridable check.
