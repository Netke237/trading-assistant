"""Verdict history of the Analysis page (ANALYSIS-REDESIGN-P1 T13, #914).

Standalone base, like PushBase: additive, nothing here touches the shared Base. Append-only:
the app only ever inserts rows (never updates or deletes). One row per analysis whose snapshot
differs from the latest row of the same key (symbol, horizon, direction, strategy, scoring
version). `content_hash` is a hash of the verdict, its lanes, its inputs and the data dates;
it is what the dedupe compares. Lanes and inputs are JSON text (portable across SQLite and
PostgreSQL), written by app/services/verdict_history.py.
"""
from sqlalchemy import Column, Date, DateTime, Index, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase


class VerdictHistoryBase(DeclarativeBase):
    pass


class VerdictHistory(VerdictHistoryBase):
    __tablename__ = "verdict_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(32), nullable=False)
    analyzed_at = Column(DateTime(timezone=True), nullable=False)
    horizon = Column(String(32), nullable=False)
    direction = Column(String(16), nullable=False)
    strategy = Column(String(64), nullable=False)
    verdict = Column(String(16), nullable=False)
    lanes_json = Column(Text, nullable=False)
    inputs_json = Column(Text, nullable=False)
    scoring_version = Column(String(32), nullable=False)
    prices_as_of = Column(Date, nullable=True)
    eps_as_of = Column(Date, nullable=True)
    earnings_date = Column(Date, nullable=True)
    content_hash = Column(String(64), nullable=False)

    __table_args__ = (
        Index("ix_verdict_history_key", "symbol", "horizon", "direction", "strategy", "scoring_version", "id"),
    )
