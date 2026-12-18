# MOBILE-SCAN-RESULTS-812 (draft 2: round-1 audit F1-F5 folded in) — all last scans and a read-only trade card on the phone

Issue #812 (tracking issue). Branch `claude/mobile-scan-results-812-98f00d`. Builds on MOBILE-P2-SCAN-JOBS and
MOBILE-SCHEDULED-RESULTS (both merged).

## 1. Goal (Kenneth, widened scope)

On the phone (`/m`, Scan tab) Kenneth sees ALL the last executed scans — background (scheduled runs and phone-started
jobs, already listed) and interactive (the last manual run at the PC, options AND stocks) — and from any listed
candidate opens a read-only trade card. Read-only: no new phone write, no order control. The order step is not built
and the mobile guard denies `/broker` and `/auto-trade`.

## 2. What the code does today (verified)

* Manual PC runs live in two server globals: options `routers/scan.py` `_last_result` (`ScanResult`, served by
  `GET /api/scan/last`) and stocks `routers/stock_scan.py` `_last_stock_result` (`StockScanResult`,
  `GET /api/stock-scan/last`). Both are restored from the DB at startup (options with the `schema_version` check).
  Pre-Breakout has no "last result" endpoint at all: it is **not** part of this work (stated gap).
* The phone part `lastScan` (`lib/mobile/mobileParts.ts`, `/api/scan/last`) keeps time + symbol/price/stockScore/status
  per options candidate, is one of the six offline snapshot parts, and is used only by `WatchScreen`.
* Scan tab (`ScanScreen`) lists saved scans with their last phone job and latest scheduled run; results at
  `#/scan/<jobId>` and `#/scan/scheduled/<runId>` show compact candidate cards (`compact_candidate` +, for scheduled
  runs, `_sanitise_card`). Nothing links to a trade card. These screens need a connection and keep nothing offline.
* The stored result of every source (manual, phone job `result_json`, scheduled run `result_json`) holds the FULL
  candidate: options `TradeCardData` (contract, entry, exit, targets, R/R, event, legs, sentiment…) and stocks
  `PositionCardOut` (strategy entry/stop/targets, backtest, size, gate flags, cell verdict…). So a trade card can be
  shown without inventing anything.
* **Must never reach the phone:** `cell_grant` (the token an OPEN stock order must present), `backtest_artifact_id`,
  `regimeGate`. A whitelist projection is therefore required; the raw candidate must not be forwarded.

## 3. Design

### 3.1 Backend (no write, no schema change, no migration)

All new routes are `GET` under the existing `/api/scan-jobs` router (already allowed through the mobile guard; the four
writes are unchanged). Routes are declared before `/{job_id}`.

* `services/phone_trade_card.py` (pure, no DB): `options_card_view(card)` and `stock_card_view(card)` — whitelist
  projection with every value type-checked (reuse the `_number/_label/_TICKER` rules of `scheduled_run_view`; a bad
  value becomes `null`, never a guess, never `0`). Includes: header (symbol, company, price, direction, final status,
  score, confidence, scan-time price note), options: contract (strike/expiry/right/dte/mid/delta/theta/IV rank/IV),
  entry (limit, max fill, order type), exit (stock stop, premium stop, time stop days, target ladder), R/R, event,
  veto/unknown-earnings/ETF/no-live-quote flags, `unvalidatedReason`, spread legs + max profit/loss/breakeven,
  alternatives COUNT, sentiment (regime state, conviction, interpretation), stock-score breakdown numbers;
  stocks: strategy (name, entry/stop/target/targets, R/R, ATR), backtest (trades, win rate, expectancy, drawdown,
  passes gate, summary), size (shares, dollar risk, dollar size), gate flags, cell verdict state + reason, event,
  veto, confidence. Excluded and tested absent: `cell_grant`, `backtest_artifact_id/status`, `regimeGate`, any
  `*grant*`, alternatives' bodies, fundamentals/explanation blobs (not shown; listed as follow-up).
  A card that does not validate returns `card: null` with reason `card_unavailable` ("Trade card not available") —
  never partial zeros.
