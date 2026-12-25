REAL DATA

# Sweeps, ablation and context

All option-proxy figures are `iv_modelled` (IV from realised vol and the VIX / SPY ratio); see LIMITS.md. Plateau rule: the neighbour(s) on the outer side of the winner (farther from the current value) must share its sign and lie within 1 SE; the current-value side is exempt; a grid-edge winner has no recommendation.

## Intraday|Bearish

### Ablation (one gate dropped; renormalised score, then composite)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| baseline (all entries) | 114230 | -0.0512 | -0.0718 | 0.4578 | -1.1302 | 0.0180 |
| renormalised / all_gates (50760 cand.) | 50760 | -0.0508 | -0.0848 | 0.4536 | -1.1668 | 0.0258 |
| renormalised / no_score_gate (114230 cand.) | 114230 | -0.0512 | -0.0718 | 0.4578 | -1.1302 | 0.0180 |
| renormalised / no_trend_gate (50760 cand.) | 50760 | -0.0508 | -0.0848 | 0.4536 | -1.1668 | 0.0258 |
| renormalised / no_gates (114230 cand.) | 114230 | -0.0512 | -0.0718 | 0.4578 | -1.1302 | 0.0180 |
| composite / all_gates (62733 cand.) | 62733 | -0.0530 | -0.0837 | 0.4540 | -1.1567 | 0.0233 |
| composite / no_score_gate (114230 cand.) | 114230 | -0.0512 | -0.0718 | 0.4578 | -1.1302 | 0.0180 |
| composite / no_trend_gate (62733 cand.) | 62733 | -0.0530 | -0.0837 | 0.4540 | -1.1567 | 0.0233 |
| composite / no_gates (114230 cand.) | 114230 | -0.0512 | -0.0718 | 0.4578 | -1.1302 | 0.0180 |

### Held-out and selection partitions

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| heldout baseline (n entries 7288) | 7288 | -0.0157 | -0.0380 | 0.4786 | -0.9497 | 0.0437 |
| heldout candidates | 3339 | -0.0532 | -0.0661 | 0.4642 | -0.9514 | 0.0451 |
| other baseline (n entries 7034) | 7034 | -0.1000 | -0.0889 | 0.4521 | -1.1261 | 0.0326 |
| other candidates | 3454 | -0.1378 | -0.1263 | 0.4314 | -1.1270 | 0.0489 |
| purged baseline (n entries 148) | 148 | 0.0214 | 0.0726 | 0.5608 | -0.5585 | n/a |
| purged candidates | 129 | 0.0416 | 0.0832 | 0.5736 | -0.5108 | n/a |
| selection baseline (n entries 99760) | 99760 | -0.0505 | -0.0731 | 0.4565 | -1.1430 | 0.0203 |
| selection candidates | 43838 | -0.0441 | -0.0840 | 0.4542 | -1.1848 | 0.0293 |

### Option proxy (default parameters)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| all_entries | 113537 | -0.0348 | -0.0840 | 0.3835 | -0.4453 | 0.0086 |
| candidates | 50384 | -0.0376 | -0.0940 | 0.3792 | -0.4685 | 0.0119 |
| selection | 43716 | -0.0325 | -0.0936 | 0.3833 | -0.4729 | 0.0132 |
| heldout | 3339 | -0.0564 | -0.0800 | 0.3732 | -0.4280 | 0.0322 |

### Sweeps (selection / held-out / plateau)

#### atr

current 1.5/2; k comparisons 11; selection z 2.87; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 1/2 | 43716 | -0.0015 | 0.0017 | 3339 | -0.0004 | 0.0013 |
| 1/2.5 | 43716 | 0.0010 | 0.0019 | 3339 | -0.0018 | 0.0029 |
| 1/3 | 43716 | 0.0031 | 0.0022 | 3339 | -0.0024 | 0.0034 |
| 1/4 | 43716 | 0.0056 | 0.0029 | 3339 | -0.0022 | 0.0036 |
| 1.5/2 (current) | 43716 | 0.0000 | n/a | 3339 | 0.0000 | n/a |
| 1.5/2.5 | 43716 | 0.0025 | 0.0010 | 3339 | -0.0013 | 0.0020 |
| 1.5/3 | 43716 | 0.0046 | 0.0017 | 3339 | -0.0022 | 0.0028 |
| 1.5/4 | 43716 | 0.0071 | 0.0026 | 3339 | -0.0019 | 0.0029 |
| 2/2 | 43716 | 0.0001 | 0.0005 | 3339 | 0.0022 | 0.0017 |
| 2/2.5 | 43716 | 0.0027 | 0.0012 | 3339 | 0.0008 | 0.0010 |
| 2/3 | 43716 | 0.0047 | 0.0019 | 3339 | 0.0000 | 0.0015 |
| 2/4 | 43716 | 0.0071 | 0.0027 | 3339 | 0.0003 | 0.0017 |

Winner 2/4; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.87 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### dte

current 23; k comparisons 3; selection z 2.43; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 23 (current) | 43716 | 0.0000 | n/a | 3339 | 0.0000 | n/a |
| 30 | 43716 | 0.0065 | 0.0014 | 3339 | 0.0115 | 0.0024 |
| 45 | 43716 | 0.0138 | 0.0031 | 3339 | 0.0244 | 0.0056 |
| 58 | 43716 | 0.0172 | 0.0040 | 3339 | 0.0304 | 0.0074 |

Winner 58; plateau ok False (edge True; outer neighbours: none); verdict: peak, no recommendation; reasons: plateau rule failed.

#### score_floor_composite

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score composite.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 82055 | -0.0005 | 0.0035 | 6003 | 0.0189 | 0.0088 |
| 45 (current) | 54135 | 0.0000 | n/a | 4159 | 0.0000 | n/a |
| 55 | 42109 | 0.0029 | 0.0025 | 3191 | -0.0012 | 0.0034 |
| 65 | 26887 | 0.0095 | 0.0057 | 2001 | 0.0059 | 0.0096 |

Winner 65; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.43 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### score_floor_renormalised

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 54248 | -0.0023 | 0.0021 | 4165 | 0.0012 | 0.0032 |
| 45 (current) | 43716 | 0.0000 | n/a | 3339 | 0.0000 | n/a |
| 55 | 39719 | 0.0007 | 0.0010 | 2996 | 0.0020 | 0.0018 |
| 65 | 13795 | 0.0037 | 0.0047 | 979 | -0.0037 | 0.0096 |

Winner 65; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.43 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### target_delta

current 0.5; k comparisons 6; selection z 2.67; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0.2 | 43212 | 0.0011 | 0.0145 | 3335 | -0.0393 | 0.0251 |
| 0.3 | 43614 | -0.0054 | 0.0076 | 3339 | -0.0254 | 0.0144 |
| 0.4 | 43703 | -0.0042 | 0.0032 | 3339 | -0.0122 | 0.0064 |
| 0.5 (current) | 43716 | 0.0000 | n/a | 3339 | 0.0000 | n/a |
| 0.6 | 43716 | 0.0056 | 0.0025 | 3339 | 0.0112 | 0.0056 |
| 0.7 | 43716 | 0.0116 | 0.0047 | 3339 | 0.0216 | 0.0106 |
| 0.8 | 43716 | 0.0179 | 0.0066 | 3339 | 0.0313 | 0.0152 |

Winner 0.8; plateau ok False (edge True; outer neighbours: none); verdict: peak, no recommendation; reasons: plateau rule failed.

#### trend_floor

current 0; k comparisons 5; selection z 2.61; paired False; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 (current) | 43716 | 0.0000 | n/a | 3339 | 0.0000 | n/a |
| 20 | 43676 | -0.0001 | 0.0001 | 3335 | -0.0001 | 0.0001 |
| 30 | 43676 | -0.0001 | 0.0001 | 3335 | -0.0001 | 0.0001 |
| 40 | 42438 | 0.0004 | 0.0005 | 3231 | 0.0000 | 0.0007 |
| 50 | 42162 | 0.0004 | 0.0005 | 3210 | -0.0001 | 0.0005 |
| 60 | 41625 | 0.0004 | 0.0007 | 3167 | 0.0006 | 0.0006 |

Winner 40; plateau ok True (edge False; outer neighbours: 50 diff 0.0004 ok True); verdict: no evidence to change; reasons: selection diff below 2.61 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### trend_floor_underlying

current 0; k comparisons 5; selection z 2.61; paired False; iv_modelled False; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 (current) | 43838 | 0.0000 | n/a | 3339 | 0.0000 | n/a |
| 20 | 43798 | -0.0001 | 0.0001 | 3335 | -0.0006 | 0.0005 |
| 30 | 43798 | -0.0001 | 0.0001 | 3335 | -0.0006 | 0.0005 |
| 40 | 42555 | -0.0002 | 0.0013 | 3231 | -0.0006 | 0.0019 |
| 50 | 42277 | -0.0001 | 0.0014 | 3210 | -0.0000 | 0.0017 |
| 60 | 41740 | 0.0001 | 0.0017 | 3167 | 0.0027 | 0.0018 |

Winner 60; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.61 SE.

### Stop-premium report

