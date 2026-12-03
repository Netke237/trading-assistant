FIXTURE - NOT EVIDENCE

# Sweeps, ablation and context

All option-proxy figures are `iv_modelled` (IV from realised vol and the VIX / SPY ratio); see LIMITS.md. Plateau rule: the neighbour(s) on the outer side of the winner (farther from the current value) must share its sign and lie within 1 SE; the current-value side is exempt; a grid-edge winner has no recommendation.

## Intraday|Bearish

### Ablation (one gate dropped; renormalised score, then composite)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| baseline (all entries) | 378 | -0.1105 | -0.1195 | 0.4683 | -1.5517 | 0.0552 |
| renormalised / all_gates (197 cand.) | 197 | -0.0886 | -0.1105 | 0.4721 | -1.5273 | 0.0690 |
| renormalised / no_score_gate (378 cand.) | 378 | -0.1105 | -0.1195 | 0.4683 | -1.5517 | 0.0552 |
| renormalised / no_trend_gate (197 cand.) | 197 | -0.0886 | -0.1105 | 0.4721 | -1.5273 | 0.0690 |
| renormalised / no_gates (378 cand.) | 378 | -0.1105 | -0.1195 | 0.4683 | -1.5517 | 0.0552 |
| composite / all_gates (240 cand.) | 240 | -0.1374 | -0.1717 | 0.4458 | -1.6005 | 0.0655 |
| composite / no_score_gate (378 cand.) | 378 | -0.1105 | -0.1195 | 0.4683 | -1.5517 | 0.0552 |
| composite / no_trend_gate (240 cand.) | 240 | -0.1374 | -0.1717 | 0.4458 | -1.6005 | 0.0655 |
| composite / no_gates (378 cand.) | 378 | -0.1105 | -0.1195 | 0.4683 | -1.5517 | 0.0552 |

### Held-out and selection partitions

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| heldout baseline (n entries 0) | 0 | n/a | n/a | n/a | n/a | n/a |
| heldout candidates | 0 | n/a | n/a | n/a | n/a | n/a |
| other baseline (n entries 0) | 0 | n/a | n/a | n/a | n/a | n/a |
| other candidates | 0 | n/a | n/a | n/a | n/a | n/a |
| purged baseline (n entries 0) | 0 | n/a | n/a | n/a | n/a | n/a |
| purged candidates | 0 | n/a | n/a | n/a | n/a | n/a |
| selection baseline (n entries 378) | 378 | -0.1105 | -0.1195 | 0.4683 | -1.5517 | 0.0552 |
| selection candidates | 197 | -0.0886 | -0.1105 | 0.4721 | -1.5273 | 0.0690 |

### Option proxy (default parameters)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| all_entries | 378 | -0.0089 | -0.0798 | 0.4233 | -0.4930 | 0.0267 |
| candidates | 197 | -0.0036 | -0.0819 | 0.4365 | -0.5055 | 0.0316 |
| selection | 197 | -0.0036 | -0.0819 | 0.4365 | -0.5055 | 0.0316 |
| heldout | 0 | n/a | n/a | n/a | n/a | n/a |

### Sweeps (selection / held-out / plateau)

#### atr

current 1.5/2; k comparisons 11; selection z 2.87; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 1/2 | 197 | 0.0073 | 0.0055 | 0 | n/a | n/a |
| 1/2.5 | 197 | 0.0044 | 0.0068 | 0 | n/a | n/a |
| 1/3 | 197 | 0.0038 | 0.0067 | 0 | n/a | n/a |
| 1/4 | 197 | 0.0038 | 0.0067 | 0 | n/a | n/a |
| 1.5/2 (current) | 197 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 1.5/2.5 | 197 | -0.0029 | 0.0041 | 0 | n/a | n/a |
| 1.5/3 | 197 | -0.0036 | 0.0039 | 0 | n/a | n/a |
| 1.5/4 | 197 | -0.0036 | 0.0039 | 0 | n/a | n/a |
| 2/2 | 197 | -0.0041 | 0.0039 | 0 | n/a | n/a |
| 2/2.5 | 197 | -0.0070 | 0.0065 | 0 | n/a | n/a |
| 2/3 | 197 | -0.0077 | 0.0064 | 0 | n/a | n/a |
| 2/4 | 197 | -0.0077 | 0.0064 | 0 | n/a | n/a |

Winner 1/2; plateau ok True (edge False; outer neighbours: 1/2.5 diff 0.0044 ok True); verdict: no evidence to change; reasons: selection diff below 2.87 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### dte

current 23; k comparisons 3; selection z 2.43; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 23 (current) | 197 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 30 | 197 | -0.0002 | 0.0038 | 0 | n/a | n/a |
| 45 | 197 | 0.0003 | 0.0085 | 0 | n/a | n/a |
| 58 | 197 | 0.0007 | 0.0110 | 0 | n/a | n/a |

Winner 58; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.43 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### score_floor_composite

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score composite.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 323 | 0.0139 | 0.0116 | 0 | n/a | n/a |
| 45 (current) | 240 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 55 | 193 | 0.0223 | 0.0092 | 0 | n/a | n/a |
| 65 | 114 | -0.0144 | 0.0268 | 0 | n/a | n/a |

Winner 55; plateau ok False (edge False; outer neighbours: 65 diff -0.0144 ok False); verdict: no evidence to change; reasons: held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### score_floor_renormalised

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 240 | -0.0194 | 0.0092 | 0 | n/a | n/a |
| 45 (current) | 197 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 55 | 185 | 0.0084 | 0.0079 | 0 | n/a | n/a |
| 65 | 59 | -0.0573 | 0.0530 | 0 | n/a | n/a |

Winner 55; plateau ok False (edge False; outer neighbours: 65 diff -0.0573 ok False); verdict: no evidence to change; reasons: selection diff below 2.43 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### target_delta

current 0.5; k comparisons 6; selection z 2.67; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0.2 | 197 | 0.0319 | 0.0290 | 0 | n/a | n/a |
| 0.3 | 197 | 0.0144 | 0.0156 | 0 | n/a | n/a |
| 0.4 | 197 | 0.0053 | 0.0067 | 0 | n/a | n/a |
| 0.5 (current) | 197 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 0.6 | 197 | -0.0032 | 0.0054 | 0 | n/a | n/a |
| 0.7 | 197 | -0.0050 | 0.0101 | 0 | n/a | n/a |
| 0.8 | 197 | -0.0059 | 0.0143 | 0 | n/a | n/a |

Winner 0.2; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.67 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### trend_floor

current 0; k comparisons 5; selection z 2.61; paired False; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 (current) | 197 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 20 | 197 | 0.0000 | 0.0000 | 0 | n/a | n/a |
| 30 | 197 | 0.0000 | 0.0000 | 0 | n/a | n/a |
| 40 | 191 | 0.0044 | 0.0053 | 0 | n/a | n/a |
| 50 | 191 | 0.0044 | 0.0053 | 0 | n/a | n/a |
| 60 | 187 | 0.0109 | 0.0075 | 0 | n/a | n/a |

Winner 60; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.61 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### trend_floor_underlying

current 0; k comparisons 5; selection z 2.61; paired False; iv_modelled False; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 (current) | 197 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 20 | 197 | 0.0000 | 0.0000 | 0 | n/a | n/a |
| 30 | 197 | 0.0000 | 0.0000 | 0 | n/a | n/a |
| 40 | 191 | 0.0168 | 0.0139 | 0 | n/a | n/a |
| 50 | 191 | 0.0168 | 0.0139 | 0 | n/a | n/a |
| 60 | 187 | 0.0300 | 0.0203 | 0 | n/a | n/a |

Winner 60; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.61 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

### Stop-premium report

threshold 0.8; distribution {"mean":0.478672,"n":197,"p10":0.328259,"p25":0.386115,"p50":0.495875,"p75":0.573018,"p90":0.61951}; share passing {"0.6":0.852792,"0.7":0.989848,"0.8":1.0}

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| pass | 197 | -0.0036 | -0.0819 | 0.4365 | -0.5055 | 0.0316 |
| caution | 0 | n/a | n/a | n/a | n/a | n/a |

