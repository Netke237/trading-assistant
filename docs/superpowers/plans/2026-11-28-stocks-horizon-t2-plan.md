# STOCKS-HORIZON-T2 — pooled per-cell verdict, Unvalidated labels, explicit Adopt

Board item #116 (tickets 04-06 of the 2026-10-09 reconciliation). Status: **plan draft 1, 2026-11-28.**
Decision base: ADR 0001 (`docs/adr/0001-stocks-parameters-per-horizon.md`), decisions
`STOCKS-PARAMS-PER-HORIZON-2026-10-05`, `C4-ROUND1-2026-10-05 Q2`.

## 0. Input status (nothing here is estimated)

The J1 run (#115) publishes `tuning_report.md` + `tuning_summary.json` (`header`, `chance_count`,
`cells[]`; writer: `backend/app/services/horizon_tuning/report.py::write_report`). As of
2026-11-28 that publication is **not on `origin/main`** (only `2026-11-12-j1-tuning/` runbook +
probe). Therefore this phase is built **schema-first**: every code path is driven by fixture
cells that follow the real `cell_row` shape, and **no real verdict is committed until the published
50-cell report exists**. The 10 `mean_reversion_multi` cells arrive later (expected 12-03/04) and
are absent, not failed, until then.

## 1. Vocabulary

* **Cell** = strategy x direction x horizon (Swing, Position, Quarterly, SemiAnnual, Annual).
* **Cell evidence** = one `cells[]` row of a published summary plus its provenance (report path,
  report sha256, `header` input-export hash and pinned code commit).
* **Cell state** (new, exactly one per request): `ADOPTED`, `UNVALIDATED`, `BLOCKED_BEARISH`.
  `UNVALIDATED` carries a `reason`: `no_evidence`, `stale_evidence`, `fails_bar` (with
  `failed_criteria`), `passes_bar_not_adopted`, `research_only`, `params_mismatch`.
* **Pooled gate** = the cell state decides PASS eligibility. The per-symbol Step-6 confidence gate
  (`stock_scan.py` ~L1150-1190, `signal_confidence`) shrinks to an **enough-data check**: a symbol
  with too little history is shown "insufficient data" and capped CAUTION; a symbol never PASSes
  or REJECTs on its own confidence value (C4 Q2).

## 2. Design (what T2 builds)

### 2.1 Verdict store (ticket 04 -> T-A)
* New `backend/config/horizon_verdicts.yaml` (checked in, generated, never hand-edited): per cell
  `{strategy, direction, horizon, passes_bar, failed_criteria, verdict_label, final_params_hash,
  evidence: {report_path, report_sha256, export_hash, code_commit, evaluated_at}}`.
* `backend/scripts/import_tuning_report.py` converts a published `tuning_summary.json` into that
  file. It refuses a summary whose `header` lacks the export hash / pinned commit, whose rows lack
  a `CRITERIA` key, or that repeats a cell. It never recomputes a verdict; it copies
  `passes_bar`, `failed_criteria`, `verdict`. It writes **no** `active:` entry.
* Loader `app/services/horizon_verdicts.py`: pure read, cached by file mtime, fails closed
  (unreadable / schema-invalid file => every cell `UNVALIDATED(no_evidence)`; never raises into a scan).
