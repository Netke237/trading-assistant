"""Web Push subscription endpoints (MOBILE-P2-SCAN-JOBS T5).

Unset PUSH_VAPID_* means push is disabled: every endpoint answers 503. Rejections carry
fixed messages only.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.services import push

router = APIRouter(prefix="/api/push", tags=["push"])


class Keys(BaseModel):
    p256dh: str = Field(max_length=push.MAX_P256DH)
    auth: str = Field(max_length=push.MAX_AUTH)


class SubscribeBody(BaseModel):
    endpoint: str = Field(max_length=push.MAX_ENDPOINT)
    keys: Keys


class UnsubscribeBody(BaseModel):
    endpoint: str = Field(max_length=push.MAX_ENDPOINT)


def _require_enabled() -> tuple[str, str, str]:
    cfg = push.vapid_config()
    if cfg is None:
        raise HTTPException(503, "Push notifications are not configured")
    return cfg


@router.get("/public-key")
async def public_key() -> dict:
    return {"publicKey": _require_enabled()[0]}


@router.post("/subscribe")
async def subscribe(body: SubscribeBody, db: AsyncSession = Depends(get_db)) -> dict:
    _require_enabled()
    try:
        endpoint = push.validate_endpoint(body.endpoint)
        p256dh, auth = push.validate_keys(body.keys.p256dh, body.keys.auth)
    except push.InvalidSubscription as exc:
        raise HTTPException(422, str(exc))
    try:
        await push.upsert_subscription(db, endpoint, p256dh, auth)
    except push.CapReached:
        raise HTTPException(409, f"At most {push.MAX_SUBSCRIPTIONS} push subscriptions")
    return {"ok": True}


@router.delete("/subscribe")
async def unsubscribe(body: UnsubscribeBody, db: AsyncSession = Depends(get_db)) -> dict:
    _require_enabled()
    await push.remove_subscription(db, body.endpoint)
    return {"ok": True}
