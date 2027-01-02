"""MOBILE-P1A T2: MobileAuthGuard (design section 1), driven at the ASGI level.

The guard is exercised with hand-built ASGI scopes so the peer address
(`scope["client"]`), the Host header, the root path and odd paths are exactly
what the test says (TestClient fixes the client to "testclient"). The inner app
only records that it was reached; the session check is a fake coroutine here
(the real lookup is covered by test_mobile_auth_guard_app.py).
"""
from __future__ import annotations

import json
import logging

import pytest

from app.config import MobileConfigError, Settings, get_settings, mobile_settings_present
from app.mobile_auth_guard import MobileAuthGuard, build_policy, normalise_path

SECRET = "s" * 40
API_HOST = "api.example.test"
LAN = "192.168.1.0/24"
GOOD = "good-token"
FORWARDED = ("x-forwarded-for", "x-forwarded-host", "forwarded", "x-real-ip")


# ── harness ──────────────────────────────────────────────────────────────────

class Inner:
    """ASGI app that records every request it is allowed to see."""

    def __init__(self):
        self.reached: list[tuple[str, str]] = []

    async def __call__(self, scope, receive, send):
        self.reached.append((scope["type"], scope["path"]))
        if scope["type"] == "websocket":
            await receive()
            await send({"type": "websocket.accept"})
            return
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
        await send({"type": "http.response.body", "body": b"ok"})


def settings(**kw) -> Settings:
    base = dict(MOBILE_EDGE_SECRET=SECRET, WEBAUTHN_RP_ID="example.test",
                WEBAUTHN_ORIGIN="https://app.example.test", MOBILE_API_HOST=API_HOST,
                MOBILE_TRUSTED_NETS=LAN, _env_file=None)
    base.update(kw)
    return Settings(**base)


def make_guard(*, active=True, session_valid=None, **kw):
    inner = Inner()
    environ = {"MOBILE_EDGE_SECRET": SECRET} if active else {}
    cfg = settings(**kw) if active else Settings(_env_file=None, MOBILE_EDGE_SECRET="", WEBAUTHN_RP_ID="",
                                                 WEBAUTHN_ORIGIN="", MOBILE_API_HOST="", MOBILE_TRUSTED_NETS="")
    policy = build_policy(cfg, environ=environ)
    calls: list = []

    async def fake(token):
        calls.append(token)
        return token == GOOD

    guard = MobileAuthGuard(inner, policy=policy, session_valid=session_valid or fake)
    guard.calls = calls
    return guard, inner


def hdrs(*pairs: tuple[str, str]) -> list[tuple[bytes, bytes]]:
    return [(k.lower().encode(), v.encode()) for k, v in pairs]


