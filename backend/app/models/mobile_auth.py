"""Passkeys, sessions and enrolment codes for phone access (MOBILE-P1A T1).

Own declarative base (like ScanReportBase) so the SQLite additive bootstrap in
main.lifespan can create exactly these three tables, and only when mobile
access is configured. Secrets are never stored: a session token and an
enrolment code are kept only as their SHA-256 hex digest. No foreign keys: the
session lookup joins on credential_id, so a session dies with its passkey.
"""
from __future__ import annotations

from sqlalchemy import BigInteger, Column, DateTime, LargeBinary, String
from sqlalchemy.orm import DeclarativeBase


class MobileAuthBase(DeclarativeBase):
    pass


class MobilePasskey(MobileAuthBase):
    __tablename__ = "mobile_passkeys"

    id = Column(String(36), primary_key=True)
    # base64url of the authenticator's credential id
    credential_id = Column(String(1024), nullable=False, unique=True)
    public_key = Column(LargeBinary, nullable=False)
    # A WebAuthn signature counter is an unsigned 32-bit integer.
    sign_count = Column(BigInteger, nullable=False)
    label = Column(String(100), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False)
    last_used_at = Column(DateTime(timezone=True), nullable=True)


class MobileSession(MobileAuthBase):
    __tablename__ = "mobile_sessions"

    token_hash = Column(String(64), primary_key=True)
    credential_id = Column(String(1024), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)


class MobileEnrolCode(MobileAuthBase):
    __tablename__ = "mobile_enrol_codes"

    code_hash = Column(String(64), primary_key=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)