threshold 0.8; distribution {"mean":0.415404,"n":50384,"p10":0.288159,"p25":0.343354,"p50":0.41159,"p75":0.484878,"p90":0.549664}; share passing {"0.6":0.959868,"0.7":0.995098,"0.8":0.999802}

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| pass | 50374 | -0.0377 | -0.0940 | 0.3792 | -0.4684 | 0.0119 |
| caution | 10 | 0.3031 | 0.2140 | 0.5000 | -0.7676 | 0.3669 |

### Fixed-k sensitivity (option-proxy return)

| k | part | n | mean | se (month) | skipped |
| --- | --- | --- | --- | --- | --- |
| vix_scaled | selection | 43716 | -0.0325 | 0.0132 | 0 |
| vix_scaled | heldout | 3339 | -0.0564 | 0.0322 | 0 |
| k=1.0 | selection | 43705 | -0.0092 | 0.0163 | 11 |
| k=1.0 | heldout | 3339 | -0.0307 | 0.0329 | 11 |
| k=1.2 | selection | 43708 | -0.0256 | 0.0141 | 8 |
| k=1.2 | heldout | 3339 | -0.0417 | 0.0291 | 8 |
| k=1.4 | selection | 43712 | -0.0353 | 0.0125 | 4 |
| k=1.4 | heldout | 3339 | -0.0479 | 0.0263 | 4 |

### VIX context

VIX-percentile tercile cuts (selection only): [33.333333,73.015873]. modelled IV derives from realised vol; no variance risk premium.

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| tercile low | 16401 | -0.0254 | -0.0652 | 0.3916 | -0.3827 | 0.0107 |
| tercile mid | 16672 | -0.0439 | -0.0810 | 0.3934 | -0.4485 | 0.0158 |
| tercile high | 17311 | -0.0431 | -0.1549 | 0.3539 | -0.5422 | 0.0310 |
| vix9d_over_vix backwardation | 17759 | -0.0440 | -0.1322 | 0.3659 | -0.5189 | 0.0256 |
| vix9d_over_vix contango | 32569 | -0.0342 | -0.0791 | 0.3864 | -0.4304 | 0.0113 |
| vix_over_vix3m backwardation | 7084 | -0.0726 | -0.2225 | 0.3268 | -0.5816 | 0.0613 |
| vix_over_vix3m contango | 43300 | -0.0319 | -0.0812 | 0.3878 | -0.4360 | 0.0105 |
| modelled IV gate none | 50384 | -0.0376 | -0.0940 | 0.3792 | -0.4685 | 0.0119 |

Modelled IV gate thresholds {"caution_max":null,"max_iv_abs":70.0,"pass_max":null}; shares {"none":1.0}; share over max_iv_abs 0.0936.

### Shortlist cap (top-10 vs rank 11-20 vs top-20)

candidate dates 805; dates with >= 20 candidates 760; ranking score renormalised. live scan ranks on the composite score; the live top-10 can differ.

| part | comparison | n a | n b | diff of means | se (date-clustered) | thin |
| --- | --- | --- | --- | --- | --- | --- |
| selection | top10_vs_rank11_20 | 6610 | 6610 | -0.0170 | 0.0165 | False |
| selection | top10_vs_top20 | 6610 | 13220 | -0.0085 | 0.0082 | False |
| heldout | top10_vs_rank11_20 | 490 | 490 | 0.0292 | 0.0576 | False |
| heldout | top10_vs_top20 | 490 | 980 | 0.0146 | 0.0288 | False |

## Intraday|Bullish

### Ablation (one gate dropped; renormalised score, then composite)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| baseline (all entries) | 114230 | 0.0512 | 0.0718 | 0.5351 | -1.0499 | 0.0180 |
| renormalised / all_gates (64545 cand.) | 64545 | 0.0506 | 0.0621 | 0.5312 | -1.0221 | 0.0169 |
| renormalised / no_score_gate (114230 cand.) | 114230 | 0.0512 | 0.0718 | 0.5351 | -1.0499 | 0.0180 |
| renormalised / no_trend_gate (64545 cand.) | 64545 | 0.0506 | 0.0621 | 0.5312 | -1.0221 | 0.0169 |
| renormalised / no_gates (114230 cand.) | 114230 | 0.0512 | 0.0718 | 0.5351 | -1.0499 | 0.0180 |
| composite / all_gates (75973 cand.) | 75973 | 0.0519 | 0.0653 | 0.5324 | -1.0261 | 0.0167 |
| composite / no_score_gate (114230 cand.) | 114230 | 0.0512 | 0.0718 | 0.5351 | -1.0499 | 0.0180 |
| composite / no_trend_gate (75973 cand.) | 75973 | 0.0519 | 0.0653 | 0.5324 | -1.0261 | 0.0167 |
| composite / no_gates (114230 cand.) | 114230 | 0.0512 | 0.0718 | 0.5351 | -1.0499 | 0.0180 |

### Held-out and selection partitions

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| heldout baseline (n entries 7288) | 7288 | 0.0157 | 0.0380 | 0.5174 | -0.9594 | 0.0437 |
| heldout candidates | 4095 | -0.0020 | 0.0267 | 0.5101 | -1.0015 | 0.0483 |
| other baseline (n entries 7034) | 7034 | 0.1000 | 0.0889 | 0.5458 | -0.9109 | 0.0326 |
| other candidates | 3602 | 0.0659 | 0.0640 | 0.5300 | -0.9936 | 0.0296 |
| purged baseline (n entries 148) | 148 | -0.0214 | -0.0726 | 0.4324 | -0.5716 | n/a |
| purged candidates | 20 | 0.2224 | 0.1097 | 0.5500 | -0.4924 | n/a |
| selection baseline (n entries 99760) | 99760 | 0.0505 | 0.0731 | 0.5357 | -1.0686 | 0.0203 |
| selection candidates | 56828 | 0.0533 | 0.0650 | 0.5328 | -1.0247 | 0.0187 |

### Option proxy (default parameters)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| all_entries | 113523 | -0.0128 | -0.0513 | 0.4210 | -0.3857 | 0.0046 |
| candidates | 64204 | -0.0118 | -0.0507 | 0.4213 | -0.3827 | 0.0048 |
| selection | 56674 | -0.0100 | -0.0485 | 0.4242 | -0.3793 | 0.0052 |
| heldout | 4095 | -0.0240 | -0.0628 | 0.4012 | -0.3932 | 0.0212 |

### Sweeps (selection / held-out / plateau)

#### atr

current 1.5/2; k comparisons 11; selection z 2.87; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 1/2 | 56674 | 0.0001 | 0.0008 | 4095 | 0.0020 | 0.0022 |
| 1/2.5 | 56674 | 0.0016 | 0.0008 | 4095 | 0.0035 | 0.0024 |
| 1/3 | 56674 | 0.0030 | 0.0009 | 4095 | 0.0038 | 0.0025 |
| 1/4 | 56674 | 0.0046 | 0.0009 | 4095 | 0.0050 | 0.0026 |
| 1.5/2 (current) | 56674 | 0.0000 | n/a | 4095 | 0.0000 | n/a |
| 1.5/2.5 | 56674 | 0.0014 | 0.0003 | 4095 | 0.0015 | 0.0007 |
| 1.5/3 | 56674 | 0.0027 | 0.0005 | 4095 | 0.0018 | 0.0013 |
| 1.5/4 | 56674 | 0.0042 | 0.0006 | 4095 | 0.0030 | 0.0016 |
| 2/2 | 56674 | 0.0001 | 0.0004 | 4095 | 0.0015 | 0.0011 |
| 2/2.5 | 56674 | 0.0015 | 0.0005 | 4095 | 0.0029 | 0.0009 |
| 2/3 | 56674 | 0.0028 | 0.0006 | 4095 | 0.0033 | 0.0015 |
| 2/4 | 56674 | 0.0043 | 0.0007 | 4095 | 0.0045 | 0.0017 |

Winner 1/4; plateau ok False (edge True; outer neighbours: none); verdict: peak, no recommendation; reasons: plateau rule failed.

#### dte

current 23; k comparisons 3; selection z 2.43; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 23 (current) | 56674 | 0.0000 | n/a | 4095 | 0.0000 | n/a |
| 30 | 56674 | 0.0048 | 0.0010 | 4095 | 0.0102 | 0.0035 |
| 45 | 56674 | 0.0097 | 0.0023 | 4095 | 0.0215 | 0.0076 |
| 58 | 56674 | 0.0117 | 0.0029 | 4095 | 0.0267 | 0.0098 |

Winner 58; plateau ok False (edge True; outer neighbours: none); verdict: peak, no recommendation; reasons: plateau rule failed.

#### score_floor_composite

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score composite.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 87061 | 0.0008 | 0.0013 | 6377 | -0.0021 | 0.0029 |
| 45 (current) | 66656 | 0.0000 | n/a | 4833 | 0.0000 | n/a |
| 55 | 54933 | -0.0003 | 0.0010 | 3942 | -0.0057 | 0.0043 |
| 65 | 33074 | -0.0004 | 0.0023 | 2443 | 0.0019 | 0.0101 |

Winner 35; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.43 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### score_floor_renormalised

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 66830 | 0.0003 | 0.0010 | 4846 | 0.0029 | 0.0024 |
| 45 (current) | 56674 | 0.0000 | n/a | 4095 | 0.0000 | n/a |
| 55 | 52223 | -0.0002 | 0.0005 | 3724 | -0.0034 | 0.0029 |
| 65 | 13519 | 0.0040 | 0.0043 | 1072 | 0.0130 | 0.0133 |

