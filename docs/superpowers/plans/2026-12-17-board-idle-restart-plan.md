# BOARD-IDLE-RESTART: plan

Spec: GitHub issue #895 (the tracking issue). Kenneth's ok to cut tickets: his untagged comment "ok, cut tickets" on #895 (one-way door: the watcher sends new Telegram messages).
Phase id: `BOARD-IDLE-RESTART`. Door: one-way (messages to people). PR gets `door:one-way` and `waiting-merge`; Kenneth merges.

## What gets built

All logic lives in `scripts/board_watch.py` (pure step `compute_events`, one sender). Nothing new in `.github/`, no new rights, no new secrets.

### Shared definitions (one helper, used by alerts and by the START/SKIP check)

Input is the same snapshot the watcher already builds (`gather()`): `issues` (open issues from `/issues`), `claims` (the claims ledger), plus `now`.

- **Board item**: open, not a PR, labelled `board-item`, with a `**Phase id:**` in its body (no Phase id: ignored, it cannot be matched to a claim).
- **Live claim** on an item: a ledger entry whose `task` equals the item's Phase id and whose `expires_at` is after `now`.
- **Open blockers**: `issue_dependencies_summary.blocked_by` on the issue object (the count of open native blockers, already part of the `/issues` payload; a missing field counts as 0).
- **Held / waiting on Kenneth**: carries any of `hold`, `needs-kenneth`, `blocked`, `waiting-merge`.
- **Candidate** (`board_candidates(data, now)`): a board item that is not held/waiting, has no open blockers, has no live claim, and is either (1) fresh: no `agent-in-progress` label, or (2) resumable: `agent-in-progress` with no live claim (this matches `board.md` step 2 "resume before new work" and step 3 "pick").
  Nobody is on a candidate by construction.
- Berlin time for everything below, via `zoneinfo` as the existing digest code does.

### Alert (a): "ready work, nobody on it" (event kind `idle`)

Fires when **all** hold: there is at least one fresh candidate; **no** board item anywhere has a live claim; and every fresh candidate has `updated_at` at least `IDLE_AFTER` (2 hours) old (so a just-added item or a hand-over in progress does not alert).
One event, key `idle:<lowest candidate number>`, text: `BOARD IDLE: <n> item(s) ready, nobody on them: #a, #b, #c (first five) <link to the lowest>`. Because the key is dropped from the stored set as soon as the condition stops, a later repeat is announced again (existing no-repeat behaviour, unchanged).
Known and accepted: in the minutes between one agent releasing its claim and the next taking an item, a 30-minute run can see "no live claim"; the 2-hour `updated_at` rule limits this to items that have been waiting a long time.

### Alert (b): "restarter made no progress 3 times" (event kind `stuck`)

The scheduled job runs at Berlin hours 6, 8, 10, ... 22 (9 runs a day). A run that finds a candidate without a live claim starts work on it, and a started session touches the item (it re-writes the `**Branch:**` line, which bumps `updated_at`, and adds a Log comment). So "no progress" for an item means: `updated_at` has not moved while scheduled run times passed.
`scheduled_runs_since(updated_at, now)` counts the slots (Berlin local time, even hours 6 to 22, on the hour) with `updated_at < slot <= now`. For each candidate (fresh or resumable) with count >= `STUCK_RUNS` (3) fire one event, key `stuck:<n>:<updated_at>`, text: `RESTARTER STUCK: #<n> <title> had no sign of progress over <count> scheduled runs (usage limit not lifted, or the job is paused)\n<link>`. The `updated_at` inside the key makes any real activity start a fresh count and a later new stall announce again.
This uses only data the watcher already reads (`updated_at` of issues, the claims ledger, the clock). It does not count the restarter's own SKIPs: a SKIP happens only when a live claim, a hold or nothing ready exists, and none of those yields a candidate.

### START/SKIP check