### Fixed-k sensitivity (option-proxy return)

| k | part | n | mean | se (month) | skipped |
| --- | --- | --- | --- | --- | --- |
| vix_scaled | selection | 197 | -0.0036 | 0.0316 | 0 |
| vix_scaled | heldout | 0 | n/a | n/a | 0 |
| k=1.0 | selection | 197 | -0.0052 | 0.0326 | 0 |
| k=1.0 | heldout | 0 | n/a | n/a | 0 |
| k=1.2 | selection | 197 | -0.0179 | 0.0281 | 0 |
| k=1.2 | heldout | 0 | n/a | n/a | 0 |
| k=1.4 | selection | 197 | -0.0250 | 0.0250 | 0 |
| k=1.4 | heldout | 0 | n/a | n/a | 0 |

### VIX context

VIX-percentile tercile cuts (selection only): [15.079365,61.111111]. modelled IV derives from realised vol; no variance risk premium.

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| tercile low | 66 | 0.0164 | -0.0864 | 0.4545 | -0.6388 | 0.0599 |
| tercile mid | 65 | 0.0334 | -0.0125 | 0.4923 | -0.5218 | 0.0534 |
| tercile high | 66 | -0.0601 | -0.1441 | 0.3636 | -0.4232 | 0.0491 |
| vix9d_over_vix backwardation | 51 | 0.0509 | -0.0819 | 0.4706 | -0.4406 | 0.0688 |
| vix9d_over_vix contango | 146 | -0.0227 | -0.0821 | 0.4247 | -0.5574 | 0.0349 |
| vix_over_vix3m backwardation | 9 | -0.0056 | -0.2351 | 0.4444 | -0.4824 | 0.2655 |
| vix_over_vix3m contango | 188 | -0.0036 | -0.0805 | 0.4362 | -0.5150 | 0.0314 |
| modelled IV gate none | 197 | -0.0036 | -0.0819 | 0.4365 | -0.5055 | 0.0316 |

Modelled IV gate thresholds {"caution_max":null,"max_iv_abs":70.0,"pass_max":null}; shares {"none":1.0}; share over max_iv_abs 0.0000.

### Shortlist cap (top-10 vs rank 11-20 vs top-20)

candidate dates 63; dates with >= 20 candidates 0; ranking score renormalised. live scan ranks on the composite score; the live top-10 can differ.

| part | comparison | n a | n b | diff of means | se (date-clustered) | thin |
| --- | --- | --- | --- | --- | --- | --- |
| selection | top10_vs_rank11_20 | 0 | 0 | n/a | n/a | True |
| selection | top10_vs_top20 | 0 | 0 | n/a | n/a | True |
| heldout | top10_vs_rank11_20 | 0 | 0 | n/a | n/a | True |
| heldout | top10_vs_top20 | 0 | 0 | n/a | n/a | True |

## Intraday|Bullish

### Ablation (one gate dropped; renormalised score, then composite)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| baseline (all entries) | 378 | 0.1105 | 0.1195 | 0.5317 | -1.2918 | 0.0552 |
| renormalised / all_gates (194 cand.) | 194 | 0.1567 | 0.1729 | 0.5515 | -1.3083 | 0.0808 |
| renormalised / no_score_gate (378 cand.) | 378 | 0.1105 | 0.1195 | 0.5317 | -1.2918 | 0.0552 |
| renormalised / no_trend_gate (194 cand.) | 194 | 0.1567 | 0.1729 | 0.5515 | -1.3083 | 0.0808 |
| renormalised / no_gates (378 cand.) | 378 | 0.1105 | 0.1195 | 0.5317 | -1.2918 | 0.0552 |
| composite / all_gates (246 cand.) | 246 | 0.1508 | 0.1750 | 0.5488 | -1.2774 | 0.0650 |
| composite / no_score_gate (378 cand.) | 378 | 0.1105 | 0.1195 | 0.5317 | -1.2918 | 0.0552 |
| composite / no_trend_gate (246 cand.) | 246 | 0.1508 | 0.1750 | 0.5488 | -1.2774 | 0.0650 |
| composite / no_gates (378 cand.) | 378 | 0.1105 | 0.1195 | 0.5317 | -1.2918 | 0.0552 |

### Held-out and selection partitions

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| heldout baseline (n entries 0) | 0 | n/a | n/a | n/a | n/a | n/a |
| heldout candidates | 0 | n/a | n/a | n/a | n/a | n/a |
| other baseline (n entries 0) | 0 | n/a | n/a | n/a | n/a | n/a |
| other candidates | 0 | n/a | n/a | n/a | n/a | n/a |
| purged baseline (n entries 0) | 0 | n/a | n/a | n/a | n/a | n/a |
| purged candidates | 0 | n/a | n/a | n/a | n/a | n/a |
| selection baseline (n entries 378) | 378 | 0.1105 | 0.1195 | 0.5317 | -1.2918 | 0.0552 |
| selection candidates | 194 | 0.1567 | 0.1729 | 0.5515 | -1.3083 | 0.0808 |

### Option proxy (default parameters)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| all_entries | 378 | 0.0738 | -0.0078 | 0.4841 | -0.4635 | 0.0272 |
| candidates | 194 | 0.0889 | 0.0021 | 0.5000 | -0.4569 | 0.0322 |
| selection | 194 | 0.0889 | 0.0021 | 0.5000 | -0.4569 | 0.0322 |
| heldout | 0 | n/a | n/a | n/a | n/a | n/a |

### Sweeps (selection / held-out / plateau)

#### atr

current 1.5/2; k comparisons 11; selection z 2.87; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 1/2 | 194 | 0.0015 | 0.0073 | 0 | n/a | n/a |
| 1/2.5 | 194 | 0.0061 | 0.0087 | 0 | n/a | n/a |
| 1/3 | 194 | 0.0139 | 0.0112 | 0 | n/a | n/a |
| 1/4 | 194 | 0.0185 | 0.0129 | 0 | n/a | n/a |
| 1.5/2 (current) | 194 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 1.5/2.5 | 194 | 0.0046 | 0.0043 | 0 | n/a | n/a |
| 1.5/3 | 194 | 0.0124 | 0.0079 | 0 | n/a | n/a |
| 1.5/4 | 194 | 0.0170 | 0.0101 | 0 | n/a | n/a |
| 2/2 | 194 | -0.0011 | 0.0029 | 0 | n/a | n/a |
| 2/2.5 | 194 | 0.0035 | 0.0047 | 0 | n/a | n/a |
| 2/3 | 194 | 0.0113 | 0.0080 | 0 | n/a | n/a |
| 2/4 | 194 | 0.0159 | 0.0101 | 0 | n/a | n/a |

Winner 1/4; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.87 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### dte

current 23; k comparisons 3; selection z 2.43; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 23 (current) | 194 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 30 | 194 | -0.0100 | 0.0038 | 0 | n/a | n/a |
| 45 | 194 | -0.0224 | 0.0086 | 0 | n/a | n/a |
| 58 | 194 | -0.0286 | 0.0111 | 0 | n/a | n/a |

Winner None; plateau ok None (edge None; outer neighbours: none); verdict: no evidence to change; reasons: no point beats the current value on the selection set.

#### score_floor_composite

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score composite.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 327 | 0.0022 | 0.0180 | 0 | n/a | n/a |
| 45 (current) | 246 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 55 | 189 | 0.0006 | 0.0173 | 0 | n/a | n/a |
| 65 | 106 | -0.0143 | 0.0368 | 0 | n/a | n/a |

Winner 35; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.43 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### score_floor_renormalised

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 247 | -0.0084 | 0.0149 | 0 | n/a | n/a |
| 45 (current) | 194 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 55 | 186 | -0.0067 | 0.0086 | 0 | n/a | n/a |
| 65 | 63 | -0.0363 | 0.0459 | 0 | n/a | n/a |

Winner None; plateau ok None (edge None; outer neighbours: none); verdict: no evidence to change; reasons: no point beats the current value on the selection set.