Winner 65; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.43 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### target_delta

current 0.5; k comparisons 6; selection z 2.67; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0.2 | 55780 | -0.0404 | 0.0042 | 4065 | -0.0324 | 0.0252 |
| 0.3 | 56426 | -0.0224 | 0.0023 | 4095 | -0.0191 | 0.0137 |
| 0.4 | 56642 | -0.0095 | 0.0010 | 4095 | -0.0085 | 0.0059 |
| 0.5 (current) | 56674 | 0.0000 | n/a | 4095 | 0.0000 | n/a |
| 0.6 | 56674 | 0.0071 | 0.0008 | 4095 | 0.0070 | 0.0047 |
| 0.7 | 56674 | 0.0124 | 0.0014 | 4095 | 0.0126 | 0.0086 |
| 0.8 | 56674 | 0.0159 | 0.0020 | 4095 | 0.0172 | 0.0119 |

Winner 0.8; plateau ok False (edge True; outer neighbours: none); verdict: peak, no recommendation; reasons: plateau rule failed.

#### trend_floor

current 0; k comparisons 5; selection z 2.61; paired False; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 (current) | 56674 | 0.0000 | n/a | 4095 | 0.0000 | n/a |
| 20 | 56641 | -0.0000 | 0.0000 | 4092 | -0.0001 | 0.0001 |
| 30 | 56641 | -0.0000 | 0.0000 | 4092 | -0.0001 | 0.0001 |
| 40 | 55415 | -0.0001 | 0.0003 | 3988 | -0.0017 | 0.0019 |
| 50 | 55154 | 0.0000 | 0.0003 | 3975 | -0.0019 | 0.0021 |
| 60 | 54699 | -0.0002 | 0.0004 | 3937 | -0.0028 | 0.0021 |

Winner 50; plateau ok False (edge False; outer neighbours: 60 diff -0.0002 ok False); verdict: no evidence to change; reasons: selection diff below 2.61 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### trend_floor_underlying

current 0; k comparisons 5; selection z 2.61; paired False; iv_modelled False; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 (current) | 56828 | 0.0000 | n/a | 4095 | 0.0000 | n/a |
| 20 | 56795 | -0.0000 | 0.0001 | 4092 | -0.0001 | 0.0001 |
| 30 | 56795 | -0.0000 | 0.0001 | 4092 | -0.0001 | 0.0001 |
| 40 | 55566 | 0.0002 | 0.0012 | 3988 | -0.0053 | 0.0045 |
| 50 | 55305 | 0.0006 | 0.0012 | 3975 | -0.0060 | 0.0050 |
| 60 | 54848 | 0.0003 | 0.0014 | 3937 | -0.0083 | 0.0055 |

Winner 50; plateau ok True (edge False; outer neighbours: 60 diff 0.0003 ok True); verdict: no evidence to change; reasons: selection diff below 2.61 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

### Stop-premium report

threshold 0.8; distribution {"mean":0.466721,"n":64204,"p10":0.336306,"p25":0.392585,"p50":0.465425,"p75":0.539307,"p90":0.601163}; share passing {"0.6":0.898246,"0.7":0.988023,"0.8":0.999143}

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| pass | 64149 | -0.0120 | -0.0507 | 0.4211 | -0.3826 | 0.0048 |
| caution | 55 | 0.2329 | 0.1183 | 0.6000 | -0.5079 | 0.1030 |

### Fixed-k sensitivity (option-proxy return)

| k | part | n | mean | se (month) | skipped |
| --- | --- | --- | --- | --- | --- |
| vix_scaled | selection | 56674 | -0.0100 | 0.0052 | 0 |
| vix_scaled | heldout | 4095 | -0.0240 | 0.0212 | 0 |
| k=1.0 | selection | 56654 | 0.0146 | 0.0064 | 20 |
| k=1.0 | heldout | 4095 | -0.0159 | 0.0217 | 20 |
| k=1.2 | selection | 56659 | -0.0048 | 0.0052 | 15 |
| k=1.2 | heldout | 4095 | -0.0286 | 0.0187 | 15 |
| k=1.4 | selection | 56669 | -0.0174 | 0.0044 | 5 |
| k=1.4 | heldout | 4095 | -0.0363 | 0.0168 | 5 |

### VIX context

VIX-percentile tercile cuts (selection only): [17.857143,54.365079]. modelled IV derives from realised vol; no variance risk premium.

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| tercile low | 20331 | -0.0281 | -0.0569 | 0.3985 | -0.3743 | 0.0076 |
| tercile mid | 21433 | -0.0029 | -0.0411 | 0.4360 | -0.3728 | 0.0069 |
| tercile high | 22440 | -0.0054 | -0.0536 | 0.4279 | -0.3967 | 0.0095 |
| vix9d_over_vix backwardation | 12708 | -0.0009 | -0.0479 | 0.4402 | -0.4044 | 0.0139 |
| vix9d_over_vix contango | 51300 | -0.0143 | -0.0513 | 0.4167 | -0.3759 | 0.0050 |
| vix_over_vix3m backwardation | 2902 | 0.0117 | -0.0325 | 0.4631 | -0.4088 | 0.0323 |
| vix_over_vix3m contango | 61302 | -0.0129 | -0.0513 | 0.4193 | -0.3809 | 0.0050 |
| modelled IV gate none | 64204 | -0.0118 | -0.0507 | 0.4213 | -0.3827 | 0.0048 |

Modelled IV gate thresholds {"caution_max":null,"max_iv_abs":70.0,"pass_max":null}; shares {"none":1.0}; share over max_iv_abs 0.0661.

### Shortlist cap (top-10 vs rank 11-20 vs top-20)

candidate dates 804; dates with >= 20 candidates 770; ranking score renormalised. live scan ranks on the composite score; the live top-10 can differ.

| part | comparison | n a | n b | diff of means | se (date-clustered) | thin |
| --- | --- | --- | --- | --- | --- | --- |
| selection | top10_vs_rank11_20 | 6720 | 6720 | -0.0070 | 0.0176 | False |
| selection | top10_vs_top20 | 6720 | 13440 | -0.0035 | 0.0088 | False |
| heldout | top10_vs_rank11_20 | 490 | 490 | -0.0658 | 0.0445 | False |
| heldout | top10_vs_top20 | 490 | 980 | -0.0329 | 0.0222 | False |

## SemiAnnual|Bearish

### Ablation (one gate dropped; renormalised score, then composite)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| baseline (all entries) | 8927 | -2.0411 | -2.1861 | 0.3633 | -10.0567 | 0.4372 |
| renormalised / all_gates (3654 cand.) | 3654 | -2.2922 | -2.3963 | 0.3413 | -9.9991 | 0.4713 |
| renormalised / no_score_gate (4581 cand.) | 4581 | -2.2193 | -2.3798 | 0.3475 | -9.8942 | 0.4651 |
| renormalised / no_trend_gate (3704 cand.) | 3704 | -2.2822 | -2.3921 | 0.3415 | -9.9849 | 0.4689 |
| renormalised / no_gates (8927 cand.) | 8927 | -2.0411 | -2.1861 | 0.3633 | -10.0567 | 0.4372 |
| composite / all_gates (4307 cand.) | 4307 | -2.2663 | -2.3905 | 0.3446 | -9.9654 | 0.4672 |
| composite / no_score_gate (4581 cand.) | 4581 | -2.2193 | -2.3798 | 0.3475 | -9.8942 | 0.4651 |
| composite / no_trend_gate (4747 cand.) | 4747 | -2.2138 | -2.3591 | 0.3472 | -9.8611 | 0.4518 |
| composite / no_gates (8927 cand.) | 8927 | -2.0411 | -2.1861 | 0.3633 | -10.0567 | 0.4372 |

### Held-out and selection partitions

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| heldout baseline (n entries 580) | 580 | -0.5938 | -1.1661 | 0.4328 | -8.6360 | 1.6836 |
| heldout candidates | 293 | -0.7259 | -1.7336 | 0.3959 | -8.0263 | 1.9228 |
| other baseline (n entries 431) | 431 | -1.8667 | -1.2761 | 0.4153 | -9.9718 | 0.3193 |
| other candidates | 184 | -1.8783 | -1.4812 | 0.4185 | -10.3563 | 0.6802 |
| purged baseline (n entries 148) | 148 | -1.9124 | -1.0006 | 0.4054 | -10.9727 | n/a |
| purged candidates | 34 | -1.0734 | -0.3001 | 0.4412 | -9.0797 | n/a |
| selection baseline (n entries 7768) | 7768 | -2.1612 | -2.3466 | 0.3544 | -10.1496 | 0.4873 |
| selection candidates | 3143 | -2.4757 | -2.5375 | 0.3306 | -10.0852 | 0.5201 |

### Option proxy (default parameters)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| all_entries | 8913 | -0.0607 | -0.1654 | 0.2850 | -0.3577 | 0.0257 |
| candidates | 3646 | -0.1147 | -0.2118 | 0.2381 | -0.3908 | 0.0290 |
| selection | 3135 | -0.1190 | -0.2163 | 0.2335 | -0.3947 | 0.0321 |
| heldout | 293 | -0.1156 | -0.2039 | 0.2594 | -0.3878 | 0.1121 |

