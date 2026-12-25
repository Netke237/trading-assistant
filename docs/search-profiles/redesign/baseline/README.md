# Classic before states · P00.1 · #932

Application revision `b259173c1cd6a2a5d9a4f6548822ca57d5817cb0`. The phase record at `eff6a366` only changed documentation and state. [Source reconciliation](sources/README.md) compares both prior audit revisions and the design index with this application. It also explains the #844 phone identity change.

## Evidence map

The [before directory](before/) contains 80 viewport PNGs. Each index names the file without its extension and records route, fixture, observation, inventory IDs, control count and SHA-256 digests.

| Index | Control ledger | Exercise |
|---|---|---|
| [Classic](classic-screens.json) | [1,410 rows](classic-controls.jsonl) | Options ranking and workbook download, nested contracts, reload, trade card, Stocks strategy, backtest and position navigation, disclosures, chart, tuning and reports |
| [Setup](setup-screens.json) | [797 rows](setup-controls.jsonl) | Pre-Breakout, Pullback to EMA and Fib Pullback each run on AAPL and MSFT. Open raw data, check the selected symbol and fixture ID, close and reopen, switch rows. Blank Custom input raises an error |
| [Other routes](other-screens.json) | [625 rows](other-controls.jsonl) | Backtest inspector, keyboard, Steps 1–3, analysis, portfolio, journal, strategy watch, alerts, Settings, phone lock and stale result |
| [Supplemental states](populated-screens.json) | [380 rows](populated-controls.jsonl) | Portfolio position, journal trade, strategy watch, alert delivery settings, populated data usage, tuning cell, scan scheduling, report empty state and selected setup qualification |
| [Follow-up states](followup-screens.json) | [439 rows](followup-controls.jsonl) | Saved report and keyboard focus with corrected wire status, Trade Card JSON download, saved profile load and override reset, standalone chart launch |
| [Phone cards](phone-screens.json) | [14 rows](phone-controls.jsonl) | Separate phone fixture with a [returned label and expiry](before/mobile-card.png) and [stripped values](before/mobile-missing.png) |

The phone card preserves the synthetic wire DTE of 45. December 2, 2026 to January 15, 2027 spans 44 calendar days. This fixture checks display and missingness only. Do not use it to validate calendar math.

Join each JSONL array to the index by screen name. Fields in order are screen, one-based DOM ordinal, rail (inside an aside) or page, role/type/tag, best available label, href, disabled, expanded/pressed/checked/open/value, focused. A row is a control occurrence including focus targets and canvas, with repeated controls across states. The label is a locator hint and can be truncated or unlabelled. Offscreen controls can appear in the ledger. The screenshot records the viewport only. Each row inherits this revision, the named suite and screen fixture, and the suite's script and [integrity check](check.cjs). Disposition for all rows is preserve pending review. Replacement, after evidence, reviewer and owner decision are pending in the [phase gates](../acceptance.md).

| Inventory | Observed boundary and remaining checks |
|---|---|
| I01, I17 | [Direction](before/3-direction.png), universe, regime, [loaded scan settings](before/scan-settings-ready.png), [successful empty report read](before/direction-ready.png) and seeded scan reload. [Saved profile load](before/search-profile-loaded.png), [applied override](before/search-profile-override.png) and [reset](before/search-profile-reset.png) use a synthetic server row. |
| I02, I03, I09 | [Ranking](before/ranking.png), no-scan state, contract score disclosure and actual XLSX sheet cells B2 = AAPL and E2 = 82. Scoring and filtering are fixture inputs. Preserve method-specific weights, caps and ties in later parity tests. |
| I04, I10 | [Strategy](before/stocks.png), Backtest, position Next to MSFT, keyboard disclosures, volatility, chain and [Trade Card JSON download](before/trade-card-json.png). Export verification checks the filename, symbol and contract. Broker and sizing behavior require separate evidence. |
| I05 | [Pullback](before/integrated-pullback-MSFT-raw-open.png) and peer modes, selected evidence and [validation error](before/error.png). [Selected setup qualification](before/setup-context-ready.png) shows a measured zero from supplementary stock analysis. The current risk reader requires a synthetic server response before EMA can run. |
| I06, I07 | [Backtest report](before/inspector-complete.png) opens with Enter. DAY shows insufficient history. Escape restores focus. Setup saved inputs and empty legacy category are separate. Interrupted recovery and full lifecycle parity remain open. |
| I08, I14 | [Stale job](before/mobile-stale.png), independent card fixtures, lock on 401, schedules and delivery settings. No real session, enrollment, delivery or order action. P01 must bind producer, persisted job and independent report to the same candidate. |
| I11 | Analysis landing, [chart indicators](before/chart-indicator-panel.png), structure, alert builder and [standalone chart launch](before/chart-standalone.png). |
| I12, I13 | [Portfolio position](before/portfolio-populated.png), [journal trade](before/journal-populated.png), [strategy watch](before/strategy-watch-populated.png) and [loaded alert delivery settings](before/alerts-populated.png) use local synthetic responses. The earlier capture includes unavailable states. No manual registration or scheduler execution in the browser. |
| I15, I16 | [Two tuning folds](before/tuning-expanded-two-folds.png), [unvalidated tuning cell](before/tuning-ready.png) and [usage after completed ingestion](before/data-ready.png). No adoption, history refresh or capacity measurement here. |

## Before-state coverage and phase checkpoints

