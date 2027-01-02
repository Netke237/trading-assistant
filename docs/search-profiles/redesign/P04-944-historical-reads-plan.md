# P04 · #944 Typed history reads: projection extension and historical filtering

[claude] Slice plan for #875 / #944 (P04.2). Branch `board/trend-validation-p04-2-d72a07c9`, base `integration/trend-validation-875` at `dfda312dc` (#1191 / P04.1 merged). Claim `TREND-VALIDATION-P04-2`. PR into `integration/trend-validation-875`. **Door: two-way.** No schema, migration, money, orders, messages or deletion. The new routes only read. The one write-path change keeps one more typed timestamp in new envelopes; it is reversible in code, and stored envelopes are never rewritten. The door becomes **one-way** if the build adds an index or column, wires the prefilter sink into production dispatch, enables `SCAN_EVIDENCE_HISTORY_ENABLED` anywhere, or changes `MobileAuthGuard`. Size L, complexity 4, P2.

## Scope

P04.1 added the append-only `scan_evidence_history` table (retention off by default), but nothing reads it yet. `project()` in `scan_report_lifecycle.py` also misses some fields the redesign added. This slice does two things:

- **Part A**: extends the typed projection.
- **Part B**: adds read-only history routes with filters, stable paging, comparability and disclosure of the current pointers.

Sources:

- plan.md row 04.2.
- Boundary contract 3: order by evidence time and a deterministic sequence, never by completion order; a late job adds history but never rewinds state.
- Boundary contract 4: additive versioned payloads; legacy fields and unavailable markers kept; the attempt kept separate from the latest usable report; timelines by immutable run identity; stable paging; stale/mismatch disclosure; server-side allowlists; unauthorized requests rejected server-side.
- Boundary contract 5: append-only; legacy rows and readers preserved; malformed or future payloads isolated.
- Decisions Q22 (comparable history; changed parameters suppress misleading deltas), Q37 (searchable permanent assessments), Q41 (Complete/Partial/Unavailable), Q77, Q78 (isolated synthetic data only).
- acceptance.md row "04 · History". These reads are later consumed by Q35 and Q36 (P05).

### What the envelopes carry today (checked on this base)

| Field group | Source | What `project()` does now |
|---|---|---|
| `horizon_settings` {contract_version, horizon_preset, hold_min_days, hold_max_days, horizon, params_horizon, engine_settings{version, engine}} | P02.1 request | Kept: `_DOMAINS` covers engine, horizon_preset and params_horizon; the rest are ints. Pinned by `test_horizon_settings_contract.py:296`. |
| Multi-factor detail (method, threshold_version, approval_status, data_state, primary/secondary direction, momentum, directional_qualification, alignment, alignment_ceiling, structural_state, factors, reasons, latest_frame_keys, caps names) | P02.3 card rules and explanation | Kept. Pinned by `test_stock_scorer_trend_parity.py::TestT3LifecycleAllowlists`. |
| `evaluated_at` (StockExplanation: UTC datetime; ContractExplanation: ISO date) | pre-redesign, evidence time | **Dropped**, with `evaluated_at_unavailable: True`. The frontend `validateExplanation` requires a string, so a restored explanation is rejected. |
| `SetupAssessment` (structural_state Intact / Under Pressure / Breached / Broken, risk, condition, settings_version `setup-trial-2`, depth_atr in ATR units) and `PrefilterEvidence` (stage, list_outcome, trigger_state, vetoes, contract_stage, classic_reject_cause, evidence_version `prefilter-trial-1`) | P03.1 / P03.2 | **Never reach an envelope.** They are filled only when a test passes the sink; no production caller passes it. Generic `project()` would mis-type them: `structural_state` collides with the trend vocabulary, and the failure record's key `error` is in `FORBIDDEN_KEYS`, so `_encode` refuses it. |
| `wire_name`, rule detail `candle` / `event` / `note` / `reason`, `cell_verdict.state` / `adopted_at`, `cell_grant`, `contract_id`, `company` | pre-redesign | Dropped or marked unavailable. They stay that way: pinned, not widened (open question 4). |