#### target_delta

current 0.5; k comparisons 6; selection z 2.67; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0.2 | 194 | 0.0793 | 0.0298 | 0 | n/a | n/a |
| 0.3 | 194 | 0.0418 | 0.0160 | 0 | n/a | n/a |
| 0.4 | 194 | 0.0177 | 0.0068 | 0 | n/a | n/a |
| 0.5 (current) | 194 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 0.6 | 194 | -0.0143 | 0.0055 | 0 | n/a | n/a |
| 0.7 | 194 | -0.0268 | 0.0102 | 0 | n/a | n/a |
| 0.8 | 194 | -0.0384 | 0.0144 | 0 | n/a | n/a |

Winner 0.2; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.67 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### trend_floor

current 0; k comparisons 5; selection z 2.61; paired False; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 (current) | 194 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 20 | 194 | 0.0000 | 0.0000 | 0 | n/a | n/a |
| 30 | 194 | 0.0000 | 0.0000 | 0 | n/a | n/a |
| 40 | 184 | -0.0081 | 0.0095 | 0 | n/a | n/a |
| 50 | 184 | -0.0081 | 0.0095 | 0 | n/a | n/a |
| 60 | 183 | -0.0079 | 0.0095 | 0 | n/a | n/a |

Winner None; plateau ok None (edge None; outer neighbours: none); verdict: no evidence to change; reasons: no point beats the current value on the selection set.

#### trend_floor_underlying

current 0; k comparisons 5; selection z 2.61; paired False; iv_modelled False; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 (current) | 194 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 20 | 194 | 0.0000 | 0.0000 | 0 | n/a | n/a |
| 30 | 194 | 0.0000 | 0.0000 | 0 | n/a | n/a |
| 40 | 184 | -0.0129 | 0.0182 | 0 | n/a | n/a |
| 50 | 184 | -0.0129 | 0.0182 | 0 | n/a | n/a |
| 60 | 183 | -0.0150 | 0.0182 | 0 | n/a | n/a |

Winner None; plateau ok None (edge None; outer neighbours: none); verdict: no evidence to change; reasons: no point beats the current value on the selection set.

### Stop-premium report

threshold 0.8; distribution {"mean":0.47768,"n":194,"p10":0.343644,"p25":0.408856,"p50":0.469848,"p75":0.553027,"p90":0.619423}; share passing {"0.6":0.850515,"0.7":0.994845,"0.8":1.0}

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| pass | 194 | 0.0889 | 0.0021 | 0.5000 | -0.4569 | 0.0322 |
| caution | 0 | n/a | n/a | n/a | n/a | n/a |

### Fixed-k sensitivity (option-proxy return)

| k | part | n | mean | se (month) | skipped |
| --- | --- | --- | --- | --- | --- |
| vix_scaled | selection | 194 | 0.0889 | 0.0322 | 0 |
| vix_scaled | heldout | 0 | n/a | n/a | 0 |
| k=1.0 | selection | 194 | 0.1024 | 0.0355 | 0 |
| k=1.0 | heldout | 0 | n/a | n/a | 0 |
| k=1.2 | selection | 194 | 0.0720 | 0.0304 | 0 |
| k=1.2 | heldout | 0 | n/a | n/a | 0 |
| k=1.4 | selection | 194 | 0.0523 | 0.0270 | 0 |
| k=1.4 | heldout | 0 | n/a | n/a | 0 |

### VIX context

VIX-percentile tercile cuts (selection only): [17.195767,66.666667]. modelled IV derives from realised vol; no variance risk premium.

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| tercile low | 65 | 0.0402 | -0.0009 | 0.4923 | -0.4804 | 0.0407 |
| tercile mid | 68 | 0.1446 | -0.0055 | 0.4853 | -0.4488 | 0.0545 |
| tercile high | 61 | 0.0786 | 0.0123 | 0.5246 | -0.3910 | 0.0652 |
| vix9d_over_vix backwardation | 54 | 0.0319 | -0.0712 | 0.4259 | -0.4926 | 0.0740 |
| vix9d_over_vix contango | 140 | 0.1108 | 0.0509 | 0.5286 | -0.4174 | 0.0322 |
| vix_over_vix3m backwardation | 11 | 0.0283 | -0.0439 | 0.4545 | -0.4166 | 0.2164 |
| vix_over_vix3m contango | 183 | 0.0925 | 0.0123 | 0.5027 | -0.4596 | 0.0323 |
| modelled IV gate none | 194 | 0.0889 | 0.0021 | 0.5000 | -0.4569 | 0.0322 |

Modelled IV gate thresholds {"caution_max":null,"max_iv_abs":70.0,"pass_max":null}; shares {"none":1.0}; share over max_iv_abs 0.0000.

### Shortlist cap (top-10 vs rank 11-20 vs top-20)

candidate dates 62; dates with >= 20 candidates 0; ranking score renormalised. live scan ranks on the composite score; the live top-10 can differ.

| part | comparison | n a | n b | diff of means | se (date-clustered) | thin |
| --- | --- | --- | --- | --- | --- | --- |
| selection | top10_vs_rank11_20 | 0 | 0 | n/a | n/a | True |
| selection | top10_vs_top20 | 0 | 0 | n/a | n/a | True |
| heldout | top10_vs_rank11_20 | 0 | 0 | n/a | n/a | True |
| heldout | top10_vs_top20 | 0 | 0 | n/a | n/a | True |

## SemiAnnual|Bearish

### Ablation (one gate dropped; renormalised score, then composite)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| baseline (all entries) | 90 | -1.4140 | -1.5670 | 0.4111 | -9.7548 | 0.8347 |
| renormalised / all_gates (32 cand.) | 32 | -1.8034 | -1.7105 | 0.4062 | -11.6364 | 1.4360 |
| renormalised / no_score_gate (44 cand.) | 44 | -1.6374 | -2.1883 | 0.3864 | -8.9994 | 1.0870 |
| renormalised / no_trend_gate (34 cand.) | 34 | -1.6723 | -1.6058 | 0.4412 | -11.0808 | 1.3373 |
| renormalised / no_gates (90 cand.) | 90 | -1.4140 | -1.5670 | 0.4111 | -9.7548 | 0.8347 |
| composite / all_gates (40 cand.) | 40 | -1.9849 | -2.1883 | 0.3750 | -9.4141 | 1.2169 |
| composite / no_score_gate (44 cand.) | 44 | -1.6374 | -2.1883 | 0.3864 | -8.9994 | 1.0870 |
| composite / no_trend_gate (49 cand.) | 49 | -2.3120 | -1.6598 | 0.4082 | -11.9685 | 1.1786 |
| composite / no_gates (90 cand.) | 90 | -1.4140 | -1.5670 | 0.4111 | -9.7548 | 0.8347 |

### Held-out and selection partitions

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| heldout baseline (n entries 0) | 0 | n/a | n/a | n/a | n/a | n/a |
| heldout candidates | 0 | n/a | n/a | n/a | n/a | n/a |
| other baseline (n entries 0) | 0 | n/a | n/a | n/a | n/a | n/a |
| other candidates | 0 | n/a | n/a | n/a | n/a | n/a |
| purged baseline (n entries 0) | 0 | n/a | n/a | n/a | n/a | n/a |
| purged candidates | 0 | n/a | n/a | n/a | n/a | n/a |
| selection baseline (n entries 90) | 90 | -1.4140 | -1.5670 | 0.4111 | -9.7548 | 0.8347 |
| selection candidates | 32 | -1.8034 | -1.7105 | 0.4062 | -11.6364 | 1.4360 |

### Option proxy (default parameters)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| all_entries | 90 | 0.0013 | -0.1259 | 0.3889 | -0.2804 | 0.0361 |
| candidates | 32 | -0.0249 | -0.1947 | 0.3750 | -0.2848 | 0.0509 |
| selection | 32 | -0.0249 | -0.1947 | 0.3750 | -0.2848 | 0.0509 |
| heldout | 0 | n/a | n/a | n/a | n/a | n/a |

