# STOCKS-HORIZON-T3 scorer research: HOLDOUT report (single look)

This is the single look at the sealed holdout. No code or parameter change is allowed afterwards, a bug found later is reported and the run is not repeated on the same holdout. **Live weights stay unchanged under every outcome.** Negative, inconclusive and no-change results carry the same weight as positive ones.

- approved by Kenneth on 2026-12-25; holdout signals: 151122 over 2010-12-03 .. 2016-12-31

## Classes per cell

Family 1 = the four cells of the live weights (Holm within the family). The selected candidate and each baseline are classified within their own family and never feed the decision inputs unless a candidate is worth taking to ticket 09.

### live weights (Family 1, decision) (`live`) [decision]

IC (USER-VISIBLE view, within-month Spearman, score vs gross barrier R; CI = 95% percentile bootstrap):

| Horizon | Direction | n (all) | n (visible) | Qual. months | Decisive | IC | 95% CI (month clusters) | 95% CI (symbol clusters) | p adj (one-sided) | Class | Flags |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Swing | Bullish | 63781 | 53745 | 73 | 31743 | -0.025 | [-0.039, -0.010] | [-0.034, -0.016] | 1.000 | **INVERTED** | - |
| Swing | Bearish | 59517 | 42498 | 73 | 28331 | -0.035 | [-0.054, -0.016] | [-0.044, -0.026] | 1.000 | **INVERTED** | - |
| Position | Bullish | 15329 | 14685 | 70 | 14441 | +0.004 | [-0.015, +0.023] | [-0.015, +0.021] | 1.000 | **NO EVIDENCE** | - |
| Position | Bearish | 12495 | 11219 | 71 | 11057 | -0.013 | [-0.036, +0.009] | [-0.034, +0.006] | 1.000 | **NO EVIDENCE** | - |

Quintiles of the raw score (USER-VISIBLE view, mean gross R, month-averaged):

| Horizon | Direction | Q1 | Q2 | Q3 | Q4 | Q5 | Q5-Q1 | Q5-Q1 95% CI | Non-decreasing steps (of 4) |
|---|---|---|---|---|---|---|---|---|---|
| Swing | Bullish | +0.160 | +0.095 | +0.062 | +0.064 | +0.069 | -0.091 | [-0.138, -0.043] | 2 |
| Swing | Bearish | -0.124 | -0.162 | -0.193 | -0.219 | -0.235 | -0.111 | [-0.170, -0.055] | 0 |
| Position | Bullish | +0.130 | +0.064 | +0.086 | +0.109 | +0.117 | -0.013 | [-0.078, +0.045] | 3 |
| Position | Bearish | -0.227 | -0.199 | -0.253 | -0.270 | -0.268 | -0.041 | [-0.120, +0.039] | 2 |

Bands (ALL view; n / mean gross R) and PASS minus REJECT band spread:

| Horizon | Direction | PASS | CAUTION | REJECT | Band spread | 95% CI | Qual. months |
|---|---|---|---|---|---|---|---|
| Swing | Bullish | 19182 / +0.102 | 34563 / +0.113 | 10036 / +0.164 | -0.187 | [-0.237, -0.140] | 73 |
| Swing | Bearish | 15648 / -0.170 | 26850 / -0.139 | 17019 / -0.091 | -0.193 | [-0.247, -0.140] | 73 |
| Position | Bullish | 7034 / +0.133 | 7651 / +0.104 | 644 / +0.151 | -0.029 | [-0.186, +0.141] | 56 |
| Position | Bearish | 5182 / -0.202 | 6037 / -0.198 | 1276 / -0.191 | -0.131 | [-0.230, -0.029] | 69 |

Secondary figures (never decision-bearing): ALL-view IC, pooled IC, IC on net R and on forward return in ATR, absolute mean R:

| Horizon | Direction | IC (all view) | Pooled IC | IC net R | IC fwd ATR gross | IC fwd ATR net | Mean R gross | Mean R net |
|---|---|---|---|---|---|---|---|---|
| Swing | Bullish | -0.051 | -0.006 | -0.026 | -0.038 | -0.038 | +0.109 | -0.035 |
| Swing | Bearish | -0.075 | -0.010 | +0.012 | -0.052 | -0.047 | -0.150 | -0.285 |
| Position | Bullish | -0.001 | +0.001 | +0.007 | -0.007 | -0.007 | +0.118 | -0.026 |
| Position | Bearish | -0.026 | +0.004 | +0.065 | +0.004 | +0.006 | -0.200 | -0.332 |