P00.1 records Classic before states across I01–I17 at the pinned base. Before changing an affected surface, recover any missing before evidence on that phase’s base. Use the same fixture in after evidence and record the preserved or relocated control, automated check, reviewer and disposition. The release gates additionally require behavioral regressions for numerical parity, persistence, authorization and recovery. Synthetic browser responses cover the cited UI states, including error and empty states. Most API responses are intercepted and the suite uses one desktop and one phone width. [Preservation inventory](../inventory.md) · [Phase acceptance](../acceptance.md)

| Before evidence still needed | Evidence boundary | Checkpoint before editing |
|---|---|---|
| I01, I17 · Profile file import/export and storage migration or downgrade failure states | Step 3 has server-backed selection, save, update, rename and delete. The pinned Classic code has no profile file import/export control. Legacy browser-to-server upload is a separate path. The baseline uses a current server row and covers neither legacy payload failure nor persisted update. | P02 Step 3 and P04/P12 persistence or configuration. Record the legacy upload UI and retention of invalid payloads using isolated fixtures. Resolve the file import/export inventory entry during preservation review. |
| I11 · Draw, reload and verify the drawing for the same symbol and interval | The chart launch fixture intercepts candle reads. Drawing data and its backend read-back need a dedicated round-trip fixture. | P05/P07 chart changes. Capture drawing controls, a saved drawing and the restored chart before changing them. |
| I12 · Manual position registration and portfolio read-back | The portfolio fixture renders a returned position. The baseline does not exercise the guarded Add to Portfolio flow in the position card or its write and read-back. | P07 portfolio and manual association. Capture the review and resulting position with risk fixtures and an isolated local persistence path before changing registration. |

The historical [inspector](before/inspector.png) and [keyboard](before/keyboard.png) images use the fixture value `completed`. The API’s wire value is `complete`. Use the corrected [inspector](before/inspector-complete.png) and [focus restoration](before/keyboard-complete.png) for the saved report baseline.

## Replay and tests

Use a disposable full checkout with the same application files, installed frontend lockfile, no credentials and no running backend. Linux, Node 24.22.3, Playwright 1.62.1, Chromium 156.0.8078.79 at /usr/bin/chromium, unzip, Next 15.5.23. Desktop 1440×1000 and phone 390×844, en-US, Europe/Berlin. Use an offline Next font response map for Sora 700, DM Sans 400/500/600 and JetBrains Mono 400/500 (local Fontsource 5.3.1 files). Set the process-local dummy mobile URL when replaying `other` (it includes phone lock and stale result) or `phone` (trade cards). Never put it in an env file.

```sh
# Start in frontend, setting FONT_MAP to the absolute local response JSON path.
MOBILE_API_BASE_URL=http://api.mobile.invalid/api NEXT_PUBLIC_API_URL=http://127.0.0.1:8000 \
NEXT_FONT_GOOGLE_MOCKED_RESPONSES="$FONT_MAP" NEXT_TELEMETRY_DISABLED=1 \
./node_modules/.bin/next dev -H 127.0.0.1 -p 3192
# In another terminal, from the repository root
cd docs/search-profiles/redesign/baseline
node capture.cjs classic setup other phone populated followup
node check.cjs
node omission.cjs
python sources/check.py
```

Capture replaces only this checkout's suite files. Run the three checks without capture to verify committed evidence. Screens may vary with system time, fonts, development indicators and network timing. The checker verifies self-consistency and required observations. It does not establish pixel parity.

[Capture](capture.cjs) uses fresh storage, blocks service workers, closes WebSockets and denies unmatched browser requests except loopback frontend GETs outside /api/. It uses [API fixtures](../../../../frontend/e2e/fixtures/api-mocks.ts), [prior audit actions](../../../superpowers/audits/app-audit/APP-AUDIT-INVENTORY/runtime/), [additional actions](more.cjs), [phone fixtures](phone.cjs) [supplemental fixtures](populated.cjs) and [follow-up actions](followup.cjs). Unmatched API reads can show unavailable states. The prior tooltip and desktop-width probes are outside this run. The dedicated setup replay supersedes the older setup probe. No claim of exhaustive conditional coverage, authorization or after-state parity.

The initial checker failed on missing ranking evidence. Removing the ranking PNG, the export control or the complete populated journal record in a temporary copy fails verification. All 80 screenshots and 3,665 control occurrences passed integrity checks, including the supplemental and follow-up replays. Frontend typecheck passed. The original baseline run of Jest with `--ci --maxWorkers=4` passed 469 suites and 8,269 tests, including mobile read-only and report tests.

The coordinator's supplemental isolated Python 3.11 run rejected socket.connect via an audit hook. The following backend test modules passed 991 tests with 14 warnings in 279.09 seconds. These exercise service boundaries separately from browser mocks.

```text
tests/test_contract_validator.py
tests/test_historical_store_guard.py
tests/test_history_health.py
tests/test_horizon_tuning_walk_forward.py
tests/test_mobile_auth_guard.py
tests/test_notify_delivery_health.py
tests/test_phone_trade_card.py
tests/test_portfolio_alert_monitor.py
tests/test_portfolio_performance.py
tests/test_portfolio_risk_contract_cap.py
tests/test_reward_risk.py
tests/test_scan_job_runner.py
tests/test_scan_report_lifecycle.py
tests/test_scan_report_routes.py
tests/test_scan_reports.py
tests/test_setup_backtest.py
tests/test_setup_scan_terminal_outcomes.py
tests/test_stock_scan_funnel.py
tests/test_stock_scan_router.py
tests/test_stock_scorer_events.py
tests/test_stock_scorer_stock_mode.py
tests/test_strategy_watch_scheduler.py
tests/test_trade_plan.py
```
