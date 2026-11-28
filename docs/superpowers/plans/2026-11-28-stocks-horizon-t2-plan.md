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
* Stale rule: evidence is stale when the cell's strategy-signal source hash or `SIGNAL_CACHE_VERSION`
  differs from the one recorded in the evidence header (the tuner already pins both), or when the
  adopted `active` params hash differs from `final_params_hash`. Stale => `UNVALIDATED(stale_evidence)`,
  never PASS. Staleness is checked on every read, not at adoption only.

### 2.2 Adopt (ticket 06 -> T-C)
* `POST /api/stocks/horizon-cells/{strategy}/{direction}/{horizon}/adopt` with body
  `{evidence_sha256, expected_state_version}`. Kenneth's click only; no scheduler, scan, watch or
  agent path calls it (a test greps for callers).
* Preconditions, all enforced server-side, each a distinct 4xx: cell has evidence (404), evidence
  sha equals the stored one (409 stale click), `passes_bar` true (409), direction Bullish
  (403 while P0B stays; Bearish is never adoptable by this endpoint), strategy not
  research-only (409), `expected_state_version` equals the current `active` version (409 repeated /
  concurrent click).
* Persistence is atomic: one process lock, read-modify-write of `strategy_params.yaml` to a temp
  file in the same directory, `os.replace`, then fsync of the directory; the new
  `active.<direction>.<horizon>.<strategy>` params **and** `adopted` provenance
  (`adopted_at`, `evidence_sha256`, `params_hash`, `report_path`) land in the same write.
  A failed write leaves the old file byte-identical (test with an injected `os.replace` failure).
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
5. **Pooled gate vs. per-symbol confidence.** Remove the per-symbol REJECT/CAUTION confidence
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