### Sweeps (selection / held-out / plateau)

#### atr

current 1.5/2.5; k comparisons 11; selection z 2.87; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 1/2 | 32 | 0.0223 | 0.0232 | 0 | n/a | n/a |
| 1/2.5 | 32 | 0.0269 | 0.0187 | 0 | n/a | n/a |
| 1/3 | 32 | 0.0472 | 0.0205 | 0 | n/a | n/a |
| 1/4 | 32 | 0.0796 | 0.0371 | 0 | n/a | n/a |
| 1.5/2 | 32 | 0.0203 | 0.0233 | 0 | n/a | n/a |
| 1.5/2.5 (current) | 32 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 1.5/3 | 32 | 0.0203 | 0.0085 | 0 | n/a | n/a |
| 1.5/4 | 32 | 0.0378 | 0.0379 | 0 | n/a | n/a |
| 2/2 | 32 | 0.0120 | 0.0291 | 0 | n/a | n/a |
| 2/2.5 | 32 | -0.0027 | 0.0376 | 0 | n/a | n/a |
| 2/3 | 32 | 0.0234 | 0.0455 | 0 | n/a | n/a |
| 2/4 | 32 | 0.0479 | 0.0729 | 0 | n/a | n/a |

Winner 1/4; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.87 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### dte_multiplier

current 2; k comparisons 2; selection z 2.28; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 1.5 | 32 | -0.0067 | 0.0091 | 0 | n/a | n/a |
| 2 (current) | 32 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 3 | 32 | 0.0069 | 0.0100 | 0 | n/a | n/a |

Winner 3; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.28 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### score_floor_composite

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score composite.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 44 | 0.0068 | 0.0072 | 0 | n/a | n/a |
| 45 (current) | 40 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 55 | 32 | 0.0323 | 0.0186 | 0 | n/a | n/a |
| 65 | 7 | 0.1203 | 0.1062 | 0 | n/a | n/a |

Winner 65; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.43 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### score_floor_renormalised

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 37 | -0.0176 | 0.0137 | 0 | n/a | n/a |
| 45 (current) | 32 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 55 | 19 | 0.0418 | 0.0550 | 0 | n/a | n/a |
| 65 | 0 | n/a | n/a | 0 | n/a | n/a |

Winner 55; plateau ok False (edge False; outer neighbours: 65 diff n/a ok False); verdict: no evidence to change; reasons: selection diff below 2.43 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### target_delta

current 0.5; k comparisons 6; selection z 2.67; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0.2 | 32 | -0.0055 | 0.0499 | 0 | n/a | n/a |
| 0.3 | 32 | -0.0071 | 0.0274 | 0 | n/a | n/a |
| 0.4 | 32 | -0.0042 | 0.0119 | 0 | n/a | n/a |
| 0.5 (current) | 32 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 0.6 | 32 | 0.0046 | 0.0096 | 0 | n/a | n/a |
| 0.7 | 32 | 0.0091 | 0.0178 | 0 | n/a | n/a |
| 0.8 | 32 | 0.0135 | 0.0251 | 0 | n/a | n/a |

Winner 0.8; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.67 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### trend_floor

current 40; k comparisons 5; selection z 2.61; paired False; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 34 | -0.0058 | 0.0062 | 0 | n/a | n/a |
| 20 | 34 | -0.0058 | 0.0062 | 0 | n/a | n/a |
| 30 | 34 | -0.0058 | 0.0062 | 0 | n/a | n/a |
| 40 (current) | 32 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 50 | 29 | 0.0054 | 0.0143 | 0 | n/a | n/a |
| 60 | 24 | 0.0018 | 0.0289 | 0 | n/a | n/a |

Winner 50; plateau ok True (edge False; outer neighbours: 60 diff 0.0018 ok True); verdict: no evidence to change; reasons: selection diff below 2.61 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### trend_floor_underlying

current 40; k comparisons 5; selection z 2.61; paired False; iv_modelled False; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 34 | 0.1311 | 0.1300 | 0 | n/a | n/a |
| 20 | 34 | 0.1311 | 0.1300 | 0 | n/a | n/a |
| 30 | 34 | 0.1311 | 0.1300 | 0 | n/a | n/a |
| 40 (current) | 32 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 50 | 29 | 0.7651 | 0.6258 | 0 | n/a | n/a |
| 60 | 24 | 0.0444 | 0.9226 | 0 | n/a | n/a |

Winner 50; plateau ok False (edge False; outer neighbours: 60 diff 0.0444 ok False); verdict: no evidence to change; reasons: selection diff below 2.61 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

### Stop-premium report

threshold 0.6; distribution {"mean":0.181303,"n":32,"p10":0.126526,"p25":0.144225,"p50":0.178459,"p75":0.223686,"p90":0.261333}; share passing {"0.6":1.0,"0.7":1.0,"0.8":1.0}

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| pass | 32 | -0.0249 | -0.1947 | 0.3750 | -0.2848 | 0.0509 |
| caution | 0 | n/a | n/a | n/a | n/a | n/a |

### Fixed-k sensitivity (option-proxy return)

| k | part | n | mean | se (month) | skipped |
| --- | --- | --- | --- | --- | --- |
| vix_scaled | selection | 32 | -0.0249 | 0.0509 | 0 |
| vix_scaled | heldout | 0 | n/a | n/a | 0 |
| k=1.0 | selection | 32 | -0.0401 | 0.0490 | 0 |
| k=1.0 | heldout | 0 | n/a | n/a | 0 |
| k=1.2 | selection | 32 | -0.0416 | 0.0424 | 0 |
| k=1.2 | heldout | 0 | n/a | n/a | 0 |
| k=1.4 | selection | 32 | -0.0417 | 0.0379 | 0 |
| k=1.4 | heldout | 0 | n/a | n/a | 0 |

### VIX context

VIX-percentile tercile cuts (selection only): [5.952381,58.994709]. modelled IV derives from realised vol; no variance risk premium.

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| tercile low | 11 | -0.0251 | -0.2364 | 0.2727 | -0.2631 | 0.1215 |
| tercile mid | 10 | -0.0282 | -0.2363 | 0.4000 | -0.3054 | 0.1020 |
| tercile high | 11 | -0.0218 | -0.1278 | 0.4545 | -0.2555 | 0.0540 |
| vix9d_over_vix backwardation | 11 | -0.1442 | -0.2069 | 0.1818 | -0.2914 | 0.0666 |
| vix9d_over_vix contango | 21 | 0.0376 | -0.1006 | 0.4762 | -0.2606 | 0.0633 |
| vix_over_vix3m backwardation | 2 | -0.1955 | -0.1955 | 0.0000 | -0.2046 | n/a |
| vix_over_vix3m contango | 30 | -0.0136 | -0.1921 | 0.4000 | -0.2866 | 0.0532 |
| modelled IV gate pass | 31 | -0.0198 | -0.2053 | 0.3871 | -0.2860 | 0.0516 |
| modelled IV gate caution | 1 | -0.1841 | -0.1841 | 0.0000 | -0.1841 | n/a |
| modelled IV gate reject | 0 | n/a | n/a | n/a | n/a | n/a |

Modelled IV gate thresholds {"caution_max":65,"max_iv_abs":70.0,"pass_max":44}; shares {"caution":0.03125,"pass":0.96875,"reject":0.0}; share over max_iv_abs 0.0000.

### Shortlist cap (top-10 vs rank 11-20 vs top-20)

candidate dates 14; dates with >= 20 candidates 0; ranking score renormalised. live scan ranks on the composite score; the live top-10 can differ.

| part | comparison | n a | n b | diff of means | se (date-clustered) | thin |
| --- | --- | --- | --- | --- | --- | --- |
| selection | top10_vs_rank11_20 | 0 | 0 | n/a | n/a | True |
| selection | top10_vs_top20 | 0 | 0 | n/a | n/a | True |
| heldout | top10_vs_rank11_20 | 0 | 0 | n/a | n/a | True |
| heldout | top10_vs_top20 | 0 | 0 | n/a | n/a | True |

