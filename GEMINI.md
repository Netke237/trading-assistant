@./AGENTS.md

## Gemini only

Everything else, for every agent, is in `AGENTS.md` above (imported with Gemini CLI's `@file.md` syntax). Never copy its lines here: CI fails when this file repeats it.

- Kenneth's skills (shown to Claude as `anthropic-skills:<name>`) are not available to you. The audit procedure they describe is in plain files: `docs/agents/audit/`.
- Where a doc names a Claude tool (`Agent`, `Skill`, the `gate-auditor` agent type), use your own way to start a fresh, independent reviewer with no memory of the work. If you cannot start one, the audit round does not count (`docs/agents/audit/README.md`).
