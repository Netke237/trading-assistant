# Ticket orchestration — trading-assistant contract

Multi-ticket builds here run on Pocock's skills (`/to-spec`, `/to-tickets`, `/implement-spec` with `/tdd`, `/pocock-code-review`, `/pr`) plus Kenneth's gate audit loop (`docs/agents/audit/`). This file holds the repo-specific values they read; where a skill and this file differ, **this file wins**. Codex and other agents read the same skills as plain files in `.agents/skills/`.

## Who does what

- **Coordinator** = the session that runs `/implement-spec` (the board worker, or the session Kenneth is talking to). Only it edits `docs/superpowers/PROJECT_STATE.json` and the record files (`docs/superpowers/phases/`, `shipped/`), the tracking issue, and runs audits.
- **Implementer** = one fresh subagent per ticket, spawned by `/implement-spec`, building test-first with `/tdd`. Where installed, the `ticket-implementer` agent type; else `general-purpose` with the implementer brief in `docs/agents/agent-briefs.md`.
- **Gate auditor** = one fresh subagent per audit round: the `gate-auditor` agent type where installed, else `general-purpose` with the auditor brief in `docs/agents/agent-briefs.md`, applying `docs/agents/audit/bmad-review-adversarial-general.md`.

## Order of a phase

1. `/to-spec` (plan), then a clean plan audit (cap 3 rounds) before any ticket is cut.
2. `/to-tickets`, automatic (rules: `issue-tracker.md` "From spec to tickets").
3. `/implement-spec` builds every ticket test-first with `/tdd`, on one integration branch.
4. One `/pocock-code-review` of the integrated diff; its findings are fixed once.
5. The gate audit loop on `origin/main..<branch>` (cap 3 rounds, includes the sabotage check: break the change on purpose, the tests must go red).
6. `/pr`, then the door rule in `board.md`.

## Units

- **Phase** (a `phases[]` entry, kept in `docs/superpowers/phases/<ID>.json`, e.g. `STOCKS-STEP-MERGE-S1`) = the claim, the branch, the **audit target**, the round counter.
- **Ticket** (a GitHub child issue) = one plan task = one build unit. Tickets are never audit targets.
- One tracking issue per phase. When the phase is a **board item** (`docs/agents/board.md`), the board item issue *is* that tracking issue: do not create another; START mode cuts the tickets as its sub-issues and records Tickets / Audit / Needs Kenneth / Log as **comments** on the item, never body edits (only the `**Branch:**` value changes). For board items, `board.md` wins on branches, claims, ownership, labels and tracking.

## Required task ratings and progress

Follow [task-ratings.md](task-ratings.md) for every board phase, confirmed defect and build ticket. Before publishing or starting a task, apply exactly one `size:*` and one `complexity:*` label, explain the estimate, and record an evidence-based completion milestone. Recheck ratings after plan approval and scope changes. Include completion, size and complexity in tracking updates and stop reports. These requirements supplement the Pocock skills; existing claims, audit caps and merge gates remain authoritative.

## Commands