* **Provenance does not exist in today's summary header** (audit r1 F2). `tune_horizons.py:538-547`
  writes `git_commit`, data range, sample sizes, costs, `tuning` only; the source hashes
  (`source_hashes`, `signal_sources`, `gate_sources`) live in the export manifest
  (`export_tuning_bars.py:125-128`) and `SIGNAL_CACHE_VERSION` in `cache.py:43`. So the importer
  takes **two inputs**: `tuning_summary.json` and the run's `export-manifest.json` (published beside
  it under `2026-11-16-j1-run/`), and records in each verdict entry: manifest sha256, `git_commit`,
  `signal_sources`, `gate_sources` (including `stock_scorer.py`, `scoring_rules.yaml`,
  `_direction_conviction_drop`), `SIGNAL_CACHE_VERSION`. Missing any of them => importer refuses.
  **Pairing checks (r2 G3)**: the importer also refuses unless `summary.header.git_commit ==
  manifest.git_commit`, data range and sample agree, the manifest's `signal_sources` equal the summary header's `signal_sources` **where the header
  carries it** (future runs only, T2-0a; today's header does not - `tune_horizons.py:538-552`), likewise
  `gate_sources`; and the
  live hashes (recomputed with `cache.signal_sources()` / `_gate_sources()`) match at import time
  (otherwise the evidence is stale on arrival). The same recompute runs at read time and at adopt
  time.
* `final_params_hash` = sha256 of canonical JSON (`sort_keys`, `separators=(",",":")`) of the row's
  `final_params`; defined once in the loader module and used by importer, adopt and staleness.
* Stale rule, computed on **every read**: evidence is stale when the current sha256 of any recorded
  signal/gate source file, or the current `SIGNAL_CACHE_VERSION`, differs from the recorded value;
  or when the adopted block's `params_hash` differs from `final_params_hash`. A missing recorded
  value counts as stale, never "no difference". Stale => `UNVALIDATED(stale_evidence)`, never PASS.

### 2.2 Adopt (ticket 06 -> T-C)
* `POST /api/stocks/horizon-cells/{strategy}/{direction}/{horizon}/adopt` with body
  `{evidence_sha256, expected_state_version}`. Kenneth's click only; no scheduler, scan, watch or
  agent path calls it (a test greps for callers).
* Preconditions, all enforced server-side, each a distinct 4xx: cell has evidence (404), evidence
  sha equals the stored one (409 stale click), `passes_bar` true (409), direction Bullish
  (403 while P0B stays; Bearish is never adoptable by this endpoint), strategy not
  research-only (409), `expected_state_version` equals the current `active` version (409 repeated /
  concurrent click).
* Persistence goes **through `strategy_param_store`** (audit r1 F3), not a second writer: the real
  layout is `strategies.<strategy>.active.<direction lower>.<horizon>` (a legacy flat `active:`
  exists, `strategy_param_store.py:209-211`; the new path reads and migrates it, never writes it).
  The existing `adopt()` (L178-229, no lock, no fsync) is refactored into one shared write helper
  with a module-level lock, temp file in the same directory, fsync of file and directory,
  `os.replace`, and `_CACHE = None` invalidation (the 60 s TTL must not serve a stale `active`).
  Params go in `active.<dir>.<horizon>`; provenance (`adopted_at`, `evidence_sha256`, `params_hash`,
  `report_path`) goes in a **sibling block** `strategies.<s>.adopted.<dir>.<horizon>`, never inside
  the params dict (it would reach signal kwargs and the params hash). Both land in the same write.
  The legacy `POST /strategy-tuning/adopt` (`routers/strategy_tuning.py:192`) has **no horizon**
  parameter, so it can only touch the legacy flat `active:`; T2-3 verifies by test that it can never
  write a horizon cell's `active.<dir>.<horizon>` block, and routes it through the same shared write
  helper (lock, fsync, cache invalidation). A failed write leaves the old
  file byte-identical (injected `os.replace` failure test).
* `state_version` = sha256 of the canonical JSON of `{active block, adopted block}` for that cell;
  returned by the verdict GET and sent back as `expected_state_version`. Mismatch => 409. The
  concurrent-click test asserts exactly one winner and that provenance and params always agree.
* Idempotent: a second adopt of the same evidence returns 200 with `already_adopted: true`
  and rewrites nothing.
* Un-adopt / re-adopt after re-tuning: out of scope except that a **new** evidence sha makes the
  old adoption stale (2.1) and requires a fresh click.
* Frontend: an **Adopt** button on the cell verdict panel (location = Question 2) with a confirm
  dialog listing the five criteria, chance count, and the survivorship / bull-market label from the
  report header. Disabled with the reason text for every non-adoptable state.

### 2.3 One verdict, three screens (ticket 05 -> T-B)
* Backend attaches `cell_verdict {state, reason, failed_criteria, evidence_ref, adopted_at}` to
  each stock scan candidate and to the Step-6/7 responses, computed once by the loader; the frontend
  only renders it (no second derivation, no hardcoded copy; same fetch-with-fallback rule as
  `eventThresholdsStore` for any threshold text).
* **Cell identity at send time (audit r1 F1, r2 G1).** Order schemas carry no strategy or horizon and
  `saved_rec_id` is an opaque client string with no row behind it (`broker.py:357-358`,
  `broker_attempts.py:199-204`), so T2-2 **adds a server-minted cell grant**: the stock scan /
  Step-6/7 response includes, for `ADOPTED` cells only, an HMAC-signed grant (server secret) carrying
  `{symbol, strategy, direction, horizon, evidence_sha256, params_hash, issued_at, expires_at}`.
  An OPEN stock order must present it (`cell_grant` field, **no client-supplied bare cell
  alternative**). The send path verifies signature, expiry, `symbol` == order symbol, and **re-runs
  the staleness check at send time**; anything else (missing, forged, expired, wrong symbol, cell now
  stale/unadopted) => 422, fail closed. Tests: forged grant, symbol mismatch, expired grant, grant
  whose cell went stale, grant for another cell. `effect == "CLOSE"` stays exempt (client-supplied
  today; not a regression, noted). Options orders (`sec_type=OPT`) are not stock cells and keep
  today's behaviour; a test pins that an OPT open is neither newly refused nor newly exempted.
* **Auto-arm.** `ArmedStrategy` (`auto_trader.py:458-479`, built at `auto_trade.py:263`) is an
  options object (`option_symbol`, `conid`). T2 does **not** touch it: options arms keep today's
  Bearish-only `UnvalidatedDirectionError` guard (test pins it). Before implementation T2-2 verifies
  by grep whether any stock auto-arm path exists: if none, the "no auto-arm" requirement is satisfied
  by the grant rule on the stock send path plus `strategy_watch` arming (which is notify-only) and the
  test asserts no stock path can open without a grant; if one exists, it is a separate stock arm type
  that requires a grant at arm time and re-verifies it at fire time. Restarts: arms are in-memory,
  so nothing persisted can fire as validated.
* Existing guard that must not weaken: `UNVALIDATED` and `BLOCKED_BEARISH` cap status at CAUTION,
  add the `unvalidated` gate flag (extends today's `BEARISH_UNVALIDATED_MESSAGE` path), are
  **not** auto-armed (`auto_trader.py` refuses via `UnvalidatedDirectionError` generalised to cell
  state) and **cannot send an opening order** (`broker.py` opening paths). **Closing orders and
  TIME_STOP alerts are never blocked** (explicit test).
* Visible for research: `UNVALIDATED` rows still list, sort and chart.
* Pre-Breakout cells (`breakout_setup`, `fibonacci_pullback`) are `research_only`: always shown
  Unvalidated with reason `research_only` (Question 4).
* Missing/stale evidence matrix is a test table: {no file, corrupt file, cell missing, cell stale,
  fails bar, passes not adopted, adopted, adopted-then-stale} x {scan, Step 6, Step 7, auto-arm,
  opening send, closing send}.

### 2.4 Provenance / overrides
* A user override of a horizon profile value in the Step-4 panel does not change the cell state but
  the response flags `profile_overridden: true` and the PASS cap applies (the evidence was for the
  adopted params, not the override). Question 3.

## 3. Tickets (cut only after plan audit is clean; sub-issues of #116)

| Ticket | Scope | Needs real report? |
|---|---|---|
| T2-0 provenance precursor | importer reads summary + export manifest; canonical `final_params_hash`; source-hash staleness | No (fixtures) |
| T2-1 verdict store | schema, importer script, loader, staleness, fail-closed tests on fixtures | No (fixtures); the real import is a separate data commit |
| T2-2 pooled gate + labels | `cell_verdict` on scan/Step 6/7; enough-data check replaces per-symbol confidence gating; opening-send/auto-arm refusals; frontend rendering; test matrix | No |
| T2-3 adopt | endpoint, atomic write, provenance, UI button + dialog, repeat/stale/concurrent tests | No |
| T2-4 real import (data) | run the importer on the **published** 50-cell report, commit `horizon_verdicts.yaml`, record chance count | **Yes - waits for the report** |

T2-4 and the code audit stage depend on the published report; T2-1..T2-3 can be built and merged
behind "no evidence => everything Unvalidated", which is the safe default.

## 4. Questions for Kenneth (numbered; recommendation first)

1. **Bearish after P0B.** Keep `BLOCKED_BEARISH` hard (no adopt endpoint for Bearish) until a separate
   decision lifts P0B? Recommend yes.
2. **Where is Adopt?** (a) Step 6 backtest page cell panel, (b) Settings > Strategy tuning,
   (c) both. Recommend (b) plus a read-only verdict panel on Steps 6/7: adoption is a rare config act,
   not a per-trade one.
3. **Profile override.** When Kenneth overrides an adopted profile value in Step 4, cap PASS to
   CAUTION with `profile_overridden`? Recommend yes.
4. **Research-only strategies** (Pre-Breakout, Fib pullback): never adoptable in T2? Recommend yes.
5. **Pooled gate vs. per-symbol confidence.** (Plan section 1 is the recommendation: the enough-data
   check is always on; the confidence thresholds become an optional filter, default off for Stocks.) Remove the per-symbol REJECT/CAUTION confidence
   thresholds (`confidenceGate`) from stock scans entirely, keeping them only for Options? Or keep
   them as an additional, optional filter? Recommend keep as optional filter, default off for Stocks,
   enough-data check always on.
6. **Passing but not adopted.** Does a cell that passes the bar stay `UNVALIDATED` until Kenneth clicks
   (ADR 0001 decision 5 says so)? Recommend yes, with reason `passes_bar_not_adopted`.

## 5. Acceptance (item checklist)

- [ ] Fixture-driven tests: verdict import refuses malformed/duplicate/unprovenanced summaries.
- [ ] Missing/stale evidence matrix passes; no scan path crashes on a corrupt verdict file.
- [ ] Adopt: atomic, idempotent, stale-click 409, concurrent-click single winner, never auto-called.
- [ ] Opening order refused / auto-arm refused for every non-ADOPTED cell; closing order and TIME_STOP unaffected.
- [ ] Per-symbol check reduced to enough-data; thresholds and PASS/CAUTION boundaries pinned by tests.
- [ ] Real 50-cell import committed from the **published** report only, chance count recorded (T2-4).
- [ ] Backend (Python 3.11) full suite, frontend typecheck + Jest green; independent code audit clean.

## 6. Plan audit record (stage cap reached, NOT clean)

* Round 1 (d288cd19): 3 findings, fixed in dc99e096. Round 2 (dc99e096): 3 findings, fixed in cce06c82.
* **Round 3 (cce06c82): 1 gate finding, UNRESOLVED, cap reached - no round 4.**
  `_code_identity()` (`tune_horizons.py:554-567`) records `signal_sources` but **not** `gate_sources`
  (those are only in the cache key and the export manifest). The pairing check in 2.1 therefore cannot
  compare gate/scorer sources between summary and manifest; a summary tuned under different
  `stock_scorer.py` / `scoring_rules.yaml` / `_direction_conviction_drop` could be adopted.
  Proposed fix (not audited): add `gate_sources: _gate_sources()` to `_code_identity()` as a T2-0
  precursor, applying to the re-run of J1 or any later tuning; for the already-run 50 cells, require
  the manifest's `gate_sources` to come from the same export run (same `git_commit` + data hash) and
  treat gate-source pairing as live-recompute only, labelled in the evidence. Kenneth to decide
  (Question 7 on #116).
* Audit-pass count for the plan stage: 3 of 3, `audit_clean: false`.

## 7. Plan audit stage 2 (opened by Kenneth, #116 comment 2026-11-29T20:59:44Z) - Q7 fix

Kenneth's answers: Q1-Q6 as recommended (Bearish hard-blocked; Adopt in Settings > Strategy tuning plus
read-only verdict panel on Steps 6/7; override caps PASS to CAUTION with `profile_overridden`;
Pre-Breakout/Fib research-only; per-symbol confidence thresholds become an optional filter default off
for Stocks, enough-data check always on; a passing cell stays Unvalidated until Adopt). Q8: the report
(`tuning_report.md`, `tuning_summary.json`, `export-manifest.json` together) is published under
`docs/superpowers/measurements/` before T2-4 starts. Q7 below.

* **T2-0a (tuner):** the summary header is built inline at `tune_horizons.py:538-552` (not by
  `_code_identity()`, which only feeds the `--probe` JSON, audit s2r1 G1). T2-0a adds
  `signal_sources`, `gate_sources`, `SIGNAL_CACHE_VERSION`, `uncommitted_tuner_changes` and the run
  `data_hash` (already computed at L476) to that header dict. It does **not** change a cache key,
  `run_identity`, any cell computation or any written result. A test runs the real `write_report`
  path and asserts those keys are in `tuning_summary.json` (not probe-only).
* **Existing 50 cells (header lacks them; audit s2 r1 G2, r2 G-A/G-B).** The `run_key` recompute
  idea is **dropped**: it covers only signal and gate sources (not `walk_forward_cell`, `report.py`
  verdict logic, `basket`, `gates`, `tune_horizons.py`), and its `data_hash` needs live universe /
  sector / YAML inputs that legitimately drift (`sp500.csv` is cron-updated). Instead the binding is
  the **pinned clean worktree** the run actually used: `PINNED_COMMIT.txt` (`d15620d8`) in
  `2026-11-16-j1-run/`, whose README records the worktree as detached and clean (re-checked 11-19).
  Binding rules (`binding: "pinned_commit"`), all enforced by the importer:
  1. `PINNED_COMMIT.txt` == `summary.header.git_commit` == `manifest.git_commit`, and that commit
     exists in the repo (ancestor of `origin/main`); else refused.
  2. The importer records, per verdict entry, the **git blob hashes at the pinned commit** of the
     verdict-relevant file set `VERDICT_FILES`: `signal_sources` + `gate_sources` files, everything
     under `backend/app/services/horizon_tuning/`, `backend/scripts/tune_horizons.py`,
     `backend/app/services/strategy_param_store.py` (read path), and the **canonicalised `tuning`
     block and the strategies' search/baseline/exit sections** of `strategy_params.yaml` (never the
     `active:` / `adopted:` blocks, which Adopt itself writes).
  3. Staleness (on every read and at adopt): any live hash of a `VERDICT_FILES` member differing from
     the recorded pinned-commit hash => `UNVALIDATED(stale_evidence)`. A new commit that touches one of
     those files therefore invalidates the cell until a re-tune or a **re-confirmed binding** (below).
  4. The cell file's stored `row` (`final_params_hash`, `verdict`, `passes_bar`) must equal the
     summary row the importer reads (same artifact); else refused.
  5. Data identity is the frozen-bar manifest (per-file sha256, `ohlcv_hash`), recorded by manifest
     sha256 and **not** compared to live data (it is frozen by design).
  Because a legitimate later change to a `VERDICT_FILES` member would make every cell stale, a commit
  that touches them must either be a documented no-behaviour change that the **importer's
  `--rebind` step** re-records (requires an explicit audit-cited diff and Kenneth's click-through,
  never automatic) or triggers a re-tune. `--rebind` is never run by a scan, scheduler or agent
  without Kenneth's instruction. Future summaries (T2-0a header) carry the same identity natively.
  A mismatch is never relaxed to a "live-only" label; this supersedes the Q7 live-only wording as a
  stricter rule, flagged to Kenneth on #116.
* Acceptance: importer tests for `pinned_commit` binding on a temp git repo (commit mismatch refused;
  non-ancestor refused; row != cell-file row refused), staleness when each `VERDICT_FILES` category
  changes (signal file, gate file, horizon_tuning module, tune_horizons.py, YAML search section) at
  read time and at adopt time, no staleness when only `active:`/`adopted:` change, `--rebind` refused
  without the explicit flag, and the `recorded` path for T2-0a headers.

## 8. Plan audit record, stage 2 (opened by Kenneth) - cap reached, NOT clean

* Stage 2 round 1 (438f2b8c): 2 findings, fixed in f74ea6c8. Round 2 (f74ea6c8): 2 findings, fixed in 1fe4f583.
* **Round 3 (1fe4f583): 2 gate findings, UNRESOLVED, cap reached - no round 4 without Kenneth.**
  * **G1: `VERDICT_FILES` is too small.** Direct verdict inputs not in the set: `horizon_profiles.py`
    (`HOLD_MAX_DAYS`, `TUNED_HORIZONS`), `strategy_backtest.py` (`TradeRecord`, `_entry_side`,
    `normalize_direction`), `walk_forward.py` (`build_folds`, `param_combos`), `strategy_basket.py`,
    `universe_exclusions.py`, `sector_map.py`, `universe_presets.py`, `confidence_cache.py`
    (`BARS_BASIS_VERSION`), and the `stock_scan` router (`_aligned_benchmark`; `gates.py` imports it).
    Proposed fix: define `VERDICT_FILES` as the transitive closure of in-repo `app.*` imports from
    `tune_horizons.py` + `horizon_tuning/*` (script-computed, listed in the plan), a test failing on any
    new import outside the set, and hash the `HOLD_MAX_DAYS` values.
  * **G2: hash method unspecified; the deployed backend has no `.git`** (`backend/Dockerfile` copies
    `app/`, `scripts/`, `config/`), and raw blob hashes differ under CRLF checkouts. Proposed fix: the
    importer materialises an LF-normalised sha256 (same normalisation as `cache._source_text`) per
    `VERDICT_FILES` member, taken from the pinned-commit blob, into `horizon_verdicts.yaml`; read and
    adopt recompute the same function from live files with no git; tests for CRLF and no-`.git`; name the
    YAML-section canonicalisation function.
  * Checked and fine: `d15620d8` exists and is an ancestor of `origin/main`; **no day-one staleness**
    (no diff since `d15620d8` in any tuning-relevant file listed by the auditor); Adopt's writes to
    `active:`/`adopted:` are outside the hashed YAML set.
* Plan-stage audit count: stage 1 = 3/3, stage 2 = 3/3, `audit_clean: false`. Needs Kenneth to open a
  stage 3 (fixes G1/G2 above are described, not yet written into 2.1/section 7 and not audited).

## 9. Stage 3 (opened by Kenneth, #116 comment 2026-11-29T21:07Z, Q9/Q10 answered "agree") - fixes for stage-2 G1/G2

Q10 accepted: existing cells bind to the pinned commit `d15620d8` (section 7); no live-only label.

### 9.1 `VERDICT_FILES` (G1) - generated, tested, bounded
A full import closure of the tuner is **126 files** (`stock_scan` pulls in the whole app), so a file-level
closure would make every cell stale on any unrelated commit. Instead:
* `backend/scripts/verdict_files.py` computes the set by AST from `tune_horizons.py` and
  `horizon_tuning/*`: **whole-file members** are the in-repo `app.*` modules reachable through imports
  (top-level and function-level), **cut at** an explicit `CUT` list of broad modules, which contribute
  only the **source text of the named symbols the tuner uses**. Initial `CUT` (each justified in the
  script): `app.routers.stock_scan` -> symbols `_RS_BENCHMARK_PROXY`, `_aligned_benchmark`,
  `_direction_conviction_drop`; `app.database` -> none (session factory only); `app.services.historical_store`
  -> `_read_bars`; notifications, broker, auto-trade and model modules -> none.
* Initial whole-file members (depth-1 from the tuner, verified by AST on 2026-11-29): `universe_exclusions`,
  `confidence_cache` (`BARS_BASIS_VERSION`), `sector_map`, `universe_presets`, `stock_scorer`,
  `config_loader`, `setup_entries`, `strategy_engine`, `horizon_profiles` (incl. its `DEFAULT_HOLD_MAX`
  source in `stock_scorer`), `strategy_backtest` (+ `strategy_backtest_details`), `strategy_basket`,
  `strategy_param_store`, `walk_forward`, all `horizon_tuning/*`, `tune_horizons.py`, and
  `strategy_engine`'s lazy imports (`regime_omm` etc.) as the script resolves them.
* The resolved list is **committed** (`backend/config/verdict_files.lock.json`: path -> or symbol list)
  and a test regenerates it and fails on any difference, so a new import into the tuning modules cannot
  silently stay outside the set. The resolved `HOLD_MAX_DAYS` / `TUNED_HORIZONS` / `DEFAULT_HOLD_MAX`
  **values** are hashed in addition to source (a config-like constant edited in place is caught either way).
* If the test shows the set is larger than review can bear, the answer is cutting more modules (with a
  recorded reason), never leaving a verdict input out.

### 9.2 Hash method (G2) - no git at runtime
* Hash function `verdict_hash(member) = sha256` over the **LF-normalised** UTF-8 text (same normalisation
  as `cache._source_text`); for a symbol member, the AST-extracted source of that symbol, normalised the
  same way; for the YAML, `canonical_yaml_section_hash(sections)` = sha256 of canonical JSON
  (`sort_keys`, compact separators) of the `tuning` block and each strategy's `search`/`baseline`/`exit`
  sections, never `active`/`adopted`. All of it lives in `app/services/horizon_verdicts.py` and uses no
  subprocess and no `.git`.
* The importer takes each recorded hash **from the pinned-commit blob** (`git show d15620d8:<path>`,
  run once at import time on a machine with the repo) and writes it into `horizon_verdicts.yaml`. Read and
  adopt recompute the same function from live files only (the Docker image copies `app/`, `scripts/`,
  `config/`, so `verdict_files.lock.json` and `scripts/verdict_files.py` must be in the image; a test
  asserts a missing lock/script/file => `stale_evidence`, never skipped).
* Tests: a CRLF copy of every member hashes identically to the LF copy; evaluation under a temp tree with
  no `.git` works; a missing live member => stale; a changed symbol body => stale; only `active:` /
  `adopted:` edits => not stale.

### 9.3 Stage 3 round 1 fixes (F1-F4) - **this section and 9.1/9.2 are authoritative; they supersede the stale rule in 2.1 and `VERDICT_FILES` in 7.2 item 2-3**
* **F4 (consistency):** wherever 2.1 or section 7 say "signal/gate source files", "`VERDICT_FILES` set" or "the file set", they mean the **committed `verdict_files.lock.json` generated set** of 9.1-9.3, plus the pinned-commit hashes. The hand-written lists in 7.2 and 9.1 are illustrative only; the lock file is authoritative and a ticket is cut from the lock-file rule, not from any list in this plan. The generator's `CUT` list also cuts, with a recorded reason each, modules that are large and unrelated to the verdict (for example `edgar`, `routers/health`, `config_health`, `money_config`, notifications, broker modules): a member that is not a verdict input must not make every cell stale on any edit.
* **F1 (same-module helpers):** the symbol extractor for a `CUT` module closes **transitively over same-module top-level names**: it walks each named symbol's body for `Name` references to top-level `def`/`class`/assignments of that module, to a fixed point, and hashes all of them (e.g. `_aligned_benchmark` -> `_bar_day`; `_read_bars` and any module-level constant it reads). The resolved symbol list is written to the lock file; a test asserts the `stock_scan` entry contains `_bar_day`. Names imported from other modules are followed by the module closure, not here.
* **F2 (data files):** the generator also resolves **data-file inputs** from path constants and `open()`/loader calls in closure members and adds each **whole file** to the set: at least `config/scoring_rules.yaml`, `config/universe_exclusions.yaml`, and any `config/risk_rules.yaml` or sector-map file the closure reads (the resolver decides; the lock records it; a test edits each such file in a temp tree and asserts every cell goes stale). The cron-updated constituent / liquidity CSVs (`app/data/sp500.csv` and siblings) are **excluded from staleness on purpose**; instead the importer records a hash of the run's own resolved trade, fire and sample symbol lists from the published artifacts (header `sample_symbols`, and the trade/fire lists if the report publishes them; **T2-4 refuses to import if the run's symbol lists are not in the published artifacts**, and T2-0a adds them to the header for future runs).
* **F3 (one extractor):** `horizon_verdicts.symbol_source(text: str, name: str) -> str`: normalise CRLF to LF **first**, `ast.parse`, slice with `ast.get_source_segment(text, node, padded=False)` extended to the full statement span for `Assign`/`AnnAssign` and to include decorators for `def`/`class`; **never `ast.unparse`**; the same function is called by the importer (on the `git show d15620d8:<path>` blob text) and by the live reader (on the live file text). Tests: identical output for the LF text, the CRLF text and a real `app.routers.stock_scan` blob; unchanged whole files and symbols hash identically between a pinned-commit blob and the live checkout of the same commit.

