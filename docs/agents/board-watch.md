# Board watch (Telegram messages when something needs Kenneth)

A GitHub job (`.github/workflows/board-watch.yml`, logic in `scripts/board_watch.py`) looks at the repository every 30 minutes and sends Kenneth one Telegram message, with a direct link, for anything new that needs him. It cannot change code, merge or close anything: its token is read-only except for one hidden state comment on the Board issue (#151).

## What he gets

| Message | When |
|---|---|
| `Spec #N cut into K tickets, proposed P2` | A spec just had its tickets cut. Silence means go; he overrules by changing the priority label or adding `hold`. |
| `WAITING FOR YOUR OK` | A spec labelled `ready-for-tickets` that is P1, `door:one-way` or size XL. |
| `NEEDS YOU` | Any issue or PR labelled `needs-kenneth`. |
| `ONE-WAY DOOR, waits for your merge` | A PR labelled `waiting-merge` + `door:one-way`. (A `waiting-merge` PR without `door:one-way` is sent as "Waits for your merge (reason in the PR comment)".) |
| `BLOCKED` | Any issue or PR labelled `blocked`. |
| `STALLED` | A board item still marked `agent-in-progress` whose claim ran out an hour or more ago. |
| `BOARD IDLE` | Ready board items exist (nothing holds or blocks them), no board item has a live claim, and each ready item has been seen ready for at least 2 hours. Skipped when the claims ledger cannot be read. |
| `RESTARTER STUCK` | A ready board item showed no sign of progress over 3 scheduled restarter runs in a row (Berlin 06:00 to 22:00, every 2 hours; a run counts 20 minutes after its slot, only with no live claim anywhere and the item untouched). Usually the usage limit is not lifted or the job is paused. Any activity on the item starts the count again. Skipped when the claims ledger cannot be read. |
| `MAIN IS RED` | The latest finished run of a workflow on `main` failed. |
| `REVERTED` | A "Revert ..." PR was merged in the last 7 days. |
| Morning summary | Once a day at 08:00 Berlin time: everything still waiting, or "nothing needs you" (proof the watcher is alive). |

Berlin time: GitHub schedules in UTC, so the workflow lists 06:00 UTC (summer) and 07:00 UTC (winter); only the run that really falls on 08:00 Berlin sends the summary.

## No repeats

Each waiting item has a key, for example `needs:717`. The keys already sent are stored in one comment on the Board issue #151, written by the GitHub bot, starting with a hidden marker. A key is sent once. When the item stops needing him (label removed, PR merged) its key is dropped, so a later repeat is announced again. Deleting that comment is safe: the next run sends one "Board watch is on" message and records the current state quietly. If a send fails, nothing is recorded and the next run tries again.

The watcher also stores a small record per ready board item (since when it has been ready) as a second hidden line, `<!-- ticks:... -->`, in the same state comment. It is what lets `BOARD IDLE` wait 2 hours before speaking; a missing or damaged line just starts the wait again.

## START/SKIP check (for the scheduled restart)

`python scripts/board_start_check.py` reads the same snapshot and prints exactly one line: `START: <reason>` when a board item is ready and nobody is on it (a stalled item to resume counts as ready), `SKIP: <reason>` when a live claim exists, only a `hold` item is left, or nothing is ready, and `ERROR: cannot verify (<class>)` with exit 1 when the snapshot cannot be read (no token, GitHub error, claims ledger unreadable; the session then stops). Order of checks: live claim, ready item, hold, nothing. Token: `GITHUB_TOKEN`, else `GH_TOKEN`, else `gh auth token`; it is never printed. The watcher itself keeps reading with a lenient ledger (`gather(strict=False)`); only this check is strict. How Kenneth sets up and pauses the scheduled job, and what to do about the two new alerts: `board-restart.md`.

## One-time setup (Kenneth, about 10 minutes)

**A. Make the Telegram bot** (skip if you already have one)
1. In Telegram, search for `@BotFather` and open the chat with the blue check mark.
2. Send `/newbot`. Give it a name, then a username ending in `bot`.
3. BotFather replies with a long token (numbers, a colon, letters). Keep that chat open: you will paste the token into GitHub in step C. Do not share it with anyone, including Claude.
4. Open your new bot (the link BotFather gives) and press **Start**, then send it any message such as "hi". A bot cannot message you until you do this.

**B. Find your chat id**
1. In Telegram, search for `@userinfobot`, press Start. It replies with your numeric `Id`. That number is the chat id.

**C. Add the two secrets in GitHub**
1. Open https://github.com/Netke237/trading-assistant/settings/secrets/actions (you need to be signed in).
2. Click **New repository secret**. Name: `TELEGRAM_BOT_TOKEN`. Secret: paste the token from step A. Click **Add secret**.
3. Click **New repository secret** again. Name: `TELEGRAM_CHAT_ID`. Secret: the number from step B. Click **Add secret**.
4. The names must be exactly as written, capital letters and underscores.

**D. Test it (after this change is merged)**
1. Open https://github.com/Netke237/trading-assistant/actions/workflows/board-watch.yml
2. Click **Run workflow**. Leave "Dry run" ticked and click the green button. After about a minute open the run: the log shows what it would send. Nothing reaches Telegram yet.
3. Run it again with "Dry run" **unticked**. You get one Telegram message, "Board watch is on".
4. Run it a third time with "Dry run" unticked and "summary" ticked: you get the list of everything waiting now.
5. After that it runs by itself. If a run ever shows a red cross in the Actions tab, open it: the log says in plain words what is missing (for example "secrets not set").

Note: GitHub only runs scheduled and manually started workflows from the version on the main branch, so steps D and the schedule start working once this is merged.

## For agents

`scripts/board_notify.py` (your own status lines) and `board_watch.py` share one sender and one pair of secret names. If either secret is missing, `board_notify.py` prints a `WARNING` line and exits 0; `board_watch.py` exits 1 so the failure is visible in GitHub. Never print or log the token. Tests: `backend/tests/test_board_watch.py`, `backend/tests/test_board_notify.py`.
