"""MOBILE-P1A T1: the mobile-auth migration is additive and reversible, on SQLite
(temp file, test_broker_attempts_migration.py pattern) and on PostgreSQL (only
against the explicitly supplied MOBILE_AUTH_TEST_POSTGRES_URL, a throwaway
database; skipped otherwise, test_exit_record.py pattern)."""
from __future__ import annotations

import asyncio
import os
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import get_settings
from app.models.mobile_auth import MobileAuthBase, MobileEnrolCode, MobilePasskey, MobileSession

_BACKEND = Path(__file__).resolve().parents[1]
_PREV_HEAD = "b8d4f1a6c235"
_REVISION = "e8b3d1f6a490"
_TABLES = {"mobile_passkeys", "mobile_sessions", "mobile_enrol_codes"}
_PREV_TABLE = ("CREATE TABLE search_profiles (id VARCHAR PRIMARY KEY, name VARCHAR NOT NULL, snapshot JSON NOT NULL,"
               " schema_version INTEGER NOT NULL, created_at TIMESTAMP NOT NULL, updated_at TIMESTAMP NOT NULL)")


def _alembic_config() -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(_BACKEND / "migrations"))
    return cfg


class _DatabaseUrl:
    def __init__(self, url: str):
        self.url = url

    def __enter__(self):
        self.previous = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = self.url
        get_settings.cache_clear()
        return self

    def __exit__(self, *exc):
        if self.previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = self.previous
        get_settings.cache_clear()


def test_revision_is_the_single_head_and_follows_search_profiles():
    script = ScriptDirectory.from_config(_alembic_config())
    heads = script.get_heads()
    assert len(heads) == 1
    assert _REVISION in {rev.revision for rev in script.iterate_revisions(heads[0], "base")}
    assert script.get_revision(_REVISION).down_revision == _PREV_HEAD


def test_models_declare_the_designed_columns():
    assert {c.name for c in MobilePasskey.__table__.columns} == {
        "id", "credential_id", "public_key", "sign_count", "label", "created_at", "last_used_at"}
    assert {c.name for c in MobileSession.__table__.columns} == {
        "token_hash", "credential_id", "created_at", "expires_at"}
    assert {c.name for c in MobileEnrolCode.__table__.columns} == {"code_hash", "expires_at", "used_at"}
    assert MobilePasskey.__table__.columns["credential_id"].unique is True
    assert MobileSession.__table__.primary_key.columns.keys() == ["token_hash"]
    assert MobileEnrolCode.__table__.primary_key.columns.keys() == ["code_hash"]
    assert str(MobilePasskey.__table__.columns["sign_count"].type) == "BIGINT"   # 32-bit counter must fit in Postgres


def test_alembic_env_registers_the_mobile_metadata():
    source = (_BACKEND / "migrations" / "env.py").read_text(encoding="utf-8")
    assert "MobileAuthBase" in source


def test_sqlite_upgrade_is_additive_and_downgrade_removes_only_the_new_tables(tmp_path):
    db_path = tmp_path / "existing.db"
    with sqlite3.connect(db_path) as db:
        db.execute(_PREV_TABLE)
        db.execute("INSERT INTO search_profiles VALUES ('p1', 'n', '{}', 1, '2026-12-01 00:00:00', '2026-12-01 00:00:00')")
    cfg = _alembic_config()
    with _DatabaseUrl(f"sqlite+aiosqlite:///{db_path.as_posix()}"):
        command.stamp(cfg, _PREV_HEAD)
        get_settings.cache_clear()
        command.upgrade(cfg, _REVISION)
        with sqlite3.connect(db_path) as db:
            assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == _REVISION
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            assert _TABLES <= names
            for table, model in (("mobile_passkeys", MobilePasskey), ("mobile_sessions", MobileSession),
                                 ("mobile_enrol_codes", MobileEnrolCode)):
                cols = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
                assert cols == {c.name for c in model.__table__.columns}
            unique = [r for r in db.execute("PRAGMA index_list(mobile_passkeys)") if r[2] == 1]
            assert unique, "credential_id must be unique"
            assert db.execute("SELECT COUNT(*) FROM search_profiles").fetchone()[0] == 1
            assert db.execute("SELECT COUNT(*) FROM mobile_passkeys").fetchone()[0] == 0
        get_settings.cache_clear()
        command.downgrade(cfg, _PREV_HEAD)
        with sqlite3.connect(db_path) as db:
            assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == _PREV_HEAD
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            assert not (_TABLES & names)
            assert db.execute("SELECT id FROM search_profiles").fetchone() == ("p1",)


def test_postgres_upgrade_and_downgrade():
    """Runs only against MOBILE_AUTH_TEST_POSTGRES_URL (postgresql+asyncpg://...,
    a throwaway database). Creates search_profiles and alembic_version, drops
    everything it made afterwards, and refuses to run if any already exists."""
    url = os.getenv("MOBILE_AUTH_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("MOBILE_AUTH_TEST_POSTGRES_URL not supplied")

    async def run(sql_list, fetch=None):
        engine = create_async_engine(url)
        try:
            async with engine.begin() as conn:
                for sql in sql_list:
                    await conn.execute(text(sql))
                if fetch:
                    return [tuple(r) for r in (await conn.execute(text(fetch))).all()]
        finally:
            await engine.dispose()
        return None

    names_sql = ("SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema() "
                 "AND table_name IN ('search_profiles', 'alembic_version', 'mobile_passkeys', "
                 "'mobile_sessions', 'mobile_enrol_codes')")
    existing = asyncio.run(run([], fetch=names_sql))
    if existing:
        pytest.fail(f"MOBILE_AUTH_TEST_POSTGRES_URL is not a throwaway database: {existing}")

    cols_sql = ("SELECT table_name, column_name, data_type, is_nullable FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name LIKE 'mobile_%' ORDER BY 1, 2")
    cfg = _alembic_config()
    try:
        asyncio.run(run([_PREV_TABLE.replace("JSON", "JSONB").replace("TIMESTAMP", "TIMESTAMPTZ")]))
        with _DatabaseUrl(url):
            command.stamp(cfg, _PREV_HEAD)
            get_settings.cache_clear()
            command.upgrade(cfg, _REVISION)
            cols = {(t, c): (d, n) for t, c, d, n in asyncio.run(run([], fetch=cols_sql))}
            assert {t for t, _ in cols} == _TABLES
            assert cols[("mobile_passkeys", "sign_count")] == ("bigint", "NO")
            assert cols[("mobile_passkeys", "public_key")] == ("bytea", "NO")
            assert cols[("mobile_passkeys", "last_used_at")] == ("timestamp with time zone", "YES")
            assert cols[("mobile_enrol_codes", "used_at")] == ("timestamp with time zone", "YES")
            assert cols[("mobile_sessions", "expires_at")] == ("timestamp with time zone", "NO")
            unique = asyncio.run(run([], fetch=(
                "SELECT COUNT(*) FROM pg_indexes WHERE tablename = 'mobile_passkeys' AND indexdef ILIKE '%UNIQUE%'")))
            assert unique[0][0] >= 1
            get_settings.cache_clear()
            command.downgrade(cfg, _PREV_HEAD)
            left = {r[0] for r in asyncio.run(run([], fetch=names_sql))}
            assert left == {"search_profiles", "alembic_version"}
    finally:
        asyncio.run(run(["DROP TABLE IF EXISTS mobile_sessions", "DROP TABLE IF EXISTS mobile_passkeys",
                         "DROP TABLE IF EXISTS mobile_enrol_codes", "DROP TABLE IF EXISTS search_profiles",
                         "DROP TABLE IF EXISTS alembic_version"]))
