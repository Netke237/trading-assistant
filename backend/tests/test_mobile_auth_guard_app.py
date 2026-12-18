"""MOBILE-P1A T2: the guard against the REAL app (design section 1 and the
coordinator's verification list).

* Route enumeration: every registered leaf route (APIRoute, websocket and plain
  Route, found by recursing through `_IncludedRouter.original_router.routes`) is
  driven through `create_app()` as an edge request with a valid session; every
  non-GET route and every route under a denied prefix must be refused, and no
  handler may be reached. The walk asserts it saw at least 100 routes including
  /broker, /auto-trade and /settings/credentials, so an empty or truncated walk
  is a failure rather than a vacuous pass.
* End-to-end ceremony: console `enrol` -> register -> login -> read -> write
  refused -> console `reset` -> read refused. The WebAuthn assertions come from
  a software authenticator that signs the server's real challenge; the guard,
  router, service, database and CLI are all real.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app import database
from app.config import get_settings
from app.models.mobile_auth import MobileAuthBase, MobilePasskey, MobileSession
from app.models.scan_job import ScanJobBase
from app.services import mobile_auth as svc
from tests.route_inventory import concrete_path, iter_all_routes
from tests.soft_authenticator import SoftAuthenticator

RP_ID = "example.test"
ORIGIN = "https://app.example.test"
API_HOST = "api.example.test"
SECRET = "e" * 48
TOKEN = "enumeration-session-token"
BACKEND = Path(__file__).resolve().parent.parent
EDGE_PEER = ("127.0.0.1", 40000)        # Caddy on the mini PC
VPN_PEER = ("10.8.0.2", 40000)
READ = {"GET", "HEAD", "OPTIONS"}
DENIED = ("/settings/credentials", "/broker", "/auto-trade", "/api/stock-scan")
# MOBILE-P2-SCAN-JOBS T4 and MOBILE-P3-PAPER-TRADE T5: the ONE pinned exemption list, route templates with
# `{id}` for any path parameter. These are the only non-read routes an edge session may reach. All are
# registered, and `test_the_phone_writes_pass_the_guard_*` pins every pair against the app.
PHONE_WRITES = frozenset({
    ("POST", "/api/scan-jobs"),
    ("POST", "/api/scan-jobs/{id}/cancel"),
    ("POST", "/api/push/subscribe"),
    ("DELETE", "/api/push/subscribe"),
    ("POST", "/api/phone-orders/exit-methods"),
    ("POST", "/api/phone-orders/preview"),
    ("POST", "/api/phone-orders/confirm"),
    ("POST", "/api/phone-orders/{id}/cancel"),
    ("POST", "/api/phone-orders/{id}/reconcile"),
})
ID32 = "0123456789abcdef0123456789abcdef"
REC_ID = "REC-1700000000000-A9ZZ"


def _template(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "{id}", path)


def _phone_path(path: str) -> str:
    """concrete_path, but with a valid id of the route's own shape where it has one."""
    return re.sub(r"\{[^}]+\}", REC_ID if path.startswith("/api/phone-orders/") else ID32, path)


@pytest.fixture(autouse=True)
def _mobile_env(monkeypatch):
    for name in list(os.environ):
        if name.upper().startswith(("MOBILE_", "WEBAUTHN_")):
            monkeypatch.delenv(name)
    monkeypatch.setenv("MOBILE_EDGE_SECRET", SECRET)
    monkeypatch.setenv("WEBAUTHN_RP_ID", RP_ID)
    monkeypatch.setenv("WEBAUTHN_ORIGIN", ORIGIN)
    monkeypatch.setenv("MOBILE_API_HOST", API_HOST)
    monkeypatch.setenv("MOBILE_TRUSTED_NETS", "192.168.1.0/24")
    get_settings.cache_clear()
    svc.reset_runtime_state()
    yield
    get_settings.cache_clear()
    svc.reset_runtime_state()


@pytest_asyncio.fixture
async def db_tables():
    """The three mobile tables (and scan_jobs) on the module database the real app uses (the
    conftest pins it to a throwaway file), dropped again afterwards."""
    async with database.engine.begin() as conn:
        await conn.run_sync(MobileAuthBase.metadata.create_all)
        await conn.run_sync(ScanJobBase.metadata.create_all)   # the exempt cancel route reads it (404)
    yield
    async with database.engine.begin() as conn:
        await conn.run_sync(ScanJobBase.metadata.drop_all)
        await conn.run_sync(MobileAuthBase.metadata.drop_all)
    await database.engine.dispose()


