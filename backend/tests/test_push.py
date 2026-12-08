"""MOBILE-P2-SCAN-JOBS T5: Web Push backend (subscriptions, VAPID config, SSRF defence, sender).

Every send goes through one injectable function (push._http_send) and one injectable
resolver (push._resolve); no test touches pywebpush or the network."""
from __future__ import annotations

import base64
import json

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.database as dbmod
from app.database import get_db
from app.models.push_subscription import PushBase, PushSubscription
from app.services import push

GOOD_HOST = "fcm.googleapis.com"
GOOD_ENDPOINT = f"https://{GOOD_HOST}/fcm/send/abc123"
P256DH = base64.urlsafe_b64encode(b"\x04" + b"k" * 64).decode().rstrip("=")
AUTH = base64.urlsafe_b64encode(b"a" * 16).decode().rstrip("=")
VAPID = ("pub-key", "priv-key", "mailto:me@example.test")


def body(endpoint=GOOD_ENDPOINT, p256dh=P256DH, auth=AUTH):
    return {"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}}


@pytest.fixture
async def env(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'push.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(PushBase.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(dbmod, "AsyncSessionLocal", factory)
    monkeypatch.setattr(push, "vapid_config", lambda: VAPID)
    sent, state = [], {"status": 201, "ips": ["34.120.1.1"]}

    def fake_send(info, payload, vapid):
        sent.append((info, payload, vapid))
        return state["status"]

    monkeypatch.setattr(push, "_http_send", fake_send)
    monkeypatch.setattr(push, "_resolve", lambda host: list(state["ips"]))

    api = FastAPI()
    from app.routers.push import router
    api.include_router(router)

    async def _db():
        async with factory() as s:
            yield s

    api.dependency_overrides[get_db] = _db

    class Env:
        pass
    e = Env()
    e.factory, e.sent, e.state = factory, sent, state
    e.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://t")
    e.rows = lambda: _rows(factory)
    yield e
    await e.client.aclose()
    await engine.dispose()


async def _rows(factory):
    async with factory() as db:
        return (await db.execute(select(PushSubscription))).scalars().all()


# ── config: unset = disabled ─────────────────────────────────────────────────

async def test_unset_config_means_503_on_all_three_endpoints(env, monkeypatch):
    monkeypatch.setattr(push, "vapid_config", lambda: None)
    assert (await env.client.get("/api/push/public-key")).status_code == 503
    assert (await env.client.post("/api/push/subscribe", json=body())).status_code == 503
    assert (await env.client.request("DELETE", "/api/push/subscribe", json={"endpoint": GOOD_ENDPOINT})).status_code == 503
    assert await env.rows() == []


def test_vapid_config_needs_all_three_names_and_never_uses_mobile_names(monkeypatch):
    from app.config import Settings, get_settings
    fields = Settings.model_fields
    assert {"PUSH_VAPID_PUBLIC_KEY", "PUSH_VAPID_PRIVATE_KEY", "PUSH_VAPID_SUBJECT"} <= set(fields)
    assert not [n for n in fields if n.startswith("PUSH_") and n.upper().startswith(("MOBILE_", "WEBAUTHN_"))]
    for name in ("PUSH_VAPID_PUBLIC_KEY", "PUSH_VAPID_PRIVATE_KEY", "PUSH_VAPID_SUBJECT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PUSH_VAPID_PUBLIC_KEY", "pub")
    monkeypatch.setenv("PUSH_VAPID_PRIVATE_KEY", "priv")
    get_settings.cache_clear()
    try:
        assert push.vapid_config() is None                      # subject missing
        monkeypatch.setenv("PUSH_VAPID_SUBJECT", "mailto:x@example.test")
        get_settings.cache_clear()
        assert push.vapid_config() == ("pub", "priv", "mailto:x@example.test")
    finally:
        get_settings.cache_clear()


async def test_public_key_returns_only_the_public_key(env):
    r = await env.client.get("/api/push/public-key")
    assert r.status_code == 200 and r.json() == {"publicKey": "pub-key"}
    assert "priv-key" not in r.text


# ── subscribe: happy path, upsert, delete ────────────────────────────────────

async def test_subscribe_stores_row_and_resubscribe_updates_keys(env):
    assert (await env.client.post("/api/push/subscribe", json=body())).status_code in (200, 201)
    other = base64.urlsafe_b64encode(b"\x04" + b"z" * 64).decode().rstrip("=")
    assert (await env.client.post("/api/push/subscribe", json=body(p256dh=other))).status_code in (200, 201)
    rows = await env.rows()
    assert len(rows) == 1 and rows[0].endpoint == GOOD_ENDPOINT and rows[0].p256dh == other


@pytest.mark.parametrize("endpoint", [
    "https://fcm.googleapis.com/fcm/send/x",
    "https://updates.push.services.mozilla.com/wpush/v2/x",
    "https://wns2-par02p.notify.windows.com/w/?token=x",
    "https://web.push.apple.com/QX",
])
async def test_each_allowlisted_host_is_accepted(env, endpoint):
    assert (await env.client.post("/api/push/subscribe", json=body(endpoint))).status_code in (200, 201)


async def test_delete_removes_only_that_endpoint(env):
    await env.client.post("/api/push/subscribe", json=body())
    await env.client.post("/api/push/subscribe", json=body("https://web.push.apple.com/QX"))
    r = await env.client.request("DELETE", "/api/push/subscribe", json={"endpoint": GOOD_ENDPOINT})
    assert r.status_code == 200
    assert [x.endpoint for x in await env.rows()] == ["https://web.push.apple.com/QX"]
    # unknown endpoint is a harmless no-op
    assert (await env.client.request("DELETE", "/api/push/subscribe", json={"endpoint": GOOD_ENDPOINT})).status_code == 200


# ── SSRF rejections: one test each ───────────────────────────────────────────

async def _rejected(env, payload):
    r = await env.client.post("/api/push/subscribe", json=payload)
    assert r.status_code in (400, 422), r.text
    assert await env.rows() == []


async def test_rejects_http(env):
    await _rejected(env, body("http://fcm.googleapis.com/fcm/send/x"))


async def test_rejects_host_not_on_allowlist(env):
    await _rejected(env, body("https://evil.example.com/fcm/send/x"))


async def test_rejects_lookalike_suffix_host(env):
    await _rejected(env, body("https://evilpush.services.mozilla.com/x"))
    await _rejected(env, body("https://fcm.googleapis.com.evil.test/x"))


async def test_rejects_bare_wildcard_domain(env):
    await _rejected(env, body("https://push.services.mozilla.com/x"))


async def test_rejects_ipv4_literal(env):
    await _rejected(env, body("https://127.0.0.1/x"))
    await _rejected(env, body("https://169.254.169.254/latest/meta-data"))


async def test_rejects_ipv6_literal(env):
    await _rejected(env, body("https://[::1]/x"))


async def test_rejects_userinfo(env):
    await _rejected(env, body("https://user:pw@fcm.googleapis.com/x"))
    await _rejected(env, body("https://evil.test\\@fcm.googleapis.com/x"))


async def test_rejects_non_443_port(env):
    await _rejected(env, body("https://fcm.googleapis.com:8443/x"))


async def test_accepts_explicit_443(env):
    assert (await env.client.post("/api/push/subscribe", json=body("https://fcm.googleapis.com:443/x"))).status_code in (200, 201)


async def test_rejects_other_schemes_and_junk(env):
    for bad in ("ftp://fcm.googleapis.com/x", "fcm.googleapis.com/x", "", "https://", "https://fcm.googleapis.com/x y",
                "https://fcm.googleapis.com/x\n"):
        await _rejected(env, body(bad))


async def test_rejects_overlong_endpoint(env):
    await _rejected(env, body("https://fcm.googleapis.com/" + "a" * 600))


async def test_rejects_key_that_is_not_base64url(env):
    await _rejected(env, body(p256dh="not base64url!!"))
    await _rejected(env, body(auth="a+b/c="))


async def test_rejects_overlong_key(env):
    await _rejected(env, body(p256dh="A" * 500))
    await _rejected(env, body(auth="A" * 200))


async def test_rejects_wrong_key_length(env):
    await _rejected(env, body(auth=base64.urlsafe_b64encode(b"a" * 8).decode().rstrip("=")))
    await _rejected(env, body(p256dh=base64.urlsafe_b64encode(b"k" * 10).decode().rstrip("=")))


async def test_rejects_missing_key_fields(env):
    await _rejected(env, {"endpoint": GOOD_ENDPOINT})
    await _rejected(env, {"endpoint": GOOD_ENDPOINT, "keys": {"p256dh": P256DH}})


async def test_cap_of_ten_subscriptions(env):
    for i in range(10):
        r = await env.client.post("/api/push/subscribe", json=body(f"https://fcm.googleapis.com/fcm/send/{i}"))
        assert r.status_code in (200, 201), i
    r = await env.client.post("/api/push/subscribe", json=body("https://fcm.googleapis.com/fcm/send/eleven"))
    assert r.status_code == 409
    assert len(await env.rows()) == 10
    # an existing endpoint can still refresh its keys at the cap
    assert (await env.client.post("/api/push/subscribe", json=body("https://fcm.googleapis.com/fcm/send/3"))).status_code in (200, 201)


# ── sender ───────────────────────────────────────────────────────────────────

async def _sub(env, endpoint=GOOD_ENDPOINT):
    assert (await env.client.post("/api/push/subscribe", json=body(endpoint))).status_code in (200, 201)


async def test_send_delivers_payload_with_text_and_click_target(env):
    await _sub(env)
    await push.send_to_all("Scan done", "Scan done: 3 candidates, Bullish Swing", "ab" * 16)
    assert len(env.sent) == 1
    info, payload, vapid = env.sent[0]
    assert info["endpoint"] == GOOD_ENDPOINT and info["keys"] == {"p256dh": P256DH, "auth": AUTH}
    assert vapid == VAPID
    assert json.loads(payload) == {"title": "Scan done", "body": "Scan done: 3 candidates, Bullish Swing",
                                   "url": "#/scan/" + "ab" * 16}


async def test_send_with_push_disabled_does_nothing(env, monkeypatch):
    await _sub(env)
    monkeypatch.setattr(push, "vapid_config", lambda: None)
    await push.send_to_all("s", "p", "ab" * 16)
    assert env.sent == []


@pytest.mark.parametrize("status", [404, 410])
async def test_404_and_410_drop_the_subscription(env, status):
    await _sub(env)
    await _sub(env, "https://web.push.apple.com/QX")
    env.state["status"] = status
    await push.send_to_all("s", "p", "ab" * 16)
    assert await env.rows() == []


async def test_other_failure_keeps_subscription_and_records_a_fixed_code(env):
    await _sub(env)
    env.state["status"] = 500
    await push.send_to_all("s", "p", "ab" * 16)
    rows = await env.rows()
    assert len(rows) == 1 and rows[0].last_error == "http_500"


async def test_send_exception_never_escapes_or_stores_its_text(env, monkeypatch):
    await _sub(env)

    def boom(*a):
        raise RuntimeError("secret tok_live_9f8e7d6c5b4a39281706")

    monkeypatch.setattr(push, "_http_send", boom)
    await push.send_to_all("s", "p", "ab" * 16)
    rows = await env.rows()
    assert rows[0].last_error == "send_failed"
    assert "tok_live" not in json.dumps([r.last_error for r in rows])


async def test_success_clears_last_error(env):
    await _sub(env)
    env.state["status"] = 500
    await push.send_to_all("s", "p", "ab" * 16)
    env.state["status"] = 201
    await push.send_to_all("s", "p", "ab" * 16)
    assert (await env.rows())[0].last_error is None


async def test_sender_rechecks_host_at_send_time(env):
    await _sub(env)
    async with env.factory() as db:                       # a row planted past the subscribe check
        db.add(PushSubscription(id="b" * 32, endpoint="https://evil.example.com/x", p256dh=P256DH, auth=AUTH))
        await db.commit()
    await push.send_to_all("s", "p", "ab" * 16)
    assert [s[0]["endpoint"] for s in env.sent] == [GOOD_ENDPOINT]
    bad = [r for r in await env.rows() if r.endpoint.startswith("https://evil")][0]
    assert bad.last_error == "blocked_host"


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.1.2.3", "192.168.0.5", "172.16.0.9", "169.254.169.254", "::1",
                                "fe80::1", "fc00::1", "0.0.0.0", "::ffff:127.0.0.1", "224.0.0.1"])
