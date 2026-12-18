"""MobileAuthGuard: the edge classification and passkey-session gate for phone
access (MOBILE-P1A T2, design section 1 of
docs/superpowers/plans/2026-12-01-mobile-p1a-access-backend-plan.md).

Pure ASGI (not BaseHTTPMiddleware), covering `http` and `websocket` scopes.
Added in create_app() BETWEEN NonFiniteJsonGuard and CORSMiddleware, so CORS
stays outermost and a 401/403 from here still carries the CORS headers.

Two modes, decided once at startup (`build_policy`):

* Inactive (no MOBILE_* / WEBAUTHN_* setting anywhere): the desktop as it has
  always been, with ONE exception. A request carrying X-Forwarded-For,
  X-Forwarded-Host, Forwarded or X-Real-IP is refused 403, so a Caddy started
  before the .env exists can never present proxied traffic as the desktop.
* Active (any such setting present): the table below. The edge secret must be
  32+ characters or the app refuses to start.

An EDGE request carries `X-Bamendjou-Edge` equal to MOBILE_EDGE_SECRET
(hmac.compare_digest). Caddy sets it with header_up on every request it proxies,
replacing whatever the client sent. Everything else is DIRECT.

Rules, checked in this order (an edge request is judged after the direct ones):

  direct, forwarded header or Host == MOBILE_API_HOST ... 403, any source
  direct, peer in MOBILE_TRUSTED_NETS (+ loopback) ....... passes as today
  direct, any other peer (a VPN client skipping Caddy) ... 403
  edge, GET /health or /api/mobile-auth/* ................ passes, no session
  edge, no/invalid/expired session ....................... 401 (websocket: close 4401, before accept)
  edge, session, path under /settings/credentials,
       /broker, /auto-trade, /api/stock-scan (any method) . 403
  edge, session, one of the phone writes (below) ......... passes
  edge, session, method not GET/HEAD/OPTIONS ............. 403 read-only
  edge, session, anything else ........................... passes

The phone writes are the only non-read requests an edge session may make. Four
from MOBILE-P2-SCAN-JOBS T4: POST /api/scan-jobs, POST /api/scan-jobs/{32
lowercase hex}/cancel, POST /api/push/subscribe, DELETE /api/push/subscribe. Five
from MOBILE-P3-PAPER-TRADE (paper option orders; the router checks the session
and the origin again, and an order needs a passkey): POST
/api/phone-orders/exit-methods, /preview, /confirm, and /{rec_id}/cancel,
/{rec_id}/reconcile, where rec_id is REC-<13 digits>-<4 of A-Z0-9>. The deny check
runs BEFORE them, so a denied spelling is never rescued; they match the raw
`scope["path"]` only (it must already equal its normal form; no root_path
alternative, no `_candidate_paths`: any-spelling matching is right for deny and
wrong for allow) and the method exactly. They apply only after the session check.

The deny prefixes are matched after normalisation (no `//`, `.` or `..`) and
also against the raw path, with and without the ASGI root_path; the open list
only matches a path that is already normal. A session lookup that fails closes
the request (503 / websocket close 1013): never an open door.

The peer is `scope["client"]`. uvicorn's ProxyHeadersMiddleware may rewrite it
from X-Forwarded-For for a loopback peer, but any request carrying that header
and lacking the secret is refused before the peer is looked at, so the rewrite
cannot make a proxied request look local.
"""
from __future__ import annotations

import hmac
import ipaddress
import logging
import re
from dataclasses import dataclass
from typing import Awaitable, Callable, Mapping

from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send
from starlette.websockets import WebSocketClose

from app.config import MIN_EDGE_SECRET_LENGTH, MobileConfigError, Settings, mobile_settings_present

