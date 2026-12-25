"""T13 (#914): the verdict_history migration is additive and reversible (private temp SQLite only)."""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.config import get_settings
from app.models.verdict_history import VerdictHistory

_BACKEND = Path(__file__).resolve().parents[1]
_PREV_HEAD = "f1b8d3a6c472"
_REVISION = "d8a3c1e7f592"
_PREV_TABLE = "CREATE TABLE keep_me (id VARCHAR(32) PRIMARY KEY)"


def _cfg() -> Config:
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


def test_revision_is_on_the_single_head_and_follows_the_previous_head():
    script = ScriptDirectory.from_config(_cfg())
    # Later migrations stack on top, so the head itself is not pinned.
    heads = script.get_heads()
    assert len(heads) == 1, heads
    assert _REVISION in {rev.revision for rev in script.iterate_revisions(heads[0], "base")}
    assert script.get_revision(_REVISION).down_revision == _PREV_HEAD


def test_alembic_env_registers_the_history_metadata():
    assert "VerdictHistoryBase" in (_BACKEND / "migrations" / "env.py").read_text(encoding="utf-8")


def test_sqlite_upgrade_is_additive_and_downgrade_removes_only_the_table(tmp_path):
    db_path = tmp_path / "existing.db"
    with sqlite3.connect(db_path) as db:
        db.execute(_PREV_TABLE)
        db.execute("INSERT INTO keep_me VALUES ('keep')")
    cfg = _cfg()
    with _DatabaseUrl(f"sqlite+aiosqlite:///{db_path.as_posix()}"):
        command.stamp(cfg, _PREV_HEAD)
        get_settings.cache_clear()
        command.upgrade(cfg, _REVISION)
        with sqlite3.connect(db_path) as db:
            assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == _REVISION
            cols = {r[1] for r in db.execute("PRAGMA table_info(verdict_history)")}
            assert cols == {c.name for c in VerdictHistory.__table__.columns}
            assert any(r[1] == "ix_verdict_history_key" for r in db.execute("PRAGMA index_list(verdict_history)"))
            db.execute("INSERT INTO verdict_history (symbol, analyzed_at, horizon, direction, strategy, verdict,"
                       " lanes_json, inputs_json, scoring_version, content_hash)"
                       " VALUES ('A','2026-12-17 00:00:00','Position','Bullish','s','Watch','{}','{}','v','h')")
            assert db.execute("SELECT COUNT(*) FROM keep_me").fetchone()[0] == 1
        get_settings.cache_clear()
        command.downgrade(cfg, _PREV_HEAD)
        with sqlite3.connect(db_path) as db:
            assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == _PREV_HEAD
            assert "verdict_history" not in {r[0] for r in db.execute("SELECT name FROM sqlite_master")}
            assert db.execute("SELECT id FROM keep_me").fetchone() == ("keep",)
