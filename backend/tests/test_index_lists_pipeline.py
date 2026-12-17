"""INDEX-LISTS-AUTO-UPDATE T3: the Run pipeline (plan 3.4, 3.8): membership -> volume -> follow-up.

Real files in a temp directory, the real writer lock, a real worker thread and (where it matters) a
real running event loop. Only the network edges are replaced: the Wikipedia fetch (through
``index_membership_service.refresh``), the yfinance volume download and the ingestion body.
"""
from __future__ import annotations

import asyncio
import csv
import inspect
import json
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from app.data import index_lists, tiingo_budget, universe_exclusions
from app.data.index_lists_lock import LockBusy, WriterLock
from app.services import fundamentals_store, index_lists_pipeline as pipeline
from app.services import index_membership_service as ims
from app.services import ingestion_job as job
from app.services import sp500_update_service as svc

T0 = datetime(2026, 12, 14, 4, 0, tzinfo=timezone.utc)


def _write_csv(path, rows, fields=("symbol", "sector", "liquidity", "name", "industry")):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(fields), lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})


def _read_csv(path):
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


ROWS = [
    {"symbol": "AAPL", "sector": "Technology", "liquidity": "500.0", "name": "Apple Inc", "industry": "Hardware"},
    {"symbol": "MSFT", "sector": "Technology", "liquidity": "480.0", "name": "Microsoft", "industry": "Software"},
    {"symbol": "KO", "sector": "Consumer Staples", "liquidity": "120.0", "name": "Coca-Cola", "industry": "Drinks"},
]


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    seed = tmp_path / "seed"
    runtime = tmp_path / "runtime"
    monkeypatch.setattr(index_lists, "SEED_DIR", seed)
    monkeypatch.setattr(index_lists, "RUNTIME_DIR", runtime)
    monkeypatch.setattr(index_lists, "FLOORS", {n: 1 for n in index_lists.LIST_NAMES})
    _write_csv(seed / "sp500.csv", ROWS)
    with svc._lock:
        svc._state.update({"status": "idle", "last_updated": None, "symbols_updated": 0,
                           "error": None, "in_progress": False})
    monkeypatch.setattr(fundamentals_store, "prefetch_universe", lambda symbols, *a, **k: None)
    monkeypatch.setattr(job, "_state", dict(job._state))
    monkeypatch.setattr(job, "_task", None)
    monkeypatch.setattr(universe_exclusions, "load_exclusions", lambda *a, **k: {})
    async def no_channels(subject, plain, html):
        return False
    monkeypatch.setattr(pipeline, "_default_notify", no_channels)      # never reach a real channel
    calls: list[str] = []
    monkeypatch.setattr(svc, "_fetch_liquidity",
                        lambda symbols: calls.append("volume") or {s: 111.0 for s in symbols})
    monkeypatch.setattr(ims, "refresh", lambda mode, **kw: calls.append("membership") or _result(mode))
    return {"calls": calls, "runtime": runtime}


def _result(mode="manual", **lists):
    return ims.MembershipResult(mode=mode, ran_at=T0.isoformat(),
                                lists={"sp500": ims.ListOutcome("unchanged"), **lists})


def _state():
    return json.loads((index_lists.RUNTIME_DIR / "state.json").read_text(encoding="utf-8"))


def _wait_idle(timeout=10.0):
    end = time.monotonic() + timeout
    while svc.get_update_state()["in_progress"]:
        assert time.monotonic() < end, "pipeline thread did not finish"
        time.sleep(0.01)


async def _wait_idle_async(timeout=10.0):
    end = time.monotonic() + timeout
    while svc.get_update_state()["in_progress"]:
        assert time.monotonic() < end, "pipeline thread did not finish"
        await asyncio.sleep(0.01)


# ── order ────────────────────────────────────────────────────────────────────

def test_membership_runs_before_volume(env):
    pipeline.run_pipeline("manual", now=T0)
    assert env["calls"] == ["membership", "volume"]