## SemiAnnual|Bullish

### Ablation (one gate dropped; renormalised score, then composite)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| baseline (all entries) | 90 | 1.4140 | 1.5670 | 0.5889 | -7.9778 | 0.8347 |
| renormalised / all_gates (52 cand.) | 52 | 1.4989 | 1.3240 | 0.5769 | -7.8044 | 1.0664 |
| renormalised / no_score_gate (66 cand.) | 66 | 1.3319 | 1.5614 | 0.5909 | -7.9795 | 0.9738 |
| renormalised / no_trend_gate (53 cand.) | 53 | 1.5337 | 1.5407 | 0.5849 | -7.6906 | 1.0534 |
| renormalised / no_gates (90 cand.) | 90 | 1.4140 | 1.5670 | 0.5889 | -7.9778 | 0.8347 |
| composite / all_gates (62 cand.) | 62 | 1.3027 | 1.5614 | 0.5968 | -7.9715 | 0.9503 |
| composite / no_score_gate (66 cand.) | 66 | 1.3319 | 1.5614 | 0.5909 | -7.9795 | 0.9738 |
| composite / no_trend_gate (66 cand.) | 66 | 1.1492 | 1.5614 | 0.5909 | -7.9795 | 0.8672 |
| composite / no_gates (90 cand.) | 90 | 1.4140 | 1.5670 | 0.5889 | -7.9778 | 0.8347 |

### Held-out and selection partitions

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| heldout baseline (n entries 0) | 0 | n/a | n/a | n/a | n/a | n/a |
| heldout candidates | 0 | n/a | n/a | n/a | n/a | n/a |
| other baseline (n entries 0) | 0 | n/a | n/a | n/a | n/a | n/a |
| other candidates | 0 | n/a | n/a | n/a | n/a | n/a |
| purged baseline (n entries 0) | 0 | n/a | n/a | n/a | n/a | n/a |
| purged candidates | 0 | n/a | n/a | n/a | n/a | n/a |
| selection baseline (n entries 90) | 90 | 1.4140 | 1.5670 | 0.5889 | -7.9778 | 0.8347 |
| selection candidates | 52 | 1.4989 | 1.3240 | 0.5769 | -7.8044 | 1.0664 |

### Option proxy (default parameters)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| all_entries | 90 | -0.0027 | -0.1237 | 0.4333 | -0.3809 | 0.0505 |
| candidates | 52 | -0.0494 | -0.1731 | 0.3654 | -0.3770 | 0.0592 |
| selection | 52 | -0.0494 | -0.1731 | 0.3654 | -0.3770 | 0.0592 |
| heldout | 0 | n/a | n/a | n/a | n/a | n/a |

### Sweeps (selection / held-out / plateau)

#### atr

current 1.5/2.5; k comparisons 11; selection z 2.87; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 1/2 | 52 | 0.0379 | 0.0391 | 0 | n/a | n/a |
| 1/2.5 | 52 | -0.0086 | 0.0257 | 0 | n/a | n/a |
| 1/3 | 52 | -0.0070 | 0.0264 | 0 | n/a | n/a |
| 1/4 | 52 | 0.0269 | 0.0307 | 0 | n/a | n/a |
| 1.5/2 | 52 | 0.0455 | 0.0240 | 0 | n/a | n/a |
| 1.5/2.5 (current) | 52 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 1.5/3 | 52 | -0.0238 | 0.0243 | 0 | n/a | n/a |
| 1.5/4 | 52 | 0.0150 | 0.0341 | 0 | n/a | n/a |
| 2/2 | 52 | 0.0536 | 0.0414 | 0 | n/a | n/a |
| 2/2.5 | 52 | -0.0143 | 0.0309 | 0 | n/a | n/a |
| 2/3 | 52 | -0.0255 | 0.0431 | 0 | n/a | n/a |
| 2/4 | 52 | 0.0250 | 0.0552 | 0 | n/a | n/a |

Winner 2/2; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.87 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### dte_multiplier

current 2; k comparisons 2; selection z 2.28; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 1.5 | 52 | -0.0100 | 0.0062 | 0 | n/a | n/a |
| 2 (current) | 52 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 3 | 52 | 0.0111 | 0.0074 | 0 | n/a | n/a |

Winner 3; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.28 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### score_floor_composite

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score composite.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 66 | 0.0182 | 0.0122 | 0 | n/a | n/a |
| 45 (current) | 62 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 55 | 52 | -0.0298 | 0.0195 | 0 | n/a | n/a |
| 65 | 21 | 0.0276 | 0.0523 | 0 | n/a | n/a |

Winner 65; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.43 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### score_floor_renormalised

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 60 | 0.0180 | 0.0175 | 0 | n/a | n/a |
| 45 (current) | 52 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 55 | 42 | -0.0052 | 0.0238 | 0 | n/a | n/a |
| 65 | 5 | 0.0752 | 0.1082 | 0 | n/a | n/a |

Winner 65; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.43 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### target_delta

current 0.5; k comparisons 6; selection z 2.67; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0.2 | 52 | -0.0031 | 0.0557 | 0 | n/a | n/a |
| 0.3 | 52 | -0.0081 | 0.0310 | 0 | n/a | n/a |
| 0.4 | 52 | -0.0056 | 0.0136 | 0 | n/a | n/a |
| 0.5 (current) | 52 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 0.6 | 52 | 0.0069 | 0.0114 | 0 | n/a | n/a |
| 0.7 | 52 | 0.0143 | 0.0212 | 0 | n/a | n/a |
| 0.8 | 52 | 0.0218 | 0.0300 | 0 | n/a | n/a |

Winner 0.8; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.67 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### trend_floor

current 40; k comparisons 5; selection z 2.61; paired False; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 53 | 0.0053 | 0.0055 | 0 | n/a | n/a |
| 20 | 52 | 0.0000 | 0.0000 | 0 | n/a | n/a |
| 30 | 52 | 0.0000 | 0.0000 | 0 | n/a | n/a |
| 40 (current) | 52 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 50 | 50 | -0.0044 | 0.0112 | 0 | n/a | n/a |
| 60 | 47 | -0.0024 | 0.0104 | 0 | n/a | n/a |

Winner 0; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.61 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### trend_floor_underlying

current 40; k comparisons 5; selection z 2.61; paired False; iv_modelled False; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 53 | 0.0348 | 0.0379 | 0 | n/a | n/a |
| 20 | 52 | 0.0000 | 0.0000 | 0 | n/a | n/a |
| 30 | 52 | 0.0000 | 0.0000 | 0 | n/a | n/a |
| 40 (current) | 52 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 50 | 50 | -0.0427 | 0.2527 | 0 | n/a | n/a |
| 60 | 47 | -0.6216 | 0.5344 | 0 | n/a | n/a |

Winner 0; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.61 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

### Stop-premium report

threshold 0.6; distribution {"mean":0.209592,"n":52,"p10":0.134108,"p25":0.173444,"p50":0.195773,"p75":0.256972,"p90":0.276303}; share passing {"0.6":1.0,"0.7":1.0,"0.8":1.0}

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| pass | 52 | -0.0494 | -0.1731 | 0.3654 | -0.3770 | 0.0592 |
| caution | 0 | n/a | n/a | n/a | n/a | n/a |

### Fixed-k sensitivity (option-proxy return)

| k | part | n | mean | se (month) | skipped |
| --- | --- | --- | --- | --- | --- |
| vix_scaled | selection | 52 | -0.0494 | 0.0592 | 0 |
| vix_scaled | heldout | 0 | n/a | n/a | 0 |
| k=1.0 | selection | 52 | -0.0351 | 0.0585 | 0 |
| k=1.0 | heldout | 0 | n/a | n/a | 0 |
| k=1.2 | selection | 52 | -0.0396 | 0.0531 | 0 |
| k=1.2 | heldout | 0 | n/a | n/a | 0 |
| k=1.4 | selection | 52 | -0.0420 | 0.0497 | 0 |
| k=1.4 | heldout | 0 | n/a | n/a | 0 |

### VIX context

