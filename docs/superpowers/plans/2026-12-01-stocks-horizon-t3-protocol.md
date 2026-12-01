# STOCKS-HORIZON-T3 — scorer research protocol (ticket 07, pre-registration)

Phase: `STOCKS-HORIZON-T3` (board item #117). Status: DRAFT, awaiting independent plan audit, then Kenneth's approval.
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
- **Direction conviction floors** (`bullish_min_trend` / `bearish_min_trend`: Swing 30/30, Position 40/40) are applied as a replayable pre-filter exactly as the live scan applies them, so the sample is the set of candidates a user could have seen. This is the same gate `horizon_tuning/gates.py` replays.
- **Replay window:** see open choice D3. The recommended definition is the live scan's trailing 120 bars, so the number measured is the number a user sees. `history_years` capping used by `signal_confidence` is not used.

## 4. Data, universe and splits

- **Bars:** the frozen, hashed read-only export from `backend/scripts/export_tuning_bars.py` (as J1 used: manifest with per-file sha256), built from Postgres `ohlcv_daily` (raw OHLC times `adj_factor`, raw volume). All runs happen on the mini PC from the frozen export, never from the live database (`T1-MINI-PC-2026-10-09`).
- **Universe:** S&P 500 plus NDX 100 as in tuning (`horizon_tuning/basket.py`), minus names with scope `evidence` in `backend/config/universe_exclusions.yaml`. Today's constituents only; **no delisted names**. Every report carries the survivorship label already used by tuning reports.
- **Consequence of survivorship for metric choice:** absolute mean R is biased upward, most strongly in the oldest data. The decision-bearing metrics are therefore **rank-based and relative** (section 6), not absolute mean R. Absolute means are reported for comparability with H2 only and are never used in a decision rule.
- **Warm-up:** first 260 bars per symbol are not scored (`walk_forward.WARMUP_BARS`).
- **Time splits** (signal dates; recommended, see D1). Segments are separated by a **60 calendar-day embargo**, and a signal belongs to a segment only if its whole outcome window ends inside the segment:

| Segment | Signal dates | Use |
|---|---|---|
| HOLDOUT (sealed) | first scorable date .. 2016-12-31 | One single evaluation after every choice is frozen |
| TRAIN | 2017-03-01 .. 2021-12-31 | Stage B weight search |
| VALIDATION | 2022-03-01 .. 2024-12-31 | Stage B weight selection; Stage A descriptive statistics |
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

- **IC (primary):** Spearman rank correlation between the raw score and the barrier R, computed on the de-overlapped sample.
- **Quintile table:** mean R and count per score quintile; spread Q5 minus Q1; count of non-decreasing steps among the 4 adjacent quintile pairs.
- **Band spread:** mean R of PASS minus mean R of REJECT (raw-score bands).
- **Inference:** cluster bootstrap, 2000 resamples, seed 7, 95% two-sided. **Primary cluster = calendar month of the signal date** (same-day market moves hit every symbol at once; clustering by symbol only, as `report.cluster_bootstrap_ci` does, would understate uncertainty). Symbol-cluster intervals are reported beside it (D5). Per-trade bootstrap is not used for any decision.
- **Multiple comparisons:** Holm adjustment across the 4 primary IC tests per stage. Stage B candidate selection is deflated by reporting the number of candidates tried (section 7) and by the single-look holdout.
- **Minimum sample:** a cell-segment with fewer than **300 de-overlapped decisive (win or loss) signals** or fewer than **36 non-empty calendar months** is labelled INCONCLUSIVE. The holdout is never extended or redefined to rescue a sample.

## 7. Stages and decision rules

**Stage A — measure the live scorer (fixed weights, nothing fitted).**
1. Build the signal sets for TRAIN, VALIDATION, RECENT and (sealed) HOLDOUT from the frozen export with the live weights.
2. Report IC, quintiles, band spread and CIs for TRAIN, VALIDATION and RECENT. Descriptive; no decision uses them except to sanity-check the pipeline.

**Stage B — candidate re-weighting (only the four rule weights).**
3. Candidates: every weight vector with entries in multiples of 0.10 that sums to 1.0 over (trend, pullback, trigger, vol), per horizon: 286 candidates. Rule parameters, status thresholds and floors are **not** tuned (D6).
4. Selection: the candidate with the highest **VALIDATION IC** among those whose TRAIN IC is positive; ties broken by the weights closest to the live weights. Fit on TRAIN is used only to exclude candidates with the wrong sign; selection is on VALIDATION. The result is written down with the number of candidates tried (286 per horizon). **Freeze:** commit the selected vectors, the code hash and the data hashes; Kenneth approves unsealing the holdout.

**Holdout look (once).**
5. Evaluate in one run: the live weights, the selected candidate, equal weights (0.25 each) and the trend-rule alone, on the sealed HOLDOUT. No code or parameter change is allowed after the unseal; a bug found afterwards is reported and the run is **not** repeated on the same holdout.

**Result classes, pre-registered (per cell, Holm-adjusted):**

| Class | Rule |
|---|---|
| DISCRIMINATES | holdout IC CI lower bound > 0 |
| NO EVIDENCE | CI contains 0 |
| INVERTED | CI upper bound < 0 |
| INCONCLUSIVE | minimum sample in section 6 not met |

- **Re-weighting is "worth taking to ticket 09"** for a cell only if the selected candidate beats the live weights on the holdout: paired difference in IC, month-cluster bootstrap, CI lower bound > 0 after Holm. Otherwise "no change". Equal-weights and trend-alone are baselines reported for context; failing to beat them is reported but is not by itself a veto.
- **Inputs for ticket 09** (the ranking-versus-filter choice itself is Kenneth's): ranking is **supported** for a cell only if it DISCRIMINATES and at least 3 of 4 adjacent quintile steps are non-decreasing; a filter is **supported** only if the PASS minus REJECT band spread has CI lower bound > 0. Either, both or neither may hold. All four outcomes are reportable and none changes a live setting by itself.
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
- **D5 Clustering.** (a, recommended) calendar-month primary, symbol-cluster shown. (b) symbol-cluster primary as the repo's `report.py` does.
- **D6 Re-weight scope.** (a, recommended) four weights only, step 0.10. (b) also rule parameters: far larger search, weaker deflation.
- **D7 Costs.** (a, recommended) gross for comparability plus net at 0.2% per leg. (b) net only.
- **D8 Where it runs.** (a, recommended) mini PC from the frozen export. This also means Kenneth or his machine runs ticket 08.
- **D9 Timing against J1 (#115).** The protocol does not read tuned cells, so it can be approved now. Ticket 09 needs the J1 report and T2-4 adoption first.

## 10. Known limits (stated up front)

- Survivorship: today's constituents only; the oldest data, which is the holdout, is the most affected. Rank-based metrics mitigate but do not remove it.
- The holdout is older than the training data and from a different market regime.
- Caps that depend on regime, fundamentals, confidence and events are not replayable; this protocol says nothing about the final live status, only about the price-derived score.
- `adj_factor` is the provider's adjustment as of the fetch date; rows from earlier fetches can carry stale factors (`historical_store.py` stale reasons). Ratio indicators are less affected than absolute-price gates, but the risk is unquantified. Names flagged in `universe_exclusions.yaml` scope `evidence` are excluded.
- Exact J1 `data_end` and held-out dates, and the exact post-embargo segment dates for the data actually exported, are filled in by ticket 08 from the export manifest before the freeze; the segment rules above, not the dates, are what is pre-registered.
