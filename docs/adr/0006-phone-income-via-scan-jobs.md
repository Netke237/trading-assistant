---
status: accepted
---

# Route phone Income scans through `scan_schedule` and `scan_jobs`

Phone access (`MobileAuthGuard` and `mobileReadOnly.static.test.ts`) allows exactly nine non-read routes through four frontend writer modules; `POST /api/income/scan` is synchronous and not on that allowlist. Rather than adding a tenth write route and a fifth writer module (which would widen the phone security guard and risk mobile timeouts once T5–T10 fetch option chains per stock), `#972` models Income presets as saved `scan_schedule` entries (`mode: 'income'`) and starts/cancels them through the existing `POST /api/scan-jobs` (`{ entry_id }`) and `POST /api/scan-jobs/{id}/cancel` endpoints, plus read-only `GET /api/scan-jobs/manual/income` for the PC's latest manual run.

## Considered Options

- **Add `POST /api/income/scan` to `MobileAuthGuard` + a 5th writer module** — rejected: expands the guard allowlist and exposes a synchronous request that may time out on mobile (`#971`).
- **Read-only last PC run only (`GET`)** — rejected: Kenneth wants to start and operate Income scans from `/m`, not only view runs started on the PC.

## Consequences

- `MobileAuthGuard` stays at nine writes and `mobileReadOnly.static.test.ts` stays at four writer modules.
- Scheduled Income runs and Web Push finish alerts come from the existing `scan_jobs` machinery for free.
- `scan_job.py`'s `mode` column is `String(16)` with no `CheckConstraint`, so adding `'income'` requires no database schema migration (`#972` stays a two-way door).
- `scan_job_runner` calls into Income (not vice versa), preserving `test_income_never_reaches_orders.py`; Income carries no `order_hint` and no order UI in Stage 1.
- Trade-off: users choose which Income presets exist on the PC schedule rather than passing ad-hoc parameters from `/m`.
- Stage 3/4 phone selling orders (cash-secured puts, linked 50% buy-back, rolling, covered calls) remain a separate `door:one-way` effort.