VIX-percentile tercile cuts (selection only): [9.126984,57.936508]. modelled IV derives from realised vol; no variance risk premium.

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| tercile low | 20 | -0.0332 | -0.2365 | 0.3000 | -0.3124 | 0.0766 |
| tercile mid | 16 | -0.2088 | -0.2793 | 0.2500 | -0.5067 | 0.0813 |
| tercile high | 16 | 0.0897 | 0.0413 | 0.5625 | -0.2460 | 0.1261 |
| vix9d_over_vix backwardation | 18 | -0.1552 | -0.0941 | 0.2778 | -0.4321 | 0.0268 |
| vix9d_over_vix contango | 34 | 0.0066 | -0.2070 | 0.4118 | -0.3376 | 0.0860 |
| vix_over_vix3m backwardation | 4 | -0.1303 | -0.0340 | 0.2500 | -0.4048 | n/a |
| vix_over_vix3m contango | 48 | -0.0427 | -0.1940 | 0.3750 | -0.3647 | 0.0640 |
| modelled IV gate pass | 51 | -0.0494 | -0.1849 | 0.3725 | -0.3791 | 0.0603 |
| modelled IV gate caution | 1 | -0.0521 | -0.0521 | 0.0000 | -0.0521 | n/a |
| modelled IV gate reject | 0 | n/a | n/a | n/a | n/a | n/a |

Modelled IV gate thresholds {"caution_max":65,"max_iv_abs":70.0,"pass_max":44}; shares {"caution":0.019231,"pass":0.980769,"reject":0.0}; share over max_iv_abs 0.0000.

### Shortlist cap (top-10 vs rank 11-20 vs top-20)

candidate dates 15; dates with >= 20 candidates 0; ranking score renormalised. live scan ranks on the composite score; the live top-10 can differ.

| part | comparison | n a | n b | diff of means | se (date-clustered) | thin |
| --- | --- | --- | --- | --- | --- | --- |
| selection | top10_vs_rank11_20 | 0 | 0 | n/a | n/a | True |
| selection | top10_vs_top20 | 0 | 0 | n/a | n/a | True |
| heldout | top10_vs_rank11_20 | 0 | 0 | n/a | n/a | True |
| heldout | top10_vs_top20 | 0 | 0 | n/a | n/a | True |

## Swing|Bearish

### Ablation (one gate dropped; renormalised score, then composite)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| baseline (all entries) | 186 | -0.2572 | -0.2235 | 0.4677 | -3.6278 | 0.1958 |
| renormalised / all_gates (64 cand.) | 64 | -0.4343 | -0.4428 | 0.4219 | -3.6510 | 0.3411 |
| renormalised / no_score_gate (155 cand.) | 155 | -0.2695 | -0.2922 | 0.4774 | -3.6419 | 0.2315 |
| renormalised / no_trend_gate (64 cand.) | 64 | -0.4343 | -0.4428 | 0.4219 | -3.6510 | 0.3411 |
| renormalised / no_gates (186 cand.) | 186 | -0.2572 | -0.2235 | 0.4677 | -3.6278 | 0.1958 |
| composite / all_gates (106 cand.) | 106 | -0.1568 | -0.0500 | 0.5000 | -3.2830 | 0.2435 |
| composite / no_score_gate (155 cand.) | 155 | -0.2695 | -0.2922 | 0.4774 | -3.6419 | 0.2315 |
| composite / no_trend_gate (107 cand.) | 107 | -0.1481 | 0.0309 | 0.5047 | -3.2391 | 0.2413 |
| composite / no_gates (186 cand.) | 186 | -0.2572 | -0.2235 | 0.4677 | -3.6278 | 0.1958 |

### Held-out and selection partitions

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| heldout baseline (n entries 0) | 0 | n/a | n/a | n/a | n/a | n/a |
| heldout candidates | 0 | n/a | n/a | n/a | n/a | n/a |
| other baseline (n entries 0) | 0 | n/a | n/a | n/a | n/a | n/a |
| other candidates | 0 | n/a | n/a | n/a | n/a | n/a |
| purged baseline (n entries 0) | 0 | n/a | n/a | n/a | n/a | n/a |
| purged candidates | 0 | n/a | n/a | n/a | n/a | n/a |
| selection baseline (n entries 186) | 186 | -0.2572 | -0.2235 | 0.4677 | -3.6278 | 0.1958 |
| selection candidates | 64 | -0.4343 | -0.4428 | 0.4219 | -3.6510 | 0.3411 |

### Option proxy (default parameters)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| all_entries | 186 | 0.0170 | -0.2833 | 0.3548 | -0.5281 | 0.0566 |
| candidates | 64 | -0.0008 | -0.3318 | 0.3281 | -0.5369 | 0.0923 |
| selection | 64 | -0.0008 | -0.3318 | 0.3281 | -0.5369 | 0.0923 |
| heldout | 0 | n/a | n/a | n/a | n/a | n/a |

### Sweeps (selection / held-out / plateau)

#### atr

current 1.5/3; k comparisons 11; selection z 2.87; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 1/2 | 64 | 0.0181 | 0.0432 | 0 | n/a | n/a |
| 1/2.5 | 64 | 0.0641 | 0.0298 | 0 | n/a | n/a |
| 1/3 | 64 | 0.0279 | 0.0243 | 0 | n/a | n/a |
| 1/4 | 64 | 0.0294 | 0.0314 | 0 | n/a | n/a |
| 1.5/2 | 64 | 0.0273 | 0.0449 | 0 | n/a | n/a |
| 1.5/2.5 | 64 | 0.0526 | 0.0364 | 0 | n/a | n/a |
| 1.5/3 (current) | 64 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 1.5/4 | 64 | 0.0015 | 0.0287 | 0 | n/a | n/a |
| 2/2 | 64 | 0.1029 | 0.0684 | 0 | n/a | n/a |
| 2/2.5 | 64 | 0.0911 | 0.0569 | 0 | n/a | n/a |
| 2/3 | 64 | 0.0435 | 0.0586 | 0 | n/a | n/a |
| 2/4 | 64 | 0.0439 | 0.0520 | 0 | n/a | n/a |

Winner 2/2; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.87 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### dte

current 36; k comparisons 3; selection z 2.43; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 36 (current) | 64 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 45 | 64 | 0.0120 | 0.0113 | 0 | n/a | n/a |
| 60 | 64 | 0.0239 | 0.0237 | 0 | n/a | n/a |
| 71 | 64 | 0.0294 | 0.0300 | 0 | n/a | n/a |

Winner 71; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.43 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### score_floor_composite

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score composite.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 135 | -0.0171 | 0.0308 | 0 | n/a | n/a |
| 45 (current) | 106 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 55 | 57 | -0.0022 | 0.0459 | 0 | n/a | n/a |
| 65 | 6 | -0.4149 | 0.0759 | 0 | n/a | n/a |

Winner None; plateau ok None (edge None; outer neighbours: none); verdict: no evidence to change; reasons: no point beats the current value on the selection set.

#### score_floor_renormalised

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 102 | 0.0453 | 0.0434 | 0 | n/a | n/a |
| 45 (current) | 64 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 55 | 42 | 0.0047 | 0.0630 | 0 | n/a | n/a |
| 65 | 2 | -0.4805 | 0.0963 | 0 | n/a | n/a |

Winner 35; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.43 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### target_delta

current 0.5; k comparisons 6; selection z 2.67; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0.2 | 64 | 0.0927 | 0.0840 | 0 | n/a | n/a |
| 0.3 | 64 | 0.0409 | 0.0442 | 0 | n/a | n/a |
| 0.4 | 64 | 0.0147 | 0.0187 | 0 | n/a | n/a |
| 0.5 (current) | 64 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 0.6 | 64 | -0.0084 | 0.0150 | 0 | n/a | n/a |
| 0.7 | 64 | -0.0129 | 0.0279 | 0 | n/a | n/a |
| 0.8 | 64 | -0.0147 | 0.0398 | 0 | n/a | n/a |

Winner 0.2; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.67 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### trend_floor

