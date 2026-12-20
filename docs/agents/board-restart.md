# Scheduled restart of the Board (setup for Kenneth)

Problem: a cloud agent stops because a usage limit is hit, the limit lifts later, and nobody restarts the work. The fix is one scheduled job on claude.ai that starts a cloud Claude session every 2 hours with the message `work the board (scheduled)`. The session follows `board.md`; the `(scheduled)` tag makes it run the START/SKIP check first, so it stops within seconds when someone is already working, an item is on hold, or nothing is ready. The job has no extra rights, and the door rule and hard limits are unchanged: one-way doors still wait for your merge.

Most runs end within seconds. The first thing a scheduled session does is run `python scripts/board_start_check.py`. It prints one line:

- `SKIP: ...`: someone is already working (a live claim), only an item on `hold` is left, or nothing is ready. The session ends at once. This is the normal case.
- `START: ...`: a ready item has nobody on it. The session carries on with the normal board loop.
- `ERROR: cannot verify (...)`: the check could not read GitHub. The session stops and does nothing.

Codex is not restarted by this job. When Codex stalls you still get the `STALLED` message and restart it by hand.

## Create the job (once, on claude.ai)

1. Open claude.ai and go to the scheduled tasks (routines) list.
2. Create a new scheduled task.
3. Message: exactly `work the board (scheduled)`, nothing more. The words in brackets tell the session it was started by the timer, so it runs the START/SKIP check first. A session you start by hand with plain "work the board" never runs that check.
4. Schedule: every 2 hours, from 06:00 to 22:00, Berlin time. That is 06:00, 08:00, ... 22:00, at most 9 runs a day. Check that the time zone is Berlin; if the form only offers UTC, use the matching UTC hours and check them again after the clock changes in spring and autumn.
5. Each run starts one new cloud session.
6. Repository: `trading-assistant` only.
7. Give it no extra rights and connect nothing else.
8. Save, then switch it on only after the two checks below are done.

## Two checks before it goes live

1. Does a scheduled cloud session get GitHub access to this repo, and what does it do while the usage limit is still active? Start the job once by hand ("run now") and read the session: it should log in to GitHub and print a START or SKIP line. If it cannot reach GitHub, it ends with `GH_TOKEN missing` or `ERROR`; fix the access before switching the schedule on. Also note what it does when the limit is still active (it should simply fail to start or stop; it must not do any work).
2. Codex cloud: what are the real options for restarting it? This job does not cover it. Find out and decide separately; any GitHub Action route needs a paid key and a workflow file, which is a one-way door and needs your yes.

## Pause or stop it

Open the scheduled-tasks list (the phone works) and switch the job off. That is the kill switch. Nothing else needs to change; the claims on the Board expire by themselves. Switch it back on the same way. Adding `hold` to an item also keeps the restarter off that item (it answers `SKIP`).

## The two Telegram alerts

Both come from the board watcher (see `board-watch.md`), once each, with a link.

- `BOARD IDLE: n item(s) ready, nobody on them: ...`. Ready work has waited for at least 2 hours and no agent is on any item. What to do: start a session by hand ("work the board"), or check that the scheduled job is switched on and that the usage limit has lifted. If you do not want the item worked, put `hold` on it.
- `RESTARTER STUCK: #n <title> had no sign of progress over 3 scheduled runs`. The scheduled runs came and went, and the item did not move. Usually the usage limit has not lifted yet, or the job is paused. What to do: look at the latest runs in the scheduled-tasks list. If the limit is still active, wait or start by hand later. If sessions start but stop, open one and read why. If the item is the problem, put `hold` or `needs-kenneth` on it. Any activity on the item starts the count again.

If the watcher cannot read the claims list, both alerts stay silent until it can.

## First-week review

After 7 days, review two things and tighten or loosen the schedule:

- The schedule: did runs find work when it was there? Were most runs `SKIP`? Is every 2 hours too often or not often enough?
- The usage cost: the restarter spends the same usage budget as the sessions you start by hand. Check that it has not used up the budget you need yourself. If it has, run it less often or pause it.
- The no-self-merge rule: scheduled runs may not merge anything in their first week (`board.md` step 7, "Temporary (first week)"). Decide whether to remove the no-self-merge rule. Look at the `waiting-merge` PRs the scheduled runs left: if they were all fine to merge, remove it; if not, keep it.
