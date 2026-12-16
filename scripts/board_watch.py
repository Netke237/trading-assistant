#!/usr/bin/env python3
"""The Board watcher: messages Kenneth on Telegram only when something needs him.

Run by `.github/workflows/board-watch.yml` every 30 minutes (and once each
morning as a digest). It reads issues, pull requests, CI runs and the claims
ledger with the read-only GitHub token, works out which items need Kenneth, and
sends the NEW ones to Telegram, each with a direct link.

    python3 scripts/board_watch.py            # normal run (needs the env below)
    python3 scripts/board_watch.py --dry-run  # print what would be sent, send and save nothing
    python3 scripts/board_watch.py --digest   # also list everything still waiting

Environment: GITHUB_TOKEN, GITHUB_REPOSITORY (set by Actions), TELEGRAM_BOT_TOKEN,
TELEGRAM_CHAT_ID (repository secrets), optional SCHEDULE (the cron string that
started the run, used to recognise the morning digest).

De-duplication. Every item that needs Kenneth has a stable key (`ok:812`,
`ci:Tests:ab12cd34`, ...). The set of keys already announced is kept in ONE
comment on the Board issue (#151), starting with a hidden marker and written by
the bot account only (a comment pasted by anyone else is ignored). A key is
sent once; it leaves the set when the item stops needing Kenneth, so a later
repeat is announced again. With no state comment (first run, or someone deleted
it) the run records the current situation silently and sends one hello line,
so it never floods Kenneth with old items; the morning digest lists them.
Keys are saved only after the Telegram send worked, so a failed send is retried
on the next run.

Standard library only. The Telegram token never appears in output.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board_notify  # noqa: E402  (shared Telegram sender)

API = "https://api.github.com"
BOARD_ISSUE = 151
MARKER = "<!-- board-watch-state -->"
BOT_LOGIN = "github-actions[bot]"
# 08:00 Berlin is 06:00 UTC in summer (CEST) and 07:00 UTC in winter (CET).
# The workflow fires both; only the one that lands on Berlin hour 8 is the digest.
DIGEST_CRONS = {"0 6 * * *", "0 7 * * *"}
MAX_MSG = 3900  # under Telegram's 4096, leaving room for a link line
REVERT_WINDOW = timedelta(days=7)
STALE_AFTER = timedelta(hours=1)  # a claim expired this long ago, item still "in progress"


@dataclass(frozen=True)
class Event:
    key: str
    kind: str
    line: str


# --------------------------------------------------------------------- pure logic

def names(item: dict) -> set[str]:
    return {lab["name"] for lab in item.get("labels", [])}


def short(title: str, limit: int = 90) -> str:
    title = " ".join(str(title).split())
    return title if len(title) <= limit else title[: limit - 1] + "…"


def url_of(item: dict) -> str:
    return item["html_url"]


def parse_ts(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def phase_id(body: str | None) -> str | None:
    m = re.search(r"\*\*Phase id:\*\*\s*`?([A-Za-z0-9_.-]+)", body or "")
    return m.group(1) if m else None


def compute_events(data: dict, now: datetime) -> list[Event]:
    """Everything that needs Kenneth right now. Pure: no network, no clock reads."""
    events: list[Event] = []
    issues = [i for i in data["issues"] if i.get("state", "open") == "open"]
    prs = [i for i in issues if "pull_request" in i]
    plain = [i for i in issues if "pull_request" not in i]

    # A spec waiting for his ok before tickets are cut (decision 2026-12-09, three exceptions).
    ok_numbers: set[int] = set()
    for i in plain:
        labs = names(i)
        if "ready-for-tickets" not in labs or "hold" in labs:
            continue
        why = [w for w, hit in (("P1", "P1" in labs), ("one-way door", "door:one-way" in labs),
                                ("size XL", "size:XL" in labs)) if hit]
        if why:
            ok_numbers.add(i["number"])
            events.append(Event(f"ok:{i['number']}", "ok",
                                f"WAITING FOR YOUR OK ({', '.join(why)}): spec #{i['number']} "
                                f"{short(i['title'])}\nNo tickets are cut until you say go.\n{url_of(i)}"))

    # A spec just cut into tickets, with its proposed priority (silence = go).
    for i in plain:
        labs = names(i)
        total = (i.get("sub_issues_summary") or {}).get("total", 0)
        prio = next((p for p in ("P1", "P2", "P3") if p in labs), None)
        if ("tracking" in labs and "ready-for-tickets" not in labs and "hold" not in labs
                and total > 0 and prio):
            events.append(Event(f"cut:{i['number']}", "cut",
                                f"Spec #{i['number']} cut into {total} tickets, proposed {prio}: "
                                f"{short(i['title'])}\nSilence means go. To overrule, change the "
                                f"priority label or add 'hold'.\n{url_of(i)}"))

    for i in issues:
        labs = names(i)
        kind = "PR" if "pull_request" in i else "issue"
        if "needs-kenneth" in labs and i["number"] not in ok_numbers:
            events.append(Event(f"needs:{i['number']}", "needs",
                                f"NEEDS YOU: {kind} #{i['number']} {short(i['title'])}\n{url_of(i)}"))
        if "blocked" in labs:
            events.append(Event(f"blocked:{i['number']}", "blocked",
                                f"BLOCKED: {kind} #{i['number']} {short(i['title'])}\n{url_of(i)}"))

    for p in prs:
        labs = names(p)
        if "waiting-merge" not in labs:
            continue
        if "door:one-way" in labs:
            lead = "ONE-WAY DOOR, waits for your merge"
        else:
            lead = "Waits for your merge (a self-merge condition failed)"
        events.append(Event(f"merge:{p['number']}", "merge",
                            f"{lead}: PR #{p['number']} {short(p['title'])}\n{url_of(p)}"))

    # Claims that expired while the board item is still marked "in progress".
    in_progress = {phase_id(i.get("body")): i for i in plain
                   if {"board-item", "agent-in-progress"} <= names(i)}
    for c in data.get("claims", []):
        item = in_progress.get(c.get("task"))
        try:
            expired = parse_ts(c["expires_at"])
        except (KeyError, ValueError):
            continue
        if item and now - expired >= STALE_AFTER:
            events.append(Event(f"stale:{c['task']}:{c['expires_at']}", "stale",
                                f"STALLED: {c['task']} (#{item['number']}) has had no sign of life "
                                f"since its claim ran out at {c['expires_at']}\n{url_of(item)}"))

    # Failing tests on main: latest finished run of each workflow.
    latest: dict[str, dict] = {}
    for r in sorted(data.get("runs", []), key=lambda r: r["created_at"], reverse=True):
        latest.setdefault(r["name"], r)
    for name, r in sorted(latest.items()):
        if r.get("conclusion") == "failure":
            sha = r["head_sha"][:8]
            events.append(Event(f"ci:{name}:{sha}", "ci",
                                f"MAIN IS RED: '{name}' failed on {sha}\n{r['html_url']}"))

    # A merged revert: a merged PR got undone.
    for p in data.get("closed_prs", []):
        merged = p.get("merged_at")
        title = p.get("title", "")
        ref = (p.get("head") or {}).get("ref", "")
        if not merged or now - parse_ts(merged) > REVERT_WINDOW:
            continue
        if not (title.startswith("Revert ") or ref.startswith("revert-")):
            continue
        m = re.search(r"#(\d+)", (p.get("body") or "") + " " + title)
        what = f"PR #{m.group(1)}" if m else "a merged PR"
        events.append(Event(f"revert:{p['number']}", "revert",
                            f"REVERTED: {what} was undone by PR #{p['number']}\n{p['html_url']}"))

    return events


def split_messages(lines: list[str], limit: int = MAX_MSG) -> list[str]:
    """Pack event lines into as few messages as fit; one oversized line is cut."""
    out: list[str] = []
    cur = ""
    for line in lines:
        line = line if len(line) <= limit else line[: limit - 1] + "…"
        if cur and len(cur) + 2 + len(line) > limit:
            out.append(cur)
            cur = line
        else:
            cur = f"{cur}\n\n{line}" if cur else line
    if cur:
        out.append(cur)
    return out


def plan_run(events: list[Event], state: set[str] | None, digest: bool) -> dict:
    """Decide what to send and which keys to remember.

    state=None means "no state comment": seed silently and say hello.
    Returns {"messages": [...], "new_state": set, "new": [Event]}.
    """
    active = {e.key for e in events}
    if state is None:
        hello = ("Board watch is on. From now on you get a message here only when something "
                 f"needs you. {len(events)} item(s) are waiting right now; the 08:00 summary lists them.")
        return {"messages": [hello], "new_state": active, "new": []}
    new = [e for e in events if e.key not in state]
    lines = [e.line for e in new]
    if digest:
        head = (f"Morning summary: {len(events)} item(s) need you." if events
                else "Morning summary: nothing needs you. Board watch is running.")
        rest = [e.line for e in events]
        return {"messages": split_messages([head, *rest]), "new_state": active, "new": new}
    return {"messages": split_messages(lines), "new_state": active, "new": new}


def is_digest_run(schedule: str, berlin_hour: int) -> bool:
    return schedule.strip() in DIGEST_CRONS and berlin_hour == 8


def render_state(keys: set[str], now: datetime) -> str:
    return (f"{MARKER}\n[board-watch] State, do not edit. Delete this comment to make the watcher "
            f"start fresh (it will then send one hello and stay quiet about what already exists).\n"
            f"Updated {now.strftime('%Y-%m-%dT%H:%M:%SZ')}\n<!-- keys:{json.dumps(sorted(keys))} -->")


def parse_state(comments: list[dict]) -> tuple[set[str] | None, int | None]:
    """(keys, comment id) from the newest bot-written state comment; (None, None) if none."""
    for c in sorted(comments, key=lambda c: c.get("id", 0), reverse=True):
        if (c.get("user") or {}).get("login") != BOT_LOGIN or MARKER not in (c.get("body") or ""):
            continue
        m = re.search(r"<!-- keys:(\[.*?\]) -->", c["body"], re.S)
        if not m:
            continue
        try:
            keys = json.loads(m.group(1))
        except ValueError:
            continue
        if isinstance(keys, list) and all(isinstance(k, str) for k in keys):
            return set(keys), c["id"]
    return None, None


# ------------------------------------------------------------------------ network

class GitHub:
    def __init__(self, repo: str, token: str):
        self.repo, self.token = repo, token

    def call(self, method: str, path: str, body: dict | None = None):
        req = urllib.request.Request(
            f"{API}/repos/{self.repo}{path}", method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "board-watch"})
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 (fixed https host)
            return json.load(resp)

    def pages(self, path: str, limit: int = 5) -> list:
        sep = "&" if "?" in path else "?"
        out: list = []
        for n in range(1, limit + 1):
            chunk = self.call("GET", f"{path}{sep}per_page=100&page={n}")
            out += chunk
            if len(chunk) < 100:
                break
        return out


def gather(gh: GitHub) -> dict:
    issues = gh.pages("/issues?state=open")
    closed = gh.call("GET", "/pulls?state=closed&sort=updated&direction=desc&per_page=30")
    runs = gh.call("GET", "/actions/runs?branch=main&status=completed&per_page=40")["workflow_runs"]
    try:
        raw = gh.call("GET", "/contents/claims.json?ref=claims")
        claims = json.loads(base64.b64decode(raw["content"]))["claims"]
    except (urllib.error.HTTPError, ValueError, KeyError) as exc:
        print(f"[board-watch] WARNING: claims ledger not read ({type(exc).__name__}); "
              "stalled-claim alerts skipped this run")
        claims = []
    runs = [r for r in runs if r["name"] != "Board watch"]
    return {"issues": issues, "closed_prs": closed, "runs": runs, "claims": claims}


def berlin_hour(now: datetime) -> int:
    from zoneinfo import ZoneInfo
    return now.astimezone(ZoneInfo("Europe/Berlin")).hour


def save_state(gh: GitHub, keys: set[str], comment_id: int | None, now: datetime) -> None:
    body = {"body": render_state(keys, now)}
    if comment_id:
        gh.call("PATCH", f"/issues/comments/{comment_id}", body)
    else:
        gh.call("POST", f"/issues/{BOARD_ISSUE}/comments", body)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true", help="print only; send and save nothing")
    ap.add_argument("--digest", action="store_true", help="force the morning summary")
    args = ap.parse_args(argv)

    token = os.getenv("GITHUB_TOKEN", "")
    repo = os.getenv("GITHUB_REPOSITORY", "")
    if not token or not repo:
        print("[board-watch] ERROR: GITHUB_TOKEN / GITHUB_REPOSITORY missing")
        return 1
    tg_token, tg_chat = board_notify.credentials()
    if not args.dry_run and not (tg_token and tg_chat):
        print("[board-watch] ERROR: the GitHub secrets TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are "
              "not set, so nothing can be sent. See docs/agents/board-watch.md.")
        return 1

    now = datetime.now(timezone.utc).replace(microsecond=0)
    gh = GitHub(repo, token)
    try:
        data = gather(gh)
        state, comment_id = parse_state(gh.pages(f"/issues/{BOARD_ISSUE}/comments"))
    except Exception as exc:  # never print the URL or headers
        print(f"[board-watch] ERROR: could not read GitHub ({type(exc).__name__})")
        return 1

    digest = args.digest or is_digest_run(os.getenv("SCHEDULE", ""), berlin_hour(now))
    events = compute_events(data, now)
    plan = plan_run(events, state, digest)
    print(f"[board-watch] {len(events)} waiting, {len(plan['new'])} new, "
          f"{len(plan['messages'])} message(s), digest={digest}, first_run={state is None}")

    if args.dry_run:
        for m in plan["messages"]:
            print("--- would send ---\n" + m)
        return 0

    for m in plan["messages"]:
        ok, reason = board_notify.send_telegram(m)
        if not ok:
            print(f"[board-watch] ERROR: Telegram {reason}; state not saved, will retry next run")
            return 1
    try:
        if plan["new_state"] != state:
            save_state(gh, plan["new_state"], comment_id, now)
    except Exception as exc:
        print(f"[board-watch] ERROR: state not saved ({type(exc).__name__}); "
              "the same items may be sent again next run")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