def _app():
    from app.main import create_app
    return create_app()


def _client(app, peer, headers=None, host=API_HOST):
    return AsyncClient(transport=ASGITransport(app=app, client=peer), base_url=f"https://{host}",
                       headers=headers or {})


async def _seed_session():
    """A real passkey row and a real, unexpired session row for TOKEN."""
    now = datetime.now(timezone.utc)
    async with database.AsyncSessionLocal() as db:
        db.add(MobilePasskey(id="enum-1", credential_id="enum-cred", public_key=b"k", sign_count=0,
                             label="enumeration", created_at=now))
        db.add(MobileSession(token_hash=svc.sha256_hex(TOKEN), credential_id="enum-cred",
                             created_at=now, expires_at=now + timedelta(days=1)))
        await db.commit()


def _http_leaves(app):
    leaves = []
    for route in iter_all_routes(app.routes):
        methods = getattr(route, "methods", None)
        if methods is None:                       # websocket route
            continue
        for method in sorted(methods):
            leaves.append((method, route.path))
    return leaves


# ── the walk itself ──────────────────────────────────────────────────────────

def test_the_enumeration_sees_every_route_kind_and_the_denied_prefixes():
    app = _app()
    routes = list(iter_all_routes(app.routes))
    assert len(routes) >= 100
    # a flat loop over app.routes would see only the docs routes: prove the recursion matters
    flat = [r for r in app.routes if getattr(r, "original_router", None) is None]
    assert len(flat) < 10 < len(routes)
    kinds = {type(r).__name__ for r in routes}
    assert {"APIRoute", "APIWebSocketRoute", "Route"} <= kinds
    paths = [r.path for r in routes]
    for prefix in DENIED:
        assert any(p.startswith(prefix) for p in paths), prefix
    assert any(p == "/ws/alerts" for p in paths)
    non_read = [(m, p) for m, p in _http_leaves(app) if m not in READ]
    assert len(non_read) >= 50


# ── every route, edge request with a valid session ───────────────────────────

@pytest.mark.asyncio
async def test_every_non_read_route_and_every_denied_prefix_route_is_refused_for_an_edge_session(db_tables):
    app = _app()
    await _seed_session()
    headers = {"X-Bamendjou-Edge": SECRET, "Cookie": f"{svc.SESSION_COOKIE}={TOKEN}", "Origin": ORIGIN}
    refused, probed = 0, 0
    async with _client(app, EDGE_PEER, headers) as client:
        # the session really is valid (a read passes the guard) so the refusals below are the rules
        ok = await client.get("/health")
        assert ok.status_code == 200
        ok = await client.get("/api/mobile-auth/session")
        assert ok.status_code == 200 and ok.json()["credentialCount"] == 1
        exempt_seen = set()
        for method, path in _http_leaves(app):
            if path.startswith("/api/mobile-auth") or path == "/health":
                continue                                     # the open list: the ceremonies themselves
            if (method, _template(path)) in PHONE_WRITES:
                exempt_seen.add((method, _template(path)))
                continue                                     # asserted separately below
            in_denied = any(path.startswith(p) for p in DENIED)
            if method in READ and not in_denied:
                continue
            probed += 1
            r = await client.request(method, concrete_path(path))
            assert r.status_code == 403, (method, path, r.status_code, r.text[:200])
            assert "detail" in r.json()
            refused += 1
        # the exemption list is exact: every registered exempt route is one of the pinned pairs, and the
        # scan-jobs and phone-order routes are really registered (so the exemption is not vacuous)
        assert exempt_seen <= PHONE_WRITES
        assert {("POST", "/api/scan-jobs"), ("POST", "/api/scan-jobs/{id}/cancel")} <= exempt_seen
        assert {pair for pair in PHONE_WRITES if pair[1].startswith("/api/phone-orders")} <= exempt_seen
        # the exempt routes pass the guard (an empty body is a 422, an unknown id a 404 - never 401/403)
        for method, template in sorted(exempt_seen):
            if template.startswith("/api/phone-orders/{"):
                continue    # they read the order tables: the guard unit tests cover them
            r = await client.request(method, _phone_path(template))
            assert r.status_code not in (401, 403), (method, template, r.status_code, r.text[:200])
        # the same routes with a non-matching id are still refused: the id is exactly 32 lowercase hex
        for bad in ("x", ID32 + "0", ID32.upper()):
            assert (await client.post(f"/api/scan-jobs/{bad}/cancel")).status_code == 403, bad
        # case-as-routed, trailing slash and doubled slash variants of the denied routes
        for method in ("GET", "POST", "DELETE"):
            # (httpx itself resolves `..` and cannot send `//x`; the unit tests cover those raw paths)
            for path in ("/broker/status/", "/auto-trade/status/", "/settings/credentials/",
                         "/x/../settings/credentials"):
                assert (await client.request(method, path)).status_code == 403, (method, path)
    # every non-read route except the pinned phone writes, plus every route under a denied prefix:
    # the exemptions leave this well above the floor of 50 (a truncated walk still fails).
    assert probed == refused >= 50