### selected candidate (own family) (`selected`) [candidate]

Weights per horizon: Swing 0.000/1.000/0.000/0.000; Position 0.000/0.900/0.000/0.100

IC (USER-VISIBLE view, within-month Spearman, score vs gross barrier R; CI = 95% percentile bootstrap):

| Horizon | Direction | n (all) | n (visible) | Qual. months | Decisive | IC | 95% CI (month clusters) | 95% CI (symbol clusters) | p adj (one-sided) | Class | Flags |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Swing | Bullish | 63781 | 49470 | 73 | 29352 | +0.047 | [+0.028, +0.066] | [+0.039, +0.056] | 0.002 | **DISCRIMINATES** | - |
| Swing | Bearish | 59517 | 31371 | 73 | 20829 | +0.042 | [+0.023, +0.061] | [+0.030, +0.054] | 0.002 | **DISCRIMINATES** | - |
| Position | Bullish | 15329 | 13663 | 70 | 13445 | +0.030 | [+0.009, +0.051] | [+0.013, +0.048] | 0.011 | **DISCRIMINATES** | - |
| Position | Bearish | 12495 | 8280 | 71 | 8149 | +0.004 | [-0.027, +0.031] | [-0.024, +0.028] | 0.415 | **NO EVIDENCE** | - |

Quintiles of the raw score (USER-VISIBLE view, mean gross R, month-averaged):

| Horizon | Direction | Q1 | Q2 | Q3 | Q4 | Q5 | Q5-Q1 | Q5-Q1 95% CI | Non-decreasing steps (of 4) |
|---|---|---|---|---|---|---|---|---|---|
| Swing | Bullish | -0.121 | +0.048 | +0.046 | +0.123 | +0.151 | +0.144 | [+0.037, +0.253] | 3 |
| Swing | Bearish | -0.310 | -0.216 | -0.188 | -0.159 | -0.136 | +0.122 | [+0.067, +0.181] | 4 |
| Position | Bullish | +0.030 | +0.027 | +0.131 | +0.099 | +0.134 | +0.104 | [+0.018, +0.192] | 2 |
| Position | Bearish | -0.248 | -0.195 | -0.282 | -0.247 | -0.230 | +0.018 | [-0.086, +0.114] | 3 |

Bands (ALL view; n / mean gross R) and PASS minus REJECT band spread:

| Horizon | Direction | PASS | CAUTION | REJECT | Band spread | 95% CI | Qual. months |
|---|---|---|---|---|---|---|---|
| Swing | Bullish | 21493 / +0.140 | 27977 / +0.074 | 14311 / +0.169 | -0.109 | [-0.148, -0.069] | 73 |
| Swing | Bearish | 19235 / -0.142 | 12136 / -0.172 | 28146 / -0.110 | -0.078 | [-0.109, -0.044] | 73 |
| Position | Bullish | 5320 / +0.141 | 8343 / +0.087 | 1666 / +0.213 | +0.017 | [-0.088, +0.130] | 69 |
| Position | Bearish | 5337 / -0.210 | 2943 / -0.155 | 4215 / -0.216 | -0.030 | [-0.090, +0.033] | 71 |

Secondary figures (never decision-bearing): ALL-view IC, pooled IC, IC on net R and on forward return in ATR, absolute mean R:

| Horizon | Direction | IC (all view) | Pooled IC | IC net R | IC fwd ATR gross | IC fwd ATR net | Mean R gross | Mean R net |
|---|---|---|---|---|---|---|---|---|
| Swing | Bullish | -0.012 | +0.024 | +0.076 | +0.054 | +0.057 | +0.103 | -0.044 |
| Swing | Bearish | -0.032 | +0.016 | -0.014 | +0.044 | +0.039 | -0.153 | -0.282 |
| Position | Bullish | +0.011 | +0.013 | +0.106 | -0.001 | +0.002 | +0.108 | -0.039 |
| Position | Bearish | -0.004 | -0.026 | -0.082 | -0.004 | -0.006 | -0.190 | -0.318 |

### equal weights (baseline) (`equal`) [baseline]

