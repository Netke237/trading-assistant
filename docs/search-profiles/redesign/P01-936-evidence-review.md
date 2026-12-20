# P01 · Isolated evidence and action design review for #936

## Boundary

The [Q78 owner decision](https://github.com/Netke237/trading-assistant/issues/936#issuecomment-7886382059) and the December 20 session authorize isolated synthetic implementation, testing and separate action design. They supersede the earlier encrypted-restore prerequisite only for that work. No production recovery has been demonstrated. No deployment, database migration, production writer, authorization change, real quote, order or delivery is part of the reader.

Integration base 229181e3 includes #992 and #993. Merge 341055ec brings main edf4a9f7 into the work branch, including #985 and the desktop stale-run warning. Only the active phase conflicted. Compare 341055ec..8589c82f for the new work. The upstream changes are already on main.

## Evidence reader

The reader validates original serialized job or scheduled result bytes and linked report envelope bytes before model coercion. The caller must independently establish Options context, run ID and generation. An ambiguous duplicate-key document is refused in full, even if a duplicate appears only in diagnostics. A direct result uses the explicit mode. The comparison retains original candidate indices, exact decimal strikes and matching leg evidence. A conflict makes the affected selection or spread unavailable. It never grants eligibility.

- Initial reader review by evidenceaudit found zero gate issues and identified missing path-only flags. Six new regressions reproduced that gap. The private decoded view now applies those markers before validation.
- Standards review at 0c7d1e68 found no violations. Keep the path field list synchronized with identity fields. Spec review identified the broad duplicate-key refusal and dropped matching legs. The refusal is deliberate for this isolated stage. Both primary and alternative leg tests failed before the correction.
- Fresh finalaudit reviewed 341055ec..8589c82f including interactions with the validator. Round 1 was clean with zero gate findings for this isolated implementation. The full phase has no clean implementation verdict.
- Python 3.11.9, temporary SQLite, ASGI, fake notices and blocked network during synthetic jobs. From backend run python -m pytest -q tests/test_option_identity.py tests/test_scan_job_runner.py. All 131 passed at 8589c82f. The tests compare original job and report bytes in a fresh session after reading, and compare the selected contract to the phone card.
- Four independent in-memory substitutions reproduced regressions. Default float parsing failed one case, ignoring path flags failed six, trusting the left copy failed two, accepting duplicate keys failed two. Frontend npm run typecheck and git diff --check passed.
- The initial Windows run showed seven teardown errors. Releasing the socket patch at the end of the job fixture lets the next Windows event loop initialize. All synthetic job assertions remain fenced.

## Action design

[Separate authenticated workflows](P01-936-action-design.md) is a proposal only. Independent reviewer actionplan found one round 1 issue. An empty manual fire request can act on a strategy replaced since review. The amendment binds the complete reviewed payload and monotonic arm revision before any effect. Fresh reviewer firecheck examined the amendment and interactions at 0c7d1e68. Round 2 was clean with zero gate findings. This does not revise the original capped P01 audit.

## Remaining work

Keep #936 open. The eight #935 expected failures still reproduce in the existing writer. The isolated reader has no application callers. Before wiring it in, resolve duplicate-key scope, compare sibling summaries, enforce source separation and review the shared writer guard, provenance and enrollment decisions. Preserve original stored bytes and test the actual report, desktop, scheduled and phone consumers. #937 remains dependent on #936. Production database changes still require verified backups and successful restoration.
