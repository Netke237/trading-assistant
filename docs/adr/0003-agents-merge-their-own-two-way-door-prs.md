# 0003 — An agent takes a whole phase and merges its own PR only for two-way doors that meet every condition

- Status: accepted
- Date: 2026-10-11
- Decided by: Kenneth (`BOARD-WORKER-2026-10-10`, `AGENT-SELF-MERGE-2026-10-11`)

## Context

Kenneth wanted agents (Claude or Codex, several at once) to pick work from a board, build and audit it, and not stop at every audited PR waiting for him.

## Decision

1. An agent owns one whole **phase** (board item = phase = its tracking issue), never single tickets. `scripts/claim.py` keeps parallel agents apart. The board is one pinned GitHub issue.
2. A **two-way door** PR may be merged by the agent that built it when every condition in `docs/agents/board.md` step 7 holds (clean independent plan and code audit, unchanged head, all CI green on that exact head, and so on). Merge is `gh pr merge --merge --match-head-commit`, never auto, admin, squash or rebase, never a push to `main`.
3. A **one-way door** (money, broker orders, deleting data, database schema, messages to people, or the safety rules themselves) always waits for Kenneth.

This replaced the earlier "never merge" limit. The contract is `docs/agents/board.md`; this note records why.
