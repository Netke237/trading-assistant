# P00.2 · Recovery and capacity (#933)

**Blocked for mutation.** Kenneth confirmed there is no approved backup. No deployment, private records, credentials or recovery targets inspected. No approval for a destination, operator, restore, expenditure, threshold or tuning is implied.

Pre-agreed synthetic test boundaries

- Rehearsal result checks linked data and history after a fresh restore. It cannot prove application compatibility.
- Archive opening rejects damage and wrong keys. It cannot prove key custody.
- Evidence comparison rejects drift after restoration. It cannot identify omitted stores outside the fixture.

## Scope and trace

Integration base cb2dc0352540f8d551555eb27d78234e499874db. See [P00](../../P00.md), [plan](../../plan.md) 00.2 and 13.2, [Q78](../../decisions.md) and [acceptance](../../acceptance.md) rows 13 and 18.

docker-compose.yml specifies PostgreSQL 15 Alpine with postgres_data and a read-only app bind mount. Verify actual runtime config/data mounts separately. docs/infrastructure-setup.md §Backup Database illustrates plaintext pg_dump and same-database psql. Neither that recipe, a volume, nor local file/browser recovery copies establishes an approved encrypted backup. Deployment engine, installed versions, history, available capacity, encryption, key recovery, destination, restore authority, retention and last successful drill remain unverified. Ask Kenneth to identify the approved operator, target and key custodian, acceptable loss window, downtime, retention and cost ceiling. If none exists, propose a restricted owner-controlled encrypted repository on separate approved storage, independent key custody and recovery test, periodic snapshots plus pre-change capture. No external transfer, destructive recovery or schema change authorized by this proposal.

## Capture boundary

