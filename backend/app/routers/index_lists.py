"""Index lists API (INDEX-LISTS-AUTO-UPDATE plan 3.7-3.9).

POST /api/data/index-lists/preview  fetch + diff against the current lists, writes no list; returns a preview id
POST /api/data/index-lists/apply    run the pipeline from a previewed membership ({"preview_id": ...})
GET  /api/data/index-lists/report   the last run's report and the last skipped run
GET  /api/data/index-lists/status   member count and source (runtime file or committed seed) of each list

"Run now" stays ``POST /api/data/sp500/update`` and the schedule ``/api/data/sp500/schedule`` (routers/ingestion.py).
The two POSTs here are desktop-only: the phone route guard allows an edge session nothing but its four pinned writes.
"""
from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.data import index_lists
from app.data.index_lists_lock import LockBusy
from app.services import index_lists_pipeline as pipeline
from app.services import index_lists_preview as previews
from app.services import sp500_update_service as svc

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/data/index-lists", tags=["index-lists"])


class ApplyRequest(BaseModel):
    preview_id: str = Field(min_length=1, max_length=128)


@router.post("/preview")
async def preview() -> dict:
    """Fetch the three pages and show what would be added and removed. Writes no list. 409 when a run,
    an Apply or a script holds the writer lock."""
    try:
        return await asyncio.to_thread(previews.create)
    except LockBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/apply", status_code=202)
async def apply(body: ApplyRequest) -> dict:
    """Run the Run pipeline with step 1 replaced by the previewed membership. 404 unknown id, 410 older than
    24 hours, 409 a list changed since the preview, a run in progress or the lock held elsewhere."""
    if svc.get_update_state()["in_progress"]:
        raise HTTPException(status_code=409, detail="A run is already in progress")
    try:
        outcome = pipeline.start_run(
            "apply", loop=asyncio.get_running_loop(),
            prepare=lambda: {"fetched": previews.consume(body.preview_id)})
    except previews.PreviewRefused as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    if outcome != "started":
        raise HTTPException(status_code=409,
                            detail="Another run is in progress, or another process is updating the lists")
    return {"status": "started"}


@router.get("/report")
async def report() -> dict:
    return pipeline.read_reports()


@router.get("/status")
async def status() -> dict:
    lists: dict[str, dict] = {}
    for name in index_lists.LIST_NAMES:
        try:
            path, rows = index_lists.load_rows_with_path(name)
            lists[name] = {"count": len(rows), "error": None,
                           "source": "runtime" if path == index_lists.runtime_path(name) else "seed"}
        except index_lists.IndexListError as exc:
            lists[name] = {"count": None, "source": None, "error": str(exc)}
    return {"lists": lists}