EDGE_HEADER = b"x-bamendjou-edge"
FORWARDED_HEADERS = frozenset({b"x-forwarded-for", b"x-forwarded-host", b"forwarded", b"x-real-ip"})
READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
# /api/stock-scan serves the stocks results with `cell_grant` (the token an open stock order must present)
# verbatim; the phone reads stocks cards only through the whitelist projection under /api/scan-jobs.
DENIED_PREFIXES = ("/settings/credentials", "/broker", "/auto-trade", "/api/stock-scan")
OPEN_HEALTH = "/health"
OPEN_PREFIX = "/api/mobile-auth"
# The phone writes: exact (method, path) pairs, plus two POST path shapes that carry an id
# (PHONE_CANCEL for a scan job, PHONE_ORDER_ACTION for an order's cancel / reconcile).
PHONE_WRITES_TEXT = ("POST /api/scan-jobs, POST /api/scan-jobs/{id}/cancel, "
                     "POST /api/push/subscribe, DELETE /api/push/subscribe, "
                     "POST /api/phone-orders/exit-methods, POST /api/phone-orders/preview, "
                     "POST /api/phone-orders/confirm, POST /api/phone-orders/{rec_id}/cancel, "
                     "POST /api/phone-orders/{rec_id}/reconcile")
PHONE_WRITE_PAIRS = frozenset({("POST", "/api/scan-jobs"), ("POST", "/api/push/subscribe"),
                               ("DELETE", "/api/push/subscribe"),
                               ("POST", "/api/phone-orders/exit-methods"),
                               ("POST", "/api/phone-orders/preview"),
                               ("POST", "/api/phone-orders/confirm")})
PHONE_CANCEL = re.compile(r"/api/scan-jobs/[0-9a-f]{32}/cancel")
PHONE_ORDER_ACTION = re.compile(r"/api/phone-orders/REC-[0-9]{13}-[A-Z0-9]{4}/(?:cancel|reconcile)")
LOOPBACK_NETS = ("127.0.0.0/8", "::1/128")

WS_CLOSE_UNAUTHENTICATED = 4401
WS_CLOSE_FORBIDDEN = 4403
WS_CLOSE_UNAVAILABLE = 1013

# uvicorn configures this logger at INFO, so the policy line is visible in the
# console the backend runs in without any logging setup of our own.
def policy_logger() -> logging.Logger:
    """Looked up on every use, never cached in a module global."""
    return logging.getLogger("uvicorn.error")


logger = logging.getLogger(__name__)

Network = ipaddress.IPv4Network | ipaddress.IPv6Network
SessionValid = Callable[[str | None], Awaitable[bool]]


@dataclass(frozen=True)
class GuardPolicy:
    active: bool
    edge_secret: bytes = b""
    api_host: str = ""
    trusted_nets: tuple[Network, ...] = ()
    explicit_nets: tuple[Network, ...] = ()


def normalise_host(value: str) -> str:
    """Lower-case host without port or trailing dot (`API.x.test.:443` -> `api.x.test`)."""
    value = value.strip().lower()
    if value.startswith("["):                      # [::1]:8000
        end = value.find("]")
        value = value[1:end] if end > 0 else value
    elif value.count(":") == 1:
        value = value.split(":", 1)[0]
    return value.rstrip(".")


def _parse_nets(raw: str) -> tuple[Network, ...]:
    nets: list[Network] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            nets.append(ipaddress.ip_network(part, strict=False))
        except ValueError as exc:
            raise MobileConfigError(
                f"MOBILE_TRUSTED_NETS has an entry that is not a network ({part!r}); "
                "list CIDRs such as 192.168.1.0/24 separated by commas."
            ) from exc
    return tuple(nets)