Out of scope:

- setup/entry identity and episodes (P04.3);
- job states and partial runs (P04.4);
- any UI (P05; no preview needed here);
- wiring the prefilter sink into production dispatch;
- enabling retention or running the import;
- history pruning (Q37 bulky retention);
- the read-only comparison namespace (contract 4; P05/P06);
- restoring `contract_id` identity (P01 #936 rule);
- any change to `/api/scan-reports/latest|runs|legacy`, `get_latest` / `get_run`, the writers, `MobileAuthGuard` or the schema.

## Part A: typed projection (`backend/app/services/scan_report_lifecycle.py`)

**A1. Evidence timestamps.** Add `_EVIDENCE_TIME_KEYS = {'evaluated_at'}`, checked in `_safe_string`.

- Accepted (exactly one of these forms, length ≤ 40):
  - `YYYY-MM-DD`, accepted by `date.fromisoformat`;
  - `YYYY-MM-DDTHH:MM:SS(.d{1,6})?(+00:00|Z)`, parsed by `datetime.fromisoformat` with UTC offset 0.
- Refused: naive times, non-UTC offsets, impossible dates (2026-02-30), trailing text. A refused value keeps today's behaviour: `evaluated_at_unavailable: True`, and under `result` the string becomes `''`.
- The existing loose `timestamp` regex is unchanged (legacy byte preservation).

**A2. Dedicated prefilter projector.** `project_prefilter_record(record) -> dict | None`, following the pattern of `project_terminal_record`. It is pure, defined and tested now, and nothing in production calls it (open question 1).

- **Record level:**
  - `symbol` must match `_TICKER`, otherwise the function returns `None`;
  - `instrument` ∈ {options, stocks};
  - `checkpoint` ∈ {pre_screen, score_gate, status_gate};
  - `classic_rejected` is a bool;
  - then either `evidence`, or, for the helper's failure record `{'error': 'evidence_failed'}`, the flag `evidence_failed: True`. The key `error` is never emitted.
- **Evidence fields.** Each field is checked against its own finite domain, built from the constants and literals in `prefilter_evidence.py` and `setup_assessment.py`:
  - direction and horizon_preset: from `_DOMAINS`;
  - `components`: exactly the `COMPONENTS` keys, each {raw, weight, available, reason};
  - `early_quality_reason` ∈ {zero_denominator, non_finite_quality} ∪ {`missing_input:<c>`, `invalid_weight:<c>`} for c in `QUALITY_COMPONENTS`;
  - `trigger_state` ∈ {missing, zero, partial, complete};
  - `vetoes` / `unknown_vetoes` ⊆ the router veto names;
  - `alignment`: from `_DOMAINS['alignment']`;
  - `stage` ∈ {Early, Developing, Confirmed, Invalidated};
  - `stage_reason` ∈ the module reasons ∪ the setup reasons ∪ {`pullback_timeframe_not_supplied:<tf>`} for tf ∈ `_TREND_TIMEFRAMES`;
  - `checks` / `confirmed_checks`: module keys and values only;
  - `list_outcome` ∈ {confirmed, early, recovery_watch, diagnostic};
  - `outcome_reasons` / `pass_block_reasons`: the module reason set;
  - `contract_stage` ∈ {not_evaluated, None};
  - `classic_status` ∈ {PASS, CAUTION, REJECT, None};
  - `classic_reject_cause` ∈ {trend_unmeasured, veto, veto_unknown, composite_total, min_score, None};
  - numbers: finite numbers only; a bool is not a number;
  - `evidence_version`: full match `prefilter-[a-z]+-[0-9]{1,4}`, so older trial versions stay readable;
  - `non_finite_fields`: dotted paths whose segments pass `_safe_key`, at most 64 entries.
- **Missing paths:** an absent required key becomes `None` plus `<key>_unavailable: True`. It is never defaulted or guessed.
- **Unknown keys or values:** an unknown key is dropped. A value outside its domain gives `<key>_unavailable: True`. Every refused path is listed in the record's `fields_unavailable`.
- The setup vocabulary lives only in this projector. `_DOMAINS['structural_state']` is unchanged.

**A3. Legacy states preserved.** No `_DOMAINS` entry is removed or narrowed, and no stored envelope is rewritten. For the pinned fixtures, the output of `project()` / `persisted_result` is byte-identical to the pre-change output except on the `evaluated_at` paths. Readers keep accepting `evaluated_at_unavailable`.

## Part B: historical reads

**Read module.** New `backend/app/services/scan_history_reads.py`. It is read-only, never imported by a writer, and never commits.

**Ordering (contract 3):**

- `scan_report` rows: `generation DESC, id DESC`. Generation is assigned atomically at `begin_run` together with `started_at`, so it is dispatch/evidence order. `id` (record order) only breaks ties.
- `legacy_session` rows: `id DESC`, in their own list.

**Keyset cursor.**

- The cursor is opaque base64url JSON `{v:1, as_of_id, g, id, f}`. `f` is the first 16 hex characters of the SHA-256 of the canonical normalized filters.
- `as_of_id` is fixed on the first page (`max(id)` for the category). Every later page adds `id <= as_of_id`, so each row that existed at page 1 is returned exactly once. Rows inserted during a traversal appear only on a new traversal.
- A malformed cursor, an unknown `v`, or a cursor made with other filters → 422.

**Routes** in `backend/app/routers/scan_reports.py`. All are GET; the existing `_read` wrapper maps `ScanReportStorageError` to 503.

1. **`GET /api/scan-reports/history/legacy`** (declared before route 2). Lists `legacy_session` rows (category `legacy/unclassified`) with the same paging and `limit`. They stay distinct and are never merged into a category list.
2. **`GET /api/scan-reports/history/{category}`.** `category` must be in `CATEGORIES`, otherwise 422.
   - **SQL filters:**
     - `status`: repeatable, ⊆ `TERMINAL_STATES`;
     - `generation_min` / `generation_max`: int ≥ 1, min ≤ max;
     - `recorded_from` / `recorded_to`: ISO-8601 UTC, normalized to the stored `_now()` format. Documented as storage time, not evidence time.
   - **Envelope filters** (decoded in Python):
     - `started_from` / `started_to`: evidence time, from `started_at`;
     - `symbol`: must match `_TICKER`; matched in `inputs.dispatched_symbols`, `inputs.expanded_symbols`, `result.candidates[].symbol`, `result.rejected[].symbol` and `diagnostics.terminal_outcomes.outcomes[].symbol`;
     - `direction`, `horizon_preset`, `engine`: from `_DOMAINS`, read from the frozen `inputs.request`;
     - `comparable_with=<history_id>`: must be in the same category, otherwise 404.
   - **Limits:** `limit` 1–100, default 25. Envelope filters scan at most 1,000 rows per request; when that budget runs out, the response carries `next_cursor` at the last scanned row and `scan_budget_exhausted: true`.
   - **Response:** `{schema_version:1, category, retention_enabled, filters (normalized echo), entries:[summary], next_cursor|null, scan_budget_exhausted}`.
   - **Each summary:** `{history_id, source, source_id, generation, status, recorded_at, content_sha256, integrity, current:{latest_attempt, usable_report}, comparability:{key, configuration_complete:false}, summary, summary_unavailable:[...]}`.
     - `summary` is a server-side allowlist, each value re-validated: started_at, ended_at, trigger, error_code, diagnostics_available, request {direction, horizon, horizon_preset, strategy, engine}, counts {dispatched, candidates, rejected} and terminal counts.
     - An invalid value becomes `None` and is listed in `summary_unavailable`.
     - The list never returns raw envelopes or identity fields.
3. **`GET /api/scan-reports/history/entries/{history_id}`.** `history_id` is an int path parameter; anything else gives 422, and an unknown id gives 404.
   - **Response:** `{schema_version:1, ...summary header, envelope}`.
   - `envelope` goes through the same readers as `/runs`:
     - `options`: `present_options_report` over an adapter `SimpleNamespace(id=source_id, generation, status, envelope_json)`;
     - other categories: the stored JSON, already projected at write time;
     - legacy: the stored `get_legacy` entry.
   - The envelope is withheld as `envelope: null` with an `envelope_unavailable_reason` in three cases:
     - the display reader fails → `display_unavailable`;
     - `integrity: mismatch`, meaning the stored hash differs from the SHA-256 of `envelope_json` → `integrity_mismatch`;
     - the envelope or row has `schema_version != 1` → `unsupported_schema_version`.
   - This isolates malformed or future payloads instead of returning 503. `/runs` keeps its current behaviour.

**Definitions.**

- **Comparable history (Q22).** `comparability.key` is the SHA-256 of the canonical JSON of `{category, inputs.request minus {universe, symbols, trigger}}`.
  - It is computed from the stored projected request, so unknown keys and `_unavailable` markers count as differences (conservative).
  - Equal keys mean "same requested configuration" only.
  - `configuration_complete` is always `false` today, because `inputs.effective_configuration_complete` is `false` (open question 3).
  - A pre-P02 run without `horizon_settings` never matches one with it.
- **No out-of-order overwrite.**
  - `current.latest_attempt` and `current.usable_report` are read in the same statement from `scan_report_heads` (`source_id == latest_id` / `usable_id`).
  - A late-finishing older generation is listed at its own generation, below newer ones, and is never reported as latest or usable.
  - The existing writer rule is unchanged and re-asserted: `finish_run` promotes only when `latest_id == run_id`.
  - Reading never changes heads, rows or history.
- **Read-only.** No route calls `begin_run`, `finish_run`, `record_report`, `import_existing`, a scan core or a dispatcher.

**Storage: no schema change.**

- Queries use `WHERE category = ? AND source = ? [AND id <= ?]` and let the database sort within the category.
- At current volume (a few rows per category per day), the existing `ix_scan_evidence_history_category_id` is adequate.
- An index on (category, source, generation, id) would be a one-way schema change. It is **not** added here and is flagged for a later volume review.
- Residual: if `scan_report_heads` were ever reset (a restore without heads), generations would repeat within a category. The `id` tie-break keeps the order deterministic, but not chronological. The runbook discloses this.

**Authorization (exactly what exists).** There is no per-category permission in the code. What is enforced is `MobileAuthGuard` (`app/mobile_auth_guard.py`):

- a direct peer outside `MOBILE_TRUSTED_NETS` → 403;
- a proxied request without the edge secret → 403;
- an edge request without a valid session → 401;
- an edge session using any method other than GET/HEAD/OPTIONS → 403 (there is no exemption under `/api/scan-reports`);
- a GET from an edge session passes, the same as `/latest` today.

The data boundary is the projection itself. `cell_grant` is never stored (it is a string under a key with no domain), and options identity is rebuilt only by `validate_option_identity`. Nothing new is invented here; whether the phone should see history is open question 2.

## Tests (red first)

Storage-touching tests run on SQLite and, parametrized, on PostgreSQL via `SCAN_EVIDENCE_TEST_POSTGRES_URL` (same throwaway guard as `test_scan_evidence_history.py`). History is seeded by `finish_run` with retention enabled, plus `import_existing` for legacy rows. The PR evidence includes a run with the PostgreSQL URL.

**Projection** (`test_scan_report_lifecycle.py`):

1. **`evaluated_at`.** A UTC datetime, `Z`, microseconds and an ISO date are kept. Naive, `+02:00`, `2026-02-30`, trailing text, 41 characters, and non-string values give `evaluated_at_unavailable` (under `result` the string becomes `''`). A real `score_stock` card (P02.3 fixture, classic and multi_factor) now projects with no `evaluated_at` marker.
2. **Prefilter projector, golden.** Every record that `build_prefilter_evidence` emits over the P03.2 fixtures survives unchanged: options and stocks, each checkpoint, Early, Developing, Confirmed, Invalidated, diagnostic, recovery_watch, zero-trigger and non-finite. The output passes `scan_reports._encode`.
3. **Prefilter projector, refusals.**
   - An out-of-domain value for each enum field gives `<key>_unavailable`.
   - A missing required key gives `None` plus the marker.
   - An unknown key is dropped and listed.
   - A bad symbol gives `None`.
   - The `{'error': 'evidence_failed'}` record gives `evidence_failed: True` with no `error` key.
   - A credential-like key and free text never appear.
   - `Intact` is kept in the projector, while generic `project({'structural_state': 'Intact'})` still marks it unavailable.
4. **Legacy pin.** UPS classic, `MOCK_CANDIDATE_CARDS`, a pre-P02 request, a P02.1 `horizon_settings` request and the multi_factor card project byte-identically to the recorded pre-change output, except on the `evaluated_at` paths. The known-unavailable list is unchanged: `wire_name`, rule detail `candle` / `event` / `note` / `reason`, `cell_verdict.state` / `adopted_at`, `cell_grant`, `contract_id`, `company`.

**Service** (`test_scan_reports.py`, both engines):

5. **Search.** Each filter alone and combined: status, generation range, recorded range, started range, symbol in each of the five paths, direction, horizon_preset and engine. Wrong values match nothing. Includes the boundary case of a `recorded_at` without microseconds.
6. **Stable paging.** 60 rows, `limit` 7. Between pages, insert 10 more rows: newer generations and one late older generation. The traversal returns each original row exactly once, in `generation DESC, id DESC` order, and no inserted row. A new traversal includes them.
7. **Concurrent categories.** Interleaved writes in `stocks` and `pullback` (on PostgreSQL, in parallel sessions). Each list holds only its own category's rows, and paging is unaffected by the other category's inserts.
8. **Old runs.**
   - Rows: a pre-P02 envelope, a P01-era envelope without `terminal_outcomes`, failed / cancelled / interrupted / no_data rows, and legacy sessions.
   - Summaries build with missing parts as `None` plus `summary_unavailable`, never guessed. Legacy rows appear only in the legacy list.
   - An envelope with `schema_version: 2`, and one with a tampered `envelope_json` (hash mismatch), each give `envelope: null` with the right reason, and the list still returns.
9. **No out-of-order overwrite.** Begin gen1, begin gen2, finish gen2, finish gen1. Then:
   - the heads show latest = usable = gen2;
   - history lists gen2 before gen1, although gen1's `id` is larger;
   - gen1 has `latest_attempt` and `usable_report` false;
   - a read changes no table: row counts and hashes are the same before and after.
10. **Comparability.** The same request gives equal keys. A changed override, `horizon_settings` present vs absent, or an `_unavailable` marker gives a different key. `comparable_with` filters to equal keys. `configuration_complete` is false.
11. **Storage failure.** Dropping the history table gives `ScanReportStorageError`.

**Routes** (`test_scan_report_routes.py`: app with a `get_db` override on SQLite; test 13 via `create_app`):

12. **Shapes and limits.**
    - 422: unknown category, status, direction, preset or engine; bad symbol; `generation_min > generation_max`; malformed timestamp; `limit` 0 or 101; malformed cursor; a cursor reused with other filters.
    - 404: unknown history id; cross-category `comparable_with`.
    - 503: storage failure.
    - The options entry output equals the `/runs` display of the same run while that run is retained.
    - No raw identity or `cell_grant` value appears in any response.
13. **Negative authorization** (pattern of `test_mobile_auth_guard_app.py`):
    - edge request with no session, on each new route → 401;
    - VPN peer with no secret → 403;
    - `X-Forwarded-For` with no secret → 403;
    - POST / PUT / PATCH / DELETE on each new path: from a session → 403, from the desktop → 405;
    - a GET from a session reaches the handler (404 or 200, never 401 or 403);
    - the existing all-route enumeration tests must include the new routes (assert they are registered).
14. **Read-only.** With `begin_run`, `finish_run`, `record_report`, `import_existing` and the scan cores monkeypatched to raise, every new route still answers.

**Sabotage checks** (each must turn the named test red):

- remove the `id <= as_of_id` bound → 6;
- order by `id` → 9;
- drop the integrity check → 8;
- accept naive timestamps → 1;
- route the prefilter evidence through `project()` → 3.

**Existing suites stay green unchanged:** `test_scan_reports*.py`, `test_scan_report_lifecycle*.py`, `test_scan_report_routes.py`, `test_scan_evidence_history*.py`, `test_mobile_auth_guard*.py`, `test_linked_reads*.py`, `test_stock_scorer_trend_parity.py`, `test_prefilter_*`, and the full backend suite.

## Tickets (build order)

1. **T1 projection** (Part A, tests 1–4). Size M: three contained changes plus the golden pin. Complexity 3: finite domains, but the collisions and byte preservation need care. P2.
2. **T2 history read service** (`scan_history_reads.py`: list, entry, cursor, summaries, comparability, current flags; tests 5–11 on both engines). Blocked by T1, because the summaries and golden fixtures use the T1 projection. Size L: paging, search and two engines. Complexity 4: concurrency and ordering semantics. P2.
3. **T3 routes and authorization** (three GET routes, 422/404/503 mapping; tests 12–14). Blocked by T2. Size S: thin handlers over T2. Complexity 2. P2.

## Acceptance (from #944)

- **Extend the typed projection for new enums, timestamps, identities, units, versioned configuration and missing paths** → Part A, tests 1–3:
  - timestamps: `evaluated_at`;
  - enums, units (ATR) and versions: the prefilter/setup projector with `evidence_version`;
  - missing paths: unavailable markers;
  - identities stay gated by the #936 rules.
- **Preserve existing legacy states and prevent generic payload leakage** → A3; unknown keys are dropped and listed; `error` and `cell_grant` are never emitted. Tests 3, 4, 8 and 12.
- **Extend `routers/scan_reports.py` for historical filtering** → Part B, routes 1–3.
- **Verify search, stable paging, comparable history, concurrent categories, old runs, no out-of-order overwrite and negative authorization** → tests 5, 6, 10, 7, 8, 9 and 13, plus 14 (read-only).
- **Evidence and limits** → the PR attaches the revision, fixtures, and SQLite and PostgreSQL results. Classic default and the risk, order and access controls are untouched. Isolated data only. No activation, migration or broker write.

## Open questions for Kenneth (owner decisions)

1. **Prefilter evidence in reports.** P03.2 says the evidence is "sandboxed until P04", but no P04 row names the slice that writes it into reports.
   - Recommendation: this slice only defines and tests the typed projector, with no production caller.
   - Wiring the sink into dispatch (extra work per symbol, a write-path change) becomes its own approved slice after P04.4.
2. **Phone access to history.** Today the phone (edge session) can GET every `/api/scan-reports` route; history widens that to all retained evidence.
   - Recommendation: allow it, with the same projection as `/latest` and no grants or identities, pinned by test 13.
   - The alternative is adding `/api/scan-reports/history` to `DENIED_PREFIXES`, which is a guard change.
3. **Comparability basis.** The effective configuration is not captured (`effective_configuration_complete: false`), so comparability can only be at request level.
   - Recommendation: accept it with the `configuration_complete: false` disclosure, and revisit when capture of the effective configuration lands.
4. **Pre-existing dropped typed fields** (`cell_verdict.state` / `adopted_at`, `wire_name`, rule detail codes).
   - Recommendation: leave them dropped, and pinned here.
   - Widen them in a separate board item if the P05 log needs them.