async def http(guard, *, method="GET", path="/api/things", headers=(), client=("127.0.0.1", 5000), root_path="",
               body=b""):
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
             "scheme": "https", "path": path, "raw_path": path.encode(), "root_path": root_path,
             "query_string": b"", "headers": list(headers), "client": client, "server": ("127.0.0.1", 8000)}
    sent: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        sent.append(message)

    await guard(scope, receive, send)
    status = next(m["status"] for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, body


async def ws(guard, *, path="/ws/alerts", headers=(), client=("127.0.0.1", 5000), root_path=""):
    scope = {"type": "websocket", "asgi": {"version": "3.0"}, "scheme": "wss", "path": path,
             "raw_path": path.encode(), "root_path": root_path, "query_string": b"",
             "headers": list(headers), "client": client, "server": ("127.0.0.1", 8000), "subprotocols": []}
    sent: list[dict] = []
    queue = [{"type": "websocket.connect"}]

    async def receive():
        return queue.pop(0) if queue else {"type": "websocket.disconnect", "code": 1000}

    async def send(message):
        sent.append(message)

    await guard(scope, receive, send)
    return sent


def closed_with(sent) -> int | None:
    """Close code when the first thing sent was a close (refused before accept)."""
    first = sent[0]
    return first["code"] if first["type"] == "websocket.close" else None


EDGE = (("x-bamendjou-edge", SECRET),)
SESSION = (("cookie", f"bamendjou_session={GOOD}"),)


def edge(*extra, session=True):
    return hdrs(*EDGE, *(SESSION if session else ()), *extra)


# ── inactive mode: nothing configured ────────────────────────────────────────

@pytest.mark.asyncio
async def test_inactive_plain_requests_pass_unchanged():
    guard, inner = make_guard(active=False)
    assert (await http(guard))[0] == 200
    assert (await http(guard, method="POST", path="/broker/stock-order"))[0] == 200
    assert (await http(guard, client=("203.0.113.9", 1)))[0] == 200      # no network rule in inactive mode
    assert (await http(guard, client=("testclient", 50000)))[0] == 200
    assert closed_with(await ws(guard)) is None
    assert len(inner.reached) == 5


@pytest.mark.asyncio
@pytest.mark.parametrize("name", FORWARDED)
async def test_inactive_forwarded_header_from_loopback_is_refused_403(name):
    guard, inner = make_guard(active=False)
    status, body = await http(guard, headers=hdrs((name, "203.0.113.9")))
    assert status == 403 and json.loads(body)["detail"]
    assert inner.reached == []
    assert closed_with(await ws(guard, headers=hdrs((name, "1.2.3.4")))) == 4403
    assert inner.reached == []


@pytest.mark.asyncio
async def test_inactive_header_names_are_matched_case_insensitively_and_other_headers_pass():
    guard, inner = make_guard(active=False)
    assert (await http(guard, headers=[(b"X-Forwarded-For", b"1.2.3.4")]))[0] == 403
    assert (await http(guard, headers=hdrs(("x-forwarded-proto", "https"), ("origin", "http://localhost:3001"))))[0] == 200


@pytest.mark.asyncio
async def test_non_http_scopes_pass_through_untouched():
    guard, inner = make_guard()
    seen = []

    async def app(scope, receive, send):
        seen.append(scope["type"])

    g = MobileAuthGuard(app, policy=guard.policy, session_valid=guard.session_valid)
    await g({"type": "lifespan"}, None, None)
    assert seen == ["lifespan"]


# ── active mode, direct requests ─────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("peer", ["127.0.0.1", "127.9.9.9", "::1", "::ffff:127.0.0.1", "192.168.1.20"])
async def test_direct_request_from_a_trusted_network_passes_as_today(peer):
    guard, inner = make_guard()
    assert (await http(guard, client=(peer, 1)))[0] == 200
    assert (await http(guard, method="POST", path="/broker/stock-order", client=(peer, 1)))[0] == 200
    assert closed_with(await ws(guard, client=(peer, 1))) is None
    assert guard.calls == []          # no session lookup for direct traffic


@pytest.mark.asyncio
@pytest.mark.parametrize("peer", [("203.0.113.9", 1), ("10.8.0.2", 1), ("192.168.2.20", 1),
                                  ("testclient", 50000), ("", 0), None, ("not-an-ip", 1)])
async def test_direct_request_from_any_other_source_is_refused_even_a_vpn_client(peer):
    guard, inner = make_guard()
    status, body = await http(guard, client=peer)
    assert status == 403 and "detail" in json.loads(body)
    assert closed_with(await ws(guard, client=peer)) == 4403
    assert inner.reached == []


@pytest.mark.asyncio
async def test_loopback_stays_trusted_when_a_lan_list_is_configured_and_default_is_loopback_only():
    guard, inner = make_guard(MOBILE_TRUSTED_NETS="")
    assert (await http(guard, client=("127.0.0.1", 1)))[0] == 200
    assert (await http(guard, client=("::1", 1)))[0] == 200
    assert (await http(guard, client=("192.168.1.20", 1)))[0] == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("peer", ["127.0.0.1", "192.168.1.20"])
@pytest.mark.parametrize("name", FORWARDED)
async def test_proxy_marks_without_the_secret_are_refused_even_from_a_trusted_source(peer, name):
    guard, inner = make_guard()
    assert (await http(guard, client=(peer, 1), headers=hdrs((name, "198.51.100.7"))))[0] == 403
    assert closed_with(await ws(guard, client=(peer, 1), headers=hdrs((name, "198.51.100.7")))) == 4403
    assert inner.reached == []


@pytest.mark.asyncio
@pytest.mark.parametrize("host", [API_HOST, "API.Example.Test", f"{API_HOST}:443", f"{API_HOST}.", f"{API_HOST.upper()}:8443"])
@pytest.mark.parametrize("peer", ["127.0.0.1", "192.168.1.20"])
async def test_host_equal_to_the_api_name_without_the_secret_is_refused(peer, host):
    guard, inner = make_guard()
    assert (await http(guard, client=(peer, 1), headers=hdrs(("host", host))))[0] == 403
    assert closed_with(await ws(guard, client=(peer, 1), headers=hdrs(("host", host)))) == 4403
    assert inner.reached == []


@pytest.mark.asyncio
async def test_other_host_names_are_not_mistaken_for_the_api_host():
    guard, inner = make_guard()
    for host in ("localhost:8000", "127.0.0.1:8000", f"x{API_HOST}", f"{API_HOST}.evil.test", "app.example.test"):
        assert (await http(guard, headers=hdrs(("host", host))))[0] == 200


@pytest.mark.asyncio
async def test_spoofed_xff_127_from_an_untrusted_peer_is_refused():
    guard, inner = make_guard()
    assert (await http(guard, client=("203.0.113.9", 1), headers=hdrs(("x-forwarded-for", "127.0.0.1"))))[0] == 403
    assert inner.reached == []


@pytest.mark.asyncio
async def test_wrong_secret_values_are_not_edge_requests():
    guard, inner = make_guard()
    bad = ["", "wrong", SECRET[:-1], SECRET + "x", SECRET.upper(), " " + SECRET]
    for value in bad:
        h = hdrs(("x-bamendjou-edge", value), *SESSION)
        assert (await http(guard, client=("203.0.113.9", 1), headers=h))[0] == 403           # untrusted peer
        assert (await http(guard, client=("127.0.0.1", 1), headers=h + hdrs(("x-forwarded-for", "1.1.1.1"))))[0] == 403
    assert inner.reached == []
    assert guard.calls == []                 # a wrong secret never reaches the session lookup


@pytest.mark.asyncio
async def test_wrong_secret_from_loopback_without_marks_is_the_desktop_and_passes():
    guard, inner = make_guard()
    assert (await http(guard, headers=hdrs(("x-bamendjou-edge", "wrong"))))[0] == 200


def test_secret_comparison_is_constant_time(monkeypatch):
    import app.mobile_auth_guard as mod
    seen = []
    real = mod.hmac.compare_digest

    def spy(a, b):
        seen.append((a, b))
        return real(a, b)

    monkeypatch.setattr(mod.hmac, "compare_digest", spy)
    guard, _ = make_guard()
    import asyncio
    asyncio.run(http(guard, headers=edge()))
    assert (SECRET.encode(), SECRET.encode()) in seen


# ── active mode, edge requests ───────────────────────────────────────────────

@pytest.mark.asyncio
async def test_edge_open_list_needs_no_session_and_nothing_else_does():
    guard, inner = make_guard()
    # GET /health and every /api/mobile-auth/* ceremony pass without a cookie.
    assert (await http(guard, headers=edge(session=False), path="/health"))[0] == 200
    assert (await http(guard, headers=edge(session=False), path="/api/mobile-auth/session"))[0] == 200
    for method in ("POST", "GET"):
        assert (await http(guard, method=method, headers=edge(session=False), path="/api/mobile-auth/login/begin"))[0] == 200
    assert (await http(guard, method="POST", headers=edge(session=False), path="/api/mobile-auth/register/finish"))[0] == 200
    assert guard.calls == []
    # Anything else is refused 401 without a session, whatever the method.
    for method, path in [("GET", "/api/watchlist"), ("POST", "/health"), ("GET", "/healthz"),
                         ("POST", "/api/watchlist"), ("GET", "/api/mobile-authx"), ("GET", "/broker/status")]:
        status, body = await http(guard, method=method, headers=edge(session=False), path=path)
        assert status == 401, (method, path)
        assert json.loads(body)["detail"]


@pytest.mark.asyncio
async def test_edge_with_an_invalid_session_is_401_and_the_inner_app_is_not_reached():
    guard, inner = make_guard()
    for cookie in ("bamendjou_session=nope", "other=1", "bamendjou_session=", "bamendjou_session=good-token-x"):
        h = hdrs(*EDGE, ("cookie", cookie))
        assert (await http(guard, headers=h))[0] == 401
        assert closed_with(await ws(guard, headers=h)) == 4401
    assert inner.reached == []


@pytest.mark.asyncio
async def test_edge_websocket_without_session_is_closed_4401_before_accept():
    guard, inner = make_guard()
    sent = await ws(guard, headers=edge(session=False))
    assert [m["type"] for m in sent] == ["websocket.close"] and sent[0]["code"] == 4401
    assert inner.reached == []


@pytest.mark.asyncio
async def test_edge_valid_session_reads_pass_and_session_token_is_taken_from_the_cookie():
    guard, inner = make_guard()
    h = hdrs(*EDGE, ("cookie", f"theme=dark; bamendjou_session={GOOD}; x=1"))
    for method in ("GET", "HEAD", "OPTIONS"):
        assert (await http(guard, method=method, headers=h, path="/api/watchlist"))[0] == 200
    assert (await http(guard, headers=h, path="/settings/risk"))[0] == 200
    assert guard.calls and set(guard.calls) == {GOOD}
    # Caddy adds forwarded headers itself; an edge request carrying them is fine.
    h2 = edge(("x-forwarded-for", "198.51.100.7"), ("host", API_HOST))
    assert (await http(guard, headers=h2, client=("127.0.0.1", 1)))[0] == 200


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "TRACE", "post"])
async def test_edge_valid_session_non_read_methods_are_403_read_only(method):
    guard, inner = make_guard()
    status, body = await http(guard, method=method, headers=edge(), path="/api/watchlist")
    assert status == 403 and "read-only" in json.loads(body)["detail"].lower()
    assert inner.reached == []


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/api/data/index-lists/preview", "/api/data/index-lists/apply",
                                  "/api/data/sp500/update", "/api/data/sp500/schedule"])
