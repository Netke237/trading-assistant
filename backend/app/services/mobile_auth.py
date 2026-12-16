"""Passkey (WebAuthn) enrolment, login and sessions for phone access
(MOBILE-P1A T1, design sections 2 and 3), and the per-order passkey step-up
(MOBILE-P3 plan section 3.5).

Rules that matter here:
- A session token and an enrolment code exist in the database only as their
  SHA-256 hex digest; the raw values are shown once (code on the mini PC
  console, token in the cookie) and never stored or logged.
- An enrolment code is single use even under simultaneous requests: the
  registration marks it used with a conditional UPDATE ... WHERE used_at IS
  NULL in the SAME transaction as the credential insert and checks the row
  count, so of N racing requests exactly one commits.
- Challenges live in memory for 5 minutes and are single use (popped on the
  first finish attempt, success or not). One worker, as the existing
  WEB_CONCURRENCY guard already assumes.
- A login needs the authenticator's sign count to increase whenever either
  side is non-zero; the stored count is advanced with a conditional UPDATE so
  two assertions carrying the same count cannot both pass.
- Every ceremony failure is a MobileAuthError(400) with a generic message,
  except a step-up failure: that is a StepUpError (403), because the phone
  treats a 400 from the login route as a rejected passkey and wipes its data.
- A step-up challenge (kind "order") is bound to one passkey and one draft id
  and creates no session.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from app.models.mobile_auth import MobileEnrolCode, MobilePasskey, MobileSession

SESSION_COOKIE = "bamendjou_session"
CODE_TTL = timedelta(minutes=10)
CHALLENGE_TTL = timedelta(minutes=5)
RP_NAME = "Bamendjou"
# One fixed owner: a single-user app. The handle is not a secret.
USER_HANDLE = b"bamendjou-owner"
USER_NAME = "owner"


class MobileAuthError(Exception):
    """A refusal that maps to an HTTP status (400 bad ceremony, 401, 429)."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _bad(detail: str = "Passkey ceremony failed.") -> MobileAuthError:
    return MobileAuthError(400, detail)


class StepUpError(MobileAuthError):
    """A refused passkey step-up: HTTP 403 with the stable code below."""

    code = "passkey_failed"

    def __init__(self, detail: str = "Passkey confirmation failed."):
        super().__init__(403, detail)


def _now(now: datetime | None) -> datetime:
    return now if now is not None else datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    # SQLite hands timezone-aware columns back naive; we only ever store UTC.
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


# ── in-memory runtime state ──────────────────────────────────────────────────

class ChallengeStore:
    """Single-use challenges with a 5-minute TTL, bounded in size."""

    def __init__(self, max_entries: int = 1000):
        self._max = max_entries
        self._items: dict[tuple[str, bytes], tuple[datetime, str | None]] = {}
        self._lock = threading.Lock()

    def _purge(self, now: datetime) -> None:
        for key in [k for k, (exp, _) in self._items.items() if exp <= now]:
            del self._items[key]

    def put(self, kind: str, challenge: bytes, *, code_hash: str | None = None, now: datetime | None = None) -> None:
        now = _now(now)
        with self._lock:
            self._purge(now)
            if len(self._items) >= self._max:
                raise MobileAuthError(429, "Too many pending sign-in attempts. Try again in a few minutes.")
            self._items[(kind, challenge)] = (now + CHALLENGE_TTL, code_hash)

    def pop(self, kind: str, challenge: bytes, *, now: datetime | None = None):
        """Consume the challenge. Returns (code_hash,) as a 1-tuple, or None."""
        now = _now(now)
        with self._lock:
            entry = self._items.pop((kind, challenge), None)
        if entry is None or entry[0] <= now:
            return None
        return (entry[1],)