* Manual runs (`GET /api/scan-jobs/manual`): one summary per mode (`options`, `stocks`) with `origin: "manual"`,
  `scan_id`, `finished_at` = result timestamp, `candidate_count`, `status_counts`, `regime`, `stale`
  (`is_stale`), or `null` when no scan has run. The options run is shown only at `schema_version >= current`
  (same comparison as `trusted_result`); otherwise `result_unavailable: true`. Stocks (audit F2, rule fixed here): `_last_stock_result` is a `StockScanResult` with no version stamp and no
  `fields_unavailable` key (only `persisted_result` adds it), and a restored row from an older release validates on
  defaults (`sizing_basis=None`, older share sizing). So the manual stocks run is shown ONLY if produced by the current
  server process: `stock_scan.py` records the `scan_id` of each result it completes in a process-local variable (one
  line where `run_stock_scan` assigns a completed result; no persistence, no schema change), and the manual
  route trusts the result only when `_last_stock_result.scan_id` equals it. After a backend restart the restored
  stocks run is `result_unavailable: true` ("Result unavailable - run the scan again on the PC"), never shown as
  current. Options manual: schema_version comparison as above (stamped at construction, so a fresh run is current).
  `GET /api/scan-jobs/manual/{mode}` = summary + sanitised compact candidates (`compact_candidate` + `_sanitise_card`).
