# Audit procedure (plain files for every agent)

The two files here are Kenneth's audit skills, copied **word for word** from his master copies. They let agents that do not have his claude.ai skills (Codex, Gemini, Copilot) read the procedure as plain files. Claude sessions load the same skills from his account as `k-adversarial-audit-loop` and `bmad-review-adversarial-general`.

| File | What it is |
|---|---|
| `k-adversarial-audit-loop.md` | The audit loop. Each round uses a fresh independent reviewer, reports gate findings only, and stops at the three-round cap per stage. |
| `bmad-review-adversarial-general.md` | The reviewer's instructions. Each round's fresh reviewer applies them. |

**Do not edit the two copies here.** The master copies are in Kenneth's `claude-dotfiles` repo, at `skills/<name>/SKILL.md`. To refresh the copies, run this in that repo:

```bash
python build-zips.py --sync-repo <path to a trading-assistant checkout>
```

It overwrites both files, refreshes the generated skill folders in `.agents/skills/` (Pocock's skills and these two, for Codex, Gemini CLI and Antigravity), and prints what changed. Commit the result in a normal PR.

## Repo notes (they apply on top of the two skills)

- **The gate.** The `audit_rule` in `docs/superpowers/PROJECT_STATE.json` decides what blocks. Where it and the skills differ, it wins. `CODING_STANDARDS.md` section 1 says the same rule in plain words.
- **Task metadata.** In this repository, follow `docs/agents/task-ratings.md` before you publish audit findings as tasks or start remediation.
  - Every phase, defect or build ticket needs exactly one `size:*` label and one `complexity:*` label.
  - Every ticket needs a completion percentage tied to recorded milestones.
  - Include the estimate's rationale and evidence in tracking updates.
  - Estimate again after the plan review, or after a material scope change.
  - Discovery and a clean evidence audit do not count as implementing the fixes.
  - Preserve existing claims, audit counters and merge gates.
- **The reviewer's brief.** The prompt for each round's reviewer is the auditor brief in `docs/agents/agent-briefs.md`. Claude uses the `gate-auditor` agent type where it exists.
- **Auditor model.** The auditor runs on the latest Opus (or the closest equivalent). If it cannot start because that model is unavailable, start it once more without the model setting; it stays a fresh, separate agent, and the report says which model it ran on. Details: `agent-briefs.md` "Helper models and the fallback".
- **Agents without Claude's tools.** The skills name Claude's `Agent` and `Skill` tools. Other agents use their own way to start a fresh, independent reviewer that has no memory of the work. If they cannot start one, the round does not count. Leave the target unaudited, as `AGENTS.md` "Required audit workflow" says.
