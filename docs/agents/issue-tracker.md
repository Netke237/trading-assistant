# Issue tracker: GitHub

Issues and specs for this repo live as GitHub issues. Use the `gh` CLI for all operations.

## Conventions

- **Create an issue**: `gh issue create --title "..." --body "..."`. Use a heredoc for multi-line bodies.
- **Read an issue**: `gh issue view <number> --comments`, filtering comments by `jq` and also fetching labels.
- **List issues**: `gh issue list --state open --json number,title,body,labels,comments --jq '[.[] | {number, title, body, labels: [.labels[].name], comments: [.comments[].body]}]'` with appropriate `--label` and `--state` filters.
- **Comment on an issue**: `gh issue comment <number> --body "..."`
- **Apply / remove labels**: `gh issue edit <number> --add-label "..."` / `--remove-label "..."`
- **Close**: `gh issue close <number> --comment "..."`

The repo is `Netke237/trading-assistant` (public); `gh` infers it inside a clone. On Windows the account is already authenticated; in a cloud container check `gh auth status` first and, if it fails, use the GitHub MCP tools or stop and tell Kenneth (do not fall back to a local tracker).

## Pull requests as a triage surface

**PRs as a request surface: no.** _(Set to `yes` if this repo treats external PRs as feature requests; `/triage` reads this flag.)_

When set to `yes`, PRs run through the same labels and states as issues, using the `gh pr` equivalents:

- **Read a PR**: `gh pr view <number> --comments` and `gh pr diff <number>` for the diff.
- **List external PRs for triage**: `gh pr list --state open --json number,title,body,labels,author,authorAssociation,comments` then keep only `authorAssociation` of `CONTRIBUTOR`, `FIRST_TIME_CONTRIBUTOR`, or `NONE` (drop `OWNER`/`MEMBER`/`COLLABORATOR`).
- **Comment / label / close**: `gh pr comment`, `gh pr edit --add-label`/`--remove-label`, `gh pr close`.

GitHub shares one number space across issues and PRs, so a bare `#42` may be either: resolve with `gh pr view 42` and fall back to `gh issue view 42`.

## Coordinated builds

Multi-ticket builds run on Pocock's `/to-tickets` and `/implement-spec` under one **tracking issue**. Repo-specific rules: `docs/agents/ticket-orchestration.md`.

Every label, who sets it and who clears it: `triage-labels.md`.

- **Sub-issue link** (child under the tracking issue): `gh api --method POST repos/Netke237/trading-assistant/issues/<tracker>/sub_issues -F sub_issue_id=<child-db-id>`.
- **Blocked-by edge**: `gh api --method POST repos/Netke237/trading-assistant/issues/<child>/dependencies/blocked_by -F issue_id=<blocker-db-id>`.
- `<…-db-id>` is the numeric database id: `gh api repos/Netke237/trading-assistant/issues/<n> --jq .id` (not the `#number`, not `node_id`).
- If either endpoint is refused, the `Part of #<tracker>` / `Blocked by: #…` lines at the top of each child body are the record; note the fallback in the tracking issue.

## Ratings on every spec and ticket

Each spec and each ticket carries exactly one `size:*`, one `complexity:*` and one priority label (`P1` / `P2` / `P3`), each with a one-line reason in the status comment. Definitions and the procedure: `task-ratings.md`. The agent proposes the priority; Kenneth overrules by changing the label.

## From spec to tickets: automatic, with three exceptions

Decided by Kenneth on 2026-12-09. His input per idea is the grilling and a "go" at its end; after that ticket-cutting runs without him.

1. **The spec issue is the tracking issue.** `/to-spec` publishes the spec as one GitHub issue. Label it `ready-for-tickets` and `tracking`, **not** `ready-for-agent` (this file overrides the label `/to-spec` applies by default). Kenneth looks only at this issue; every ticket, audit record and question is linked from it. When the spec is a board item, the board item is that issue (`board.md`).
2. **Plan audit first.** The spec gets a clean plan audit (`docs/agents/audit/`, fresh auditor per round, cap 3 rounds) before any ticket is cut.
3. **Tickets are cut automatically.** On its next run the board worker (or a scheduled session whose first message is `/to-tickets #<spec>`) runs `/to-tickets` on the spec, unattended. A fresh reviewer subagent approves the breakdown in Kenneth's place: thin end-to-end tickets, real blockers, sensible sizes. Tickets are **sub-issues of the spec** with native blocked-by links (commands above); each gets its ratings, and `ready-for-agent` once every blocker is closed. Remove `ready-for-tickets` from the spec when the tickets are cut.
4. **Kenneth is told, silence means go.** Notify (`scripts/board_notify.py` and a Board comment) with the link and the proposed priority. He overrules by changing the priority label or adding `hold`.
5. **Three exceptions wait for his explicit ok before tickets are cut:** a spec proposed as **P1**, a spec that touches a **one-way door** (label it `door:one-way`; the list is in `board.md` "The door rule"), or a spec sized **XL**. Post a numbered question, add `needs-kenneth`, and wait. His ok is an untagged comment after the question, and only once he has removed `needs-kenneth` (same rule as `board.md` step 4).
6. **`hold` stops everything** on that spec: no ticket-cutting, no build, no merge. Only Kenneth removes it.