IC (USER-VISIBLE view, within-month Spearman, score vs gross barrier R; CI = 95% percentile bootstrap):

| Horizon | Direction | n (all) | n (visible) | Qual. months | Decisive | IC | 95% CI (month clusters) | 95% CI (symbol clusters) | p adj (one-sided) | Class | Flags |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Swing | Bullish | 63781 | 54633 | 73 | 32254 | -0.013 | [-0.025, -0.002] | [-0.022, -0.005] | 1.000 | **NO EVIDENCE** | - |
| Swing | Bearish | 59517 | 42889 | 73 | 28537 | -0.034 | [-0.052, -0.018] | [-0.044, -0.025] | 1.000 | **INVERTED** | - |
| Position | Bullish | 15329 | 14547 | 70 | 14302 | +0.013 | [-0.003, +0.029] | [-0.006, +0.030] | 0.252 | **NO EVIDENCE** | - |
| Position | Bearish | 12495 | 11087 | 71 | 10927 | -0.011 | [-0.034, +0.014] | [-0.031, +0.009] | 1.000 | **NO EVIDENCE** | - |

Quintiles of the raw score (USER-VISIBLE view, mean gross R, month-averaged):

| Horizon | Direction | Q1 | Q2 | Q3 | Q4 | Q5 | Q5-Q1 | Q5-Q1 95% CI | Non-decreasing steps (of 4) |
|---|---|---|---|---|---|---|---|---|---|
| Swing | Bullish | +0.144 | +0.092 | +0.079 | +0.084 | +0.087 | -0.057 | [-0.100, -0.017] | 2 |
| Swing | Bearish | -0.146 | -0.113 | -0.202 | -0.223 | -0.220 | -0.074 | [-0.127, -0.026] | 2 |
| Position | Bullish | +0.091 | +0.064 | +0.072 | +0.145 | +0.111 | +0.019 | [-0.048, +0.083] | 2 |
| Position | Bearish | -0.209 | -0.228 | -0.269 | -0.234 | -0.268 | -0.059 | [-0.141, +0.020] | 1 |

Bands (ALL view; n / mean gross R) and PASS minus REJECT band spread:

| Horizon | Direction | PASS | CAUTION | REJECT | Band spread | 95% CI | Qual. months |
|---|---|---|---|---|---|---|---|
| Swing | Bullish | 14756 / +0.108 | 39877 / +0.112 | 9148 / +0.155 | -0.159 | [-0.215, -0.106] | 73 |
| Swing | Bearish | 13121 / -0.160 | 29768 / -0.142 | 16628 / -0.096 | -0.175 | [-0.234, -0.116] | 73 |
| Position | Bullish | 4066 / +0.144 | 10481 / +0.104 | 782 / +0.204 | -0.062 | [-0.199, +0.081] | 65 |
| Position | Bearish | 4026 / -0.202 | 7061 / -0.200 | 1408 / -0.186 | -0.118 | [-0.211, -0.018] | 68 |

Secondary figures (never decision-bearing): ALL-view IC, pooled IC, IC on net R and on forward return in ATR, absolute mean R:

| Horizon | Direction | IC (all view) | Pooled IC | IC net R | IC fwd ATR gross | IC fwd ATR net | Mean R gross | Mean R net |
|---|---|---|---|---|---|---|---|---|
| Swing | Bullish | -0.036 | -0.002 | -0.013 | -0.023 | -0.022 | +0.111 | -0.032 |
| Swing | Bearish | -0.069 | -0.011 | +0.003 | -0.052 | -0.048 | -0.148 | -0.283 |
| Position | Bullish | +0.006 | +0.010 | +0.033 | -0.007 | -0.006 | +0.115 | -0.029 |
| Position | Bearish | -0.024 | +0.006 | +0.045 | +0.006 | +0.007 | -0.201 | -0.333 |

### trend rule alone (baseline) (`trend_only`) [baseline]

IC (USER-VISIBLE view, within-month Spearman, score vs gross barrier R; CI = 95% percentile bootstrap):