def test_volume_still_runs_after_a_membership_failure_and_the_failure_is_reported(env, monkeypatch):
    def boom(mode, **kw):
        env["calls"].append("membership")
        raise RuntimeError("wikipedia down")
    monkeypatch.setattr(ims, "refresh", boom)
    report = pipeline.run_pipeline("manual", now=T0)
    assert env["calls"] == ["membership", "volume"]
    assert "wikipedia down" in report["membership"]["error"]
    assert report["volume"]["status"] == "done"
    assert {r["symbol"]: r["liquidity"] for r in _read_csv(index_lists.runtime_path("sp500"))}["AAPL"] == "111.0"


def test_volume_runs_after_a_held_list_too(env, monkeypatch):
    monkeypatch.setattr(ims, "refresh", lambda mode, **kw: env["calls"].append("membership")
                        or _result(mode, sp500=ims.ListOutcome("held", added=["NEW"], reason="over the limit")))
    report = pipeline.run_pipeline("manual", now=T0)
    assert env["calls"] == ["membership", "volume"]
    assert report["membership"]["lists"]["sp500"]["status"] == "held"


def test_membership_off_skips_step_one_and_still_runs_volume(env):
    report = pipeline.run_pipeline("manual", now=T0, membership_enabled=False)
    assert env["calls"] == ["volume"]
    assert report["membership"]["ran"] is False


def test_apply_hands_the_previewed_pages_to_membership(env, monkeypatch):
    seen = {}

    def fake(mode, **kw):
        seen.update(mode=mode, **kw)
        return _result(mode)
    monkeypatch.setattr(ims, "refresh", fake)
    pages = {"sp500": [{"symbol": "AAPL"}]}
    pipeline.run_pipeline("apply", now=T0, fetched=pages, membership_enabled=False)   # apply ignores the switch
    assert seen["mode"] == "apply" and seen["fetched"] == pages


# ── volume step: merge only liquidity ────────────────────────────────────────

def test_membership_write_during_the_volume_download_survives(env, monkeypatch):
    """The list is re-read after the download; only liquidity is merged by symbol."""
    def download_while_a_writer_changes_membership(symbols):
        rows = index_lists.load_rows("sp500")
        rows = [r for r in rows if r["symbol"] != "KO"]
        rows.append({"symbol": "NEWC", "sector": "Financials", "liquidity": "7.5", "name": "New Co", "industry": "Banks"})
        index_lists.write_rows("sp500", rows)
        return {s: 200.0 for s in symbols}          # fetched for the OLD set: no value for NEWC
    monkeypatch.setattr(svc, "_fetch_liquidity", download_while_a_writer_changes_membership)
    pipeline.run_pipeline("manual", now=T0, membership_enabled=False)
    got = {r["symbol"]: r for r in _read_csv(index_lists.runtime_path("sp500"))}
    assert set(got) == {"AAPL", "MSFT", "NEWC"}                          # KO's removal and NEWC's add both survive
    assert got["AAPL"]["liquidity"] == "200.0" and got["MSFT"]["liquidity"] == "200.0"
    assert got["NEWC"]["liquidity"] == "7.5"                             # not zeroed: no fetched value for it
    assert got["NEWC"]["name"] == "New Co" and got["AAPL"]["industry"] == "Hardware"


def test_volume_step_changes_nothing_but_liquidity(env, monkeypatch):
    monkeypatch.setattr(svc, "_fetch_liquidity", lambda symbols: {s: 9.0 for s in symbols})
    before = {r["symbol"]: r for r in ROWS}
    pipeline.run_pipeline("manual", now=T0, membership_enabled=False)
    for row in _read_csv(index_lists.runtime_path("sp500")):
        expect = dict(before[row["symbol"]], liquidity="9.0")
        assert row == expect


# ── one writer at a time ─────────────────────────────────────────────────────

def test_a_second_writer_is_refused_and_nothing_runs(env):
    holder = WriterLock()
    holder.acquire("the CLI")
    try:
        with pytest.raises(LockBusy):
            pipeline.run_pipeline("manual", now=T0)
        assert env["calls"] == []
    finally:
        holder.release()


def test_start_run_answers_lock_busy_at_once_and_leaves_in_progress_false(env):
    holder = WriterLock()
    holder.acquire("Apply")
    try:
        assert pipeline.start_run("manual") == "lock_busy"
        assert svc.get_update_state()["in_progress"] is False
        assert env["calls"] == []
    finally:
        holder.release()


