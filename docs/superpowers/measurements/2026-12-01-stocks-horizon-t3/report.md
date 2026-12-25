# STOCKS-HORIZON-T3 scorer research report (TRAIN, VALIDATION, RECENT; holdout sealed)

Research output only: **live weights stay unchanged under every outcome.** Negative, inconclusive and no-change results are as important as positive ones.

## Stage B selection summary

| Horizon | Result | Candidates tried | Live weights | Live J |
|---|---|---|---|---|
| Swing | selected 0.000/1.000/0.000/0.000 (J +0.042) | 286 | 0.353/0.235/0.294/0.118 | -0.027 |
| Position | selected 0.000/0.900/0.000/0.100 (J +0.026) | 286 | 0.375/0.250/0.250/0.125 | +0.001 |

(weights are written trend/pullback/trigger/vol.)

## Limits

- Raw-band only status: every figure is about the price-derived raw score band (PASS >= 55, CAUTION >= 35, REJECT below); the demote-only caps and the other non-replayable gates are not replayed, so nothing here describes the final live status.
- Survivorship: today's constituents only, no delisted names; the oldest data (the holdout) is the most affected. Rank-based, within-month statistics mitigate but do not remove it.
- The holdout is older than the training data and from a different market regime.
- adj_factor risk: the provider's adjustment is as of the fetch date, rows from earlier fetches can carry stale factors; the risk is unquantified.
- Live weights are unchanged under every outcome of this run; a live change needs ticket 09, its own audited plan and a re-tune of every adopted cell.
- Stage B selection is deflated only by reporting the number of candidates tried (286 per horizon) and by the single-look holdout.
- Net R, forward returns and absolute mean R are reported beside the primary gross-R statistics and never enter a class or a selection.

## Universe

- symbols used: 497; excluded: 34; missing from the export: 1; too short to score: 0
- survivorship / bull-market label: the universe is today's constituents only (no delisted names), and the history is mostly a bull market; results overstate what a point-in-time universe would show.

Excluded universe (`universe_exclusions.filter_symbols(purpose="evidence")`, both scopes):