async def test_sender_refuses_non_public_resolutions(env, ip):
    await _sub(env)
    env.state["ips"] = [ip]
    await push.send_to_all("s", "p", "ab" * 16)
    assert env.sent == []
    assert (await env.rows())[0].last_error == "blocked_address"


async def test_sender_refuses_when_any_resolution_is_non_public(env):
    await _sub(env)
    env.state["ips"] = ["34.120.1.1", "10.0.0.1"]
    await push.send_to_all("s", "p", "ab" * 16)
    assert env.sent == []


async def test_sender_refuses_unresolvable_host(env, monkeypatch):
    await _sub(env)

    def fail(host):
        raise OSError("no such host")

    monkeypatch.setattr(push, "_resolve", fail)
    await push.send_to_all("s", "p", "ab" * 16)
    assert env.sent == [] and (await env.rows())[0].last_error == "blocked_address"


async def test_redirect_status_is_a_failure_not_followed(env):
    await _sub(env)
    env.state["status"] = 302
    await push.send_to_all("s", "p", "ab" * 16)
    assert len(env.sent) == 1                              # exactly one request, the redirect is not chased
    assert (await env.rows())[0].last_error == "http_302"


def test_real_sender_disables_redirects(monkeypatch):
    """The production _http_send hands pywebpush a session that forces allow_redirects=False."""
    import sys
    import types
    seen = {}

    class FakeResp:
        status_code = 201

    def fake_webpush(**kw):
        seen.update(kw)
        sess = kw["requests_session"]
        sess.post("https://fcm.googleapis.com/x", data=b"", allow_redirects=True)   # even if a caller asks for redirects
        return FakeResp()

    fake_mod = types.ModuleType("pywebpush")
    fake_mod.webpush = fake_webpush

    class WPE(Exception):
        response = None

    fake_mod.WebPushException = WPE
    monkeypatch.setitem(sys.modules, "pywebpush", fake_mod)
    import requests

    def record(self, method, url, **kw):
        seen["allow_redirects"] = kw.get("allow_redirects")
        return FakeResp()

    monkeypatch.setattr(requests.Session, "request", record)
    assert push._http_send({"endpoint": GOOD_ENDPOINT, "keys": {}}, "{}", VAPID) == 201
    assert seen["allow_redirects"] is False
    assert seen["vapid_private_key"] == "priv-key" and seen["vapid_claims"] == {"sub": "mailto:me@example.test"}
    assert seen["timeout"] <= 15


