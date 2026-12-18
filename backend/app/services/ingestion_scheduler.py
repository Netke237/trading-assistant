"""APScheduler wrapper for the nightly OHLCV ingestion job."""
from __future__ import annotations

import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.services.scheduling_tz import get_or_rebuild_scheduler, operator_zone

logger = logging.getLogger(__name__)

_JOB_ID = "ingestion_nightly"
# Weekly read-only history health check (BG-SCHEDULE-MAINT). It checks what the
# nightly job stored, so it lives and dies with the nightly job's enabled flag.
# Sunday 03:00 operator time: no market, no other job, and the week's last
# download (Saturday 02:00 operator time = Friday evening ET) is in.
_WEEKLY_HEALTH_JOB_ID = "history_health_weekly"
_WEEKLY_HEALTH_TRIGGER = {"day_of_week": "sun", "hour": 3, "minute": 0}
_scheduler: AsyncIOScheduler | None = None
_scheduler_tz_key: str | None = None


def _get() -> AsyncIOScheduler:
    global _scheduler, _scheduler_tz_key
    _scheduler, _scheduler_tz_key = get_or_rebuild_scheduler(_scheduler, _scheduler_tz_key)
    return _scheduler


async def _run_nightly() -> None:
    logger.info("ingestion_scheduler: nightly run starting")
    from app.data.tiingo_budget import caller
    from app.services.ingestion_job import nightly_universe, start_ingestion_task
    from app.services.history_retention import history_years
    # The task copies this context: its Tiingo requests count as "nightly"
    # and stop at the nightly share of the budget.
    with caller("nightly"):
        start_ingestion_task(await nightly_universe(), years=history_years())
    # Piggyback the audit.log rotation/pruning and the scheduled-scan-run
    # retention sweep onto this same nightly tick — neither needs its own
    # cron slot (Part 0/Part 3's resolved decision: a few hundred audit
    # lines/day, or a handful of scheduled-scan rows, doesn't need its own
    # cadence). Best-effort: a failure here must never abort ingestion.
    try:
        await _run_nightly_maintenance()
    except Exception as exc:
        logger.error("ingestion_scheduler: nightly maintenance failed — %s", exc)


async def _run_nightly_maintenance() -> None:
    """Audit-log rotation/pruning (Part 2) + scheduled-scan-run retention
    (Part 3), both driven by the same settings.yaml-backed retention knobs,
    + the 40-day Tiingo usage-ledger prune + the backtest-artifact expiry
    sweep (BG-SCHEDULE-MAINT)."""
    import asyncio
    from app.services.audit import rotate_audit_log, prune_audit_log_archives
    from app.services.scheduling_tz import _load_settings as _load_scheduling_settings

    cfg = _load_scheduling_settings()
    history_retention_years = int(cfg.get("history_retention_years", 10))
    await asyncio.to_thread(rotate_audit_log)
    await asyncio.to_thread(prune_audit_log_archives, history_retention_years)

    scheduled_scan_run_retention_days = int(cfg.get("scheduled_scan_run_retention_days", 90))
    try:
        from app.database import AsyncSessionLocal
        from app.services.scan_schedule_store import prune_scheduled_scan_runs
        async with AsyncSessionLocal() as db:
            await prune_scheduled_scan_runs(db, scheduled_scan_run_retention_days)
    except Exception as exc:
        logger.error("ingestion_scheduler: scheduled-scan-run pruning failed — %s", exc)

    try:
        from app.data import tiingo_budget
        await tiingo_budget.prune_usage()
    except Exception as exc:
        logger.error("ingestion_scheduler: provider usage pruning failed — %s", exc)

    # Expired backtest artifacts keep their payload until something clears it;
    # nothing did before BG-SCHEDULE-MAINT. Reads already treat an expired row
    # as gone (ArtifactExpired), so clearing the payload changes no response.
    try:
        from app.database import AsyncSessionLocal
        from app.services.backtest_artifacts import cleanup_expired
        async with AsyncSessionLocal() as db:
            cleared = await cleanup_expired(db)
        logger.info("ingestion_scheduler: cleared %s expired backtest artifact payload(s)", cleared)
    except Exception as exc:
        logger.error("ingestion_scheduler: backtest-artifact expiry sweep failed — %s", exc)


async def _run_weekly_health() -> None:
    logger.info("ingestion_scheduler: weekly history health check starting")
    try:
        from app.services.history_health import run_and_notify
        await run_and_notify()
    except Exception as exc:
        logger.error("ingestion_scheduler: weekly history health check failed — %s", exc)


def configure(enabled: bool, time_str: str) -> None:
    """Install or remove the nightly cron job and the weekly history health
    check that rides on it. Safe to call while scheduler is running."""
    sched = _get()
    for job_id in (_JOB_ID, _WEEKLY_HEALTH_JOB_ID):
        try:
            sched.remove_job(job_id)
        except Exception:
            pass
    if enabled:
        try:
            hour, minute = map(int, time_str.split(":"))
        except ValueError:
            logger.warning("ingestion_scheduler: invalid time %r, defaulting to 02:00", time_str)
            hour, minute = 2, 0
        sched.add_job(
            _run_nightly,
            CronTrigger(hour=hour, minute=minute, timezone=operator_zone()),
            id=_JOB_ID,
            replace_existing=True,
        )
        sched.add_job(
            _run_weekly_health,
            CronTrigger(**_WEEKLY_HEALTH_TRIGGER, timezone=operator_zone()),
            id=_WEEKLY_HEALTH_JOB_ID,
            replace_existing=True,
        )
        logger.info("ingestion_scheduler: scheduled daily at %02d:%02d, "
                    "history health check Sundays 03:00", hour, minute)
    else:
        logger.info("ingestion_scheduler: disabled")


def next_run_time() -> str | None:
    """ISO 8601 next fire time, or None if not scheduled / not enabled."""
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