async def test_edge_valid_session_cannot_post_to_the_index_list_routes(path):
    """INDEX-LISTS-AUTO-UPDATE T5: Preview, Apply, Run now and the schedule are desktop-only writes."""
    guard, inner = make_guard()
    status, body = await http(guard, method="POST", headers=edge(), path=path)
    assert status == 403 and "read-only" in json.loads(body)["detail"].lower()
    assert inner.reached == []


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/api/data/index-lists/report", "/api/data/index-lists/status"])
async def test_edge_valid_session_may_read_the_index_list_report_and_counts(path):
    guard, inner = make_guard()
    assert (await http(guard, headers=edge(), path=path))[0] == 200


@pytest.mark.asyncio
async def test_edge_open_list_post_is_not_blocked_by_the_read_only_rule():
    guard, inner = make_guard()
    assert (await http(guard, method="POST", headers=edge(), path="/api/mobile-auth/logout"))[0] == 200


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS", "POST", "PUT", "DELETE"])
@pytest.mark.parametrize("path", ["/settings/credentials", "/broker/status", "/auto-trade/status",
                                  "/broker", "/auto-trade", "/broker/attempts/1/verify",
                                  "/settings/credentials/", "/settings/credentials/x",
                                  "/api/stock-scan", "/api/stock-scan/last", "/api/stock-scan/last-request",
                                  "/api/stock-scan/last-run"])
