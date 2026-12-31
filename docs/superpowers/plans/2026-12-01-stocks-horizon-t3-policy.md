# STOCKS-HORIZON-T3 — scorer role policy (ticket 09, C4 Q1)

Phase: `STOCKS-HORIZON-T3` (board item `#117`). Ticket 09 of the pre-registered research protocol `docs/superpowers/plans/2026-12-01-stocks-horizon-t3-protocol.md` (decision `STOCKS-HORIZON-T3-PROTOCOL-2026-12-01`).
Decision date: **2026-12-25**. Decision maker: **Kenneth** (in session, choosing **Option A**).
Evidence merged in **PR #1135** (`docs/superpowers/measurements/2026-12-01-stocks-horizon-t3/`, pinned commit `8a7b9bb36022eaadedb60869b88b58e766518590`, `code_sha256: bf2b62e791fa2bbc8f98a175bd3b3a5ffee43209c874d4384514afacff1491ed`).

**Scope:** policy decision only. **Zero code, config, schema, or live-weight changes are made by this document.**

---

## 1. Policy decision (C4 Q1)

**Decision ID:** `STOCKS-HORIZON-T3-POLICY-2026-12-25` (**Option A**)

1. **Live scoring weights stay unchanged for now** across every horizon and direction (`backend/config/scoring_rules.yaml`). Changing `scoring_rules.yaml` would immediately turn every published cell in `backend/config/horizon_verdicts.yaml` into `stale_evidence` because `config/scoring_rules.yaml` is a locked dependency in `backend/config/verdict_files.lock.json` (line 69). Keeping live weights unchanged protects the J1 cell evidence (`19` passing Bullish cells, `16` adoptable today) during adoption.
2. **Do not treat the current live 0–100 stock score as a validated ranking or pass/fail filter.** On the blind single-look 2010–2016 holdout (`151,122` signals), the live weights produced **INVERTED** discrimination on both Swing cells, **NO EVIDENCE** on both Position cells, and failed both `ranking_supported` and `filter_supported` on all four cells (section 2).
3. **Defer any Swing re-weighting (`0/1.0/0/0` = 100% pullback) to the next planned re-tune cycle (J2).** The pre-registered holdout cleared the bar for Swing as *"worth taking to ticket 09"* (section 3), but it is **not** adopted now because:
   - it would invalidate every newly adopted J1 verdict before J2 runs;
   - even at 100% pullback, the 55/35 raw-band cutoff **failed** as a filter (`filter_supported: False`, band spread `-0.109` Bullish / `-0.078` Bearish) — it supported **ranking only inside the user-visible band (`raw score >= 35`)**, conditioned on retaining the live `< 35` `REJECT` drop (`backend/app/routers/stock_scan.py:1747`) and the `direction_conviction` pre-filter (`bullish_min_trend` / `bearish_min_trend`: `30` Swing, `40` Position, `backend/config/scoring_rules.yaml:201-202,444-445`). On the `ALL` view (including `< 35` `REJECT` rows), Swing `0/1.0/0/0`'s IC flipped negative (`-0.012` Bullish, `-0.032` Bearish; `REJECT` mean gross R `+0.169` / `-0.110` beat both `CAUTION` `+0.074` / `-0.172` and `PASS` `+0.140` / `-0.142`, `holdout_report.md:75-76,84-85`);
   - before adopting a single-rule weight in a future audited plan, that plan must investigate *why* `trend`, `trigger`, and `vol` hurt Swing discrimination under the 10-bar barrier outcome (e.g., momentum chasing vs. mean-reversion conflict).
4. **Leave Position weights untouched (`no change`).** The selected Position candidate (`0/0.9/0/0.1`) did not clear the pre-registered holdout bar (section 3).
5. **Bearish PASS block (`P0B`, ADR `docs/adr/0001-stocks-parameters-per-horizon.md`) stays unchanged under every outcome.**
6. **Follow-up separation:** any UI change to downgrade or relabel the live 0–100 stock score so it does not present an inverted/unvalidated ranking or filter — and any J2-era Swing re-weighting — must ship as its own separate, audited change. Neither is part of this PR.

---

## 2. Evidence summary — live weights (blind holdout, 2010-12-03 .. 2016-12-31)

Source: `docs/superpowers/measurements/2026-12-01-stocks-horizon-t3/holdout_report.md` (single look, `UNSEALED.json` at `2026-12-25T11:58:15+00:00`, pre-holdout freeze pushed at `48651565f` before unsealing). Primary statistic: within-month cross-sectional Spearman IC of raw score vs gross barrier R, USER-VISIBLE view (`raw score >= 35`), 2,000 month-cluster bootstrap resamples, seed `7`, Holm-adjusted over Family 1 (4 cells).

