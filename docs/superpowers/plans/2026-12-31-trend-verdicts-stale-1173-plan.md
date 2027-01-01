# TREND-VERDICTS-STALE-1173: move the trend code out of the verdict-locked files (#1173, option A)

Branch: `board/trend-verdicts-stale-3548c228`, cut from `origin/integration/trend-validation-875`.
PR target: the integration branch, never `main`.

## Problem

60 of 60 stock verdict cells read stale on the integration branch. The causes are three
whole-file members of `backend/config/verdict_files.lock.json`:
`app/data/confidence_cache.py`, `app/scoring/stock_scorer.py`,
`app/services/horizon_profiles.py`. The recorded hashes equal the `origin/main` versions
(`stale_members` computed from `origin/main` blobs returns nothing).

A `file:` member hashes the whole LF-normalised file, so the only way to keep the results valid
is that these three files are byte-identical to `origin/main`.

## Change

1. Restore the three files to `origin/main` content (`git checkout origin/main -- <3 files>`).
2. New `backend/app/scoring/trend_dispatch.py` (imported by no lock member):
   - `score_stock(...)`: same signature as the integration branch's version (classic arguments
     plus the keyword-only `horizon_preset, bars_timeframe, trend_bars,
     sector_benchmark_candles, primary_series_bars, trend_methods_config,
     allow_trial_multi_factor`).
   - Effective method: `str(overrides["trend_method"])` if the key is present, else the horizon
     config's `trend.method`, default `additive`.
   - `additive` / `crossover` / `relative_strength`: return `stock_scorer.score_stock(...)`
     with the classic arguments, untouched.
   - `multi_factor` or unknown: call the classic scorer with the `trend_method` override
     removed (so pullback, trigger, event, vol and every gate are computed by the unchanged
     code), then replace only the trend rule:
     * recompute `unrounded_score`, `score`, `raw_status` from the card's own weights;
     * rebuild the caps chain: the trend cap (`trend_method_gate` REJECT,
       `multi_factor_incomplete` CAUTION or `trend_alignment` CAUTION) comes first, then the
       classic caps in their order, each `before`/`after` recomputed with `_worse`;
     * replace `components["trend"]` (config = frozen multi-factor config, or `{}`; for an
       unknown method the horizon trend config with `method` set to that string and the
       crossover `ma_type`);
     * set `trend_score_withheld` / `composite_score_unavailable` as today.
   - `_trend_multi_factor`, `rule_trend` (the dispatch with the unknown-method REJECT), the
     reason/alignment constants move here unchanged.
3. New `backend/app/services/horizon_request.py`: `PRESET_HOLD_RANGES`,
   `PRESET_SCORING_HORIZON`, `scoring_horizon_for_hold`, `check_horizon_settings`,
   `effective_horizon_preset`. Imports from `horizon_profiles`; repeats no value it can import
   (`_INTRADAY_HOLD_MAX` is imported; `_SWING_HOLD_MAX = 20` is defined here).
4. New `backend/app/data/confidence_settled.py`: `set_cached_if_settled`, calling
   `confidence_cache.set_cached`. The `is_settled_input` flag of `set_cached` is dropped: no
   production code passes it.
5. Callers: `routers/scan.py` and `routers/stock_scan.py` import `score_stock` from
   `trend_dispatch`; `stock_scan.py` imports `effective_horizon_preset` from `horizon_request`
   (same local alias); `schemas/scan.py` imports `check_horizon_settings` from
   `horizon_request`. None of the four symbols hashed from `stock_scan.py` changes.
6. Tests: repoint imports to the new modules. Expected values stay. In
   `test_horizon_settings_contract.py::test_classic_reads_no_new_field` the allowed mirror
   file becomes `services/horizon_request.py`. `set_cached(..., is_settled_input=False)`
   test is replaced by the `set_cached_if_settled` refusal it already covers.

Not touched: the lock list, `verdict_files.py`, `horizon_verdicts.yaml`, `strategy_params.yaml`,
numeric pins, the tuning.

## Config may only name a classic method (plan audit round 1)

Restored code that calls `stock_scorer.score_stock` directly (tuner gates, `signal_confidence`,
scorer research) scores `multi_factor` or an unknown method as crossover, as on `main`. A
re-tune after such a config edit would give fresh-reading cells that are evidence about another
rule than the live scan trades. So `trend_dispatch` accepts `multi_factor` **only from the
request override**. When there is no override and the horizon config's `trend.method` is not
`additive` / `crossover` / `relative_strength` (including `multi_factor`), the trend rule is
unmeasured REJECT, reason `unknown_trend_method` (the `trend_method_gate` cap), even with
multi-factor enabled. Making `multi_factor` a config default later needs the tuner to support
it first; that is a separate change.

For a request override the direct callers are not reached: none of them passes a user's
`trend_method`.

## Tests (test-first)

- New `tests/test_verdict_locked_files.py`:
  - every committed cell has no stale members (`horizon_verdicts.stale_members`);
  - `verdict_files.py` regeneration equals the committed lock (already covered; do not duplicate);
  - no lock member imports `trend_dispatch`, `horizon_request`, `confidence_settled` or
    `trend_methods`;
  - AST check: no router imports `score_stock` from `stock_scorer`.
- A horizon config naming `multi_factor` (enabled, trial allowed) gives REJECT
  `unknown_trend_method` in the wrapper.
- Dispatch: for each classic method the wrapper card equals the classic card
  (`evaluated_at` aside); multi_factor / unknown cards keep today's status, score, caps,
  components and flags (existing parity tests, repointed, plus one case with trend cap and a
  pullback veto, confidence, regime and fundamentals gates together to pin the caps chain).
- One-off check in the PR evidence (not committed): a differential run of the integration
  branch's `score_stock` (`git show cc491ac85:...`) against the wrapper over random bars, all
  methods, all gate combinations: identical cards apart from `evaluated_at`.

## Acceptance

- `stale_members` empty for all 60 cells.
- `tests/test_adopt_nested_params.py` passes.
- Full backend suite (Python 3.11): no failure that `origin/main` or the unchanged
  integration branch does not also have.
- `git diff origin/main -- <3 files>` is empty.

Door: one-way (it decides which setups may trade).