| Horizon | Direction | n (all) | n (visible) | Qual. months | Decisive | IC | 95% CI (month clusters) | 95% CI (symbol clusters) | p adj (one-sided) | Class | Flags |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Swing | Bullish | 63781 | 49282 | 73 | 29088 | -0.029 | [-0.049, -0.008] | [-0.038, -0.021] | 1.000 | **INVERTED** | - |
| Swing | Bearish | 59517 | 37636 | 73 | 25106 | -0.018 | [-0.039, +0.002] | [-0.029, -0.007] | 1.000 | **NO EVIDENCE** | - |
| Position | Bullish | 15329 | 15329 | 70 | 15067 | -0.016 | [-0.040, +0.007] | [-0.035, +0.001] | 1.000 | **NO EVIDENCE** | - |
| Position | Bearish | 12495 | 12495 | 71 | 12315 | -0.021 | [-0.043, +0.002] | [-0.038, -0.004] | 1.000 | **NO EVIDENCE** | - |

Quintiles of the raw score (USER-VISIBLE view, mean gross R, month-averaged):

| Horizon | Direction | Q1 | Q2 | Q3 | Q4 | Q5 | Q5-Q1 | Q5-Q1 95% CI | Non-decreasing steps (of 4) |
|---|---|---|---|---|---|---|---|---|---|
| Swing | Bullish | +0.106 | +0.158 | +0.052 | +0.053 | +0.010 | -0.098 | [-0.172, -0.023] | 2 |
| Swing | Bearish | -0.146 | -0.094 | -0.188 | -0.218 | -0.242 | -0.073 | [-0.130, -0.016] | 1 |
| Position | Bullish | +0.173 | +0.114 | +0.093 | +0.124 | +0.049 | -0.107 | [-0.198, -0.016] | 1 |
| Position | Bearish | -0.126 | -0.227 | -0.200 | -0.199 | -0.279 | -0.141 | [-0.233, -0.045] | 2 |

Bands (ALL view; n / mean gross R) and PASS minus REJECT band spread:

| Horizon | Direction | PASS | CAUTION | REJECT | Band spread | 95% CI | Qual. months |
|---|---|---|---|---|---|---|---|
| Swing | Bullish | 38792 / +0.093 | 10490 / +0.140 | 14499 / +0.167 | -0.194 | [-0.247, -0.139] | 73 |
| Swing | Bearish | 25933 / -0.158 | 11703 / -0.128 | 21881 / -0.106 | -0.158 | [-0.203, -0.112] | 73 |
| Position | Bullish | 12892 / +0.120 | 2437 / +0.120 | 0 / n/a | n/a | n/a | 0 |
| Position | Bearish | 9558 / -0.208 | 2937 / -0.171 | 0 / n/a | n/a | n/a | 0 |

Secondary figures (never decision-bearing): ALL-view IC, pooled IC, IC on net R and on forward return in ATR, absolute mean R:

| Horizon | Direction | IC (all view) | Pooled IC | IC net R | IC fwd ATR gross | IC fwd ATR net | Mean R gross | Mean R net |
|---|---|---|---|---|---|---|---|---|
| Swing | Bullish | -0.071 | -0.019 | -0.044 | -0.035 | -0.037 | +0.103 | -0.043 |
| Swing | Bearish | -0.067 | -0.001 | +0.047 | -0.020 | -0.014 | -0.149 | -0.281 |
| Position | Bullish | -0.016 | -0.018 | -0.060 | -0.006 | -0.008 | +0.120 | -0.025 |
| Position | Bearish | -0.021 | +0.008 | +0.097 | -0.002 | +0.001 | -0.199 | -0.333 |

## Paired comparison: selected vs live (J on the holdout)


| Horizon | J live | J selected | Difference | 95% CI (paired month clusters) | p (one-sided) | Dropped resamples |
|---|---|---|---|---|---|---|
| Swing | -0.030 | +0.045 | +0.074 | [+0.051, +0.098] | 0.000 | 0 |
| Position | -0.004 | +0.017 | +0.021 | [-0.002, +0.046] | 0.044 | 0 |

Per direction (no significant harm needs the CI upper bound of the IC difference not below 0):

| Horizon | Direction | IC live | IC selected | Difference | 95% CI |
|---|---|---|---|---|---|
| Swing | Bullish | -0.025 | +0.047 | +0.072 | [+0.044, +0.098] |
| Swing | Bearish | -0.035 | +0.042 | +0.077 | [+0.046, +0.109] |
| Position | Bullish | +0.004 | +0.030 | +0.026 | [-0.003, +0.055] |
| Position | Bearish | -0.013 | +0.004 | +0.017 | [-0.021, +0.052] |