Live renormalised stock-mode weights (`event` weight is `0` in `scoring_mode="stock"`): Swing `0.353/0.235/0.294/0.118`, Position `0.375/0.250/0.250/0.125` (`trend/pullback/trigger/vol`).

| Horizon | Direction | n (visible) | Qual. months | IC | 95% CI (month clusters) | Class | Q5−Q1 (steps/4) | Band spread PASS−REJECT (95% CI) | Ranking | Filter |
|---|---|---:|---:|---:|---|---|---:|---|---|---|
| Swing | Bullish | 53,745 | 73 | `-0.025` | `[-0.039, -0.010]` | **INVERTED** | `-0.091` (2) | `-0.187` `[-0.237, -0.140]` | False | False |
| Swing | Bearish | 42,498 | 73 | `-0.035` | `[-0.054, -0.016]` | **INVERTED** | `-0.111` (0) | `-0.193` `[-0.247, -0.140]` | False | False |
| Position | Bullish | 14,685 | 70 | `+0.004` | `[-0.015, +0.023]` | **NO EVIDENCE** | `-0.013` (3) | `-0.029` `[-0.186, +0.141]` | False | False |
| Position | Bearish | 11,219 | 71 | `-0.013` | `[-0.036, +0.009]` | **NO EVIDENCE** | `-0.041` (2) | `-0.131` `[-0.230, -0.029]` | False | False |

For comparison, the same negative/flat pattern held descriptively in `TRAIN` (2017–2020) and `VALIDATION` (2021–2024): `report.md` recorded **INVERTED** on Swing Bullish in TRAIN (`-0.045`) and Swing Bearish in VALIDATION (`-0.034`), and **NO EVIDENCE** on the remaining six TRAIN/VALIDATION cells (`RECENT` 2025–2026 was **INCONCLUSIVE** on all four cells with 19–20 qualifying months < 36).

---

## 3. Evidence summary — selected candidates & baselines (blind holdout)

Stage B tried `286` weight vectors per horizon (step `0.10`, summing to `1.0`) on TRAIN/VALIDATION and froze:
- **Swing:** `0.000/1.000/0.000/0.000` (100% pullback)
- **Position:** `0.000/0.900/0.000/0.100` (90% pullback, 10% vol)

Paired holdout comparison against live weights (objective `J = mean(IC_Bullish, IC_Bearish)`, Holm-adjusted over Family 2, `m = 2` horizons):

| Horizon | J live | J selected | Diff | 95% CI (paired month clusters) | p_adj (one-sided) | Verdict |
|---|---:|---:|---:|---|---:|---|
| Swing | `-0.030` | `+0.045` | `+0.074` | `[+0.051, +0.098]` | `0.001` | **WORTH TAKING TO TICKET 09** |
| Position | `-0.004` | `+0.017` | `+0.021` | `[-0.002, +0.046]` | `0.044` | **no change** |

Selected candidate per-cell holdout detail:

| Horizon | Direction | IC | 95% CI (month clusters) | p_adj (own family) | Class | Q5−Q1 (steps/4) | Band spread PASS−REJECT (95% CI) | Ranking | Filter |
|---|---|---:|---|---:|---|---:|---|---|---|
| Swing | Bullish | `+0.047` | `[+0.028, +0.066]` | `0.002` | **DISCRIMINATES** | `+0.144` (3) | `-0.109` `[-0.148, -0.069]` | True | False |
| Swing | Bearish | `+0.042` | `[+0.023, +0.061]` | `0.002` | **DISCRIMINATES** | `+0.122` (4) | `-0.078` `[-0.109, -0.044]` | True | False |
| Position | Bullish | `+0.030` | `[+0.009, +0.051]` | `0.011` | **DISCRIMINATES** | `+0.104` (2) | `+0.017` `[-0.088, +0.130]` | n/a* | n/a* |
| Position | Bearish | `+0.004` | `[-0.027, +0.031]` | `0.415` | **NO EVIDENCE** | `+0.018` (3) | `-0.030` `[-0.090, +0.033]` | n/a* | n/a* |

\* Per protocol section 7, Position's selected candidate did not pass the Family 2 paired test (`no change`), so it does not feed the ticket 09 decision inputs.

Context baselines on the holdout:
- **Equal weights (`0.25` each):** Swing Bearish **INVERTED** (`-0.034`); Swing Bullish (`-0.013`), Position Bullish (`+0.013`), Position Bearish (`-0.011`) **NO EVIDENCE**.
- **Trend rule alone (`1.0/0/0/0`):** Swing Bullish **INVERTED** (`-0.029`); Swing Bearish (`-0.018`), Position Bullish (`-0.016`), Position Bearish (`-0.021`) **NO EVIDENCE**.

