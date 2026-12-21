"""MOBILE-SCHEDULED-RESULTS T2: a finished scheduled run also sends a Web Push (D1).

The push goes after the run row is recorded and after the Telegram notice, in its own
try/except: it carries fixed text only (counts, the entry label, an ERROR_MESSAGES text),
never exception text, and a push failure never changes the row or the Telegram notice.
"""
from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

from app.services.scan_job_store import ERROR_MESSAGES

UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
SECRET = "token=sk_live_9f8e7d6c5b4a3210SECRET"


def _entry(entry_id: str, **overrides) -> dict:
    base = dict(
        id=entry_id, label="Morning swing", mode="options",
        profile_id="p1", profile_name="My profile", profile_synced_at="2026-01-01T00:00:00Z",
        resolved_request={"universe": ["AAPL"], "direction": "Bullish", "horizon": "Swing", "overrides": {}},
        pattern="fixed_time", enabled=True, days_of_week=[0, 1, 2, 3, 4], fire_time="09:00",
    )
    base.update(overrides)
    return base


@pytest.fixture
def run_env(monkeypatch):
    """One schedule entry, the test DB, the scan core stubbed, Telegram and push recorded
    in one shared call-order list."""
    from app.services import push
    from app.services import scan_schedule_scheduler as sss
    from app.services.scan_schedule_store import scan_schedule_store
    from tests.conftest import _TestSession
    import app.database as dbmod

    monkeypatch.setattr(dbmod, "AsyncSessionLocal", _TestSession)

    async def _reported(request, *, callback, **kwargs):
        return await callback()

    monkeypatch.setattr(sss, "run_reported_scan", _reported)

    def fake_projection(result, *, mode):
        assert mode == "options"
        return {"candidates": []}

    monkeypatch.setattr(sss, "persisted_result", fake_projection)

    state = SimpleNamespace(calls=[], core=None, entry_ids=[])

    async def _core(req, db, previous_result=None):
        return await state.core()

    monkeypatch.setattr("app.routers.scan._execute_scan_core", _core)

    async def _telegram(subject, plain, html_body):
        state.calls.append(("telegram", subject, plain))

    monkeypatch.setattr("app.services.notifications.dispatch.notify_enabled_channels", _telegram)

    # Push enabled; the real send_scheduled_run (and its id check) runs, the fan-out is recorded.
    monkeypatch.setattr(push, "vapid_config", lambda: ("pub", "priv", "mailto:x@example.test"))

    async def _send_all(subject, plain, url):
        state.calls.append(("push", subject, plain, url))

    state.real_send_all = getattr(push, "_send_all", None)
    monkeypatch.setattr(push, "_send_all", _send_all, raising=False)

    def add(entry_id: str, **overrides):
        scan_schedule_store.upsert(_entry(entry_id, **overrides))
        state.entry_ids.append(entry_id)

    async def runs(entry_id: str):
        from app.services.scan_schedule_store import list_scheduled_scan_runs
        async with _TestSession() as db:
            return await list_scheduled_scan_runs(db, entry_id)

    state.add, state.runs, state.run = add, runs, sss._run_scheduled_entry
    try:
        yield state
    finally:
        for entry_id in state.entry_ids:
            scan_schedule_store.delete(entry_id)


def _result(n: int):
    async def _core():
        return SimpleNamespace(candidates=[object()] * n, rejected=[], noLiveQuoteNames=0)
    return _core


def _raises(text: str):
    async def _core():
        raise RuntimeError(text)
    return _core


def _pushes(env):
    return [c for c in env.calls if c[0] == "push"]


# ── record_scheduled_scan_run returns the row id ─────────────────────────────

async def test_record_scheduled_scan_run_returns_the_new_row_id():
    from app.services.scan_schedule_store import record_scheduled_scan_run, list_scheduled_scan_runs
    from tests.conftest import _TestSession

    async with _TestSession() as db:
        run_id = await record_scheduled_scan_run(db, schedule_entry_id="rid-1", mode="options",
                                                 status="success", result_json="{}")
        rows = await list_scheduled_scan_runs(db, "rid-1")
    assert isinstance(run_id, str) and UUID_RE.fullmatch(run_id)
    assert [r.id for r in rows] == [run_id]


# ── success / failure payloads ───────────────────────────────────────────────

async def test_success_pushes_fixed_text_and_the_run_url_after_telegram(run_env):
    run_env.add("push-ok-1")
    run_env.core = _result(2)
    await run_env.run("push-ok-1")

    rows = await run_env.runs("push-ok-1")
    assert len(rows) == 1 and rows[0].status == "success"
    assert [c[0] for c in run_env.calls] == ["telegram", "push"]
    assert run_env.calls[0][2] == "Scan entry 'Morning swing': 2 candidate(s) found"
    assert run_env.calls[1] == ("push", "Scheduled scan done", "Scheduled scan done: 2 candidate(s), Morning swing",
                                f"#/scan/scheduled/{rows[0].id}")