async def test_edge_valid_session_denied_prefixes_are_403_for_any_method(method, path):
    guard, inner = make_guard()
    assert (await http(guard, method=method, headers=edge(), path=path))[0] == 403
    assert inner.reached == []


@pytest.mark.asyncio
@pytest.mark.parametrize("path, root", [
    ("//broker/status", ""), ("///auto-trade/status", ""), ("/settings//credentials", ""),
    ("/./broker/status", ""), ("/api/../broker/status", ""), ("/api/x/../../auto-trade/fire", ""),
    ("/broker/./attempts", ""), ("/settings/./credentials", ""), ("/broker//status", ""),
    ("/prefix/broker/status", "/prefix"), ("/prefix//settings/credentials", "/prefix"),
    ("/settings/risk/../credentials", ""),
])
async def test_path_tricks_do_not_slip_past_the_deny_list(path, root):
    guard, inner = make_guard()
    assert (await http(guard, headers=edge(), path=path, root_path=root))[0] == 403
    assert inner.reached == []


@pytest.mark.asyncio
async def test_open_list_requires_an_already_normal_path_so_tricks_cannot_borrow_it():
    guard, inner = make_guard()
    for path in ("//health", "/health/../broker/status", "/api/mobile-auth/../../broker/status", "/./health"):
        assert (await http(guard, headers=edge(session=False), path=path))[0] == 401, path
    # even with a session the traversal into a denied prefix is refused
    assert (await http(guard, headers=edge(), path="/api/mobile-auth/../../broker/status"))[0] == 403


@pytest.mark.asyncio
async def test_paths_are_case_as_routed_so_a_case_variant_is_not_a_denied_prefix():
    # Starlette routing is case-sensitive: /Broker/status is a 404, not the broker.
    guard, inner = make_guard()
    assert (await http(guard, headers=edge(), path="/Broker/status"))[0] == 200


@pytest.mark.asyncio
async def test_edge_websockets_follow_the_same_rules():
    guard, inner = make_guard()
    assert closed_with(await ws(guard, headers=edge(), path="/ws/alerts")) is None
    assert closed_with(await ws(guard, headers=edge(), path="/chart/stream/AAPL")) is None
    assert closed_with(await ws(guard, headers=edge(), path="/broker/stream")) == 4403
    assert closed_with(await ws(guard, headers=edge(), path="//auto-trade/stream")) == 4403
    assert [p for _, p in inner.reached] == ["/ws/alerts", "/chart/stream/AAPL"]


@pytest.mark.asyncio
async def test_a_failing_session_lookup_fails_closed_with_503_and_a_ws_close():
    async def boom(token):
        raise RuntimeError("database is down")

    guard, inner = make_guard(session_valid=boom)
    status, body = await http(guard, headers=edge())
    assert status == 503 and "detail" in json.loads(body)
    assert closed_with(await ws(guard, headers=edge())) is not None
    assert inner.reached == []


# ── MOBILE-P2-SCAN-JOBS T4: the four phone writes ────────────────────────────

ID32 = "0123456789abcdef0123456789abcdef"
ALLOWED_WRITES = [("POST", "/api/scan-jobs"), ("POST", f"/api/scan-jobs/{ID32}/cancel"),
                  ("POST", "/api/push/subscribe"), ("DELETE", "/api/push/subscribe")]


def test_the_write_allowlist_is_exactly_the_pinned_pairs():
    from app import mobile_auth_guard as g
    assert g.PHONE_WRITES_TEXT == (
        "POST /api/scan-jobs, POST /api/scan-jobs/{id}/cancel, "
        "POST /api/push/subscribe, DELETE /api/push/subscribe, "
        "POST /api/phone-orders/exit-methods, POST /api/phone-orders/preview, "
        "POST /api/phone-orders/confirm, POST /api/phone-orders/{rec_id}/cancel, "
        "POST /api/phone-orders/{rec_id}/reconcile")
    assert g.PHONE_WRITE_PAIRS == {
        ("POST", "/api/scan-jobs"), ("POST", "/api/push/subscribe"), ("DELETE", "/api/push/subscribe"),
        ("POST", "/api/phone-orders/exit-methods"), ("POST", "/api/phone-orders/preview"),
        ("POST", "/api/phone-orders/confirm")}
    every = ALLOWED_WRITES + ORDER_WRITES
    assert [(m, p) for m, p in every if g.is_allowed_write(m, p)] == every
    assert not g.is_allowed_write("GET", "/api/scan-jobs")