| Symbol | Scope | Reason |
|---|---|---|
| AVB | scan | price feed ended 2026-08-17 (Tiingo rebuild 2026-10-15 ends there too); likely delisted |
| BIIB | evidence | bar-basis check flags a close-to-close jump > 40% or mixed basis (`bar_basis.md`); excluded from evidence, still scanned |
| BCB | scan | price feed ended 2019-06-07; 4 OHLC range violations and 594 close-to-close jumps > 40% (full-span bar-basis check 2026-10-15) |
| CTLT | scan | price feed ended 2024-12-18 (no bars in the 30+ days before 2026-10-02); likely delisted |
| CNC | evidence | bar-basis check flags a close-to-close jump > 40% or mixed basis (`bar_basis.md`); excluded from evidence, still scanned |
| CTRA | scan | price feed ended 2026-05-06 (no bars in the 30+ days before 2026-10-02); likely delisted |
| DHR | evidence | bar-basis jump > 40%: yfinance single-provider rebuild (2026-10-21, Tiingo refusing on the free tier) has a +61% adjusted-close jump on 2016-07-05 (Fortive spin-off not adjusted); remove after a Tiingo rebuild of DHR |
| DAY | scan | price feed ended 2026-02-03 (no bars in the 30+ days before 2026-10-15); likely delisted |
| DXCM | evidence | bar-basis check flags a close-to-close jump > 40% or mixed basis (`bar_basis.md`); excluded from evidence, still scanned |
| DFS | scan | price feed ended 2025-05-16 (no bars in the 30+ days before 2026-10-15); likely delisted |
| EA | scan | price feed ended 2026-08-10 (no bars in the 30+ days before 2026-10-02); likely delisted |
| EPAM | evidence | bar-basis check flags a close-to-close jump > 40% or mixed basis (`bar_basis.md`); excluded from evidence, still scanned |
| EQR | scan | price feed ended 2026-08-21 (no bars in the 30+ days before 2026-10-02); likely delisted |
| FI | evidence | bar-basis check flags a close-to-close jump > 40% or mixed basis (`bar_basis.md`); excluded from evidence, still scanned |
| FMC | evidence | bar-basis check flags a close-to-close jump > 40% or mixed basis (`bar_basis.md`); excluded from evidence, still scanned |
| HES | scan | price feed ended 2025-07-18 (no bars in the 30+ days before 2026-10-02); likely delisted |
| HOLX | scan | price feed ended 2026-04-07 (no bars in the 30+ days before 2026-10-02); likely delisted |
| IPG | scan | price feed ended 2025-11-26 (no bars in the 30+ days before 2026-10-15); likely delisted |
| JNPR | scan | price feed ended 2025-07-02 (no bars in the 30+ days before 2026-10-02); likely delisted |
| MRO | scan | price feed ended 2024-11-22 (no bars in the 30+ days before 2026-10-02); likely delisted |
| MMC | scan | price feed ended 2026-01-13 (no bars in the 30+ days before 2026-10-15); likely delisted or renamed |
| MU | evidence | full-span bar-basis check (2026-10-15) flags batch_step (provider basis step); excluded from evidence, still scanned |
| MAA | evidence | full-span bar-basis check (2026-10-15) flags batch_step (provider basis step); excluded from evidence, still scanned |
| MRNA | evidence | bar-basis check flags a close-to-close jump > 40% or mixed basis (`bar_basis.md`); excluded from evidence, still scanned |
| NWL | evidence | bar-basis check flags a close-to-close jump > 40% or mixed basis (`bar_basis.md`); excluded from evidence, still scanned |
| PXD | scan | price feed ended 2024-05-03 (no bars in the 30+ days before 2026-10-02); likely delisted |
| PTVE | scan | price feed ended 2025-04-01 (no bars in the 30+ days before 2026-10-02); likely delisted |
| AXL | scan | price feed ended 2026-02-04 (no bars in the 30+ days before 2026-10-15); likely delisted or renamed |
| SWN | scan | price feed ended 2024-10-01 (no bars in the 30+ days before 2026-10-02); likely delisted |
| PKI | scan | price feed ended 2023-05-15 (no bars in the 30+ days before 2026-10-15); likely delisted or renamed |
| FBHS | scan | price feed ended 2022-12-14 (no bars in the 30+ days before 2026-10-15); likely delisted or renamed |
| LCID | evidence | bar-basis check flags a close-to-close jump > 40% or mixed basis (`bar_basis.md`); excluded from evidence, still scanned |
| PDD | evidence | bar-basis check flags a close-to-close jump > 40% or mixed basis (`bar_basis.md`); excluded from evidence, still scanned |
| SIRI | evidence | bar-basis check flags a close-to-close jump > 40% or mixed basis (`bar_basis.md`); excluded from evidence, still scanned |

Missing from the export: L3H

## Segments

| Segment | Signal dates | Effective first .. last signal |
|---|---|---|
| HOLDOUT | 2010-12-03 .. 2016-12-31 | sealed |
| TRAIN | 2017-03-01 .. 2020-12-31 | Swing: 2017-03-01 .. 2020-12-16; Position: 2017-03-01 .. 2020-11-03 |
| VALIDATION | 2021-03-01 .. 2024-12-31 | Swing: 2021-03-01 .. 2024-12-16; Position: 2021-03-01 .. 2024-11-01 |
| RECENT | 2025-03-01 .. 2026-11-13 | Swing: 2025-03-03 .. 2026-10-30; Position: 2025-03-03 .. 2026-09-18 |

## Not replayed

The price-derived raw score band is measured. These are not replayed and are outside every claim:

- regime gate
- regime filter
- fundamentals
- IV
- earnings dates
- confidence replay
- min_stock_score
- per-symbol backtest gate
- pullback_ema current_price: live scans pass the live quote, the tuner uses the close
- pullback rule cap (demote-only status cap)
- confidence cap (demote-only status cap)
- regime cap (demote-only status cap)
- fundamentals cap (demote-only status cap)

Cost per leg: 0.0020 (net R subtracts a round trip; the decision metrics use gross barrier R).

## Stage A: the live weights, measured (descriptive; nothing fitted)

### TRAIN

IC (USER-VISIBLE view, within-month Spearman, score vs gross barrier R; CI = 95% percentile bootstrap):

