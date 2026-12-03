"""/api/mobile-auth: passkey enrolment, login and session (MOBILE-P1A T1,
design sections 2 and 3). Mounted by create_app() only when mobile access is
fully configured (config.mobile_auth_enabled).

Every POST checks that the Origin header equals WEBAUTHN_ORIGIN (403 otherwise;
an empty setting never matches, so the check fails closed). Failed enrolment
codes and failed logins are rate limited per source address (5 per minute, 429).
The session cookie is HttpOnly; Secure; SameSite=Lax and host-only.
"""
from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Body, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.database import get_db
from app.services import mobile_auth as svc

router = APIRouter(prefix="/api/mobile-auth", tags=["mobile-auth"])

MAX_LABEL_LEN = 100


class RegisterBeginBody(BaseModel):
    code: str = Field(min_length=1, max_length=32)


class RegisterFinishBody(BaseModel):
    code: str = Field(min_length=1, max_length=32)
    label: str = Field(max_length=MAX_LABEL_LEN)
    credential: dict[str, Any]

    @field_validator("label")
    @classmethod
    def _label(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("label must not be empty")
        return v


class LoginFinishBody(BaseModel):
    credential: dict[str, Any]


def _error(exc: svc.MobileAuthError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


def _source(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _check_origin(request: Request, settings: Settings) -> None:
    expected = settings.WEBAUTHN_ORIGIN
    given = request.headers.get("origin", "")
    if not expected or not hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8")):
        raise svc.MobileAuthError(403, "Origin not allowed.")


def _token(request: Request) -> str | None:
    return request.cookies.get(svc.SESSION_COOKIE)


async def _require_session(request: Request, db: AsyncSession) -> str:
    credential_id = await svc.lookup_session(db, _token(request))
    if credential_id is None:
        raise svc.MobileAuthError(401, "No valid session.")
    return credential_id


@router.post("/register/begin")
async def register_begin(
    body: RegisterBeginBody, request: Request,
    db: AsyncSession = Depends(get_db), settings: Settings = Depends(get_settings),
):
    source = _source(request)
    try:
        _check_origin(request, settings)
        svc.limiter.check(source)
        try:
            options = await svc.begin_registration(db, body.code, rp_id=settings.WEBAUTHN_RP_ID)
        except svc.MobileAuthError as exc:
            if exc.status_code == 400:
                svc.limiter.fail(source)
            raise
    except svc.MobileAuthError as exc:
        return _error(exc)
    return Response(content=options, media_type="application/json")


@router.post("/register/finish")
async def register_finish(
    body: RegisterFinishBody, request: Request,
    db: AsyncSession = Depends(get_db), settings: Settings = Depends(get_settings),
):
    source = _source(request)
    try:
        _check_origin(request, settings)
        svc.limiter.check(source)
        try:
            await svc.finish_registration(
                db, body.code, body.label, body.credential,
                rp_id=settings.WEBAUTHN_RP_ID, origin=settings.WEBAUTHN_ORIGIN)
        except svc.MobileAuthError as exc:
            if exc.status_code == 400:
                svc.limiter.fail(source)
            raise
    except svc.MobileAuthError as exc:
        return _error(exc)
    return {"ok": True}


@router.post("/login/begin")
async def login_begin(
    request: Request, body: dict[str, Any] | None = Body(default=None),
    settings: Settings = Depends(get_settings),
):
    try:
        _check_origin(request, settings)
        options = await svc.begin_login(rp_id=settings.WEBAUTHN_RP_ID)
    except svc.MobileAuthError as exc:
        return _error(exc)
    return Response(content=options, media_type="application/json")


@router.post("/login/finish")
async def login_finish(
    body: LoginFinishBody, request: Request,
    db: AsyncSession = Depends(get_db), settings: Settings = Depends(get_settings),
):
    source = _source(request)
    try:
        _check_origin(request, settings)
        svc.limiter.check(source)
        try:
            result = await svc.finish_login(
                db, body.credential, rp_id=settings.WEBAUTHN_RP_ID,
                origin=settings.WEBAUTHN_ORIGIN, session_days=settings.MOBILE_SESSION_DAYS)
        except svc.MobileAuthError as exc:
            if exc.status_code == 400:
                svc.limiter.fail(source)
            raise
    except svc.MobileAuthError as exc:
        return _error(exc)
    response = JSONResponse({"ok": True})
    response.set_cookie(
        svc.SESSION_COOKIE, result.token,
        max_age=settings.MOBILE_SESSION_DAYS * 86400,
        path="/", httponly=True, secure=True, samesite="lax",
    )
    return response


@router.get("/session")
async def session_status(request: Request, db: AsyncSession = Depends(get_db)):
    try:
        await _require_session(request, db)
    except svc.MobileAuthError as exc:
        return _error(exc)
    return {"ok": True, "credentialCount": (await svc.count_all(db))["passkeys"]}


@router.post("/logout")
async def logout(
    request: Request, db: AsyncSession = Depends(get_db), settings: Settings = Depends(get_settings),
):
    try:
        _check_origin(request, settings)
    except svc.MobileAuthError as exc:
        return _error(exc)
    await svc.logout(db, _token(request))
    response = JSONResponse({"ok": True})
    response.delete_cookie(svc.SESSION_COOKIE, path="/", httponly=True, secure=True, samesite="lax")
    return response


@router.get("/passkeys")
async def passkeys(request: Request, db: AsyncSession = Depends(get_db)):
    try:
        await _require_session(request, db)
    except svc.MobileAuthError as exc:
        return _error(exc)
    return await svc.list_passkeys(db)
