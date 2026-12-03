"""MOBILE-P1A T1: /api/mobile-auth HTTP contract (design section 3).

Real ceremonies against a real SQLite file through the real router; the only
fake is the software authenticator signing the server's challenge.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import get_settings
from app.database import get_db
from app.models.mobile_auth import MobileAuthBase, MobileEnrolCode, MobilePasskey, MobileSession
from app.services import mobile_auth as svc
from tests.soft_authenticator import SoftAuthenticator

RP_ID = "example.test"
ORIGIN = "https://app.example.test"
SECRET = "s" * 40
PREFIX = "/api/mobile-auth"


@pytest.fixture(autouse=True)
def _mobile_env(monkeypatch):
    monkeypatch.setenv("MOBILE_EDGE_SECRET", SECRET)
    monkeypatch.setenv("WEBAUTHN_RP_ID", RP_ID)
    monkeypatch.setenv("WEBAUTHN_ORIGIN", ORIGIN)
    monkeypatch.delenv("MOBILE_SESSION_DAYS", raising=False)
    get_settings.cache_clear()
    svc.reset_runtime_state()
    yield
    get_settings.cache_clear()
    svc.reset_runtime_state()


@pytest_asyncio.fixture
async def env(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'm.db').as_posix()}")
    async with engine.begin() as conn:
        await conn.run_sync(MobileAuthBase.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def _get_db():
        async with factory() as session:
            yield session

    from app.routers.mobile_auth import router
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = _get_db
    yield app, factory
    await engine.dispose()


def _client(app, host="203.0.113.5"):
    return AsyncClient(transport=ASGITransport(app=app, client=(host, 4321)), base_url=ORIGIN)


async def _new_code(factory):
    async with factory() as db:
        return await svc.create_enrol_code(db)


async def _register(client, factory, auth=None, label="phone", code=None):
    auth = auth or SoftAuthenticator(RP_ID, ORIGIN)
    code = code or await _new_code(factory)
    r = await client.post(f"{PREFIX}/register/begin", json={"code": code}, headers={"Origin": ORIGIN})
    assert r.status_code == 200, r.text
    r = await client.post(f"{PREFIX}/register/finish",
                          json={"code": code, "label": label, "credential": auth.create(r.text)},
                          headers={"Origin": ORIGIN})
    return auth, r


async def _login(client, auth, **kw):
    r = await client.post(f"{PREFIX}/login/begin", json={}, headers={"Origin": ORIGIN})
    assert r.status_code == 200, r.text
    return await client.post(f"{PREFIX}/login/finish", json={"credential": auth.get(r.text, **kw)},
                             headers={"Origin": ORIGIN})


async def _count(factory, model):
    async with factory() as db:
        return (await db.execute(select(func.count()).select_from(model))).scalar_one()


@pytest.mark.asyncio
async def test_full_flow_enrol_register_login_session_passkeys_logout(env):
    app, factory = env
    async with _client(app) as c:
        assert (await c.get(f"{PREFIX}/session")).status_code == 401
        auth, r = await _register(c, factory, label="Pixel")
        assert r.status_code == 200 and r.json() == {"ok": True}
        r = await _login(c, auth)
        assert r.status_code == 200 and r.json() == {"ok": True}
        r = await c.get(f"{PREFIX}/session")
        assert r.status_code == 200 and r.json() == {"ok": True, "credentialCount": 1}
        r = await c.get(f"{PREFIX}/passkeys")
        rows = r.json()
        assert r.status_code == 200 and len(rows) == 1
        assert set(rows[0]) == {"id", "label", "createdAt", "lastUsedAt"}
        assert rows[0]["label"] == "Pixel" and rows[0]["lastUsedAt"] is not None
        r = await c.post(f"{PREFIX}/logout", headers={"Origin": ORIGIN})
        assert r.status_code == 200 and r.json() == {"ok": True}
        assert (await c.get(f"{PREFIX}/session")).status_code == 401
        assert (await c.get(f"{PREFIX}/passkeys")).status_code == 401
    assert await _count(factory, MobileSession) == 0


@pytest.mark.asyncio
async def test_session_cookie_is_httponly_secure_samesite_lax_host_only_with_configured_lifetime(env, monkeypatch):
    monkeypatch.setenv("MOBILE_SESSION_DAYS", "3")
    get_settings.cache_clear()
    app, factory = env
    async with _client(app) as c:
        auth, _ = await _register(c, factory)
        r = await _login(c, auth)
    header = r.headers["set-cookie"]
    low = header.lower()
    assert header.startswith("bamendjou_session=")
    assert "httponly" in low and "secure" in low and "samesite=lax" in low
    assert "domain=" not in low
    assert "path=/" in low
    assert f"max-age={3 * 86400}" in low
    token = header.split("=", 1)[1].split(";", 1)[0]
    async with factory() as db:
        stored = (await db.execute(select(MobileSession.token_hash))).scalar_one()
    assert token not in stored and len(stored) == 64


@pytest.mark.asyncio
async def test_default_session_lifetime_is_fourteen_days(env):
    app, factory = env
    async with _client(app) as c:
        auth, _ = await _register(c, factory)
        r = await _login(c, auth)
    assert f"max-age={14 * 86400}" in r.headers["set-cookie"].lower()


@pytest.mark.asyncio
@pytest.mark.parametrize("path, body", [
    ("register/begin", {"code": "123456"}),
    ("register/finish", {"code": "123456", "label": "x", "credential": {}}),
    ("login/begin", {}),
    ("login/finish", {"credential": {}}),
    ("logout", None),
])
@pytest.mark.parametrize("origin", [None, "https://evil.example", "http://app.example.test", ORIGIN + "/", ""])
async def test_every_post_refuses_a_missing_or_wrong_origin(env, path, body, origin):
    app, factory = env
    code = await _new_code(factory)
    headers = {} if origin is None else {"Origin": origin}
    async with _client(app) as c:
        r = await c.post(f"{PREFIX}/{path}", json=body, headers=headers)
    assert r.status_code == 403
    assert "detail" in r.json()
    assert await _count(factory, MobilePasskey) == 0 and await _count(factory, MobileSession) == 0
    async with factory() as db:
        assert (await db.execute(select(MobileEnrolCode.used_at))).scalar_one() is None
    assert code


@pytest.mark.asyncio
async def test_origin_check_fails_closed_when_the_origin_setting_is_empty(env, monkeypatch):
    monkeypatch.setenv("WEBAUTHN_ORIGIN", "")
    get_settings.cache_clear()
    app, _ = env
    async with _client(app) as c:
        for origin in ("", ORIGIN):
            r = await c.post(f"{PREFIX}/login/begin", json={}, headers={"Origin": origin})
            assert r.status_code == 403


@pytest.mark.asyncio
async def test_register_begin_with_a_wrong_code_is_400_and_never_creates_anything(env):
    app, factory = env
    await _new_code(factory)
    async with _client(app) as c:
        r = await c.post(f"{PREFIX}/register/begin", json={"code": "abcdef"}, headers={"Origin": ORIGIN})
    assert r.status_code == 400 and "detail" in r.json()


@pytest.mark.asyncio
async def test_wrong_codes_are_rate_limited_five_per_minute_per_source(env):
    app, factory = env
    good = await _new_code(factory)
    async with _client(app, "198.51.100.7") as c:
        statuses = []
        for i in range(5):
            r = await c.post(f"{PREFIX}/register/begin", json={"code": f"99999{i}"}, headers={"Origin": ORIGIN})
            statuses.append(r.status_code)
        assert statuses == [400] * 5
        r = await c.post(f"{PREFIX}/register/begin", json={"code": "999990"}, headers={"Origin": ORIGIN})
        assert r.status_code == 429 and "detail" in r.json()
        # even the right code is refused while blocked
        r = await c.post(f"{PREFIX}/register/begin", json={"code": good}, headers={"Origin": ORIGIN})
        assert r.status_code == 429
    async with _client(app, "198.51.100.8") as other:
        r = await other.post(f"{PREFIX}/register/begin", json={"code": good}, headers={"Origin": ORIGIN})
        assert r.status_code == 200


@pytest.mark.asyncio
async def test_failed_logins_are_rate_limited_and_successes_are_not_counted(env):
    app, factory = env
    async with _client(app) as c:
        auth, _ = await _register(c, factory)
        for _ in range(8):                                  # successes never count
            assert (await _login(c, auth)).status_code == 200
        stranger = SoftAuthenticator(RP_ID, ORIGIN)
        codes = [(await _login(c, stranger)).status_code for _ in range(6)]
        assert codes == [400] * 5 + [429]
        assert (await _login(c, auth)).status_code == 429


@pytest.mark.asyncio
async def test_register_finish_rejects_a_garbage_credential_with_400_not_500(env):
    app, factory = env
    code = await _new_code(factory)
    async with _client(app) as c:
        r = await c.post(f"{PREFIX}/register/begin", json={"code": code}, headers={"Origin": ORIGIN})
        assert r.status_code == 200
        for credential in ({}, {"id": "x"}, {"id": "x", "rawId": "x", "type": "public-key", "response": {}}):
            r = await c.post(f"{PREFIX}/register/finish",
                             json={"code": code, "label": "x", "credential": credential},
                             headers={"Origin": ORIGIN})
            assert r.status_code == 400, r.text
            assert "detail" in r.json()


@pytest.mark.asyncio
async def test_login_finish_rejects_a_garbage_credential_with_400_not_500(env):
    app, factory = env
    async with _client(app) as c:
        await c.post(f"{PREFIX}/login/begin", json={}, headers={"Origin": ORIGIN})
        r = await c.post(f"{PREFIX}/login/finish", json={"credential": {"x": 1}}, headers={"Origin": ORIGIN})
    assert r.status_code == 400 and "detail" in r.json()


@pytest.mark.asyncio
async def test_register_finish_requires_the_code_used_at_begin(env):
    app, factory = env
    code_a, code_b = await _new_code(factory), await _new_code(factory)
    auth = SoftAuthenticator(RP_ID, ORIGIN)
    async with _client(app) as c:
        r = await c.post(f"{PREFIX}/register/begin", json={"code": code_a}, headers={"Origin": ORIGIN})
        r = await c.post(f"{PREFIX}/register/finish",
                         json={"code": code_b, "label": "x", "credential": auth.create(r.text)},
                         headers={"Origin": ORIGIN})
    assert r.status_code == 400
    assert await _count(factory, MobilePasskey) == 0


@pytest.mark.asyncio
async def test_label_is_required_and_bounded(env):
    app, factory = env
    code = await _new_code(factory)
    auth = SoftAuthenticator(RP_ID, ORIGIN)
    async with _client(app) as c:
        r = await c.post(f"{PREFIX}/register/begin", json={"code": code}, headers={"Origin": ORIGIN})
        cred = auth.create(r.text)
        for label in ("", "   ", "x" * 101):
            r = await c.post(f"{PREFIX}/register/finish",
                             json={"code": code, "label": label, "credential": cred},
                             headers={"Origin": ORIGIN})
            assert r.status_code in (400, 422)
    assert await _count(factory, MobilePasskey) == 0


@pytest.mark.asyncio
async def test_expired_and_unknown_session_cookies_are_401(env):
    app, factory = env
    async with _client(app) as c:
        auth, _ = await _register(c, factory)
        await _login(c, auth)
        async with factory() as db:
            row = (await db.execute(select(MobileSession))).scalar_one()
            row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            await db.commit()
        assert (await c.get(f"{PREFIX}/session")).status_code == 401
    async with _client(app) as c2:
        c2.cookies.set("bamendjou_session", "forged", domain="app.example.test")
        assert (await c2.get(f"{PREFIX}/session")).status_code == 401


@pytest.mark.asyncio
async def test_ceremony_endpoints_are_open_without_a_session_but_passkeys_is_not(env):
    app, factory = env
    async with _client(app) as c:
        r = await c.post(f"{PREFIX}/login/begin", json={}, headers={"Origin": ORIGIN})
        assert r.status_code == 200
        assert (await c.get(f"{PREFIX}/passkeys")).status_code == 401


@pytest.mark.asyncio
async def test_same_credential_registered_twice_is_400(env):
    app, factory = env
    async with _client(app) as c:
        auth, r1 = await _register(c, factory)
        _, r2 = await _register(c, factory, auth)
    assert r1.status_code == 200 and r2.status_code == 400
    assert await _count(factory, MobilePasskey) == 1
