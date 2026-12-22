# OPTION-CHAIN-SNAPSHOT (#689): nightly option-chain snapshot plan

**Board item / tracking issue:** #689 (`OPTION-CHAIN-SNAPSHOT`)
**Branch:** `board/option-chain-snapshot-1210eb8f`
**Door:** one-way (database schema: two new tables and an Alembic migration; deleting data: retention, size cap, manual delete, export-then-delete). Kenneth merges.
**Ratings:** size:L (new job, two tables, delete tooling, ~4 tickets) · complexity:3 (Tradier fetch, governor, scheduler, Alembic, prune coordinate; no numerical-unit work because values are stored raw) · P3 (Kenneth: not urgent).

## Goal

Record our own end-of-day option chains every trading day, raw, so the option-side search-profile values (#187) can be measured after 8-12 weeks. Collection only: no profile value is derived or changed here, nothing is bought, no intraday snapshots.

## Starting point in the code (verified on `origin/main` a54ac0db5)

- **Tradier.** `app/data/market.py`: `get_tradier_creds()` (:42) returns `(token, base)` (live store token, then paper/sandbox store token, then env); `_headers()` (:145); `_is_sandbox_base()` (:68). `await _tradier_get_async(client, url, *, params, headers, timeout, retries=2)` (:285) admits every call on the `"tradier"` governor bucket (`app/data/governor.py`, 2 req/s, capacity 15), waits for a token and retries a 429 after Retry-After; `RateLimited` propagates when retries run out. The fire-path overdraft is auto-trade only and is not used here.
- `fetch_option_chain_async` (:1908) is **not** reused: it filters (drops `ask <= 0` rows, other option type, bad strikes), normalises (mid, rounded theta, IV x100) and drops raw bid/ask/last/gamma/vega/rho/timestamps. The issue asks for raw rows including one-sided/zero rows, so the new module calls the same Tradier endpoints itself through `_tradier_get_async`, like `app/services/income_chain.py` (:303) and `scripts/tradier_chain_raw_sample.py` (`_as_list` :171, because Tradier collapses a one-element list into an object and an empty one into `null`).
- **Raw chain row fields** (fixture `tests/fixtures/income/tradier_put_chain_in_session_2026-12-21.json`): `symbol` (OCC), `underlying`, `option_type`, `expiration_date`, `strike`, `bid`, `ask`, `last`, `bidsize`, `asksize`, `volume`, `open_interest`, `bid_date` / `ask_date` / `trade_date` (epoch ms), `greeks{delta, gamma, theta, vega, rho, phi, bid_iv, mid_iv, ask_iv, smv_vol, updated_at}`.
- **Schedulers.** `confidence_scheduler.py` + `confidence_schedule_store.py` + `confidence_job.py` are the template: module-level APScheduler via `scheduling_tz.get_or_rebuild_scheduler()`, `configure(enabled, time)`, `next_run_time()`, `start()`, `shutdown()`, `start_if_idle()` guarding a second run with module `_state` / `_task`; YAML store with atomic tmp + `os.replace`; started and shut down in the `app/main.py` lifespan in try/except.
- **Trading days.** `app/services/history_gap_detector.py`: `is_nyse_trading_day(d)` (:126) with NYSE holidays and special closures (no half days).
- **Database.** `app/database.py` `AsyncSessionLocal`; dev SQLite (aiosqlite), production Postgres (asyncpg). Each new table has its own standalone `DeclarativeBase` (as `models/ohlcv_daily.py`, `IngestionRunBase`), added to `migrations/env.py` `target_metadata`, and to the test `_app_db_tables` fixture in `tests/conftest.py` (:452-481). Alembic single head today: `d8a3c1e7f592`; files `<12-hex>_<slug>.py`.
- **Symbols.** Watchlist = table `watchlist_symbols` (`models/watchlist.py`, `symbol` unique). Latest options scan = `scan_sessions` row `id="current"`, `last_result_json` = a `ScanResult` whose `candidates` is the capped shortlist; readers check `schema_version >= SCAN_RESULT_SCHEMA_VERSION` (pattern `routers/watchlist.py:31-55`).
- **IV rank.** `app/data/tastytrade_iv.py` `fetch_iv_metrics_tastytrade(symbols) -> {sym: {"ivRank", "ivPercentile"}} | None` (0-100 scale, not clamped, may exceed 100); sync, called from async code with `await asyncio.to_thread(...)` (precedent `market.py:2072`).
- **Settings.** No pydantic model; the validated-section pattern is `history_incremental.py:101-153` (frozen dataclass + `load_params(settings)` raising `ValueError` naming the key, defaults when absent), plus a commented block in `config/settings.example.yaml`.
- **Scripts.** `backend/scripts/history_gap_detector.py` pattern: `sys.path` insert, `build_parser()`, `async def main(argv) -> int` with `AsyncSessionLocal`, `sys.exit(asyncio.run(main()))`; tested in `tests/test_history_gap_detector_cli.py`.
- **Phone guard.** `mobile_auth_guard.py` allows edge writes only on an exact list of nine; the new POST routes are therefore denied from the phone with no change.
- No pyarrow / parquet dependency in `requirements.txt`.

## Design

### 1. Storage: two tables, one migration

New model file `app/models/option_chain_snapshot.py`, own base `OptionChainSnapshotBase(DeclarativeBase)`.

**`option_chain_snapshot`** (one row per contract per snapshot day). Primary key `(snapshot_date, option_symbol)`; index `ix_ocs_underlying_date (underlying, snapshot_date)`.

| Column | Type | Null | Source |
|---|---|---|---|
| `snapshot_date` | Date | no | the session date (section 3) |
| `option_symbol` | String(40) | no | row `symbol` (OCC) |
| `underlying` | String(16) | no | the requested symbol (upper case) |
| `expiration_date` | Date | no | the expiry requested (row `expiration_date` must equal it, else the row is skipped and counted) |
| `option_type` | String(8) | yes | row `option_type` raw (`call` / `put`) |
| `strike`, `bid`, `ask`, `last` | Float (double) | yes | raw |
| `bidsize`, `asksize`, `volume`, `open_interest` | BigInteger | yes | raw |
| `bid_date`, `ask_date`, `trade_date` | BigInteger | yes | raw epoch ms |
| `delta`, `gamma`, `theta`, `vega`, `rho`, `phi`, `bid_iv`, `mid_iv`, `ask_iv`, `smv_vol` | Float (double) | yes | `greeks.*` raw |
| `greeks_updated_at` | String(32) | yes | `greeks.updated_at` raw text |
| `fetched_at` | DateTime(timezone=True) | no | UTC time the symbol's chains were fetched |

Raw means: a value Tradier sends as a finite number is stored unchanged (no rounding, no x100, no mid); `null`, a missing key, a non-number, a bool, NaN or infinity is stored as NULL (missing stays missing, never 0); `0` is stored as `0`. One-sided rows (bid 0 or null, ask 0 or null) are kept. Float is double precision on both Postgres and SQLite, so values such as gamma `0.000123` are not truncated (a `Numeric(12,4)` column would). Integers accept only int-valued numbers; anything else is NULL.

**`option_chain_snapshot_symbol`** (one row per symbol per snapshot day; written in the **same transaction** as that symbol's contract rows, so its presence means the symbol is complete for that day). Primary key `(snapshot_date, symbol)`.

| Column | Type | Null | Meaning |
|---|---|---|---|
| `snapshot_date`, `symbol` | Date, String(16) | no | key |
| `underlying_last`, `underlying_close`, `underlying_prevclose` | Float | yes | Tradier quote `last`, `close`, `prevclose` raw |
| `underlying_trade_date` | BigInteger | yes | quote `trade_date` raw ms |
| `iv_rank`, `iv_percentile` | Float | yes | Tastytrade as returned (0-100 scale, unclamped) |
| `iv_source` | String(16) | yes | `"tastytrade"` when the IV values came from it, else NULL |
| `expiries` | Text | no | JSON list of the ISO expiries fetched |
| `row_count` | Integer | no | contract rows written |
| `feed` | String(8) | no | `"live"` or `"sandbox"` (sandbox is 15 minutes delayed) from `_is_sandbox_base` |
| `fetched_at` | DateTime(timezone=True) | no | as above |

Migration `migrations/versions/<12-hex>_add_option_chain_snapshot_tables.py`, `down_revision = "d8a3c1e7f592"` (re-checked against the live single head when the ticket is built; if main moved, the then-single head), `op.create_table` x2 + index; `downgrade` drops both. Base added to `migrations/env.py` and to `_app_db_tables`. Not added to the SQLite lifespan `create_all` list (Postgres uses Alembic; dev SQLite users run `alembic upgrade head`), matching `ohlcv_daily`.

### 2. Settings section `option_chain_snapshot` (settings.yaml)

Loader `app/services/option_chain_snapshot_config.py`: frozen dataclass + `load_params(settings) -> SnapshotParams`, defaults when the section is absent, `ValueError` naming the key on a bad value (the run then refuses and reports the error; nothing is fetched or deleted).

| Key | Default | Rule |
|---|---|---|
| `include_watchlist` | `true` | bool |
| `include_scan_shortlist` | `true` | bool |
| `extra_symbols` | `[]` | list of tickers matching `^[A-Z][A-Z0-9.\-]{0,9}$` after upper-casing |
| `max_symbols` | `60` | int 1-500 |
| `min_dte` | `5` | int 0-60 |
| `expiry_targets_dte` | `[30, 60, 90]` | 0-5 distinct ints, each > `min_dte` and <= 400 |
| `retention_days` | `365` | int >= 0; `0` keeps everything |
| `size_cap_mb` | `0` | number >= 0; `0` = no cap |
| `cap_bytes_per_row` | `320` | int 50-5000; converts the cap into a row budget (section 7) |
| `enforce_size_cap` | `false` | bool; `false` only warns |

A commented block with these keys is added to `config/settings.example.yaml`.

### 3. Which session a run records (`resolve_snapshot_date(now_utc) -> date | None`)

**Tradier rolls the day at 08:00 ET** (measured in `docs/superpowers/plans/2026-09-30-no-live-quote-plan.md` §1 point 3): every `bid_date` / `ask_date` is re-stamped to about 08:00 ET, `volume`, `bidsize` and `asksize` go to 0 and the quote `close` goes to null, with no new prices; `prevclose` also rolls. After that moment the feed no longer holds the previous session's values, and the stored timestamps would not reveal it. So a session may only be recorded inside its **snapshot window**: from **16:15 ET on the session day** (options on index ETFs trade to 16:15) until **07:55 ET on the next calendar day** (a 5-minute margin before the roll).

In America/New_York time, with `is_nyse_trading_day`, for `now`:

- today is a trading day and the time is **16:15 or later** → today;
- the time is **before 07:55** and **yesterday** (calendar) was a trading day → yesterday;
- anything else → `None` (outside every window: during the session, between 07:55 and 16:15 on a trading day, or on a weekend / holiday after 07:55). The run refuses with `status="outside_window"` and records nothing.

`snapshot_window_end(session_date)` = 07:55 ET on `session_date + 1 calendar day`. A run that **straddles** the end of the window does not record anything fetched after it: before each symbol's first request **and** again after its last chain response, the run checks `now < window_end`; once false, that symbol and every remaining one are marked `failed` ("window closed") and nothing more is written. A missed session (e.g. the PC was off) is therefore lost rather than recorded from rolled data; the run summary and log say so. Half-day closes are not modelled (the 16:30 schedule is after them anyway).

### 4. Symbols (`collect_symbols(db, params) -> (symbols, dropped)`)

Order: `extra_symbols`, then watchlist symbols (if enabled), then the options scan shortlist (if enabled: `scan_sessions` id `"current"`, schema check as `routers/watchlist.py`; an unreadable or old-schema result contributes nothing and is logged, never an error). Upper-case, validate with the ticker pattern (invalid ones logged and dropped), de-duplicate keeping first occurrence, cap at `max_symbols` (the cut ones are counted in the run summary).

### 5. Fetch and write (`app/services/option_chain_snapshot.py`)

`async run_snapshot(*, now_utc=None, symbols=None, params=None) -> RunSummary`:

1. Load params; resolve the snapshot date (refuse with `status="outside_window"` when `None`); resolve symbols (or use the given list, validated the same way).
2. Read the already-complete symbols for that date from `option_chain_snapshot_symbol` and skip them (`skipped_existing`). This is the idempotency rule: re-running the same day fetches and writes nothing for a complete symbol, and fills in only the symbols that failed before.
3. One Tradier quotes call per chunk of 50 remaining symbols (`GET /v1/markets/quotes`, `symbols=A,B,...`, `greeks=false`) for the underlying fields; one `asyncio.to_thread(fetch_iv_metrics_tastytrade, remaining)` call for IV rank/percentile. Either failing leaves those fields NULL; it never fails a symbol.
4. Per symbol, sequentially, inside its own `try` (any exception, including `RateLimited`, timeouts, HTTP errors and parse errors, marks only that symbol `failed` with a short reason and the run continues):
   - `GET /v1/markets/options/expirations` (`symbol`, `includeAllRoots=true`), `_as_list`, parse ISO dates (unparseable entries ignored).
   - `select_expiries(expirations, snapshot_date, min_dte, targets)` (pure): `dte = (expiry - snapshot_date).days`; eligible = `dte >= min_dte`; pick (a) the first eligible expiry, and (b) for each target `T`, the eligible expiry minimising `|dte - T|` (tie → the earlier one), kept only if `|dte - T| <= T / 2`; de-duplicate, sort. No eligible expiry → symbol fails "no expiry at or after min_dte".
   - For each chosen expiry: `GET /v1/markets/options/chains` (`symbol`, `expiration`, `greeks=true`); `options.option` through `_as_list`. Both calls and puts come in the one response. An HTTP status other than 200, or an expiry whose list is empty, fails the symbol (all-or-nothing: a symbol is either fully recorded for the day or not at all).
   - Map each row to the table (section 1). A row with no `symbol`, or an `expiration_date` different from the requested expiry, is skipped and counted (`rows_skipped`); a duplicate `option_symbol` within the symbol's rows keeps the first and is counted.
   - Write in one transaction: insert the contract rows and the `option_chain_snapshot_symbol` row with dialect `insert(...).on_conflict_do_nothing()` (`sqlalchemy.dialects.postgresql` / `.sqlite`, chosen from the engine dialect name), commit. On conflict (a parallel writer finished the same symbol first) nothing is duplicated.
5. Prune (section 7) after the snapshot, only when the run did not refuse.
6. Return `RunSummary(snapshot_date, status, symbols_requested, recorded, skipped_existing, failed{symbol: reason}, symbols_dropped_by_cap, rows_written, rows_skipped, prune result, size warning, started_at, finished_at)`; also kept as the module's last-run state and logged.

Requests: about 1 expirations + 2-4 chain calls per symbol plus a quote call per 50 symbols, all on the shared governor (2 req/s), so the default 60 symbols take about 2-3 minutes and cannot exceed Tradier's limit. Sequential per symbol on purpose (no gather), so the job cannot starve the scanner's bucket.

### 6. Schedule, trigger, status

- `app/services/option_chain_snapshot_schedule_store.py`: YAML `config/option_chain_snapshot_schedule.yaml` (path override env `BAMENDJOU_OPTION_SNAPSHOT_SCHEDULE_PATH`), `{enabled: false, time_et: "16:30"}`, atomic write, `HH:MM` validation. Added to `.gitignore` (like `confidence_schedule.yaml`). **Default off**: Kenneth switches it on with the POST below after merge.
- `app/services/option_chain_snapshot_scheduler.py`: as `confidence_scheduler.py`, but the cron runs **Monday-Friday at `time_et` in America/New_York** (the job is tied to the US close, not the operator's zone), job id `option_chain_snapshot_nightly`; `start_if_idle()` (second start while running → False). Wired into the `app/main.py` lifespan start/shutdown in try/except like the others.
- Router `app/routers/option_chain_snapshot.py`, prefix `/api/data/option-snapshot`:
  - `GET /schedule`, `POST /schedule` (`{enabled, time_et}`; store write then scheduler reconfigure, store rolled back if the reconfigure fails, as `routers/ingestion.py`);
  - `POST /run` → 202 started, 409 already running; the market-open refusal and the summary appear in `GET /status`;
  - `GET /status` → last run summary + storage status (section 7) + next run time.
  - No HTTP delete endpoint: deleting is CLI-only (section 8), so nothing remote can delete stored history. The phone guard already denies the two POSTs.

### 7. Bounded storage (`app/services/option_chain_snapshot_store.py`)

One filter type, used by every count, export and delete so they cannot disagree: `SnapshotRange(date_from: date | None, date_to: date | None, symbols: tuple[str, ...] = (), fetched_before: datetime | None = None)`, inclusive dates; the same predicate applies to the contract table (`underlying IN symbols`) and the symbol table (`symbol IN symbols`).

- `storage_status(db) -> {rows, symbol_days, oldest, newest, table_bytes}`: `table_bytes` = `pg_total_relation_size` of both tables (indexes included) on Postgres; `None` on SQLite (shown as "unknown", never 0).
- `estimate_bytes(db, rng, params)`: `rows_in_range x cap_bytes_per_row` (labelled an estimate). It never uses `table_bytes`, which on Postgres keeps its high-water mark after deletes.
- `delete_range(db, rng) -> {date: (contract_rows, symbol_rows)}`: the distinct `snapshot_date`s in range, oldest first; **one transaction per date** deleting both tables' matching rows. Nothing outside the predicate is touched.
- **Retention** (nightly, after the snapshot): `retention_days > 0` → `delete_range(date_to = snapshot_date - retention_days days - 1 day)`, i.e. keep the last `retention_days` calendar days including the snapshot date.
- **Size cap** (nightly, after retention, when `size_cap_mb > 0`): Postgres does not shrink a table's file after `DELETE` (autovacuum only marks the space reusable), so `pg_total_relation_size` stays at its high-water mark across nights, and anything derived from it (including `table_bytes / rows`) would keep reporting "over the cap" and delete more history every night. **The cap is therefore a row budget and never reads the file size**: `row_budget = floor(size_cap_mb x 1_000_000 / cap_bytes_per_row)`; with `rows` = the current live contract-row count (`COUNT(*)`, after retention), walk the oldest dates subtracting each date's contract-row count while `rows > row_budget`; **the snapshot date itself is never deleted**. Rows that are gone are not counted again the next night, so once under budget nothing more is deleted, whatever the file size. `enforce_size_cap: false` → only a warning in the summary and log, naming the dates that would go. Works the same on SQLite. `storage_status` separately reports `table_bytes` (file size, informational) and, on a fresh table before any delete, `table_bytes / rows` is the measured figure Kenneth can copy into `cap_bytes_per_row` (documented).
- **Space reclaim** (documented, not automated): Postgres reuses freed space via autovacuum; returning it to the disk needs `VACUUM FULL option_chain_snapshot` (locks the table) by hand. SQLite needs `VACUUM`.

### 8. CLI `backend/scripts/option_chain_snapshot_admin.py`

- `status` — storage status.
- `run` — runs `run_snapshot` in-process once (same rules as the trigger; prints the summary).
- `delete [--from D] [--to D] [--symbol S ...] [--all] [--confirm]` — refuses with no `--from`/`--to`/`--symbol` unless `--all`. Without `--confirm`: dry run, prints rows per table, dates affected and the estimated size, changes nothing. With `--confirm`: `delete_range`, prints what was deleted.
- `export --out PATH [--from D] [--to D] [--symbol S ...] [--all] [--delete --confirm]` — writes gzip CSV (`.csv.gz`, fixed column order, header row, NULL as empty field, floats via `repr` so they round-trip exactly) of the contract rows and a sibling `<PATH>.symbols.csv.gz` of the symbol rows; refuses to overwrite an existing file. The range gets `fetched_before = <time the command started>` so rows a running snapshot writes meanwhile are neither exported nor deleted. With `--delete --confirm` (export-then-delete), per date oldest first: export that date's rows, re-open and count the file's rows for that date, compare to the date's DB count; only if all three agree, delete that date with the same range in one transaction and check the deleted counts equal the exported counts, else roll back that date and stop with an error (earlier dates stay deleted and exported). `--delete` without `--confirm` is a dry run of the export plus the delete counts, writing nothing.
- Parquet is not added (no dependency today); the issue allows CSV.

### 9. Docs

- `docs/architecture.md`: the job, the two tables, the schedule file and the CLI, in the existing scheduler / backend-module lists.
- New `docs/data/option-chain-snapshot.md`: what is stored and why (raw), the session rule, settings, how to switch it on, retention and the size cap (with the Postgres caveat), space reclaim, and the expected size: about 480 contract rows per symbol per day (4 expiries x ~60 strikes x 2 types; liquid index ETFs far more), ~320 bytes per row with indexes on Postgres, so 60 symbols ≈ 9 MB per trading day ≈ 200 MB per month ≈ 2.4 GB per year at the default retention. Marked as an estimate; `status` shows the real figure after the first run.

## Tickets (proposed breakdown; cut after the plan audit and Kenneth's ok, because the door is one-way)

1. **T1 — Raw snapshot core.** Model + migration (+ env.py, conftest), `select_expiries`, row mapping, `resolve_snapshot_date`, `run_snapshot` with an explicit symbol list, quotes + IV enrichment, per-symbol all-or-nothing write, idempotent skip. Tests: expiry selection (weekly-rich, monthly-only, none eligible, ties, tolerance drop, dedup), session window (trading day 16:14:59 refused, 16:15 → today; next morning 07:54:59 → yesterday, 07:55 / 08:00 / 08:30 / 09:29 refused; Saturday 07:00 after a Friday session → Friday, Saturday 10:00 refused; morning after a holiday refused; a run whose clock passes 07:55 between two symbols records the first and marks the second "window closed" with no rows), raw mapping (zero kept 0, null/NaN/bool → NULL, one-sided rows kept, gamma 0.000123 unchanged), idempotency (second run writes nothing, failed symbol filled on re-run), one symbol's chain failing (HTTP 500 / RateLimited) does not abort the others and writes none of its rows, Tradier single-object and `null` list shapes. Tradier mocked with respx; governor via `Governor.for_testing`. Blocked by: none.
2. **T2 — Schedule, symbols, trigger.** Settings loader, `collect_symbols`, schedule store, scheduler (ET, Mon-Fri), router (`schedule`, `run`, `status` without storage part), lifespan wiring, `.gitignore`. Tests: params validation, symbol order/dedup/cap/old-schema scan, store round-trip and rollback, 409 on a second run, next run in ET across DST. Blocked by: T1.
3. **T3 — Storage tools.** `SnapshotRange`, `storage_status`, `estimate_bytes`, `delete_range`, CLI (`status`, `run`, `delete`, `export` incl. export-then-delete). Tests: dry run changes nothing; confirmed delete removes exactly the range (rows on the boundary dates and other symbols survive); `--all` guard; export round-trip equals DB rows; export-then-delete with a row written after the start survives; mismatch rolls back the date. Blocked by: T1.
4. **T4 — Retention, size cap, status, docs.** Nightly prune in `run_snapshot`, size-cap row-budget walk (never the snapshot date; warn vs enforce; same on SQLite), storage part of `GET /status`, `docs/architecture.md`, `docs/data/option-chain-snapshot.md`, settings example block. Tests: retention boundary (day `retention_days` kept, day before deleted), `retention_days: 0` deletes nothing, row budget stops at the right date, never deletes the newest date, warn-only deletes nothing, and two simulated nights with an unchanged (high-water) file size: the second night deletes nothing once the live rows are within budget. Blocked by: T2, T3.

## Acceptance (from the issue) and how it is shown

- Scheduled and on-demand runs: T2 tests + one manual `run` on the mini PC after merge (Kenneth; the PR says how).
- No duplicates on a re-run: T1 idempotency test.
- Retention, date/symbol delete (dry run and confirmed), export-then-delete, size cap: T3/T4 tests, each asserting rows outside the range survive.
- Expiry selection, idempotency, one-sided rows raw, one failing symbol not aborting: T1 tests.
- Python 3.11; plan audit and code audit clean per `audit_rule`; sabotage check before the PR.

## Out of scope

Deriving or changing any profile value; buying data; intraday snapshots; a UI for the schedule (endpoints only; a settings card can follow); Parquet.

## Plan audit record

- **Round 1** (fresh gate-auditor, plan at 7404a0193): 2 gate findings, both fixed in this file. F1: a run between 08:00 and 09:30 ET would store Tradier's 08:00 ET rolled values under the previous session's date (fixed: snapshot window, section 3). F2: a size cap derived from the Postgres file size would delete more history every night (fixed: row budget, section 7).
- **Round 2** (fresh gate-auditor, fixes only, 7404a0193..aff4bcbac): 0 gate findings. Plan audit clean.