* Cards: `GET /api/scan-jobs/manual/{mode}/{scan_id}/card/{symbol}`, `GET /api/scan-jobs/{job_id}/card/{symbol}`,
  `GET /api/scan-jobs/scheduled/{run_id}/card/{symbol}`. Path values pattern-checked like the existing ids (scan id =
  the server's id format; symbol = `_TICKER`). The manual card route carries the scan id so a card is never served from a
  newer run than the list the user was looking at: a replaced run answers 404 "Scan replaced by a newer run".
  A phone-job card is served only for a `succeeded` job AND only through `trusted_result(result_json, mode)` (audit
  F3: a retained result from before a `SCAN_RESULT_SCHEMA_VERSION` bump must not show an old R/R as current; applied
  to the new job-card route only - the existing job detail is left as it is, listed as a follow-up); a scheduled
  run likewise.
  Duplicate symbols in one result: the first match is served (a result is one card per symbol; asserted in tests).
* Errors are fixed codes/messages, never exception text.

* **Order-token guard (audit F1).** The projection alone is not enough: today `GET /api/stock-scan/last` returns
  `candidates[].cell_grant` verbatim and the guard only denies `/settings/credentials`, `/broker`, `/auto-trade`, so an
  edge session can already read it. T2 adds `/api/stock-scan` to `DENIED_PREFIXES` (any method, edge requests only,
  like the others; the phone does not use these paths), after grepping every router for responses carrying
  `StockScanResult`/`PositionCardOut`/`cell_grant` (known: `routers/stock_scan.py`; `broker.py` is already denied) and
  recording any other such path here. Guard tests: an edge session gets 403 on `/api/stock-scan/last` and sub-paths;
  the phone's own paths still pass. This changes the guard's deny list, so Kenneth is told in the report; it only
  narrows access.
* **Persisted text is blank (audit F5).** `persisted_result` -> `scan_report_lifecycle.project` replaces any string
  whose key is not a known domain with `''` and adds `<key>_unavailable: true`, so phone-job and scheduled cards carry
  `contract`, `company`, `contractDetails.expiry`, `unvalidatedReason`, reasons and interpretations as `''`; numbers
  survive. The projection treats `''` and any `*_unavailable` field as null (dash). Contract identity (label/expiry)
  is available only for the MANUAL source; job/scheduled cards show strike, right (domain-allowed), mid, delta, theta,
  dte and a note "Contract name not stored for background runs". Tests run over a REAL `persisted_result(...)`
  output, not a hand-made dict.

### 3.2 Frontend (`frontend/lib/mobile`, `frontend/components/mobile`)

* `lib/mobile/scanJobs.ts` (existing writer module, GET additions only): `fetchManualRuns`, `fetchManualRun(mode)`,
  `fetchCard(source…)` with strict shape checks; `RunOrigin` gains `'manual'`. The one `fetch` and the five write
  suffixes are unchanged; the static test additionally pins the new GET suffixes.
* `router.ts`: `#/scan/manual/<mode>` (manual list), and card routes `#/scan/manual/<mode>/<scanId>/<SYMBOL>`,
  `#/scan/<jobId>/<SYMBOL>`, `#/scan/scheduled/<runId>/<SYMBOL>`. Anything malformed is Home (existing rule).
* Scan tab: a new section above the saved scans, "Last manual runs (PC)", one row each for options and stocks:
  label "Manual run on the PC", finished time, candidate count, status counts, regime, the existing stale warning
  (`staleText`) and "Open results". Background runs keep their rows under their saved scan, labelled "Phone run" /
  "Scheduled run" with the time. Offline: the manual section falls back to the existing `lastScan` snapshot part
  (options only), shown with its stored time through the existing `AsOfBanner`/`ScanAgeBanner`, **no** card links
  (a card needs a connection). Audit F4: that part stores the card's PRE-gate `status`, whereas online counts use
  `finalStatus`, so the offline rows are labelled "pre-gate status" and show NO status counts; the two are never
  presented as the same figure. The snapshot parts are not changed (no migration of the IndexedDB record); offline
  stocks manual runs and offline cards are stated limits and follow-ups.
* `CandidateCard` gets an "Open trade card" link (all three sources). New `TradeCardScreen` renders the projection
  read-only: sections as in 3.1, every missing value a dash, a banner "Scan-time figures from <time> — not a live
  quote", and **no** send / place-order / broker control or text. Back link returns to the list it came from.
* New files avoid the names the static test forbids (`stockscan`, `broker`, `dialog`, `autotrade`…).

### 3.3 Tests

* Backend: projection (whitelist, `cell_grant`/artifact/`regimeGate` absent, type-check → null, bad card →
  unavailable), manual summary/detail (no scan → null, old schema → unavailable, stale flag), all three card routes
  (found, unknown symbol 404, replaced scan 404, failed/unsucceeded job 404, untrusted scheduled result 404, bad
  id 404), guard test: the new GET paths pass for an edge session; the same paths with POST/DELETE are refused; a
  `/broker` path is still denied.
* Frontend: fetch parsers (reject wrong shapes), router round-trips, Scan tab (manual section, kinds and times, stale
  warning, offline fallback), card screen (renders fields, dashes, no button/link to send or broker; text scan for
  "order|send|broker|place"), candidate link. Extend `mobileReadOnly.static.test.ts` (new GET suffixes pinned, no new
  request method, forbidden-name rule still passes) and `mobileReadOnly.network.test.tsx` (the new screens issue only
  GETs). Typecheck clean; whole mobile Jest set green; backend targeted pytest on Python 3.11.

## 4. Tickets (one tracking issue #812; sequential)

| # | Ticket | Depends |
|---|---|---|
| T1 | Backend `phone_trade_card.py` projection + tests | — |
| T2 | Backend manual-run summary/detail + three card routes + tests + guard tests | T1 |
| T3 | Frontend data layer (`scanJobs.ts` GETs, types, router) + parser/router tests + static/network test extension | T2 (contract) |
| T4 | Frontend Scan tab: manual section, labels, offline fallback, links | T3 |
| T5 | Frontend `TradeCardScreen` + candidate links + tests | T3 |
| T6 | Docs (`CLAUDE.md` Mobile section, `docs/mobile/SETUP.md`) | T4, T5 |

T4 and T5 touch different files and may run in parallel after T3 only if they share no file (`CandidateCard`/router are
T3/T5-owned; the list screen is T4-owned) — default is sequential.

## 5. Out of scope / stated gaps

Order placement (not built; guard denies `/broker`, `/auto-trade`); Pre-Breakout last results (no endpoint exists);
offline trade cards and offline stocks manual run; live quote refresh on the card; fundamentals/explanation blocks;
any change to the snapshot format.

## 6. Open questions for Kenneth (defaults chosen so work is not blocked)

1. Is the card content in 3.1 enough, or should the longer explanation texts (score explanation, fundamentals) also
   show? Default: not in this phase.
2. Stocks manual run offline: add it to the offline snapshot (needs a snapshot version bump) or keep online-only?
   Default: online-only.
