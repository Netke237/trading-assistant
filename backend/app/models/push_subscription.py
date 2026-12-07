"""Web Push subscriptions of the phone app (MOBILE-P2-SCAN-JOBS T5).

Standalone base, like ScanJobBase: additive, nothing here touches the shared Base.
`endpoint` is unique; `last_error` holds only fixed codes (http_<status>,
send_failed, blocked_host, blocked_address), never exception text.
"""
from sqlalchemy import Column, DateTime, String, func
from sqlalchemy.orm import DeclarativeBase


class PushBase(DeclarativeBase):
    pass


class PushSubscription(PushBase):
    __tablename__ = "push_subscriptions"

    id = Column(String(32), primary_key=True)                 # uuid4 hex
    endpoint = Column(String(512), nullable=False, unique=True)
    p256dh = Column(String(128), nullable=False)
    auth = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    last_error = Column(String(32), nullable=True)
