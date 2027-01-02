# P04 · #943 Retain scan evidence through cleanup and legacy import

[claude] Slice plan for #875 / #943 (P04.1). Branch `board/trend-validation-p04-1-86b68481`, base `integration/trend-validation-875` at `0dae06fce`. Claim `TREND-VALIDATION-P04-1`. PR into `integration/trend-validation-875`. **Door: one-way (database schema).** Size L, complexity 5, P2.

## Scope

Today `backend/app/services/scan_reports.py` keeps only two terminal reports per category (`scan_report_heads.latest_id` and `usable_id`); `_prune` deletes every other non-running row in the same transaction as each `begin_run`, `finish_run` and `recover_interrupted`. Every older report envelope (inputs, diagnostics, results, and from P03.2 on the evidence they carry) is lost. Legacy `scan_sessions` rows hold one mutable "last" request/result per session and are overwritten in place.

This slice adds a **dedicated, append-only historical store** for terminal report envelopes and safe legacy evidence, so pruning and transient cleanup can no longer lose evidence once retention is switched on:

1. **Schema**: one new table `scan_evidence_history` and one Alembic revision (additive, non-destructive downgrade).
2. **Atomic retention**: when retention is enabled, `finish_run` and `recover_interrupted` copy each newly terminal envelope into the history table **inside the same transaction, before `_prune` runs**. Either both the terminal write and the history row commit, or neither does.
3. **Idempotent legacy import**: a service function (and a dry-run-by-default script) that copies existing terminal `scan_reports` rows and safe `scan_sessions` evidence into history; running it again inserts nothing new.

**Disabled by default.** Retention is gated by a new setting `SCAN_EVIDENCE_HISTORY_ENABLED: bool = False` (plan.md: additive disabled path; boundary contract 5: validate persistence and capacity before enabling new writers). With the setting off, `scan_reports.py` behaviour, SQL writes, envelopes and readers are byte-for-byte unchanged; the only production difference is that the new empty table exists (created by Alembic on PostgreSQL and by the existing SQLite `ScanReportBase.metadata.create_all` bootstrap in `main.py`). The import is never run at startup.

Sources: plan.md P04.1 and boundary contracts 3 and 5; decisions Q22, Q37 (permanent assessments; configurable bulky retention is later), Q77, Q78 (isolated synthetic implementation may proceed; no destructive recovery or external target without approval); acceptance.md row "04 · History".

Out of scope: typed projection of new fields and historical filtering/paging routes (P04.2); setup/entry identity and episodes (P04.3); job states and partial runs (P04.4); any reader UI (P05); configurable bulky-data retention or history pruning (Q37, later); enabling the setting anywhere outside tests; running the import against any real database; any change to `scan_jobs`, `scan_sessions`, `scan_reports` or `scan_report_heads` columns, or to `prune_jobs`.

## Part 1: table and migration

### Model (`backend/app/models/scan_report.py`, same `ScanReportBase`)

`ScanEvidenceHistory`, `__tablename__ = 'scan_evidence_history'`:

| Column | Type | Notes |
|---|---|---|
| `id` | `Integer`, PK, autoincrement | insertion order; never reused |
| `source` | `String(32)`, not null | `scan_report` or `legacy_session` |
| `source_id` | `String`, not null | the `scan_reports.id` (run id) or the `scan_sessions.id` |
| `content_sha256` | `String(64)`, not null | hex SHA-256 of `envelope_json` (UTF-8 bytes) |
| `category` | `String`, not null | report category; `legacy/unclassified` for legacy rows (never guessed, as `get_legacy`) |
| `generation` | `Integer`, null | report generation; null for legacy |
| `status` | `String`, not null | terminal status copied from the source |
| `recorded_at` | `String`, not null | ISO-8601 UTC write time (same `_now()` format as envelopes) |
| `schema_version` | `Integer`, not null | `1` |
| `envelope_json` | `Text`, not null | `scan_report`: the exact `scan_reports.envelope_json` text as committed; `legacy_session`: the canonical JSON (`_encode`) of that row's `get_legacy` entry |

