# P01 · Historical Options report display

## Scope

PR #1012 merged into integration/trend-validation-875 at 5c919f5a with the same tree as 3169ac98. The next #936 slice covers the read-only Options report HTTP endpoints and the existing inspector. Tests use synthetic SQLite, ASGI and Jest. No production data was read or restored.

The display reader checks envelope v1 against the stored run ID, category, generation and status. It validates nested v3 identity before rendering, preserves positions and marks refused choices with a bounded reason. A conflicting spread has its own refusal, independent of the primary. A malformed envelope or duplicate key gives a bounded storage error. This deliberately refuses the entire ambiguous envelope. It can also make a latest/previous pair unavailable. Internal reads and stored bytes are separate from the display view. The display is never used for trading.

## Evidence

- Thirteen tests failed at 5c919f5a. The API exposed a synthetic path trap in frozen inputs and diagnostics, accepted a rounded strike, and returned unsupported envelopes.
- Standards and spec review at f24b9cea identified missing spread-level refusal and unapproved override keys. Three additional red tests reproduced the issues. Commit b7d15319 preserves allowed neighboring settings and the independent primary. The display source list must stay synchronized with the producer as configuration sources evolve.
- At b7d15319, 273 Python 3.11 tests passed across the historical view, report store, routes, lifecycle, identity, job and terminal-outcome suites. Four Jest suites passed 52 tests. Frontend typechecking, whitespace checks and state verification passed.
- A shared synthetic fixture pins an HTTP response and the rendered frozen inputs, raw diagnostics/result and candidate record. UPS 110.125 survives while an independent contradictory spread remains unavailable. The empty first alternative stays unavailable and the next choice retains July 16, 2027. Fresh reads confirm the original stored envelope bytes do not change.
- Four separate in-memory mutations each failed a corresponding regression. They bypassed the presentation reader, allowed lossy decimal conversion, compacted a missing slot or skipped the envelope version check.

## Independent audit

Fresh reviewer histgate checked 5c919f5a..b7d15319. Round 1 was clean with zero gate findings in this slice. One nonblocking display inconsistency remains. A leg with a quantity beyond the JavaScript safe integer range is hidden while its spread type can remain visible. No rounded quantity is displayed.

## Remaining work

Keep #936 open. This slice does not reconcile job and scheduled siblings during historical reads, change the producer or startup restore, authorize an action, or establish browser and phone parity. The original capped P01 record remains intact. No production deployment or database operation is authorized.