# MOBILE-P3-PAPER-TRADE T5 (#848): the paper-order writes (plan 3.8).
REC = "REC-1700000000000-A9ZZ"
ORDER_WRITES = [("POST", "/api/phone-orders/exit-methods"), ("POST", "/api/phone-orders/preview"),
                ("POST", "/api/phone-orders/confirm"), ("POST", f"/api/phone-orders/{REC}/cancel"),
                ("POST", f"/api/phone-orders/{REC}/reconcile")]


# MOBILE-P4 (#722, plan 3.7): live is switched on the PC only.
@pytest.mark.asyncio
@pytest.mark.parametrize("method, path", [
    ("GET", "/broker/live/tradier"), ("POST", "/broker/live/tradier/enable"),
    ("POST", "/broker/live/tradier/disable")])
async def test_edge_the_live_switch_is_out_of_reach_from_the_phone(method, path):
    guard, inner = make_guard()
    assert (await http(guard, method=method, headers=edge(), path=path))[0] == 403
    assert inner.reached == []


@pytest.mark.asyncio
async def test_edge_the_live_state_read_needs_a_session():
    guard, inner = make_guard()
    assert (await http(guard, headers=edge(session=False), path="/api/phone-orders/live"))[0] == 401
    assert inner.reached == []
    assert (await http(guard, headers=edge(), path="/api/phone-orders/live"))[0] == 200
    assert inner.reached == [("http", "/api/phone-orders/live")]


@pytest.mark.asyncio
async def test_edge_a_live_preview_is_the_same_allowed_write():
    guard, inner = make_guard()
    assert (await http(guard, method="POST", headers=edge(), path="/api/phone-orders/preview",
                       body=b'{"account": "live", "confirm_live": true}'))[0] == 200
    assert inner.reached == [("http", "/api/phone-orders/preview")]


@pytest.mark.asyncio
@pytest.mark.parametrize("method, path", ORDER_WRITES)
async def test_edge_the_order_writes_need_a_session_and_then_reach_the_app(method, path):
    guard, inner = make_guard()
    assert (await http(guard, method=method, headers=edge(session=False), path=path))[0] == 401
    assert inner.reached == []
    assert (await http(guard, method=method, headers=edge(), path=path))[0] == 200
    assert inner.reached == [("http", path)]


@pytest.mark.asyncio
@pytest.mark.parametrize("path", [
    "/api/phone-orders", "/api/phone-orders/", "/api/phone-orders/confirm/", "//api/phone-orders/confirm",
    "/api/phone-orders/confirm/x", "/api/phone-orders/Confirm", "/api/phone-orders/./confirm",
    f"/api/phone-orders/{REC}", f"/api/phone-orders/{REC}/cancel/", f"/api/phone-orders/{REC}/reconcile/x",
    f"/api/phone-orders/{REC}/confirm", f"/api/phone-orders/{REC}/delete",
    f"/api/phone-orders/{REC}x/cancel", f"/api/phone-orders/{REC}/cancel\n",
    f"/api/phone-orders/{REC.lower()}/cancel", "/api/phone-orders/REC-170000000000-A9ZZ/cancel",
    "/api/phone-orders/REC-17000000000000-A9ZZ/cancel", "/api/phone-orders/REC-1700000000000-A9Z/cancel",
    "/api/phone-orders/REC-1700000000000-A9ZZZ/reconcile", "/api/phone-orders/REC-1700000000000-a9zz/cancel",
    "/api/phone-orders/REC-170000000000\u0663-A9ZZ/cancel", "/api/phone-orders/x/cancel",
    "/broker/option-order", "/broker/stock-order", "/auto-trade/fire", "/api/portfolio",
    "/api/portfolio/preview", f"/api/portfolio/{REC}", f"/api/portfolio/{REC}/close", "/api/stock-scan",
    "/settings/credentials", "/broker/../api/phone-orders/confirm",
])
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
async def test_edge_valid_session_near_misses_of_the_order_writes_are_403(method, path):
    guard, inner = make_guard()
    assert (await http(guard, method=method, headers=edge(), path=path))[0] == 403, path
    assert inner.reached == []


@pytest.mark.asyncio
@pytest.mark.parametrize("path", [p for _, p in ORDER_WRITES])
@pytest.mark.parametrize("method", ["PUT", "PATCH", "DELETE"])
async def test_edge_valid_session_other_methods_on_the_order_paths_are_403(method, path):
    guard, inner = make_guard()
    assert (await http(guard, method=method, headers=edge(), path=path))[0] == 403
    assert inner.reached == []


@pytest.mark.asyncio
@pytest.mark.parametrize("method, path", ALLOWED_WRITES)
async def test_edge_valid_session_the_four_writes_reach_the_app(method, path):
    guard, inner = make_guard()
    assert (await http(guard, method=method, headers=edge(), path=path))[0] == 200
    assert inner.reached == [("http", path)]