### Unattended `/to-tickets` run: the exact rules

Pocock's `/to-tickets` is written for a person in the chat. Two of its lines are wrong here: step 4 "Quiz the user … iterate until the user approves", and step 5 "apply the `ready-for-agent` triage label" to every ticket. This block overrides both (Pocock's text is never edited). Whoever runs `/to-tickets` without Kenneth in the chat follows it:

- **Never ask the user anything and never wait for an answer.** Nobody reads it. Step 4 is replaced by the reviewer step below.
- **Step 4, reviewer:** spawn one fresh reviewer subagent (read-only, no GitHub writes; a `general-purpose` agent where no reviewer type exists). Give it the numbered breakdown (title, blocked-by, what it delivers) and this checklist: (a) every ticket is a thin end-to-end slice, not one layer; (b) every blocked-by edge is real, none missing, none extra; (c) sizes are sensible and each ticket fits one context window; (d) each ticket has one `size:*`, one `complexity:*` and one priority, each with a one-line reason, as `task-ratings.md` requires. It answers `APPROVE` or `REJECT` with reasons.
  - `APPROVE`: continue to step 5.
  - `REJECT`: fix the breakdown and ask a **new** fresh reviewer once more. A second `REJECT`: cut **no** tickets, add `needs-kenneth` to the spec, comment the reasons as numbered questions, notify, stop.
- **The spec** ends with `tracking` and never gets `ready-for-agent`. Remove `ready-for-tickets` only after every ticket and link exists.
- **Tickets:** `ready-for-agent` only on a ticket with **no open blocker**. A ticket with an open blocker gets **no** ready label; it gets `ready-for-agent` when its last blocker closes (whoever closes a ticket then checks the tickets it blocked and adds the label to each one with no open blocker left).
- Create the sub-issue and blocked-by links with the commands above and read them back.

## Source tag and status comments

Every issue body, comment, PR body and PR comment an agent writes starts with its source tag, `[claude]` or `[codex]`, optionally with the role (`[claude · coordinator]`). Untagged text is Kenneth's. Details: `ticket-orchestration.md` "Source tag".

Every status update on a spec or ticket uses this shape:

```text
[claude · <role>] <one-line status>
Ratings:   <completion>% (<verified milestone>) · size:<XS–XL>: <reason> · complexity:<1–5>: <reason> · <P1–P3>: <reason>
Door:      two-way | one-way (<money / broker orders / deleting data / schema / messages to people / safety rules>)
Done:      <what changed since the last update, with links>
Evidence:  <commits, CI run, audit record>
Next:      <next unmet milestone>
Needs Kenneth: <nothing | numbered questions>
```

## When a skill says "publish to the issue tracker"

Create a GitHub issue.

## When a skill says "fetch the relevant ticket"

Run `gh issue view <number> --comments`.

## Wayfinding operations

Used by `/wayfinder`. The **map** is a single issue with **child** issues as tickets.

- **Map**: a single issue labelled `wayfinder:map`, holding the Notes / Decisions-so-far / Fog body. `gh issue create --label wayfinder:map`.
- **Child ticket**: an issue linked to the map as a GitHub sub-issue (`gh api` on the sub-issues endpoint). Where sub-issues aren't enabled, add the child to a task list in the map body and put `Part of #<map>` at the top of the child body. Labels: `wayfinder:<type>` (`research`/`prototype`/`grilling`/`task`). Once claimed, the ticket is assigned to the driving dev.
- **Blocking**: GitHub's **native issue dependencies**, the canonical, UI-visible representation. Add an edge with `gh api --method POST repos/<owner>/<repo>/issues/<child>/dependencies/blocked_by -F issue_id=<blocker-db-id>`, where `<blocker-db-id>` is the blocker's numeric **database id** (`gh api repos/<owner>/<repo>/issues/<n> --jq .id`, _not_ the `#number` or `node_id`). GitHub reports `issue_dependencies_summary.blocked_by` (open blockers only, the live gate). Where dependencies aren't available, fall back to a `Blocked by: #<n>, #<n>` line at the top of the child body. A ticket is unblocked when every blocker is closed.
- **Frontier query**: list the map's open children (`gh issue list --state open`, scoped to the map's sub-issues / task list), drop any with an open blocker (`issue_dependencies_summary.blocked_by > 0`, or an open issue in the `Blocked by` line) or an assignee; first in map order wins.
- **Claim**: `gh issue edit <n> --add-assignee @me`, the session's first write.
- **Resolve**: `gh issue comment <n> --body "<answer>"`, then `gh issue close <n>`, then append a context pointer (gist + link) to the map's Decisions-so-far.
