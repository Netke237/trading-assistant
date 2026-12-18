# HISTORY-NIGHTLY-LIVE-FIXES: measurements after the build (2026-12-09)

Read-only: a snapshot of the local Postgres taken with `SELECT`s and a replay of the built classifier on it. No write, no provider request.

## (a) Replay of the built classifier on a fresh snapshot
Snapshot of 2026-12-09 07:26 UTC, code at 8687495f: 541 stored symbols, 513 of them on the index list.

| Outcome (action, reason) | Symbols |
|---|---:|
| SUFFIX_ONLY, trusted | 203 |
| RESEAM, stored_history (rejoin from stored rows, no request) | 192 |
| SINGLE_PROVIDER_FULL, yfinance_basis | 53 |
| FULL, T6_lag_window | 31 |
| FULL, T1 (no usable seam record) | 18 |
| SINGLE_PROVIDER_CURRENT | 13 |
| FULL, no_state | 10 |
| SINGLE_PROVIDER_FULL, no_anchor | 10 |
| FULL, non_uniform_ratio | 6 |
| FULL, unexplained_adjustment | 3 |
| FULL, empty_alpaca | 1 |
| FULL, raw_close_changed | 1 |

Switch night, Tiingo: 133 symbols would need a request (70 Alpaca-group prefixes, 10 single-source, 53 yfinance-only that need none). Before the build every one of the 244 symbols with a seam would have needed one. 192 symbols move to the new feed with no request at all.

## (b) IEX vs SIP: signals and setups
Measured before the build and unchanged by it (the feed is the only difference): see `before-build.md`, section "Strategy signals, IEX vs SIP".

## Tests
- Frontend `npm run typecheck`: clean.
- Backend full suite, Python 3.11 on Windows, at 8687495f (three parallel parts): 12238 passed, 16 skipped, 20 failed, 1 error.
  - 11 failures and the error also happen in a full run of the base commit 0974ca14.
  - 8 more also fail on the base commit when run on their own (`test_data_sources` Tradier probe x2, `test_heston_perf` x1, `test_tradier_governor_market` x2, `test_tradier_governor_sites` x3).
  - 1 timing test (`test_governor_sync_admission::test_fifo_across_sync_and_async_with_bounded_wait`) passed when rerun.
