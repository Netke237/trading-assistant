# Approval and evidence ledger

All rows start **pending**. A preview is design evidence only. Plan approval permits no deployment. Attach evidence by exact revision, fixture, environment and reviewer. Record a disposition for every decision and inventory item. Before a phase, document which gates apply and obtain a reviewed reason for any exception. All applicable gates must pass for release. No unresolved removal without explicit owner approval.

## Visual programme

Capture the actual baseline on the phase base with authorized sanitized fixtures. For each row supply a repository-hosted interactive preview, screenshots, accessible labels, desktop and applicable mobile widths, keyboard paths, loading, empty, stale and error states. Pair existing control → preserved or relocated control → demonstration → automated check → owner decision. Get owner approval for that precise preview before substantial interface work, then compare the running result to it.

| Batch | Surfaces | Required demonstration |
|---|---|---|
| A · P02–03 | Step 3 configuration | Classic migration, method choice, overrides, reset and conflicting timeframe evidence |
| B · P05 | Log, report, history and chart | Find an excluded symbol, inspect terminal evidence, graph at scan time, compare history, restore context |
| C · P06 | Overview, Technical Qualification, Trade Economics and engine comparison | Same symbol across tabs, independent caps, sort, filter, export, disagreement and missing evidence |
| D · P07 | Analysis, exposure and manual association | Direct launch, historical deep link, current vs experiment, share research and no automatic trade attribution |
| E · P08–09 | Monitoring, notification centre and preferences | Setup timeline, manual extension, new entry, event link, privacy and failed channel |
| F · P10 | Mobile results, schedule configuration | Selectable counts, card expansion, profile version, permission boundary and same-run parity |
| G · P11–12 | Tuning, research reports, execution status and configuration versions | Layer exclusions, partial evidence, checkpoint recovery, selective apply and rollback |
| H · P13–14 | System health and activation controls | Offline, degraded and recovered service, per-horizon activation and rollback |

[Existing prototypes](../scan-preview/README.md) partially cover B and C. They do not complete owner visual signoff. Preserve [the specific Scan Log and Step 4 gate](../scan-preview/PRESERVATION.md).

## Twenty release gates

| Gate | Evidence to attach |
|---|---|
| 01 · Coverage | All 87 rows mapped to source, behavior, test results and owner decisions |
| 02 · Preservation | Independently reconciled I01–I17, all discovered features, no unapproved loss |
| 03 · Numbers | Independent hand calculations and backend/browser parity on thresholds, signs, timestamps, units, invalids and rounding |
| 04 · History | Snapshot digests before/after profile edits, late jobs, restart, migration and restoration |
| 05 · Engine | Six horizons, Custom, both directions, conflicting/unfinished bars, independent groups, structural and eligibility fixtures |
| 06 · Log | All terminal paths, searchable diagnostics, missing evidence and chart access for every symbol |
| 07 · Ranking | Full vs capped membership, stable ties, overflow, status order, three synchronized tabs and comparison |
| 08 · Analysis | Existing studies intact, immutable Original, isolated What-If, deliberate instrument switch |
| 09 · Monitoring | Calendar simulation, manual/auto controls, expiration, failure, second entries and no duplicate registrations |
| 10 · Delivery | Fake-channel receipts, consolidation, suppressed/retried events, quiet hours, privacy and authenticated links |
| 11 · Risk | Same-fixture protective exits, checklist, permissions, order quantities and payload equivalence, zero shadow side effects |
| 12 · Mobile | Same-input desktop, scheduled and phone run parity, old-client and real-device evidence, authorization negatives |
| 13 · Persistence | Prior-version fixtures, old keys, restore rehearsal, rollback with subsequent records intact |
| 14 · Optimization | Settings and horizon parity plus independently checked cost, fold, timing, reproducibility and adoption paths |
| 15 · Historical validity | Locked research protocol, independent out-of-sample evidence, regime coverage, bias and limits per horizon |
| 16 · Reliability | Outage injection, restart, resource contention, storage pressure and missed-cycle detection |
| 17 · Visual | Approved previews vs live builds including phone, keyboard and accessibility checks |
| 18 · Performance | Same hardware and universe, repeatable latency, memory, CPU, disk, provider requests and service delays against agreed baseline |
| 19 · Independent review | Exact plan, integrated code diff, one code review and clean separate adversarial audit with findings and fixes documented |
| 20 · Owner | Explicit acceptance per release and per horizon, version, date, migration and fallback evidence |

