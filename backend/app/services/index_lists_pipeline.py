"""The Run pipeline of the index lists: membership -> volume -> follow-up (plan 3.4, 3.8).

* **Order is the pipeline's, not the clock's.** Step 1 is the membership refresh (skipped when it
  is switched off); step 2 is the volume update over the resulting S&P list and runs even when
  step 1 failed or was held; step 3 starts price-history ingestion and a fundamentals prefetch
  for the symbols step 1 added. ``in_progress`` on ``/api/data/sp500/status`` stays true from the
  start until step 3 has been started, so the local restart guard keeps working.
* **One writer at a time.** :func:`run_pipeline` (the entry point) takes the cross-process writer
  lock (``app.data.index_lists_lock``) without waiting and holds it for the whole run. The shared
  volume function and the membership service take no lock themselves.
* **Ingestion belongs to the app's event loop.** The pipeline runs in a plain thread; the thread
  hands a small coroutine to the app loop with ``asyncio.run_coroutine_threadsafe``. It never calls
  ``asyncio.run`` for that. A failure to start is written into the report and fails nothing.
* **Report.** Every run that gets past the lock writes ``last_report`` into ``state.json``
  (including a scheduled run that failed). A run that never started (lock busy, or a second
  scheduled run within six hours of the last) writes ``last_skip.json`` instead, without the lock,
  so it can neither lose another writer's update to ``state.json`` nor hide the last real report.
* **Notification.** One message per run through ``notify_enabled_channels``: when a list changed;
  when a list is held or rejected, once per distinct held change or rejection reason (the
  signature is kept in ``state.json`` and forgotten when the list stops being held or rejected).
  A failed send is retried by the next run and never fails the run.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Optional

from app.data import index_lists
from app.data.index_lists_lock import LockBusy, WriterLock
from app.services import fundamentals_store
from app.services import index_membership_service as ims
from app.services import sp500_update_service as svc

logger = logging.getLogger(__name__)

SCHEDULED_MIN_GAP = timedelta(hours=6)       # the autumn change night can fire a 02:00-02:59 job twice
_RUN_MODES = ("scheduled", "manual", "apply")
Notify = Callable[[str, str, str], Awaitable[bool]]


# ── files: last skip ─────────────────────────────────────────────────────────

def _skip_path():
    return index_lists.RUNTIME_DIR / "last_skip.json"


def _record_skip(mode: str, reason: str, now: Optional[datetime] = None) -> dict:
    skip = {"mode": mode, "at": (now or datetime.now(timezone.utc)).isoformat(), "reason": reason}
    logger.warning("index lists: %s run skipped: %s", mode, reason)
    try:
        path = _skip_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(skip, indent=2), encoding="utf-8")
        index_lists._replace(tmp, path)
    except OSError as exc:
        logger.error("index lists: cannot record the skipped run: %s", exc)
    return skip


def read_reports() -> dict:
    """``{"last_run": <report of the last run that started or None>, "last_skip": <last run that did
    not start or None>}``. Reads without the lock: both files are replaced atomically."""
    last_skip = None
    try:
        doc = json.loads(_skip_path().read_text(encoding="utf-8"))
        last_skip = doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        pass
    return {"last_run": ims.read_state().get("last_report"), "last_skip": last_skip}


# ── entry points ─────────────────────────────────────────────────────────────

def start_run(mode: str = "manual", *, loop: Any = None, prepare: Optional[Callable[[], dict]] = None,
              **options: Any) -> str:
    """Start :func:`run_pipeline` in a background thread. Takes the writer lock here, in the
    caller's thread, so a busy lock is known at once (the API answers 409).

    ``prepare`` runs in the caller's thread with the lock held and returns more options for the run
    (an Apply validates its preview id here, so a refused id is known at once and nothing starts).
    If it raises, the lock and the in-progress flag are given back and the exception goes to the caller.

    Returns ``"started"``, ``"running"`` (a run is in progress in this process) or ``"lock_busy"``
    (another process holds the lock). A scheduled run that does not start records why."""
    if mode not in _RUN_MODES:
        raise ValueError(f"unknown mode {mode!r}; expected one of {_RUN_MODES}")
    if not svc.try_begin():
        if mode == "scheduled":
            _record_skip(mode, "skipped, a run is already in progress")
        return "running"
    lock = WriterLock()
    try:
        lock.acquire(f"{mode} index-list run")
    except LockBusy as exc:
        svc.abort_begin()
        if mode == "scheduled":
            _record_skip(mode, f"skipped, lock busy: {exc}")
        return "lock_busy"
    except BaseException:
        svc.abort_begin()
        raise
    try:
        if prepare is not None:
            options = {**options, **prepare()}
        svc.mark_running()
        threading.Thread(target=_thread_main, args=(mode, lock, loop, options), daemon=True,
                         name="sp500-update").start()
    except BaseException:
        lock.release()
        svc.abort_begin()
        raise
    return "started"


def _thread_main(mode: str, lock: WriterLock, loop: Any, options: dict) -> None:
    try:
        run_pipeline(mode, lock=lock, loop=loop, **options)
    except Exception as exc:    # noqa: BLE001 - nothing may escape the thread
        logger.error("index lists: run crashed: %s", exc, exc_info=True)
        svc.finish({"status": "failed", "error": str(exc)})


def run_pipeline(mode: str = "manual", *, lock: Optional[WriterLock] = None, loop: Any = None,
                 fetch: Optional[Callable[[str], str]] = None,
                 yf_sector: Optional[Callable[[str], Optional[str]]] = None,
                 now: Optional[datetime] = None, skip_limit: bool = False,
                 fetched: Optional[dict[str, list[dict]]] = None,
                 membership_enabled: Optional[bool] = None, notify: Optional[Notify] = None,
                 follow_up: bool = True) -> dict:
    """One whole run, in the calling thread. Takes the writer lock without waiting (raises
    :class:`LockBusy`) unless the caller passes one it already holds; releases it at the end.
    Returns the report. ``follow_up=False`` (the command line, which has no app event loop) skips step 3."""
    if mode not in _RUN_MODES:
        raise ValueError(f"unknown mode {mode!r}; expected one of {_RUN_MODES}")
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    lock = lock or WriterLock()
    if not lock.held:
        lock.acquire(f"{mode} index-list run")
    finished = False
    try:
        state = ims.read_state()
        if mode == "scheduled":
            last = ims._parse_time(state.get("last_scheduled_run", ""))
            if last is not None and now - last < SCHEDULED_MIN_GAP:
                reason = (f"skipped, the last scheduled run was at {last.isoformat()}, "
                          f"less than 6 hours before this one")
                skip = _record_skip(mode, reason, now)
                finished = True
                svc._set_state(in_progress=False)
                return {"mode": mode, "skipped": skip["reason"], "ok": False}
            state["last_scheduled_run"] = now.isoformat()       # recorded even if this run fails below
            ims.write_state(state)
        svc.mark_running()
        report = _run_locked(mode, loop, fetch, yf_sector, now, skip_limit, fetched, membership_enabled, notify,
                             follow_up)
        svc.finish({"status": report["volume"]["status"], "updated": report["volume"]["updated"],
                    "error": report["volume"]["error"] or report["error"]})
        finished = True
        return report
    finally:
        if not finished:
            svc.finish({"status": "failed", "error": "the run did not finish"})
        lock.release()


# ── the steps ────────────────────────────────────────────────────────────────

def _membership_switched_on() -> bool:
    try:
        from app.services.sp500_schedule_store import sp500_schedule_store
        return bool(sp500_schedule_store.get().get("membership_enabled", True))
    except Exception as exc:    # noqa: BLE001 - an unreadable schedule must not stop the run
        logger.warning("index lists: cannot read the membership switch (%s); leaving it on", exc)
        return True


def _run_locked(mode, loop, fetch, yf_sector, now, skip_limit, fetched, membership_enabled, notify,
                follow_up=True) -> dict:
    report: dict[str, Any] = {
        "mode": mode, "started_at": now.isoformat(), "finished_at": None, "ok": False, "skipped": None,
        "error": None,
        "membership": {"ran": False, "error": None, "lists": {}},
        "volume": {"status": "skipped", "updated": 0, "error": None},
        "follow_up": {"symbols": [], "ingestion": "none needed", "fundamentals": "none needed"},
        "notification": "nothing to report",
    }
    added: list[str] = []
    try:
        # 1. membership. An Apply is a person's explicit act and ignores the switch.
        enabled = True if mode == "apply" else (membership_enabled if membership_enabled is not None
                                                 else _membership_switched_on())
        if enabled:
            report["membership"]["ran"] = True
            try:
                result = ims.refresh(mode, fetch=fetch, yf_sector=yf_sector, now=now,
                                     skip_limit=skip_limit, fetched=fetched)
                for name, out in result.lists.items():
                    report["membership"]["lists"][name] = {
                        "status": out.status, "added": list(out.added), "removed": list(out.removed),
                        "reason": out.reason, "sector_changes": out.sector_changes, "backup": out.backup}
                    if out.status == "applied":
                        added.extend(out.added)
            except Exception as exc:    # noqa: BLE001 - step 2 runs anyway
                logger.error("index lists: membership step failed: %s", exc, exc_info=True)
                report["membership"]["error"] = f"{type(exc).__name__}: {exc}"

        # 2. volume, over the list as it is now
        vol = svc.run_volume_step()
        report["volume"] = {"status": vol["status"], "updated": vol["updated"], "error": vol["error"]}

        # 3. follow-up for the added symbols; started, not awaited
        if follow_up:
            report["follow_up"] = _follow_up(sorted(set(added)), loop)
        else:
            report["follow_up"] = {"symbols": sorted(set(added)), "fundamentals": "none needed",
                                   "ingestion": ("not started: skipped for this run; the next nightly ingestion "
                                                 "loads them") if added else "none needed"}
    except Exception as exc:    # noqa: BLE001 - the report must still be written
        logger.error("index lists: run failed: %s", exc, exc_info=True)
        report["error"] = f"{type(exc).__name__}: {exc}"

    report["ok"] = (report["error"] is None and report["membership"]["error"] is None
                    and report["volume"]["status"] == "done")
    try:
        _notify_and_save(report, loop, notify)
    except Exception as exc:    # noqa: BLE001 - a lost report must not fail the run
        logger.error("index lists: cannot save the report: %s", exc, exc_info=True)
        report["notification"] = f"failed: {type(exc).__name__}: {exc}"
    return report


def _usable(loop: Any) -> bool:
    return isinstance(loop, asyncio.AbstractEventLoop) and loop.is_running() and not loop.is_closed()


def _start_ingestion(symbols: list[str], loop: Any) -> str:
    """Start price-history ingestion for ``symbols`` on the app loop, as the nightly run does."""
    if not _usable(loop):
        return "not started: no app event loop here; the next nightly run loads them"

    async def start() -> bool:
        from app.data.tiingo_budget import caller
        from app.services.history_retention import history_years
        from app.services.ingestion_job import start_ingestion_task
        with caller("nightly"):         # the task copies this: Tiingo stops at the nightly share
            return start_ingestion_task(symbols, years=history_years())

    started = asyncio.run_coroutine_threadsafe(start(), loop).result(timeout=60)
    if started:
        return "started"
    return "not started: an ingestion is already running; the next nightly run loads them"


def _follow_up(added: list[str], loop: Any) -> dict:
    out: dict[str, Any] = {"symbols": added, "ingestion": "none needed", "fundamentals": "none needed"}
    if not added:
        return out
    from app.services.ingestion_job import _without_scan_exclusions
    symbols = _without_scan_exclusions(added)
    out["symbols"] = symbols
    if not symbols:
        return out
    try:
        out["ingestion"] = _start_ingestion(symbols, loop)
    except Exception as exc:    # noqa: BLE001 - reported, never fatal
        logger.error("index lists: follow-up ingestion not started: %s", exc, exc_info=True)
        out["ingestion"] = f"not started: {type(exc).__name__}: {exc}"
    try:
        threading.Thread(target=fundamentals_store.prefetch_universe, args=(list(symbols),), daemon=True,
                         name="fundamentals-prefetch-added").start()
        out["fundamentals"] = "started"
    except Exception as exc:    # noqa: BLE001
        out["fundamentals"] = f"not started: {type(exc).__name__}: {exc}"
    return out


# ── notification and the saved report ────────────────────────────────────────

async def _default_notify(subject: str, plain: str, html_body: str) -> bool:
    from app.services.notifications.dispatch import notify_enabled_channels
    return await notify_enabled_channels(subject, plain, html_body)


def _signature(*parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode("utf-8")).hexdigest()


def _events(report: dict, notified: dict) -> tuple[list[str], dict[str, str]]:
    """(message lines, {state key: signature}) for what is news; forgets held/rejected markers of a
    list that is no longer held/rejected. ``notified`` is edited in place."""
    lines: list[str] = []
    marks: dict[str, str] = {}

    def news(key: str, sig: str, line: str) -> None:
        if notified.get(key) != sig:
            lines.append(line)
            marks[key] = sig

    err = report["membership"]["error"]
    if err:
        news("error:membership", _signature(err), f"Membership refresh failed: {err}")
    elif report["membership"]["ran"]:
        notified.pop("error:membership", None)
    for name, out in report["membership"]["lists"].items():
        status = out["status"]
        adds, rems = ", ".join(out["added"]) or "none", ", ".join(out["removed"]) or "none"
        if status in ("applied", "updated"):
            what = "changed" if status == "applied" else f"updated ({out['sector_changes']} sector changes)"
            lines.append(f"{name}: {what}. Added: {adds}. Removed: {rems}.")
        if status == "held":
            news(f"held:{name}", _signature(sorted(out["added"]), sorted(out["removed"])),
                 f"{name}: held for your approval ({out['reason']}). Would add: {adds}. Would remove: {rems}.")
        else:
            notified.pop(f"held:{name}", None)
        if status == "rejected":
            news(f"rejected:{name}", _signature(out["reason"]), f"{name}: rejected ({out['reason']}).")
        else:
            notified.pop(f"rejected:{name}", None)
    return lines, marks


def _send(notify: Notify, loop: Any, subject: str, plain: str, html_body: str) -> bool:
    coro = notify(subject, plain, html_body)
    if _usable(loop):
        return bool(asyncio.run_coroutine_threadsafe(coro, loop).result(timeout=60))
    return bool(asyncio.run(coro))


def _notify_and_save(report: dict, loop: Any, notify: Optional[Notify]) -> None:
    state = ims.read_state()                      # re-read: the membership step has written to it
    notified: dict = state.get("notified") if isinstance(state.get("notified"), dict) else {}
    lines, marks = _events(report, notified)
    if lines:
        import html as html_lib
        plain = "\n".join(lines)
        try:
            sent = _send(notify or _default_notify, loop, "Index lists: " + report["mode"] + " run",
                         plain, "<b>Index lists</b>\n" + html_lib.escape(plain))
            if sent:
                notified.update(marks)
                report["notification"] = "sent"
            else:
                report["notification"] = "not delivered: no enabled channel took it"
        except Exception as exc:    # noqa: BLE001 - retried by the next run
            logger.error("index lists: notification failed: %s", exc, exc_info=True)
            report["notification"] = f"failed: {type(exc).__name__}: {exc}"
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    state["notified"] = notified
    state["last_report"] = report
    ims.write_state(state)