@pytest.mark.asyncio
@pytest.mark.parametrize("method, path", ALLOWED_WRITES)
async def test_edge_no_or_invalid_session_the_four_writes_are_401(method, path):
    guard, inner = make_guard()
    assert (await http(guard, method=method, headers=edge(session=False), path=path))[0] == 401
    assert (await http(guard, method=method, headers=hdrs(*EDGE, ("cookie", "bamendjou_session=nope")), path=path))[0] == 401
    assert inner.reached == []


@pytest.mark.asyncio
@pytest.mark.parametrize("path", [
    "/broker/../api/scan-jobs", "//api/scan-jobs", "/api/scan-jobs/", "/api/scan-jobs/%2e%2e/x",
    "/api/scan-jobs/../scan-jobs", "/./api/scan-jobs", "/api//scan-jobs",
    f"/api/scan-jobs/{ID32}/cancel/", f"/api/scan-jobs//{ID32}/cancel", f"/api/scan-jobs/./{ID32}/cancel",
    f"/api/scan-jobs/{ID32}x/cancel", f"/api/scan-jobs/{ID32}0/cancel",         # 33 hex and 33 chars
    f"/api/scan-jobs/{ID32[:-1]}/cancel",                                        # 31 hex
    f"/api/scan-jobs/{ID32.upper()}/cancel", f"/api/scan-jobs/{ID32[:-1]}G/cancel",
    "/api/scan-jobs/x/cancel", "/api/scan-jobs/cancel", "/api/scan-jobs/entries",
    f"/api/scan-jobs/{ID32}", f"/api/scan-jobs/{ID32}/cancel/x", "/api/scan-jobs/%2e%2e/api/scan-jobs",
    "/api/push/subscribe/", "//api/push/subscribe", "/api/push/subscribe/x", "/api/push", "/API/scan-jobs",
    "/api/push/public-key", "/api/scan-jobs/" + ID32 + "/cancel%0a",
])
@pytest.mark.parametrize("method", ["POST", "DELETE"])
async def test_edge_valid_session_near_misses_of_the_four_writes_are_403(method, path):
    guard, inner = make_guard()
    assert (await http(guard, method=method, headers=edge(), path=path))[0] == 403, path
    assert inner.reached == []


@pytest.mark.asyncio
@pytest.mark.parametrize("path", [p for _, p in ALLOWED_WRITES])
@pytest.mark.parametrize("method", ["PUT", "PATCH", "TRACE", "post", "Delete", "GET-X"])
async def test_edge_valid_session_other_methods_on_the_four_paths_are_403(method, path):
    guard, inner = make_guard()
    status, _ = await http(guard, method=method, headers=edge(), path=path)
    # "post" / "Delete" are upper-cased like every other method the guard sees: they ARE the allowed ones
    expected_pair = (method.upper(), path) in ALLOWED_WRITES
    assert status == (200 if expected_pair else 403), (method, path)


@pytest.mark.asyncio
@pytest.mark.parametrize("method, path", [("POST", "/api/scan-jobs"), ("POST", f"/api/scan-jobs/{ID32}/cancel"),
                                          ("POST", "/api/push/subscribe"), ("DELETE", "/api/push/subscribe")])
async def test_a_root_path_variant_is_never_rescued_by_the_allowlist(method, path):
    guard, inner = make_guard()
    # the app mounted under /prefix: the raw path is /prefix/api/..., root_path /prefix. The allowlist
    # must not strip root_path, so this is a read-only 403 even though the stripped path would match.
    assert (await http(guard, method=method, headers=edge(), path="/prefix" + path, root_path="/prefix"))[0] == 403
    # root_path set on an otherwise exact raw path does not matter: the raw path is what is compared
    assert (await http(guard, method=method, headers=edge(), path=path, root_path="/prefix"))[0] == 200
    assert (await http(guard, method=method, headers=edge(), path=path, root_path="/api"))[0] == 200
    assert [p for _, p in inner.reached] == [path, path]


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "GET"])
@pytest.mark.parametrize("path", ["/broker/api/scan-jobs", "/auto-trade/api/push/subscribe",
                                  "/settings/credentials/api/scan-jobs", "/broker/../api/scan-jobs",
                                  "/api/x/../../broker/stock-order", "/broker"])
async def test_denied_prefixes_stay_403_for_any_method_even_next_to_the_allowlist(method, path):
    guard, inner = make_guard()
    assert (await http(guard, method=method, headers=edge(), path=path))[0] == 403
    assert inner.reached == []


@pytest.mark.asyncio
async def test_denied_check_runs_before_the_allowlist(monkeypatch):
    """A denied spelling can never be rescued: even if the allowlist said yes, _is_denied wins."""
    from app import mobile_auth_guard as g
    monkeypatch.setattr(g, "is_allowed_write", lambda method, path: True)
    guard, inner = make_guard()
    for path in ("/broker/stock-order", "/auto-trade/arm", "/settings/credentials", "//broker/x",
                 "/prefix/broker/x"):
        for method in ("POST", "DELETE"):
            assert (await http(guard, method=method, headers=edge(), path=path,
                               root_path="/prefix" if path.startswith("/prefix") else ""))[0] == 403, path
    assert inner.reached == []


