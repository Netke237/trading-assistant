"""Preview and Apply of the index lists (plan 3.7).

* :func:`create` runs a membership **preview** (fetch + diff, writes no list, no candidate, no
  yfinance) and keeps the fetched pages server-side in ``state.json`` under a new id, together
  with a hash of each list's current member set. Takes the writer lock (without waiting) because
  it writes ``state.json``. Previews older than 24 hours are dropped on every call; at most
  ``KEEP`` are kept.
* :func:`consume` is what an Apply calls, **with the writer lock already held**: it refuses an
  unknown id (404), an id older than 24 hours (410) and a preview whose list has changed since
  (409, the current member set no longer matches its hash), and otherwise hands back the
  previewed pages and uses the id up. A refused apply leaves the stored preview as it is.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from app.data import index_lists
from app.data.index_lists_lock import WriterLock
from app.services import index_membership_service as ims

MAX_AGE = timedelta(hours=24)
KEEP = 5


class PreviewRefused(Exception):
    """An Apply that must not run. ``status_code`` is the HTTP answer (404, 409, 410)."""

    def __init__(self, status_code: int, message: str) -> None:
        self.status_code = status_code
        super().__init__(message)


def _fresh(entry: Any, now: datetime) -> bool:
    created = ims._parse_time(entry.get("created_at", "")) if isinstance(entry, dict) else None
    return created is not None and now - created <= MAX_AGE


def create(*, fetch: Optional[Callable[[str], str]] = None, now: Optional[datetime] = None) -> dict:
    """Fetch the three pages, diff them against the current lists and store the preview.
    Raises :class:`LockBusy` when another process (or a run) holds the writer lock."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    lock = WriterLock()
    lock.acquire("index-list preview")
    try:
        result = ims.refresh("preview", fetch=fetch, now=now)
        lists: dict[str, dict] = {}
        stored: dict[str, dict] = {}
        for name, out in result.lists.items():
            try:
                current = index_lists.load_rows(name)
            except index_lists.IndexListError:
                current = []
            item = {"status": out.status, "added": list(out.added), "removed": list(out.removed),
                    "reason": out.reason, "current_count": len(current),
                    "fetched_count": len(out.fetched) if out.fetched is not None else None,
                    "limit": ims.CHANGE_LIMITS[name],
                    "over_limit": len(out.added) + len(out.removed) > ims.CHANGE_LIMITS[name]}
            lists[name] = item
            if out.status == "preview" and out.fetched is not None:
                stored[name] = {"rows": out.fetched, "current_hash": ims.member_set_hash(current)}
        preview_id = secrets.token_hex(16)
        state = ims.read_state()
        previews = {k: v for k, v in (state.get("previews") or {}).items() if _fresh(v, now)}
        previews[preview_id] = {"created_at": now.isoformat(), "lists": stored}
        for old in sorted(previews, key=lambda k: previews[k]["created_at"])[:-KEEP]:
            del previews[old]
        state["previews"] = previews
        ims.write_state(state)
        return {"id": preview_id, "created_at": now.isoformat(), "expires_at": (now + MAX_AGE).isoformat(),
                "lists": lists}
    finally:
        lock.release()


def consume(preview_id: str, *, now: Optional[datetime] = None) -> dict[str, list[dict]]:
    """Validate ``preview_id`` and use it up. The caller holds the writer lock. Returns the previewed
    pages as ``{list name: rows}`` for ``run_pipeline(..., fetched=...)``."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    state = ims.read_state()
    previews = state.get("previews") or {}
    entry = previews.get(preview_id)
    if not isinstance(entry, dict):
        raise PreviewRefused(404, "unknown preview id; run Preview again")
    if not _fresh(entry, now):
        raise PreviewRefused(410, "this preview is older than 24 hours; run Preview again")
    pages: dict[str, list[dict]] = {}
    for name, item in (entry.get("lists") or {}).items():
        try:
            current = index_lists.load_rows(name)
        except index_lists.IndexListError as exc:
            raise PreviewRefused(409, f"{name}: the current list is unusable ({exc}); run Preview again")
        if ims.member_set_hash(current) != item.get("current_hash"):
            raise PreviewRefused(409, f"{name}: the list has changed since this preview; run Preview again")
        pages[name] = item["rows"]
    if not pages:
        raise PreviewRefused(409, "this preview holds no usable list; run Preview again")
    del previews[preview_id]
    state["previews"] = previews
    ims.write_state(state)
    return pages
