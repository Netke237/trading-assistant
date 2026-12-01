# STOCKS-HORIZON-T3 — scorer research protocol (ticket 07, pre-registration)

Phase: `STOCKS-HORIZON-T3` (board item #117). Status: **APPROVED by Kenneth 2026-12-01** (decision `STOCKS-HORIZON-T3-PROTOCOL-2026-12-01`; recommended option taken for D1-D10). Plan audit: 2 rounds, clean. The holdout stays sealed until Kenneth approves the freeze.
Written 2026-12-01 by an agent. **Nothing in this document has been run.** No tuned value, held-out result or scorer output was read to write it.

## 0. What this phase delivers and what it does not

- Delivers: this protocol. It fixes the question, data, splits, outcome, statistics, decision rules and the list of open choices (section 9) **before** any result is seen.
- Does not deliver: any measurement (ticket 08), any ranking-versus-filter decision (ticket 09), any change to live weights, thresholds or `scoring_rules.yaml`. Those stay behind Kenneth's approval of this protocol.
- Live weights stay unchanged under every outcome of this protocol. A live change needs ticket 09, its own audited plan, and a re-tune of every adopted cell (section 8).

## 1. Settled inputs (not reopened here)

- C4 Q1 (`C4-ROUND1-2026-10-05`, `PROJECT_STATE.json`): the 0-100 score is shown as a filter, not a ranking; re-weighting the five rules is a later research target "with a held-out period". Decision `STOCKS-PARAMS-PER-HORIZON-2026-10-05` puts Q1 on hold until the scorer is re-tuned and re-measured. T3 is that re-tune and re-measure.
- P0 policy (ADR `docs/adr/0001-stocks-parameters-per-horizon.md`): bearish cells blocked from PASS, the Unvalidated rule, tuning universe S&P 500 plus NDX 100. This protocol does not touch any of it.
- Evidence already seen (so no result below is "blind" for the periods named): the Phase C H2 `score_calibration` run covered 535 symbols over 2020-10-06..2026-10-02 in **options** scoring mode and found PASS no better than REJECT in four cells (PASS vs REJECT mean R: Swing Bull +0.093 / +0.131, Swing Bear -0.087 / -0.060, Position Bull +0.098 / +0.140, Position Bear -0.108 / -0.045). J1 (#115) traded a 12-month held-out year (about 2025-11-13..2026-11-13, derived from `held_out_months: 12` and the 2026-11-13 export end; exact dates are in the J1 summary header, not yet on `main`) once per strategy cell.

## 2. Question and hypotheses

Primary question: **does the stock scorer's output discriminate forward outcomes, separately for each direction and scorer horizon?**

Unit of analysis: one (symbol, signal bar) pair. "Scorer" means `score_stock` in `scoring_mode="stock"` (`backend/app/scoring/stock_scorer.py`), the mode the live stock scan uses.

- H0 (per cell): the rank correlation between the raw score and the forward outcome is zero.
- H1 (per cell): it is positive.
- A cell is one (scorer horizon in {Swing, Position}) x (direction in {Bullish, Bearish}) = **4 cells**.

Secondary question (Stage B): can a different weighting of the four stock-mode rules (trend, pullback, trigger, vol; event has weight zero in stock mode) discriminate better than the live weights on untouched data?

## 3. What is measured (the "replayable scorer")

Only the price-derived part of the scorer can be replayed without look-ahead. The project's own list (`horizon_tuning/__init__.py` `NOT_APPLIED`) of what cannot be replayed: regime gate and filter, fundamentals, IV, earnings dates, the per-symbol confidence replay, `min_stock_score`, the per-symbol backtest gate. In stock mode the event rule has weight zero (`stock_scorer.py` lines 1225-1230), so the raw score depends on bars only.

- **Score under test:** the raw weighted score `round(sum(rule.score x weight))` on the four active rules, renormalised weights as in stock mode (Swing: trend .353, pullback .235, trigger .294, vol .118; Position: trend .375, pullback .25, trigger .25, vol .125).
- **Status under test:** the band status from the raw score only (PASS >= 55, CAUTION >= 35, else REJECT, `scoring_rules.yaml` `stock_score_thresholds`). The demote-only caps (pullback rule, confidence, regime, fundamentals) are **not replayed** and are therefore outside every claim this protocol can support. Any report states this limit.
- **Direction conviction floors** (`bullish_min_trend` / `bearish_min_trend`: Swing 30/30, Position 40/40) are applied as a replayable pre-filter exactly as the live scan applies them. The result is the **ALL view**: floor-passing signals **including** raw-band REJECT ones. It is deliberately not what `horizon_tuning/gates.py` replays: that gate also drops `card.status == "REJECT"` and applies the price bounds, as the live scan does (`routers/stock_scan.py` returns early on REJECT). Price bounds are universe-level and are not replayed here.
- **USER-VISIBLE view:** the subset of the ALL view whose raw score is at least 35 (PASS or CAUTION band), i.e. the candidates a user could have seen before the non-replayable caps. For a re-weighted variant the subset is defined by **that variant's own** raw score at the same 55/35 thresholds. De-overlap (section 5) is score-independent, so every variant starts from the same ALL sample.
- **Replay window:** see open choice D3. The recommended definition is the live scan's trailing 120 bars, so the number measured is the number a user sees. `history_years` capping used by `signal_confidence` is not used.

## 4. Data, universe and splits

- **Bars:** the frozen, hashed read-only export from `backend/scripts/export_tuning_bars.py` (as J1 used: manifest with per-file sha256), built from Postgres `ohlcv_daily` (raw OHLC times `adj_factor`, raw volume). All runs happen on the mini PC from the frozen export, never from the live database (`T1-MINI-PC-2026-10-09`).
- **Universe:** S&P 500 plus NDX 100 as in tuning (`horizon_tuning/basket.py`), minus names removed by `universe_exclusions.filter_symbols(purpose="evidence")` in `backend/config/universe_exclusions.yaml`, which removes **both** the `scan` scope (ended feeds and mixed-basis series such as BCB, ANSS, SGEN) and the `evidence` scope, exactly as `basket.trade_universe` does. The excluded list is written into every output. Today's constituents only; **no delisted names**. Every report carries the survivorship label already used by tuning reports.
- **Consequence of survivorship for metric choice:** absolute mean R is biased upward, most strongly in the oldest data. The decision-bearing metrics are therefore **within-month cross-sectional** and rank-based (section 6), which removes the market-level drift common to all symbols in a month; they are not absolute mean R. This mitigates but does not remove survivorship (survivors may still rank differently from the full set). Absolute means are reported for comparability with H2 only and are never used in a decision rule.
- **Warm-up:** first 260 bars per symbol are not scored (`walk_forward.WARMUP_BARS`).
- **Time splits** (signal dates; recommended, see D1). Segments are separated by a **60 calendar-day embargo**, and a signal belongs to a segment only if its whole outcome window ends inside the segment:

| Segment | Signal dates | Use |
|---|---|---|
| HOLDOUT (sealed) | first scorable date .. 2016-12-31 | One single evaluation after every choice is frozen |
| TRAIN | 2017-03-01 .. 2020-12-31 (46 months) | Stage B sign filter; Stage A descriptive statistics |
| VALIDATION | 2021-03-01 .. 2024-12-31 (46 months) | Stage B weight selection; Stage A descriptive statistics |
| RECENT (descriptive) | 2025-03-01 .. data end | Reported, never decision-bearing: H2 and J1 already looked at it |

  The holdout is the one period **no earlier scorer measurement has examined** (H2 started 2020-10-06). It precedes the training period in time. That is valid for discrimination testing of a fixed or frozen score and is a stated limitation (the 2010-2016 market is different from today's).
- **Sealing rule:** ticket 08 builds the holdout signal file but does not open it until Kenneth approves the freeze (section 7, step 4). The code that reads it is the same code, committed and hashed, that ran on TRAIN and VALIDATION.

## 5. Outcome definition

Two outcomes per signal; the first is primary.

1. **Barrier R (primary, comparable with H2):** `signal_confidence.evaluate_fire` with the scorer's own `confidence_backtest` parameters, entry at the close of bar i:
   - Swing: 10 bars, target 3.0 ATR, stop 1.5 ATR. Position: 40 bars, target 2.5 ATR, stop 1.5 ATR. ATR period 14.
   - R is +target/stop for a win, -1 for a loss, and the close-to-close move over the stop distance for a flat (the `score_calibration` conversion). If target and stop are both hit on one bar it is a loss.
2. **Forward return in ATR (secondary, barrier-free):** (close at bar i+n minus close at bar i) / ATR(14) at bar i, same n.

Both are reported **gross** and **net**. Net subtracts `2 x 0.002 x entry price / stop distance` (the live gate's 0.2% per leg, `strategy_params.yaml`; decision `T1-LIVE-COST-UNCHANGED-2026-10-08`).

Bearish signals use the mirror-image barriers. Only Swing and Position have scorer-side outcome windows. Quarterly, SemiAnnual and Annual map to the Position scorer but have no window of their own: out of scope (D4).

**De-overlap:** per symbol, greedy: after a signal at bar i the next allowed signal is bar i + n_days, flat outcomes included (`signal_confidence.py` lines 275-290). Applied identically to every score variant so all variants share one sample.

## 6. Statistics

Per cell and per segment:

All primary statistics are **within calendar month**, because bullish scores and bullish R both rise in up-markets and a pooled correlation would reward market timing, while a user compares candidates within one scan day. A month is **qualifying** for a cell and view only if it holds at least 30 de-overlapped signals there (at least 5 PASS and 5 REJECT for the band spread). Non-qualifying months are excluded and counted in the output.

- **IC (primary):** for each qualifying month, the Spearman rank correlation between the raw score and the barrier R across that month's signals; the cell's IC is the **equal-weight mean over qualifying months**. Primary view: **USER-VISIBLE**. The ALL-view IC and the pooled (all months together) IC are reported as secondary figures and never enter a decision rule.
- **Quintile table (USER-VISIBLE):** within each qualifying month, signals are split into score quintiles (ties by average rank); mean R per quintile is averaged over months; spread Q5 minus Q1; count of non-decreasing steps among the 4 adjacent quintile pairs.
- **Band spread (ALL view):** per qualifying month, mean R of PASS (raw score >= 55) minus mean R of REJECT (raw score < 35), averaged over months. It needs REJECT rows, so it uses the ALL view.
- **Inference:** cluster bootstrap over calendar months, 2000 resamples, seed 7, 95% two-sided. Months are the clusters (same-day market moves hit every symbol at once; clustering by symbol only, as `report.cluster_bootstrap_ci` does, would understate uncertainty). Symbol-cluster intervals are reported beside it (D5). Per-trade bootstrap is not used for any decision.
- **Multiple comparisons:** two pre-declared Holm families per stage: **Family 1** = the 4 cell IC tests of the live weights (USER-VISIBLE); **Family 2** = the 2 per-horizon paired comparisons of the selected candidate against the live weights (section 7). Stage B candidate selection is deflated by reporting the number of candidates tried and by the single-look holdout.
- **Minimum sample (every segment, every cell, same rule):** fewer than **300 de-overlapped decisive (win or loss) signals** or fewer than **36 qualifying months** in the view used makes that cell-segment INCONCLUSIVE. No segment is extended or redefined to rescue a sample. TRAIN and VALIDATION (46 months each) can meet the rule; an INCONCLUSIVE cell-segment is handled by the selection rule in section 7.

## 7. Stages and decision rules

**Stage A — measure the live scorer (fixed weights, nothing fitted).**
1. Build the signal sets for TRAIN, VALIDATION, RECENT and (sealed) HOLDOUT from the frozen export with the live weights.
2. Report IC, quintiles, band spread and CIs for TRAIN, VALIDATION and RECENT. Descriptive; no decision uses them except to sanity-check the pipeline.

**Stage B — candidate re-weighting (only the four rule weights).**
3. Candidates: every weight vector with entries in multiples of 0.10 that sums to 1.0 over (trend, pullback, trigger, vol), per horizon: 286 candidates. Rule parameters, status thresholds and floors are **not** tuned (D6).
4. **Selection unit and objective.** Live weights exist **per horizon only** (`scoring_rules.yaml` `horizons.swing.weights`, `horizons.position.weights`: no direction key), so one weight vector is selected **per horizon** and applies to both directions. For a candidate `w` and horizon `h`: `IC_dir(w, segment)` is the USER-VISIBLE month-mean IC of cell (h, dir) when scored with `w` (the user-visible subset is `w`'s own raw score >= 35). Objective: `J(w) = mean(IC_Bullish(w, VALIDATION), IC_Bearish(w, VALIDATION))`. A candidate is eligible only if `IC_dir(w, TRAIN) > 0` for **both** directions. Selected: eligible candidate with the largest `J`; ties go to the vector with the smallest sum of absolute differences from the live weights. If no candidate is eligible, or either direction's VALIDATION cell-segment is INCONCLUSIVE for that horizon, **no candidate is selected** and the horizon is reported as "no change" (live weights stay the only variant evaluated for it). Bearish enters the selection objective because it is part of the live scorer's behaviour; it still never changes the P0B block. The number of candidates tried (286 per horizon) is written into the output. **Freeze:** commit the selected vectors, the code hash and the data hashes; Kenneth approves unsealing the holdout.

**Holdout look (once).**
5. Evaluate in one run: the live weights, the selected candidate, equal weights (0.25 each) and the trend-rule alone, on the sealed HOLDOUT. No code or parameter change is allowed after the unseal; a bug found afterwards is reported and the run is **not** repeated on the same holdout.

**Result classes, pre-registered.** The class is assigned to the **live weights** (the Stage A question: does today's scorer discriminate), per cell, on the HOLDOUT USER-VISIBLE month-mean IC, Holm-adjusted within Family 1. A selected candidate gets the same classification reported separately, but only the live-weights class feeds the "ranking supported" / "filter supported" inputs below, unless ticket 09 is asked to consider the candidate (next bullet).

| Class | Rule |
|---|---|
| DISCRIMINATES | holdout IC CI lower bound > 0 |
| NO EVIDENCE | CI contains 0 |
| INVERTED | CI upper bound < 0 |
| INCONCLUSIVE | minimum sample in section 6 not met |

- **Re-weighting is "worth taking to ticket 09"** for a horizon only if a candidate was selected for it and, on the HOLDOUT: (a) the paired difference `J(selected) - J(live)` (same objective as selection, month-cluster bootstrap) has CI lower bound > 0 after Holm over **Family 2** (the 2 horizons), and (b) for neither direction does the paired IC difference have a CI upper bound < 0 (no significant harm). Otherwise "no change". Equal-weights and trend-alone are baselines reported for context; failing to beat them is reported but is not by itself a veto.
- **Inputs for ticket 09** (the ranking-versus-filter choice itself is Kenneth's), evaluated for the live weights, and for a selected candidate only where it is "worth taking": ranking is **supported** for a cell only if it DISCRIMINATES on the USER-VISIBLE view and at least 3 of 4 adjacent quintile steps are non-decreasing; a filter is **supported** only if the ALL-view PASS minus REJECT band spread has CI lower bound > 0. Either, both or neither may hold. All outcomes are reportable and none changes a live setting by itself.
- **Bearish cells** are measured and reported, and counted in the Holm family, but no result changes the P0B block on bearish PASS.

## 8. Reproducibility and coupling to T2

- Every output records: sha256 of the export manifest and each bars file used, git sha and file sha256 of `stock_scorer.py`, `scoring_rules.yaml`, `signal_confidence.py` and the protocol code, Python 3.11 and library versions, seed 7, segment boundaries, cell and candidate counts, and the exact command line.
- `scoring_rules.yaml` is hashed at protocol approval. A change to it or to the scorer between approval and the holdout look voids the run.
- **T2 coupling:** T2 verdicts store the sha256 of `stock_scorer.py`, `scoring_rules.yaml` and the signal sources and go stale when they change (T2 plan, `gate_sources`). Any live re-weighting therefore stales every adopted cell. That is why this protocol never changes live weights and why ticket 09 must plan the re-tune of adopted cells before any weight change ships.
- Negative and inconclusive results are published in full with the same prominence as positive ones.

## 9. Open choices for Kenneth (recommendation first)

- **D1 Holdout choice.** (a, recommended) the sealed, never-examined 2010..2016 period above. (b) a forward holdout 2024-2026: not blind (H2 and J1 saw it) and gives a result that cannot be trusted as untouched.
- **D2 Scoring mode.** (a, recommended) `stock`, what the live scan runs. (b) `options`, what H2 measured, for exact comparability but it is not the live number.
- **D3 Replay window.** (a, recommended) trailing 120 bars as the live scan. (b) the whole prefix up to `history_years`, as the confidence replay and H2 do.
- **D4 Horizons.** (a, recommended) Swing and Position only. (b) also Quarterly, SemiAnnual, Annual: needs new outcome windows decided first.
- **D5 Clustering and normalisation.** (a, recommended) within-month cross-sectional IC with calendar-month clusters, symbol-cluster shown. (b) pooled IC with symbol clusters as the repo's `report.py` does: it would partly measure market timing.
- **D10 Selection unit.** (a, recommended) one weight vector per horizon applied to both directions, objective = mean of the Bullish and Bearish validation IC (matches the live config, which has no direction key). (b) separate vectors per direction: needs a new config shape, so it is a larger change for ticket 09.
- **D6 Re-weight scope.** (a, recommended) four weights only, step 0.10. (b) also rule parameters: far larger search, weaker deflation.
- **D7 Costs.** (a, recommended) gross for comparability plus net at 0.2% per leg. (b) net only.
- **D8 Where it runs.** (a, recommended) mini PC from the frozen export. This also means Kenneth or his machine runs ticket 08.
- **D9 Timing against J1 (#115).** The protocol does not read tuned cells, so it can be approved now. Ticket 09 needs the J1 report and T2-4 adoption first.

## 10. Known limits (stated up front)

- Survivorship: today's constituents only; the oldest data, which is the holdout, is the most affected. Rank-based metrics mitigate but do not remove it.
- The holdout is older than the training data and from a different market regime.
- Caps that depend on regime, fundamentals, confidence and events are not replayable; this protocol says nothing about the final live status, only about the price-derived score.
- `adj_factor` is the provider's adjustment as of the fetch date; rows from earlier fetches can carry stale factors (`historical_store.py` stale reasons). Ratio indicators are less affected than absolute-price gates, but the risk is unquantified. Names removed by `filter_symbols(purpose="evidence")` (both scopes) are excluded.
- Exact J1 `data_end` and held-out dates, and the exact post-embargo segment dates for the data actually exported, are filled in by ticket 08 from the export manifest before the freeze; the segment rules above, not the dates, are what is pre-registered.
