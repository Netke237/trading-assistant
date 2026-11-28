# OPTIONS-PROFILES-MEASURE — implementation plan (issue #712)

Phase id `OPTIONS-PROFILES-MEASURE`. Finishes the unmeasured part of #187. **Output is evidence and recommendations only: no profile, `scoring_rules.yaml` or `contract_rules.yaml` value changes.**

## 0. Facts established before planning (read from the repo, not assumed)

1. **The three tiers do not differ on the underlying.** In `docs/search-profiles/search-profiles-export.json` the Loose / Baseline / Restrictive profiles of one horizon+direction differ ONLY in `scanOverrides`: option-liquidity keys (`max_bid_ask_spread_pct`, `min_volume`, `min_open_interest`, `preferred_*`) and, for SemiAnnual, `event_reject_days` / `event_caution_days` (same 7/30 in all three SemiAnnual tiers). `holdMin/holdMax`, `confidenceGate`, `atrMult`, `fundamentalsGate`, `shortlistMaxCandidates`, `spreads` are identical across tiers. Underlying gates are the horizon's, not the tier's: `min_stock_score` 45 (`contract_rules.yaml`), `direction_conviction` trend floors (Swing 30/30, Position 40/40, Intraday null/null). Therefore the issue's question "does Restrictive beat Baseline beat Loose" cannot be answered on underlying bars (the three tiers see the same underlying candidates); it is a **liquidity** question that needs historical option chains (not stored). The study states this as a measured configuration fact (a programmatic check over the JSON) and reports the per-tier table with the underlying-side columns identical by construction, plus an explicit "tier effect measurable from bars: none" column. It will not fake a tier ranking.
2. Bearish profiles are mirrors of bullish ones (same values); their direction-specific behaviour is measured with the repo's direction-aware scorer on real bars, bearish separately.
3. DTE rule (`app/scoring/dte_window.py::dte_window`, multiplier `dte_holding_multiplier` 2.0): Intraday hold 0-2 -> DTE 23-58; Swing 5-15 -> 36-71; SemiAnnual 90-105 -> 126-210. Holds are calendar days.
4. Stored data: local Postgres `ohlcv_daily`, 540 symbols, 2009-12 -> present, raw OHLC + `adj_factor` (scale all four). SELECT only, session set read-only. SPY present. VIX / VIX9D / VIX3M free CSVs from CBOE (issue-authorised) are the only download; stored under `docs/superpowers/measurements/options-profiles/data/` with sha256 manifest so reruns are offline and deterministic.
5. Not measurable from bars (labelled judgement-only, never invented): option liquidity tiers (spread/volume/OI), real bid/ask, IV crush, earnings dates (SemiAnnual event windows; no earnings history stored), fundamentals gate (no point-in-time fundamentals), `spreads` block (credit spreads, out of scope), shortlist cap, per-contract IV rank.

## 1. Deliverables (new files only)

| File | Purpose |
|---|---|
| `backend/scripts/options_profiles_offline_study.py` | CLI + pure functions. SELECT-only DB reader (or `--bars-json` fixture), VIX CSV loader, study engine, report writer. |
| `backend/tests/test_options_profiles_offline_study.py` | Unit + synthetic-fixture tests (no DB, no network). |
| `docs/superpowers/measurements/options-profiles/` | `README.md` (method, limits, verdict table, Position/Quarterly/Annual note), `data/` (VIX CSVs + manifest), `results.json` (deterministic machine output), `per-tier-table.md`, `verdicts.md`, `sweeps.md`. |
| `docs/superpowers/plans/2026-11-28-options-profiles-measure-plan.md`, `docs/superpowers/audits/OPTIONS-PROFILES-MEASURE/*` | plan + audit records |
| `PROJECT_STATE.json` | this phase's entry only |

No other file is edited. Imports of repo code are read-only: `app.models.black_scholes.bs_price/bs_delta`, `app.scoring.stock_scorer.score_stock`, `app.scoring.dte_window.dte_window`, `app.services.config_loader.load_direction_conviction_min_trend`, `app.scoring.stop_cost` constants. `horizon_tuning/**`, `horizon_profiles.py`, `strategy_params.yaml`, `strategy_watches.yaml`, stock YAML blocks and `horizonPresets.ts` are never opened for writing; the script reads none of the stock-tuning outputs.

## 2. Study design

