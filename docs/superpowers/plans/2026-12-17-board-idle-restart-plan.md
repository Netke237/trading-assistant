# BOARD-IDLE-RESTART: plan

Spec: GitHub issue #895 (the tracking issue). Kenneth's ok to cut tickets: his untagged comment "ok, cut tickets" on #895 (one-way door: the watcher sends new Telegram messages).
Phase id: `BOARD-IDLE-RESTART`. Door: one-way (messages to people). PR gets `door:one-way` and `waiting-merge`; Kenneth merges.

## What gets built

The `ticks` record is persisted data (in the state comment on #151); its format and compatibility rules are in "Watch record" below.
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

### Watch record: "since when" and "how many runs" (new, stored in the existing state comment)

`updated_at` cannot say since when an item has been a candidate (closing a blocker does not bump the blocked issue, so a long-blocked item can have an `updated_at` weeks old the moment it becomes ready). So the watcher keeps a small per-item record in the **same** state comment on #151, as a second hidden line after the keys line: `<!-- ticks:{"722":{"u":"<updated_at>","seen":"<iso>","n":2,"slot":"<iso>","c":false}} -->`.
- `parse_state` and its `keys` regex stay exactly as they are (old code reading a new comment still gets its keys; new code reading an old comment finds no ticks line and uses `{}`). A malformed ticks line is treated as `{}`, never as an error. `parse_ticks(comments)` is a separate function reading the same newest bot-written comment.
- `render_state(keys, now, ticks)` writes the ticks line only when `ticks` is non-empty. `save_state` is called when keys **or** ticks changed. `--dry-run` saves nothing (unchanged). With no state comment (first run) ticks start empty and are seeded at the same silent run.
- `update_ticks(ticks, candidates, data, now) -> new_ticks` is pure. For each candidate (see below) keyed by issue number:
  - no record, or `u != updated_at` (any real activity): new record `{u: updated_at, seen: now, n: 0, slot: <latest scheduled slot at or before now>, c: <this run sees a live claim on any board item>}`. A new candidate always starts at count 0 and "seen now", whatever its `updated_at`.
  - existing record: let `S` be the scheduled slots (defined below) with `record.slot < S <= now - SLOT_GRACE` (`SLOT_GRACE` = 20 minutes, so a session that started at the slot has time to touch the item). A claim's state at a past slot cannot be rebuilt (`claim.py release` deletes the entry, every write drops expired ones), so the record keeps `c` = "the previous watcher run saw a live claim on any board item". The count means "in a row":
    - this run sees a live claim on any board item: `n` is reset to 0 (the restarter is not stuck, it is being held off correctly), `c = true`;
    - otherwise, if `c` was true (the previous run saw a claim, so a slot in between may have been a correct SKIP): `n` unchanged, `c = false`, and `slot` moves to the latest scheduled slot at or before `now` **without** counting (so a slot still inside the grace window cannot be counted by a later run);
    - otherwise (two runs in a row without any live claim): `n += len(S)`.
    `slot` advances as stated in each branch above (the last slot in `S` when counting or resetting, the latest slot at or before `now` in the `c`-was-true branch).
  - `gather` reports `claims_ok` (False when the ledger read failed and `claims` fell back to `[]`). When `claims_ok` is False the watcher does **not** run the counting above; it only sets `c = true` on every stored record (a claim may have existed while the ledger was unreadable) and leaves `n`, `slot`, `u` and `seen` as stored, so the next good run takes the "`c` was true" branch and moves `slot` forward without counting any slot that passed during the outage; it skips the `idle` and `stuck` checks, and carries every stored `idle:*` and `stuck:*` key into the new key set unchanged, so nothing is dropped and re-announced on the next good run. All other alerts behave as today.
  - items that are no longer candidates are dropped from the record.

### Alert (a): "ready work, nobody on it" (event kind `idle`)

Fires when **all** hold: there is at least one fresh candidate; **no** board item anywhere has a live claim; and every fresh candidate has been in the watch record for at least `IDLE_AFTER` (2 hours: `now - seen >= 2h`). The first run that sees an item as a candidate only records it, so a just-unblocked, just-added or hand-over item never alerts at once.
One event, key `idle:<lowest candidate number>`, text: `BOARD IDLE: <n> item(s) ready, nobody on them: #a, #b, #c (first five) <link to the lowest>`. Because the key is dropped from the stored set as soon as the condition stops, a later repeat is announced again (existing no-repeat behaviour, unchanged).
Known and accepted: in the minutes between one agent releasing its claim and the next taking an item, a 30-minute run can see "no live claim"; the 2-hour `seen` rule limits this to items that have waited a long time.

### Alert (b): "restarter made no progress 3 times" (event kind `stuck`)

The scheduled job runs at Berlin hours 6, 8, 10, ... 22 (9 slots a day). A slot counts for a candidate only when, at that point, the restarter would have said START and then done nothing visible: no live claim on any board item (otherwise the right answer was SKIP) the item's `updated_at` unmoved, and the claims ledger readable (`claims_ok`) (a started session re-writes the `**Branch:**` line and adds a Log comment, which bumps `updated_at`, which resets the record above). `scheduled_slots(after, upto)` lists the Berlin-local even-hour slots 06:00..22:00 in `(after, upto]`, with zoneinfo handling summer and winter time.
For each candidate with `n >= STUCK_RUNS` (3) fire one event, key `stuck:<number>:<u>`, text: `RESTARTER STUCK: #<n> <title> had no sign of progress over <n> scheduled runs (usage limit not lifted, or the job is paused)\n<link>`. The `u` in the key makes any real activity start a fresh count, so a later new stall is announced again.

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
- `docs/agents/board.md`: one short paragraph under "The loop", step 1 area: "A session started by the schedule (first message exactly `work the board (scheduled)`, from the scheduled job; a hand-started plain `work the board` never runs it, because the check skips on any live claim) runs `python scripts/board_start_check.py` first; `SKIP` ends the session at once with one line; `START` continues with step 1; `ERROR` stops." Plus the caps: at most 9 runs a day, 06:00 to 22:00 Berlin, every 2 hours, pause by switching the job off in the scheduled-tasks list.
  Door call for this edit: **not** a change to "Hard limits" or "The door rule" (both sections are untouched; the check is verified by `git diff` showing no lines changed inside them), so by itself it would be two-way. The PR as a whole is still one-way because of the watcher messages.
- A new file `docs/agents/board-restart.md` (setup for Kenneth, plain language): how to create the scheduled job on claude.ai (message `work the board (scheduled)`, every 2 hours 06:00 to 22:00 Berlin time, one cloud session per run, repository trading-assistant), how to pause it, what the two alerts mean, and the checklist for the first week (review schedule and usage cost after 7 days). Referenced from `board-watch.md`.

## Tests (outside behaviour only, `backend/tests/test_board_watch.py`, fake snapshots, no network)

Fixture helper `issue()` gets optional `updated`, `blockers` (sets `issue_dependencies_summary`), board-item body with `**Phase id:** `X``. Cases:
- idle: candidate first seen 3h ago (record `seen`), no claim: one `idle:` event with link; first seen 1h ago: none; a candidate seen for the first time now whose `updated_at` is 18 days old: none (a blocker just closed); with a live claim on any board item: none; candidate `hold`/`needs-kenneth`/open blocker: none; event gone when a claim appears (key not active) and returns later.
- stuck: slot inside the grace window when `c` is cleared is never counted later (claim seen 09:45, slot 10:00, claim released 10:05, runs 10:15 and 10:45: `n` stays 0); a new record created under a live claim starts with `c` true; ledger unreadable: no `idle` or `stuck` event, ticks keep `n`, `slot`, `u`, `seen` and get `c` true, a following good run with no claim counts nothing for the slots that passed meanwhile (`n=2`, ledger unreadable at 10:15, good run at 10:45 after a claim came and went: no `stuck` event), stored `idle:*`/`stuck:*` keys kept; item B waits while a claim on item C ends between a slot and the next run, on 3 different days: `n` never reaches 3 and no event fires; a live claim seen resets `n` to 0; `c` true on the previous run: slots not counted; record with `n=2` and one more slot past the 20-minute grace gives the event, `n=2` with no new slot or inside the grace: none; slots with a live claim on another board item do not count (item A held for 6h, item B waiting: no event for B); `update_ticks` over a night (22:00 to 06:00) adds no slots; summer and winter offsets both correct; `updated_at` moving resets the record and the key; an old item that just became ready starts at 0 and never fires on its first run; ticks line round trip, old state comment without ticks, malformed ticks line, and `save_state` called when only ticks changed.
- start_decision: live claim: SKIP; ready: START; resumable (in-progress, expired claim): START; only held item: SKIP hold; nothing: SKIP nothing ready; claim expired 1 minute ago does not count as live.
- Existing STALLED, ok, needs, blocked, merge, ci, revert tests unchanged and green.
- `board_start_check.py`: `main()` with fake gather prints one line and returns 0 for START and SKIP, and returns 1 with `ERROR` when the ledger is unreadable in strict mode.
- Hand-checked, not in code: the scheduled job on claude.ai.

## Tickets (cut after a clean plan audit)

1. **T1 Candidate helper, watch record and idle alert**: `board_candidates`, `parse_ticks`/`render_state`/`update_ticks`/`save_state` change, `idle` event, tests, row in `board-watch.md`. No blockers.
2. **T2 Stuck alert**: `scheduled_slots`, the counting in `update_ticks`, `stuck` event, tests, row in `board-watch.md`. Blocked by T1 (same file, uses the helper).
3. **T3 START/SKIP check**: `start_decision`, `gather(strict)`, `scripts/board_start_check.py`, tests. Blocked by T2 (same files).
4. **T4 Docs and setup guide**: `board.md` paragraph, `board-restart.md`, link from `board-watch.md`. Blocked by T3 (documents its exact output).
5. Coordinator ticket (not built by a subagent): one `/pocock-code-review`, gate audit loop on `origin/main..<branch>` with sabotage check, `/pr` with `Door: one-way (messages sent to people)`.

All four build tickets are serialized because they edit the same two files; there is no parallel work.

## Out of scope (from the spec)

Restarting agents on the PC, Codex cloud, Hermes, any change to the door rule or hard limits, detecting the exact time a limit lifts. Before the job goes live Kenneth confirms by hand: (1) a scheduled cloud session gets GitHub access to this repo and what it does while the limit is still active; (2) the Codex cloud options.