Family 2 (the paired J comparisons, Holm over m = 2 horizons):

| Horizon | p (one-sided) | p adjusted |
|---|---|---|
| Swing | 0.000 | 0.001 |
| Position | 0.044 | 0.044 |

## Worth taking to ticket 09?

- Swing: **WORTH TAKING TO TICKET 09** (re-weighting beats live on the holdout, no significant harm).
- Position: **no change** (re-weighting not worth taking to ticket 09).

## Inputs for ticket 09

Ranking is supported for a cell only if it DISCRIMINATES (user-visible view) and at least 3 of 4 quintile steps are non-decreasing; a filter is supported only if the PASS minus REJECT band spread CI lower bound is above 0. The choice itself is Kenneth's.

| Horizon | Direction | Variant | Class | Ranking supported | Filter supported | IC | IC 95% CI | Q5-Q1 | Steps | Band spread | Band spread 95% CI |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Swing | Bullish | live | INVERTED | False | False | -0.025 | [-0.039, -0.010] | -0.091 | 2 | -0.187 | [-0.237, -0.140] |
| Swing | Bullish | selected | DISCRIMINATES | True | False | +0.047 | [+0.028, +0.066] | +0.144 | 3 | -0.109 | [-0.148, -0.069] |
| Swing | Bearish | live | INVERTED | False | False | -0.035 | [-0.054, -0.016] | -0.111 | 0 | -0.193 | [-0.247, -0.140] |
| Swing | Bearish | selected | DISCRIMINATES | True | False | +0.042 | [+0.023, +0.061] | +0.122 | 4 | -0.078 | [-0.109, -0.044] |
| Position | Bullish | live | NO EVIDENCE | False | False | +0.004 | [-0.015, +0.023] | -0.013 | 3 | -0.029 | [-0.186, +0.141] |
| Position | Bearish | live | NO EVIDENCE | False | False | -0.013 | [-0.036, +0.009] | -0.041 | 2 | -0.131 | [-0.230, -0.029] |

## Limits

- Raw-band only status: every figure is about the price-derived raw score band (PASS >= 55, CAUTION >= 35, REJECT below); the demote-only caps and the other non-replayable gates are not replayed, so nothing here describes the final live status.
- Survivorship: today's constituents only, no delisted names; the oldest data (the holdout) is the most affected. Rank-based, within-month statistics mitigate but do not remove it.
- The holdout is older than the training data and from a different market regime.
- adj_factor risk: the provider's adjustment is as of the fetch date, rows from earlier fetches can carry stale factors; the risk is unquantified.
- Live weights are unchanged under every outcome of this run; a live change needs ticket 09, its own audited plan and a re-tune of every adopted cell.
- Stage B selection is deflated only by reporting the number of candidates tried (286 per horizon) and by the single-look holdout.
- Net R, forward returns and absolute mean R are reported beside the primary gross-R statistics and never enter a class or a selection.

## Provenance

- code_sha256: `bf2b62e791fa2bbc8f98a175bd3b3a5ffee43209c874d4384514afacff1491ed`
- signals manifest sha256: `d5c2eb2c0e99ae0e92e644af6b4f173ef40ef6b341bf02537049da973f51430d`
- export manifest sha256: `5cd0b3cca2b0bdd362dc1354590e4cd93c335b652bf50f500cecf8745ccc7b8c`
- holdout file sha256 (string from the manifest): `2bdfe2835e3d6a0f914e6f5668fd1bf426f1f3300518d43b785cc6c4864b9e75`
- selection.json sha256: `67352083c49316f1f299669d604b93a95f56accba6e7699b826d0385e56ac6f5`
- freeze file sha256: `d76052f9301962cc8fd67fe8b482e4d729f8db136146f57effdedd54930e1e7a`
- git commit (recorded, not pinned): `8a7b9bb36022eaadedb60869b88b58e766518590`
- python 3.11.9, numpy 2.4.6, scipy 1.17.1
- seed 7, bootstrap resamples 2000
- command line: `scorer_research.py holdout --signals-dir C:\bamendjou-t3\run\signals --freeze C:\bamendjou-t3\run\freeze.json --selection C:\bamendjou-t3\run\report\selection.json --out C:\bamendjou-t3\run\holdout`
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