| Horizon | Direction | n (all) | n (visible) | Qual. months | Decisive | IC | 95% CI (month clusters) | 95% CI (symbol clusters) | p adj (one-sided) | Class | Flags |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Swing | Bullish | 43173 | 36403 | 46 | 21668 | -0.045 | [-0.061, -0.027] | [-0.055, -0.034] | 1.000 | **INVERTED** | - |
| Swing | Bearish | 39956 | 28388 | 46 | 18953 | -0.012 | [-0.037, +0.012] | [-0.025, -0.000] | 1.000 | **NO EVIDENCE** | - |
| Position | Bullish | 10264 | 9667 | 44 | 9469 | -0.009 | [-0.038, +0.021] | [-0.031, +0.014] | 1.000 | **NO EVIDENCE** | - |
| Position | Bearish | 8362 | 7575 | 44 | 7398 | -0.008 | [-0.039, +0.022] | [-0.034, +0.015] | 1.000 | **NO EVIDENCE** | - |

Quintiles of the raw score (USER-VISIBLE view, mean gross R, month-averaged):

| Horizon | Direction | Q1 | Q2 | Q3 | Q4 | Q5 | Q5-Q1 | Q5-Q1 95% CI | Non-decreasing steps (of 4) |
|---|---|---|---|---|---|---|---|---|---|
| Swing | Bullish | +0.214 | +0.161 | +0.118 | +0.089 | +0.077 | -0.137 | [-0.196, -0.078] | 0 |
| Swing | Bearish | -0.104 | -0.172 | -0.196 | -0.162 | -0.159 | -0.056 | [-0.122, +0.012] | 2 |
| Position | Bullish | +0.168 | +0.127 | +0.146 | +0.153 | +0.119 | -0.049 | [-0.164, +0.072] | 2 |
| Position | Bearish | -0.196 | -0.246 | -0.210 | -0.278 | -0.198 | -0.002 | [-0.135, +0.130] | 2 |

Bands (ALL view; n / mean gross R) and PASS minus REJECT band spread:

| Horizon | Direction | PASS | CAUTION | REJECT | Band spread | 95% CI | Qual. months |
|---|---|---|---|---|---|---|---|
| Swing | Bullish | 12855 / +0.107 | 23548 / +0.175 | 6770 / +0.192 | -0.188 | [-0.253, -0.123] | 46 |
| Swing | Bearish | 10605 / -0.068 | 17783 / -0.163 | 11568 / -0.119 | -0.135 | [-0.212, -0.058] | 46 |
| Position | Bullish | 4585 / +0.142 | 5082 / +0.161 | 597 / +0.297 | -0.129 | [-0.269, +0.011] | 41 |
| Position | Bearish | 3831 / -0.157 | 3744 / -0.216 | 787 / -0.211 | -0.114 | [-0.224, -0.007] | 42 |

Secondary figures (never decision-bearing): ALL-view IC, pooled IC, IC on net R and on forward return in ATR, absolute mean R:

| Horizon | Direction | IC (all view) | Pooled IC | IC net R | IC fwd ATR gross | IC fwd ATR net | Mean R gross | Mean R net |
|---|---|---|---|---|---|---|---|---|
| Swing | Bullish | -0.062 | -0.028 | -0.055 | -0.053 | -0.054 | +0.151 | +0.015 |
| Swing | Bearish | -0.042 | +0.031 | +0.036 | -0.013 | -0.009 | -0.128 | -0.251 |
| Position | Bullish | -0.015 | -0.011 | -0.019 | +0.014 | +0.014 | +0.152 | +0.015 |
| Position | Bearish | -0.015 | +0.042 | +0.073 | +0.005 | +0.006 | -0.186 | -0.306 |

### VALIDATION

IC (USER-VISIBLE view, within-month Spearman, score vs gross barrier R; CI = 95% percentile bootstrap):

| Horizon | Direction | n (all) | n (visible) | Qual. months | Decisive | IC | 95% CI (month clusters) | 95% CI (symbol clusters) | p adj (one-sided) | Class | Flags |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Swing | Bullish | 43270 | 35686 | 46 | 22975 | -0.019 | [-0.039, +0.001] | [-0.030, -0.009] | 1.000 | **NO EVIDENCE** | - |
| Swing | Bearish | 41694 | 31042 | 46 | 20703 | -0.034 | [-0.058, -0.013] | [-0.045, -0.024] | 1.000 | **INVERTED** | - |
| Position | Bullish | 10280 | 9563 | 44 | 9460 | +0.005 | [-0.024, +0.037] | [-0.015, +0.028] | 1.000 | **NO EVIDENCE** | - |
| Position | Bearish | 9150 | 8398 | 44 | 8278 | -0.003 | [-0.030, +0.026] | [-0.025, +0.019] | 1.000 | **NO EVIDENCE** | - |

