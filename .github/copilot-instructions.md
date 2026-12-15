# Copilot instructions

The rulebook for every agent in this repo is `AGENTS.md` at the repo root. Copilot's coding agent and code review read it directly. This file cannot import it, so it only points there. Never copy its lines here: CI fails when this file repeats it.

- **Before changing code:** follow `AGENTS.md`, starting with "Start of every session" and "Before changing code".
- **When reviewing a pull request:** check the change against `CODING_STANDARDS.md`. Section 1 ("The gate") says which problems block a merge.
- Kenneth's skills are not available to you. The audit procedure is in plain files in `docs/agents/audit/`. A review by you does not count as the required independent audit round unless that procedure is followed.