Constraints: `UniqueConstraint('source', 'source_id', 'content_sha256', name='uq_scan_evidence_history_source')`; index `ix_scan_evidence_history_category_id` on (`category`, `id`). **No foreign key** to `scan_reports`, `scan_jobs` or `scan_sessions`: deleting a transient row can never cascade into history.

Why the content hash in the key: a terminal report envelope is immutable (`finish_run` refuses a non-running row), so a report produces exactly one history row; a legacy session's "last result" is overwritten over time, so each distinct content observed by an import is kept once.

### Migration (`backend/migrations/versions/<new>_add_scan_evidence_history.py`)

- `down_revision = 'f7a2c9d41b83'` (the single current head; the implementer re-checks with `ScriptDirectory.get_heads()` and stops if it differs).
- `upgrade()`: `create_table` with the columns, unique constraint and index above. Nothing else; no data copy (the import is a separate, explicit step).
- `downgrade()`: **non-destructive.** Counts rows; if any row exists it raises `RuntimeError("scan_evidence_history holds retained evidence; refusing destructive downgrade")` and changes nothing; only an empty table is dropped (index, then table).
- Revision docstring states it is additive and that downgrade refuses to drop data.

## Part 2: atomic retention (`backend/app/services/scan_evidence_history.py`, new)

Interface:

- `history_enabled() -> bool`: `get_settings().SCAN_EVIDENCE_HISTORY_ENABLED`. Read at call time (so tests can toggle via `get_settings.cache_clear()`).
- `async record_report(db, row: ScanReport) -> bool`: inserts one `scan_report` history row from an **already flushed, terminal** `ScanReport` (`row.status in TERMINAL_STATES`; anything else raises `ValueError`), copying `row.envelope_json` byte for byte, `category`, `generation`, `status`, hash. Uses the dialect insert (`sqlite` / `postgresql`, as `begin_run`) with `on_conflict_do_nothing(index_elements=['source','source_id','content_sha256'])`; returns True if a row was inserted. Must run inside the caller's open transaction; never commits, never opens a transaction.
- `async entries_for(db, *, source, source_id) -> list[dict]`: read-only helper returning the rows for one source id ordered by `id` (dicts with every column; `envelope_json` as stored text). For tests and P04.2; no route uses it in this slice.

Changes in `scan_reports.py` (only these):

- `finish_run`: after the terminal `update(...).returning(...)` succeeds and **before** the usable-pointer update and `_prune`, if `history_enabled()`: re-read the row (`db.get(ScanReport, run_id, populate_existing=True)`) and `await scan_evidence_history.record_report(db, row)`. The stored `envelope_json` is therefore exactly the text the returned envelope was decoded from.
- `recover_interrupted`: after `await db.flush()` of the interrupted rows and before the prune loop, if enabled, `record_report` for each row it terminalized.
- `_prune` (gapless at the point of deletion; plan audit round 1, G1): when `history_enabled()`, it first selects the rows it is about to delete (the exact same WHERE clause: this category, `status != 'running'`, id not in the retained pointers) and calls `record_report` for each one, in the same transaction, **before** the `DELETE`. Already-recorded rows are no-ops (`on_conflict_do_nothing`). So every prune path (`begin_run`, `finish_run`, `recover_interrupted`) records a row before deleting it, including rows that became terminal while retention was still off. With the setting off, `_prune` is byte-for-byte unchanged (no select, same delete).
- `begin_run` gets no other change: it terminalizes nothing, and its `_prune` is covered by the line above.
- Any exception from `record_report` propagates inside the `async with db.begin()` block, so the transaction rolls back: the run stays `running`, pointers and pruning are not applied, and the caller gets the same `ScanReportStorageError` (for `SQLAlchemyError`) or `ValueError` it gets today. No terminal state without its history copy when retention is on.