### Sweeps (selection / held-out / plateau)

#### atr

current 1.5/2.5; k comparisons 11; selection z 2.87; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 1/2 | 3135 | 0.0369 | 0.0112 | 293 | 0.0802 | 0.0440 |
| 1/2.5 | 3135 | 0.0319 | 0.0080 | 293 | 0.0582 | 0.0457 |
| 1/3 | 3135 | 0.0320 | 0.0074 | 293 | 0.0404 | 0.0541 |
| 1/4 | 3135 | 0.0329 | 0.0101 | 293 | 0.0440 | 0.0524 |
| 1.5/2 | 3135 | 0.0088 | 0.0063 | 293 | 0.0390 | 0.0150 |
| 1.5/2.5 (current) | 3135 | 0.0000 | n/a | 293 | 0.0000 | n/a |
| 1.5/3 | 3135 | -0.0055 | 0.0047 | 293 | -0.0154 | 0.0075 |
| 1.5/4 | 3135 | -0.0120 | 0.0114 | 293 | -0.0193 | 0.0083 |
| 2/2 | 3135 | -0.0088 | 0.0075 | 293 | -0.0100 | 0.0275 |
| 2/2.5 | 3135 | -0.0216 | 0.0072 | 293 | -0.0579 | 0.0217 |
| 2/3 | 3135 | -0.0298 | 0.0095 | 293 | -0.0741 | 0.0143 |
| 2/4 | 3135 | -0.0377 | 0.0158 | 293 | -0.0791 | 0.0159 |

Winner 1/2; plateau ok False (edge True; outer neighbours: none); verdict: peak, no recommendation; reasons: plateau rule failed.

#### dte_multiplier

current 2; k comparisons 2; selection z 2.28; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 1.5 | 3134 | -0.0175 | 0.0033 | 293 | -0.0187 | 0.0098 |
| 2 (current) | 3135 | 0.0000 | n/a | 293 | 0.0000 | n/a |
| 3 | 3135 | 0.0205 | 0.0042 | 293 | 0.0228 | 0.0136 |

Winner 3; plateau ok False (edge True; outer neighbours: none); verdict: peak, no recommendation; reasons: plateau rule failed.

#### score_floor_composite

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score composite.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 3924 | 0.0060 | 0.0020 | 360 | 0.0070 | 0.0088 |
| 45 (current) | 3692 | 0.0000 | n/a | 343 | 0.0000 | n/a |
| 55 | 3037 | -0.0072 | 0.0038 | 286 | -0.0046 | 0.0079 |
| 65 | 889 | -0.0010 | 0.0187 | 83 | -0.0484 | 0.0183 |

Winner 35; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### score_floor_renormalised

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 3562 | 0.0026 | 0.0027 | 338 | -0.0022 | 0.0083 |
| 45 (current) | 3135 | 0.0000 | n/a | 293 | 0.0000 | n/a |
| 55 | 1834 | -0.0030 | 0.0082 | 188 | -0.0245 | 0.0046 |
| 65 | 172 | -0.0465 | 0.0316 | 24 | -0.0804 | 0.0292 |

Winner 35; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.43 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### target_delta

current 0.5; k comparisons 6; selection z 2.67; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0.2 | 3130 | -0.0656 | 0.0338 | 293 | -0.0800 | 0.1244 |
| 0.3 | 3131 | -0.0474 | 0.0187 | 293 | -0.0575 | 0.0755 |
| 0.4 | 3133 | -0.0240 | 0.0082 | 293 | -0.0290 | 0.0348 |
| 0.5 (current) | 3135 | 0.0000 | n/a | 293 | 0.0000 | n/a |
| 0.6 | 3135 | 0.0232 | 0.0069 | 293 | 0.0268 | 0.0295 |
| 0.7 | 3135 | 0.0450 | 0.0128 | 293 | 0.0504 | 0.0542 |
| 0.8 | 3135 | 0.0652 | 0.0180 | 293 | 0.0705 | 0.0745 |

Winner 0.8; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### trend_floor

current 40; k comparisons 5; selection z 2.61; paired False; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 3174 | 0.0009 | 0.0006 | 298 | -0.0004 | 0.0011 |
| 20 | 3172 | 0.0009 | 0.0006 | 298 | -0.0004 | 0.0011 |
| 30 | 3172 | 0.0009 | 0.0006 | 298 | -0.0004 | 0.0011 |
| 40 (current) | 3135 | 0.0000 | n/a | 293 | 0.0000 | n/a |
| 50 | 2862 | -0.0051 | 0.0022 | 275 | -0.0055 | 0.0075 |
| 60 | 2450 | -0.0052 | 0.0038 | 234 | -0.0023 | 0.0114 |

Winner 20; plateau ok True (edge False; outer neighbours: 0 diff 0.0009 ok True); verdict: no evidence to change; reasons: selection diff below 2.61 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### trend_floor_underlying

current 40; k comparisons 5; selection z 2.61; paired False; iv_modelled False; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 3182 | 0.0086 | 0.0135 | 298 | -0.0157 | 0.0551 |
| 20 | 3180 | 0.0054 | 0.0137 | 298 | -0.0157 | 0.0551 |
| 30 | 3180 | 0.0054 | 0.0137 | 298 | -0.0157 | 0.0551 |
| 40 (current) | 3143 | 0.0000 | n/a | 293 | 0.0000 | n/a |
| 50 | 2868 | -0.1067 | 0.0597 | 275 | -0.0187 | 0.2480 |
| 60 | 2453 | -0.0620 | 0.1001 | 234 | 0.1229 | 0.3670 |

Winner 0; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.61 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

### Stop-premium report

threshold 0.6; distribution {"mean":0.157005,"n":3646,"p10":0.098701,"p25":0.120326,"p50":0.151469,"p75":0.190657,"p90":0.225058}; share passing {"0.6":1.0,"0.7":1.0,"0.8":1.0}

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| pass | 3646 | -0.1147 | -0.2118 | 0.2381 | -0.3908 | 0.0290 |
| caution | 0 | n/a | n/a | n/a | n/a | n/a |

### Fixed-k sensitivity (option-proxy return)

| k | part | n | mean | se (month) | skipped |
| --- | --- | --- | --- | --- | --- |
| vix_scaled | selection | 3135 | -0.1190 | 0.0321 | 0 |
| vix_scaled | heldout | 293 | -0.1156 | 0.1121 | 0 |
| k=1.0 | selection | 3134 | -0.1247 | 0.0341 | 1 |
| k=1.0 | heldout | 293 | -0.1191 | 0.1603 | 1 |
| k=1.2 | selection | 3134 | -0.1155 | 0.0301 | 1 |
| k=1.2 | heldout | 293 | -0.1108 | 0.1409 | 1 |
| k=1.4 | selection | 3135 | -0.1074 | 0.0272 | 0 |
| k=1.4 | heldout | 293 | -0.1024 | 0.1262 | 0 |

### VIX context

VIX-percentile tercile cuts (selection only): [36.507937,73.809524]. modelled IV derives from realised vol; no variance risk premium.

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| tercile low | 1191 | -0.0307 | -0.1266 | 0.3056 | -0.2854 | 0.0303 |
| tercile mid | 1279 | -0.0794 | -0.2194 | 0.2713 | -0.3668 | 0.0513 |
| tercile high | 1176 | -0.2382 | -0.3051 | 0.1335 | -0.4565 | 0.0485 |
| vix9d_over_vix backwardation | 1364 | -0.2150 | -0.2848 | 0.1708 | -0.4469 | 0.0446 |
| vix9d_over_vix contango | 2259 | -0.0540 | -0.1646 | 0.2802 | -0.3405 | 0.0337 |
| vix_over_vix3m backwardation | 697 | -0.3043 | -0.3479 | 0.0832 | -0.5033 | 0.0531 |
| vix_over_vix3m contango | 2949 | -0.0699 | -0.1820 | 0.2747 | -0.3469 | 0.0282 |
| modelled IV gate pass | 2473 | -0.1123 | -0.2197 | 0.2426 | -0.4026 | 0.0337 |
| modelled IV gate caution | 736 | -0.1002 | -0.1777 | 0.2541 | -0.3585 | 0.0285 |
| modelled IV gate reject | 437 | -0.1526 | -0.2117 | 0.1854 | -0.3474 | 0.0492 |

Modelled IV gate thresholds {"caution_max":65,"max_iv_abs":70.0,"pass_max":44}; shares {"caution":0.201865,"pass":0.678278,"reject":0.119857}; share over max_iv_abs 0.0974.

### Shortlist cap (top-10 vs rank 11-20 vs top-20)

candidate dates 63; dates with >= 20 candidates 57; ranking score renormalised. live scan ranks on the composite score; the live top-10 can differ.

| part | comparison | n a | n b | diff of means | se (date-clustered) | thin |
| --- | --- | --- | --- | --- | --- | --- |
| selection | top10_vs_rank11_20 | 490 | 490 | -0.5695 | 0.5692 | True |
| selection | top10_vs_top20 | 490 | 980 | -0.2847 | 0.2846 | True |
| heldout | top10_vs_rank11_20 | 40 | 40 | 0.5862 | 1.6931 | True |
| heldout | top10_vs_top20 | 40 | 80 | 0.2931 | 0.8466 | True |

