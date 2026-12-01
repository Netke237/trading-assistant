# STOCKS-HORIZON-T3 ticket 08 — research script build plan

Phase `STOCKS-HORIZON-T3` (board item #117). Builds the research script that implements the **approved** protocol `docs/superpowers/plans/2026-12-01-stocks-horizon-t3-protocol.md` (decision `STOCKS-HORIZON-T3-PROTOCOL-2026-12-01`). The protocol is not re-opened here; where it is silent this plan states the choice (section 4) so the auditor and Kenneth can see it.

**Out of scope:** running the script on real data (Kenneth's mini PC does that), the HOLDOUT freeze (Kenneth's approval), ticket 09 (policy), any change to `stock_scorer.py`, `scoring_rules.yaml` or a live weight, any frontend change.

## 1. Shape

Library in `backend/app/services/scorer_research/` (precedent: `horizon_tuning/`), thin CLI in `backend/scripts/scorer_research.py` (`def main(argv=None) -> int`, the state file's verify probe).

| File | Content |
|---|---|
| `scorer_research/stats.py` | pure numpy/scipy: month grouping, within-month Spearman IC, quintile table, band spread, month-cluster and symbol-cluster bootstrap (2000 resamples, seed 7), Holm, minimum-sample rule |
| `scorer_research/signals.py` | export reader (hash-verified), universe, segments, `score_stock` replay, conviction floors, per-segment de-overlap, outcomes, signal files |
| `scorer_research/stages.py` | views, weight grid (286), Stage A, Stage B selection, holdout evaluation, result classes, ticket-09 inputs |
| `scorer_research/record.py` | hashes, versions, output record, freeze-file check, markdown report |
| `scripts/scorer_research.py` | CLI: `build-signals`, `report`, `freeze-draft`, `holdout` |
| `tests/test_scorer_research_*.py` | synthetic/fixture tests only |
| `docs/superpowers/plans/2026-12-01-stocks-horizon-t3-runbook.md` | mini-PC run-book |

## 2. Data flow

1. `build-signals --bars-dir <frozen export> --out <dir> [--build-holdout] [--workers N]` reads `manifest.json` and every bars file it uses, **verifying each file's sha256 against the manifest** (mismatch = hard stop). Universe = manifest `universes.selected` filtered by `universe_exclusions.filter_symbols(purpose="evidence")` (both scopes), then restricted to symbols with a bars file; the excluded list and the missing list go in the record. Per (symbol, horizon in {Swing, Position}, direction in {Bullish, Bearish}) and per segment it replays `score_stock(bars=bars[i-119:i+1], scoring_mode="stock", benchmark_candles=<aligned like horizon_tuning/gates.py>)` with no regime, fundamentals, dates or overrides, and writes one **signal** per floor-passing, de-overlapped bar.
2. A **signal** row holds: symbol, horizon, direction, bar index, date, month, the four rule scores (trend, pullback, trigger, vol; the event rule has weight 0 in stock mode), the live raw score, outcome kind (win/loss/flat), barrier R gross and net, forward return in ATR gross and net, entry/stop/ATR figures used for costs. The live per-horizon stock-mode weights (`card.explanation["weights"]`) are written once per horizon in the signals manifest (asserted identical on every card).
3. `report --signals-dir <dir> --out <dir>` reads TRAIN, VALIDATION, RECENT only; runs Stage A and Stage B; writes `result.json`, `report.md`, `selection.json` (the selected vector per horizon, or "no change"). It has **no code path** that opens the holdout file.
4. `freeze-draft` writes a draft freeze file for Kenneth to review (`approved_by: null`). The script never writes an approved freeze file.
5. `holdout --signals-dir <dir> --freeze <file> --out <dir>` is the only reader of the holdout signal file; it refuses unless the freeze file is approved (non-empty `approved_by`, ISO `approved_on`) and every pinned value matches the current state: selection.json sha256 and its selected weights, `code_sha256` (hash of the whole `scorer_research` package + CLI), `scoring_rules.yaml`/`stock_scorer.py`/`signal_confidence.py` sha256, export manifest sha256, holdout signal file sha256. Runs once; refuses to overwrite an existing holdout output dir.

Replay safeguards: the replay is the same call `gates.py` makes; a test pins that `rule score x stored weights` reproduces `card.score` bit for bit, and that the benchmark alignment equals `_aligned_benchmark`.

## 2a. Provenance chain (one code identity from signals to holdout)

- `code_sha256` = sha256 over (LF-normalised, sorted by path) the whole `scorer_research` package, the CLI, **and the replay dependencies**: `routers/stock_scan.py`, `services/config_loader.py`, `services/horizon_tuning/gates.py`, `scoring/stock_scorer.py`, `scoring/signal_confidence.py`, `config/scoring_rules.yaml`, `config/universe_exclusions.yaml`, `config/strategy_params.yaml`, `data/universe_exclusions.py`. The file list and each file's own sha256 are written beside the value.
- Every artefact records the `code_sha256` it was produced under plus the export manifest sha256: the signals manifest (and so the holdout signal file, by its sha256 listed there), `result.json`, `selection.json`.
- `report` refuses unless the signals manifest's `code_sha256`, its export manifest sha256 and the current tree agree. `freeze-draft` refuses unless the signals manifest, `selection.json` and the current tree agree on `code_sha256` and export manifest sha256, and pins that single value plus the selection.json and holdout-file sha256.
- `holdout` re-checks all three artefacts and the current tree against the pin, and that the holdout signal file's sha256 equals the one listed in the signals manifest and in the freeze. Any change to code, config or data after the selection run therefore voids the freeze (the signals and `report` must be re-run, and a new freeze approved).

Decision metrics use **gross** barrier R (protocol section 5 primary, section 6 statistics); net R and both forward-return outcomes are reported alongside and never enter a class or a selection.

## 3. Reusing the protocol numbers (nothing re-derived)

- Barriers/horizon from `signal_confidence.load_backtest_cfg` (Swing 10 bars 3.0/1.5 ATR, Position 40 bars 2.5/1.5, ATR 14); outcome via `evaluate_fire`; R conversion identical to `scripts/evidence/score_calibration.forward_r` (win +target/stop, loss -1, flat close move over stop distance), re-implemented in the library (the evidence harness is not importable from `backend`) and pinned by a test against it.
- Net R = gross R - `2 x 0.002 x entry / (atr_mult_stop x ATR)`; net forward return in ATR = gross - `2 x 0.002 x entry / ATR`. Cost from `strategy_params.yaml`-documented 0.2% per leg, written as a named constant with the protocol citation.
- Floors: `config_loader.load_direction_conviction_min_trend(direction, horizon)` with `routers/stock_scan._direction_conviction_drop`. Floor and unmeasured-trend check depend on the trend rule only, so the signal set is the same for every weight vector (protocol section 5 "score-independent").
- Thresholds 55/35 from `stock_score_thresholds`. Score for a vector `w` = `round(((t*w_t + p*w_p) + g*w_g) + v*w_v)` evaluated left to right in float64, the live accumulation order (event term is exactly 0.0).
- Stage B grid = all `(a,b,c,d)` in tenths summing to 10 = 286 per horizon, applied to the already-normalised stock-mode weights.
- Warm-up 260 bars (`walk_forward.WARMUP_BARS`).

## 4. Choices where the protocol is silent (listed so they can be audited)

1. **De-overlap restarts per segment.** After a signal at bar i the next allowed bar is i + n_days, greedy per symbol, **within each segment**, over bars eligible for that segment. Why: the sealed holdout then cannot influence any TRAIN/VALIDATION/RECENT sample, and each segment is reproducible alone. Protocol text says "per symbol greedy" without a segment rule.
2. **Segment membership** = signal date in `[segment start, segment end]` **and** the date of bar i + n_days ≤ segment end (the outcome window ends inside the segment). Segment dates are the protocol's; HOLDOUT start = earliest date any used symbol reaches bar index 260; RECENT end = manifest `bounds.end`. The exact per-horizon effective first/last signal dates are computed and recorded. Embargo 60 calendar days is already in the protocol dates (2016-12-31 to 2017-03-01, 2020-12-31 to 2021-03-01, 2024-12-31 to 2025-03-01).
3. **Unusable bars:** ATR <= 0, or no full forward window, are not signals (counted in the record); they are dropped before de-overlap, as the H2 harness does.
4. **Month qualification** (>= 30 signals in the view): IC and quintiles use the USER-VISIBLE view; band spread uses the ALL view and additionally needs >= 5 PASS and >= 5 REJECT. Months are calendar months of the signal date.
5. **Quintiles:** within month, `q = floor(5 * (avg_rank - 0.5) / n)` clipped to 0..4 (average ranks for ties); a month with an empty quintile contributes to the other quintiles only; Q5-Q1 uses months where both exist; "non-decreasing steps" counts adjacent pairs of the month-averaged quintile means.
6. **Bootstrap clusters:** the resampled units are all calendar months of the segment; each resample draws that many months with replacement and the statistic is the equal-weight mean over the **drawn months that qualify** (so the point estimate is the same statistic with no resampling). A resample in which a direction has no qualifying month is dropped from the interval and counted. One seed-7 `numpy.random.default_rng` stream is re-created per call, so paired comparisons share indices. Symbol-cluster interval: symbols drawn with replacement, duplicate rows kept, same statistic.
7. **p-values and Holm:** one-sided bootstrap p (`(1 + #resample stats <= 0) / (B + 1)` for a positive claim, mirrored for a negative claim). Holm step-down over the family. Class DISCRIMINATES needs 95% CI lower bound > 0 **and** Holm-adjusted p < 0.025 (the one-sided level of a two-sided 95% interval); INVERTED mirrors with the upper bound; else NO EVIDENCE; INCONCLUSIVE overrides. Family 2 always has m = 2 (both horizons) even when only one horizon has a selected candidate.
8. **Minimum sample:** decisive (win or loss) count taken over signals in qualifying months of the view used, and qualifying months >= 36. A Stage B candidate whose own TRAIN or VALIDATION cell-segment is INCONCLUSIVE is ineligible. If the **live-weights** user-visible VALIDATION cell-segment of either direction is INCONCLUSIVE for a horizon, no candidate is selected for it ("no change").
9. **Selection ties:** largest `J`, then smallest sum of absolute weight differences from live, then lexicographic weight tuple (deterministic).
10. **Forward return in ATR** is direction-signed (positive = favourable) and secondary only (IC reported, never decision-bearing).
11. **Freeze file:** schema fixed in the run-book; the check is mechanical (equality of pinned hashes plus a non-empty approver). The script cannot verify Kenneth's identity; the run-book says the freeze is his.

## 5. Tickets (sub-issues of #117, sequential, each ~500 lines)

- **T1 stats core** — `stats.py` + `test_scorer_research_stats.py`: hand-computed Spearman/quintile/band cases, tie handling, qualifying-month rule, bootstrap determinism (same seed same interval), paired-resample sharing, Holm known values, minimum-sample rule, symbol-cluster.
- **T2 signals** — `signals.py` + tests: manifest/hash verification (tampered file fails), universe exclusions (both scopes) and recorded lists, segments and embargo, replay parity against a direct `score_stock` call, floor parity with `_direction_conviction_drop`, per-segment de-overlap, outcome R gross/net against hand cases and `score_calibration.forward_r`, benchmark alignment parity, ATR 0 handling, holdout file built only when asked.
- **T3 stages and record** — `stages.py`, `record.py` + tests: reweighting reproduces the live score, 286 vectors, J and eligibility, selection and tie-break, no-eligible and INCONCLUSIVE paths, result classes, Family 2, ticket-09 inputs, holdout refusal matrix (no freeze, unapproved, wrong code hash, wrong weights, changed data, existing output, `report` never opens the holdout file), output record fields.
- **T4 CLI, run-book, end-to-end** — `scripts/scorer_research.py`, run-book, an end-to-end test on a small synthetic export (built with the same file layout and hashes as `export_tuning_bars.py`; a test that the export's own `_write_json` output is accepted), 2-worker parity with 1-worker.

## 6. Verification

`cd backend && pytest tests/test_scorer_research_*.py tests/test_export_tuning_bars.py tests/test_horizon_tuning_core.py tests/test_evidence_harness.py` on Python 3.11; `python scripts/state.py`. Synthetic bars only (seeded generators and `backend/tests/fixtures/*_candles.json`). No real-data run, no Postgres.

## 7. Risks the audit should press on

- A holdout leak: any code path other than `holdout` reading the holdout file, or a TRAIN/VALIDATION sample that depends on holdout bars (de-overlap restart, section 4.1).
- A wrong number in a report: month grouping, rank ties, cost signs for bearish, sign of forward return, segment edges, qualifying-month rule, J definition, selection tie-break.
- Look-ahead: any use of bars after bar i in the scorer window or floor.
- Hash/record integrity: a hash that does not cover what the run used, or a freeze check that can pass with changed code or data.