| What | Command |
|---|---|
| Frontend typecheck | `cd frontend && npm run typecheck` |
| Frontend tests | `cd frontend && npm run test` |
| Backend tests | `cd backend && pytest` (Python **3.11** only — see `AGENTS.md` "Backend runtime") |
| State check | `python3 scripts/state.py` (on Windows: `python scripts/state.py`; `python3` there is the Microsoft Store stub) |
| Claim | `python3 scripts/claim.py take <ID>` · `renew` (no id; renews this branch's claims) · `release <ID>` · `list` (same Windows note). Exit 1 = held by another branch; exit 2 = git/push failure → stop |

## Audit (from `PROJECT_STATE.json` → `audit_rule`)

- Plan stage: a clean plan round before any ticket is cut. Code stage: one target, the integrated diff `origin/main..<branch>`, after every build ticket is closed.
- Cap: three rounds **per stage**. Round N>1 reviews only round N-1's fixes and their interactions.
- Gate (paste into every auditor brief): a finding blocks only if it can put a **wrong number in front of a user or on a broker order**, or **corrupt persisted data**. A comment blocks only if it misstates mechanism (a competent reader acting on it would write a wrong change). Do not report anything else at all. Undecidable → not gate-level.
- Only gate findings are fixed in-branch (by a fresh implementer). Everything else is logged against main.
- Record each round in the phase entry: reviewer, exact diff range, findings, fixes, outstanding. Commit subjects for a round's record begin `docs(state): FULL-PHASE-ID round N` (also `docs(state): FULL-PHASE-ID plan round N` or `code round N`), using the exact case-sensitive `phases[].id`. `state.py` excludes a canonical record owned by a different known phase only when the active phase's full ID is absent as a whole token from the rest of the subject; mixed interaction subjects remain evidence. Unknown IDs, shorthand owners and other prefixes remain unowned evidence and can still cause cross-phase alarms. An absent/unresolved active phase or an `already_shipped` target retains all evidence. For singular `round N, K findings` (also `finding`, case-insensitive), a sole comma-introduced implicit K is a finding count; primary and explicit round/r numbers, plural round lists, other delimiters and ambiguous multiple implicit continuations remain round evidence. This parsing correction also applies to unowned subjects and helper calls without ownership filtering. Implementers never use `round N` in a subject.
- Statuses: `not_started` → `in_progress` (implementation underway) → `built` (code exists, unmerged) → `shipped` only once merged with `audit_clean: true`. `built` applies whether the code audit is pending, has findings, or is clean; record that separately in `audit_rounds` / `audit_clean`. A clean audit does not mark an unmerged target shipped.
- Presence probes check code existence, not merge or audit completion: `built`, `shipped`, and the legacy `shipped_unaudited` status expect the probe to confirm code exists. `not_started` and `in_progress` expect it not to confirm the completed target yet. A built target without `audit_clean: true` remains in the UNAUDITED warning, including under `--quiet`.

## Source tag (Claude and Codex share one GitHub identity)

Every tool authenticates as Kenneth's account, so GitHub shows the same author for all of them. Every issue body, issue comment, PR body and PR comment an agent writes **starts with its source tag**: `[claude]` or `[codex]` (add the role when useful, e.g. `[claude · coordinator]`, `[codex · implementer]`). An edit to a tracking issue's body adds a Log line with the tag. Untagged agent text is a housekeeping defect: tag it in the next update; do not rewrite history.

## Housekeeping

- `python3 scripts/claim.py renew` every ~2h during the build loop (claims expire after 3h).
- Push the branch after each closed ticket so other sessions can see the work.
- Merge to `main` only through the self-merge conditions in `board.md` step 7 (decision `AGENT-SELF-MERGE-2026-10-11`; they apply to every phase, board item or not), or on Kenneth's explicit go in your own session's chat.

## Existing NO-LIVE-QUOTE split exception

User decision `NO-LIVE-QUOTE-SCOPED-AUDITS-2026-10-09` explicitly authorizes the existing NLQ split to keep NLQ-1 closure and audit NLQ-2/3/4 independently, each with at most three code rounds, followed by NLQ-5 integration verification. Historical rounds remain counted. This exception applies only to this existing split; the phase-only rule remains in force elsewhere. The state checker currently has no scoped-cap model, so its phase-level cap warning is retained and explained while this exception is active. Overall audit_clean stays false until all remaining scopes and integration pass.

## Required audit workflow (all agents)

Before implementing or declaring a target done, read `docs/superpowers/PROJECT_STATE.json`'s `audit_rule` and `docs/agents/audit/k-adversarial-audit-loop.md` (with its repo notes in `docs/agents/audit/README.md`). Apply that procedure for the required code audit; do not substitute your own review for it.

- Each qualifying round must use a **fresh independent subagent** applying `docs/agents/audit/bmad-review-adversarial-general.md`, briefed on the project's numeric/persistence gate. The implementing agent's self-review and passing tests are not qualifying audits and do not increment `audit_rounds`.
- Record the reviewer, exact reviewed diff, findings, fixes and outstanding findings. Set `audit_clean: true` only after a qualifying independent round reports zero gate findings and its scope is verified. Until then, state clearly that the work is unfinished and not ready to merge, even if the code is built or pushed.
- Round 1 covers the whole target; later rounds cover only the previous round's fixes and their interactions. Honor the three-round cap **per stage** in `audit_rule`: if not clean at the cap, stop auditing, keep `audit_clean: false`, record the unresolved findings and tell the user. Do not run a fourth round or reset counters to bypass the cap.
- If independent review cannot be run, record that limitation and leave the target unaudited. Never label self-review as independent review or use it to clear the shipping gate.
- A single code review (`pocock-code-review`) is **not** the audit. On the build route the review runs once, then the audit loop, before the PR (`board.md` "Build route").

This prevents recurrence of the `ALERT-INDICATOR-ID-MAP` incident: author self-reviews were incorrectly recorded as audit-clean before the required independent audit found blocking defects. The current target remains governed by its recorded cap and unresolved findings; this clarification does not reopen it.
