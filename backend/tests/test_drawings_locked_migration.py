"""CHART-DRAWINGS-LOCK (#1035): `drawings.locked`, by Alembic and on an existing
SQLite development database (private temp SQLite only)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import get_settings

_BACKEND = Path(__file__).resolve().parents[1]
_PREV_HEAD = "a1f6c3e9b257"
_REVISION = "f7a2c9d41b83"
_OLD_TABLE = (
    "CREATE TABLE drawings (id VARCHAR(64) PRIMARY KEY, symbol VARCHAR(10) NOT NULL,"
    " interval VARCHAR(10) NOT NULL, kind VARCHAR(20) NOT NULL, points_json TEXT NOT NULL,"
    " color VARCHAR(20) NOT NULL, width INTEGER NOT NULL, created_at TEXT NOT NULL, text VARCHAR)"
)
_INSERT = (
    "INSERT INTO drawings (id, symbol, interval, kind, points_json, color, width, created_at)"
    " VALUES (?, 'AAPL', '1D', 'hline', '[{\"time\": 0, \"price\": 150.0}]', '#fff', 1, 'now')"
)


def _cfg() -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(_BACKEND / "migrations"))
    return cfg


def _old_database(path: Path) -> None:
    with sqlite3.connect(path) as db:
        db.execute(_OLD_TABLE)
        db.execute(_INSERT, ("d1",))
        db.execute(_INSERT, ("d2",))


def _columns(path: Path) -> set[str]:
    with sqlite3.connect(path) as db:
        return {r[1] for r in db.execute("PRAGMA table_info(drawings)")}


def _locked(path: Path) -> list[tuple]:
    with sqlite3.connect(path) as db:
        return db.execute("SELECT id, locked FROM drawings ORDER BY id").fetchall()


def test_revision_is_on_the_single_head_and_follows_the_previous_head():
    script = ScriptDirectory.from_config(_cfg())
    heads = script.get_heads()
    assert len(heads) == 1, heads
    assert _REVISION in {rev.revision for rev in script.iterate_revisions(heads[0], "base")}
    assert script.get_revision(_REVISION).down_revision == _PREV_HEAD


def test_upgrade_leaves_existing_rows_unlocked_and_downgrade_drops_the_column(tmp_path, monkeypatch):
    db_path = tmp_path / "existing.db"
    _old_database(db_path)
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_path.as_posix()}")
    cfg = _cfg()
    try:
        get_settings.cache_clear()
        command.stamp(cfg, _PREV_HEAD)
        command.upgrade(cfg, _REVISION)
        assert _locked(db_path) == [("d1", 0), ("d2", 0)]
        with sqlite3.connect(db_path) as db:
            db.execute(_INSERT, ("d3",))  # server default for a writer that omits it
        assert _locked(db_path)[-1] == ("d3", 0)

        command.downgrade(cfg, _PREV_HEAD)
        assert "locked" not in _columns(db_path)
        with sqlite3.connect(db_path) as db:
            assert db.execute("SELECT COUNT(*) FROM drawings").fetchone()[0] == 3
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_startup_adds_the_column_to_an_existing_sqlite_database(tmp_path, monkeypatch):
    from app.main import _ensure_drawings_locked_column

    db_path = tmp_path / "dev.db"
    _old_database(db_path)
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path.as_posix()}")
    try:
        await _ensure_drawings_locked_column(engine)
        await _ensure_drawings_locked_column(engine)  # every start runs it
        assert _locked(db_path) == [("d1", 0), ("d2", 0)]
    finally:
        await engine.dispose()

    # A later `alembic upgrade` of the same database must not fail on the column.
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_path.as_posix()}")
    cfg = _cfg()
    try:
        get_settings.cache_clear()

        def _run():
            command.stamp(cfg, _PREV_HEAD)
            command.upgrade(cfg, _REVISION)

        import asyncio
        await asyncio.to_thread(_run)
        assert _locked(db_path) == [("d1", 0), ("d2", 0)]
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_startup_creates_nothing_when_there_is_no_drawings_table(tmp_path):
    from app.main import _ensure_drawings_locked_column

    db_path = tmp_path / "empty.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path.as_posix()}")
    try:
        await _ensure_drawings_locked_column(engine)
    finally:
        await engine.dispose()
    assert _columns(db_path) == set()
