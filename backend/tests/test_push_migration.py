"""MOBILE-P2-SCAN-JOBS T5: the push_subscriptions migration is additive and reversible on SQLite
(temp file) and on PostgreSQL (only against the explicitly supplied PUSH_TEST_POSTGRES_URL, a
throwaway database; skipped otherwise)."""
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
from app.models.push_subscription import PushSubscription

_BACKEND = Path(__file__).resolve().parents[1]
_PREV_HEAD = "a4c7e1b95d20"
_REVISION = "c5e9a2d7b814"
_PREV_TABLE = "CREATE TABLE scan_jobs (id VARCHAR(32) PRIMARY KEY)"


def _alembic_config() -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(_BACKEND / "migrations"))
    return cfg


class _DatabaseUrl:
    def __init__(self, url):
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


def test_revision_is_on_the_single_head_and_follows_scan_jobs():
    script = ScriptDirectory.from_config(_alembic_config())
    heads = script.get_heads()
    assert len(heads) == 1
    assert _REVISION in {rev.revision for rev in script.iterate_revisions(heads[0], "base")}
    assert script.get_revision(_REVISION).down_revision == _PREV_HEAD


def test_alembic_env_registers_the_push_metadata():
    assert "PushBase" in (_BACKEND / "migrations" / "env.py").read_text(encoding="utf-8")


def test_sqlite_upgrade_is_additive_and_downgrade_removes_only_push_subscriptions(tmp_path):
    db_path = tmp_path / "existing.db"
    with sqlite3.connect(db_path) as db:
        db.execute(_PREV_TABLE)
        db.execute("INSERT INTO scan_jobs VALUES ('keep')")
    cfg = _alembic_config()
    with _DatabaseUrl(f"sqlite+aiosqlite:///{db_path.as_posix()}"):
        command.stamp(cfg, _PREV_HEAD)
        get_settings.cache_clear()
        command.upgrade(cfg, _REVISION)
        with sqlite3.connect(db_path) as db:
            assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == _REVISION
            cols = {r[1] for r in db.execute("PRAGMA table_info(push_subscriptions)")}
            assert cols == {c.name for c in PushSubscription.__table__.columns}
            idx = {r[1]: r[2] for r in db.execute("PRAGMA index_list(push_subscriptions)")}
            assert any(unique == 1 for unique in idx.values())
            ins = "INSERT INTO push_subscriptions (id, endpoint, p256dh, auth, created_at) VALUES ('{i}','{e}','p','a','2026-12-06 00:00:00')"
            db.execute(ins.format(i="a", e="https://fcm.googleapis.com/x"))
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(ins.format(i="b", e="https://fcm.googleapis.com/x"))
            assert db.execute("SELECT COUNT(*) FROM scan_jobs").fetchone()[0] == 1
        get_settings.cache_clear()
        command.downgrade(cfg, _PREV_HEAD)
        with sqlite3.connect(db_path) as db:
            assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == _PREV_HEAD
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master")}
            assert "push_subscriptions" not in names
            assert db.execute("SELECT id FROM scan_jobs").fetchone() == ("keep",)


def test_postgres_upgrade_and_downgrade():
    """Runs only against PUSH_TEST_POSTGRES_URL (postgresql+asyncpg://..., a throwaway database);
    refuses to run if any table it would create exists."""
    url = os.getenv("PUSH_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("PUSH_TEST_POSTGRES_URL not supplied")

    async def run(sql_list, fetch=None, expect_error=False):
        engine = create_async_engine(url)
        try:
            if expect_error:
                try:
                    async with engine.begin() as conn:
                        for sql in sql_list:
                            await conn.execute(text(sql))
                except Exception as exc:  # noqa: BLE001
                    return type(exc).__name__
                return None
            async with engine.begin() as conn:
                for sql in sql_list:
                    await conn.execute(text(sql))
                if fetch:
                    return [tuple(r) for r in (await conn.execute(text(fetch))).all()]
        finally:
            await engine.dispose()
        return None

    names_sql = ("SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema() "
                 "AND table_name IN ('scan_jobs', 'alembic_version', 'push_subscriptions')")
    existing = asyncio.run(run([], fetch=names_sql))
    if existing:
        pytest.fail(f"PUSH_TEST_POSTGRES_URL is not a throwaway database: {existing}")
    cfg = _alembic_config()
    insert = ("INSERT INTO push_subscriptions (id, endpoint, p256dh, auth, created_at) "
              "VALUES ('{i}','{e}','p','a', now())")
    try:
        asyncio.run(run([_PREV_TABLE]))
        with _DatabaseUrl(url):
            command.stamp(cfg, _PREV_HEAD)
            get_settings.cache_clear()
            command.upgrade(cfg, _REVISION)
            cols = {c: (d, n) for c, d, n in asyncio.run(run([], fetch=(
                "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = 'push_subscriptions'")))}
            assert set(cols) == {c.name for c in PushSubscription.__table__.columns}
            assert cols["created_at"] == ("timestamp with time zone", "NO")
            asyncio.run(run([insert.format(i="a", e="https://fcm.googleapis.com/x")]))
            assert asyncio.run(run([insert.format(i="b", e="https://fcm.googleapis.com/x")], expect_error=True))
            get_settings.cache_clear()
            command.downgrade(cfg, _PREV_HEAD)
            left = {r[0] for r in asyncio.run(run([], fetch=names_sql))}
            assert left == {"scan_jobs", "alembic_version"}
    finally:
        asyncio.run(run(["DROP TABLE IF EXISTS push_subscriptions", "DROP TABLE IF EXISTS scan_jobs",
                         "DROP TABLE IF EXISTS alembic_version"]))