- backend/app/config.py defaults to SQLite ./dev.db. database.py uses configured DATABASE_URL. Tracked backend/migrations/versions graph head f1b8d3a6c472. Record actual revisions, schema fingerprint, indexes, constraints and sequences. Include all schemas and tables, even outside Base (main.py creates mobile auth and conditionally report/job/push tables). Include profiles and opaque snapshots, notes, drawings, watchlists/contracts, journal, portfolio/closed positions and equity, risk budgets/attempts/losses, exposure holds/guards, broker attempts, audit, alerts/rules/history, scan sessions/jobs/reports/heads/scheduled runs, backtest artifacts, provider logs, fundamentals, OHLCV/history state and ingestion runs. Treat mobile enrolment, sessions, passkeys and push subscriptions as sensitive, disable reuse in drills.
- backend/app/services/*schedule_store.py covers backend/config/{scan,confidence,edgar,ingestion,sp500,tuning}_schedule.yaml. Preserve profile_id links and raw pre-load files, including scan schedule versions 1/2 → 3. Inventory effective settings, risk/scoring/contract rules, overrides, tuning outputs, locked verdicts and research manifests. backend/app/data/index_lists.py uses runtime CSVs including retired.csv plus membership state and fallback seeds. confidence_cache.py uses separate backend/data/confidence_cache.db by default. Verify rebuildability and provenance before excluding caches. Handle secrets via separately authorized recovery, no raw config or credentials in evidence.
- Per browser profile and origin, capture before hydration or legacy cleanup. Current frontend/lib/*Store.ts and theme.ts keys with persisted versions follow. The older Lane I audit predates changes.

| Key | Version |
|---|---|
| bamendjou-alerts-v2 | 4 |
| bamendjou-auto-trade | 2 |
| bamendjou:alerts | 2 |
| bamendjou:chart | 2 |
| bamendjou:drawings | 1 |
| bamendjou-portfolio-v1 | 8 |
| bamendjou-risk-v1 | 5 |
| bamendjou:scan-params | 12 |
| bamendjou-scan-store | 19 |
| bamendjou-settings | 25 |
| bamendjou:structure | 2 |
| bamendjou:theme | 1 |
| bamendjou:universe | 1 |

Server-owned legacy imports include bamendjou:search-profiles (0–5, missing version defaults to 0), bamendjou-watchlist-v1 (0–1), bamendjou-watched-contracts-v1 (0–3). Preserve bamendjou:legacy-backup:<key> including alert-delivery, plus historical bamendjou:search-profiles:backup-<timestamp> if present. legacyUpload.ts can remove verified originals and later backups. Preserve hidden newer server rows and unknown snapshot fields. Include bamendjou-audit-log, bamendjou:alert-tombstones, bamendjou:showEarnings and tradecard collapse preferences. Classify bamendjou:wfo:jobId and bamendjou:wfo:adopted as session state, bamendjou:mobile-credential-id and bamendjou:mobile-rp-id as device-specific. Avoid replaying these or auto-arming. Treat settings and logs as sensitive. Current version numbers do not prove support for every historical format.

## Synthetic rehearsal

On Linux amd64 with Python 3.11.18, cryptography 51.0.1 and local Docker, run in this directory. If needed, separately pre-stage the pinned public image on the rehearsal machine with
`docker pull postgres@sha256:2e7e6344f4d7374d441fadcf75f78025c797f3cc96938d7af60b733f10b43fe4`.
The harness requires the local image ID recorded in rehearse.py and prohibits pulls.

```sh
python -V
python -B -m unittest -v
python -B rehearse.py
```

[Samples](samples.json) record five independent trials per engine on a shared runner (4 CPU quota, 32 GiB memory limit, concurrent Jest). Each trial creates a private temporary directory and, for PostgreSQL, a new auto-removed network-disabled container with no published ports or host binds. Trust authentication is confined to this disposable cluster. Source and target are different databases within it. SQLite uses separate files. The script starts no application, uses no provider requests and takes no deployment inputs. Only synthetic data may enter this rehearsal. Temporary files include a plaintext SQLite snapshot. Encryption protects the archive only. Each archive uses zlib then AES-256-GCM with fresh in-memory key and random 96-bit nonce. No key is saved.

Fixture v1 models a linked disabled profile (42, integer zero, exact text 8.6500, opaque field), schedule and two series of integer closes over 252 synthetic session ordinals. A covers all 252, B lacks session 80, so 503 of 504 rows exist. This small database exercises relationships and gaps, with no claim to market calendar, realistic compression, production scale or actual app schema. SQLite online backup and PostgreSQL custom dump restore to newly created targets. Checks compare engine version, counts, ordered row hashes (SHA-256 of Python default JSON list of pipe-joined strings, safe only for these fixed fields), history bounds and joined read-back against the source before reporting. SQLite also checks integrity and foreign keys. Tests compare cross-engine content and reject wrong keys, truncation, changed ciphertext and same-count hash drift.

Observed p50 / nearest-rank p95 (maximum of five), milliseconds

| Engine | Backup | Restore | Check | Python CPU across all three |
|---|---:|---:|---:|---:|
| SQLite 3.53.1 | 1.968 / 3.243 | 0.129 / 0.476 | 0.658 / 0.690 | 1.874 / 2.528 |
| PostgreSQL 15.20 | 306.244 / 404.342 | 434.727 / 644.209 | 1290.924 / 1448.383 | 6.254 / 7.486 |

Timing excludes container startup, seeding, source inspection and cleanup. Backup includes archive write without a durability barrier. Restore includes decryption and target creation. Docker command overhead is included. Python process lifetime peak RSS reached 29,668 KiB. CPU and memory exclude Docker and children. Host /tmp had at least 55,379,431,424 bytes free at post-check sampling. Destination quotas and peak scratch remain unknown.

SQLite 36,864 bytes became 7,780 encrypted bytes. PostgreSQL custom dump 5,325 became 2,341–2,344. At an illustrative USD 0.03 per decimal GB-month, 42 full copies at observed maxima cost 326,760 × 0.03 / 10⁹ ≈ USD 0.0000098 and 98,448 × 0.03 / 10⁹ ≈ USD 0.0000030 respectively per month. Excludes billing minimums, additional checkpoints, operations, compute, transfer, key management and labor. Replace with actual full-set sizes and approved rates before budgeting.

## Proposal for Kenneth’s approval

1. Record the deployment inventory, data owners, named backup operator, separate key custodian, restore approver and approved offline drill host in a restricted register. Designate an owner-controlled encrypted repository on physically separate media with immutable versions, write-only capture access and audited, time-limited recovery access. Keep recovery keys separately escrowed and test retrieval. No external copy without explicit approval.
2. Propose daily checkpoints plus a checkpoint immediately before changes, retaining 30 daily and 12 monthly versions plus pre-change sets through rollback acceptance. Target at most 24 hours of data loss and four hours to verified read-only service. Alert the operator on missed capture or authentication failure. Rehearse quarterly and before schema changes. These targets await capacity, downtime, cost and owner review.
3. Quiesce writers including browsers and scheduler jobs. Record UTC checkpoint, actual database and app versions, migration heads, schema, constraints, sequences, file paths and origin inventory. Use consistent native snapshots, preserving committed WAL changes. Encrypt and authenticate each complete set including an inventory manifest with per-table typed ordered hashes, counts, file and raw key digests, versions and exclusions. Verify the stored copy and key recovery before trusting it. Protect scratch space, never publish secrets or user data.
4. Only after authorization, provision empty isolated databases, directories and browser profiles. Reject source or populated targets, missing items, bad authentication or insufficient free space. Block egress, broker actions, schedulers, messages, startup maintenance and enrollment reuse. Restore, compare manifest, validate constraints and sequences, read back links, financial values, report heads and history with isolated readers. Check prior store formats, malformed payloads, legacy upload, quota and disk pressure. On another clone exercise migrations twice, append rows and confirm fallback preserves subsequent records without downgrade. Record elapsed recovery and checkpoint age. Quarantine failures, retain originals, require independent review and separate activation approval.
5. Before tuning, repeat on approved representative sizes with fixed hardware, universe, cache state and concurrency. Measure per-symbol session gaps, adjustment freshness, pruning, provider delays and request counts, application and recovery p50/p95, CPU, peak memory, scratch and destination free space. Propose no integrity drift, at least twice measured peak scratch free and at most 10% p95 latency regression versus an agreed reference. Obtain explicit owner agreement on these and resource, service and budget limits first. Synthetic results leave these gates open.
