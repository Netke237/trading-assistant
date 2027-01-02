"""Append-only copies of terminal scan evidence (#943).

scan_reports keeps only the retained reports per category, so a terminal envelope
is copied here, inside the caller's transaction, before cleanup can delete it.
Fail-closed: a failed copy rolls the caller's whole write back.
"""
import hashlib
import logging

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.scan_report import ScanEvidenceHistory, ScanReport
from app.services import scan_reports
from app.services.scan_reports import TERMINAL_STATES, ScanReportStorageError, _encode, _now

logger = logging.getLogger(__name__)


def history_enabled() -> bool:
    return get_settings().SCAN_EVIDENCE_HISTORY_ENABLED


async def _insert(db: AsyncSession, **values) -> bool:
    """Insert one history row; False when its (source, source_id, content) exists."""
    dialect = db.get_bind().dialect.name
    if dialect == 'sqlite':
        from sqlalchemy.dialects.sqlite import insert
    elif dialect == 'postgresql':
        from sqlalchemy.dialects.postgresql import insert
    else:
        raise ValueError('Unsupported scan report database')
    inserted = await db.execute(insert(ScanEvidenceHistory).values(
        content_sha256=hashlib.sha256(values['envelope_json'].encode('utf-8')).hexdigest(),
        recorded_at=_now(), schema_version=1, **values,
    ).on_conflict_do_nothing(index_elements=['source', 'source_id', 'content_sha256'])
        .returning(ScanEvidenceHistory.id))
    return inserted.scalar_one_or_none() is not None


_SCAN_WRITE_LOST = ('the scan report write (begin, finish or startup recovery) is rolled back. '
                    'Kill switch: SCAN_EVIDENCE_HISTORY_ENABLED=False.')


async def record_report(db: AsyncSession, row: ScanReport, *,
                        on_failure: str = _SCAN_WRITE_LOST) -> bool:
    """Copy one flushed, terminal report row; False when it is already recorded.
    Runs in the caller's open transaction and never commits. on_failure ends the
    error log: what the caller loses when this write fails."""
    if row.status not in TERMINAL_STATES:
        raise ValueError('Only a terminal report can be recorded')
    run_id, category = row.id, row.category
    try:
        return await _insert(
            db, source='scan_report', source_id=run_id, category=category,
            generation=row.generation, status=row.status, envelope_json=row.envelope_json)
    except Exception as error:
        # Class name only. No exception text or traceback: database errors carry the payload.
        logger.error('scan_evidence_history write failed for run %s (category %s): %s; %s',
                     run_id, category, type(error).__name__, on_failure)
        raise


async def import_existing(db: AsyncSession, *, dry_run: bool = False) -> dict:
    """Copy the evidence that already exists: every terminal scan report and the
    safe get_legacy entry of every legacy session. One transaction, sources only
    read, repeatable. Works with retention off. dry_run counts, then rolls back."""
    reports = {'inserted': 0, 'already_present': 0, 'skipped_running': 0}
    sessions = {'inserted': 0, 'already_present': 0}

    def count(counts, inserted):
        counts['inserted' if inserted else 'already_present'] += 1

    try:
        async with db.begin() as transaction:
            for row in (await db.execute(select(ScanReport).order_by(
                    ScanReport.category, ScanReport.generation)
                    .execution_options(populate_existing=True))).scalars().all():
                if row.status == 'running':
                    reports['skipped_running'] += 1
                    continue
                count(reports, await record_report(db, row, on_failure='the import is rolled back.'))
            for entry in await scan_reports.get_legacy(db):
                count(sessions, await _insert(
                    db, source='legacy_session', source_id=entry['legacy_id'],
                    category=entry['category'], generation=None, status=entry['status'],
                    envelope_json=_encode(entry)))
            if dry_run:
                await transaction.rollback()
    except Exception as error:
        logger.error('scan_evidence_history import failed; rolled back, nothing written.')
        if isinstance(error, SQLAlchemyError):
            raise ScanReportStorageError('Scan report storage unavailable') from None
        raise
    return {'scan_report': reports, 'legacy_session': sessions}


async def entries_for(db: AsyncSession, *, source: str, source_id: str) -> list[dict]:
    """Every history row for one source id, oldest first. Reads only."""
    table = ScanEvidenceHistory.__table__
    rows = await db.execute(select(table).where(
        table.c.source == source, table.c.source_id == source_id).order_by(table.c.id))
    return [dict(row) for row in rows.mappings()]
