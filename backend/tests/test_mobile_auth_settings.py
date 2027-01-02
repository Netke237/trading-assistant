"""MOBILE-P1A T1: the feature is mounted only when fully configured, and with
nothing configured the app is exactly what it is today."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import Settings, get_settings, mobile_auth_enabled

SECRET = "x" * 32
MOBILE_VARS = ("MOBILE_EDGE_SECRET", "WEBAUTHN_RP_ID", "WEBAUTHN_ORIGIN", "MOBILE_SESSION_DAYS")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for name in MOBILE_VARS:
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _settings(**kw):
    base = dict(MOBILE_EDGE_SECRET="", WEBAUTHN_RP_ID="", WEBAUTHN_ORIGIN="", _env_file=None)
    base.update(kw)
    return Settings(**base)


def test_defaults_are_off_and_session_lifetime_is_fourteen_days():
    s = _settings()
    assert s.MOBILE_EDGE_SECRET == "" and s.WEBAUTHN_RP_ID == "" and s.WEBAUTHN_ORIGIN == ""
    assert s.MOBILE_SESSION_DAYS == 14
    assert mobile_auth_enabled(s) is False


@pytest.mark.parametrize("kw, expected", [
    ({}, False),
    ({"MOBILE_EDGE_SECRET": SECRET}, False),
    ({"WEBAUTHN_RP_ID": "example.test"}, False),
    ({"WEBAUTHN_ORIGIN": "https://app.example.test"}, False),
    ({"MOBILE_EDGE_SECRET": SECRET, "WEBAUTHN_RP_ID": "example.test"}, False),
    ({"MOBILE_EDGE_SECRET": SECRET, "WEBAUTHN_ORIGIN": "https://app.example.test"}, False),
    ({"WEBAUTHN_RP_ID": "example.test", "WEBAUTHN_ORIGIN": "https://app.example.test"}, False),
    ({"MOBILE_EDGE_SECRET": "y" * 31, "WEBAUTHN_RP_ID": "example.test",
      "WEBAUTHN_ORIGIN": "https://app.example.test"}, False),
    ({"MOBILE_EDGE_SECRET": SECRET, "WEBAUTHN_RP_ID": "  ", "WEBAUTHN_ORIGIN": "https://app.example.test"}, False),
    ({"MOBILE_EDGE_SECRET": SECRET, "WEBAUTHN_RP_ID": "example.test",
      "WEBAUTHN_ORIGIN": "https://app.example.test"}, True),
    ({"MOBILE_EDGE_SECRET": "y" * 32, "WEBAUTHN_RP_ID": "example.test",
      "WEBAUTHN_ORIGIN": "https://app.example.test"}, True),
])
def test_enabled_only_with_secret_of_32_plus_chars_and_rp_id_and_origin(kw, expected):
    assert mobile_auth_enabled(_settings(**kw)) is expected


def _fully_configured(monkeypatch):
    monkeypatch.setenv("MOBILE_EDGE_SECRET", SECRET)
    monkeypatch.setenv("WEBAUTHN_RP_ID", "example.test")
    monkeypatch.setenv("WEBAUTHN_ORIGIN", "https://app.example.test")
    get_settings.cache_clear()


def _inventory(app):
    from tests.test_request_finite_inventory import _iter_api_routes
    return sorted((getattr(r, "path", "?"), tuple(sorted(getattr(r, "methods", None) or ()))) for r in _iter_api_routes(app.routes))


def _mobile_paths(app):
    return [p for p, _ in _inventory(app) if p.startswith("/api/mobile-auth")]


def test_nothing_set_mounts_nothing_and_changes_nothing():
    from app.main import create_app
    app = create_app()
    assert _mobile_paths(app) == []
    assert "mobile" not in json.dumps(app.openapi()).lower()
    # T2 adds the (inert, inactive-mode) MobileAuthGuard between the two.
    assert [m.cls.__name__ for m in app.user_middleware] == ["CORSMiddleware", "MobileAuthGuard", "NonFiniteJsonGuard"]
    assert len(_inventory(app)) >= 100


@pytest.mark.parametrize("env", [
    {"MOBILE_EDGE_SECRET": SECRET},
    {"MOBILE_EDGE_SECRET": SECRET, "WEBAUTHN_RP_ID": "example.test"},
])
def test_partial_configuration_does_not_mount_the_router(monkeypatch, env):
    from app.main import create_app
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    assert _mobile_paths(create_app()) == []


@pytest.mark.parametrize("env", [
    {"WEBAUTHN_RP_ID": "example.test", "WEBAUTHN_ORIGIN": "https://app.example.test"},
    {"MOBILE_EDGE_SECRET": "short", "WEBAUTHN_RP_ID": "example.test", "WEBAUTHN_ORIGIN": "https://app.example.test"},
])
def test_configuration_without_a_valid_secret_refuses_startup_since_t2(monkeypatch, env):
    from app.config import MobileConfigError
    from app.main import create_app
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    with pytest.raises(MobileConfigError):
        create_app()


def test_full_configuration_mounts_exactly_the_contract_and_nothing_else_changes(monkeypatch):
    from app.main import create_app
    baseline = create_app()
    _fully_configured(monkeypatch)
    app = create_app()
    expected = {
        ("/api/mobile-auth/register/begin", ("POST",)),
        ("/api/mobile-auth/register/finish", ("POST",)),
        ("/api/mobile-auth/login/begin", ("POST",)),
        ("/api/mobile-auth/login/finish", ("POST",)),
        ("/api/mobile-auth/session", ("GET",)),
        ("/api/mobile-auth/logout", ("POST",)),
        ("/api/mobile-auth/passkeys", ("GET",)),
        # MOBILE-P3-PAPER-TRADE: mounted with mobile login.
        ("/api/phone-orders/exit-methods", ("POST",)),
        ("/api/phone-orders/preview", ("POST",)),
        ("/api/phone-orders/confirm", ("POST",)),
        ("/api/phone-orders", ("GET",)),
        ("/api/phone-orders/{rec_id}", ("GET",)),
        ("/api/phone-orders/{rec_id}/cancel", ("POST",)),
        ("/api/phone-orders/{rec_id}/reconcile", ("POST",)),
        # MOBILE-P4 (#1182): the live switch and today's caps, read only.
        ("/api/phone-orders/live", ("GET",)),
        # MOBILE-ORDER-BLOCK-REASONS: the read-only order check.
        ("/api/phone-orders/checks/{origin}/{id}/{symbol}", ("GET",)),
    }
    added = set(_inventory(app)) - set(_inventory(baseline))
    assert added == expected
    assert set(_inventory(baseline)) - set(_inventory(app)) == set()
    assert [m.cls.__name__ for m in app.user_middleware] == [m.cls.__name__ for m in baseline.user_middleware]


@pytest.mark.asyncio
async def test_sqlite_bootstrap_creates_the_three_tables_only_when_enabled(tmp_path, monkeypatch):
    from app.main import _bootstrap_mobile_auth_tables
    url = f"sqlite+aiosqlite:///{(tmp_path / 'b.db').as_posix()}"
    engine = create_async_engine(url)

    async def tables():
        async with engine.connect() as conn:
            return set(await conn.run_sync(lambda c: inspect(c).get_table_names()))

    assert await _bootstrap_mobile_auth_tables(engine, get_settings()) is False
    assert await tables() == set()
    _fully_configured(monkeypatch)
    assert await _bootstrap_mobile_auth_tables(engine, get_settings()) is True
    assert await tables() == {"mobile_passkeys", "mobile_sessions", "mobile_enrol_codes"}
    assert await _bootstrap_mobile_auth_tables(engine, get_settings()) is True   # idempotent
    await engine.dispose()


@pytest.mark.asyncio
async def test_bootstrap_is_a_noop_off_sqlite_because_postgres_uses_alembic(monkeypatch):
    from app.main import _bootstrap_mobile_auth_tables
    _fully_configured(monkeypatch)

    class _Boom:
        dialect = SimpleNamespace(name="postgresql")

        def begin(self):
            raise AssertionError("must not touch a non-sqlite database")

    assert await _bootstrap_mobile_auth_tables(_Boom(), get_settings()) is False


def test_ws_alerts_docstring_names_the_mobile_auth_phase():
    from app.routers.ws_alerts import ws_alerts
    doc = ws_alerts.__doc__ or ""
    assert "mobile" in doc.lower() and "MobileAuthGuard" in doc
