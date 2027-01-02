"""/api/phone-orders: orders from the phone (MOBILE-P3-PAPER-TRADE T4/T5,
plan 2026-12-11 section 3; live review MOBILE-P4, plan 2027-01-01 section 3.5). Mounted by create_app() together with mobile auth.

Every route resolves the passkey session itself, so a direct request from the PC
or the LAN without one is refused too, and every POST checks the Origin header.
The bodies take references and choices only: any other field is a 422.

A refusal is `{"detail": <plain message>, "code": <stable code>}`.
GET /checks/{origin}/{id}/{symbol} is the read-only order check: run_gates for
the card's contract and its alternatives, 200 for every outcome.
Services: app/services/phone_order.py. Only /confirm places an order, and only
after a passkey confirmation; /{rec_id}/cancel and /reconcile need the session
alone, because they only remove risk.
"""
from __future__ import annotations

import json
import re
from typing import Annotated, Any, Literal, Optional, Union

from fastapi import APIRouter, Depends, Path, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.database import get_db
from app.routers.mobile_auth import _check_origin, _require_session
from app.services import mobile_auth
from app.services import phone_order as orders

router = APIRouter(prefix="/api/phone-orders", tags=["phone-orders"])

Method = Literal["ladder", "arithmetic", "monte_carlo", "barrier_race"]
ContractChoice = Union[Literal["auto"], Annotated[StrictInt, Field(ge=0, le=19)]]
_REC_ID = re.compile(r"REC-[0-9]{13}-[A-Z0-9]{4}")     # the shape the preview mints


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class CardRefIn(_Strict):
    origin: Literal["manual", "phone", "schedule"]
    id: str = Field(min_length=1, max_length=64)
    symbol: str = Field(min_length=1, max_length=15)


class ExitMethodsBody(_Strict):
    ref: CardRefIn
    contract: ContractChoice
    method: Method


class PickIn(_Strict):
    result_id: str = Field(min_length=1, max_length=64)
    method: Method
    row: Optional[Annotated[StrictInt, Field(ge=0)]]
    stop_basis: Literal["stock", "premium"]


class PreviewBody(_Strict):
    ref: CardRefIn
    contract: ContractChoice
    order_type: Literal["LMT", "MKT"]
    quantity: Optional[Annotated[StrictInt, Field(ge=1)]] = None
    pick: Optional[PickIn] = None
    confirm_reject: StrictBool = False
    action: Literal["order", "track"]
    account: Literal["paper", "live"] = "paper"
    confirm_live: StrictBool = False

    @model_validator(mode="after")
    def _track_is_paper(self):
        if self.action == "track" and self.account != "paper":
            raise ValueError("Track only has no broker account.")
        return self


class ConfirmBody(_Strict):
    draft_id: str = Field(min_length=1, max_length=64)
    assertion: dict[str, Any]


async def _session(
    request: Request, db: AsyncSession = Depends(get_db), settings: Settings = Depends(get_settings),
) -> str | JSONResponse:
    """The session's credential id, or the refusal to send."""
    try:
        if request.method == "POST":
            _check_origin(request, settings)
        return await _require_session(request, db)
    except mobile_auth.MobileAuthError as exc:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


def _refusal(exc: orders.PhoneOrderRefused) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"detail": exc.message, "code": exc.code})


@router.post("/exit-methods")
async def exit_methods(
    body: ExitMethodsBody, session=Depends(_session), db: AsyncSession = Depends(get_db),
):
    if isinstance(session, JSONResponse):
        return session
    try:
        result = await orders.compute_exit_method(
            db, body.ref.model_dump(), body.contract, body.method, session)
    except orders.PhoneOrderRefused as exc:
        return _refusal(exc)
    return {
        "result_id": result.result_id, "method": result.method, "contract": result.option_symbol,
        "rows": result.rows, "expires_at": result.expires_at.isoformat(),
    }


@router.post("/preview")
async def preview(
    body: PreviewBody, session=Depends(_session), db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    if isinstance(session, JSONResponse):
        return session
    try:
        draft = await orders.build_preview(
            db, ref=body.ref.model_dump(), choice=body.contract, action=body.action,
            order_type=body.order_type, quantity=body.quantity,
            pick=body.pick.model_dump() if body.pick else None,
            confirm_reject=body.confirm_reject, credential_id=session,
            account=body.account, confirm_live=body.confirm_live)
    except orders.PhoneOrderRefused as exc:
        return _refusal(exc)
    options = await mobile_auth.begin_step_up(session, draft.draft_id, rp_id=settings.WEBAUTHN_RP_ID)
    return {**draft.review, "passkey": json.loads(options)}


@router.post("/confirm")
async def confirm(
    body: ConfirmBody, request: Request, session=Depends(_session), db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    if isinstance(session, JSONResponse):
        return session
    try:
        return await orders.confirm_order(
            db, body.draft_id, body.assertion, session, rp_id=settings.WEBAUTHN_RP_ID,
            origin=settings.WEBAUTHN_ORIGIN,
            source=request.client.host if request.client else "unknown")
    except orders.PhoneOrderRefused as exc:
        return _refusal(exc)


@router.get("/checks/{origin}/{id}/{symbol}")
async def order_check(
    origin: Literal["manual", "phone", "schedule"],
    id: Annotated[str, Path(min_length=1, max_length=64)],
    symbol: Annotated[str, Path(min_length=1, max_length=15)],
    session=Depends(_session), db: AsyncSession = Depends(get_db),
):
    """Whether the card can be ordered now, and why not (the same limits as
    CardRefIn). Reads only: no draft, no step-up, no row, no broker."""
    if isinstance(session, JSONResponse):
        return session
    return await orders.check_order(db, {"origin": origin, "id": id, "symbol": symbol})


@router.get("")
async def list_orders(session=Depends(_session), db: AsyncSession = Depends(get_db)):
    if isinstance(session, JSONResponse):
        return session
    return {"orders": await orders.list_orders(db)}


@router.get("/live")          # before /{rec_id}, which would take "live" as an id
async def live_state(session=Depends(_session), db: AsyncSession = Depends(get_db)):
    """The live switch and today's caps. Reads only; no broker."""
    if isinstance(session, JSONResponse):
        return session
    return await orders.live_state(db)


def _unknown_rec_id() -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": "No such order.", "code": "not_found"})


@router.get("/{rec_id}")
async def order_status(rec_id: str, session=Depends(_session), db: AsyncSession = Depends(get_db)):
    if isinstance(session, JSONResponse):
        return session
    if not _REC_ID.fullmatch(rec_id):
        return _unknown_rec_id()
    return await orders.order_status(db, rec_id)


@router.post("/{rec_id}/cancel")
async def cancel(rec_id: str, session=Depends(_session), db: AsyncSession = Depends(get_db)):
    if isinstance(session, JSONResponse):
        return session
    if not _REC_ID.fullmatch(rec_id):
        return _unknown_rec_id()
    try:
        return await orders.cancel_order(db, rec_id)
    except orders.PhoneOrderRefused as exc:
        return _refusal(exc)


@router.post("/{rec_id}/reconcile")
async def reconcile(rec_id: str, session=Depends(_session), db: AsyncSession = Depends(get_db)):
    if isinstance(session, JSONResponse):
        return session
    if not _REC_ID.fullmatch(rec_id):
        return _unknown_rec_id()
    try:
        return await orders.reconcile_order(db, rec_id)
    except orders.PhoneOrderRefused as exc:
        return _refusal(exc)
