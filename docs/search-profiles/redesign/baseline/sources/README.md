# P00.1 source reconciliation

All comparisons end at `b259173c1cd6a2a5d9a4f6548822ca57d5817cb0`. Run from the repository root in a full Git checkout with frontend dependencies installed. The replay used Linux, Python 3.11.18, Node 24.22.3 and TypeScript 5.9.3.

```sh
python docs/search-profiles/redesign/baseline/sources/check.py
(cd backend && env -i PATH="$PATH" HOME=/tmp LANG=C.UTF-8 python -m pytest -q tests/test_scan_report_lifecycle.py)
```

`generate.py` beside the checker rebuilds only these three CSVs. The checker compares against regenerated output and independently enumerates every Git delta without rename detection. Removing the last path from a temporary copy failed with missing `start-backend.bat`. The unmodified evidence passed.

## What changed

- [paths.csv](paths.csv) covers 2,881 distinct changed paths. The index column compares against `3ec716fbdc5302d2bd3759a9671ab60f1c1b49ae` (186 changes), audit against integrated Lane A `00b4ab54069e2a43e0a66cd1f183f5fa2347f336` (2,864), runtime against original Lane A `27fe5182a90ae1b40bee53bdf01484b92dab136c` (2,881). A, M, D and = mean added, modified, deleted and unchanged respectively. A blank base blob indicates deletion.
- [index.csv](index.csv) joins the [design CSV](../../source-index.csv) on source. All 5,686 historical entries match their pinned blobs. Of 679 sources, 646 are unchanged, 33 changed and 24 new sources bring the total to 703. Use the base blob for changed paths. Old line numbers apply only to the old bytes. The design boundary includes the four rule YAMLs and omits tests, fixtures and dev pages. The broader path comparison includes those omissions.
- [structure.csv](structure.csv) joins the [prior application audit](../../../../superpowers/audits/app-audit/APP-AUDIT-INVENTORY/README.md) by route, definition and native candidate ID. The generator runs the original structural tool in a temporary Git archive with only the baseline SHA substituted. Current counts are 58 entry files, 393 definitions and 1,210 native candidates. Across these units 480 IDs appeared, 126 disappeared, 633 records changed and 548 matched. Movement or metadata edits can change a record. Changed content can issue a new native ID. The prior annotations and state templates remain historical. Four component files were outside reachability and backend restart discovery remains pending.

The owner column assigns primary [inventory](../../inventory.md) review boundaries. Exclusions apply only to source classification. X-docs covers documentation, historical evidence and instructions. X-tests covers fixtures, tests and test infrastructure. X-tools covers repository automation, launch scripts and developer configuration. X-shared covers dashboard styling, shell, display primitives and generic helpers without their own inventory workflow. Their consumers still require rendered checks. This review does not authorize removal or certify runtime parity.

## Phone identity at this base

Commit `596f1a56` (#844) supersedes the blanket loss described at the design revision. In `backend/app/services/scan_report_lifecycle.py`, the projection now accepts calendar expiry strings and strictly formatted pipe labels. The phone reader in `phone_trade_card.py` selects contract, nested expiry and leg expiry. The isolated lifecycle suite passed 34 tests including a call, fractional put, malformed dates and rejected label text. It uses synthetic inputs and temporary SQLite. No application server or broker was started.

The string checks alone do not bind the symbol or strike to a particular candidate, require a positive strike or limit the keys to Options paths. P01 still needs independent job and report read-back, contradiction, security and ordered spread tests. Previously stripped data remains unavailable. Preserve the newer mobile paper-order and authorization boundaries.