---

## 4. Known limits (carried forward verbatim from protocol & report)

- **Raw-band only:** measures the price-derived raw score band (`PASS >= 55`, `CAUTION >= 35`, `REJECT < 35`) in `scoring_mode="stock"`, conditioned on the replayable `direction_conviction` pre-filter (`bullish_min_trend` / `bearish_min_trend`: `30` Swing, `40` Position; `backend/config/scoring_rules.yaml:201-202,444-445`; `backend/app/routers/stock_scan.py:1756`). Even when `trend` weight is `0.0`, that pre-filter still excludes bars with `trend < 30` (Swing) or `< 40` (Position). Non-replayable gates and demote-only caps (regime, fundamentals, IV, earnings, confidence replay, `min_stock_score`, per-symbol backtest gate, pullback rule cap, confidence/regime/fundamentals caps) are outside every claim here.
- **Survivorship:** today's S&P 500 + NDX 100 constituents only (`497` used, `34` excluded under `purpose="evidence"`, `1` missing: `L3H`); no delisted names. Within-month rank metrics mitigate but do not remove this bias.
- **Holdout regime:** 2010–2016 precedes training data and comes from a different market regime.
- **Adjustment factors:** `adj_factor` is as of the fetch date; earlier fetches may carry stale factors (unquantified).
- **Selection deflation:** Stage B tried `286` candidates per horizon; deflation relies on reporting the count and the single-look holdout.
- **Net R and forward returns:** reported beside gross barrier R in `report.md` / `holdout_report.md` and never used in any decision rule.

---

## 5. Provenance

- Protocol: `docs/superpowers/plans/2026-12-01-stocks-horizon-t3-protocol.md` (`STOCKS-HORIZON-T3-PROTOCOL-2026-12-01`)
- Run evidence (merged PR #1135): `docs/superpowers/measurements/2026-12-01-stocks-horizon-t3/`
  - `code_sha256`: `bf2b62e791fa2bbc8f98a175bd3b3a5ffee43209c874d4384514afacff1491ed`
  - `export_manifest_sha256`: `5cd0b3cca2b0bdd362dc1354590e4cd93c335b652bf50f500cecf8745ccc7b8c`
  - `signals_manifest.json` sha256: `d5c2eb2c0e99ae0e92e644af6b4f173ef40ef6b341bf02537049da973f51430d`
  - `selection.json` sha256: `67352083c49316f1f299669d604b93a95f56accba6e7699b826d0385e56ac6f5`
  - `freeze.json` sha256: `d76052f9301962cc8fd67fe8b482e4d729f8db136146f57effdedd54930e1e7a` (approved by Kenneth, `2026-12-25`)
  - `holdout_file_sha256`: `2bdfe2835e3d6a0f914e6f5668fd1bf426f1f3300518d43b785cc6c4864b9e75`
  - `UNSEALED.json`: `2026-12-25T11:58:15+00:00`
  - Runtime: Python `3.11.9`, `numpy 2.4.6`, `scipy 1.17.1`, seed `7`, `2000` bootstrap resamples
- J1 adoption state at decision time (`2026-12-25`): `backend/config/horizon_verdicts.yaml` holds `60` cells (`19` Bullish passing, `16` adoptable and `0` stale; `3` `mean_reversion_multi` blocked pending `#1109`); manual adoption in Settings → Strategy Tuning is Kenneth's click-only action (`backend/app/services/cell_adopt.py`).

---

## 6. Re-open triggers / next steps

1. **Kenneth completes manual J1 adoption** in Settings → Strategy Tuning (`16` adoptable Bullish cells).
2. **Optional UI follow-up (separate audited ticket):** stop presenting the raw live 0–100 stock score as a validated ranking or pass/fail filter, without altering `scoring_rules.yaml` weights.
3. **J2 re-tune planning (separate audited phase):** re-evaluate whether to adopt **Swing = `0/1.0/0/0`** as a **ranking inside `raw score >= 35` only** (never as the 55/35 pass/reject filter), keeping **both** the live `< 35` `REJECT` drop (`backend/app/routers/stock_scan.py:1747`) and the `direction_conviction` `trend >= 30` pre-filter (`backend/config/scoring_rules.yaml:201-202`) active — because removing `< 35` flips `0/1.0/0/0`'s holdout IC negative (`-0.012` Bullish, `-0.032` Bearish, `ALL` view), and disabling `min_trend` moves into an unmeasured population. Investigate why `trend`, `trigger`, and `vol` lowered Swing IC before adopting a single-rule weight. Keep `Position` weights unchanged unless new research justifies revisiting them.
