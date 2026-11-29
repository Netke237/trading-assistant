# Options search profiles: offline measurement (#712, OPTIONS-PROFILES-MEASURE)

**Status: tooling built and tested; NO real-data evidence exists yet.** `fixture-example/` is a synthetic-data demonstration of the output format and is headed `FIXTURE - NOT EVIDENCE`. Every verdict below the real run is `pending real run`. No profile, `scoring_rules.yaml` or `contract_rules.yaml` value was changed by this phase.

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

## Position / Quarterly / Annual (recommendation only, not created here)
These presets have no profiles today and score as Position. The study's Position (SemiAnnual) measurements transfer for underlying-side gates (trend floor, ATR target/stop) but not for hold or DTE values, which depend on the preset's own hold length. Recommend: after the real run, decide whether to create profiles for them; if so, run the study with their own hold bounds before choosing values.