class RateLimiter:
    """Failures per source inside a sliding window (default 5 per 60 s)."""

    def __init__(self, limit: int = 5, window_seconds: int = 60):
        self._limit = limit
        self._window = timedelta(seconds=window_seconds)
        self._failures: dict[str, list[datetime]] = {}
        self._lock = threading.Lock()

    def _recent(self, source: str, now: datetime) -> list[datetime]:
        kept = [t for t in self._failures.get(source, []) if now - t < self._window]
        if kept:
            self._failures[source] = kept
        else:
            self._failures.pop(source, None)
        return kept

    def check(self, source: str, *, now: datetime | None = None) -> None:
        now = _now(now)
        with self._lock:
            if len(self._recent(source, now)) >= self._limit:
                raise MobileAuthError(429, "Too many failed attempts. Wait a minute and try again.")

    def fail(self, source: str, *, now: datetime | None = None) -> None:
        now = _now(now)
        with self._lock:
            self._recent(source, now)
            self._failures.setdefault(source, []).append(now)


challenges = ChallengeStore()
limiter = RateLimiter()
# Failed order confirmations count here, so they never lock out sign-in.
step_up_limiter = RateLimiter()


def reset_runtime_state() -> None:
    """Forget pending challenges and failure counts (tests)."""
    with challenges._lock:
        challenges._items.clear()
    for bucket in (limiter, step_up_limiter):
        with bucket._lock:
            bucket._failures.clear()


# ── enrolment codes ──────────────────────────────────────────────────────────

async def create_enrol_code(db: AsyncSession, *, now: datetime | None = None) -> str:
    """A 6-digit code valid 10 minutes. Returned once; only its hash is stored."""
    now = _now(now)
    code = f"{secrets.randbelow(10 ** 6):06d}"
    await db.execute(insert(MobileEnrolCode).values(
        code_hash=sha256_hex(code), expires_at=now + CODE_TTL, used_at=None))
    await db.commit()
    return code


async def _code_is_valid(db: AsyncSession, code: str, now: datetime) -> bool:
    row = (await db.execute(
        select(MobileEnrolCode.code_hash).where(
            MobileEnrolCode.code_hash == sha256_hex(code),
            MobileEnrolCode.used_at.is_(None),
            MobileEnrolCode.expires_at > now,
        )
    )).first()
    return row is not None


# ── registration ─────────────────────────────────────────────────────────────

async def begin_registration(
    db: AsyncSession, code: str, *, rp_id: str, challenges: ChallengeStore = challenges,
    now: datetime | None = None,
) -> str:
    now = _now(now)
    if not await _code_is_valid(db, code, now):
        raise _bad("Enrolment code is invalid, expired or already used.")
    known = (await db.execute(select(MobilePasskey.credential_id))).scalars().all()
    options = generate_registration_options(
        rp_id=rp_id,
        rp_name=RP_NAME,
        user_id=USER_HANDLE,
        user_name=USER_NAME,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
        exclude_credentials=[PublicKeyCredentialDescriptor(id=base64url_to_bytes(c)) for c in known],
    )
    challenges.put("register", options.challenge, code_hash=sha256_hex(code), now=now)
    return options_to_json(options)


def _client_challenge(credential: dict) -> bytes:
    try:
        client_data = base64url_to_bytes(credential["response"]["clientDataJSON"])
        return base64url_to_bytes(json.loads(client_data)["challenge"])
    except Exception as exc:
        raise _bad() from exc


async def finish_registration(
    db: AsyncSession, code: str, label: str, credential: dict, *, rp_id: str, origin: str,
    challenges: ChallengeStore = challenges, now: datetime | None = None,
) -> None:
    now = _now(now)
    challenge = _client_challenge(credential)
    popped = challenges.pop("register", challenge, now=now)
    # The challenge is bound to the code it was issued for; compare in constant time.
    if popped is None or not hmac.compare_digest(popped[0] or "", sha256_hex(code)):
        raise _bad()
    try:
        verified = verify_registration_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=rp_id,
            expected_origin=origin,
            require_user_verification=True,
        )
    except Exception as exc:
        raise _bad() from exc

    # Burn the code and insert the credential in ONE transaction. The conditional
    # UPDATE is the single-use gate: of N racing requests only one matches a row.
    try:
        burned = await db.execute(
            update(MobileEnrolCode)
            .where(
                MobileEnrolCode.code_hash == sha256_hex(code),
                MobileEnrolCode.used_at.is_(None),
                MobileEnrolCode.expires_at > now,
            )
            .values(used_at=now)
        )
        if burned.rowcount != 1:
            await db.rollback()
            raise _bad("Enrolment code is invalid, expired or already used.")
        await db.execute(insert(MobilePasskey).values(
            id=str(uuid.uuid4()),
            credential_id=bytes_to_base64url(verified.credential_id),
            public_key=verified.credential_public_key,
            sign_count=verified.sign_count,
            label=label,
            created_at=now,
            last_used_at=None,
        ))
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise _bad("This passkey is already registered.") from exc
    except MobileAuthError:
        raise
    except Exception:
        await db.rollback()
        raise


