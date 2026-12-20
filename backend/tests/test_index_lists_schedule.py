"""INDEX-LISTS-AUTO-UPDATE T4: schedule fields and explicit time zones in every scheduler (plan 3.6)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from apscheduler.triggers.cron import CronTrigger

from app.services import scheduling_tz
from app.services.sp500_schedule_store import Sp500ScheduleStore

UTC = timezone.utc
BERLIN = ZoneInfo("Europe/Berlin")
NY = ZoneInfo("America/New_York")
TOKYO = ZoneInfo("Asia/Tokyo")


# ── the store ────────────────────────────────────────────────────────────────

def test_old_enabled_time_file_behaves_as_before(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text("enabled: true\ntime: '05:15'\n")
    cfg = Sp500ScheduleStore(path=p).get()
    assert cfg["enabled"] is True and cfg["time"] == "05:15"
    assert cfg["days_of_week"] == [0, 1, 2, 3, 4, 5, 6]
    assert cfg["timezone"] is None
    assert cfg["membership_enabled"] is True


def test_new_fields_round_trip(tmp_path):
    p = tmp_path / "s.yaml"
    s = Sp500ScheduleStore(path=p)
    s.set(True, "04:00", days_of_week=[0, 2, 4], timezone="America/New_York", membership_enabled=False)
    cfg = Sp500ScheduleStore(path=p).get()
    assert cfg["days_of_week"] == [0, 2, 4]
    assert cfg["timezone"] == "America/New_York"
    assert cfg["membership_enabled"] is False


def test_set_with_only_enabled_and_time_keeps_the_other_fields(tmp_path):
    s = Sp500ScheduleStore(path=tmp_path / "s.yaml")
    s.set(True, "04:00", days_of_week=[1], timezone="Europe/Berlin", membership_enabled=False)
    s.set(False, "05:00")
    cfg = s.get()
    assert cfg["days_of_week"] == [1] and cfg["timezone"] == "Europe/Berlin"
    assert cfg["membership_enabled"] is False and cfg["time"] == "05:00" and cfg["enabled"] is False


def test_timezone_can_be_cleared_back_to_operator(tmp_path):
    s = Sp500ScheduleStore(path=tmp_path / "s.yaml")
    s.set(True, "04:00", timezone="America/New_York")
    s.set(True, "04:00", timezone=None)
    assert s.get()["timezone"] is None


def test_garbage_values_in_the_file_fall_back_to_defaults(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text("enabled: true\ntime: '04:00'\ndays_of_week: [9, 'x']\ntimezone: Mars/Base\nmembership_enabled: maybe\n")
    cfg = Sp500ScheduleStore(path=p).get()
    assert cfg["days_of_week"] == [0, 1, 2, 3, 4, 5, 6]
    assert cfg["timezone"] is None
    assert cfg["membership_enabled"] is True


# ── the zone chooser ─────────────────────────────────────────────────────────

def test_resolve_zone_named_and_operator(monkeypatch):
    monkeypatch.setattr(scheduling_tz, "_load_settings", lambda: {"scheduling": {"timezone": "Asia/Tokyo"}})
    assert scheduling_tz.resolve_schedule_zone("Europe/Berlin") == BERLIN
    assert scheduling_tz.resolve_schedule_zone("America/New_York") == NY
    assert scheduling_tz.resolve_schedule_zone(None) == TOKYO
    assert scheduling_tz.resolve_schedule_zone("Mars/Base") == TOKYO


# ── next-fire times across both 2027 clock changes ───────────────────────────



def _next(trigger, after_utc):
    return trigger.get_next_fire_time(None, after_utc)


@pytest.fixture
async def sp500(monkeypatch):
    from app.services import sp500_scheduler as mod
    monkeypatch.setattr(scheduling_tz, "_load_settings", lambda: {})
    monkeypatch.setattr(mod, "_scheduler", None)
    monkeypatch.setattr(mod, "_scheduler_tz_key", None)
    yield mod
    mod.shutdown()


# (zone, a moment before the change, expected UTC instant of the next 04:00 local)
_CASES = [
    # EU spring 2027-03-28: Berlin 04:00 is CEST (UTC+2) that day, CET (UTC+1) the day before
    ("Europe/Berlin", datetime(2027, 3, 27, 12, 0, tzinfo=UTC), datetime(2027, 3, 28, 2, 0, tzinfo=UTC)),
    ("Europe/Berlin", datetime(2027, 3, 26, 12, 0, tzinfo=UTC), datetime(2027, 3, 27, 3, 0, tzinfo=UTC)),
    # EU autumn 2027-10-31
    ("Europe/Berlin", datetime(2027, 10, 30, 12, 0, tzinfo=UTC), datetime(2027, 10, 31, 3, 0, tzinfo=UTC)),
    ("Europe/Berlin", datetime(2027, 10, 31, 12, 0, tzinfo=UTC), datetime(2027, 11, 1, 3, 0, tzinfo=UTC)),
    # US spring 2027-03-14: New York 04:00 is EDT (UTC-4) that day, EST (UTC-5) the day before
    ("America/New_York", datetime(2027, 3, 13, 12, 0, tzinfo=UTC), datetime(2027, 3, 14, 8, 0, tzinfo=UTC)),
    ("America/New_York", datetime(2027, 3, 12, 12, 0, tzinfo=UTC), datetime(2027, 3, 13, 9, 0, tzinfo=UTC)),
    # US autumn 2027-11-07
    ("America/New_York", datetime(2027, 11, 6, 12, 0, tzinfo=UTC), datetime(2027, 11, 7, 9, 0, tzinfo=UTC)),
    ("America/New_York", datetime(2027, 11, 7, 12, 0, tzinfo=UTC), datetime(2027, 11, 8, 9, 0, tzinfo=UTC)),
    # In between, the two clocks differ by 5 h instead of 6 h: Berlin at 04:00 = 02:00 UTC while New York is 4 h behind UTC
    ("Europe/Berlin", datetime(2027, 3, 29, 12, 0, tzinfo=UTC), datetime(2027, 3, 30, 2, 0, tzinfo=UTC)),
]


@pytest.mark.parametrize("zone,after,expected", _CASES)
@pytest.mark.asyncio
async def test_sp500_next_fire_follows_the_chosen_zone_across_clock_changes(sp500, zone, after, expected):
    sp500.configure(True, "04:00", None, zone)
    trig = sp500._get().get_job(sp500._JOB_ID).trigger
    assert _next(trig, after).astimezone(UTC) == expected


@pytest.mark.asyncio
async def test_sp500_absent_zone_uses_the_operator_zone(sp500, monkeypatch):
    monkeypatch.setattr(scheduling_tz, "_load_settings", lambda: {"scheduling": {"timezone": "Asia/Tokyo"}})
    sp500.configure(True, "04:00", None, None)
    trig = sp500._get().get_job(sp500._JOB_ID).trigger
    assert _next(trig, datetime(2027, 3, 27, 12, 0, tzinfo=UTC)).astimezone(UTC) == datetime(2027, 3, 27, 19, 0, tzinfo=UTC)


@pytest.mark.asyncio
async def test_sp500_named_zone_wins_over_a_different_scheduler_zone(sp500, monkeypatch):
    monkeypatch.setattr(scheduling_tz, "_load_settings", lambda: {"scheduling": {"timezone": "Asia/Tokyo"}})
    sp500.configure(True, "04:00", None, "America/New_York")
    trig = sp500._get().get_job(sp500._JOB_ID).trigger
    assert _next(trig, datetime(2027, 3, 13, 12, 0, tzinfo=UTC)).astimezone(UTC) == datetime(2027, 3, 14, 8, 0, tzinfo=UTC)


@pytest.mark.asyncio
async def test_sp500_days_of_week_are_honoured(sp500):
    sp500.configure(True, "04:00", [0], "Europe/Berlin")   # Mondays only
    trig = sp500._get().get_job(sp500._JOB_ID).trigger
    nxt = _next(trig, datetime(2027, 3, 24, 12, 0, tzinfo=UTC))   # a Wednesday
    assert nxt.astimezone(BERLIN).weekday() == 0
    assert nxt.astimezone(UTC) == datetime(2027, 3, 29, 2, 0, tzinfo=UTC)   # Monday after the EU change, CEST


@pytest.mark.asyncio
async def test_sp500_default_days_is_every_day(sp500):
    sp500.configure(True, "04:00")
    trig = sp500._get().get_job(sp500._JOB_ID).trigger
    a = _next(trig, datetime(2027, 3, 24, 12, 0, tzinfo=UTC))
    b = _next(trig, a + timedelta(seconds=1))
    assert b - a == timedelta(days=1)


@pytest.mark.asyncio
async def test_autumn_night_repeated_hour_is_covered_by_the_six_hour_guard(sp500):
    """02:30 happens twice on 2027-10-31 in Berlin; the pipeline's 6-hour guard (T3) is what stops the second."""
    sp500.configure(True, "02:30", None, "Europe/Berlin")
    trig = sp500._get().get_job(sp500._JOB_ID).trigger
    first = _next(trig, datetime(2027, 10, 30, 12, 0, tzinfo=UTC))
    assert first.astimezone(UTC) in (datetime(2027, 10, 31, 0, 30, tzinfo=UTC), datetime(2027, 10, 31, 1, 30, tzinfo=UTC))
    from app.services.index_lists_pipeline import SCHEDULED_MIN_GAP
    assert SCHEDULED_MIN_GAP == timedelta(hours=6)