@pytest.mark.asyncio
async def test_the_allowlist_does_not_apply_to_websockets_or_before_the_session_check():
    guard, inner = make_guard()
    assert closed_with(await ws(guard, headers=edge(session=False), path="/api/scan-jobs")) == 4401
    assert inner.reached == []


# ── normalisation helper ─────────────────────────────────────────────────────

@pytest.mark.parametrize("raw, expected", [
    ("/", "/"), ("", "/"), ("/a/b", "/a/b"), ("/a//b", "/a/b"), ("/a/./b", "/a/b"), ("/a/b/../c", "/a/c"),
    ("/../a", "/a"), ("/a/b/", "/a/b"), ("//a", "/a"), ("/a/%2e%2e/b", "/a/%2e%2e/b"),
])
def test_normalise_path(raw, expected):
    assert normalise_path(raw) == expected


# ── configuration and startup ────────────────────────────────────────────────

def test_present_means_any_mobile_or_webauthn_variable_even_empty_or_lowercase():
    s = Settings(_env_file=None)
    assert mobile_settings_present(s, environ={}) is False
    assert mobile_settings_present(s, environ={"PATH": "x", "MOBILITY": "1"}) is False
    for name in ("MOBILE_EDGE_SECRET", "MOBILE_API_HOST", "MOBILE_TRUSTED_NETS", "MOBILE_SESSION_DAYS",
                 "WEBAUTHN_RP_ID", "WEBAUTHN_ORIGIN", "MOBILE_ANYTHING_ELSE", "WEBAUTHN_FUTURE", "mobile_api_host"):
        assert mobile_settings_present(s, environ={name: ""}) is True, name
    # a value that only reached Settings (a .env file) counts too
    assert mobile_settings_present(Settings(_env_file=None, MOBILE_API_HOST="api.example.test"), environ={}) is True


@pytest.mark.parametrize("env", [
    {"MOBILE_EDGE_SECRET": "x" * 31},
    {"MOBILE_EDGE_SECRET": ""},
    {"MOBILE_EDGE_SECRET": "x" * 31, "WEBAUTHN_RP_ID": "example.test", "WEBAUTHN_ORIGIN": "https://app.example.test"},
    {"WEBAUTHN_RP_ID": "example.test"},
    {"WEBAUTHN_ORIGIN": "https://app.example.test"},
    {"WEBAUTHN_RP_ID": "example.test", "WEBAUTHN_ORIGIN": "https://app.example.test"},
    {"MOBILE_API_HOST": API_HOST},
    {"MOBILE_TRUSTED_NETS": "192.168.1.0/24"},
    {"MOBILE_SESSION_DAYS": "14"},
    {"MOBILE_SOMETHING_NEW": "1"},
    {"MOBILE_API_HOST": API_HOST, "MOBILE_TRUSTED_NETS": "192.168.1.0/24", "MOBILE_EDGE_SECRET": "abcdefgh"},
])
def test_startup_is_refused_when_any_mobile_setting_is_present_without_a_valid_secret(monkeypatch, env):
    from app.main import create_app
    for name in list(__import__("os").environ):
        if name.upper().startswith(("MOBILE_", "WEBAUTHN_")):
            monkeypatch.delenv(name)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    try:
        with pytest.raises(MobileConfigError) as err:
            create_app()
    finally:
        get_settings.cache_clear()
    assert "MOBILE_EDGE_SECRET" in str(err.value)
    secret = env.get("MOBILE_EDGE_SECRET")
    if secret:
        assert secret not in str(err.value)


@pytest.mark.parametrize("nets", ["not-a-network", "192.168.1.0/33", "192.168.1.0/24, banana", "::zz/64"])
def test_an_unparseable_trusted_network_list_refuses_startup(nets):
    with pytest.raises(MobileConfigError) as err:
        build_policy(settings(MOBILE_TRUSTED_NETS=nets), environ={"MOBILE_EDGE_SECRET": SECRET})
    assert "MOBILE_TRUSTED_NETS" in str(err.value)


def test_trusted_networks_accept_a_list_with_spaces_and_host_bits():
    policy = build_policy(settings(MOBILE_TRUSTED_NETS=" 192.168.1.0/24 , 10.0.0.5/8 ,"), environ={})
    text = {str(n) for n in policy.trusted_nets}
    assert {"192.168.1.0/24", "10.0.0.0/8", "127.0.0.0/8", "::1/128"} <= text


class _Records(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record):
        self.records.append(record)


@pytest.fixture
def caplog():
    """Records the "uvicorn.error" logger directly. pytest's own caplog relies on
    propagation to the root logger, which another test's uvicorn logging setup
    can switch off for the whole session."""
    logger = logging.getLogger("uvicorn.error")
    handler, level = _Records(), logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)

    class _View:
        records = handler.records

        @staticmethod
        def at_level(*_a, **_k):
            import contextlib
            return contextlib.nullcontext()

    yield _View
    logger.removeHandler(handler)
    logger.setLevel(level)


@pytest.fixture
def clean_env(monkeypatch):
    import os
    for name in list(os.environ):
        if name.upper().startswith(("MOBILE_", "WEBAUTHN_")):
            monkeypatch.delenv(name)
    get_settings.cache_clear()
    yield monkeypatch
    get_settings.cache_clear()


