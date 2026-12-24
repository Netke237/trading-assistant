"""FUNDAMENTALS-READER-COVERAGE T5: the nullable `sic` column on a disposable database."""
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

NEW_REVISION = "a1f6c3e9b257"
PRIOR_HEAD = "d8a3c1e7f592"

OLD_COLUMNS = ["symbol", "fiscal_period_end", "source", "fetched_at"]
OLD_ROW = ("TEST", "2023-09-30", "sec_edgar", "2026-12-01 01:00:00")


def _alembic_runner(path):
    env = {**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{path.as_posix()}"}
    cwd = Path(__file__).resolve().parents[1]

    def alembic(*args):
        return subprocess.run(
            [sys.executable, "-m", "alembic", "-c", "migrations/alembic.ini", *args],
            cwd=cwd, env=env, check=True, capture_output=True, text=True)

    return alembic


def _columns(db):
    return [row[1] for row in db.execute("PRAGMA table_info(fundamentals)")]


def test_sic_upgrade_and_downgrade_preserve_the_row(tmp_path):
    path = tmp_path / "sic.db"
    # Only the columns the check needs: the migration touches no existing one.
    with sqlite3.connect(path) as db:
        db.execute(
            "CREATE TABLE fundamentals ("
            " symbol VARCHAR(10) NOT NULL, fiscal_period_end DATE NOT NULL,"
            " source VARCHAR(20), fetched_at DATETIME NOT NULL,"
            " PRIMARY KEY (symbol, fiscal_period_end))")
        db.execute("INSERT INTO fundamentals VALUES (?,?,?,?)", OLD_ROW)
    alembic = _alembic_runner(path)
    alembic("stamp", PRIOR_HEAD)

    alembic("upgrade", NEW_REVISION)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == NEW_REVISION
        assert _columns(db) == OLD_COLUMNS + ["sic"]
        info = {r[1]: r for r in db.execute("PRAGMA table_info(fundamentals)")}
        assert (info["sic"][2], info["sic"][3]) == ("INTEGER", 0)  # type, NOT NULL flag
        assert db.execute("SELECT * FROM fundamentals").fetchall() == [OLD_ROW + (None,)]

    alembic("downgrade", "-1")
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == PRIOR_HEAD
        assert _columns(db) == OLD_COLUMNS
        assert db.execute("SELECT * FROM fundamentals").fetchall() == [OLD_ROW]


def test_sic_revision_stacks_on_the_prior_head():
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    backend = Path(__file__).resolve().parents[1]
    config = Config(str(backend / "migrations" / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "migrations"))
    script = ScriptDirectory.from_config(config)
    assert script.get_revision(NEW_REVISION).down_revision == PRIOR_HEAD
