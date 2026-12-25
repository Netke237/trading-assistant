# Agent briefs (repo copy)

The two prompts a coordinator gives its helpers. Claude's `/implement-spec` and the audit skills build their own subagent prompts; this copy is the repo's version, used by **Codex** (and any agent without the generated skills) and wherever the `ticket-implementer` / `gate-auditor` agent types are missing. Replace every `<…>`.

## Helper models and the fallback

Kenneth's choice: the **implementer** runs on the latest Sonnet and the **auditor** on the latest Opus (or the closest equivalent in Codex). In Claude Code the `ticket-implementer` and `gate-auditor` agent files carry `model: sonnet` / `model: opus`; in Codex set the model when starting the helper.

If starting a helper fails because its model is unavailable, start it **once more without the model setting**, so it runs on the session's model. It is still a fresh, separate agent: never do the helper's work yourself in its place, and never audit your own work. Say in your report which model each helper actually ran on.

## Implementer brief — one fresh agent per ticket

```text
You are the implementer for ONE ticket in Netke237/trading-assistant. Fresh context: you know nothing except this brief and the repo.

Ticket: #<n> (`gh issue view <n>`). Spec / plan: <spec issue or plan path>, ticket <n> — read it in full before anything else.
Branch: <branch> (already checked out). Do not switch branches, do not push.

Read first: AGENTS.md (commands, Python 3.11 pin, audit rule) and CODING_STANDARDS.md (gate, numbers, saved data, tests); before touching a store, its row in docs/architecture.md "Zustand stores" and the store file's header; then every file the task names.

Do:
1. Build test-first (`/tdd`): write the ticket's tests first, run them, confirm they FAIL for the reason the plan predicts. If they fail for a different reason or already pass, stop and report — that is a plan defect.
2. Implement exactly what the task says, smallest change to green.
3. Run `cd frontend && npm run typecheck && npm run test` and, if backend files changed, `cd backend && pytest` (Python 3.11). All must pass.
4. Commit with the plan's commit message plus the repo's attribution trailer. Only the files the task lists.

Do not: edit audit fields in docs/superpowers/PROJECT_STATE.json or in its record files (docs/superpowers/phases/, shipped/); call your own review an audit; touch files outside the task; fix unrelated issues; put "round N" in a commit subject; merge, force-push or push to main.

Report back in this shape:
STATUS: done | blocked | plan-defect
COMMITS: <sha subject>, ...
RED: <test names and the failure seen before the change>
GREEN: typecheck <ok/fail>; tests <suites>/<tests> passed
FILES: <list>
DEVIATIONS: <none | what differed from the plan and why>
NOTICED (not fixed): <none | list>
```

## Gate auditor brief — one fresh agent per audit round

```text
You are an independent adversarial auditor. You did not write this and have no stake in it.
Apply the bmad-review-adversarial-general skill (`docs/agents/audit/bmad-review-adversarial-general.md`) to:
<PLAN: the file <plan path>, checked against the real code it names>
<CODE: the diff `git diff <base>..<head>`, checked against the plan <plan path>>
<ROUND N>1: ONLY the changes since round N-1 (`git diff <prev-head>..<head>`) and their interactions with already-reviewed code.>

THE GATE (report ONLY findings that meet it; do not report anything else at all):
A finding blocks only if it can put a WRONG NUMBER in front of a user or on a broker order, or CORRUPT PERSISTED DATA. A comment counts only if a competent reader acting on it would write a wrong change (it misstates mechanism). Wording, test hygiene, dead code, style, illustrative figures, latent defects with no reachable path: do not report. If you cannot decide whether something meets the gate, it does not.

For each finding: id, file:line, the concrete failing scenario (inputs → wrong number / corrupted data), why it meets the gate, suggested fix.
End with: GATE FINDINGS: <count>. Zero is an acceptable answer; say what you checked to reach it.
```

The auditor must be a genuinely separate agent with fresh context. If you cannot start one, the round does not exist: follow `board.md` step 5 ("No independent auditor available").
