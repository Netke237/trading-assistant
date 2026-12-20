# INDEX-LISTS-AUTO-UPDATE: keep the index lists current automatically

Date: 2026-12-11. Status: round 1 found 6 gate findings (F1 read validation, F2 per-item two-sightings, F3 apply without volume/ingestion, F4 writers outside the lock, F5 sectors lost, F6 ingestion from a thread). Round 2 found 2 more (R2-1 stale lock on Windows, R2-2 known sector overwritten by Unknown). Round 3 (independent `gate-auditor`, fixes only): **clean, 0 gate findings**. Plan approved for tickets, subject to the open point in section 4.

Build notes from round 3 (not gate findings, to be honoured in the tickets):
- T3: the lock is taken non-blocking (`msvcrt.LK_NBLCK` / `LOCK_EX|LOCK_NB`) so an API call answers 409 at once; the byte lock is released at the same offset it was taken; holder text is written outside the locked byte or skipped; only the pipeline entry point takes the lock, not the shared volume function.
- T2: membership backup names cannot match `sp500.csv.bak` in the "keep newest 14" glob; same-second names get a suffix. `state.json` records a scheduled run's time even when it failed; a successful Apply clears the stored candidate. Preview's id and fetched lists are kept in `state.json` under the lock.
- Known, accepted: a sector-only change on an unchanged member set is written in one run (bounded by rule 1's mapping check).

## 1. Request (Kenneth)

- A job keeps the stock list and the sectors/industries current.
- It runs just before the volume update, so new members get a volume in the same run.
- Flexible schedule; Central European and US Eastern time handled without editing the schedule at clock changes.
- Works together with the manual mode.
- Update anything else that sensibly belongs in the same change.

## 2. Verified current state (origin/main 09b54994)

| Fact | Evidence |
|---|---|
| Nothing adds or removes list members | Only writers of `sp500.csv`: `services/sp500_update_service.py` (nightly + "Run now", volume only) and `scripts/update_sp500_liquidity.py` (manual, volume + Unknown sectors). Neither changes the set of symbols. No other branch, open PR, issue or Windows task does. |
| Sectors were filled once, by hand | `scripts/fill_sectors.py` writes `sector_overrides.csv` (as_of 2026-10-09). No scheduler calls it. |
| Industries are not stored | No `industry` column in any list file. |
| 308 of 517 rows have sector `Unknown` | `sp500.csv`; `sector_map` falls back to `sector_overrides.csv`. |
| NDX100 and DOW30 are Python constants | `data/universe_presets.py`, comment "as of 2025-Q1". |
| Step 2 member counts are typed into the UI | `screener/step-2-universe/page.tsx` lines 228-230: 503 / 100 / 30. |
| The volume writer drops unknown columns | Both writers use `fieldnames = ["symbol","sector","liquidity"]`. |
| The nightly job rewrites a Git-tracked file | `git status` shows `sp500.csv` modified; this can make the backend Update script's fast-forward refuse. |
| Schedules ignore the operator time zone setting | Every cron job is built as `CronTrigger(hour=..)` without `timezone=`. Tested with APScheduler 3.11.3: a scheduler set to Asia/Tokyo fires such a job at 04:00 **Europe/Berlin** (the PC's zone). Works today only because both are Berlin. |
| `beautifulsoup4` is not pinned | Present only as a dependency of yfinance. |

Drift measured on 2026-12-11 against Wikipedia (`table id="constituents"` on all three pages):

| List | Ours | Live | To remove | To add |
|---|---|---|---|---|
| S&P 500 (`List_of_S%26P_500_companies`: Symbol, Security, GICS Sector, GICS Sub-Industry) | 517 | 503 | 72 | 58 |
| Nasdaq-100 (`List_of_NASDAQ-100_companies`: Ticker, Company, ICB Industry, ICB Subsector) | 101 | 101 | 28 | 28 |
| Dow 30 (`List_of_Dow_Jones_Industrial_Average_companies`: Symbol, Company, Sector) | 30 | 30 | 4 (DOW, INTC, VZ, WBA) | 4 (GOOGL, AMZN, NVDA, SHW) |

`ANSS` is in our lists but the ticker now trades as an unrelated inverse ETF.

## 3. Design

### 3.1 One loader, runtime files outside Git

- New `app/data/index_lists.py`: the only code that reads or writes the three lists.
- Runtime files: `backend/data/index_lists/{sp500,ndx100,dow30}.csv` (git-ignored).
- Committed seeds: `app/data/sp500.csv` (unchanged location), new `app/data/ndx100.csv`, `app/data/dow30.csv`.
- Read rule: runtime file if it exists and passes **read validation**, else the seed. A bad runtime file is logged as an error, never silently half-read.
- Read validation is structural only: `symbol` column present, every ticker matches the ticker pattern, no duplicates, at least a loose floor of rows (S&P 400, Nasdaq 80, Dow 25). The exact row-count ranges of 3.3 rule 1 apply **only to fetched pages**. Today's 517-row file must load.
- Columns: `symbol,sector,liquidity,name,industry`. `liquidity` is empty for ndx100/dow30.
- First start: the runtime `sp500.csv` is copied from the current file, so today's volumes are kept.
- All readers move to the loader: `universe_presets`, `sector_map` (including its mtime cache), `routers/sectors.py` (counts cache), `strategy_basket`, `sp500_update_service`, `update_sp500_liquidity.py`, `fill_sectors.py`, `export_tuning_bars.py` (its file list used for code/universe identity must name the file actually read), `verdict_files.py` exclusions.
- `NDX100` / `DOW30` stop being constants; every importer (including `horizon_tuning/basket.py`) calls the loader at use time.
- **Sector resolution.** `sector_map` reads, first non-`Unknown` value wins: sp500, ndx100, dow30, `retired.csv`, `sector_overrides.csv`. All of them are part of its mtime check.
- **Removed symbols keep their sector.** Before a symbol is dropped from a list, its row is written to the runtime `retired.csv` (`symbol,sector,industry,removed_on`) if it has a known sector. A symbol that returns to a list is read from the list again (list files come first). `retired.csv` never adds anything to a scan universe.

### 3.2 Membership refresh (new `services/index_membership_service.py`)

- Fetch the three pages, parse `table#constituents` (reusing the parser approach in `fill_sectors.py`), normalise tickers to the dot spelling (`BRK.B`).
- Sector: S&P from GICS Sector via `sector_names.NORMALIZE`. Nasdaq/Dow members that are also in the S&P take the S&P sector and industry. Others: existing `sector_overrides.csv`, then yfinance.
- **A known value is never overwritten by nothing.** For a surviving symbol, whenever a source gives no sector, industry or name, the value already stored is kept. `Unknown` is written only for a symbol that has never had a sector. yfinance is asked only for symbols whose stored sector is `Unknown` (and not for symbols the S&P page or the overrides already resolve), so a good value is never re-queried. Test: yfinance fails on night 2 and the night-1 sector survives.
- Industry: S&P GICS Sub-Industry; Nasdaq-only names get ICB Subsector.
- `liquidity` of a surviving symbol is carried over.
- Renames need no special logic: old ticker leaves, new ticker arrives.

### 3.3 Safety rules (per list, each list all-or-nothing)

1. Reject the fetch if: HTTP error; table or required column missing; any ticker fails `^[A-Z]{1,5}(\.[A-Z])?$`; duplicates; row count outside S&P 495-510, Nasdaq 98-105, Dow exactly 30; any S&P sector unmapped.
2. Change limit per run (adds + removes): S&P 20, Nasdaq 12, Dow 4. Over the limit: nothing is written, the change is **held** for manual approval.
3. Two sightings, on the **whole list**. A scheduled run writes a membership change only when the complete fetched member set is identical to the member set recorded as "candidate" by an earlier **scheduled** run at least 12 hours old. Otherwise it records the fetched set as the new candidate with its time (an identical set keeps its first time) and writes nothing. Any scheduled run that fetches a set different from the stored candidate replaces the candidate, **including a run whose set equals the current list** (a revert), so a vandalised set seen on day 1 and again on day 3 across a revert does not count as two sightings. The candidate and the time of the last scheduled run are stored in `backend/data/index_lists/state.json`. Single adds or removes are never applied on their own. Preview and manual runs neither read nor replace the candidate.
4. The list about to be written is validated again with rule 1.
5. Backup before every membership write, named with a timestamp to the second, keep the newest 14 membership backups. The volume step keeps today's single `.bak` and never overwrites a membership backup. Atomic write (temp file + `os.replace`, with a short retry because Windows refuses to replace a file a reader has open).
6. Rejected, held or waiting for a second sighting means the old list stays in force. Rejected and held are reported to the user.

When the member set is unchanged, sector, industry and name updates are written directly (rules 1, 4, 5 apply).

The first run exceeds every limit (130 / 56 / 8 changes), so it is expected to be held and approved by hand once.

### 3.4 One pipeline, one schedule

`Run` = membership -> volume -> follow-up.

1. Membership (3.2). Skipped if switched off.
2. Volume: today's logic over the resulting S&P list. After the download it **re-reads the list and merges only the `liquidity` column** by symbol, preserving all other columns and the current set of rows. Runs even if step 1 failed or was held.
3. Follow-up for newly added symbols: start price-history ingestion (the configured history length, as the nightly run; scan exclusions applied, counted against the nightly Tiingo share) and a fundamentals prefetch. If an ingestion is already running, the next nightly run picks them up.

Ordering is guaranteed by the pipeline, not by two clock times. `in_progress` on `/api/data/sp500/status` stays true for steps 1-2, so the local restart guard keeps working.

**One writer at a time.** Run, Apply, the new CLI and the old volume script all take the same cross-process lock for the whole read-fetch-write. The lock is an **operating-system file lock that is released when the process ends**, not a process-id file: `msvcrt.locking` on Windows, `fcntl.flock` on POSIX, on `backend/data/index_lists/.lock`. A killed backend (the start script force-kills it on every restart) therefore never leaves a stale lock, and no process-id check is needed (`os.kill(pid, 0)` is never used: on Windows it sends a Ctrl+C event). The file may contain the holder's process id and start time for the message only. In the API a busy lock answers 409; a scheduled run records "skipped, lock busy" in the report; a script exits non-zero with a message. Test: a lock held by a subprocess that is then killed can be taken at once.

**Handing ingestion to the app.** The pipeline runs in a plain thread, but `start_ingestion_task` needs the app's event loop. The route and the scheduler pass the running loop into the run; the thread uses `asyncio.run_coroutine_threadsafe` on it with a small coroutine that enters `caller("nightly")` and calls `start_ingestion_task`. It never calls `asyncio.run` for this. A failure to start is recorded in the report and does not fail steps 1-2. The CLI has no app loop: it skips the follow-up and prints that the next nightly ingestion will load the new symbols.

### 3.5 Held and removed symbols keep their data

Removing a symbol from a list never deletes bars, positions, watches or alerts. `nightly_universe()` already keeps every stored symbol that has an Alpaca row or history-state row. It additionally includes every symbol with an open portfolio position, watchlist entry, strategy watch or alert rule, so a held stock whose bars came only from another provider also keeps getting prices.

### 3.6 Schedule and time zones

- `sp500_schedule.yaml` gains `days_of_week` (default all days), `timezone` (`Europe/Berlin`, `America/New_York`, or absent = operator setting) and `membership_enabled` (default true). An existing `{enabled,time}` file behaves as before.
- The job is built with `CronTrigger(..., timezone=<zone>)`. Named zones switch CET/CEST and EST/EDT by themselves; nothing needs editing at clock changes.
- Europe and the US change clocks on different weekends; picking the zone decides which clock the time follows.
- Tested: a 02:00-02:59 time can fire twice on the autumn change night. The pipeline refuses a second **scheduled** run within 6 hours of the last scheduled run (stored in `state.json`); Run now, Apply and the CLI do not count and are not refused by it. The default time of this section in Settings becomes 04:00 (today the component passes `16:30`; a saved time is not changed).
- Settings shows the next run in both Berlin and New York time.
- The same missing-`timezone=` bug is fixed in the ingestion, EDGAR, tuning and scan schedulers (they keep using the operator zone; no behaviour change on this PC).

### 3.7 Manual mode

| Action | UI (Settings) | API | Effect |
|---|---|---|---|
| Run now | existing button | `POST /api/data/sp500/update` | Full pipeline. Same safety limits; rule 3 (two sightings) is skipped because a person asked. |
| Preview | new | `POST /api/data/index-lists/preview` | Fetches and shows adds/removes. Writes no list. Returns a preview id, which records the fetched lists and a hash of each current member set. |
| Apply held changes | new, behind a confirm dialog | `POST /api/data/index-lists/apply` with preview id | Runs the **same pipeline** with step 1 replaced by the previewed membership (change limit and rule 3 skipped, rules 1, 4, 5 kept), then volume, then follow-up for the added symbols. `liquidity` of surviving symbols is taken from the file as it is at apply time. Refused if the id is unknown, older than 24 hours, or a current member set no longer matches its hash. |
| Command line | | `python backend/scripts/update_index_lists.py [--dry-run] [--force]` | Same service and lock; `--force` skips the change limit and rule 3. Runs membership and volume, not the follow-up. |

The existing volume script keeps working: it uses the same liquidity-only merge (it no longer strips `name` and `industry`) and the same lock, which it holds for the minutes it needs. New endpoints are not exposed to the phone app (existing guard stays read-only).

### 3.8 Reporting

- Last run result (time, per list: applied / held / rejected, added, removed, reason) is saved to a file, so it survives restarts, and shown in Settings.
- A notification goes through the existing `notify_enabled_channels` when a list changed, was held or was rejected. Silent otherwise. The same held change or the same rejection reason is notified once, not on every run.

### 3.9 Also in this change

- Step 2 universe cards show member counts from the backend instead of typed numbers.
- Company-name lookup falls back to the list's `name` when `KNOWN_NAMES` has none.
- Settings text for this section rewritten ("Index lists and volume").
- Pin `beautifulsoup4` in `requirements.txt`.
- Update `docs/architecture.md`.
- Housekeeping T1 must do: add `backend/data/index_lists/` to `.gitignore`; regenerate `config/verdict_files.lock.json` (`python backend/scripts/verdict_files.py`) and add `ndx100.csv`, `dow30.csv` and the runtime paths to `EXCLUDED_DATA` there, so the lock-regeneration test passes.

Not in this change: showing industry in screener screens; historical (point-in-time) membership.

## 4. Open point needing Kenneth

Wikipedia answered **HTTP 403** to a client that identified itself only generically. Its policy asks automated clients to give a contact. `fill_sectors.py` already sends `bamendjou-trading-assistant/1.0 (<GitHub repo URL>)`. Proposal: reuse that string, overridable in `settings.yaml`. It reveals the GitHub account name to Wikipedia once a day. T2 starts with a live check that this header is accepted; if not, stop and ask.

## 5. Build order (tickets)

| # | Ticket | Key tests |
|---|---|---|
| T1 | Loader, runtime files, seeds, move all readers, sector resolution, `retired.csv` | today's 517-row file loads as the runtime file; seed fallback; corrupt runtime file; sector universes and counts unchanged for the same data; a removed symbol (e.g. CAG) keeps its sector; a Nasdaq-only member has its sector |
| T2 | Membership service + safety rules | saved-page fixtures for all three; each rejection rule; change limit; two sightings (two different Dow changes never produce 29 or 31 members; a Preview does not reset the candidate); carry-over of liquidity |
| T3 | Pipeline, writer lock, follow-up ingestion, held-symbol coverage, report, notification | order membership -> volume; volume runs after a membership failure; second writer refused; a membership write during the volume download survives it; ingestion starts from a real thread with the app loop running; position in a removed symbol stays in nightly universe |
| T4 | Schedule fields, explicit time zones in all schedulers | next-fire times across both 2027 clock changes for both zones; old yaml still loads; non-Berlin operator zone honoured |
| T5 | API + Settings UI + CLI + Step 2 counts | preview writes no list; apply refuses a stale id; apply gives added symbols a volume and starts their ingestion; typecheck and Jest |

## 6. Effects and rollback

- After the first apply, scans cover a different set of stocks: 58 new S&P names have no stored history until the follow-up ingestion finishes.
- Existing tuning and confidence evidence was measured on the old lists; it is not recalculated by this change. Frozen runs keep their own recorded universe.
- Rollback: restore a dated backup, or delete `backend/data/index_lists/` to return to the committed seeds; or switch `membership_enabled` off.
- Merge: this sends notifications and changes what is scanned and ingested, so it is labelled for Kenneth to merge.