@pytest.mark.asyncio
async def test_the_phone_writes_pass_the_guard_with_a_session_and_are_401_without_one(db_tables):
    app = _app()
    await _seed_session()
    headers = {"X-Bamendjou-Edge": SECRET, "Cookie": f"{svc.SESSION_COOKIE}={TOKEN}", "Origin": ORIGIN}
    registered = {(m, _template(p)) for m, p in _http_leaves(app)}
    async with _client(app, EDGE_PEER, headers) as client:
        for method, template in sorted(PHONE_WRITES):
            if template.startswith("/api/phone-orders/{"):
                continue    # they read the order tables, which this module database does not have
            r = await client.request(method, _phone_path(template))
            # registered -> the handler's own answer (422/404/...), not yet registered -> 404; never the guard
            assert r.status_code not in (401, 403), (method, template, r.status_code)
            if (method, template) not in registered:
                assert r.status_code == 404, (method, template)
        # other methods on the same paths stay read-only 403
        for method in ("PUT", "PATCH"):
            for _, template in sorted(PHONE_WRITES):
                assert (await client.request(method, _phone_path(template))).status_code == 403
    async with _client(app, EDGE_PEER, {"X-Bamendjou-Edge": SECRET}) as no_session:
        for method, template in sorted(PHONE_WRITES):
            assert (await no_session.request(method, _phone_path(template))).status_code == 401, (method, template)


@pytest.mark.asyncio
async def test_the_scheduled_run_read_passes_the_guard_and_a_write_to_it_is_403(db_tables):
    """MOBILE-SCHEDULED-RESULTS T1 (D6): the new read is a plain GET, so an edge session reaches the
    handler (404 for an unknown run, never 401/403); no write on that path is exempt."""
    app = _app()
    await _seed_session()
    headers = {"X-Bamendjou-Edge": SECRET, "Cookie": f"{svc.SESSION_COOKIE}={TOKEN}", "Origin": ORIGIN}
    registered = {(m, p) for m, p in _http_leaves(app)}
    assert ("GET", "/api/scan-jobs/scheduled/{run_id}") in registered
    run_id = "0123abcd-4567-489a-8bcd-0123456789ab"
    async with _client(app, EDGE_PEER, headers) as client:
        r = await client.get(f"/api/scan-jobs/scheduled/{run_id}")
        assert r.status_code == 404, (r.status_code, r.text[:200])
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            assert (await client.request(method, f"/api/scan-jobs/scheduled/{run_id}")).status_code == 403, method
    async with _client(app, EDGE_PEER, {"X-Bamendjou-Edge": SECRET}) as no_session:
        assert (await no_session.get(f"/api/scan-jobs/scheduled/{run_id}")).status_code == 401