## SemiAnnual|Bullish

### Ablation (one gate dropped; renormalised score, then composite)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| baseline (all entries) | 8927 | 2.0411 | 2.1861 | 0.6366 | -6.2418 | 0.4372 |
| renormalised / all_gates (5055 cand.) | 5055 | 1.8000 | 1.8870 | 0.6202 | -6.8290 | 0.5142 |
| renormalised / no_score_gate (6125 cand.) | 6125 | 1.9181 | 2.0109 | 0.6269 | -6.6311 | 0.4779 |
| renormalised / no_trend_gate (5101 cand.) | 5101 | 1.8021 | 1.8899 | 0.6205 | -6.8197 | 0.5152 |
| renormalised / no_gates (8927 cand.) | 8927 | 2.0411 | 2.1861 | 0.6366 | -6.2418 | 0.4372 |
| composite / all_gates (5852 cand.) | 5852 | 1.9096 | 2.0028 | 0.6263 | -6.6491 | 0.4866 |
| composite / no_score_gate (6125 cand.) | 6125 | 1.9181 | 2.0109 | 0.6269 | -6.6311 | 0.4779 |
| composite / no_trend_gate (6399 cand.) | 6399 | 1.9352 | 2.0416 | 0.6274 | -6.5408 | 0.4762 |
| composite / no_gates (8927 cand.) | 8927 | 2.0411 | 2.1861 | 0.6366 | -6.2418 | 0.4372 |

### Held-out and selection partitions

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| heldout baseline (n entries 580) | 580 | 0.5938 | 1.1661 | 0.5672 | -9.0091 | 1.6836 |
| heldout candidates | 268 | 0.1462 | 0.0788 | 0.5037 | -9.1311 | 1.8236 |
| other baseline (n entries 431) | 431 | 1.8667 | 1.2761 | 0.5847 | -6.0090 | 0.3193 |
| other candidates | 238 | 1.9272 | 1.4213 | 0.5840 | -6.0447 | 0.4226 |
| purged baseline (n entries 148) | 148 | 1.9124 | 1.0006 | 0.5946 | -5.5767 | n/a |
| purged candidates | 100 | 2.4462 | 2.1175 | 0.6200 | -6.1107 | n/a |
| selection baseline (n entries 7768) | 7768 | 2.1612 | 2.3466 | 0.6455 | -6.0558 | 0.4873 |
| selection candidates | 4449 | 1.8782 | 2.0021 | 0.6291 | -6.6514 | 0.5760 |

### Option proxy (default parameters)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| all_entries | 8908 | 0.0345 | 0.0138 | 0.5120 | -0.3232 | 0.0144 |
| candidates | 5045 | 0.0417 | 0.0169 | 0.5154 | -0.3007 | 0.0133 |
| selection | 4439 | 0.0398 | 0.0218 | 0.5215 | -0.3003 | 0.0143 |
| heldout | 268 | 0.0357 | -0.0376 | 0.4627 | -0.2467 | 0.0379 |

### Sweeps (selection / held-out / plateau)

#### atr

current 1.5/2.5; k comparisons 11; selection z 2.87; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 1/2 | 4439 | -0.0142 | 0.0062 | 268 | 0.0061 | 0.0086 |
| 1/2.5 | 4439 | -0.0072 | 0.0049 | 268 | -0.0044 | 0.0123 |
| 1/3 | 4439 | 0.0004 | 0.0043 | 268 | -0.0033 | 0.0167 |
| 1/4 | 4439 | 0.0163 | 0.0059 | 268 | -0.0118 | 0.0249 |
| 1.5/2 | 4439 | -0.0083 | 0.0031 | 268 | 0.0103 | 0.0057 |
| 1.5/2.5 (current) | 4439 | 0.0000 | n/a | 268 | 0.0000 | n/a |
| 1.5/3 | 4439 | 0.0106 | 0.0033 | 268 | -0.0067 | 0.0160 |
| 1.5/4 | 4439 | 0.0288 | 0.0076 | 268 | -0.0251 | 0.0232 |
| 2/2 | 4439 | -0.0050 | 0.0032 | 268 | 0.0130 | 0.0165 |
| 2/2.5 | 4439 | 0.0059 | 0.0033 | 268 | 0.0091 | 0.0194 |
| 2/3 | 4439 | 0.0184 | 0.0059 | 268 | 0.0003 | 0.0352 |
| 2/4 | 4439 | 0.0410 | 0.0097 | 268 | -0.0076 | 0.0426 |

Winner 2/4; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### dte_multiplier

current 2; k comparisons 2; selection z 2.28; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 1.5 | 4438 | -0.0014 | 0.0030 | 268 | -0.0084 | 0.0063 |
| 2 (current) | 4439 | 0.0000 | n/a | 268 | 0.0000 | n/a |
| 3 | 4439 | 0.0004 | 0.0036 | 268 | 0.0096 | 0.0076 |

Winner 3; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.28 SE.

#### score_floor_composite

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score composite.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 5338 | -0.0010 | 0.0018 | 367 | -0.0165 | 0.0290 |
| 45 (current) | 5123 | 0.0000 | n/a | 324 | 0.0000 | n/a |
| 55 | 4354 | 0.0035 | 0.0027 | 266 | 0.0113 | 0.0118 |
| 65 | 1039 | 0.0090 | 0.0094 | 70 | 0.0422 | 0.0205 |

Winner 65; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.43 SE.

#### score_floor_renormalised

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 4947 | -0.0031 | 0.0018 | 307 | -0.0026 | 0.0059 |
| 45 (current) | 4439 | 0.0000 | n/a | 268 | 0.0000 | n/a |
| 55 | 2665 | -0.0004 | 0.0037 | 166 | 0.0117 | 0.0127 |
| 65 | 115 | 0.0403 | 0.0280 | 11 | -0.0649 | 0.0566 |

Winner 65; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.43 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### target_delta

current 0.5; k comparisons 6; selection z 2.67; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0.2 | 4432 | 0.0092 | 0.0258 | 268 | 0.0709 | 0.0595 |
| 0.3 | 4435 | 0.0006 | 0.0139 | 268 | 0.0339 | 0.0328 |
| 0.4 | 4436 | -0.0007 | 0.0059 | 268 | 0.0132 | 0.0143 |
| 0.5 (current) | 4439 | 0.0000 | n/a | 268 | 0.0000 | n/a |
| 0.6 | 4439 | 0.0007 | 0.0046 | 268 | -0.0094 | 0.0115 |
| 0.7 | 4439 | 0.0003 | 0.0082 | 268 | -0.0169 | 0.0210 |
| 0.8 | 4439 | -0.0019 | 0.0110 | 268 | -0.0235 | 0.0286 |

Winner 0.2; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.67 SE.

#### trend_floor

current 40; k comparisons 5; selection z 2.61; paired False; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 4480 | -0.0001 | 0.0006 | 270 | 0.0020 | 0.0019 |
| 20 | 4475 | -0.0003 | 0.0006 | 269 | 0.0024 | 0.0024 |
| 30 | 4475 | -0.0003 | 0.0006 | 269 | 0.0024 | 0.0024 |
| 40 (current) | 4439 | 0.0000 | n/a | 268 | 0.0000 | n/a |
| 50 | 4124 | -0.0015 | 0.0014 | 252 | -0.0017 | 0.0019 |
| 60 | 3870 | 0.0010 | 0.0017 | 238 | 0.0039 | 0.0058 |

Winner 60; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.61 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### trend_floor_underlying

current 40; k comparisons 5; selection z 2.61; paired False; iv_modelled False; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 4490 | 0.0036 | 0.0078 | 270 | -0.0370 | 0.0260 |
| 20 | 4485 | 0.0012 | 0.0069 | 269 | -0.0134 | 0.0077 |
| 30 | 4485 | 0.0012 | 0.0069 | 269 | -0.0134 | 0.0077 |
| 40 (current) | 4449 | 0.0000 | n/a | 268 | 0.0000 | n/a |
| 50 | 4132 | -0.0388 | 0.0388 | 252 | 0.0179 | 0.1609 |
| 60 | 3877 | 0.0089 | 0.0566 | 238 | 0.2200 | 0.1321 |

Winner 60; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.61 SE.

### Stop-premium report

threshold 0.6; distribution {"mean":0.20055,"n":5045,"p10":0.143088,"p25":0.162721,"p50":0.192319,"p75":0.234766,"p90":0.270707}; share passing {"0.6":1.0,"0.7":1.0,"0.8":1.0}

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| pass | 5045 | 0.0417 | 0.0169 | 0.5154 | -0.3007 | 0.0133 |
| caution | 0 | n/a | n/a | n/a | n/a | n/a |

### Fixed-k sensitivity (option-proxy return)

| k | part | n | mean | se (month) | skipped |
| --- | --- | --- | --- | --- | --- |
| vix_scaled | selection | 4439 | 0.0398 | 0.0143 | 0 |
| vix_scaled | heldout | 268 | 0.0357 | 0.0379 | 0 |
| k=1.0 | selection | 4437 | 0.0717 | 0.0152 | 2 |
| k=1.0 | heldout | 268 | 0.0345 | 0.0327 | 2 |
| k=1.2 | selection | 4439 | 0.0499 | 0.0141 | 0 |
| k=1.2 | heldout | 268 | 0.0282 | 0.0311 | 0 |
| k=1.4 | selection | 4439 | 0.0351 | 0.0140 | 0 |
| k=1.4 | heldout | 268 | 0.0250 | 0.0315 | 0 |