Quintiles of the raw score (USER-VISIBLE view, mean gross R, month-averaged):

| Horizon | Direction | Q1 | Q2 | Q3 | Q4 | Q5 | Q5-Q1 | Q5-Q1 95% CI | Non-decreasing steps (of 4) |
|---|---|---|---|---|---|---|---|---|---|
| Swing | Bullish | +0.108 | -0.013 | +0.018 | +0.039 | +0.011 | -0.097 | [-0.151, -0.039] | 2 |
| Swing | Bearish | -0.009 | -0.065 | -0.128 | -0.123 | -0.135 | -0.127 | [-0.202, -0.056] | 1 |
| Position | Bullish | +0.017 | +0.047 | +0.038 | +0.057 | +0.048 | +0.031 | [-0.088, +0.160] | 2 |
| Position | Bearish | -0.102 | -0.116 | -0.166 | -0.153 | -0.103 | -0.002 | [-0.098, +0.098] | 2 |

Bands (ALL view; n / mean gross R) and PASS minus REJECT band spread:

| Horizon | Direction | PASS | CAUTION | REJECT | Band spread | 95% CI | Qual. months |
|---|---|---|---|---|---|---|---|
| Swing | Bullish | 12407 / +0.088 | 23279 / +0.073 | 7584 / +0.128 | -0.166 | [-0.239, -0.092] | 46 |
| Swing | Bearish | 11305 / -0.077 | 19737 / -0.054 | 10652 / -0.052 | -0.184 | [-0.251, -0.128] | 46 |
| Position | Bullish | 4383 / +0.121 | 5180 / +0.108 | 717 / +0.132 | -0.102 | [-0.203, -0.003] | 43 |
| Position | Bearish | 3895 / -0.116 | 4503 / -0.079 | 752 / -0.079 | -0.099 | [-0.226, +0.022] | 44 |

Secondary figures (never decision-bearing): ALL-view IC, pooled IC, IC on net R and on forward return in ATR, absolute mean R:

| Horizon | Direction | IC (all view) | Pooled IC | IC net R | IC fwd ATR gross | IC fwd ATR net | Mean R gross | Mean R net |
|---|---|---|---|---|---|---|---|---|
| Swing | Bullish | -0.052 | +0.003 | -0.025 | -0.025 | -0.026 | +0.078 | -0.047 |
| Swing | Bearish | -0.056 | -0.008 | +0.010 | -0.050 | -0.046 | -0.062 | -0.179 |
| Position | Bullish | -0.004 | +0.001 | -0.019 | -0.009 | -0.010 | +0.114 | -0.012 |
| Position | Bearish | -0.008 | -0.004 | +0.056 | +0.000 | +0.002 | -0.096 | -0.210 |

### RECENT

IC (USER-VISIBLE view, within-month Spearman, score vs gross barrier R; CI = 95% percentile bootstrap):

| Horizon | Direction | n (all) | n (visible) | Qual. months | Decisive | IC | 95% CI (month clusters) | 95% CI (symbol clusters) | p adj (one-sided) | Class | Flags |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Swing | Bullish | 19214 | 15543 | 20 | 10061 | -0.025 | [-0.049, -0.003] | [-0.040, -0.010] | 1.000 | **INCONCLUSIVE** | INCONCLUSIVE (minimum sample not met) |
| Swing | Bearish | 18785 | 14286 | 20 | 9111 | +0.002 | [-0.022, +0.029] | [-0.015, +0.019] | 1.000 | **INCONCLUSIVE** | INCONCLUSIVE (minimum sample not met) |
| Position | Bullish | 4359 | 4044 | 19 | 3984 | -0.006 | [-0.045, +0.028] | [-0.041, +0.025] | 1.000 | **INCONCLUSIVE** | INCONCLUSIVE (minimum sample not met) |
| Position | Bearish | 4076 | 3765 | 19 | 3688 | -0.041 | [-0.070, -0.011] | [-0.075, -0.007] | 1.000 | **INCONCLUSIVE** | INCONCLUSIVE (minimum sample not met) |