def test_a_scheduled_run_finding_the_lock_busy_records_skipped_lock_busy(env):
    holder = WriterLock()
    holder.acquire("Run now")
    try:
        assert pipeline.start_run("scheduled") == "lock_busy"
    finally:
        holder.release()
    skip = pipeline.read_reports()["last_skip"]
    assert skip["mode"] == "scheduled" and "lock busy" in skip["reason"]
    assert "Run now" in skip["reason"]


def test_lock_is_released_when_the_run_ends_even_if_it_crashed(env, monkeypatch):
    monkeypatch.setattr(pipeline, "_follow_up", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("bug")))
    monkeypatch.setattr(ims, "refresh", lambda mode, **kw: _result(
        mode, sp500=ims.ListOutcome("applied", added=["NEW"])))
    report = pipeline.run_pipeline("manual", now=T0)
    assert report["ok"] is False and "bug" in report["error"]
    again = WriterLock()
    again.acquire("next")
    again.release()


def test_in_progress_stays_true_across_membership_volume_and_follow_up_start(env, monkeypatch):
    seen = {}
    monkeypatch.setattr(ims, "refresh", lambda mode, **kw: seen.setdefault("membership", svc.get_update_state()["in_progress"])
                        and _result(mode, sp500=ims.ListOutcome("applied", added=["NEW"])))
    monkeypatch.setattr(svc, "_fetch_liquidity",
                        lambda symbols: seen.setdefault("volume", svc.get_update_state()["in_progress"]) and {s: 1.0 for s in symbols})
    monkeypatch.setattr(pipeline, "_start_ingestion",
                        lambda symbols, loop: seen.setdefault("follow_up", svc.get_update_state()["in_progress"]) and "started")
    assert pipeline.start_run("manual", loop=object()) == "started"
    _wait_idle()
    assert seen == {"membership": True, "volume": True, "follow_up": True}
    assert svc.get_update_state()["in_progress"] is False


def test_start_run_refuses_while_a_run_is_in_progress_in_this_process(env, monkeypatch):
    gate = threading.Event()
    monkeypatch.setattr(svc, "_fetch_liquidity", lambda symbols: gate.wait(10) and {s: 1.0 for s in symbols})
    assert pipeline.start_run("manual") == "started"
    try:
        assert pipeline.start_run("manual") == "running"
        assert svc.start_update_task() is False            # the existing entry point keeps its contract
    finally:
        gate.set()
        _wait_idle()


# ── follow-up ingestion ──────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_ingestion_for_added_symbols_starts_from_a_real_thread_on_the_running_app_loop(env, monkeypatch):
    app_loop = asyncio.get_running_loop()
    seen = {}
    pipeline_threads = []

    async def fake_run_ingestion(symbols, **kw):
        seen["symbols"], seen["kw"] = symbols, kw
        seen["caller"] = tiingo_budget.current_caller()     # the task copied the context made on the loop
    monkeypatch.setattr(job, "run_ingestion", fake_run_ingestion)
    monkeypatch.setattr(ims, "refresh", lambda mode, **kw: pipeline_threads.append(threading.current_thread())
                        or _result(mode, sp500=ims.ListOutcome("applied", added=["ZNEW", "ANEW"]),
                                   ndx100=ims.ListOutcome("applied", added=["ANEW", "NNEW"])))
    assert pipeline.start_run("manual", loop=app_loop) == "started"
    await _wait_idle_async()
    await asyncio.sleep(0.05)                                # let the created ingestion task run
    assert pipeline_threads[0] is not threading.current_thread()          # a plain worker thread
    assert seen["symbols"] == ["ANEW", "NNEW", "ZNEW"]       # added symbols only, de-duplicated, sorted
    assert seen["caller"] == "nightly"
    assert seen["kw"]["years"] >= 1                          # the configured history length
    report = _state()["last_report"]
    assert report["follow_up"]["ingestion"] == "started"
    assert report["follow_up"]["symbols"] == ["ANEW", "NNEW", "ZNEW"]