# ── login and sessions ───────────────────────────────────────────────────────

async def begin_login(
    *, rp_id: str, challenges: ChallengeStore = challenges, now: datetime | None = None,
) -> str:
    # No allow-list: the phone offers its discoverable passkey (no username).
    options = generate_authentication_options(
        rp_id=rp_id, user_verification=UserVerificationRequirement.REQUIRED)
    challenges.put("login", options.challenge, now=_now(now))
    return options_to_json(options)


def _sign_count_ok(new_count: int, stored_count: int) -> bool:
    """The count must increase whenever either side is non-zero."""
    return (new_count == 0 and stored_count == 0) or new_count > stored_count


@dataclass(frozen=True)
class LoginResult:
    token: str
    expires_at: datetime
    credential_id: str


async def finish_login(
    db: AsyncSession, credential: dict, *, rp_id: str, origin: str, session_days: int,
    challenges: ChallengeStore = challenges, now: datetime | None = None,
) -> LoginResult:
    now = _now(now)
    challenge = _client_challenge(credential)
    if challenges.pop("login", challenge, now=now) is None:
        raise _bad()
    credential_id = credential.get("id") if isinstance(credential, dict) else None
    if not isinstance(credential_id, str):
        raise _bad()
    row = (await db.execute(
        select(MobilePasskey).where(MobilePasskey.credential_id == credential_id)
    )).scalar_one_or_none()
    if row is None:
        raise _bad()
    stored_count = int(row.sign_count)
    try:
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=rp_id,
            expected_origin=origin,
            credential_public_key=bytes(row.public_key),
            credential_current_sign_count=stored_count,
            require_user_verification=True,
        )
    except Exception as exc:
        raise _bad() from exc

    new_count = int(verified.new_sign_count)
    if not _sign_count_ok(new_count, stored_count):
        raise _bad()

    token = secrets.token_urlsafe(32)          # 32 random bytes
    expires_at = now + timedelta(days=session_days)
    try:
        advanced = await db.execute(
            update(MobilePasskey)
            .where(MobilePasskey.id == row.id, MobilePasskey.sign_count == stored_count)
            .values(sign_count=new_count, last_used_at=now)
        )
        if advanced.rowcount != 1:
            await db.rollback()
            raise _bad()
        await db.execute(delete(MobileSession).where(MobileSession.expires_at <= now))
        await db.execute(insert(MobileSession).values(
            token_hash=sha256_hex(token), credential_id=row.credential_id,
            created_at=now, expires_at=expires_at))
        await db.commit()
    except MobileAuthError:
        raise
    except Exception:
        await db.rollback()
        raise
    return LoginResult(token=token, expires_at=expires_at, credential_id=row.credential_id)


# ── step-up: one passkey confirmation per order ──────────────────────────────

def _step_up_binding(credential_id: str, binding: str) -> str:
    # JSON keeps the two parts unambiguous.
    return sha256_hex(json.dumps([credential_id, binding]))


