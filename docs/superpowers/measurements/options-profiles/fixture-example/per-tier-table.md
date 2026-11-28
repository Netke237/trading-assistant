FIXTURE - NOT EVIDENCE

# Per-tier table (all 18 profiles)

Bullish and Bearish side by side. The three tiers of one horizon + direction see the same underlying candidates by construction (tier identity check below); only the shortlist cap and the option-liquidity overrides differ.

Tier identity check: tiers identical on the underlying = True; unexpected differences = [].

| Horizon | Tier | Profiles | Shortlist cap | Liquidity overrides (judgement-only) | Bullish candidates (renorm / composite) | Bullish mean fwd ATR | Bullish shortlist effect | Bearish candidates (renorm / composite) | Bearish mean fwd ATR | Bearish shortlist effect | Bars-measurable tier effect |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Intraday | Loose | Intraday_Loose_Bullish, Intraday_Loose_Bearish | 20 | {"max_bid_ask_spread_pct":0.3,"min_open_interest":75,"min_volume":0,"preferred_oi_min":75,"preferred_spread_pct_max":0.3,"preferred_volume_min":20} | 194 / 246 | 0.1567 | dates>=20 0; top10-top20 n/a (se n/a) | 197 / 240 | -0.0886 | dates>=20 0; top10-top20 n/a (se n/a) | shortlist cap only (see 2.7); liquidity: judgement-only |
| Intraday | Baseline | Intraday_Baseline_Bullish, Intraday_Baseline_Bearish | 10 | {} | 194 / 246 | 0.1567 | dates>=20 0; top10-top20 n/a (se n/a) | 197 / 240 | -0.0886 | dates>=20 0; top10-top20 n/a (se n/a) | shortlist cap only (see 2.7); liquidity: judgement-only |
| Intraday | Restrictive | Intraday_Restrictive_Bullish, Intraday_Restrictive_Bearish | 10 | {"max_bid_ask_spread_pct":0.08,"min_open_interest":1000,"min_volume":200} | 194 / 246 | 0.1567 | dates>=20 0; top10-top20 n/a (se n/a) | 197 / 240 | -0.0886 | dates>=20 0; top10-top20 n/a (se n/a) | shortlist cap only (see 2.7); liquidity: judgement-only |
| Swing | Loose | Swing_Loose_Bullish, Swing_Loose_Bearish | 20 | {"max_bid_ask_spread_pct":0.3,"min_open_interest":75,"min_volume":0,"preferred_oi_min":75,"preferred_spread_pct_max":0.3,"preferred_volume_min":20} | 88 / 120 | 0.3174 | dates>=20 0; top10-top20 n/a (se n/a) | 64 / 106 | -0.4343 | dates>=20 0; top10-top20 n/a (se n/a) | shortlist cap only (see 2.7); liquidity: judgement-only |
| Swing | Baseline | Swing_Baseline_Bullish, Swing_Baseline_Bearish | 10 | {} | 88 / 120 | 0.3174 | dates>=20 0; top10-top20 n/a (se n/a) | 64 / 106 | -0.4343 | dates>=20 0; top10-top20 n/a (se n/a) | shortlist cap only (see 2.7); liquidity: judgement-only |
| Swing | Restrictive | Swing_Restrictive_Bullish, Swing_Restrictive_Bearish | 10 | {"max_bid_ask_spread_pct":0.08,"min_open_interest":1000,"min_volume":200} | 88 / 120 | 0.3174 | dates>=20 0; top10-top20 n/a (se n/a) | 64 / 106 | -0.4343 | dates>=20 0; top10-top20 n/a (se n/a) | shortlist cap only (see 2.7); liquidity: judgement-only |
| SemiAnnual | Loose | SemiAnnual_Loose_Bullish, SemiAnnual_Loose_Bearish | 20 | {"max_bid_ask_spread_pct":0.3,"min_open_interest":75,"min_volume":0,"preferred_oi_min":75,"preferred_spread_pct_max":0.3,"preferred_volume_min":20} | 52 / 62 | 1.4989 | dates>=20 0; top10-top20 n/a (se n/a) | 32 / 40 | -1.8034 | dates>=20 0; top10-top20 n/a (se n/a) | shortlist cap only (see 2.7); liquidity: judgement-only |
| SemiAnnual | Baseline | SemiAnnual_Baseline_Bullish, SemiAnnual_Baseline_Bearish | 10 | {} | 52 / 62 | 1.4989 | dates>=20 0; top10-top20 n/a (se n/a) | 32 / 40 | -1.8034 | dates>=20 0; top10-top20 n/a (se n/a) | shortlist cap only (see 2.7); liquidity: judgement-only |
| SemiAnnual | Restrictive | SemiAnnual_Restrictive_Bullish, SemiAnnual_Restrictive_Bearish | 10 | {"max_bid_ask_spread_pct":0.08,"min_open_interest":1000,"min_volume":50} | 52 / 62 | 1.4989 | dates>=20 0; top10-top20 n/a (se n/a) | 32 / 40 | -1.8034 | dates>=20 0; top10-top20 n/a (se n/a) | shortlist cap only (see 2.7); liquidity: judgement-only |

## Gate funnel per horizon + direction

| Group | entries (bars ok) | pass score (renorm) | pass trend | candidates (renorm) | candidates (composite) | grid dates |
| --- | --- | --- | --- | --- | --- | --- |
| Intraday/Bearish | 378 | 197 | 378 | 197 | 240 | 63 |
| Intraday/Bullish | 378 | 194 | 378 | 194 | 246 | 63 |
| SemiAnnual/Bearish | 90 | 34 | 44 | 32 | 40 | 16 |
| SemiAnnual/Bullish | 90 | 53 | 66 | 52 | 62 | 16 |
| Swing/Bearish | 186 | 64 | 155 | 64 | 106 | 32 |
| Swing/Bullish | 186 | 88 | 156 | 88 | 120 | 32 |