@pytest.mark.asyncio
async def test_fundamentals_prefetch_is_started_for_the_added_symbols(env, monkeypatch):
    got = []
    monkeypatch.setattr(fundamentals_store, "prefetch_universe", lambda symbols, *a, **k: got.append(list(symbols)))
    monkeypatch.setattr(job, "run_ingestion", lambda symbols, **kw: asyncio.sleep(0))
    monkeypatch.setattr(ims, "refresh", lambda mode, **kw: _result(
        mode, sp500=ims.ListOutcome("applied", added=["NEWA"])))
    pipeline.start_run("manual", loop=asyncio.get_running_loop())
    await _wait_idle_async()
    end = time.monotonic() + 5
    while not got and time.monotonic() < end:
        await asyncio.sleep(0.01)
    assert got == [["NEWA"]]


def test_a_failure_to_start_ingestion_is_reported_and_does_not_fail_the_run(env, monkeypatch):
    monkeypatch.setattr(ims, "refresh", lambda mode, **kw: _result(
        mode, sp500=ims.ListOutcome("applied", added=["NEW"])))

    def broken(symbols, loop):
        raise RuntimeError("loop closed")
    monkeypatch.setattr(pipeline, "_start_ingestion", broken)
    report = pipeline.run_pipeline("manual", now=T0, loop=object())
    assert report["ok"] is True                                       # steps 1-2 are not failed by it
    assert "loop closed" in report["follow_up"]["ingestion"]
    assert report["membership"]["lists"]["sp500"]["added"] == ["NEW"]
    assert report["volume"]["status"] == "done"


def test_no_app_loop_means_not_started_and_says_the_next_nightly_run_loads_them(env, monkeypatch):
    monkeypatch.setattr(ims, "refresh", lambda mode, **kw: _result(
        mode, sp500=ims.ListOutcome("applied", added=["NEW"])))
    report = pipeline.run_pipeline("manual", now=T0, loop=None)
    assert "nightly" in report["follow_up"]["ingestion"] and "not started" in report["follow_up"]["ingestion"]


@pytest.mark.asyncio
async def test_an_ingestion_already_running_is_reported_for_the_next_nightly_run(env, monkeypatch):
    monkeypatch.setitem(job._state, "status", "running")
    monkeypatch.setattr(ims, "refresh", lambda mode, **kw: _result(
        mode, sp500=ims.ListOutcome("applied", added=["NEW"])))
    pipeline.start_run("manual", loop=asyncio.get_running_loop())
    await _wait_idle_async()
    assert "already running" in _state()["last_report"]["follow_up"]["ingestion"]


@pytest.mark.asyncio
async def test_scan_excluded_added_symbols_are_not_ingested(env, monkeypatch):
    from app.data.universe_exclusions import Exclusion
    monkeypatch.setattr(universe_exclusions, "load_exclusions",
                        lambda *a, **k: {"GONE": Exclusion(symbol="GONE", scope="scan", reason="feed ended")})
    seen = {}

    async def fake_run_ingestion(symbols, **kw):
        seen["symbols"] = symbols
    monkeypatch.setattr(job, "run_ingestion", fake_run_ingestion)
    monkeypatch.setattr(ims, "refresh", lambda mode, **kw: _result(
        mode, sp500=ims.ListOutcome("applied", added=["GONE", "KEEP"])))
    pipeline.start_run("manual", loop=asyncio.get_running_loop())
    await _wait_idle_async()
    await asyncio.sleep(0.05)
    assert seen["symbols"] == ["KEEP"]


def test_nothing_added_means_no_follow_up(env, monkeypatch):
    started = []
    monkeypatch.setattr(pipeline, "_start_ingestion", lambda symbols, loop: started.append(symbols) or "started")
    report = pipeline.run_pipeline("manual", now=T0, loop=object())
    assert started == [] and report["follow_up"]["symbols"] == []


# ── report ───────────────────────────────────────────────────────────────────