current 30; k comparisons 5; selection z 2.61; paired False; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 64 | 0.0000 | 0.0000 | 0 | n/a | n/a |
| 20 | 64 | 0.0000 | 0.0000 | 0 | n/a | n/a |
| 30 (current) | 64 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 40 | 64 | 0.0000 | 0.0000 | 0 | n/a | n/a |
| 50 | 61 | -0.0098 | 0.0162 | 0 | n/a | n/a |
| 60 | 57 | -0.0234 | 0.0246 | 0 | n/a | n/a |

Winner None; plateau ok None (edge None; outer neighbours: none); verdict: no evidence to change; reasons: no point beats the current value on the selection set.

#### trend_floor_underlying

current 30; k comparisons 5; selection z 2.61; paired False; iv_modelled False; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 64 | 0.0000 | 0.0000 | 0 | n/a | n/a |
| 20 | 64 | 0.0000 | 0.0000 | 0 | n/a | n/a |
| 30 (current) | 64 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 40 | 64 | 0.0000 | 0.0000 | 0 | n/a | n/a |
| 50 | 61 | -0.0992 | 0.0585 | 0 | n/a | n/a |
| 60 | 57 | -0.1651 | 0.0666 | 0 | n/a | n/a |

Winner None; plateau ok None (edge None; outer neighbours: none); verdict: no evidence to change; reasons: no point beats the current value on the selection set.

### Stop-premium report

threshold 0.7; distribution {"mean":0.418448,"n":64,"p10":0.301322,"p25":0.340654,"p50":0.417245,"p75":0.491937,"p90":0.535728}; share passing {"0.6":0.96875,"0.7":1.0,"0.8":1.0}

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| pass | 64 | -0.0008 | -0.3318 | 0.3281 | -0.5369 | 0.0923 |
| caution | 0 | n/a | n/a | n/a | n/a | n/a |

### Fixed-k sensitivity (option-proxy return)

| k | part | n | mean | se (month) | skipped |
| --- | --- | --- | --- | --- | --- |
| vix_scaled | selection | 64 | -0.0008 | 0.0923 | 0 |
| vix_scaled | heldout | 0 | n/a | n/a | 0 |
| k=1.0 | selection | 64 | -0.0212 | 0.0857 | 0 |
| k=1.0 | heldout | 0 | n/a | n/a | 0 |
| k=1.2 | selection | 64 | -0.0471 | 0.0713 | 0 |
| k=1.2 | heldout | 0 | n/a | n/a | 0 |
| k=1.4 | selection | 64 | -0.0618 | 0.0615 | 0 |
| k=1.4 | heldout | 0 | n/a | n/a | 0 |

### VIX context

VIX-percentile tercile cuts (selection only): [12.698413,57.936508]. modelled IV derives from realised vol; no variance risk premium.

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| tercile low | 24 | -0.1286 | -0.4648 | 0.2083 | -0.5993 | 0.1715 |
| tercile mid | 19 | 0.2377 | 0.1098 | 0.5263 | -0.5239 | 0.1104 |
| tercile high | 21 | -0.0705 | -0.4127 | 0.2857 | -0.4831 | 0.1659 |
| vix9d_over_vix backwardation | 14 | -0.2956 | -0.4606 | 0.1429 | -0.5240 | 0.1065 |
| vix9d_over_vix contango | 50 | 0.0818 | -0.2448 | 0.3800 | -0.5412 | 0.1071 |
| vix_over_vix3m backwardation | 2 | -0.4606 | -0.4606 | 0.0000 | -0.4631 | n/a |
| vix_over_vix3m contango | 62 | 0.0140 | -0.3104 | 0.3387 | -0.5372 | 0.0943 |
| modelled IV gate pass | 62 | 0.0007 | -0.3318 | 0.3226 | -0.5372 | 0.0945 |
| modelled IV gate caution | 2 | -0.0488 | -0.0488 | 0.5000 | -0.3758 | 0.4087 |
| modelled IV gate reject | 0 | n/a | n/a | n/a | n/a | n/a |

Modelled IV gate thresholds {"caution_max":55,"max_iv_abs":70.0,"pass_max":34}; shares {"caution":0.03125,"pass":0.96875,"reject":0.0}; share over max_iv_abs 0.0000.

### Shortlist cap (top-10 vs rank 11-20 vs top-20)

candidate dates 26; dates with >= 20 candidates 0; ranking score renormalised. live scan ranks on the composite score; the live top-10 can differ.

| part | comparison | n a | n b | diff of means | se (date-clustered) | thin |
| --- | --- | --- | --- | --- | --- | --- |
| selection | top10_vs_rank11_20 | 0 | 0 | n/a | n/a | True |
| selection | top10_vs_top20 | 0 | 0 | n/a | n/a | True |
| heldout | top10_vs_rank11_20 | 0 | 0 | n/a | n/a | True |
| heldout | top10_vs_top20 | 0 | 0 | n/a | n/a | True |

## Swing|Bullish

### Ablation (one gate dropped; renormalised score, then composite)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| baseline (all entries) | 186 | 0.2572 | 0.2235 | 0.5323 | -2.8388 | 0.1958 |
| renormalised / all_gates (88 cand.) | 88 | 0.3174 | 0.3545 | 0.5909 | -2.7787 | 0.2708 |
| renormalised / no_score_gate (156 cand.) | 156 | 0.1776 | 0.0646 | 0.5064 | -2.9930 | 0.2326 |
| renormalised / no_trend_gate (88 cand.) | 88 | 0.3174 | 0.3545 | 0.5909 | -2.7787 | 0.2708 |
| renormalised / no_gates (186 cand.) | 186 | 0.2572 | 0.2235 | 0.5323 | -2.8388 | 0.1958 |
| composite / all_gates (120 cand.) | 120 | 0.2187 | 0.1090 | 0.5167 | -2.8884 | 0.2363 |
| composite / no_score_gate (156 cand.) | 156 | 0.1776 | 0.0646 | 0.5064 | -2.9930 | 0.2326 |
| composite / no_trend_gate (121 cand.) | 121 | 0.2214 | 0.1373 | 0.5207 | -2.8803 | 0.2336 |
| composite / no_gates (186 cand.) | 186 | 0.2572 | 0.2235 | 0.5323 | -2.8388 | 0.1958 |

### Held-out and selection partitions

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| heldout baseline (n entries 0) | 0 | n/a | n/a | n/a | n/a | n/a |
| heldout candidates | 0 | n/a | n/a | n/a | n/a | n/a |
| other baseline (n entries 0) | 0 | n/a | n/a | n/a | n/a | n/a |
| other candidates | 0 | n/a | n/a | n/a | n/a | n/a |
| purged baseline (n entries 0) | 0 | n/a | n/a | n/a | n/a | n/a |
| purged candidates | 0 | n/a | n/a | n/a | n/a | n/a |
| selection baseline (n entries 186) | 186 | 0.2572 | 0.2235 | 0.5323 | -2.8388 | 0.1958 |
| selection candidates | 88 | 0.3174 | 0.3545 | 0.5909 | -2.7787 | 0.2708 |

### Option proxy (default parameters)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| all_entries | 186 | 0.0346 | -0.2850 | 0.3656 | -0.6241 | 0.0587 |
| candidates | 88 | 0.1021 | -0.2251 | 0.3864 | -0.5837 | 0.0792 |
| selection | 88 | 0.1021 | -0.2251 | 0.3864 | -0.5837 | 0.0792 |
| heldout | 0 | n/a | n/a | n/a | n/a | n/a |

### Sweeps (selection / held-out / plateau)

#### atr

