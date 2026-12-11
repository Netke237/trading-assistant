@AGENTS.md

## Claude Code only

Everything else, for every agent, is in `AGENTS.md` above. Never copy its lines here: CI fails when the two files repeat each other.

- **Skills come from Kenneth's claude.ai account** (they show as `anthropic-skills:<name>`, in local and cloud sessions alike). `.claude/settings.json` sets the `mattpocock-skills` plugin to `false` so nothing loads twice. Do not add skills to `.claude/skills/`; CI fails if files appear there.
- **Matt Pocock's review skill is `pocock-code-review`**, not Claude Code's built-in `code-review`. On the build route it reviews once, then the gate audit loop runs (`docs/agents/board.md` "Build route").
- **Audits use the `gate-auditor` agent type**, one fresh agent per round. Where that type is missing (cloud sessions), use a `general-purpose` subagent with the auditor brief in `docs/agents/agent-briefs.md`.
- **The guard hook and deny rules in `.claude/settings.json` are not to be worked around**: no other command, script, wrapper or tool to do what they block. If one blocks a step you need, stop and ask Kenneth.
