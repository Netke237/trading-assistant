"""Additive report storage; legacy scan_sessions are never rewritten."""
from sqlalchemy import Column, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase


class ScanReportBase(DeclarativeBase):
    pass


class ScanReport(ScanReportBase):
    __tablename__ = 'scan_reports'
    id = Column(String, primary_key=True)
    category = Column(String, nullable=False, index=True)
    generation = Column(Integer, nullable=False)
    status = Column(String, nullable=False)
    envelope_json = Column(Text, nullable=False)
    __table_args__ = (UniqueConstraint('category', 'generation'),)


class ScanReportHead(ScanReportBase):
    __tablename__ = 'scan_report_heads'
    category = Column(String, primary_key=True)
    generation = Column(Integer, nullable=False, default=0)
    latest_id = Column(String, nullable=True)
    usable_id = Column(String, nullable=True)


class ScanEvidenceHistory(ScanReportBase):
    """Append-only copies of terminal evidence (#943). No foreign keys: deleting a
    transient row must never cascade into history."""
    __tablename__ = 'scan_evidence_history'
    id = Column(Integer, primary_key=True, autoincrement=True)
    source = Column(String(32), nullable=False)  # 'scan_report' or 'legacy_session'
    source_id = Column(String, nullable=False)
    content_sha256 = Column(String(64), nullable=False)
    category = Column(String, nullable=False)
    generation = Column(Integer, nullable=True)
    status = Column(String, nullable=False)
    recorded_at = Column(String, nullable=False)
    schema_version = Column(Integer, nullable=False)
    envelope_json = Column(Text, nullable=False)
    __table_args__ = (
        UniqueConstraint('source', 'source_id', 'content_sha256', name='uq_scan_evidence_history_source'),
        Index('ix_scan_evidence_history_category_id', 'category', 'id'),
        {'sqlite_autoincrement': True},  # SQLite would otherwise reuse the highest id
    )