Quintiles of the raw score (USER-VISIBLE view, mean gross R, month-averaged):

| Horizon | Direction | Q1 | Q2 | Q3 | Q4 | Q5 | Q5-Q1 | Q5-Q1 95% CI | Non-decreasing steps (of 4) |
|---|---|---|---|---|---|---|---|---|---|
| Swing | Bullish | +0.156 | +0.079 | +0.071 | +0.044 | +0.069 | -0.087 | [-0.165, -0.015] | 1 |
| Swing | Bearish | -0.095 | -0.087 | -0.141 | -0.111 | -0.108 | -0.013 | [-0.079, +0.058] | 3 |
| Position | Bullish | +0.048 | -0.042 | -0.026 | -0.012 | +0.027 | -0.021 | [-0.163, +0.116] | 3 |
| Position | Bearish | -0.069 | -0.047 | -0.192 | -0.188 | -0.167 | -0.098 | [-0.210, +0.025] | 3 |

Bands (ALL view; n / mean gross R) and PASS minus REJECT band spread:

| Horizon | Direction | PASS | CAUTION | REJECT | Band spread | 95% CI | Qual. months |
|---|---|---|---|---|---|---|---|
| Swing | Bullish | 5614 / +0.064 | 9929 / +0.103 | 3671 / +0.123 | -0.103 | [-0.200, -0.012] | 20 |
| Swing | Bearish | 5242 / -0.071 | 9044 / -0.081 | 4499 / -0.065 | -0.062 | [-0.135, +0.018] | 20 |
| Position | Bullish | 1877 / -0.044 | 2167 / +0.039 | 315 / +0.128 | -0.190 | [-0.374, +0.006] | 19 |
| Position | Bearish | 1866 / -0.162 | 1899 / -0.050 | 311 / -0.125 | -0.080 | [-0.236, +0.076] | 19 |

Secondary figures (never decision-bearing): ALL-view IC, pooled IC, IC on net R and on forward return in ATR, absolute mean R:

| Horizon | Direction | IC (all view) | Pooled IC | IC net R | IC fwd ATR gross | IC fwd ATR net | Mean R gross | Mean R net |
|---|---|---|---|---|---|---|---|---|
| Swing | Bullish | -0.042 | -0.026 | -0.031 | -0.020 | -0.021 | +0.089 | -0.025 |
| Swing | Bearish | -0.013 | +0.019 | +0.035 | -0.000 | +0.003 | -0.078 | -0.186 |
| Position | Bullish | -0.020 | -0.031 | +0.003 | -0.009 | -0.009 | +0.000 | -0.114 |
| Position | Bearish | -0.035 | -0.043 | +0.016 | -0.007 | -0.005 | -0.105 | -0.210 |

## Stage B: candidate re-weighting (point estimates, no bootstrap)

Candidates tried per horizon: 286 (Swing), 286 (Position). Objective J = mean of the Bullish and Bearish VALIDATION user-view IC; a candidate is eligible only if its TRAIN IC is positive in both directions and no cell is INCONCLUSIVE.

### Swing

**Selected** 0.000/1.000/0.000/0.000 with J +0.042 (live J -0.027).

Candidates tried: 286; eligible: 57.

| Segment | Live IC Bullish | Live IC Bearish | Qual. months (Bull/Bear) | Decisive (Bull/Bear) | Inconclusive (Bull/Bear) |
|---|---|---|---|---|---|
| TRAIN | -0.045 | -0.012 | 46 / 46 | 21668 / 18953 | False / False |
| VALIDATION | -0.019 | -0.034 | 46 / 46 | 22975 / 20703 | False / False |

Best eligible candidates by J:

| Weights | IC TRAIN Bull | IC TRAIN Bear | IC VAL Bull | IC VAL Bear | J |
|---|---|---|---|---|---|
| 0.000/1.000/0.000/0.000 | +0.053 | +0.043 | +0.029 | +0.055 | +0.042 |
| 0.000/0.900/0.000/0.100 | +0.044 | +0.043 | +0.031 | +0.051 | +0.041 |
| 0.100/0.900/0.000/0.000 | +0.040 | +0.037 | +0.026 | +0.053 | +0.040 |
| 0.000/0.900/0.100/0.000 | +0.055 | +0.045 | +0.026 | +0.052 | +0.039 |
| 0.100/0.800/0.000/0.100 | +0.031 | +0.039 | +0.029 | +0.049 | +0.039 |

(weights are written trend/pullback/trigger/vol.)

### Position

**Selected** 0.000/0.900/0.000/0.100 with J +0.026 (live J +0.001).

Candidates tried: 286; eligible: 66.

| Segment | Live IC Bullish | Live IC Bearish | Qual. months (Bull/Bear) | Decisive (Bull/Bear) | Inconclusive (Bull/Bear) |
|---|---|---|---|---|---|
| TRAIN | -0.009 | -0.008 | 44 / 44 | 9469 / 7398 | False / False |
| VALIDATION | +0.005 | -0.003 | 44 / 44 | 9460 / 8278 | False / False |

Best eligible candidates by J:

| Weights | IC TRAIN Bull | IC TRAIN Bear | IC VAL Bull | IC VAL Bear | J |
|---|---|---|---|---|---|
| 0.000/0.900/0.000/0.100 | +0.007 | +0.040 | +0.019 | +0.033 | +0.026 |
| 0.100/0.800/0.000/0.100 | +0.007 | +0.034 | +0.018 | +0.032 | +0.025 |
| 0.100/0.900/0.000/0.000 | +0.012 | +0.028 | +0.015 | +0.035 | +0.025 |
| 0.000/1.000/0.000/0.000 | +0.011 | +0.038 | +0.016 | +0.033 | +0.025 |
| 0.000/0.900/0.100/0.000 | +0.016 | +0.034 | +0.014 | +0.034 | +0.024 |

(weights are written trend/pullback/trigger/vol.)

## Provenance

- code_sha256: `bf2b62e791fa2bbc8f98a175bd3b3a5ffee43209c874d4384514afacff1491ed`
- signals manifest sha256: `d5c2eb2c0e99ae0e92e644af6b4f173ef40ef6b341bf02537049da973f51430d`
- export manifest sha256: `5cd0b3cca2b0bdd362dc1354590e4cd93c335b652bf50f500cecf8745ccc7b8c`
- holdout file sha256 (string from the manifest): `2bdfe2835e3d6a0f914e6f5668fd1bf426f1f3300518d43b785cc6c4864b9e75`
- git commit (recorded, not pinned): `8a7b9bb36022eaadedb60869b88b58e766518590`
- python 3.11.9, numpy 2.4.6, scipy 1.17.1
- seed 7, bootstrap resamples 2000
- command line: `scorer_research.py report --signals-dir C:\bamendjou-t3\run\signals --out C:\bamendjou-t3\run\report`
- protocol: `docs/superpowers/plans/2026-12-01-stocks-horizon-t3-protocol.md` (STOCKS-HORIZON-T3-PROTOCOL-2026-12-01)

Covered code files (sha256 of the LF-normalised bytes):

- `backend/app/data/universe_exclusions.py`: `4cedb8842c56`
- `backend/app/routers/stock_scan.py`: `3e69a5694c0c`
- `backend/app/scoring/signal_confidence.py`: `a96c59589d58`
- `backend/app/scoring/stock_scorer.py`: `fe07441347fa`
- `backend/app/services/config_loader.py`: `4749da936746`
- `backend/app/services/horizon_tuning/gates.py`: `b54f679961dc`
- `backend/app/services/scorer_research/__init__.py`: `5e5b46e7d2fe`
- `backend/app/services/scorer_research/record.py`: `4858775cf8a9`
- `backend/app/services/scorer_research/signals.py`: `18112693c056`
- `backend/app/services/scorer_research/stages.py`: `042fbc872d52`
- `backend/app/services/scorer_research/stats.py`: `e37153ec4c84`
- `backend/config/scoring_rules.yaml`: `8e52b620e93d`
- `backend/config/strategy_params.yaml`: `6c0eb765bd79`
- `backend/config/universe_exclusions.yaml`: `b830a553a91e`
- `backend/scripts/scorer_research.py`: `cf12d3432df7`
