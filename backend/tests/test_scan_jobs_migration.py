"""MOBILE-P2-SCAN-JOBS T1: the scan_jobs migration is additive and reversible on SQLite
(temp file) and on PostgreSQL (only against the explicitly supplied
SCAN_JOBS_TEST_POSTGRES_URL, a throwaway database; skipped otherwise)."""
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
from app.models.scan_job import ScanJob

_BACKEND = Path(__file__).resolve().parents[1]
_PREV_HEAD = "e8b3d1f6a490"
_REVISION = "a4c7e1b95d20"
_PREV_TABLE = "CREATE TABLE mobile_sessions (token_hash VARCHAR(64) PRIMARY KEY)"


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


def test_revision_follows_mobile_auth_and_is_reachable_from_the_single_head():
    # T5 chained push_subscriptions on top, so this revision is no longer the head itself
    script = ScriptDirectory.from_config(_alembic_config())
    assert len(script.get_heads()) == 1
    assert _REVISION in {r.revision for r in script.walk_revisions()}
    assert script.get_revision(_REVISION).down_revision == _PREV_HEAD


def test_alembic_env_registers_the_scan_job_metadata():
    assert "ScanJobBase" in (_BACKEND / "migrations" / "env.py").read_text(encoding="utf-8")


def test_sqlite_upgrade_is_additive_and_downgrade_removes_only_scan_jobs(tmp_path):
    db_path = tmp_path / "existing.db"
    with sqlite3.connect(db_path) as db:
        db.execute(_PREV_TABLE)
        db.execute("INSERT INTO mobile_sessions VALUES ('keep')")
    cfg = _alembic_config()
    with _DatabaseUrl(f"sqlite+aiosqlite:///{db_path.as_posix()}"):
        command.stamp(cfg, _PREV_HEAD)
        get_settings.cache_clear()
        command.upgrade(cfg, _REVISION)
        with sqlite3.connect(db_path) as db:
            assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == _REVISION
            cols = {r[1] for r in db.execute("PRAGMA table_info(scan_jobs)")}
            assert cols == {c.name for c in ScanJob.__table__.columns}
            idx = {r[1]: r[2] for r in db.execute("PRAGMA index_list(scan_jobs)")}
            assert idx["uq_scan_jobs_live_entry"] == 1
            sql = db.execute("SELECT sql FROM sqlite_master WHERE name='uq_scan_jobs_live_entry'").fetchone()[0]
            assert "WHERE" in sql.upper() and "'queued'" in sql and "'running'" in sql
            db.execute("INSERT INTO scan_jobs (id, entry_id, profile_id, profile_name, mode, status, created_at,"
                       " candidate_count) VALUES ('a','e','p','n','options','queued','2026-12-06 00:00:00', 0)")
            with pytest.raises(sqlite3.IntegrityError):
                db.execute("INSERT INTO scan_jobs (id, entry_id, profile_id, profile_name, mode, status, created_at,"
                           " candidate_count) VALUES ('b','e','p','n','options','running','2026-12-06 00:00:00', 0)")
            with pytest.raises(sqlite3.IntegrityError):
                db.execute("UPDATE scan_jobs SET error = 'free text'")
            assert db.execute("SELECT COUNT(*) FROM mobile_sessions").fetchone()[0] == 1
        get_settings.cache_clear()
        command.downgrade(cfg, _PREV_HEAD)
        with sqlite3.connect(db_path) as db:
            assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == _PREV_HEAD
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master")}
            assert "scan_jobs" not in names and "uq_scan_jobs_live_entry" not in names
            assert db.execute("SELECT token_hash FROM mobile_sessions").fetchone() == ("keep",)


def test_postgres_upgrade_and_downgrade():
    """Runs only against SCAN_JOBS_TEST_POSTGRES_URL (postgresql+asyncpg://..., a
    throwaway database); refuses to run if any table it would create exists."""
    url = os.getenv("SCAN_JOBS_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("SCAN_JOBS_TEST_POSTGRES_URL not supplied")

    async def run(sql_list, fetch=None, expect_error=False):
        engine = create_async_engine(url)
        try:
            if expect_error:
                try:
                    async with engine.begin() as conn:
                        for sql in sql_list:
                            await conn.execute(text(sql))
                except Exception as exc:  # noqa: BLE001
                    return type(exc).__name__ + ":" + type(exc.orig).__name__ if hasattr(exc, "orig") else type(exc).__name__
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
                 "AND table_name IN ('mobile_sessions', 'alembic_version', 'scan_jobs')")
    existing = asyncio.run(run([], fetch=names_sql))
    if existing:
        pytest.fail(f"SCAN_JOBS_TEST_POSTGRES_URL is not a throwaway database: {existing}")
    cfg = _alembic_config()
    insert = ("INSERT INTO scan_jobs (id, entry_id, profile_id, profile_name, mode, status, created_at,"
              " candidate_count) VALUES ('{i}','e','p','n','options','{s}', now(), 0)")
    try:
        asyncio.run(run([_PREV_TABLE]))
        with _DatabaseUrl(url):
            command.stamp(cfg, _PREV_HEAD)
            get_settings.cache_clear()
            command.upgrade(cfg, _REVISION)
            cols = {c: (d, n) for c, d, n in asyncio.run(run([], fetch=(
                "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = 'scan_jobs'")))}
            assert set(cols) == {c.name for c in ScanJob.__table__.columns}
            assert cols["created_at"] == ("timestamp with time zone", "NO")
            assert cols["result_json"][1] == "YES"
            indexdef = asyncio.run(run([], fetch=(
                "SELECT indexdef FROM pg_indexes WHERE indexname = 'uq_scan_jobs_live_entry'")))[0][0]
            assert "UNIQUE" in indexdef.upper() and "WHERE" in indexdef.upper()
            asyncio.run(run([insert.format(i="a", s="queued")]))
            assert asyncio.run(run([insert.format(i="b", s="running")], expect_error=True))
            asyncio.run(run([insert.format(i="c", s="succeeded")]))      # finished rows are not unique
            assert asyncio.run(run(["UPDATE scan_jobs SET error = 'free text'"], expect_error=True))
            get_settings.cache_clear()
            command.downgrade(cfg, _PREV_HEAD)
            left = {r[0] for r in asyncio.run(run([], fetch=names_sql))}
            assert left == {"mobile_sessions", "alembic_version"}
    finally:
        asyncio.run(run(["DROP TABLE IF EXISTS scan_jobs", "DROP TABLE IF EXISTS mobile_sessions",
                         "DROP TABLE IF EXISTS alembic_version"]))
