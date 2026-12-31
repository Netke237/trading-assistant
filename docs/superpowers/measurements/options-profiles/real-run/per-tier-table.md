REAL DATA

# Per-tier table (all 18 profiles)

Bullish and Bearish side by side. The three tiers of one horizon + direction see the same underlying candidates by construction (tier identity check below); only the shortlist cap and the option-liquidity overrides differ.

Tier identity check: tiers identical on the underlying = True; unexpected differences = [].

| Horizon | Tier | Profiles | Shortlist cap | Liquidity overrides (judgement-only) | Bullish candidates (renorm / composite) | Bullish mean fwd ATR | Bullish shortlist effect | Bearish candidates (renorm / composite) | Bearish mean fwd ATR | Bearish shortlist effect | Bars-measurable tier effect |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Intraday | Loose | Intraday_Loose_Bullish, Intraday_Loose_Bearish | 20 | {"max_bid_ask_spread_pct":0.3,"min_open_interest":75,"min_volume":0,"preferred_oi_min":75,"preferred_spread_pct_max":0.3,"preferred_volume_min":20} | 64545 / 75973 | 0.0506 | dates>=20 770; top10-top20 -0.0035 (se 0.0088) | 50760 / 62733 | -0.0508 | dates>=20 760; top10-top20 -0.0085 (se 0.0082) | shortlist cap only (see 2.7); liquidity: judgement-only |
| Intraday | Baseline | Intraday_Baseline_Bullish, Intraday_Baseline_Bearish | 10 | {} | 64545 / 75973 | 0.0506 | dates>=20 770; top10-top20 -0.0035 (se 0.0088) | 50760 / 62733 | -0.0508 | dates>=20 760; top10-top20 -0.0085 (se 0.0082) | shortlist cap only (see 2.7); liquidity: judgement-only |
| Intraday | Restrictive | Intraday_Restrictive_Bullish, Intraday_Restrictive_Bearish | 10 | {"max_bid_ask_spread_pct":0.08,"min_open_interest":1000,"min_volume":200} | 64545 / 75973 | 0.0506 | dates>=20 770; top10-top20 -0.0035 (se 0.0088) | 50760 / 62733 | -0.0508 | dates>=20 760; top10-top20 -0.0085 (se 0.0082) | shortlist cap only (see 2.7); liquidity: judgement-only |
| Swing | Loose | Swing_Loose_Bullish, Swing_Loose_Bearish | 20 | {"max_bid_ask_spread_pct":0.3,"min_open_interest":75,"min_volume":0,"preferred_oi_min":75,"preferred_spread_pct_max":0.3,"preferred_volume_min":20} | 12636 / 17411 | 0.2970 | dates>=20 182; top10-top20 -0.0427 (se 0.0440) | 9299 / 13503 | -0.4093 | dates>=20 163; top10-top20 0.0175 (se 0.0601) | shortlist cap only (see 2.7); liquidity: judgement-only |
| Swing | Baseline | Swing_Baseline_Bullish, Swing_Baseline_Bearish | 10 | {} | 12636 / 17411 | 0.2970 | dates>=20 182; top10-top20 -0.0427 (se 0.0440) | 9299 / 13503 | -0.4093 | dates>=20 163; top10-top20 0.0175 (se 0.0601) | shortlist cap only (see 2.7); liquidity: judgement-only |
| Swing | Restrictive | Swing_Restrictive_Bullish, Swing_Restrictive_Bearish | 10 | {"max_bid_ask_spread_pct":0.08,"min_open_interest":1000,"min_volume":200} | 12636 / 17411 | 0.2970 | dates>=20 182; top10-top20 -0.0427 (se 0.0440) | 9299 / 13503 | -0.4093 | dates>=20 163; top10-top20 0.0175 (se 0.0601) | shortlist cap only (see 2.7); liquidity: judgement-only |
| SemiAnnual | Loose | SemiAnnual_Loose_Bullish, SemiAnnual_Loose_Bearish | 20 | {"max_bid_ask_spread_pct":0.3,"min_open_interest":75,"min_volume":0,"preferred_oi_min":75,"preferred_spread_pct_max":0.3,"preferred_volume_min":20} | 5055 / 5852 | 1.8000 | dates>=20 60; top10-top20 0.0530 (se 0.2230) | 3654 / 4307 | -2.2922 | dates>=20 57; top10-top20 -0.2847 (se 0.2846) | shortlist cap only (see 2.7); liquidity: judgement-only |
| SemiAnnual | Baseline | SemiAnnual_Baseline_Bullish, SemiAnnual_Baseline_Bearish | 10 | {} | 5055 / 5852 | 1.8000 | dates>=20 60; top10-top20 0.0530 (se 0.2230) | 3654 / 4307 | -2.2922 | dates>=20 57; top10-top20 -0.2847 (se 0.2846) | shortlist cap only (see 2.7); liquidity: judgement-only |
| SemiAnnual | Restrictive | SemiAnnual_Restrictive_Bullish, SemiAnnual_Restrictive_Bearish | 10 | {"max_bid_ask_spread_pct":0.08,"min_open_interest":1000,"min_volume":50} | 5055 / 5852 | 1.8000 | dates>=20 60; top10-top20 0.0530 (se 0.2230) | 3654 / 4307 | -2.2922 | dates>=20 57; top10-top20 -0.2847 (se 0.2846) | shortlist cap only (see 2.7); liquidity: judgement-only |

## Gate funnel per horizon + direction

| Group | entries (bars ok) | pass score (renorm) | pass trend | candidates (renorm) | candidates (composite) | grid dates |
| --- | --- | --- | --- | --- | --- | --- |
| Intraday/Bearish | 114230 | 50760 | 114230 | 50760 | 62733 | 805 |
| Intraday/Bullish | 114230 | 64545 | 114230 | 64545 | 75973 | 805 |
| SemiAnnual/Bearish | 8927 | 3704 | 4581 | 3654 | 4307 | 64 |
| SemiAnnual/Bullish | 8927 | 5101 | 6125 | 5055 | 5852 | 64 |
| Swing/Bearish | 27238 | 9320 | 20979 | 9299 | 13503 | 192 |
| Swing/Bullish | 27238 | 12661 | 22879 | 12636 | 17411 | 192 |
