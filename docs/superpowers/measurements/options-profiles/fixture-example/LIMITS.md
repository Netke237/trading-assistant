FIXTURE - NOT EVIDENCE

# Limits of this study

Every figure in these files is a bars-only estimate. Read the verdicts with these limits in mind.

1. No real bid/ask or spread: ideal mid fills on both sides; option liquidity tiers (spread, volume, open interest) are judgement-only.
2. No IV crush and no earnings: earnings dates are not stored, so event windows are judgement-only and earnings gaps sit inside the ATR outcomes.
3. No skew: flat-smile Black-Scholes, one IV per contract.
4. No dividends in the Black-Scholes repricing.
5. IV is modelled from realised vol and the VIX / SPY ratio, not real option IV: every IV-path value (IV thresholds, stop-premium fractions, delta bands, DTE bands, max_iv_abs) is at most thin.
6. Daily bars only: a stop or target touched on a bar is assumed filled at the level and intrabar order is unknown, so both touched on one bar means stop-first.
7. Hold is in calendar days mapped to the first trading bar on or after the exit date.
8. Survivorship: the stored universe is the current one; names that dropped out are absent, which biases bullish results up.
9. The score is computed without earnings or IV inputs: the event rule returns PASS 90 (live scoring can give REJECT 5 inside the window) and the vol rule CAUTION 50, so the composite is on a different scale from live scores; the renormalised score (trend / pullback / trigger only) is reported alongside and min_stock_score is capped at thin.
10. Continuous strikes and DTE: option expiry listing granularity is ignored.
11. Single regime sample: 2010-2026 is bull-dominant.
12. Shortlist study uses a deterministic symbol subset unless --max-symbols 0 is given.
13. Live IV evidence stays with #189.
