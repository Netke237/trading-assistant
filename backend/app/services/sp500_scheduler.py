"""APScheduler wrapper for the daily S&P 500 liquidity update."""
from __future__ import annotations

import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.services.scheduling_tz import get_or_rebuild_scheduler, resolve_schedule_zone

logger = logging.getLogger(__name__)

_JOB_ID = "sp500_daily"
_scheduler: AsyncIOScheduler | None = None
_scheduler_tz_key: str | None = None


def _get() -> AsyncIOScheduler:
    global _scheduler, _scheduler_tz_key
    _scheduler, _scheduler_tz_key = get_or_rebuild_scheduler(_scheduler, _scheduler_tz_key)
    return _scheduler


async def _run_daily() -> None:
    logger.info("sp500_scheduler: daily update starting")
    from app.services.sp500_update_service import start_update_task
    import asyncio
    started = start_update_task("scheduled", loop=asyncio.get_running_loop())
    if not started:
        logger.info("sp500_scheduler: skipped — update already in progress or lock busy")


def configure(enabled: bool, time_str: str, days_of_week: list[int] | None = None,
              timezone: str | None = None) -> None:
    """Install or remove the job. ``timezone`` is "Europe/Berlin", "America/New_York" or None (the
    operator setting); the named zone decides which clock the time follows, so nothing needs editing
    when the clocks change. The scheduled-run guard (6 hours) lives in the pipeline."""
    sched = _get()
    try:
        sched.remove_job(_JOB_ID)
    except Exception:
        pass
    if enabled:
        try:
            hour, minute = map(int, time_str.split(":"))
        except ValueError:
            logger.warning("sp500_scheduler: invalid time %r, defaulting to 04:00", time_str)
            hour, minute = 4, 0
        from app.services.sp500_schedule_store import clean_days
        days = clean_days(days_of_week) or list(range(7))
        zone = resolve_schedule_zone(timezone)
        sched.add_job(
            _run_daily,
            CronTrigger(hour=hour, minute=minute, day_of_week=",".join(str(d) for d in days),
                        timezone=zone),
            id=_JOB_ID,
            replace_existing=True,
        )
        logger.info("sp500_scheduler: scheduled at %02d:%02d %s on days %s", hour, minute, zone, days)
    else:
        logger.info("sp500_scheduler: disabled")


def next_run_time() -> str | None:
    sched = _get()
    job = sched.get_job(_JOB_ID)
    if job and job.next_run_time:
        return job.next_run_time.isoformat()
    return None


def start() -> None:
    sched = _get()
    if not sched.running:
        sched.start()


def shutdown() -> None:
    sched = _get()
    if sched.running:
        sched.shutdown(wait=False)
