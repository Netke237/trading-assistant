# Triage labels

Pocock's skills (`/triage`, `/to-spec`, `/to-tickets`) speak of five triage roles. This file maps them to the label strings this repo uses, and lists every other workflow label, so no skill creates a duplicate.

## Pocock's five roles

| Role in Pocock's skills | Label in this repo | Meaning |
|---|---|---|
| `needs-triage` | `needs-triage` | Not yet evaluated |
| `needs-info` | `needs-info` | Waiting on the reporter for more information |
| `ready-for-agent` | `ready-for-agent` | Fully specified and every blocker closed; an agent may build it |
| `ready-for-human` | `needs-kenneth` | Needs Kenneth: a decision, an ok, or work only he can do |
| `wontfix` | `wontfix` | Will not be done |

When a skill names a role (for example "apply the ready-for-human label"), apply the label from the middle column. Never create `ready-for-human`.

**One override:** a spec published by `/to-spec` gets `ready-for-tickets`, not `ready-for-agent` (`issue-tracker.md` "From spec to tickets").

## Kenneth's labels

| Label | Meaning | Set by | Cleared by |
|---|---|---|---|
| `ready-for-tickets` | A spec waiting for its plan audit and automatic ticket-cutting | the agent that publishes the spec | the agent that cuts the tickets |
| `P1` | Broken or risky: a wrong number shown or sent, money or data at risk, `main` red. Needs Kenneth's ok before tickets are cut | the agent (proposal) or Kenneth | Kenneth (by changing it) |
| `P2` | Normal; the default | the agent or Kenneth | Kenneth |
| `P3` | Nice to have | the agent or Kenneth | Kenneth |
| `door:one-way` | Touches a one-way door (money, broker orders, deleting data, database schema, messages to people, or the safety rules themselves). The spec waits for Kenneth's ok before tickets; the PR waits for his merge | the agent; when unsure, set it | **Kenneth only** |
| `hold` | Stop: no ticket-cutting, build or merge on this issue | Kenneth | **Kenneth only** |
| `blocked` | Stopped on a failure the agent could not resolve; reason in a comment and under "Needs Kenneth" in the tracking issue | the agent | **Kenneth only** |
| `needs-kenneth` | Waiting for Kenneth; numbered questions in a comment | the agent | **Kenneth only** |

Exactly one of `P1` / `P2` / `P3` per spec and ticket, with a one-line reason (`task-ratings.md`).

## Other workflow labels (unchanged)

| Label | Meaning | Defined in |
|---|---|---|
| `tracking` | The one coordination issue for a phase or spec; Kenneth reads this, only the coordinator edits it | `ticket-orchestration.md` |
| `agent-in-progress` | An agent holds the claim on a board item, or an implementer subagent works a ticket | `board.md` |
| `waiting-merge` | Audited PR open; a self-merge condition failed or it is a one-way door | `board.md` |
| `board` / `board-item` | The pinned Board issue / one phase on the Board | `board.md` |
| `size:XS`–`size:XL`, `complexity:1`–`complexity:5` | Exactly one effort and one difficulty rating per phase, defect and build ticket (difficulty is independent of priority) | `task-ratings.md` |
| `<phase-id-kebab>` | Groups every issue of one phase, e.g. `stocks-step-merge-s1` | `ticket-orchestration.md` |
| `wayfinder:map`, `wayfinder:<type>` | `/wayfinder` maps and their tickets | `issue-tracker.md` |
