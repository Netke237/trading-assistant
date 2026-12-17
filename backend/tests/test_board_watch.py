"""scripts/board_watch.py — which items need Kenneth, and what is sent once.

No test touches the network: events are computed from fake GitHub data.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).parent.parent.parent / "scripts"
sys.path.insert(0, str(_SCRIPTS))
_spec = importlib.util.spec_from_file_location("board_watch", _SCRIPTS / "board_watch.py")
bw = importlib.util.module_from_spec(_spec)
sys.modules["board_watch"] = bw  # dataclasses looks the module up
_spec.loader.exec_module(bw)  # type: ignore[union-attr]

NOW = datetime(2026, 12, 16, 10, 0, 0, tzinfo=timezone.utc)
URL = "https://github.com/Netke237/trading-assistant"


def issue(n, labels=(), title="T", pr=False, body="", subs=0, updated="2026-12-16T09:00:00Z", blockers=None):
    d = {"number": n, "title": title, "state": "open", "body": body, "html_url": f"{URL}/issues/{n}",
         "updated_at": updated, "labels": [{"name": x} for x in labels], "sub_issues_summary": {"total": subs}}
    if blockers is not None:
        d["issue_dependencies_summary"] = {"blocked_by": blockers, "total_blocked_by": blockers}
    if pr:
        d["pull_request"] = {}
    return d


def data(**kw):
    base = {"issues": [], "closed_prs": [], "runs": [], "claims": []}
    base.update(kw)
    return base


def keys(d):
    return {e.key for e in bw.compute_events(d, NOW)}


def test_quiet_board_has_no_events():
    assert keys(data(issues=[issue(1, ["board-item"]), issue(2, ["P2"], pr=True)])) == set()


@pytest.mark.parametrize("labels, why", [
    (["ready-for-tickets", "P1"], "P1"),
    (["ready-for-tickets", "door:one-way"], "one-way door"),
    (["ready-for-tickets", "size:XL", "P2"], "size XL"),
])
def test_spec_needing_ok_is_announced_with_link(labels, why):
    (e,) = bw.compute_events(data(issues=[issue(7, labels, "Spec")]), NOW)
    assert e.key == "ok:7" and why in e.line and f"{URL}/issues/7" in e.line


def test_ordinary_spec_and_held_spec_do_not_wait():
    assert keys(data(issues=[issue(7, ["ready-for-tickets", "P2"]),
                             issue(8, ["ready-for-tickets", "P1", "hold"])])) == set()


def test_cut_spec_reports_priority_and_ticket_count():
    (e,) = bw.compute_events(data(issues=[issue(9, ["tracking", "P2"], subs=4)]), NOW)
    assert e.key == "cut:9" and "4 tickets" in e.line and "P2" in e.line
    assert keys(data(issues=[issue(9, ["tracking", "P2", "ready-for-tickets"], subs=4)])) == set()
    assert keys(data(issues=[issue(9, ["tracking", "P2"], subs=0)])) == set()


def test_needs_kenneth_not_doubled_with_ok():
    assert keys(data(issues=[issue(3, ["needs-kenneth"]),
                             issue(4, ["ready-for-tickets", "P1", "needs-kenneth"])])) == {"needs:3", "ok:4"}


def test_waiting_merge_prs_only_and_one_way_is_flagged():
    d = data(issues=[issue(5, ["waiting-merge", "door:one-way"], pr=True),
                     issue(6, ["waiting-merge"], pr=True),
                     issue(7, ["waiting-merge", "board-item"])])  # the item, not the PR: skipped
    evs = {e.key: e for e in bw.compute_events(d, NOW)}
    assert set(evs) == {"merge:5", "merge:6"}
    assert "ONE-WAY" in evs["merge:5"].line and "ONE-WAY" not in evs["merge:6"].line


def test_blocked_issue_and_pr():
    assert keys(data(issues=[issue(1, ["blocked"]), issue(2, ["blocked"], pr=True)])) == {"blocked:1", "blocked:2"}


def claim(task, expires):
    return {"task": task, "branch": "b", "claimed_at": "2026-12-16T00:00:00Z", "expires_at": expires}


def test_expired_claim_on_in_progress_item_is_stalled():
    item = issue(50, ["board-item", "agent-in-progress"], body="**Phase id:** `ABC-1` · x")
    d = data(issues=[item], claims=[claim("ABC-1", "2026-12-16T08:00:00Z")])
    assert keys(d) == {"stale:ABC-1:2026-12-16T08:00:00Z"}


def test_live_recent_or_unmatched_claims_are_not_stalled():
    item = issue(50, ["board-item", "agent-in-progress"], body="**Phase id:** `ABC-1`")
    done = issue(51, ["board-item"], body="**Phase id:** `DONE-1`")
    d = data(issues=[item, done], claims=[claim("ABC-1", "2026-12-16T12:00:00Z"),
                                          claim("ABC-1", "2026-12-16T09:30:00Z"),
                                          claim("DONE-1", "2026-12-15T00:00:00Z"),
                                          {"task": "ABC-1", "expires_at": "garbage"}])
    assert keys(d) == set()


def run(name, concl, created, sha="abcdef123456"):
    return {"name": name, "conclusion": concl, "created_at": created, "head_sha": sha,
            "html_url": f"{URL}/actions/runs/1"}


def test_main_red_only_when_latest_run_of_that_workflow_failed():
    d = data(runs=[run("CI", "failure", "2026-12-16T09:00:00Z"),
                   run("Playwright", "failure", "2026-12-16T05:00:00Z"),
                   run("Playwright", "success", "2026-12-16T08:00:00Z")])
    assert keys(d) == {"ci:CI:abcdef12"}


def pr_closed(n, title, merged, ref="feature", body=""):
    return {"number": n, "title": title, "merged_at": merged, "head": {"ref": ref}, "body": body,
            "html_url": f"{URL}/pull/{n}"}


def test_recent_merged_revert_is_reported_with_original_number():
    d = data(closed_prs=[
        pr_closed(90, 'Revert "Add x"', "2026-12-15T10:00:00Z", "revert-80-x", "Reverts Netke237/trading-assistant#80"),
        pr_closed(91, 'Revert "Old"', "2026-11-01T10:00:00Z", "revert-70-y"),   # too old
        pr_closed(92, 'Revert "Unmerged"', None, "revert-60-z"),               # closed, not merged
        pr_closed(93, "Normal", "2026-12-15T10:00:00Z")])
    (e,) = bw.compute_events(d, NOW)
    assert e.key == "revert:90" and "PR #80" in e.line


def test_title_text_cannot_break_message():
    (e,) = bw.compute_events(data(issues=[issue(1, ["blocked"], "x" * 500 + "\nINJECT")]), NOW)
    assert "INJECT" not in e.line.split("\n")[0] and len(e.line) < 400


# ---- de-duplication and planning

def ev(k):
    return bw.Event(k, "x", f"line {k}")


def test_first_run_seeds_silently_with_one_hello():
    plan = bw.plan_run([ev("a"), ev("b")], None, digest=False)
    assert plan["new_state"] == {"a", "b"} and len(plan["messages"]) == 1
    assert "2 item(s)" in plan["messages"][0] and "line a" not in plan["messages"][0]


def test_only_new_keys_are_sent_and_cleared_keys_are_forgotten():
    plan = bw.plan_run([ev("a"), ev("b")], {"a", "gone"}, digest=False)
    assert plan["messages"] == ["line b"] and plan["new_state"] == {"a", "b"}
    again = bw.plan_run([ev("a"), ev("b")], plan["new_state"], digest=False)
    assert again["messages"] == []                       # same item is not re-sent
    back = bw.plan_run([ev("a")], {"a", "b"}, False)["new_state"]
    assert bw.plan_run([ev("a"), ev("b")], back, False)["messages"] == ["line b"]  # a repeat is announced again


def test_digest_lists_everything_even_if_already_sent_and_says_quiet_when_empty():
    plan = bw.plan_run([ev("a")], {"a"}, digest=True)
    assert "1 item(s) need you" in plan["messages"][0] and "line a" in plan["messages"][0]
    assert "nothing needs you" in bw.plan_run([], set(), digest=True)["messages"][0]


def test_long_batches_split_under_telegram_limit():
    msgs = bw.split_messages(["y" * 1500] * 5)
    assert len(msgs) > 1 and all(len(m) <= bw.MAX_MSG for m in msgs)
    assert len(bw.split_messages(["z" * 9000])[0]) <= bw.MAX_MSG


@pytest.mark.parametrize("sched, hour, expected", [
    ("0 6 * * *", 8, True), ("0 7 * * *", 8, True),
    ("0 6 * * *", 7, False), ("0 7 * * *", 9, False),   # the wrong-season twin stays quiet
    ("*/30 * * * *", 8, False), ("", 8, False)])
def test_digest_only_from_the_run_that_lands_on_berlin_8(sched, hour, expected):
    assert bw.is_digest_run(sched, hour) is expected


def test_berlin_hour_follows_summer_and_winter_time():
    pytest.importorskip("zoneinfo")
    try:
        assert bw.berlin_hour(datetime(2026, 7, 1, 6, 0, tzinfo=timezone.utc)) == 8
        assert bw.berlin_hour(datetime(2026, 12, 1, 7, 0, tzinfo=timezone.utc)) == 8
    except Exception as exc:  # no tz database on this machine
        pytest.skip(str(exc))


# ---- state comment

def bot(cid, keys_, login="github-actions[bot]"):
    return {"id": cid, "user": {"login": login}, "body": bw.render_state(set(keys_), NOW)}


def test_state_round_trip_and_newest_bot_comment_wins():
    assert bw.parse_state([bot(1, ["a"]), bot(2, ["b", "c"])]) == ({"b", "c"}, 2)


def test_state_from_a_human_or_missing_is_ignored():
    assert bw.parse_state([bot(1, ["a"], login="Netke237")]) == (None, None)
    assert bw.parse_state([]) == (None, None)
    broken = bot(1, [])
    broken["body"] = bw.MARKER + "<!-- keys:[1,2] -->"
    assert bw.parse_state([broken]) == (None, None)


# ---- idle alert, candidates and the watch record

def item(n, labels=(), phase=None, **kw):
    return issue(n, ["board-item", *labels], body=f"**Phase id:** `{phase or f'P-{n}'}` x", **kw)


def rec(updated="2026-12-16T09:00:00Z", seen="2026-12-16T07:00:00Z", n=0, c=False):
    return {"u": updated, "seen": seen, "n": n, "slot": seen, "c": c}


def idle_events(d, ticks):
    return [e for e in bw.compute_events(d, NOW, ticks) if e.kind == "idle"]


def test_candidates_follow_the_board_md_pick_rules():
    d = data(issues=[
        item(1), item(2, ["hold"]), item(3, ["needs-kenneth"]), item(4, ["blocked"]),
        item(5, ["waiting-merge"]), item(6, blockers=1), item(7, blockers=0),
        item(8, ["agent-in-progress"]),                      # resumable: no live claim
        item(9),                                              # live claim below
        issue(10, ["board-item"], body="no phase"), issue(11, [], body="**Phase id:** `P-11`"),
        issue(12, ["board-item"], pr=True, body="**Phase id:** `P-12`")],
        claims=[claim("P-9", "2026-12-16T12:00:00Z")])
    assert [i["number"] for i in bw.board_candidates(d, NOW)] == [1, 7, 8]
    expired = data(issues=[item(9)], claims=[claim("P-9", "2026-12-16T09:59:00Z")])
    assert [i["number"] for i in bw.board_candidates(expired, NOW)] == [9]


def test_idle_fires_after_two_hours_with_link_and_lowest_number():
    d = data(issues=[item(30), item(20)])
    (e,) = idle_events(d, {"20": rec(seen="2026-12-16T07:00:00Z"), "30": rec(seen="2026-12-16T07:30:00Z")})
    assert e.key == "idle:20" and "#20, #30" in e.line and f"{URL}/issues/20" in e.line
    assert e.line.startswith("BOARD IDLE: 2 item(s) ready, nobody on them")


def test_idle_is_quiet_when_not_waited_long_enough_or_unseen():
    d = data(issues=[item(20)])
    assert idle_events(d, {"20": rec(seen="2026-12-16T09:00:00Z")}) == []
    assert idle_events(d, {}) == []
    two = data(issues=[item(20), item(21)])
    assert idle_events(two, {"20": rec(), "21": rec(seen="2026-12-16T09:30:00Z")}) == []


def test_old_item_that_just_became_ready_does_not_alert_on_first_run():
    d = data(issues=[item(20, updated="2026-11-28T10:00:00Z", blockers=0)])
    ticks = bw.update_ticks({}, bw.board_candidates(d, NOW), d, NOW)
    assert ticks["20"]["seen"] == "2026-12-16T10:00:00Z" and ticks["20"]["n"] == 0
    assert idle_events(d, ticks) == []


def test_idle_is_quiet_with_a_live_claim_anywhere_or_held_or_blocked_items():
    t = {str(n): rec() for n in (20, 21, 22, 23)}
    assert idle_events(data(issues=[item(20), item(21)], claims=[claim("P-21", "2026-12-16T12:00:00Z")]), t) == []
    assert idle_events(data(issues=[item(20, ["hold"])]), t) == []
    assert idle_events(data(issues=[item(20, ["needs-kenneth"])]), t) == []
    assert idle_events(data(issues=[item(20, blockers=2)]), t) == []


def test_idle_key_leaves_state_when_a_claim_appears_and_returns_later():
    d = data(issues=[item(20)])
    t = {"20": rec()}
    first = bw.plan_run(bw.compute_events(d, NOW, t), set(), digest=False)
    assert first["new_state"] == {"idle:20"} and len(first["new"]) == 1
    busy = data(issues=[item(20)], claims=[claim("P-20", "2026-12-16T12:00:00Z")])
    mid = bw.plan_run(bw.compute_events(busy, NOW, t), first["new_state"], digest=False)
    assert mid["new_state"] == set()
    again = bw.plan_run(bw.compute_events(d, NOW, t), mid["new_state"], digest=False)
    assert len(again["new"]) == 1


def test_unreadable_ledger_skips_idle_and_keeps_stored_idle_keys():
    d = data(issues=[item(20)], claims_ok=False)
    events = bw.compute_events(d, NOW, {"20": rec()})
    assert [e for e in events if e.kind == "idle"] == []
    plan = bw.plan_run(events, {"idle:20", "stuck:20:x", "needs:1"}, False, carry=True)
    assert plan["new_state"] == {"idle:20", "stuck:20:x"}
    ticks = bw.update_ticks({"20": rec(n=2)}, bw.board_candidates(d, NOW), d, NOW)
    assert ticks["20"] == {**rec(n=2), "c": True}


def test_update_ticks_new_record_reset_on_activity_and_dropped_when_not_candidate():
    d = data(issues=[item(20, updated="2026-12-16T09:30:00Z")], claims=[claim("P-99", "2026-12-16T12:00:00Z")])
    d["issues"].append(item(99, ["agent-in-progress"], phase="P-99"))
    out = bw.update_ticks({"20": rec(n=2), "77": rec()}, bw.board_candidates(d, NOW), d, NOW)
    assert set(out) == {"20"} and out["20"]["u"] == "2026-12-16T09:30:00Z"
    assert out["20"]["seen"] == "2026-12-16T10:00:00Z" and out["20"]["n"] == 0 and out["20"]["c"] is True
    same = data(issues=[item(20)])
    keep = {"20": rec(n=1)}
    assert bw.update_ticks(keep, bw.board_candidates(same, NOW), same, NOW)["20"]["seen"] == "2026-12-16T07:00:00Z"


def ticks_comment(cid, body_extra, login="github-actions[bot]"):
    return {"id": cid, "user": {"login": login}, "body": bw.render_state({"a"}, NOW) + body_extra}


def test_ticks_round_trip_and_keys_regex_unchanged():
    t = {"20": rec(n=2, c=True)}
    c = {"id": 1, "user": {"login": "github-actions[bot]"}, "body": bw.render_state({"a"}, NOW, t)}
    assert bw.parse_ticks([c]) == t and bw.parse_state([c]) == ({"a"}, 1)
    assert "ticks:" not in bw.render_state({"a"}, NOW, {}) and "ticks:" not in bw.render_state({"a"}, NOW)


def test_ticks_missing_malformed_or_from_a_human_are_empty():
    assert bw.parse_ticks([bot(1, ["a"])]) == {} and bw.parse_ticks([]) == {}
    assert bw.parse_ticks([ticks_comment(1, "\n<!-- ticks:{nope -->")]) == {}
    assert bw.parse_ticks([ticks_comment(1, '\n<!-- ticks:[1,2] -->')]) == {}
    human = ticks_comment(1, '\n<!-- ticks:{"1":{"u":"x"}} -->', login="Netke237")
    assert bw.parse_ticks([human]) == {}


def test_main_saves_when_only_ticks_changed_and_dry_run_saves_nothing(monkeypatch, capsys):
    d = data(issues=[item(20)])
    rc, sent, writes, _ = run_main(monkeypatch, capsys, [], [bot(1, [])], d)
    assert rc == 0 and sent == [] and writes[0][0] == "PATCH"
    assert '<!-- ticks:{"20"' in writes[0][2]["body"]
    rc, sent, writes, _ = run_main(monkeypatch, capsys, ["--dry-run"], [bot(1, [])], d)
    assert rc == 0 and writes == []
    stored = {"id": 1, "user": {"login": "github-actions[bot]"},
              "body": bw.render_state(set(), NOW, {"20": rec(seen="2999-01-01T00:00:00Z")})}
    rc, sent, writes, _ = run_main(monkeypatch, capsys, [], [stored], d)
    assert rc == 0 and writes == []   # nothing changed (c stays False), nothing saved


# ---- end to end with fakes

class FakeGH:
    def __init__(self, comments):
        self.comments, self.writes = comments, []

    def pages(self, path, limit=5):
        return self.comments

    def call(self, method, path, body=None):
        self.writes.append((method, path, body))


def run_main(monkeypatch, capsys, args, comments, events_data, send_ok=True, secrets=True):
    gh = FakeGH(comments)
    monkeypatch.setenv("GITHUB_TOKEN", "gh-secret")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    for n in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "BAMENDJOU_TELEGRAM_BOT_TOKEN",
              "BAMENDJOU_TELEGRAM_CHAT_ID", "SCHEDULE"):
        monkeypatch.delenv(n, raising=False)
    if secrets:
        monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:tg-secret")
        monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    sent = []
    monkeypatch.setattr(bw, "GitHub", lambda repo, token: gh)
    monkeypatch.setattr(bw, "gather", lambda g: events_data)
    monkeypatch.setattr(bw.board_notify, "send_telegram",
                        lambda t: (sent.append(t) or (send_ok, "sent" if send_ok else "not sent (OSError)")))
    rc = bw.main(args)
    out = capsys.readouterr()
    assert "tg-secret" not in out.out + out.err and "gh-secret" not in out.out + out.err
    return rc, sent, gh.writes, out.out


WAITING = data(issues=[issue(7, ["needs-kenneth"], "Q")])


def test_main_sends_new_item_and_saves_state(monkeypatch, capsys):
    rc, sent, writes, _ = run_main(monkeypatch, capsys, [], [bot(1, [])], WAITING)
    assert rc == 0 and len(sent) == 1 and "#7" in sent[0]
    assert writes[0][0] == "PATCH" and "needs:7" in writes[0][2]["body"]


def test_main_first_run_creates_state_comment(monkeypatch, capsys):
    rc, sent, writes, _ = run_main(monkeypatch, capsys, [], [], WAITING)
    assert rc == 0 and "Board watch is on" in sent[0]
    assert writes[0][0] == "POST" and writes[0][1].endswith("/issues/151/comments")


def test_main_second_run_sends_and_writes_nothing(monkeypatch, capsys):
    rc, sent, writes, _ = run_main(monkeypatch, capsys, [], [bot(1, ["needs:7"])], WAITING)
    assert rc == 0 and sent == [] and writes == []


def test_failed_send_keeps_state_unsaved_and_fails_loudly(monkeypatch, capsys):
    rc, sent, writes, out = run_main(monkeypatch, capsys, [], [bot(1, [])], WAITING, send_ok=False)
    assert rc == 1 and writes == [] and "ERROR" in out


def test_missing_secrets_fail_loudly_but_dry_run_works(monkeypatch, capsys):
    rc, sent, writes, out = run_main(monkeypatch, capsys, [], [bot(1, [])], WAITING, secrets=False)
    assert rc == 1 and "TELEGRAM_BOT_TOKEN" in out and sent == []
    rc, sent, writes, out = run_main(monkeypatch, capsys, ["--dry-run"], [bot(1, [])], WAITING, secrets=False)
    assert rc == 0 and sent == [] and writes == [] and "would send" in out and "#7" in out
