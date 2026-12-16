"""OPTIONS-CONFIDENCE-NIGHTLY T2 (#855): nightly Options confidence job, schedule and endpoints."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from httpx import ASGITransport, AsyncClient

from app.data import confidence_cache
from app.scoring.signal_confidence import load_backtest_cfg
from app.services import confidence_job, scheduling_tz
from app.services.confidence_history import widest_window_start

HORIZONS = ("Intraday", "Swing", "Position")


def _bars(n: int, end: date | None = None) -> list[dict]:
    end = end or date(2026, 12, 10)
    return [{"time": (end - timedelta(days=n - 1 - i)).isoformat(), "open": 1.0,
             "high": 2.0, "low": 0.5, "close": 1.5, "volume": 10} for i in range(n)]


def _max_bars(h: str) -> int:
    bt = load_backtest_cfg(h)
    return int(float(bt["history_years"]) * 252) + int(bt["n_days"])


class _fake:
    def __init__(self, confidence, sample_size):
        self.confidence, self.sample_size = confidence, sample_size


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    confidence_cache.clear_cache()
    confidence_job.reset_state_for_tests()
    # No saved schedules unless a test adds some; no real ingestion wait.
    monkeypatch.setattr(confidence_job, "_saved_options_pairs", lambda: {})
    monkeypatch.setattr(confidence_job, "get_ingestion_state", lambda: {"status": "idle"})
    yield
    confidence_cache.clear_cache()
    confidence_job.reset_state_for_tests()


class _Env:
    """Fakes the data side of the job: universe, get_bars, the stored rows, compute."""

    def __init__(self, monkeypatch, symbols, rows_for=None, fail_on=()):
        self.get_bars_calls: list[tuple] = []
        self.compute_calls: list[dict] = []
        self.order: list[str] = []
        self.rows_for = rows_for or (lambda s: _bars(max(_max_bars(h) for h in HORIZONS) + 5))
        self.fail_on = set(fail_on)

        async def universe():
            return list(symbols)

        async def get_bars(symbol, start, end, **kw):
            self.order.append(f"get_bars:{symbol}")
            self.get_bars_calls.append((symbol, start, end, kw))
            return []

        async def read_rows(symbol, start, end):
            self.order.append(f"read:{symbol}")
            return self.rows_for(symbol)

        def compute(bars, *, direction, horizon, atr_mult_target, atr_mult_stop):
            self.compute_calls.append(dict(n=len(bars), direction=direction, horizon=horizon,
                                           t=atr_mult_target, s=atr_mult_stop))
            return _fake(61, 33)

        real_compute = compute

        def compute_maybe_fail(bars, **kw):
            sym = self._current
            if sym in self.fail_on:
                raise RuntimeError("boom")
            return real_compute(bars, **kw)

        self._current = None
        orig_read = read_rows

        async def read_rows_tracking(symbol, start, end):
            self._current = symbol
            return await orig_read(symbol, start, end)

        monkeypatch.setattr(confidence_job, "nightly_universe", universe)
        monkeypatch.setattr(confidence_job, "get_bars", get_bars)
        monkeypatch.setattr(confidence_job, "_read_rows", read_rows_tracking)
        monkeypatch.setattr(confidence_job, "compute_confidence", compute_maybe_fail)


def _key(sym, direction, horizon, t, s):
    return confidence_cache.cache_key(sym, direction, horizon, t, s, scoring_mode="options")


def _defaults(h):
    bt = load_backtest_cfg(h)
    return float(bt["atr_mult_target"]), float(bt["atr_mult_stop"])


# ── The run ──────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_keys_match_what_a_scan_with_the_default_pair_looks_up(monkeypatch):
    _Env(monkeypatch, ["AAA"])
    await confidence_job.run_confidence_job()

    for h in HORIZONS:
        t, s = _defaults(h)
        for d in ("Bullish", "Bearish"):
            for key in (_key("AAA", d, h, t, s), _key("AAA", d, h, None, None)):
                got = confidence_cache.get_cached(key)
                assert got is not None, key
                assert got["confidence"] == 61 and got["sample_size"] == 33
    st = confidence_job.get_state()
    assert st["status"] == "completed" and st["done"] == 1 and st["total"] == 1


@pytest.mark.asyncio
async def test_a_scan_after_a_run_does_not_call_compute_confidence(monkeypatch):
    _Env(monkeypatch, ["AAA"])
    await confidence_job.run_confidence_job()
    t, s = _defaults("Swing")
    # exactly the lookup _process_symbol does before computing
    assert confidence_cache.get_cached(_key("AAA", "Bullish", "Swing", t, s)) is not None


@pytest.mark.asyncio
async def test_saved_schedule_pairs_are_precomputed(monkeypatch):
    env = _Env(monkeypatch, ["AAA"])
    monkeypatch.setattr(confidence_job, "_saved_options_pairs", lambda: {"Swing": {(2.0, 1.0)}})
    await confidence_job.run_confidence_job()

    assert confidence_cache.get_cached(_key("AAA", "Bullish", "Swing", 2.0, 1.0)) is not None
    # the extra pair adds one horizon's worth of work only
    swing = [c for c in env.compute_calls if c["horizon"] == "Swing"]
    other = [c for c in env.compute_calls if c["horizon"] != "Swing"]
    assert len(swing) == 4 and len(other) == 4


def test_saved_options_pairs_reads_complete_pairs_of_options_entries_only(monkeypatch):
    monkeypatch.undo()
    from app.services.scan_schedule_store import scan_schedule_store
    entries = [
        {"mode": "options", "resolved_request": {"horizon": "Swing",
         "confidence_atr_mult_target": 2.0, "confidence_atr_mult_stop": 1.0}},
        {"mode": "options", "resolved_request": {"horizon": "Swing",
         "confidence_atr_mult_target": 2.0}},                       # lone target: ignored
        {"mode": "stocks", "resolved_request": {"horizon": "Position",
         "confidence_atr_mult_target": 9.0, "confidence_atr_mult_stop": 9.0}},
        {"mode": "options", "resolved_request": {"horizon": "Position"}},
    ]
    with patch.object(scan_schedule_store, "list", return_value=entries):
        assert confidence_job._saved_options_pairs() == {"Swing": {(2.0, 1.0)}}


@pytest.mark.asyncio
async def test_stale_bars_are_refreshed_before_the_generation_and_the_read(monkeypatch):
    env = _Env(monkeypatch, ["AAA"])
    gens: list[str] = []
    real_gen = confidence_cache.generation

    def gen():
        env.order.append("generation")
        return real_gen()

    monkeypatch.setattr(confidence_job.confidence_cache, "generation", gen)
    await confidence_job.run_confidence_job()

    assert env.order[:3] == ["get_bars:AAA", "generation", "read:AAA"]
    sym, start, end, kw = env.get_bars_calls[0]
    assert start == widest_window_start(end)
    assert kw.get("require_through") == end


@pytest.mark.asyncio
async def test_get_bars_runs_as_the_nightly_tiingo_caller(monkeypatch):
    from app.data import tiingo_budget
    seen: list[str | None] = []
    env = _Env(monkeypatch, ["AAA"])
    orig = confidence_job.get_bars

    async def spy(*a, **k):
        seen.append(tiingo_budget._CALLER.get())
        return await orig(*a, **k)

    monkeypatch.setattr(confidence_job, "get_bars", spy)
    await confidence_job.run_confidence_job()
    assert seen == ["nightly"]


@pytest.mark.asyncio
async def test_a_write_invalidated_during_the_run_is_not_stored(monkeypatch):
    env = _Env(monkeypatch, ["AAA"])
    orig = confidence_job.compute_confidence

    def compute_then_invalidate(bars, **kw):
        out = orig(bars, **kw)
        confidence_cache.invalidate_symbol("AAA")
        return out

    monkeypatch.setattr(confidence_job, "compute_confidence", compute_then_invalidate)
    await confidence_job.run_confidence_job()
    t, s = _defaults("Swing")
    assert confidence_cache.get_cached(_key("AAA", "Bullish", "Swing", t, s)) is None


@pytest.mark.asyncio
async def test_short_history_is_computed_but_not_cached(monkeypatch):
    env = _Env(monkeypatch, ["AAA"], rows_for=lambda s: _bars(441))
    await confidence_job.run_confidence_job()
    assert len(env.compute_calls) == 6
    t, s = _defaults("Swing")
    assert confidence_cache.get_cached(_key("AAA", "Bullish", "Swing", t, s)) is None


@pytest.mark.asyncio
async def test_no_rows_counts_no_data(monkeypatch):
    env = _Env(monkeypatch, ["AAA", "BBB"], rows_for=lambda s: [] if s == "AAA" else _bars(1400))
    await confidence_job.run_confidence_job()
    st = confidence_job.get_state()
    assert st["no_data"] == 1 and st["done"] == 2
    assert all(c["n"] == 1400 for c in env.compute_calls)


@pytest.mark.asyncio
async def test_one_failing_symbol_does_not_stop_the_job(monkeypatch, caplog):
    env = _Env(monkeypatch, ["AAA", "BBB"], fail_on={"AAA"})
    with caplog.at_level("INFO"):
        await confidence_job.run_confidence_job()
    st = confidence_job.get_state()
    assert st["failed"] == 1 and st["status"] == "completed"
    t, s = _defaults("Swing")
    assert confidence_cache.get_cached(_key("BBB", "Bullish", "Swing", t, s)) is not None
    assert confidence_cache.get_cached(_key("AAA", "Bullish", "Swing", t, s)) is None
    assert any("failed" in r.message and "1" in r.message for r in caplog.records
               if r.levelname == "INFO")


@pytest.mark.asyncio
async def test_always_recomputes_over_an_existing_value(monkeypatch):
    _Env(monkeypatch, ["AAA"])
    t, s = _defaults("Swing")
    await confidence_cache.set_cached(_key("AAA", "Bullish", "Swing", t, s),
                                      {"confidence": 1, "sample_size": 1})
    await confidence_job.run_confidence_job()
    assert confidence_cache.get_cached(_key("AAA", "Bullish", "Swing", t, s))["confidence"] == 61


# ── Waiting for ingestion ────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_waits_while_ingestion_runs_then_computes(monkeypatch):
    env = _Env(monkeypatch, ["AAA"])
    states = iter([{"status": "running"}, {"status": "running"}, {"status": "completed"}])
    monkeypatch.setattr(confidence_job, "get_ingestion_state", lambda: next(states))
    sleeps: list[float] = []

    async def fake_sleep(s):
        sleeps.append(s)

    monkeypatch.setattr(confidence_job.asyncio, "sleep", fake_sleep)
    await confidence_job.run_confidence_job()
    assert sleeps == [60, 60]
    assert confidence_job.get_state()["status"] == "completed"
    assert env.compute_calls


@pytest.mark.asyncio
async def test_skips_and_logs_when_ingestion_never_finishes(monkeypatch, caplog):
    env = _Env(monkeypatch, ["AAA"])
    monkeypatch.setattr(confidence_job, "get_ingestion_state", lambda: {"status": "running"})
    slept = 0.0

    async def fake_sleep(s):
        nonlocal slept
        slept += s

    monkeypatch.setattr(confidence_job.asyncio, "sleep", fake_sleep)
    with caplog.at_level("WARNING"):
        await confidence_job.run_confidence_job()
    assert slept == 3 * 3600
    assert confidence_job.get_state()["status"] == "skipped"
    assert env.compute_calls == [] and env.get_bars_calls == []
    assert sum(1 for r in caplog.records if r.levelname == "WARNING") == 1


# ── One at a time ────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_start_if_idle_refuses_a_second_run(monkeypatch):
    gate = asyncio.Event()

    async def universe():
        await gate.wait()
        return []

    monkeypatch.setattr(confidence_job, "nightly_universe", universe)
    assert confidence_job.start_if_idle() is True
    await asyncio.sleep(0)
    assert confidence_job.get_state()["status"] in ("waiting", "running")
    assert confidence_job.start_if_idle() is False
    gate.set()
    await confidence_job._task
    assert confidence_job.get_state()["status"] == "completed"
    assert confidence_job.start_if_idle() is True
    await confidence_job._task


# ── Schedule store ───────────────────────────────────────────────────────────

def test_store_defaults_and_roundtrip(tmp_path):
    from app.services.confidence_schedule_store import ConfidenceScheduleStore
    p = tmp_path / "c.yaml"
    st = ConfidenceScheduleStore(path=p)
    assert st.get() == {"enabled": False, "time": "05:30"}
    st.set(True, "04:15")
    assert ConfidenceScheduleStore(path=p).get() == {"enabled": True, "time": "04:15"}


def test_gitignore_lists_the_schedule_file():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    assert "backend/config/confidence_schedule.yaml" in (root / ".gitignore").read_text().splitlines()


# ── Scheduler: zone and DST ──────────────────────────────────────────────────

def _operator(monkeypatch, name):
    monkeypatch.setattr(scheduling_tz, "_load_settings", lambda: {"scheduling": {"timezone": name}})


@pytest.mark.asyncio
async def test_next_run_is_the_wall_time_in_the_operator_zone_not_the_host_zone(monkeypatch):
    from app.services import confidence_scheduler as cs
    cs._scheduler = None
    _operator(monkeypatch, "Asia/Tokyo")
    cs.configure(True, "05:30")
    try:
        nxt = datetime.fromisoformat(cs.next_run_time())
        assert nxt.astimezone(ZoneInfo("Asia/Tokyo")).strftime("%H:%M") == "05:30"
        assert nxt.utcoffset() == timedelta(hours=9)
    finally:
        cs.shutdown()
        cs._scheduler = None


@pytest.mark.asyncio
async def test_a_timezone_change_keeps_the_job_scheduled(monkeypatch):
    from app.services import confidence_scheduler as cs
    cs._scheduler = None
    _operator(monkeypatch, "Europe/Berlin")
    cs.configure(True, "05:30")
    first = cs.next_run_time()
    _operator(monkeypatch, "America/Chicago")
    # the rebuilt scheduler is empty until the schedule is re-applied
    assert cs.next_run_time() is None
    cs.configure(True, "05:30")
    try:
        nxt = datetime.fromisoformat(cs.next_run_time())
        assert nxt.astimezone(ZoneInfo("America/Chicago")).strftime("%H:%M") == "05:30"
        assert first
    finally:
        cs.shutdown()
        cs._scheduler = None


def test_disabled_schedule_has_no_next_run(monkeypatch):
    from app.services import confidence_scheduler as cs
    cs._scheduler = None
    _operator(monkeypatch, "Europe/Berlin")

    async def go():
        cs.configure(False, "05:30")
        assert cs.next_run_time() is None
        cs.shutdown()
        cs._scheduler = None

    asyncio.run(go())


@pytest.mark.parametrize("now_utc, expected_et", [
    # Both zones on winter time: Berlin 05:30 = 23:30 ET (previous evening).
    (datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc), "23:30"),
    # Both on summer time.
    (datetime(2026, 7, 15, 12, 0, tzinfo=timezone.utc), "23:30"),
    # Only the US on summer time (US DST began Mar 8, EU on Mar 29, 2026).
    (datetime(2026, 3, 16, 12, 0, tzinfo=timezone.utc), "00:30"),
    # Only the EU on winter time (EU ends Oct 25, US on Nov 1, 2026): Berlin 05:30 CET = 04:30 UTC = 00:30 EDT.
    (datetime(2026, 10, 28, 12, 0, tzinfo=timezone.utc), "00:30"),
])
def test_time_et_across_dst_weeks(monkeypatch, now_utc, expected_et):
    from app.services import confidence_scheduler as cs
    _operator(monkeypatch, "Europe/Berlin")
    et = cs.time_et("05:30", now=now_utc)
    assert et == expected_et


def test_next_run_et_is_the_next_run_converted(monkeypatch):
    from app.services.confidence_scheduler import to_et
    assert to_et("2026-03-17T05:30:00+01:00") == "2026-03-17T00:30:00-04:00"


# ── Endpoints ────────────────────────────────────────────────────────────────

@pytest.fixture
def client_app(monkeypatch, tmp_path):
    from app.main import create_app
    from app.services import confidence_schedule_store as mod
    from app.services import confidence_scheduler as cs
    store = mod.ConfidenceScheduleStore(path=tmp_path / "c.yaml")
    monkeypatch.setattr(mod, "confidence_schedule_store", store)
    cs._scheduler = None
    _operator(monkeypatch, "Europe/Berlin")
    yield create_app()
    if cs._scheduler is not None:
        try:
            cs._scheduler.shutdown(wait=False)
        except Exception:
            pass
    cs._scheduler = None


@pytest.mark.asyncio
async def test_schedule_get_and_post(client_app):
    async with AsyncClient(transport=ASGITransport(app=client_app), base_url="http://t") as ac:
        r = await ac.get("/api/data/confidence/schedule")
        assert r.status_code == 200
        body = r.json()
        assert body["enabled"] is False and body["time"] == "05:30"
        assert body["next_run"] is None and body["timezone"] == "Europe/Berlin"
        assert body["time_et"] in ("23:30", "00:30")

        r = await ac.post("/api/data/confidence/schedule", json={"enabled": True, "time": "06:10"})
        assert r.status_code == 200
        body = r.json()
        assert body["enabled"] is True and body["time"] == "06:10"
        assert body["next_run"] and body["next_run_et"]
        assert datetime.fromisoformat(body["next_run"]).astimezone(ZoneInfo("Europe/Berlin")).strftime("%H:%M") == "06:10"
        assert "active_days" not in body and "days_of_week" not in body

        r = await ac.get("/api/data/confidence/schedule")
        assert r.json()["enabled"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["5:30", "24:00", "12:60", "abc", "05-30"])
async def test_schedule_post_rejects_bad_time(client_app, bad):
    async with AsyncClient(transport=ASGITransport(app=client_app), base_url="http://t") as ac:
        r = await ac.post("/api/data/confidence/schedule", json={"enabled": True, "time": bad})
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_run_endpoint_409_when_busy_and_status(client_app, monkeypatch):
    gate = asyncio.Event()

    async def universe():
        await gate.wait()
        return []

    monkeypatch.setattr(confidence_job, "nightly_universe", universe)
    async with AsyncClient(transport=ASGITransport(app=client_app), base_url="http://t") as ac:
        r = await ac.post("/api/data/confidence/run")
        assert r.status_code == 202
        await asyncio.sleep(0)
        r = await ac.post("/api/data/confidence/run")
        assert r.status_code == 409
        st = (await ac.get("/api/data/confidence/status")).json()
        assert st["status"] in ("waiting", "running")
        for k in ("total", "done", "failed", "no_data", "current_symbol", "started_at", "elapsed_secs"):
            assert k in st
        gate.set()
        await confidence_job._task


@pytest.mark.asyncio
async def test_put_scheduling_reapplies_the_confidence_schedule(monkeypatch, tmp_path):
    from app.routers import risk_settings as router
    from app.services import confidence_schedule_store as mod
    store = mod.ConfidenceScheduleStore(path=tmp_path / "c.yaml")
    store.set(True, "05:30")
    monkeypatch.setattr(mod, "confidence_schedule_store", store)
    monkeypatch.setattr(router, "_load_settings", lambda: {})
    monkeypatch.setattr(router, "_save_settings", lambda v: None)
    calls = []
    from app.services import confidence_scheduler as cs
    monkeypatch.setattr(cs, "configure", lambda e, t: calls.append((e, t)))
    await router.put_scheduling(router.SchedulingConfig(timezone="UTC"))
    assert calls == [(True, "05:30")]