### VIX context

VIX-percentile tercile cuts (selection only): [22.222222,51.984127]. modelled IV derives from realised vol; no variance risk premium.

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| tercile low | 1698 | 0.0782 | 0.0622 | 0.5218 | -0.2404 | 0.0183 |
| tercile mid | 1585 | 0.0390 | 0.0392 | 0.5394 | -0.3178 | 0.0235 |
| tercile high | 1762 | 0.0090 | -0.0105 | 0.4875 | -0.3526 | 0.0258 |
| vix9d_over_vix backwardation | 823 | -0.0578 | -0.0565 | 0.4010 | -0.4260 | 0.0273 |
| vix9d_over_vix contango | 4118 | 0.0632 | 0.0483 | 0.5389 | -0.2846 | 0.0140 |
| vix_over_vix3m backwardation | 133 | -0.1074 | -0.0629 | 0.3910 | -0.5747 | 0.0205 |
| vix_over_vix3m contango | 4912 | 0.0458 | 0.0206 | 0.5187 | -0.2954 | 0.0135 |
| modelled IV gate pass | 4049 | 0.0453 | 0.0242 | 0.5216 | -0.3053 | 0.0134 |
| modelled IV gate caution | 697 | 0.0343 | -0.0097 | 0.4935 | -0.2673 | 0.0196 |
| modelled IV gate reject | 299 | 0.0112 | -0.0345 | 0.4816 | -0.3178 | 0.0320 |

Modelled IV gate thresholds {"caution_max":65,"max_iv_abs":70.0,"pass_max":44}; shares {"caution":0.138157,"pass":0.802577,"reject":0.059267}; share over max_iv_abs 0.0456.

### Shortlist cap (top-10 vs rank 11-20 vs top-20)

candidate dates 63; dates with >= 20 candidates 60; ranking score renormalised. live scan ranks on the composite score; the live top-10 can differ.

| part | comparison | n a | n b | diff of means | se (date-clustered) | thin |
| --- | --- | --- | --- | --- | --- | --- |
| selection | top10_vs_rank11_20 | 530 | 530 | 0.1060 | 0.4461 | True |
| selection | top10_vs_top20 | 530 | 1060 | 0.0530 | 0.2230 | True |
| heldout | top10_vs_rank11_20 | 30 | 30 | -1.3694 | 1.7600 | True |
| heldout | top10_vs_top20 | 30 | 60 | -0.6847 | 0.8800 | True |

## Swing|Bearish

### Ablation (one gate dropped; renormalised score, then composite)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| baseline (all entries) | 27238 | -0.3539 | -0.4306 | 0.4204 | -3.2512 | 0.1003 |
| renormalised / all_gates (9299 cand.) | 9299 | -0.4093 | -0.5331 | 0.4007 | -3.3004 | 0.1583 |
| renormalised / no_score_gate (20979 cand.) | 20979 | -0.3503 | -0.4367 | 0.4184 | -3.2584 | 0.1109 |
| renormalised / no_trend_gate (9320 cand.) | 9320 | -0.4096 | -0.5330 | 0.4008 | -3.2996 | 0.1581 |
| renormalised / no_gates (27238 cand.) | 27238 | -0.3539 | -0.4306 | 0.4204 | -3.2512 | 0.1003 |
| composite / all_gates (13503 cand.) | 13503 | -0.4101 | -0.5235 | 0.4044 | -3.3126 | 0.1347 |
| composite / no_score_gate (20979 cand.) | 20979 | -0.3503 | -0.4367 | 0.4184 | -3.2584 | 0.1109 |
| composite / no_trend_gate (13836 cand.) | 13836 | -0.4100 | -0.5209 | 0.4049 | -3.3117 | 0.1327 |
| composite / no_gates (27238 cand.) | 27238 | -0.3539 | -0.4306 | 0.4204 | -3.2512 | 0.1003 |

### Held-out and selection partitions

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| heldout baseline (n entries 1749) | 1749 | -0.4347 | -0.4745 | 0.3962 | -2.8777 | 0.2201 |
| heldout candidates | 706 | -0.6479 | -0.6180 | 0.3442 | -3.0016 | 0.2632 |
| other baseline (n entries 1721) | 1721 | -0.1349 | -0.0247 | 0.4956 | -2.8940 | 0.1761 |
| other candidates | 613 | -0.1035 | -0.0282 | 0.4927 | -2.5499 | 0.2370 |
| purged baseline (n entries 0) | 0 | n/a | n/a | n/a | n/a | n/a |
| purged candidates | 0 | n/a | n/a | n/a | n/a | n/a |
| selection baseline (n entries 23768) | 23768 | -0.3638 | -0.4577 | 0.4167 | -3.2904 | 0.1132 |
| selection candidates | 7980 | -0.4117 | -0.5621 | 0.3986 | -3.3539 | 0.1819 |

### Option proxy (default parameters)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| all_entries | 27036 | -0.1073 | -0.3478 | 0.2750 | -0.5981 | 0.0245 |
| candidates | 9215 | -0.1572 | -0.3879 | 0.2491 | -0.6270 | 0.0315 |
| selection | 7958 | -0.1549 | -0.3956 | 0.2503 | -0.6309 | 0.0357 |
| heldout | 706 | -0.2091 | -0.4057 | 0.2040 | -0.6220 | 0.0763 |

### Sweeps (selection / held-out / plateau)

#### atr

current 1.5/3; k comparisons 11; selection z 2.87; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 1/2 | 7958 | 0.0288 | 0.0174 | 706 | 0.1219 | 0.0321 |
| 1/2.5 | 7958 | 0.0234 | 0.0144 | 706 | 0.0921 | 0.0220 |
| 1/3 | 7958 | 0.0241 | 0.0119 | 706 | 0.0753 | 0.0223 |
| 1/4 | 7958 | 0.0285 | 0.0097 | 706 | 0.0535 | 0.0298 |
| 1.5/2 | 7958 | 0.0061 | 0.0097 | 706 | 0.0617 | 0.0275 |
| 1.5/2.5 | 7958 | -0.0002 | 0.0050 | 706 | 0.0183 | 0.0091 |
| 1.5/3 (current) | 7958 | 0.0000 | n/a | 706 | 0.0000 | n/a |
| 1.5/4 | 7958 | 0.0047 | 0.0074 | 706 | -0.0249 | 0.0177 |
| 2/2 | 7958 | -0.0035 | 0.0084 | 706 | 0.0332 | 0.0241 |
| 2/2.5 | 7958 | -0.0089 | 0.0064 | 706 | -0.0127 | 0.0165 |
| 2/3 | 7958 | -0.0078 | 0.0079 | 706 | -0.0322 | 0.0133 |
| 2/4 | 7958 | -0.0029 | 0.0148 | 706 | -0.0574 | 0.0229 |

Winner 1/2; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.87 SE.

#### dte

current 36; k comparisons 3; selection z 2.43; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 36 (current) | 7958 | 0.0000 | n/a | 706 | 0.0000 | n/a |
| 45 | 7958 | 0.0205 | 0.0031 | 706 | 0.0282 | 0.0037 |
| 60 | 7958 | 0.0419 | 0.0065 | 706 | 0.0576 | 0.0084 |
| 71 | 7958 | 0.0523 | 0.0083 | 706 | 0.0719 | 0.0110 |

Winner 71; plateau ok False (edge True; outer neighbours: none); verdict: peak, no recommendation; reasons: plateau rule failed.

#### score_floor_composite

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score composite.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 14915 | 0.0138 | 0.0060 | 1124 | 0.0143 | 0.0080 |
| 45 (current) | 11594 | 0.0000 | n/a | 935 | 0.0000 | n/a |
| 55 | 6953 | -0.0120 | 0.0097 | 616 | -0.0095 | 0.0194 |
| 65 | 866 | -0.0117 | 0.0543 | 86 | -0.0613 | 0.0745 |

Winner 35; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.43 SE.

#### score_floor_renormalised

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 11478 | 0.0152 | 0.0074 | 921 | 0.0018 | 0.0141 |
| 45 (current) | 7958 | 0.0000 | n/a | 706 | 0.0000 | n/a |
| 55 | 4172 | 0.0053 | 0.0152 | 395 | -0.0038 | 0.0162 |
| 65 | 406 | 0.0131 | 0.0653 | 28 | -0.0080 | 0.0921 |

Winner 35; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.43 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### target_delta

current 0.5; k comparisons 6; selection z 2.67; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0.2 | 7908 | -0.0455 | 0.0338 | 706 | -0.1018 | 0.0595 |
| 0.3 | 7953 | -0.0421 | 0.0179 | 706 | -0.0749 | 0.0356 |
| 0.4 | 7958 | -0.0239 | 0.0077 | 706 | -0.0389 | 0.0166 |
| 0.5 (current) | 7958 | 0.0000 | n/a | 706 | 0.0000 | n/a |
| 0.6 | 7958 | 0.0261 | 0.0063 | 706 | 0.0389 | 0.0150 |
| 0.7 | 7958 | 0.0527 | 0.0119 | 706 | 0.0763 | 0.0286 |
| 0.8 | 7958 | 0.0789 | 0.0170 | 706 | 0.1114 | 0.0410 |