def build_policy(settings: Settings, environ: Mapping[str, str] | None = None) -> GuardPolicy:
    """Decide the mode from the environment and validate it. Raises
    MobileConfigError (so create_app() and the backend do not start) when mobile
    settings are present but the edge secret is missing or shorter than 32
    characters, or the trusted network list cannot be parsed."""
    if not mobile_settings_present(settings, environ):
        return GuardPolicy(active=False)
    secret = settings.MOBILE_EDGE_SECRET
    if len(secret) < MIN_EDGE_SECRET_LENGTH:
        raise MobileConfigError(
            "Mobile access settings (MOBILE_* / WEBAUTHN_*) are present but MOBILE_EDGE_SECRET is "
            f"{'missing' if not secret else 'shorter than ' + str(MIN_EDGE_SECRET_LENGTH) + ' characters'}. "
            f"Set a random secret of at least {MIN_EDGE_SECRET_LENGTH} characters (identical in .env and "
            "the Caddyfile header_up), or remove every MOBILE_* / WEBAUTHN_* setting. Refusing to start: "
            "this combination would otherwise leave the API reachable without the passkey."
        )
    explicit = _parse_nets(settings.MOBILE_TRUSTED_NETS)
    loopback = tuple(ipaddress.ip_network(n) for n in LOOPBACK_NETS)
    trusted = loopback + tuple(n for n in explicit if n not in loopback)
    return GuardPolicy(
        active=True,
        edge_secret=secret.encode("utf-8"),
        api_host=normalise_host(settings.MOBILE_API_HOST),
        trusted_nets=trusted,
        explicit_nets=explicit,
    )


def describe_policy(policy: GuardPolicy, *, session_days: int, login_available: bool) -> str:
    """The startup policy line. Never contains the secret."""
    if not policy.active:
        return ("mobile access policy: inactive (no MOBILE_*/WEBAUTHN_* setting); requests carrying "
                "X-Forwarded-For/X-Forwarded-Host/Forwarded/X-Real-IP are refused 403, everything else unchanged")
    return (
        "mobile access policy: active; edge secret set; "
        f"api host {policy.api_host or '(not set)'}; "
        f"trusted direct networks {', '.join(str(n) for n in policy.trusted_nets)}; "
        f"edge requests need a passkey session ({session_days} days), read-only (GET/HEAD/OPTIONS only) "
        f"except exactly {PHONE_WRITES_TEXT}; "
        f"denied for any method: {', '.join(DENIED_PREFIXES)}; "
        f"passkey login {'mounted at ' + OPEN_PREFIX if login_available else 'NOT mounted (WEBAUTHN_RP_ID / WEBAUTHN_ORIGIN missing)'}"
    )


def normalise_path(path: str) -> str:
    """Collapse `//`, drop `.`, resolve `..` (never above the root), drop a
    trailing slash. Percent-escapes are already decoded by the server."""
    parts: list[str] = []
    for part in path.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        parts.append(part)
    return "/" + "/".join(parts)


def _under(path: str, prefix: str) -> bool:
    return path.startswith(prefix)


def _is_open_path(raw: str, method: str) -> bool:
    if raw != normalise_path(raw):
        return False
    if raw == OPEN_HEALTH:
        return method in ("GET", "HEAD")
    return raw == OPEN_PREFIX or raw.startswith(OPEN_PREFIX + "/")


def is_allowed_write(method: str, raw_path: str) -> bool:
    """One of the phone writes. `raw_path` is `scope["path"]` as received:
    it must already be in normal form, and nothing else (no root_path, no
    normalised spelling) is ever tried. Exact method, exact path, ids in their
    exact shape (`fullmatch`, so no trailing newline or suffix)."""
    if raw_path != normalise_path(raw_path):
        return False
    if (method, raw_path) in PHONE_WRITE_PAIRS:
        return True
    return method == "POST" and (PHONE_CANCEL.fullmatch(raw_path) is not None
                                 or PHONE_ORDER_ACTION.fullmatch(raw_path) is not None)


def _candidate_paths(scope: Scope) -> set[str]:
    """Every spelling of the path the router could treat as the route path."""
    path = scope.get("path") or "/"
    seen = {path}
    root = scope.get("root_path") or ""
    if root and path.startswith(root):
        seen.add(path[len(root):] or "/")
    return seen | {normalise_path(p) for p in seen}


def _is_denied(scope: Scope) -> bool:
    return any(_under(p, prefix) for p in _candidate_paths(scope) for prefix in DENIED_PREFIXES)


def _trusted(policy: GuardPolicy, client) -> bool:
    if not client:
        return False
    try:
        ip = ipaddress.ip_address(str(client[0]))
    except (ValueError, IndexError, TypeError):
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return any(ip in net for net in policy.trusted_nets if net.version == ip.version)


