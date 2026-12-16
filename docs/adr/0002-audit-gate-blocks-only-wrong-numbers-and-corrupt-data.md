# 0002 — Audits block only on wrong numbers or corrupt saved data, one clean round exits, three rounds per stage is the cap

- Status: accepted
- Date: 2026-09-07, amended 2026-09-25
- Decided by: Kenneth (`AUDIT-EXIT-CRITERION-2026-09-05`, `AUDIT-RULE-V2-2026-09-07`, `AUDIT-CAP-PER-STAGE-2026-09-25`)

## Context

Ten audit rounds on one branch found a flat 11 to 17 problems each time while the real severity fell to nothing a user could hit. The old exit ("the reviewer has nothing left to say") could not be reached on big batches, and Phase A sat unmerged for 25 hours.

## Decision

1. A finding blocks only if it can put a wrong number in front of a user or on a broker order, or corrupt saved data. Everything else is logged, not fixed in the branch.
2. Each round after the first reviews only what changed since the previous round. One round with zero gate findings is the exit.
3. The cap is three rounds **per stage** (plan stage and code stage count separately). At the cap with no clean round: stop, keep `audit_clean: false`, tell Kenneth. No fourth round, no counter reset.

The binding text is `audit_rule` in `docs/superpowers/PROJECT_STATE.json`; where it differs from this note, it wins (`CODING_STANDARDS.md` says the same). Full reasoning and the measurements are in the archived decisions of the same ids (`docs/superpowers/archive/`).