def _middleware_names(app):
    return [m.cls.__name__ for m in app.user_middleware]


def test_guard_sits_between_the_json_guard_and_cors_with_cors_outermost(clean_env):
    from app.main import create_app
    assert _middleware_names(create_app()) == ["CORSMiddleware", "MobileAuthGuard", "NonFiniteJsonGuard"]
    clean_env.setenv("MOBILE_EDGE_SECRET", SECRET)
    get_settings.cache_clear()
    assert _middleware_names(create_app()) == ["CORSMiddleware", "MobileAuthGuard", "NonFiniteJsonGuard"]


def test_nothing_set_leaves_routes_and_openapi_exactly_as_without_the_guard(clean_env):
    """No mobile setting: same routes, same OpenAPI and same middleware as before
    this ticket except the guard itself, and ordinary requests behave as before."""
    import app.main as main_mod
    from fastapi.testclient import TestClient
    from tests.route_inventory import iter_all_routes

    app = main_mod.create_app()
    clean_env.setattr(main_mod, "_install_mobile_guard", lambda app, policy: None)   # the app as it was before T2
    bare = main_mod.create_app()
    assert _middleware_names(bare) == ["CORSMiddleware", "NonFiniteJsonGuard"]
    assert _middleware_names(app) == ["CORSMiddleware", "MobileAuthGuard", "NonFiniteJsonGuard"]

    def inventory(a):
        return sorted((r.path, tuple(sorted(getattr(r, "methods", None) or ()))) for r in iter_all_routes(a.routes))

    assert inventory(app) == inventory(bare) and len(inventory(app)) >= 100
    assert app.openapi() == bare.openapi()
    text = json.dumps(app.openapi()).lower()
    assert "mobile" not in text and "bamendjou-edge" not in text
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    cors = client.get("/health", headers={"Origin": "http://localhost:3001"})
    assert cors.headers["access-control-allow-origin"] == "http://localhost:3001"
    assert client.get("/health", headers={"X-Forwarded-For": "1.2.3.4"}).status_code == 403
    assert client.post("/api/mobile-auth/login/begin").status_code == 404


def test_a_valid_secret_alone_starts_with_the_guard_active_and_no_login_router(clean_env, caplog):
    """Secret valid but WEBAUTHN_RP_ID / WEBAUTHN_ORIGIN missing: the guard is active
    (everything from outside is refused), the passkey router is not mounted, and a
    WARNING says login is unavailable. Fail closed, not fail open."""
    from app.main import create_app
    from fastapi.testclient import TestClient
    clean_env.setenv("MOBILE_EDGE_SECRET", SECRET)
    get_settings.cache_clear()
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        app = create_app()
    assert any(r.levelno == logging.WARNING and "WEBAUTHN" in r.getMessage() for r in caplog.records)
    client = TestClient(app, client=("127.0.0.1", 50000))
    assert client.get("/health").status_code == 200
    assert client.get("/health", headers={"X-Bamendjou-Edge": SECRET}).status_code == 200
    assert client.get("/api/watchlist", headers={"X-Bamendjou-Edge": SECRET}).status_code == 401
    assert client.post("/api/mobile-auth/login/begin", headers={"X-Bamendjou-Edge": SECRET}).status_code == 404


def test_startup_policy_line_describes_the_policy_and_never_the_secret(clean_env, caplog):
    from app.main import create_app
    clean_env.setenv("MOBILE_EDGE_SECRET", SECRET)
    clean_env.setenv("WEBAUTHN_RP_ID", "example.test")
    clean_env.setenv("WEBAUTHN_ORIGIN", "https://app.example.test")
    clean_env.setenv("MOBILE_API_HOST", API_HOST)
    clean_env.setenv("MOBILE_TRUSTED_NETS", LAN)
    get_settings.cache_clear()
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        create_app()
    lines = [r.getMessage() for r in caplog.records if "mobile access policy" in r.getMessage()]
    assert len(lines) == 1
    line = lines[0]
    for fragment in ("active", API_HOST, LAN, "127.0.0.0/8", "/broker", "/auto-trade", "/settings/credentials", "read-only",
                     "POST /api/scan-jobs", "POST /api/scan-jobs/{id}/cancel",
                     "POST /api/push/subscribe", "DELETE /api/push/subscribe",
                     "POST /api/phone-orders/exit-methods", "POST /api/phone-orders/preview",
                     "POST /api/phone-orders/confirm", "POST /api/phone-orders/{rec_id}/cancel",
                     "POST /api/phone-orders/{rec_id}/reconcile"):
        assert fragment in line, fragment
    assert SECRET not in line
    assert all(SECRET not in r.getMessage() for r in caplog.records)


def test_inactive_policy_line_says_so(clean_env, caplog):
    from app.main import create_app
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        create_app()
    lines = [r.getMessage() for r in caplog.records if "mobile access policy" in r.getMessage()]
    assert len(lines) == 1 and "inactive" in lines[0]