def test_real_sender_maps_library_exception_to_status(monkeypatch):
    import sys
    import types

    class WPE(Exception):
        def __init__(self, status):
            self.response = types.SimpleNamespace(status_code=status) if status else None

    fake_mod = types.ModuleType("pywebpush")

    def raiser(**kw):
        raise WPE(410)

    fake_mod.webpush, fake_mod.WebPushException = raiser, WPE
    monkeypatch.setitem(sys.modules, "pywebpush", fake_mod)
    assert push._http_send({"endpoint": GOOD_ENDPOINT, "keys": {}}, "{}", VAPID) == 410


def test_pywebpush_is_pinned_in_requirements():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[1] / "requirements.txt").read_text(encoding="utf-8")
    assert any(line.startswith("pywebpush==") for line in text.splitlines())
    assert "import pywebpush" not in Path(push.__file__).read_text(encoding="utf-8").split("def _http_send")[0]


def test_router_is_registered_and_bootstrap_creates_the_table():
    from pathlib import Path
    main = (Path(__file__).resolve().parents[1] / "app" / "main.py").read_text(encoding="utf-8")
    assert "include_router(push_router)" in main and "PushBase.metadata.create_all" in main


# ── scheduled runs (MOBILE-SCHEDULED-RESULTS T2) ─────────────────────────────

