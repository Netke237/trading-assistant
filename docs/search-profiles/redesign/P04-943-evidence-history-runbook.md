# Scan evidence history: runbook (#943)

## What the table holds

`scan_evidence_history` keeps copies of finished scan evidence, so that cleanup can no longer lose it:

- `scan_report` rows: the exact stored report of every finished run (complete, failed, cancelled, no data, interrupted).
- `legacy_session` rows: the safe view of an old `scan_sessions` entry. Unreadable or unsafe fields are marked unavailable. Raw request and result text is never copied.

Rows are only added. Nothing in the app deletes or changes them, and no screen reads them yet. The table is created by Alembic revision `b6e1f4a8c2d7` (on SQLite, at startup).

## Retention is off by default

`SCAN_EVIDENCE_HISTORY_ENABLED` is `False`, so scans write nothing to the table and cleanup deletes old reports as before.

Switching it on is a later step for Kenneth, after both:

1. #969 is merged.
2. Report size and the number of scans per day are measured on the mini PC, to know how fast the table grows. Nothing removes history rows.

To switch it on, set `SCAN_EVIDENCE_HISTORY_ENABLED=True` in the backend's environment (or `backend/.env`) and restart the backend. `docker-compose.yml` passes only the variables listed under the backend's `environment:`, and this one is not listed: under Docker Compose, add it there first.

## When a history write fails

With retention on, a failed history write fails the whole scan report save. The report is not saved without its copy:

- The scan reports that report storage is unavailable, and nothing is pruned.
- This also applies to the startup step `recover_interrupted` (`backend/app/main.py`), which marks unfinished scans as interrupted. So a broken history table (missing, or the disk is full) **can stop the backend from starting**.

The log line starts with `scan_evidence_history write failed` and names the run and category.

## Kill switch

Set `SCAN_EVIDENCE_HISTORY_ENABLED=False` and restart the backend. Scans and startup then no longer touch the history table. Rows already recorded stay. Reports that cleanup deletes while the switch is off are not copied.

## Importing what already exists

Copies the finished reports still stored and the old scan sessions. The switch does not need to be on, and the import never runs by itself. The table must exist first.

```bash
cd backend
python scripts/import_scan_evidence_history.py           # dry run: counts only, writes nothing
python scripts/import_scan_evidence_history.py --apply   # writes
```

Under Docker Compose (rebuild the image first, so that it contains the script):

```bash
docker compose exec backend python scripts/import_scan_evidence_history.py
```

The script uses the backend's database and prints counts only. Running it again is safe: rows already there are counted as `already_present`. An old session whose content changed since the last import gets one new row. Running scans are skipped. If it fails, nothing is written.

## Downgrade

The migration's downgrade refuses to run while the table holds any row. It only drops an empty table.

## What cannot be recovered

Reports that cleanup deleted before retention was switched on (or before an import) are gone.