# ── every scheduler passes timezone= explicitly ──────────────────────────────

def _cron_zone(trigger) -> ZoneInfo:
    assert isinstance(trigger, CronTrigger)
    return trigger.timezone


@pytest.mark.parametrize("module_name", ["ingestion_scheduler", "edgar_scheduler", "tuning_scheduler", "sp500_scheduler"])
@pytest.mark.asyncio
async def test_trigger_zone_is_the_operator_zone_not_the_host_zone(monkeypatch, module_name):
    import importlib
    monkeypatch.setattr(scheduling_tz, "_load_settings", lambda: {"scheduling": {"timezone": "Asia/Tokyo"}})
    mod = importlib.import_module(f"app.services.{module_name}")
    monkeypatch.setattr(mod, "_scheduler", None)
    monkeypatch.setattr(mod, "_scheduler_tz_key", None)
    mod.configure(True, "04:00")
    try:
        sched = mod._get()
        zones = [_cron_zone(j.trigger) for j in sched.get_jobs()]
        assert zones, "no job installed"
        assert all(str(z) == "Asia/Tokyo" for z in zones)
    finally:
        mod.shutdown()


@pytest.mark.asyncio
async def test_ingestion_weekly_health_trigger_also_has_the_zone(monkeypatch):
    from app.services import ingestion_scheduler as mod
    monkeypatch.setattr(scheduling_tz, "_load_settings", lambda: {"scheduling": {"timezone": "America/Chicago"}})
    monkeypatch.setattr(mod, "_scheduler", None)
    monkeypatch.setattr(mod, "_scheduler_tz_key", None)
    mod.configure(True, "02:00")
    try:
        ids = {j.id for j in mod._get().get_jobs()}
        assert len(ids) == 2
        assert all(str(_cron_zone(j.trigger)) == "America/Chicago" for j in mod._get().get_jobs())
    finally:
        mod.shutdown()