RUN_ID = "0f8fad5b-d9cb-469f-a165-70867728950e"


async def test_scheduled_run_send_delivers_payload_with_scheduled_click_target(env):
    await _sub(env)
    await push.send_scheduled_run("Scheduled scan done", "Scheduled scan done: 2 candidate(s), Morning", RUN_ID)
    assert len(env.sent) == 1
    info, payload, vapid = env.sent[0]
    assert info["endpoint"] == GOOD_ENDPOINT and vapid == VAPID
    assert json.loads(payload) == {"title": "Scheduled scan done",
                                   "body": "Scheduled scan done: 2 candidate(s), Morning",
                                   "url": "#/scan/scheduled/" + RUN_ID}


async def test_scheduled_run_send_with_push_disabled_does_nothing(env, monkeypatch):
    await _sub(env)
    monkeypatch.setattr(push, "vapid_config", lambda: None)
    await push.send_scheduled_run("s", "p", RUN_ID)
    assert env.sent == []


async def test_scheduled_run_send_drops_a_dead_subscription(env):
    await _sub(env)
    env.state["status"] = 410
    await push.send_scheduled_run("s", "p", RUN_ID)
    assert await env.rows() == []


@pytest.mark.parametrize("bad", [
    "AB" * 16, "ab" * 15, "ab" * 17, "ab" * 16 + "\n", "ab" * 15 + "zz", "ab" * 16 + "/x",
    RUN_ID, "", None, 123, b"ab" * 16, "../" + "ab" * 15,
])
async def test_send_to_all_refuses_a_malformed_job_id(env, bad):
    await _sub(env)
    await push.send_to_all("s", "p", bad)
    assert env.sent == []


@pytest.mark.parametrize("bad", [
    RUN_ID.upper(), RUN_ID.replace("-", ""), RUN_ID + "\n", RUN_ID + "/x", RUN_ID[:-1], RUN_ID + "0",
    "0f8fad5b_d9cb_469f_a165_70867728950e", "zf8fad5b-d9cb-469f-a165-70867728950e", "ab" * 16,
    "", None, 7, RUN_ID.encode(), "#/x",
])
async def test_send_scheduled_run_refuses_a_malformed_run_id(env, bad):
    await _sub(env)
    await push.send_scheduled_run("s", "p", bad)
    assert env.sent == []