### 9.4 Stage 3 round 2 fix (G1) - how the 50 existing cells pin their universe (**replaces the last clause of F2 in 9.3**)
The published run (`2026-11-16-j1-run/` on `origin/claude/j1-tuning-run-0f281a`) has `PINNED_COMMIT.txt`,
`symbols.txt` (532-symbol union), `export-manifest.json`, README counts (trade 498, fire 512) and the
header's `sample_size`, but **no trade/fire/sample lists**. The run used the clean pinned worktree, so
its universe inputs were exactly the **blobs at `d15620d8`**: `sp500.csv`, `universe_exclusions.yaml`,
the sector map and the basket code. Therefore, for the 50 existing cells (importer `--derive-universe`,
run once, offline, with git):
1. check out `d15620d8` into a temporary detached worktree; run **that commit's** `horizon_tuning.basket`
   / `universe_presets` code on those blobs to derive the sample, trade and fire lists;
2. **refuse** unless the derived counts equal the published ones (trade 498, fire 512, header
   `sample_size`) and the derived union equals `symbols.txt` exactly;
3. record the sha256 of the derived lists and the three blob hashes in each verdict entry as provenance
   (`universe: {derived_from: "d15620d8", lists_sha256, blobs}`).
The recorded universe hash is **provenance, not a staleness input**: the evidence is about that frozen
universe by design and a later `sp500.csv` change does not make it stale (stated in the verdict panel as
"universe frozen at d15620d8"). What *is* compared live: every `VERDICT_FILES` member (including
`universe_exclusions.yaml` and the basket/sector **code**), so a change to the rules that build a
universe still makes the cells stale. Future runs (T2-0a) publish `sample_symbols`, `trade_symbols`,
`fire_symbols` in the header and the importer takes them from there instead of deriving. If step 2
fails, the 50 cells are **not imported** and the fix is a re-run under T2-0a; the importer never
accepts counts alone.