`board_watch.start_decision(data, now) -> (verdict, reason)`, pure, on the same snapshot:
1. any live claim on a board item: `("SKIP", "live claim on <PHASE-ID> (#n)")`;
2. else at least one candidate: `("START", "<n> candidate(s), first #<lowest>")`;
3. else if any open board item has `hold` and would otherwise be a candidate: `("SKIP", "hold on #n")`;
4. else `("SKIP", "nothing ready")`.
New thin script `scripts/board_start_check.py`: reads the snapshot with the same `gather()`, prints exactly one line `START: <reason>` or `SKIP: <reason>`, exit 0. If the snapshot cannot be read (no token, GitHub error, claims ledger unreadable) it prints `ERROR: cannot verify (<class>)` and exits 1; the session then stops (board.md: "cannot verify, stop"). To allow that, `gather(gh, strict=False)` gets a `strict` flag: strict raises instead of the current "claims ledger not read, continue with empty claims" fallback. The watcher keeps `strict=False`.
Token: `GITHUB_TOKEN`, else `GH_TOKEN`, else `gh auth token` output (the scheduled session is already logged in with `gh`, board.md bootstrap). Repo: `GITHUB_REPOSITORY`, else `Netke237/trading-assistant`.

### Docs

- `docs/agents/board-watch.md`: two new rows in "What he gets" (`BOARD IDLE`, `RESTARTER STUCK`), one paragraph for the START/SKIP check.
- `docs/agents/board.md`: one short paragraph under "The loop", step 1 area: "A session started by the schedule (first message exactly `work the board`, from the scheduled job) runs `python scripts/board_start_check.py` first; `SKIP` ends the session at once with one line; `START` continues with step 1; `ERROR` stops." Plus the caps: at most 9 runs a day, 06:00 to 22:00 Berlin, every 2 hours, pause by switching the job off in the scheduled-tasks list.
  Door call for this edit: **not** a change to "Hard limits" or "The door rule" (both sections are untouched; the check is verified by `git diff` showing no lines changed inside them), so by itself it would be two-way. The PR as a whole is still one-way because of the watcher messages.
- A new file `docs/agents/board-restart.md` (setup for Kenneth, plain language): how to create the scheduled job on claude.ai (message `work the board`, every 2 hours 06:00 to 22:00 Berlin time, one cloud session per run, repository trading-assistant), how to pause it, what the two alerts mean, and the checklist for the first week (review schedule and usage cost after 7 days). Referenced from `board-watch.md`.

## Tests (outside behaviour only, `backend/tests/test_board_watch.py`, fake snapshots, no network)

Fixture helper `issue()` gets optional `updated`, `blockers` (sets `issue_dependencies_summary`), board-item body with `**Phase id:** `X``. Cases:
- idle: fresh candidate, no claim, 3h old: one `idle:` event with link; with 1h old: none; with a live claim on any board item: none; candidate `hold`/`needs-kenneth`/open blocker: none; event gone when a claim appears (key not active) and returns later.
- stuck: candidate with `updated_at` 5h before a 14:00 Berlin `now` that spans runs at 10, 12, 14 gives the event; only 2 slots: none; night hours (23:00 to 05:59) add no slots; summer and winter offsets both correct; `updated_at` moving resets (new key).
- start_decision: live claim: SKIP; ready: START; resumable (in-progress, expired claim): START; only held item: SKIP hold; nothing: SKIP nothing ready; claim expired 1 minute ago does not count as live.
- Existing STALLED, ok, needs, blocked, merge, ci, revert tests unchanged and green.
- `board_start_check.py`: `main()` with fake gather prints one line and returns 0 for START and SKIP, and returns 1 with `ERROR` when the ledger is unreadable in strict mode.
- Hand-checked, not in code: the scheduled job on claude.ai.

## Tickets (cut after a clean plan audit)

1. **T1 Idle alert and shared candidate helper**: `board_candidates`, `idle` event, tests, row in `board-watch.md`. No blockers.
2. **T2 Stuck alert**: `scheduled_runs_since`, `stuck` event, tests, row in `board-watch.md`. Blocked by T1 (same file, uses the helper).
3. **T3 START/SKIP check**: `start_decision`, `gather(strict)`, `scripts/board_start_check.py`, tests. Blocked by T2 (same files).
4. **T4 Docs and setup guide**: `board.md` paragraph, `board-restart.md`, link from `board-watch.md`. Blocked by T3 (documents its exact output).
5. Coordinator ticket (not built by a subagent): one `/pocock-code-review`, gate audit loop on `origin/main..<branch>` with sabotage check, `/pr` with `Door: one-way (messages sent to people)`.

All four build tickets are serialized because they edit the same two files; there is no parallel work.

## Out of scope (from the spec)

Restarting agents on the PC, Codex cloud, Hermes, any change to the door rule or hard limits, detecting the exact time a limit lifts. Before the job goes live Kenneth confirms by hand: (1) a scheduled cloud session gets GitHub access to this repo and what it does while the limit is still active; (2) the Codex cloud options.
