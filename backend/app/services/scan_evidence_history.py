"""Append-only copies of terminal scan evidence (#943).

scan_reports keeps only the retained reports per category, so a terminal envelope
is copied here, inside the caller's transaction, before cleanup can delete it.
Fail-closed: a failed copy rolls the caller's whole write back.
"""
import hashlib
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.scan_report import ScanEvidenceHistory, ScanReport
from app.services.scan_reports import TERMINAL_STATES, _now

logger = logging.getLogger(__name__)


def history_enabled() -> bool:
    return get_settings().SCAN_EVIDENCE_HISTORY_ENABLED


async def record_report(db: AsyncSession, row: ScanReport) -> bool:
    """Copy one flushed, terminal report row; False when it is already recorded.
    Runs in the caller's open transaction and never commits."""
    if row.status not in TERMINAL_STATES:
        raise ValueError('Only a terminal report can be recorded')
    run_id, category = row.id, row.category
    try:
        dialect = db.get_bind().dialect.name
        if dialect == 'sqlite':
            from sqlalchemy.dialects.sqlite import insert
        elif dialect == 'postgresql':
            from sqlalchemy.dialects.postgresql import insert
        else:
            raise ValueError('Unsupported scan report database')
        inserted = await db.execute(insert(ScanEvidenceHistory).values(
            source='scan_report', source_id=run_id,
            content_sha256=hashlib.sha256(row.envelope_json.encode('utf-8')).hexdigest(),
            category=category, generation=row.generation, status=row.status,
            recorded_at=_now(), schema_version=1, envelope_json=row.envelope_json,
        ).on_conflict_do_nothing(index_elements=['source', 'source_id', 'content_sha256'])
            .returning(ScanEvidenceHistory.id))
        return inserted.scalar_one_or_none() is not None
    except Exception:
        # No exception text or traceback: database errors carry the payload.
        logger.error(
            'scan_evidence_history write failed for run %s (category %s); the whole scan report '
            'write is rolled back. Kill switch: SCAN_EVIDENCE_HISTORY_ENABLED=False.',
            run_id, category)
        raise


async def entries_for(db: AsyncSession, *, source: str, source_id: str) -> list[dict]:
    """Every history row for one source id, oldest first. Reads only."""
    table = ScanEvidenceHistory.__table__
    rows = await db.execute(select(table).where(
        table.c.source == source, table.c.source_id == source_id).order_by(table.c.id))
    return [dict(row) for row in rows.mappings()]