Activation: no ordering constraint between switching retention on and running the import. Rows that are still present when retention is on are recorded at the latest when a prune would delete them; the import (Part 3) copies the two retained pointers and legacy sessions, which pruning never deletes. Rows already deleted before switch-on are gone and cannot be recovered by this slice (stated in the PR). Activation itself is an owner step outside this slice.

## Part 3: idempotent import

`async import_existing(db) -> dict` in `scan_evidence_history.py`, one transaction (`async with db.begin()`), returns `{'scan_report': {'inserted': n, 'already_present': m, 'skipped_running': r}, 'legacy_session': {'inserted': n, 'already_present': m}}`:

- **Reports**: every `scan_reports` row with `status != 'running'` → `record_report` (running rows are counted as `skipped_running`, never recorded: they are not terminal and are never pruned).
- **Legacy sessions**: for each entry of the existing `scan_reports.get_legacy(db)` (which already returns only safe projected payloads, marks malformed or unsafe fields as unavailable and never guesses a category) → one `legacy_session` row with `source_id = entry['legacy_id']`, `status = entry['status']`, `category = 'legacy/unclassified'`, `envelope_json = _encode(entry)`. Raw `last_request_json` / `last_result_json` text is never copied.
- Sources are read only: no update or delete on `scan_reports`, `scan_report_heads` or `scan_sessions`.
- Works whether or not `SCAN_EVIDENCE_HISTORY_ENABLED` is on (it is an explicit operator step).
- `get_legacy` runs inside the import's transaction (it executes a plain select and opens no transaction of its own; the implementer confirms this and stops if not).

Script `backend/scripts/import_scan_evidence_history.py`: uses `AsyncSessionLocal`; default **dry run** that prints the counts the import would produce (computed by running the import in a transaction that is rolled back); `--apply` commits. Prints counts only, never payloads or the database URL. No caller runs it automatically.

## Tests (red first; `backend/tests/test_scan_evidence_history.py` and `backend/tests/test_scan_evidence_history_migration.py`)

Every service test runs on **SQLite** (temp file, `ScanReportBase.metadata.create_all` plus the `ScanSession` table) and, parametrized, on **PostgreSQL** when `SCAN_EVIDENCE_TEST_POSTGRES_URL` points at a throwaway database (skipped otherwise; the same throwaway guard as `test_scan_jobs_migration.py`: refuse a database that already holds unrelated tables). The PR evidence must include a run with the PostgreSQL URL supplied (a local throwaway server in the session).

Migration (`test_scan_evidence_history_migration.py`), SQLite and PostgreSQL:
1. Upgrade from `f7a2c9d41b83` to the new head creates the table, unique constraint and index; existing `scan_reports` / `scan_report_heads` / `scan_sessions` rows are byte-identical before and after.
2. Downgrade on an empty table drops it; upgrade again works.
3. Downgrade with one row present raises and leaves the table and the row intact.
4. Model metadata and migration agree (column names, nullability, unique constraint name).