## 10. Plan audit record, stage 3 (opened by Kenneth) - cap reached, NOT clean

* Stage 3 round 1 (ace4dd5f): 4 findings, fixed in a64ed012 (9.3). Round 2 (a64ed012): 1 finding, fixed in 9006cad9 (9.4).
* **Round 3 (9006cad9): 1 gate finding, UNRESOLVED, cap reached - no round 4 without Kenneth.**
  * **9.4 is not executable as written.** (1) The sample list depends on the **frozen bars**
    (`tune_horizons.run` L~448-466: `trade`/`fire` keep only symbols present in `--bars-dir`; the sample
    uses `basket.dollar_volume(bars[s], heldout_start)`); the published run has no bars (manifest: per-file
    sha256, `ohlcv_hash`, `available` list of 511). So `--derive-universe` is not "offline with git": it
    needs the mini PC's `C:\bamendjou-tuning\bars-2026-11-13`, verified file by file against
    `export-bars-2026-11-13.sha256.csv` and the manifest `ohlcv_hash`. (2) The run's union input was
    `symbols.txt` (532 = `universe_union()` 534 minus SGEN and ANSS, a manual removal by Kenneth on
    2026-11-16, not in `universe_exclusions.yaml`), so "derived union equals symbols.txt" fails if the
    derivation starts from `universe_union()`; `symbols.txt` must be the union **input**.
  * Proposed fix (not audited): 9.4 inputs = pinned-commit code + `symbols.txt` as union + the verified
    frozen bars via `--bars-dir`; run on the mini PC; counts checked against README (498/512) and header
    `sample_size`; importer refuses if the bars are absent or unverified.