### 2.1 Entries (underlying side)
For each of Intraday / Swing / Position(= SemiAnnual's scoring horizon) x Bullish / Bearish: walk each symbol's adjusted daily bars with a deterministic stride (default 21 trading days; must be >= the horizon's hold in trading days so one symbol's entries never overlap; Intraday stride 5, SemiAnnual stride 63 — each documented and tested). At each entry date `t` call the repo's `score_stock(symbol, direction, horizon, bars[:t], scoring_mode="options")` with no earnings date and no IV (the event and vol sub-scores are therefore neutral — stated limit; the scorer path is the one the real scan uses). Record score, trend sub-score, per-rule statuses.
Symbol set: deterministic subset (sorted by `sha256(symbol)`, default 150, flag to use all), requiring >= 1000 bars.
Gate funnel at each entry: (a) universe/bars ok, (b) score >= 45, (c) trend >= conviction floor (None = exempt), -> candidate. Report counts per gate and **ablation**: drop each gate alone and report candidate count and outcome stats.

### 2.2 Underlying outcome (ATR units)
ATR14 at entry (Wilder, from adjusted bars). Over the hold window (`hold_max` calendar days -> trading bars via calendar-date lookup, no look-ahead): signed forward return `(P_exit - P_entry) / ATR` (sign flipped for Bearish), max favourable / adverse excursion using daily high/low, and first-touch of +target ATR vs -stop ATR using the profile `atrMult` for the scoring horizon (Swing 3/1.5, Position 2.5/1.5, Intraday 2/1.5; both touched the same bar -> stop first, conservative). Report n, mean, median, hit-rate, p10, month-cluster standard error.
Baselines: the same stats over ALL (unfiltered) entries, so every table shows gate lift over the unconditional drift (a long-bias market makes bullish look good by itself; bearish reported against its own baseline).

### 2.3 Option proxy (Black-Scholes repricing)
Long call (Bullish) / long put (Bearish), strike chosen for a target |delta| by solving BS delta, at entry:
- spot = adjusted close; r = 0.05 (the repo's `RISK_FREE_RATE`); no dividends (limit).
- `T0 = DTE/365`, DTE per the repo rule `dte_window(holdMin, holdMax, mult)[0]` for the default, swept over multiplier {1.5, 2, 3}.
- IV model ("VIX-scaled"): `IV = clip(rv_stock_20d x k_t, 0.10, 2.0)`, `k_t = clip(VIX_t / rv_SPY_20d_annualised_t, 0.8, 2.0)` (the market's implied/realised ratio at that date applied to the stock's own realised vol); sensitivity row with fixed `k` in {1.0, 1.2, 1.4}. rv uses log returns, sqrt(252). Exit IV = entry IV x `VIX_exit / VIX_entry` (clipped) — vol-level drift with the market, no stock-specific crush.
- Exit: the earlier of (hold_max reached, first-touch of target / stop in underlying ATR terms per 2.2, using the touching bar's close as exit spot (stop/target assumed filled at level: exit spot = level)); reprice with remaining T. Return = exit premium / entry premium - 1; premium <= $0.05 skipped (counted).
- Stop-premium fraction (the 0.8 / 0.7 / 0.6 gate): per entry, `loss_at_stop / premium` computed with the repo's BS-at-stop convention (reprice at the stop level, same T minus 0, IV unchanged); report distribution and the share passing each horizon threshold; relate to realised proxy P&L (do contracts with fraction below threshold actually do better).
- Sweeps (one parameter at a time, rest at current value): target |delta| {0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80}; DTE multiplier {1.5, 2, 3}; trend floor {0, 20, 30, 40, 50, 60}; score floor {35, 45, 55, 65}; ATR stop {1.0, 1.5, 2.0} x target {2, 3, 4}.
- **Held-out**: selection data = entries dated <= 2024-12-31; held-out = calendar year 2025 (full year of outcomes inside the data). Every recommendation row needs (i) the alternative beating the current value on the selection data by more than 1 cluster-SE, (ii) the same sign in the held-out year, (iii) plateau: both neighbours in the sweep within 1 SE of it (a single-peak winner is reported as "peak, no recommendation"). Otherwise the verdict is "no evidence to change".

### 2.4 Free vol context
VIX, VIX9D, VIX3M closes. Per entry: VIX level and its trailing-252d percentile, VIX9D/VIX and VIX/VIX3M. Report option-proxy return by VIX-percentile bucket (terciles from the selection period) and by term-structure state, per horizon+direction, to judge: Intraday IV gate (`null`), Swing 34/55 and Position 44/65 abs-IV thresholds (mapped through the modelled stock IV: share of entries passing, proxy P&L pass vs caution vs reject buckets), `max_iv_abs` 70. Stated circularity: the modelled stock IV derives from realised vol, so "high IV is expensive" is only captured through BS premium cost, not through a real variance risk premium; a fixed-k sensitivity row shows how the answer moves with the premium level assumed.

### 2.5 Verdict table
A static registry in the script lists every value of the 18 profiles and the config values they depend on (hold bounds, DTE multiplier, min DTE/max DTE bands, delta bands (hard 0.20-0.85, preferred 0.30-0.70), min_stock_score, direction floors, atrMult target/stop, stop-premium fractions, IV thresholds + `max_iv_abs`, SemiAnnual event 7/30, liquidity overrides per tier, shortlist cap, fundamentals gate, spreads block, confidence gate). Each is tagged by the script: `measured` (a sweep exists, n >= 300 selection and >= 60 held-out, plateau check evaluated), `thin` (sweep exists but a n/held-out/plateau/SE requirement fails — reason printed), or `judgement-only` (no bar-derived measurement possible — reason printed, fixed by registry, e.g. liquidity tiers, event windows, fundamentals, spreads block). Each row cites its evidence file+section and a recommendation (`keep` / `candidate change, held-out confirmed` / `no evidence`). The script never emits `measured` for a registry item flagged unmeasurable.

### 2.6 Limits (written into README and into results.json)
No real bid/ask or spread (ideal mid fills both sides); no IV crush / earnings; no skew (flat-smile BS); no dividends; IV model derived from realised vol and SPY/VIX ratio (not real option IV); daily bars only (stop/target touched on the bar assumed at the level; intrabar order unknown, stop-first rule); hold calendar days mapped to trading bars; survivorship (current ~540-symbol universe, the stored one — names that dropped out are absent) biases bullish results up; the score is computed without earnings/IV inputs; option expiry listing granularity ignored (continuous DTE and strike); results are one regime sample (2010-2026 bull-dominant). Live IV-rank evidence stays with #189.

## 3. Tickets (sequential; same file, so no parallel implementers)

| # | Ticket | Done when |
|---|---|---|
| T1 | Core: read-only DB/fixture loader, VIX loader (+ data files + manifest), entry walker with `score_stock`, ATR outcomes, gate funnel + ablation + per-tier table incl. the tier-identity check, held-out split, determinism. | tests green; synthetic-fixture run produces per-tier table for 18 profiles; no DB write path exists (test asserts `read_only` session and no DML keywords). |
| T2 | Option proxy: strike-by-delta, DTE rule, IV model, exit logic, stop-premium fraction, sweeps with held-out/plateau/SE, VIX bucketing. | BS unit tests (put-call parity, known price, delta-solve round trip), unit-correctness tests (ATR units, calendar->bars, bearish sign), no-look-ahead test. |
| T3 | Verdict registry + report writers (`results.json`, markdown tables, README with limits and the Position/Quarterly/Annual recommendation note), CLI, PROJECT_STATE entry. | verdict rules tested incl. "unmeasurable never measured"; byte-identical rerun test. |
| T4 | Real run on the local Postgres (SELECT-only, read-only transaction, stride/subset defaults), commit evidence under `measurements/options-profiles/`, fill verdicts from real numbers, open the Kenneth follow-up item for a mini-PC/fuller run. | evidence committed; every acceptance bullet mapped to a file. |

## 4. Safety checks (acceptance of "no collision")
- Final `git diff --name-only origin/main..HEAD` must be a subset of the deliverables table above (checked by a test-free shell step and recorded in the audit brief).
- Test asserts the script source contains no `INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|TRUNCATE` SQL and opens the connection with `default_transaction_read_only=on`.
- No `claim.py take` of other phases, no mini PC, no config edits.

## 5. Audit and cap
Plan audit: fresh `gate-auditor`, cap 3 rounds. Code audit over `origin/main..HEAD`: fresh auditor per round, cap 3; record in `PROJECT_STATE.json` per `audit_rule`. Progress comments on #712 carry size:L / complexity:4 and completion milestones.