@pytest.mark.asyncio
async def test_every_route_without_a_session_is_401_and_from_a_foreign_source_without_the_secret_is_403():
    app = _app()
    leaves = [(m, p) for m, p in _http_leaves(app) if not p.startswith("/api/mobile-auth") and p != "/health"]
    assert len(leaves) >= 100
    async with _client(app, EDGE_PEER, {"X-Bamendjou-Edge": SECRET}) as edge_no_session:
        for method, path in leaves:
            r = await edge_no_session.request(method, concrete_path(path))
            assert r.status_code == 401, (method, path, r.status_code)
    async with _client(app, VPN_PEER) as vpn:
        for method, path in leaves + [("GET", "/health"), ("POST", "/api/mobile-auth/login/begin")]:
            r = await vpn.request(method, concrete_path(path))
            assert r.status_code == 403, (method, path, r.status_code)
    async with _client(app, EDGE_PEER, {"X-Forwarded-For": "198.51.100.7"}) as misconfigured_proxy:
        for method, path in leaves[:40]:
            assert (await misconfigured_proxy.request(method, concrete_path(path))).status_code == 403
        assert (await misconfigured_proxy.get("/health")).status_code == 403


def test_websocket_routes_are_guarded_too():
    from starlette.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect
    app = _app()
    ws_paths = [r.path for r in iter_all_routes(app.routes) if getattr(r, "methods", None) is None]
    assert "/ws/alerts" in ws_paths and any(p.startswith("/chart/stream") for p in ws_paths)
    edge = TestClient(app, client=EDGE_PEER, base_url=f"https://{API_HOST}")
    for path in ws_paths:
        with pytest.raises(WebSocketDisconnect) as err:
            with edge.websocket_connect(concrete_path(path), headers={"X-Bamendjou-Edge": SECRET}):
                pass
        assert err.value.code == 4401, path
    vpn = TestClient(app, client=VPN_PEER, base_url=f"https://{API_HOST}")
    for path in ws_paths:
        with pytest.raises(WebSocketDisconnect) as err:
            with vpn.websocket_connect(concrete_path(path)):
                pass
        assert err.value.code == 4403, path


# ── the ceremony, end to end ─────────────────────────────────────────────────

def _cli(command: str) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "app.cli.mobile_auth", command],
        cwd=BACKEND, env=dict(os.environ), capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


@pytest.mark.asyncio
async def test_enrol_register_login_read_write_refused_reset_read_refused(db_tables):
    app = _app()
    edge_headers = {"X-Bamendjou-Edge": SECRET, "Origin": ORIGIN}
    phone = SoftAuthenticator(RP_ID, ORIGIN)

    # `enrol` on the console prints the one-time code the phone then registers with.
    code = re.search(r"\b(\d{6})\b", _cli("enrol")).group(1)

    async with _client(app, EDGE_PEER, edge_headers) as c:
        # Outside, before any passkey: only the open list answers.
        assert (await c.get("/health")).status_code == 200
        assert (await c.get("/api/config/event-thresholds")).status_code == 401
        assert (await c.get("/api/mobile-auth/session")).status_code == 401

        r = await c.post("/api/mobile-auth/register/begin", json={"code": code})
        assert r.status_code == 200, r.text
        r = await c.post("/api/mobile-auth/register/finish",
                         json={"code": code, "label": "phone", "credential": phone.create(r.text)})
        assert r.status_code == 200 and r.json() == {"ok": True}

        # Registered is not logged in.
        assert (await c.get("/api/config/event-thresholds")).status_code == 401

        r = await c.post("/api/mobile-auth/login/begin", json={})
        assert r.status_code == 200, r.text
        r = await c.post("/api/mobile-auth/login/finish", json={"credential": phone.get(r.text)})
        assert r.status_code == 200 and svc.SESSION_COOKIE in r.headers["set-cookie"]

        # Read passes; the guard is the only thing standing in front of the real handler.
        read = await c.get("/api/config/event-thresholds")
        assert read.status_code == 200, read.text
        assert (await c.get("/api/mobile-auth/session")).json() == {"ok": True, "credentialCount": 1}

        # Writes and the denied prefixes are refused for a valid session.
        write = await c.post("/api/watchlist", json={"symbol": "AAPL"})
        assert write.status_code == 403 and "read-only" in write.json()["detail"].lower()
        assert (await c.delete("/api/watchlist/AAPL")).status_code == 403
        assert (await c.get("/broker/status")).status_code == 403
        assert (await c.post("/broker/stock-order", json={})).status_code == 403
        assert (await c.get("/settings/credentials")).status_code == 403
        assert (await c.get("/auto-trade/status")).status_code == 403
        assert (await c.post("/auto-trade/arm", json={})).status_code == 403

        # The desktop is unaffected by all of this: loopback without proxy marks, no cookie.
        async with _client(app, ("127.0.0.1", 50000), host="localhost:8000") as desktop:
            assert (await desktop.get("/api/config/event-thresholds")).status_code == 200
        # ... but a request for the api name that lacks the secret is refused even from loopback.
        async with _client(app, ("127.0.0.1", 50000)) as no_secret:
            assert (await no_secret.get("/api/config/event-thresholds")).status_code == 403
        # ... and a VPN client reaching the backend straight, bypassing Caddy, is refused.
        async with _client(app, VPN_PEER) as vpn:
            assert (await vpn.get("/api/config/event-thresholds")).status_code == 403

        # Lost phone: `reset` on the console removes passkeys and sessions together.
        assert "Reset complete" in _cli("reset")

        # The very same cookie no longer opens anything.
        assert (await c.get("/api/config/event-thresholds")).status_code == 401
        assert (await c.get("/api/mobile-auth/session")).status_code == 401
        assert (await c.get("/health")).status_code == 200

    async with database.AsyncSessionLocal() as db:
        assert await svc.count_all(db) == {"passkeys": 0, "sessions": 0, "codes": 0}