* Plan-stage audit count: stage 1 = 3/3, stage 2 = 3/3, stage 3 = 3/3; `audit_clean: false`.
* Scope note: only **T2-4** (the real import of the 50 existing cells) depends on 9.4. T2-0..T2-3 do
  not, but no ticket is cut while the plan is not clean (board rule).

## 11. Stage 4 (opened by Kenneth in chat, 2026-11-29: "Open stage 4") - fix for the section 10 finding; **replaces steps 1-2 of 9.4**

`--derive-universe` for the 50 existing cells is a **mini-PC run**, not "offline with git":
1. **Inputs (all pinned or verified):** the pinned-commit code (`d15620d8`, detached temp worktree,
   `PINNED_COMMIT.txt` must equal it); the **union input = the published `symbols.txt`** (532), *not*
   `universe_union()` (534; SGEN and ANSS were removed by Kenneth on 2026-11-16 and that removal is in no
   YAML); the frozen bars at `--bars-dir` (the run's own `bars-2026-11-13`), **verified file by file**
   against `export-bars-2026-11-13.sha256.csv` and the manifest `ohlcv_hash` before use (any mismatch,
   missing file or extra file => refuse); the blobs at `d15620d8` for `universe_exclusions.yaml`,
   sector map and `universe_presets`.
2. **Derivation:** run the pinned commit's own universe code exactly as `tune_horizons.run` does
   (`trade`/`fire` = names present in the bars; `pre` = the cell calendar's `heldout_start` from those
   bars; liquidity = `basket.dollar_volume(bars[s], heldout_start)`; then `sample_basket`) to get the
   sample, trade and fire lists.
3. **Checks (refuse on any difference):** trade count 498, fire count 512 (README), sample size equals
   `summary.header.sample_size`, the derived `available` set equals the manifest's `available` list, and
   the derived union equals `symbols.txt`. The importer also checks that the number of verified bars
   equals the manifest count.
4. **Output:** `universe: {derived_from: "d15620d8", symbols_txt_sha256, bars_verified: true,
   lists_sha256, blobs}` per verdict entry - provenance only (as 9.4), not a staleness input; the
   derivation report (counts, hashes) is committed beside the published report in T2-4.
5. If the bars are not available or not verified, the 50 cells are **not imported** and the fix is a
   re-run under T2-0a; the importer never falls back to counts alone, live data or the live DB.
6. T2-0a adds `sample_symbols`, `trade_symbols`, `fire_symbols` and the verified-bars manifest hash to
   future headers, so later runs need no derivation.

### 11.1 Stage 4 round 1 fixes (G1, G2) - amend section 11
* **G1 (pre- vs post-filter counts).** Two separate check sets, never mixed:
  * **Unfiltered** (`trade_universe(union)` / `fire_rate_universe(union)` on `symbols.txt`): sizes equal the
    README **498 / 512** and the manifest's `universes.trade` / `universes.fire` lists exactly.
  * **Bars-filtered** (`[s for s in names if s in bars]`, as `tune_horizons.run` does; L3H has no bars):
    sizes equal the **published report header's** `trade_universe_size` / `fire_rate_universe_size`
    (derivation gives 497 / 511 by the manifest overlap with `available`, which the importer asserts
    rather than assumes), and the filtered lists equal the manifest lists intersected with `available`.
  * `sample_size` equals the header's; `available` equals the manifest's; derived union equals `symbols.txt`.
* **G2 (isolation).** The derivation runs in a **separate Python 3.11 subprocess** with `cwd` and
  `PYTHONPATH` = `<temp worktree>/backend`, the worktree clean and `HEAD == PINNED_COMMIT.txt`. The
  subprocess's first act asserts that the `__file__` of `app`, `app.services.horizon_tuning.basket`,
  `app.services.strategy_param_store`, `app.data.universe_exclusions` and `app.data.universe_presets` all lie
  under the worktree, and that `held_out_months`, `per_sector` and every config/CSV it reads come from the
  worktree's `config/` and `app/data/`; any other location => refuse. Test: with a deliberately modified live
  `basket.py`, `universe_exclusions.yaml` and `strategy_params.yaml`, the derivation output is unchanged;
  with `PYTHONPATH` pointing at the live tree the assertion fires.

## 12. Plan audit record - CLEAN (stage 4 round 2, aa764245, 0 gate findings)
Stage 4 round 1 (6480f92f): 2 findings, fixed in aa764245 (11.1). **Round 2: 0 gate findings.** Below-gate
note, applied here: where 9.4 step 2 or section 11 step 3 still say "498/512" or "derived counts", 11.1 is the
authority (unfiltered 498/512 vs bars-filtered 497/511 checks); a literal reading would only fail closed.
Audit counters: plan stage 1 = 3/3 (not clean), stage 2 = 3/3 (not clean), stage 3 = 3/3 (not clean),
**stage 4 = 2 rounds, clean** (stages 2-4 opened by Kenneth). The plan is clean; tickets may now be cut.

## 13. A cell with no final parameters (Kenneth, 2026-12-04; decision T2-NULL-FINAL-PARAMS-2026-12-04)

A cell where no fold had a winner publishes `final_params: null` (J1: `mean_reversion_bb` Bearish
Annual, 0 trades). It is imported as `final_params: null` **and** `final_params_hash: null`, never the
hash of "null" (an absent `active:` block hashes to that value). Both the importer and the loader
refuse such a cell if it passes the bar; Adopt refuses it as `fails_bar`. This amends the 2.1 schema.