## U · Permanent UPS regression

Given the five Classic inputs and weights below, expected 71.6 displayed as 72. P01 test: to be written in backend/tests/test_scan_report_lifecycle.py as test_ups_classic_saved_score_round_trip.

Use the original authorized 14 December 2026 SemiAnnual bullish report when available. Keep raw user data private. For this historical Classic Options report, SemiAnnual mapped to the Position scoring horizon. In trend, pullback, trigger, event and volatility order, the calculation is 100 × 0.30 + 63 × 0.20 + 10 × 0.20 + 90 × 0.20 + 90 × 0.10 = 71.6 displayed as 72. Contract 59, R/R 1.61 and CAUTION are separate recorded observations. Check the 110 call, 185 DTE and 8.65 premium where actually recorded. Never reconstruct a lost expiry or identifier from those values. Use an independently labelled synthetic contract with known expiry for the round-trip test. Without frozen inputs distinguish arithmetic verification from reproducible historical replay.

Run bullish and mirrored bearish fixtures with strong ADX and contrary direction. Verify weekly/monthly priority, daily deterioration, missing proof, no unconfirmed Enhanced PASS, structural failure override, exact saved identity and explanatory trace. Compare both engines on the same inputs. Do not prescribe an Enhanced grade for UPS.

**P01 evidence (#937, 2026-12-24, revision 5b2362bb).** Slice 937-parity (tickets #1092, #1093), tested on `board/trend-validation-p01-937-966fb677` (base `integration/trend-validation-875` at 49e4773e). `test_ups_classic_saved_score_round_trip` (backend/tests/test_scan_report_lifecycle.py) and the parity tests in [P01-937-parity-differences.md](P01-937-parity-differences.md) on fixture `backend/tests/fixtures/ups_display_parity.json` (blob 80fdb6d11ee8d84e97c15b9094be5369216cc47e; synthetic, Python 3.11.18). Results: backend parity tests 14 passed; Jest `upsDisplayParity` and `mobileReadOnly` 49 passed. Covered: Position weights 0.30/0.20/0.20/0.20/0.10 on 100/63/10/90/90 = 71.6 → 72 through `score_stock`, the saved round trip of score, components and exact identity (score and identity unchanged), and the same values on the desktop and phone screens (all three phone origins); the screen differences are listed in that file. Not covered: replay of the original report (synthetic fixture, no historical replay; the recorded 110 call, 185 DTE and 8.65 premium figures are not reproduced), and the Enhanced engine, engine comparison and bearish parts of gate U (pending, P02-P03). Reviewer: plan audit round 1 clean; independent code audit round 1 (fresh Opus auditor) on `origin/integration/trend-validation-875...5b2362bb`, 0 gate findings, sabotage check 7 breaks, all red. Gate status: evidence attached only; the gate stays pending until the owner (Kenneth) accepts (gate 20).

## Execution and authority

Use Python 3.11 for backend tests. Run affected pytest, frontend typecheck, Jest, browser workflows, migration and integrated suites with safe fixtures. Use a fresh independent reviewer per round applying the repository BMAD adversarial procedure. Round one covers the full target. Later rounds cover only prior fixes and interactions. Three rounds maximum per stage. Record exact content, reviewer, findings, fixes and outstanding items. If unavailable or still open at cap, stop and mark the stage unclean. Preserve the separate functional acceptance review even with zero numeric findings. Before adoption require preservation, numerical correctness, historical validation, agreed parallel observation and explicit owner approval. Do not merge or activate through this plan.