NEW_READS = ("/api/scan-jobs/manual", "/api/scan-jobs/manual/options", "/api/scan-jobs/manual/stocks",
             "/api/scan-jobs/manual/options/20261209-a1b2c3d4/card/AAPL",
             f"/api/scan-jobs/{ID32}/card/AAPL",
             "/api/scan-jobs/scheduled/0123abcd-4567-489a-8bcd-0123456789ab/card/AAPL")


@pytest.mark.asyncio
async def test_stock_scan_results_are_denied_and_the_manual_run_reads_pass_the_guard(db_tables):
    """MOBILE-SCAN-RESULTS-812 T2 (F1): `cell_grant` rides on GET /api/stock-scan/last, so an edge session
    is refused the whole prefix; the new GETs pass as plain reads and no write on them is exempt."""
    app = _app()
    await _seed_session()
    headers = {"X-Bamendjou-Edge": SECRET, "Cookie": f"{svc.SESSION_COOKIE}={TOKEN}", "Origin": ORIGIN}
    registered = {(m, p) for m, p in _http_leaves(app)}
    assert ("GET", "/api/stock-scan/last") in registered
    for tpl in ("/api/scan-jobs/manual", "/api/scan-jobs/manual/{mode}",
                "/api/scan-jobs/manual/{mode}/{scan_id}/card/{symbol}",
                "/api/scan-jobs/{job_id}/card/{symbol}", "/api/scan-jobs/scheduled/{run_id}/card/{symbol}"):
        assert ("GET", tpl) in registered, tpl
    async with _client(app, EDGE_PEER, headers) as client:
        for path in ("/api/stock-scan/last", "/api/stock-scan/last-request", "/api/stock-scan/last-run"):
            r = await client.get(path)
            assert r.status_code == 403, (path, r.status_code)
        assert (await client.post("/api/stock-scan", json={})).status_code == 403
        assert (await client.get("/api/stock-scan")).status_code == 403
        for path in NEW_READS:
            r = await client.get(path)
            assert r.status_code not in (401, 403), (path, r.status_code, r.text[:200])
            for method in ("POST", "PUT", "PATCH", "DELETE"):
                if method == "POST" and path == "/api/scan-jobs":
                    continue
                assert (await client.request(method, path)).status_code == 403, (method, path)
        # the unchanged writes and the broker deny still behave as before
        r = await client.post(f"/api/scan-jobs/{ID32}/cancel")
        assert r.status_code not in (401, 403), r.status_code
        assert (await client.post("/api/scan-jobs", json={})).status_code not in (401, 403)
        assert (await client.post("/broker/stock-order", json={})).status_code == 403
    async with _client(app, EDGE_PEER, {"X-Bamendjou-Edge": SECRET}) as no_session:
        for path in NEW_READS:
            assert (await no_session.get(path)).status_code == 401, path