Retention (`test_scan_evidence_history.py`), each on both engines:
5. **Disabled default**: with the setting off, three runs in one category → history table empty; `scan_reports` rows, heads and returned envelopes identical to a run of the same sequence on the pre-change code path (assert the same pruned set: only latest/usable remain).
6. **Three successes**: enabled; three complete runs with diagnostics in `stocks` → `scan_reports` keeps only the newest (latest = usable); history holds exactly three `scan_report` rows, each `envelope_json` equal byte for byte to the envelope text committed by its `finish_run` (compare with `json.dumps` of the returned envelope via `_encode`), generations 1, 2, 3, correct hashes.
7. **Failures**: a `failed` run with `error_code='scan_failed'` and no diagnostics, and a `cancelled` run → each recorded once with its status; a failed run with `promote_usable=False` diagnostics recorded with those diagnostics.
8a. **Pre-enable rows are recorded before pruning** (G1): with retention off, write A (`failed`, `promote_usable=False` diagnostics, latest) and B (`complete`, usable); turn retention on; run `begin_run` in that category **without importing** → A is deleted from `scan_reports` and its exact `envelope_json` is in history; B stays in `scan_reports` (and is recorded by the import later). Same for a prune triggered by `finish_run` and by `recover_interrupted`.
8. **Interrupted**: a running row terminalized by `recover_interrupted` → recorded with status `interrupted`; a second `recover_interrupted` records nothing more.
9. **Rollback**: enabled; make the transaction fail after `record_report` (monkeypatch `scan_reports._prune` to raise `SQLAlchemyError`) → `finish_run` raises `ScanReportStorageError`; the run is still `running`, heads unchanged, history has no row for it. Same for `record_report` itself raising.
10. **Category isolation**: runs in two categories; pruning one never touches the other's history rows.
11. **No cascade**: delete the `scan_reports` row of a recorded run directly, and run `prune_jobs` with finished jobs present → its history row is unchanged. Proves no foreign key / cascade on both engines.
12. **Old readers**: with retention enabled, `get_run`, `get_latest` (both `display` values), `get_envelope_json` and `get_legacy` return the same values as with it disabled for the same sequence.
13. **Concurrent finish** (PostgreSQL only, skipped on SQLite): two categories finishing in parallel sessions both record; no duplicate rows.

Import:
14. Pre-existing terminal reports (written with retention off) plus one running row plus two legacy sessions (one with valid JSON, one with malformed `last_result_json` and one with a credential-like key) → first import inserts the terminal reports and both sessions; the running row is `skipped_running`; the malformed/unsafe fields appear as unavailable exactly as `get_legacy` marks them, and no raw source text or unsafe key appears in any history row.
15. **Duplicate import**: running the import twice → second call inserts 0, `already_present` equals the first call's inserted counts; row count unchanged.
16. **Changed legacy content**: update a session's `last_result_json`, import again → exactly one new `legacy_session` row for it; the old row stays.
17. **Import after enabled retention**: runs recorded by Part 2 are `already_present` on import (same key), never duplicated.
18. Sources untouched: `scan_reports`, `scan_report_heads`, `scan_sessions` byte-identical after import.
19. Script: dry run reports counts and leaves the table empty; `--apply` inserts; output contains no envelope text and no URL.

Existing suites that must stay green unchanged: `test_scan_reports*.py`, `test_scan_report_lifecycle*.py`, `test_scan_report_routes.py`, `test_linked_reads*.py`, `test_scan_job*.py`, and the full backend suite.

## Tickets (build order)

1. **T1 schema**: model, migration, setting `SCAN_EVIDENCE_HISTORY_ENABLED = False`, migration tests 1-4. Size M, complexity 3.
2. **T2 atomic retention**: `scan_evidence_history.record_report` / `entries_for` / `history_enabled`, the two hooks in `scan_reports.py`, the `_prune` record-before-delete, tests 5-13 and 8a. Blocked by T1. Size M, complexity 4.
3. **T3 import**: `import_existing`, the script, tests 14-19. Blocked by T2. Size M, complexity 3.

## Acceptance (from #943)

- Approved schema revision under `backend/migrations/versions` and `scan_report.py` with a dedicated historical store → Part 1 (approval: one-way door, Kenneth merges).
- Prevent loss to `scan_reports.py` pruning via atomic retention, then import safe legacy evidence idempotently → Parts 2 and 3.
- Never cascade history deletion from transient job/report cleanup → no foreign keys, test 11.
- Retention across three successes, failures, duplicate imports, rollback and old-reader access on SQLite and PostgreSQL → tests 5-19, both engines.
- Classic default, risk, order and access controls untouched; isolated data only; no production activation, no destructive migration, no broker writes → setting off by default, import never automatic, non-destructive downgrade.
