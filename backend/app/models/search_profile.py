"""Saved scan-parameter search profiles (MOBILE-P0 T6, #729).

`snapshot` is OPAQUE: the client's whole snapshot object, stored verbatim and
returned unchanged, so a field this backend (or an older client) does not know
is never dropped. `schema_version` is the client's snapshot schema version.
`id` is client-generated and stable: scan-schedule entries reference it as
`profile_id`, so the server never mints a new one.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Column, DateTime, Integer, String

from app.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class SearchProfileModel(Base):
    __tablename__ = 'search_profiles'

    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    snapshot = Column(JSON, nullable=False)
    schema_version = Column(Integer, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_now)