@pytest.mark.asyncio
async def test_scan_schedule_fixed_time_trigger_has_the_operator_zone(monkeypatch):
    from app.services import scan_schedule_scheduler as sss
    from app.services.scan_schedule_store import scan_schedule_store
    monkeypatch.setattr(scheduling_tz, "_load_settings", lambda: {"scheduling": {"timezone": "Asia/Tokyo"}})
    monkeypatch.setattr(sss, "_scheduler", None)
    monkeypatch.setattr(sss, "_scheduler_tz_key", None)
    monkeypatch.setattr(scan_schedule_store, "list", lambda: [
        {"id": "tz-1", "enabled": True, "pattern": "fixed_time", "fire_time": "09:30", "days_of_week": [0, 1]}])
    try:
        sss.sync_fixed_time_jobs()
        job = sss._get_scan_schedule_scheduler().get_job("tz-1")
        assert str(_cron_zone(job.trigger)) == "Asia/Tokyo"
    finally:
        sss.shutdown_fixed_time_scheduler()


# ── the router ───────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_router_saves_and_returns_the_new_fields(tmp_path, monkeypatch):
    from httpx import ASGITransport, AsyncClient
    from app.main import create_app
    from app.services import sp500_schedule_store as mod, sp500_scheduler
    store = Sp500ScheduleStore(path=tmp_path / "s.yaml")
    monkeypatch.setattr(mod, "sp500_schedule_store", store)
    monkeypatch.setattr(sp500_scheduler, "_scheduler", None)
    monkeypatch.setattr(sp500_scheduler, "_scheduler_tz_key", None)
    try:
        async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://t") as ac:
            r = await ac.post("/api/data/sp500/schedule", json={
                "enabled": True, "time": "04:00", "days_of_week": [0, 1, 2, 3, 4],
                "timezone": "America/New_York", "membership_enabled": False})
            assert r.status_code == 200, r.text
            g = (await ac.get("/api/data/sp500/schedule")).json()
            assert g["days_of_week"] == [0, 1, 2, 3, 4] and g["timezone"] == "America/New_York"
            assert g["membership_enabled"] is False and g["next_run"]
            # an old client posting only enabled+time changes nothing else
            r = await ac.post("/api/data/sp500/schedule", json={"enabled": True, "time": "05:00"})
            assert r.status_code == 200
            g = (await ac.get("/api/data/sp500/schedule")).json()
            assert g["time"] == "05:00" and g["timezone"] == "America/New_York" and g["membership_enabled"] is False
            # explicit null returns to the operator zone
            await ac.post("/api/data/sp500/schedule", json={"enabled": True, "time": "05:00", "timezone": None})
            assert (await ac.get("/api/data/sp500/schedule")).json()["timezone"] is None
            for bad in ({"timezone": "Asia/Tokyo"}, {"days_of_week": [7]}, {"days_of_week": []}):
                r = await ac.post("/api/data/sp500/schedule", json={"enabled": True, "time": "04:00", **bad})
                assert r.status_code == 422, bad
    finally:
        sp500_scheduler.shutdown()


def test_the_pipeline_reads_the_switch_from_the_store(tmp_path, monkeypatch):
    from app.services import index_lists_pipeline as pl, sp500_schedule_store as mod
    store = Sp500ScheduleStore(path=tmp_path / "s.yaml")
    monkeypatch.setattr(mod, "sp500_schedule_store", store)
    assert pl._membership_switched_on() is True
    store.set(True, "04:00", membership_enabled=False)
    assert pl._membership_switched_on() is False