Winner 0.8; plateau ok False (edge True; outer neighbours: none); verdict: peak, no recommendation; reasons: plateau rule failed.

#### trend_floor

current 30; k comparisons 5; selection z 2.61; paired False; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 7977 | 0.0002 | 0.0004 | 707 | -0.0005 | 0.0005 |
| 20 | 7958 | 0.0000 | 0.0000 | 706 | 0.0000 | 0.0000 |
| 30 (current) | 7958 | 0.0000 | n/a | 706 | 0.0000 | n/a |
| 40 | 7857 | -0.0010 | 0.0009 | 696 | -0.0027 | 0.0039 |
| 50 | 7249 | -0.0037 | 0.0041 | 664 | -0.0195 | 0.0061 |
| 60 | 6833 | -0.0052 | 0.0056 | 620 | -0.0316 | 0.0088 |

Winner 0; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.61 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### trend_floor_underlying

current 30; k comparisons 5; selection z 2.61; paired False; iv_modelled False; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 7999 | -0.0003 | 0.0014 | 707 | -0.0009 | 0.0008 |
| 20 | 7980 | 0.0000 | 0.0000 | 706 | 0.0000 | 0.0000 |
| 30 (current) | 7980 | 0.0000 | n/a | 706 | 0.0000 | n/a |
| 40 | 7879 | 0.0005 | 0.0038 | 696 | -0.0114 | 0.0128 |
| 50 | 7268 | 0.0001 | 0.0163 | 664 | -0.0785 | 0.0267 |
| 60 | 6852 | -0.0101 | 0.0235 | 620 | -0.1062 | 0.0482 |

Winner 40; plateau ok True (edge False; outer neighbours: 50 diff 0.0001 ok True); verdict: no evidence to change; reasons: selection diff below 2.61 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

### Stop-premium report

threshold 0.7; distribution {"mean":0.344444,"n":9215,"p10":0.229616,"p25":0.278459,"p50":0.34066,"p75":0.407572,"p90":0.466549}; share passing {"0.6":0.995985,"0.7":0.999674,"0.8":1.0}

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| pass | 9212 | -0.1572 | -0.3878 | 0.2490 | -0.6270 | 0.0315 |
| caution | 3 | -0.1105 | -0.4287 | 0.3333 | -0.7947 | 0.5172 |

### Fixed-k sensitivity (option-proxy return)

| k | part | n | mean | se (month) | skipped |
| --- | --- | --- | --- | --- | --- |
| vix_scaled | selection | 7958 | -0.1549 | 0.0357 | 0 |
| vix_scaled | heldout | 706 | -0.2091 | 0.0763 | 0 |
| k=1.0 | selection | 7958 | -0.1227 | 0.0417 | 0 |
| k=1.0 | heldout | 706 | -0.2012 | 0.1006 | 0 |
| k=1.2 | selection | 7958 | -0.1447 | 0.0354 | 0 |
| k=1.2 | heldout | 706 | -0.2102 | 0.0871 | 0 |
| k=1.4 | selection | 7958 | -0.1559 | 0.0309 | 0 |
| k=1.4 | heldout | 706 | -0.2120 | 0.0775 | 0 |

### VIX context

VIX-percentile tercile cuts (selection only): [36.507937,76.190476]. modelled IV derives from realised vol; no variance risk premium.

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| tercile low | 3093 | -0.1068 | -0.3186 | 0.2887 | -0.5550 | 0.0347 |
| tercile mid | 3070 | -0.1315 | -0.3712 | 0.2609 | -0.6149 | 0.0491 |
| tercile high | 3052 | -0.2341 | -0.4799 | 0.1969 | -0.6840 | 0.0729 |
| vix9d_over_vix backwardation | 3824 | -0.2319 | -0.4562 | 0.2066 | -0.6652 | 0.0554 |
| vix9d_over_vix contango | 5376 | -0.1038 | -0.3400 | 0.2798 | -0.5871 | 0.0363 |
| vix_over_vix3m backwardation | 1769 | -0.3185 | -0.5383 | 0.1577 | -0.7257 | 0.1077 |
| vix_over_vix3m contango | 7446 | -0.1188 | -0.3509 | 0.2707 | -0.5869 | 0.0286 |
| modelled IV gate pass | 3925 | -0.1390 | -0.4236 | 0.2573 | -0.6551 | 0.0386 |
| modelled IV gate caution | 3298 | -0.1587 | -0.3786 | 0.2498 | -0.6070 | 0.0360 |
| modelled IV gate reject | 1992 | -0.1904 | -0.3214 | 0.2314 | -0.5959 | 0.0423 |

Modelled IV gate thresholds {"caution_max":55,"max_iv_abs":70.0,"pass_max":34}; shares {"caution":0.357895,"pass":0.425936,"reject":0.216169}; share over max_iv_abs 0.1079.

### Shortlist cap (top-10 vs rank 11-20 vs top-20)

candidate dates 192; dates with >= 20 candidates 163; ranking score renormalised. live scan ranks on the composite score; the live top-10 can differ.

| part | comparison | n a | n b | diff of means | se (date-clustered) | thin |
| --- | --- | --- | --- | --- | --- | --- |
| selection | top10_vs_rank11_20 | 1390 | 1390 | 0.0349 | 0.1202 | False |
| selection | top10_vs_top20 | 1390 | 2780 | 0.0175 | 0.0601 | False |
| heldout | top10_vs_rank11_20 | 120 | 120 | -0.3900 | 0.2944 | True |
| heldout | top10_vs_top20 | 120 | 240 | -0.1950 | 0.1472 | True |

## Swing|Bullish

### Ablation (one gate dropped; renormalised score, then composite)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| baseline (all entries) | 27238 | 0.3539 | 0.4306 | 0.5782 | -2.6448 | 0.1003 |
| renormalised / all_gates (12636 cand.) | 12636 | 0.2970 | 0.3476 | 0.5631 | -2.6723 | 0.0898 |
| renormalised / no_score_gate (22879 cand.) | 22879 | 0.3128 | 0.3870 | 0.5699 | -2.6848 | 0.0993 |
| renormalised / no_trend_gate (12661 cand.) | 12661 | 0.2975 | 0.3478 | 0.5631 | -2.6728 | 0.0899 |
| renormalised / no_gates (27238 cand.) | 27238 | 0.3539 | 0.4306 | 0.5782 | -2.6448 | 0.1003 |
| composite / all_gates (17411 cand.) | 17411 | 0.3020 | 0.3589 | 0.5642 | -2.6963 | 0.0919 |
| composite / no_score_gate (22879 cand.) | 22879 | 0.3128 | 0.3870 | 0.5699 | -2.6848 | 0.0993 |
| composite / no_trend_gate (17737 cand.) | 17737 | 0.3045 | 0.3603 | 0.5647 | -2.6966 | 0.0925 |
| composite / no_gates (27238 cand.) | 27238 | 0.3539 | 0.4306 | 0.5782 | -2.6448 | 0.1003 |

### Held-out and selection partitions

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| heldout baseline (n entries 1749) | 1749 | 0.4347 | 0.4745 | 0.6026 | -2.1511 | 0.2201 |
| heldout candidates | 748 | 0.1668 | 0.1901 | 0.5441 | -2.4000 | 0.1867 |
| other baseline (n entries 1721) | 1721 | 0.1349 | 0.0247 | 0.5044 | -2.3563 | 0.1761 |
| other candidates | 747 | 0.1676 | 0.0689 | 0.5127 | -2.4982 | 0.1453 |
| purged baseline (n entries 0) | 0 | n/a | n/a | n/a | n/a | n/a |
| purged candidates | 0 | n/a | n/a | n/a | n/a | n/a |
| selection baseline (n entries 23768) | 23768 | 0.3638 | 0.4577 | 0.5817 | -2.7055 | 0.1132 |
| selection candidates | 11141 | 0.3144 | 0.3750 | 0.5677 | -2.6971 | 0.1007 |

### Option proxy (default parameters)

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| all_entries | 27033 | 0.0149 | -0.2156 | 0.3748 | -0.5571 | 0.0160 |
| candidates | 12554 | -0.0058 | -0.2253 | 0.3642 | -0.5475 | 0.0152 |
| selection | 11113 | -0.0015 | -0.2156 | 0.3695 | -0.5439 | 0.0165 |
| heldout | 748 | -0.0336 | -0.2703 | 0.3249 | -0.5631 | 0.0427 |

### Sweeps (selection / held-out / plateau)

#### atr

