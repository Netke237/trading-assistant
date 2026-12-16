"""APScheduler wrapper for the nightly Options confidence job (daily)."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.services.scheduling_tz import MARKET_TZ, get_or_rebuild_scheduler, operator_zone

logger = logging.getLogger(__name__)

_JOB_ID = "confidence_nightly"
_DEFAULT_TIME = "05:30"
_scheduler: AsyncIOScheduler | None = None
_scheduler_tz_key: str | None = None


def _get() -> AsyncIOScheduler:
    global _scheduler, _scheduler_tz_key
    _scheduler, _scheduler_tz_key = get_or_rebuild_scheduler(_scheduler, _scheduler_tz_key)
    return _scheduler


async def _run_nightly() -> None:
    from app.services import confidence_job
    if confidence_job.start_if_idle():
        logger.info("confidence_scheduler: nightly run started")
    else:
        logger.info("confidence_scheduler: skipped, a run is already active")


def configure(enabled: bool, time_str: str) -> None:
    sched = _get()
    try:
        sched.remove_job(_JOB_ID)
    except Exception:
        pass
    if not enabled:
        logger.info("confidence_scheduler: disabled")
        return
    try:
        hour, minute = map(int, time_str.split(":"))
    except ValueError:
        logger.warning("confidence_scheduler: invalid time %r, defaulting to %s", time_str, _DEFAULT_TIME)
        hour, minute = map(int, _DEFAULT_TIME.split(":"))
    # APScheduler gives a CronTrigger built without timezone= the HOST zone and
    # ignores the scheduler's own, so the operator zone is passed explicitly.
    sched.add_job(
        _run_nightly,
        CronTrigger(hour=hour, minute=minute, timezone=operator_zone()),
        id=_JOB_ID,
        replace_existing=True,
    )
    logger.info("confidence_scheduler: scheduled daily at %02d:%02d operator time", hour, minute)


def next_run_time() -> str | None:
    job = _get().get_job(_JOB_ID)
    if job and job.next_run_time:
        return job.next_run_time.isoformat()
    return None


def to_et(iso: str | None) -> str | None:
    """An ISO timestamp as New York time (ISO), from IANA zones only."""
    if not iso:
        return None
    return datetime.fromisoformat(iso).astimezone(MARKET_TZ).isoformat()


def time_et(time_str: str, now: datetime | None = None) -> str:
    """The New York wall time (HH:MM) of the next occurrence of ``time_str`` in the operator zone."""
    zone = operator_zone()
    now = datetime.now(timezone.utc) if now is None else now
    hour, minute = map(int, time_str.split(":"))
    local_now = now.astimezone(zone)
    day = local_now.date()
    candidate = datetime(day.year, day.month, day.day, hour, minute, tzinfo=zone)
    if candidate <= now:
        day += timedelta(days=1)
        candidate = datetime(day.year, day.month, day.day, hour, minute, tzinfo=zone)
    return candidate.astimezone(MARKET_TZ).strftime("%H:%M")


def start() -> None:
    sched = _get()
    if not sched.running:
        sched.start()


def shutdown() -> None:
    sched = _get()
    if sched.running:
        sched.shutdown(wait=False)
