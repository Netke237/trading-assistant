# Options search profiles: offline measurement (#712, OPTIONS-PROFILES-MEASURE)

**Status: real-data offline run complete (2026-12-25, `--max-symbols 150`, #717); NO profile, `scoring_rules.yaml` or `contract_rules.yaml` value was changed.** Results are in `real-run/` (`measured 12`, `thin 59`, `judgement-only 25`, `0` candidate changes). `fixture-example/` remains as a synthetic-data demonstration headed `FIXTURE - NOT EVIDENCE`.

## Real-run summary (2026-12-25, `real-run/`)
- Universe: 150 deterministic symbols from local Postgres `ohlcv_daily` (2009-12-29 to 2026-12-24; selection `<= 2024-12-31`, held-out `2025`), CBOE VIX/VIX9D/VIX3M closes from `data/`. Runtime: ~188 min single-threaded (EXIT=0).
- Script fix required for real data: `compute_outcome` now skips entries whose exit bar jumps more than `MAX_EXIT_GAP_DAYS` (10 calendar days) past `hold_max` (catching delisting/acquisition gaps such as `ANSS` 204d, `SGEN` 759d, and `FERG` 41d/50d), and `price_entry` returns `{"skipped": "no_data"}` when `rem_T <= 0` instead of asserting.
- **Tier identity:** `tiers_identical_on_underlying = True` (all 3 tiers see identical underlying candidates; only liquidity overrides and `shortlistMaxCandidates` differ).
- **Verdicts (`real-run/verdicts.md`):**
  - **12 `measured` (`keep`):** all 6 `direction_conviction` values (`Intraday` n/a, `Swing` 30.0, `SemiAnnual` 40.0) and all 6 `Intraday` `shortlist_cap` values (`Loose` 20, `Baseline` 10, `Restrictive` 10; 661–672 sel / 49 held-out dates).
  - **59 `thin` (`no evidence to change`):** all option-proxy values (`atr_target_stop`, `dte_multiplier`, `dte_band`, `dte_static_limits`, `delta_hard`, `delta_preferred`, `stop_premium_fraction`, `iv_abs_thresholds`, `max_iv_abs`), `min_stock_score` (no earnings/IV inputs), `hold_bounds` (outcome window, no sweep), and `Swing`/`SemiAnnual` `shortlist_cap`.
  - **25 `judgement-only` (`Kenneth decides`):** `liquidity` (all 9 group/tier cells), `event_windows` (3), `iv_rank_thresholds` (3), `fundamentals_gate` (3), `confidence_gate` (3), `spreads_block` (3), and `universe/global` (1).
- **Note on `--max-symbols 0` for `shortlist_cap`:** `Swing` (stride 21, 11–12 held-out dates in 2025 vs floor 20) and `SemiAnnual` (stride 63, 49–53 selection dates vs floor 60) are structurally date-limited by their strides, not just symbol count.
- **Data-quality finding (separate follow-up, not fixed here):** `SGEN` (171 rows `>= 2025-07-01`, 759d gap) and `ANSS` (178 rows `>= 2025-07-01`, 204d gap) contain flat `volume=0` post-acquisition bars in 2026 inside `ohlcv_daily`.

## What it measures, and what it cannot
- The three tiers (Loose / Baseline / Restrictive) differ only in option-liquidity overrides (spread, volume, open interest) and in `shortlistMaxCandidates` (Loose 20, Baseline and Restrictive 10). SemiAnnual event windows (7/30) are equal across tiers. So from stored daily bars the only tier effect measurable is the shortlist cap (top-10 vs ranks 11-20); liquidity tiers need historical option chains and are `judgement-only`.
- Underlying-side gates (score floor 45, trend floors, ATR target/stop, hold bounds) are measured on ATR-unit outcomes with a purged selection set and a held-out year (2025).
- Option-side values (delta and DTE bands, stop-premium fractions, IV thresholds) go through a Black-Scholes proxy with a modelled IV, so they are capped at `thin`.
- Full limits: `fixture-example/LIMITS.md` (text identical for real runs).

## The real run (Kenneth's step, after #115 releases the machine)
Read-only: the script opens its connection with `default_transaction_read_only=on`, issues only SELECTs, and never prints the URL. Needs `DATABASE_URL` in the environment (Python 3.11, from the repo root):

```powershell
$env:DATABASE_URL = "<postgresql+asyncpg or postgresql URL from the repo-root .env>"
python backend/scripts/options_profiles_offline_study.py --db-url-env DATABASE_URL --vix-dir docs/superpowers/measurements/options-profiles/data --max-symbols 150 --out docs/superpowers/measurements/options-profiles/real-run
```

Use `--max-symbols 0` for the full ~540 symbols (needed if the shortlist study reports `thin`). Expect a long run (score_stock is called per symbol, grid date and direction; progress goes to stderr). Commit the `real-run/` folder, then fill the verdicts in a follow-up change; adopting any value is Kenneth's decision.

## Files
- `data/` CBOE VIX, VIX9D, VIX3M closes (free CSV) with `MANIFEST.json` (sha256, source, retrieval date).
- `fixture-example/` synthetic demonstration output: `results.json`, `per-tier-table.md`, `verdicts.md`, `sweeps.md`, `LIMITS.md`.
- `real-run/` real Postgres daily-bars output (2026-12-25, `--max-symbols 150`, #717): `results.json`, `per-tier-table.md`, `verdicts.md`, `sweeps.md`, `LIMITS.md`.

## Position / Quarterly / Annual (recommendation only, not created here)
These presets have no profiles today and score as Position. The study's Position (SemiAnnual) measurements transfer for underlying-side gates (trend floor, ATR target/stop) but not for hold or DTE values, which depend on the preset's own hold length. Recommend: after the real run, decide whether to create profiles for them; if so, run the study with their own hold bounds before choosing values.
