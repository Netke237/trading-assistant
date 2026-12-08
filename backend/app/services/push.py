"""Web Push for the phone app (MOBILE-P2-SCAN-JOBS T5).

SSRF defence: a subscription endpoint is an arbitrary URL the phone hands us and the
backend later POSTs to, so it is accepted only as https, port 443, no userinfo, no IP
literal, host on the fixed push-service allowlist; the sender re-checks the host at send
time, resolves it and refuses any non-public address, and never follows redirects.
(A resolve-then-connect gap remains in principle; the host allowlist is what bounds it.)

Payloads carry the fixed notice text only (counts and labels), never exception text;
`last_error` holds fixed codes only. The one real HTTP call is `_http_send` (pywebpush,
imported lazily); tests replace it and `_resolve`.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import ipaddress
import json
import logging
import re
import uuid
from urllib.parse import urlsplit

from sqlalchemy import delete, func, select

from app.config import get_settings
from app.models.push_subscription import PushSubscription

logger = logging.getLogger(__name__)

MAX_SUBSCRIPTIONS = 10
MAX_ENDPOINT = 512
MAX_P256DH = 128
MAX_AUTH = 64
SEND_TIMEOUT = 10

_EXACT_HOSTS = ("fcm.googleapis.com", "web.push.apple.com")
_SUFFIX_HOSTS = (".push.services.mozilla.com", ".notify.windows.com")
_URL_CHARS = re.compile(r"[\x21-\x7e]+")                      # printable ASCII, no space/control
_B64URL = re.compile(r"[A-Za-z0-9_-]+={0,2}")


class InvalidSubscription(ValueError):
    """Carries a fixed message, safe to return to the client."""


def vapid_config() -> tuple[str, str, str] | None:
    s = get_settings()
    values = (s.PUSH_VAPID_PUBLIC_KEY.strip(), s.PUSH_VAPID_PRIVATE_KEY.strip(), s.PUSH_VAPID_SUBJECT.strip())
    return values if all(values) else None


def host_allowed(host: str) -> bool:
    host = host.lower()
    try:
        ipaddress.ip_address(host.strip("[]"))
        return False                                           # IP literal
    except ValueError:
        pass
    if host in _EXACT_HOSTS:
        return True
    return any(host.endswith(sfx) and len(host) > len(sfx) and not host.startswith(".") for sfx in _SUFFIX_HOSTS)


def validate_endpoint(endpoint: str) -> str:
    if not isinstance(endpoint, str) or not endpoint or len(endpoint) > MAX_ENDPOINT or not _URL_CHARS.fullmatch(endpoint) \
            or "\\" in endpoint:
        raise InvalidSubscription("invalid endpoint")
    try:
        parts = urlsplit(endpoint)
        port = parts.port
    except ValueError:
        raise InvalidSubscription("invalid endpoint") from None
    if parts.scheme != "https":
        raise InvalidSubscription("endpoint must be https")
    if "@" in parts.netloc or parts.username is not None or parts.password is not None:
        raise InvalidSubscription("endpoint must not contain credentials")
    if port not in (None, 443):
        raise InvalidSubscription("endpoint port not allowed")
    if not parts.hostname or not host_allowed(parts.hostname):
        raise InvalidSubscription("endpoint host not allowed")
    return endpoint


def _validate_key(value: str, max_len: int, byte_len: int, lead: int | None = None) -> str:
    if not isinstance(value, str) or not value or len(value) > max_len or not _B64URL.fullmatch(value):
        raise InvalidSubscription("invalid key")
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (binascii.Error, ValueError):
        raise InvalidSubscription("invalid key") from None
    if len(raw) != byte_len or (lead is not None and raw[0] != lead):
        raise InvalidSubscription("invalid key")
    return value


def validate_keys(p256dh: str, auth: str) -> tuple[str, str]:
    return _validate_key(p256dh, MAX_P256DH, 65, 0x04), _validate_key(auth, MAX_AUTH, 16)


class CapReached(Exception):
    pass


async def upsert_subscription(db, endpoint: str, p256dh: str, auth: str) -> None:
    row = (await db.execute(select(PushSubscription).where(PushSubscription.endpoint == endpoint))).scalar_one_or_none()
    if row is not None:
        row.p256dh, row.auth, row.last_error = p256dh, auth, None
    else:
        count = (await db.execute(select(func.count()).select_from(PushSubscription))).scalar_one()
        if count >= MAX_SUBSCRIPTIONS:
            raise CapReached()
        db.add(PushSubscription(id=uuid.uuid4().hex, endpoint=endpoint, p256dh=p256dh, auth=auth))
    await db.commit()


async def remove_subscription(db, endpoint: str) -> None:
    await db.execute(delete(PushSubscription).where(PushSubscription.endpoint == endpoint))
    await db.commit()


# ── sender ───────────────────────────────────────────────────────────────────

def _resolve(host: str) -> list[str]:
    import socket
    return sorted({info[4][0] for info in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)})


def _public(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return not (addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_multicast
                or addr.is_reserved or addr.is_unspecified or not addr.is_global)


def _http_send(subscription_info: dict, payload: str, vapid: tuple[str, str, str]) -> int:
    """The one real HTTP call: pywebpush, imported lazily, redirects disabled. Returns the HTTP status."""
    import requests
    from pywebpush import WebPushException, webpush

    class _NoRedirectSession(requests.Session):
        def request(self, method, url, **kwargs):
            kwargs["allow_redirects"] = False
            return super().request(method, url, **kwargs)

    session = _NoRedirectSession()
    try:
        resp = webpush(subscription_info=subscription_info, data=payload, vapid_private_key=vapid[1],
                       vapid_claims={"sub": vapid[2]}, timeout=SEND_TIMEOUT, requests_session=session)
        return int(resp.status_code)
    except WebPushException as exc:
        response = getattr(exc, "response", None)
        if response is not None and getattr(response, "status_code", None):
            return int(response.status_code)
        raise
    finally:
        session.close()


async def _send_one(sub: PushSubscription, payload: str, vapid) -> tuple[str, str | None]:
    """('ok'|'gone'|'error', fixed error code)."""
    try:
        parts = urlsplit(sub.endpoint)
        validate_endpoint(sub.endpoint)
    except (InvalidSubscription, ValueError):
        return "error", "blocked_host"
    try:
        ips = await asyncio.to_thread(_resolve, parts.hostname)
    except Exception:
        return "error", "blocked_address"
    if not ips or not all(_public(ip) for ip in ips):
        return "error", "blocked_address"
    info = {"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}}
    try:
        status = await asyncio.to_thread(_http_send, info, payload, vapid)
    except Exception:
        return "error", "send_failed"
    if status in (404, 410):
        return "gone", None
    if 200 <= status < 300:
        return "ok", None
    return "error", f"http_{status}"[:32]


_JOB_ID = re.compile(r"[0-9a-f]{32}")
_RUN_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


async def send_to_all(subject: str, plain: str, job_id: str) -> None:
    """Push a phone job's fixed notice text; the click opens `#/scan/<job_id>`.
    A job id that is not exactly 32 lowercase hex sends nothing."""
    if not isinstance(job_id, str) or not _JOB_ID.fullmatch(job_id):
        logger.warning("push: refused a malformed job id")
        return
    await _send_all(subject, plain, f"#/scan/{job_id}")


async def send_scheduled_run(subject: str, plain: str, run_id: str) -> None:
    """Push a scheduled run's fixed notice text (MOBILE-SCHEDULED-RESULTS D1); the click
    opens `#/scan/scheduled/<run_id>`. A run id that is not the canonical lowercase uuid
    text sends nothing."""
    if not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id):
        logger.warning("push: refused a malformed scheduled run id")
        return
    await _send_all(subject, plain, f"#/scan/scheduled/{run_id}")


async def _send_all(subject: str, plain: str, url: str) -> None:
    """Push the fixed notice text to every stored subscription. Never raises for a send
    problem (the caller still wraps it); a dead subscription (404/410) is dropped."""
    vapid = vapid_config()
    if vapid is None:
        return
    from app import database
    payload = json.dumps({"title": subject, "body": plain, "url": url})
    async with database.AsyncSessionLocal() as db:
        subs = (await db.execute(select(PushSubscription))).scalars().all()
        for sub in subs:
            outcome, code = await _send_one(sub, payload, vapid)
            if outcome == "gone":
                await db.delete(sub)
            else:
                sub.last_error = code
        await db.commit()
