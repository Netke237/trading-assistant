"""Phone-started scan jobs (MOBILE-P2-SCAN-JOBS T1).

Standalone base, like ScheduledScanRunBase: additive, nothing here touches the
shared Base. At most one live (queued/running) job per saved scan is enforced by
a partial unique index, written the way broker_attempt.py does it so the same
DDL works on SQLite and PostgreSQL. `error` holds only the fixed codes below,
never exception text.
"""
from sqlalchemy import CheckConstraint, Column, DateTime, Index, Integer, String, Text, text
from sqlalchemy.orm import DeclarativeBase

STATUSES = ("queued", "running", "succeeded", "failed", "cancelled", "interrupted")
LIVE_STATUSES = ("queued", "running")
ERROR_CODES = ("scan_failed", "cancelled", "interrupted", "legacy_cap_units")

_LIVE = "status IN ('queued', 'running')"


def _in_list(values):
    return ", ".join(f"'{v}'" for v in values)


class ScanJobBase(DeclarativeBase):
    pass


class ScanJob(ScanJobBase):
    __tablename__ = "scan_jobs"

    id = Column(String(32), primary_key=True)                 # uuid4 hex
    entry_id = Column(String, nullable=False)                 # scan-schedule entry id
    profile_id = Column(String, nullable=False)
    profile_name = Column(String, nullable=False)
    mode = Column(String(16), nullable=False)                 # 'options' | 'stocks'
    status = Column(String(16), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    error = Column(String(32), nullable=True)                 # fixed codes only
    candidate_count = Column(Integer, nullable=False, default=0)
    status_counts_json = Column(Text, nullable=True)          # {"PASS":n,"CAUTION":n,"REJECT":n}
    regime = Column(String, nullable=True)
    summary = Column(String, nullable=True)                   # e.g. "Bullish Swing"
    result_json = Column(Text, nullable=True)                 # persisted_result(...), success only
    __table_args__ = (
        CheckConstraint(f"status IN ({_in_list(STATUSES)})", name="ck_scan_jobs_status"),
        CheckConstraint(f"error IS NULL OR error IN ({_in_list(ERROR_CODES)})", name="ck_scan_jobs_error"),
        Index("ix_scan_jobs_finished_at", "finished_at"),
        Index("ix_scan_jobs_entry_id", "entry_id"),
        Index(
            "uq_scan_jobs_live_entry",
            "entry_id",
            unique=True,
            sqlite_where=text(_LIVE),
            postgresql_where=text(_LIVE),
        ),
    )