def test_last_run_report_is_saved_to_state_json_with_per_list_results(env, monkeypatch):
    monkeypatch.setattr(ims, "refresh", lambda mode, **kw: _result(
        mode,
        sp500=ims.ListOutcome("applied", added=["NEW"], removed=["OLD"], reason="", backup="b.membak"),
        dow30=ims.ListOutcome("held", added=["A"], removed=["B"], reason="over the limit")))
    pipeline.run_pipeline("manual", now=T0, notify=lambda *a: _ok())
    saved = pipeline.read_reports()["last_run"]
    assert saved["mode"] == "manual" and saved["ok"] is True
    assert saved["started_at"] and saved["finished_at"]
    assert saved["membership"]["lists"]["sp500"] == {
        "status": "applied", "added": ["NEW"], "removed": ["OLD"], "reason": "", "sector_changes": 0,
        "backup": "b.membak"}
    assert saved["membership"]["lists"]["dow30"]["status"] == "held"
    assert saved["volume"] == {"status": "done", "updated": 3, "error": None}


def test_a_failed_scheduled_run_is_recorded_with_its_time(env, monkeypatch):
    monkeypatch.setattr(ims, "refresh", lambda mode, **kw: (_ for _ in ()).throw(RuntimeError("503 from wikipedia")))
    monkeypatch.setattr(svc, "_fetch_liquidity", lambda symbols: (_ for _ in ()).throw(RuntimeError("yfinance down")))
    pipeline.run_pipeline("scheduled", now=T0, notify=lambda *a: _ok())
    state = _state()
    assert state["last_scheduled_run"] == T0.isoformat()
    last = state["last_report"]
    assert last["mode"] == "scheduled" and last["ok"] is False
    assert "503" in last["membership"]["error"] and "yfinance down" in last["volume"]["error"]


def test_report_keeps_what_membership_wrote_to_state_json(env, monkeypatch):
    def refresh(mode, **kw):
        ims.write_state({"candidates": {"sp500": {"symbols": ["AAPL"], "first_seen": T0.isoformat()}}})
        return _result(mode)
    monkeypatch.setattr(ims, "refresh", refresh)
    pipeline.run_pipeline("scheduled", now=T0)
    state = _state()
    assert state["candidates"]["sp500"]["symbols"] == ["AAPL"] and "last_report" in state


def test_a_second_scheduled_run_within_six_hours_is_refused_but_manual_is_not(env):
    pipeline.run_pipeline("scheduled", now=T0)
    env["calls"].clear()
    second = pipeline.run_pipeline("scheduled", now=T0 + timedelta(minutes=50))      # the autumn double fire
    assert env["calls"] == [] and second["skipped"]
    skip = pipeline.read_reports()["last_skip"]
    assert "6 hours" in skip["reason"] and skip["mode"] == "scheduled"
    assert pipeline.read_reports()["last_run"]["mode"] == "scheduled"                # the real report is not overwritten
    pipeline.run_pipeline("manual", now=T0 + timedelta(minutes=55))
    assert env["calls"] == ["membership", "volume"]
    env["calls"].clear()
    pipeline.run_pipeline("scheduled", now=T0 + timedelta(hours=7))
    assert env["calls"] == ["membership", "volume"]


# ── notification ─────────────────────────────────────────────────────────────

async def _ok():
    return True


def _sender(sent):
    async def send(subject, plain, html):
        sent.append((subject, plain))
        return True
    return send


def test_a_changed_list_is_notified(env, monkeypatch):
    monkeypatch.setattr(ims, "refresh", lambda mode, **kw: _result(
        mode, sp500=ims.ListOutcome("applied", added=["NEW"], removed=["OLD"])))
    sent = []
    pipeline.run_pipeline("manual", now=T0, notify=_sender(sent))
    assert len(sent) == 1 and "NEW" in sent[0][1] and "OLD" in sent[0][1]


def test_a_quiet_run_sends_nothing(env):
    sent = []
    pipeline.run_pipeline("manual", now=T0, notify=_sender(sent))
    assert sent == []


def test_the_same_held_change_is_notified_once_not_on_every_run(env, monkeypatch):
    held = ims.ListOutcome("held", added=["A", "B"], removed=["C"], reason="3 changes, over the limit of 2")
    monkeypatch.setattr(ims, "refresh", lambda mode, **kw: _result(mode, sp500=held))
    sent = []
    for day in range(3):
        pipeline.run_pipeline("scheduled", now=T0 + timedelta(days=day), notify=_sender(sent))
    assert len(sent) == 1
    changed = ims.ListOutcome("held", added=["A", "B", "D"], removed=["C"], reason="4 changes, over the limit of 2")
    monkeypatch.setattr(ims, "refresh", lambda mode, **kw: _result(mode, sp500=changed))
    pipeline.run_pipeline("scheduled", now=T0 + timedelta(days=4), notify=_sender(sent))
    assert len(sent) == 2                                                   # a different held change is news