current 1.5/3; k comparisons 11; selection z 2.87; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 1/2 | 88 | -0.0675 | 0.0521 | 0 | n/a | n/a |
| 1/2.5 | 88 | -0.0870 | 0.0399 | 0 | n/a | n/a |
| 1/3 | 88 | -0.0422 | 0.0362 | 0 | n/a | n/a |
| 1/4 | 88 | -0.0609 | 0.0498 | 0 | n/a | n/a |
| 1.5/2 | 88 | -0.0284 | 0.0414 | 0 | n/a | n/a |
| 1.5/2.5 | 88 | -0.0362 | 0.0203 | 0 | n/a | n/a |
| 1.5/3 (current) | 88 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 1.5/4 | 88 | -0.0075 | 0.0311 | 0 | n/a | n/a |
| 2/2 | 88 | -0.0369 | 0.0531 | 0 | n/a | n/a |
| 2/2.5 | 88 | -0.0441 | 0.0292 | 0 | n/a | n/a |
| 2/3 | 88 | -0.0130 | 0.0230 | 0 | n/a | n/a |
| 2/4 | 88 | -0.0203 | 0.0405 | 0 | n/a | n/a |

Winner None; plateau ok None (edge None; outer neighbours: none); verdict: no evidence to change; reasons: no point beats the current value on the selection set.

#### dte

current 36; k comparisons 3; selection z 2.43; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 36 (current) | 88 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 45 | 88 | 0.0010 | 0.0096 | 0 | n/a | n/a |
| 60 | 88 | 0.0008 | 0.0199 | 0 | n/a | n/a |
| 71 | 88 | 0.0002 | 0.0250 | 0 | n/a | n/a |

Winner 45; plateau ok True (edge False; outer neighbours: 60 diff 0.0008 ok True); verdict: no evidence to change; reasons: selection diff below 2.43 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### score_floor_composite

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score composite.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 137 | 0.0142 | 0.0310 | 0 | n/a | n/a |
| 45 (current) | 120 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 55 | 77 | 0.0746 | 0.0378 | 0 | n/a | n/a |
| 65 | 11 | -0.0155 | 0.2008 | 0 | n/a | n/a |

Winner 55; plateau ok False (edge False; outer neighbours: 65 diff -0.0155 ok False); verdict: no evidence to change; reasons: selection diff below 2.43 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### score_floor_renormalised

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 118 | -0.0595 | 0.0308 | 0 | n/a | n/a |
| 45 (current) | 88 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 55 | 55 | 0.0503 | 0.0458 | 0 | n/a | n/a |
| 65 | 4 | -0.4460 | 0.1203 | 0 | n/a | n/a |

Winner 55; plateau ok False (edge False; outer neighbours: 65 diff -0.4460 ok False); verdict: no evidence to change; reasons: selection diff below 2.43 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### target_delta

current 0.5; k comparisons 6; selection z 2.67; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0.2 | 88 | 0.1111 | 0.0678 | 0 | n/a | n/a |
| 0.3 | 88 | 0.0560 | 0.0371 | 0 | n/a | n/a |
| 0.4 | 88 | 0.0229 | 0.0161 | 0 | n/a | n/a |
| 0.5 (current) | 88 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 0.6 | 88 | -0.0176 | 0.0131 | 0 | n/a | n/a |
| 0.7 | 88 | -0.0323 | 0.0244 | 0 | n/a | n/a |
| 0.8 | 88 | -0.0457 | 0.0347 | 0 | n/a | n/a |

Winner 0.2; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.67 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### trend_floor

current 30; k comparisons 5; selection z 2.61; paired False; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 88 | 0.0000 | 0.0000 | 0 | n/a | n/a |
| 20 | 88 | 0.0000 | 0.0000 | 0 | n/a | n/a |
| 30 (current) | 88 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 40 | 85 | 0.0120 | 0.0101 | 0 | n/a | n/a |
| 50 | 78 | -0.0050 | 0.0203 | 0 | n/a | n/a |
| 60 | 77 | -0.0047 | 0.0208 | 0 | n/a | n/a |

Winner 40; plateau ok False (edge False; outer neighbours: 50 diff -0.0050 ok False); verdict: no evidence to change; reasons: selection diff below 2.61 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### trend_floor_underlying

current 30; k comparisons 5; selection z 2.61; paired False; iv_modelled False; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 88 | 0.0000 | 0.0000 | 0 | n/a | n/a |
| 20 | 88 | 0.0000 | 0.0000 | 0 | n/a | n/a |
| 30 (current) | 88 | 0.0000 | n/a | 0 | 0.0000 | n/a |
| 40 | 85 | -0.0168 | 0.0145 | 0 | n/a | n/a |
| 50 | 78 | -0.1361 | 0.0907 | 0 | n/a | n/a |
| 60 | 77 | -0.1483 | 0.0918 | 0 | n/a | n/a |

Winner None; plateau ok None (edge None; outer neighbours: none); verdict: no evidence to change; reasons: no point beats the current value on the selection set.

### Stop-premium report

threshold 0.7; distribution {"mean":0.407251,"n":88,"p10":0.290993,"p25":0.356589,"p50":0.402951,"p75":0.464634,"p90":0.520017}; share passing {"0.6":0.988636,"0.7":1.0,"0.8":1.0}

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| pass | 88 | 0.1021 | -0.2251 | 0.3864 | -0.5837 | 0.0792 |
| caution | 0 | n/a | n/a | n/a | n/a | n/a |

### Fixed-k sensitivity (option-proxy return)

| k | part | n | mean | se (month) | skipped |
| --- | --- | --- | --- | --- | --- |
| vix_scaled | selection | 88 | 0.1021 | 0.0792 | 0 |
| vix_scaled | heldout | 0 | n/a | n/a | 0 |
| k=1.0 | selection | 88 | 0.1277 | 0.0829 | 0 |
| k=1.0 | heldout | 0 | n/a | n/a | 0 |
| k=1.2 | selection | 88 | 0.0727 | 0.0690 | 0 |
| k=1.2 | heldout | 0 | n/a | n/a | 0 |
| k=1.4 | selection | 88 | 0.0373 | 0.0595 | 0 |
| k=1.4 | heldout | 0 | n/a | n/a | 0 |

### VIX context

VIX-percentile tercile cuts (selection only): [12.698413,59.52381]. modelled IV derives from realised vol; no variance risk premium.

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| tercile low | 30 | 0.0455 | -0.4080 | 0.3333 | -0.6050 | 0.1559 |
| tercile mid | 31 | 0.0962 | -0.2107 | 0.3871 | -0.6018 | 0.1170 |
| tercile high | 27 | 0.1717 | -0.1139 | 0.4444 | -0.4959 | 0.1523 |
| vix9d_over_vix backwardation | 18 | -0.0458 | -0.1307 | 0.2222 | -0.5150 | 0.1135 |
| vix9d_over_vix contango | 70 | 0.1401 | -0.2502 | 0.4286 | -0.6019 | 0.0939 |
| vix_over_vix3m backwardation | 3 | 0.0332 | -0.0969 | 0.3333 | -0.1105 | n/a |
| vix_over_vix3m contango | 85 | 0.1045 | -0.2636 | 0.3882 | -0.5869 | 0.0820 |
| modelled IV gate pass | 81 | 0.1207 | -0.2368 | 0.3951 | -0.5912 | 0.0834 |
| modelled IV gate caution | 7 | -0.1137 | -0.1937 | 0.2857 | -0.3951 | 0.0485 |
| modelled IV gate reject | 0 | n/a | n/a | n/a | n/a | n/a |

Modelled IV gate thresholds {"caution_max":55,"max_iv_abs":70.0,"pass_max":34}; shares {"caution":0.079545,"pass":0.920455,"reject":0.0}; share over max_iv_abs 0.0000.

### Shortlist cap (top-10 vs rank 11-20 vs top-20)

candidate dates 29; dates with >= 20 candidates 0; ranking score renormalised. live scan ranks on the composite score; the live top-10 can differ.

| part | comparison | n a | n b | diff of means | se (date-clustered) | thin |
| --- | --- | --- | --- | --- | --- | --- |
| selection | top10_vs_rank11_20 | 0 | 0 | n/a | n/a | True |
| selection | top10_vs_top20 | 0 | 0 | n/a | n/a | True |
| heldout | top10_vs_rank11_20 | 0 | 0 | n/a | n/a | True |
| heldout | top10_vs_top20 | 0 | 0 | n/a | n/a | True |