async def test_success_push_count_matches_the_telegram_count(run_env):
    run_env.add("push-ok-0")
    run_env.core = _result(0)
    await run_env.run("push-ok-0")
    assert run_env.calls[0][2].startswith("Scan entry 'Morning swing': 0 candidate(s)")
    assert _pushes(run_env)[0][2] == "Scheduled scan done: 0 candidate(s), Morning swing"


async def test_failure_pushes_the_fixed_message_never_the_exception_text(run_env):
    run_env.add("push-err-1")
    run_env.core = _raises(f"upstream said {SECRET}")
    await run_env.run("push-err-1")

    rows = await run_env.runs("push-err-1")
    assert len(rows) == 1 and rows[0].status == "error" and rows[0].error == "scan_failed"
    assert [c[0] for c in run_env.calls] == ["telegram", "push"]
    assert run_env.calls[1] == ("push", "Scheduled scan failed", "Scheduled scan failed: " + ERROR_MESSAGES["scan_failed"],
                                f"#/scan/scheduled/{rows[0].id}")
    for call in _pushes(run_env):
        assert all(SECRET not in part and "sk_live" not in part for part in call[1:])


async def test_legacy_cap_failure_pushes_the_legacy_cap_message(run_env):
    run_env.add("push-cap-1", resolved_request={
        "universe": ["AAPL"], "direction": "Bullish", "horizon": "Swing", "overrides": {},
        "min_cap_usd": 1000,
    })
    run_env.core = _result(1)
    await run_env.run("push-cap-1")

    rows = await run_env.runs("push-cap-1")
    assert len(rows) == 1 and rows[0].status == "error"
    assert _pushes(run_env) == [("push", "Scheduled scan failed",
                                 "Scheduled scan failed: " + ERROR_MESSAGES["legacy_cap_units"],
                                 f"#/scan/scheduled/{rows[0].id}")]


async def test_failure_push_uses_the_code_not_the_stored_text(run_env, monkeypatch):
    """Even if the stored error were raw text, the push says only the fixed scan_failed message."""
    from app.services import scan_schedule_scheduler as sss
    from app.services import scan_schedule_store as store

    real = store.record_scheduled_scan_run

    async def _record(db, **kw):
        if kw.get("status") == "error":
            kw["error"] = SECRET
        return await real(db, **kw)

    monkeypatch.setattr(sss, "record_scheduled_scan_run", _record)
    run_env.add("push-err-2")
    run_env.core = _raises("boom")
    await run_env.run("push-err-2")
    pushes = _pushes(run_env)
    assert len(pushes) == 1
    assert pushes[0][2] == "Scheduled scan failed: " + ERROR_MESSAGES["scan_failed"]
    assert all(SECRET not in part for part in pushes[0][1:])


# ── a push failure changes nothing else ──────────────────────────────────────

@pytest.mark.parametrize("outcome", ["success", "error"])
async def test_push_that_raises_keeps_the_row_and_the_telegram_notice(run_env, monkeypatch, outcome):
    from app.services import push

    async def _boom(*a, **k):
        raise RuntimeError("push exploded")

    monkeypatch.setattr(push, "send_scheduled_run", _boom)
    run_env.add("push-boom-" + outcome)
    run_env.core = _result(3) if outcome == "success" else _raises("boom")
    await run_env.run("push-boom-" + outcome)                # must not raise

    rows = await run_env.runs("push-boom-" + outcome)
    assert len(rows) == 1 and rows[0].status == outcome
    if outcome == "success":
        assert rows[0].result_json == '{"candidates": []}'
    else:
        assert rows[0].error == "scan_failed"
    assert [c[0] for c in run_env.calls] == ["telegram"]


async def test_telegram_that_raises_still_pushes(run_env, monkeypatch):
    async def _down(*a, **k):
        raise RuntimeError("telegram down")

    monkeypatch.setattr("app.services.notifications.dispatch.notify_enabled_channels", _down)
    run_env.add("push-tg-down")
    run_env.core = _result(1)
    await run_env.run("push-tg-down")
    assert len(_pushes(run_env)) == 1


async def test_push_disabled_sends_nothing_and_the_run_is_recorded(run_env, monkeypatch):
    from app.services import push

    sent = []
    monkeypatch.setattr(push, "vapid_config", lambda: None)
    monkeypatch.setattr(push, "_send_all", run_env.real_send_all)   # the real fan-out, push disabled
    monkeypatch.setattr(push, "_http_send", lambda *a, **k: sent.append(a) or 201)
    run_env.add("push-off-1")
    run_env.core = _result(1)
    await run_env.run("push-off-1")

    rows = await run_env.runs("push-off-1")
    assert len(rows) == 1 and rows[0].status == "success"
    assert sent == []
    assert [c[0] for c in run_env.calls] == ["telegram"]