current 1.5/3; k comparisons 11; selection z 2.87; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 1/2 | 11113 | -0.0101 | 0.0085 | 748 | -0.0009 | 0.0203 |
| 1/2.5 | 11113 | -0.0020 | 0.0064 | 748 | 0.0024 | 0.0119 |
| 1/3 | 11113 | -0.0006 | 0.0049 | 748 | 0.0058 | 0.0117 |
| 1/4 | 11113 | 0.0067 | 0.0050 | 748 | -0.0021 | 0.0180 |
| 1.5/2 | 11113 | -0.0110 | 0.0052 | 748 | -0.0088 | 0.0180 |
| 1.5/2.5 | 11113 | -0.0016 | 0.0027 | 748 | -0.0039 | 0.0071 |
| 1.5/3 (current) | 11113 | 0.0000 | n/a | 748 | 0.0000 | n/a |
| 1.5/4 | 11113 | 0.0070 | 0.0037 | 748 | -0.0119 | 0.0152 |
| 2/2 | 11113 | -0.0110 | 0.0045 | 748 | -0.0117 | 0.0163 |
| 2/2.5 | 11113 | -0.0009 | 0.0029 | 748 | -0.0088 | 0.0075 |
| 2/3 | 11113 | 0.0014 | 0.0032 | 748 | -0.0030 | 0.0106 |
| 2/4 | 11113 | 0.0085 | 0.0058 | 748 | -0.0152 | 0.0208 |

Winner 2/4; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.87 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### dte

current 36; k comparisons 3; selection z 2.43; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 36 (current) | 11113 | 0.0000 | n/a | 748 | 0.0000 | n/a |
| 45 | 11113 | 0.0115 | 0.0029 | 748 | 0.0155 | 0.0086 |
| 60 | 11113 | 0.0219 | 0.0059 | 748 | 0.0304 | 0.0177 |
| 71 | 11113 | 0.0263 | 0.0075 | 748 | 0.0371 | 0.0222 |

Winner 71; plateau ok False (edge True; outer neighbours: none); verdict: peak, no recommendation; reasons: plateau rule failed.

#### score_floor_composite

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score composite.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 18072 | 0.0029 | 0.0040 | 1230 | -0.0090 | 0.0070 |
| 45 (current) | 15284 | 0.0000 | n/a | 1017 | 0.0000 | n/a |
| 55 | 9559 | -0.0069 | 0.0052 | 613 | -0.0216 | 0.0164 |
| 65 | 772 | -0.0282 | 0.0267 | 45 | 0.1018 | 0.0940 |

Winner 35; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.43 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### score_floor_renormalised

current 45; k comparisons 3; selection z 2.43; paired False; iv_modelled True; no_effect False; verdict cap thin; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 35 | 15128 | 0.0042 | 0.0042 | 1009 | 0.0279 | 0.0072 |
| 45 (current) | 11113 | 0.0000 | n/a | 748 | 0.0000 | n/a |
| 55 | 5910 | -0.0081 | 0.0073 | 346 | 0.0156 | 0.0334 |
| 65 | 341 | -0.0585 | 0.0297 | 13 | 0.2849 | 0.1234 |

Winner 35; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.43 SE.

#### target_delta

current 0.5; k comparisons 6; selection z 2.67; paired True; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0.2 | 11003 | -0.0853 | 0.0134 | 744 | -0.0827 | 0.0336 |
| 0.3 | 11090 | -0.0489 | 0.0073 | 748 | -0.0475 | 0.0196 |
| 0.4 | 11109 | -0.0211 | 0.0032 | 748 | -0.0208 | 0.0087 |
| 0.5 (current) | 11113 | 0.0000 | n/a | 748 | 0.0000 | n/a |
| 0.6 | 11113 | 0.0152 | 0.0026 | 748 | 0.0160 | 0.0072 |
| 0.7 | 11113 | 0.0251 | 0.0048 | 748 | 0.0278 | 0.0134 |
| 0.8 | 11113 | 0.0300 | 0.0067 | 748 | 0.0357 | 0.0187 |

Winner 0.8; plateau ok False (edge True; outer neighbours: none); verdict: peak, no recommendation; reasons: plateau rule failed.

#### trend_floor

current 30; k comparisons 5; selection z 2.61; paired False; iv_modelled True; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 11136 | 0.0001 | 0.0003 | 749 | -0.0006 | 0.0006 |
| 20 | 11113 | 0.0000 | 0.0000 | 748 | 0.0000 | 0.0000 |
| 30 (current) | 11113 | 0.0000 | n/a | 748 | 0.0000 | n/a |
| 40 | 11002 | -0.0010 | 0.0007 | 735 | -0.0031 | 0.0042 |
| 50 | 10541 | -0.0024 | 0.0019 | 706 | -0.0005 | 0.0066 |
| 60 | 10138 | -0.0030 | 0.0028 | 679 | -0.0092 | 0.0093 |

Winner 0; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.61 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

#### trend_floor_underlying

current 30; k comparisons 5; selection z 2.61; paired False; iv_modelled False; no_effect False; verdict cap None; selection score renormalised.

| Point | sel n | sel diff | sel se | held-out n | held-out diff | held-out se |
| --- | --- | --- | --- | --- | --- | --- |
| 0 | 11165 | 0.0003 | 0.0011 | 749 | 0.0039 | 0.0040 |
| 20 | 11141 | 0.0000 | 0.0000 | 748 | 0.0000 | 0.0000 |
| 30 (current) | 11141 | 0.0000 | n/a | 748 | 0.0000 | n/a |
| 40 | 11030 | -0.0030 | 0.0024 | 735 | -0.0153 | 0.0116 |
| 50 | 10568 | 0.0031 | 0.0086 | 706 | 0.0053 | 0.0209 |
| 60 | 10165 | 0.0065 | 0.0134 | 679 | -0.0276 | 0.0431 |

Winner 60; plateau ok False (edge True; outer neighbours: none); verdict: no evidence to change; reasons: selection diff below 2.61 SE; held-out diff not > 0 with 1-SE lower bound >= 0 and n >= 60.

### Stop-premium report

threshold 0.7; distribution {"mean":0.38108,"n":12554,"p10":0.271579,"p25":0.315017,"p50":0.373746,"p75":0.442707,"p90":0.504445}; share passing {"0.6":0.989246,"0.7":0.998726,"0.8":1.0}

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| pass | 12538 | -0.0060 | -0.2254 | 0.3639 | -0.5471 | 0.0152 |
| caution | 16 | 0.1729 | 0.2219 | 0.5625 | -0.8151 | 0.2412 |

### Fixed-k sensitivity (option-proxy return)

| k | part | n | mean | se (month) | skipped |
| --- | --- | --- | --- | --- | --- |
| vix_scaled | selection | 11113 | -0.0015 | 0.0165 | 0 |
| vix_scaled | heldout | 748 | -0.0336 | 0.0427 | 0 |
| k=1.0 | selection | 11107 | 0.0816 | 0.0215 | 6 |
| k=1.0 | heldout | 748 | -0.0045 | 0.0414 | 6 |
| k=1.2 | selection | 11111 | 0.0226 | 0.0169 | 2 |
| k=1.2 | heldout | 748 | -0.0471 | 0.0320 | 2 |
| k=1.4 | selection | 11113 | -0.0163 | 0.0139 | 0 |
| k=1.4 | heldout | 748 | -0.0742 | 0.0263 | 0 |

### VIX context

VIX-percentile tercile cuts (selection only): [18.253968,51.190476]. modelled IV derives from realised vol; no variance risk premium.

| Arm | n | mean | median | hit rate | p10 | se (month) |
| --- | --- | --- | --- | --- | --- | --- |
| tercile low | 4146 | -0.0163 | -0.2215 | 0.3570 | -0.5231 | 0.0255 |
| tercile mid | 4088 | -0.0018 | -0.2261 | 0.3633 | -0.5308 | 0.0265 |
| tercile high | 4320 | 0.0005 | -0.2266 | 0.3720 | -0.5862 | 0.0280 |
| vix9d_over_vix backwardation | 2785 | -0.0194 | -0.2477 | 0.3601 | -0.5675 | 0.0304 |
| vix9d_over_vix contango | 9675 | -0.0005 | -0.2187 | 0.3657 | -0.5424 | 0.0177 |
| vix_over_vix3m backwardation | 629 | 0.0122 | -0.2120 | 0.3831 | -0.5900 | 0.0927 |
| vix_over_vix3m contango | 11925 | -0.0067 | -0.2262 | 0.3632 | -0.5459 | 0.0153 |
| modelled IV gate pass | 7015 | 0.0215 | -0.2458 | 0.3758 | -0.5693 | 0.0211 |
| modelled IV gate caution | 3694 | -0.0301 | -0.2189 | 0.3538 | -0.5226 | 0.0156 |
| modelled IV gate reject | 1845 | -0.0611 | -0.1959 | 0.3409 | -0.5067 | 0.0200 |

Modelled IV gate thresholds {"caution_max":55,"max_iv_abs":70.0,"pass_max":34}; shares {"caution":0.294249,"pass":0.558786,"reject":0.146965}; share over max_iv_abs 0.0727.

### Shortlist cap (top-10 vs rank 11-20 vs top-20)

candidate dates 192; dates with >= 20 candidates 182; ranking score renormalised. live scan ranks on the composite score; the live top-10 can differ.

| part | comparison | n a | n b | diff of means | se (date-clustered) | thin |
| --- | --- | --- | --- | --- | --- | --- |
| selection | top10_vs_rank11_20 | 1590 | 1590 | -0.0854 | 0.0880 | False |
| selection | top10_vs_top20 | 1590 | 3180 | -0.0427 | 0.0440 | False |
| heldout | top10_vs_rank11_20 | 110 | 110 | -0.3329 | 0.3921 | True |
| heldout | top10_vs_top20 | 110 | 220 | -0.1665 | 0.1960 | True |