def test_the_same_rejection_reason_is_notified_once(env, monkeypatch):
    rej = ims.ListOutcome("rejected", reason="FetchRejected: ndx100: 97 rows, expected 98-105")
    monkeypatch.setattr(ims, "refresh", lambda mode, **kw: _result(mode, ndx100=rej))
    sent = []
    for day in range(3):
        pipeline.run_pipeline("scheduled", now=T0 + timedelta(days=day), notify=_sender(sent))
    assert len(sent) == 1
    other = ims.ListOutcome("rejected", reason="FetchRejected: ndx100: 120 rows, expected 98-105")
    monkeypatch.setattr(ims, "refresh", lambda mode, **kw: _result(mode, ndx100=other))
    pipeline.run_pipeline("scheduled", now=T0 + timedelta(days=5), notify=_sender(sent))
    assert len(sent) == 2


def test_a_held_change_that_returns_after_it_cleared_is_notified_again(env, monkeypatch):
    held = ims.ListOutcome("held", added=["A"], removed=["B"], reason="over")
    sent = []
    for day, outcome in enumerate([held, ims.ListOutcome("unchanged"), held]):
        monkeypatch.setattr(ims, "refresh", lambda mode, outcome=outcome, **kw: _result(mode, sp500=outcome))
        pipeline.run_pipeline("scheduled", now=T0 + timedelta(days=day), notify=_sender(sent))
    assert len(sent) == 2


def test_a_failed_notification_does_not_fail_the_run_and_is_retried_next_time(env, monkeypatch):
    held = ims.ListOutcome("held", added=["A"], removed=["B"], reason="over")
    monkeypatch.setattr(ims, "refresh", lambda mode, **kw: _result(mode, sp500=held))

    async def down(subject, plain, html):
        raise OSError("smtp down")
    report = pipeline.run_pipeline("scheduled", now=T0, notify=down)
    assert report["ok"] is True and "smtp down" in report["notification"]
    sent = []
    pipeline.run_pipeline("scheduled", now=T0 + timedelta(days=1), notify=_sender(sent))
    assert len(sent) == 1


@pytest.mark.asyncio
async def test_notification_from_the_worker_thread_runs_on_the_app_loop(env, monkeypatch):
    app_loop = asyncio.get_running_loop()
    seen = {}

    async def send(subject, plain, html):
        seen["loop"] = asyncio.get_running_loop()
        return True
    monkeypatch.setattr(ims, "refresh", lambda mode, **kw: _result(
        mode, sp500=ims.ListOutcome("held", added=["A"], reason="over")))
    monkeypatch.setattr(pipeline, "_start_ingestion", lambda symbols, loop: "started")
    pipeline.start_run("manual", loop=app_loop, notify=send)
    await _wait_idle_async()
    assert seen["loop"] is app_loop


# ── the existing entry point and the app ─────────────────────────────────────

def test_start_update_task_runs_the_pipeline_and_status_reports_done(env):
    assert svc.start_update_task() is True
    _wait_idle()
    assert env["calls"] == ["membership", "volume"]
    state = svc.get_update_state()
    assert state["status"] == "done" and state["symbols_updated"] == 3 and state["in_progress"] is False


def test_status_reports_failed_when_the_volume_step_fails(env, monkeypatch):
    monkeypatch.setattr(svc, "_fetch_liquidity", lambda symbols: (_ for _ in ()).throw(RuntimeError("yfinance down")))
    pipeline.run_pipeline("manual", now=T0)
    state = svc.get_update_state()
    assert state["status"] == "failed" and "yfinance down" in state["error"] and state["in_progress"] is False


def test_lifespan_creates_the_runtime_list_files_before_anything_reads_them():
    from app import main
    src = inspect.getsource(main.lifespan)
    assert "ensure_runtime_files" in src
    assert src.index("ensure_runtime_files") < src.index("startup_catch_up")