async def default_session_valid(token: str | None) -> bool:
    """The same lookup the /api/mobile-auth router uses (a valid, unexpired
    session whose passkey still exists), on the app's own database."""
    if not token:
        return False
    from app import database
    from app.services import mobile_auth as svc
    async with database.AsyncSessionLocal() as db:
        return await svc.lookup_session(db, token) is not None


class MobileAuthGuard:
    def __init__(self, app: ASGIApp, *, policy: GuardPolicy, session_valid: SessionValid | None = None) -> None:
        self.app = app
        self.policy = policy
        self.session_valid = session_valid or default_session_valid

    # ── refusals ──────────────────────────────────────────────────────────
    @staticmethod
    async def _refuse(scope: Scope, receive: Receive, send: Send, *, status: int, detail: str, ws_code: int) -> None:
        if scope["type"] == "websocket":
            await WebSocketClose(code=ws_code)(scope, receive, send)
            return
        await JSONResponse({"detail": detail}, status_code=status)(scope, receive, send)

    # ── ASGI ──────────────────────────────────────────────────────────────
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        policy = self.policy
        header_names: set[bytes] = set()
        edge_values: list[bytes] = []
        host_values: list[str] = []
        for raw_name, raw_value in scope.get("headers") or ():
            name = raw_name.lower()
            header_names.add(name)
            if name == EDGE_HEADER:
                edge_values.append(raw_value)
            elif name == b"host":
                host_values.append(raw_value.decode("latin-1"))
        forwarded = bool(header_names & FORWARDED_HEADERS)

        if not policy.active:
            if forwarded:
                await self._refuse(scope, receive, send, status=403, ws_code=WS_CLOSE_FORBIDDEN,
                                   detail="Proxied requests are not accepted: mobile access is not configured.")
                return
            await self.app(scope, receive, send)
            return

        # Every candidate is compared (no early exit on the first match or miss).
        is_edge = False
        for value in edge_values:
            if hmac.compare_digest(value, policy.edge_secret):
                is_edge = True

        if not is_edge:
            for_api_host = bool(policy.api_host) and any(normalise_host(h) == policy.api_host for h in host_values)
            if forwarded or for_api_host:
                await self._refuse(scope, receive, send, status=403, ws_code=WS_CLOSE_FORBIDDEN,
                                   detail="Proxied request without the edge secret refused.")
                return
            if _trusted(policy, scope.get("client")):
                await self.app(scope, receive, send)
                return
            await self._refuse(scope, receive, send, status=403, ws_code=WS_CLOSE_FORBIDDEN,
                               detail="Direct access from this network is not allowed.")
            return

        # ── edge request ──────────────────────────────────────────────────
        method = str(scope.get("method") or "GET").upper() if scope["type"] == "http" else "GET"
        if _is_open_path(scope.get("path") or "/", method):
            await self.app(scope, receive, send)
            return

        token = HTTPConnection(scope).cookies.get(_cookie_name())
        try:
            valid = await self.session_valid(token)
        except Exception:
            logger.exception("mobile session check failed; refusing the request")
            await self._refuse(scope, receive, send, status=503, ws_code=WS_CLOSE_UNAVAILABLE,
                               detail="Session check unavailable.")
            return
        if not valid:
            await self._refuse(scope, receive, send, status=401, ws_code=WS_CLOSE_UNAUTHENTICATED,
                               detail="No valid session.")
            return
        if method not in READ_METHODS:
            # Deny first, then the exact allowlist, then the read-only refusal.
            if (not _is_denied(scope) and scope["type"] == "http"
                    and is_allowed_write(method, scope.get("path") or "/")):
                await self.app(scope, receive, send)
                return
            await self._refuse(scope, receive, send, status=403, ws_code=WS_CLOSE_FORBIDDEN,
                               detail="Read-only access: this method is not allowed from the phone.")
            return
        if _is_denied(scope):
            await self._refuse(scope, receive, send, status=403, ws_code=WS_CLOSE_FORBIDDEN,
                               detail="This area is not available from the phone.")
            return
        await self.app(scope, receive, send)


def _cookie_name() -> str:
    from app.services.mobile_auth import SESSION_COOKIE
    return SESSION_COOKIE