async def begin_step_up(
    credential_id: str, binding: str, *, rp_id: str,
    challenges: ChallengeStore = challenges, now: datetime | None = None,
) -> str:
    """Request options (JSON) for confirming `binding` (the draft id) with the
    session's own passkey. Raises MobileAuthError(429) when too many
    challenges are pending."""
    options = generate_authentication_options(
        rp_id=rp_id,
        allow_credentials=[PublicKeyCredentialDescriptor(id=base64url_to_bytes(credential_id))],
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    challenges.put(
        "order", options.challenge,
        code_hash=_step_up_binding(credential_id, binding), now=_now(now))
    return options_to_json(options)


async def finish_step_up(
    db: AsyncSession, assertion: dict, credential_id: str, binding: str, *, rp_id: str,
    origin: str, challenges: ChallengeStore = challenges, now: datetime | None = None,
) -> None:
    """Verify the assertion for this passkey and this draft; raise StepUpError
    otherwise. The challenge is consumed on the first attempt, success or not.
    On success the stored sign count is advanced and committed; no session is
    created."""
    now = _now(now)
    try:
        challenge = _client_challenge(assertion)
    except MobileAuthError as exc:
        raise StepUpError() from exc
    popped = challenges.pop("order", challenge, now=now)
    if popped is None or not hmac.compare_digest(
            popped[0] or "", _step_up_binding(credential_id, binding)):
        raise StepUpError()
    if assertion.get("id") != credential_id:
        raise StepUpError()
    row = (await db.execute(
        select(MobilePasskey).where(MobilePasskey.credential_id == credential_id)
    )).scalar_one_or_none()
    if row is None:
        raise StepUpError()
    stored_count = int(row.sign_count)
    try:
        verified = verify_authentication_response(
            credential=assertion,
            expected_challenge=challenge,
            expected_rp_id=rp_id,
            expected_origin=origin,
            credential_public_key=bytes(row.public_key),
            credential_current_sign_count=stored_count,
            require_user_verification=True,
        )
    except Exception as exc:
        raise StepUpError() from exc

    new_count = int(verified.new_sign_count)
    if not _sign_count_ok(new_count, stored_count):
        raise StepUpError()
    try:
        advanced = await db.execute(
            update(MobilePasskey)
            .where(MobilePasskey.id == row.id, MobilePasskey.sign_count == stored_count)
            .values(sign_count=new_count, last_used_at=now)
        )
        if advanced.rowcount != 1:
            await db.rollback()
            raise StepUpError()
        await db.commit()
    except MobileAuthError:
        raise
    except Exception:
        await db.rollback()
        raise


async def lookup_session(db: AsyncSession, token: str | None, *, now: datetime | None = None) -> str | None:
    """The credential id behind a valid, unexpired session token, else None.
    A session whose passkey no longer exists is not valid."""
    if not token:
        return None
    now = _now(now)
    row = (await db.execute(
        select(MobileSession.credential_id)
        .join(MobilePasskey, MobilePasskey.credential_id == MobileSession.credential_id)
        .where(MobileSession.token_hash == sha256_hex(token), MobileSession.expires_at > now)
    )).first()
    return row[0] if row else None


async def logout(db: AsyncSession, token: str | None) -> None:
    if not token:
        return
    await db.execute(delete(MobileSession).where(MobileSession.token_hash == sha256_hex(token)))
    await db.commit()


# ── listing and reset ────────────────────────────────────────────────────────

def _iso(value: datetime | None) -> str | None:
    value = _aware(value)
    return value.isoformat() if value else None


async def list_passkeys(db: AsyncSession) -> list[dict]:
    rows = (await db.execute(select(MobilePasskey).order_by(MobilePasskey.created_at))).scalars().all()
    return [
        {"id": r.id, "label": r.label, "createdAt": _iso(r.created_at), "lastUsedAt": _iso(r.last_used_at)}
        for r in rows
    ]


async def count_all(db: AsyncSession) -> dict[str, int]:
    counts = {}
    for name, model in (("passkeys", MobilePasskey), ("sessions", MobileSession), ("codes", MobileEnrolCode)):
        counts[name] = (await db.execute(select(func.count()).select_from(model))).scalar_one()
    return counts


async def reset_all(db: AsyncSession) -> dict[str, int]:
    """Delete every passkey, session and enrolment code in ONE transaction, then
    re-count after the commit and return what is really left."""
    try:
        await db.execute(delete(MobileSession))
        await db.execute(delete(MobilePasskey))
        await db.execute(delete(MobileEnrolCode))
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return await count_all(db)
