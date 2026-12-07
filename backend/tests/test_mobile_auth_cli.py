"""MOBILE-P1A T1: `python -m app.cli.mobile_auth` run as a real subprocess.

The CLI must reach the same database as the backend (plan audit r1 F1), so
these tests rebuild the repo layout in a temp dir (root/.env, root/backend/app)
and run it with cwd=root/backend and DATABASE_URL absent from the environment:
the database is found only through the root .env, exactly like production.
"""
from __future__ import annotations

import hashlib
from contextlib import closing
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine

from app.models.mobile_auth import MobileAuthBase

_BACKEND = Path(__file__).resolve().parents[1]
_DEFAULT_URL = "sqlite+aiosqlite:///./dev.db"


@pytest.fixture(scope="module")
def layout(tmp_path_factory):
    root = tmp_path_factory.mktemp("repo")
    (root / "backend").mkdir()
    shutil.copytree(_BACKEND / "app", root / "backend" / "app",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return root


def _make_db(path: Path, *, tables: bool = True) -> str:
    if tables:
        engine = create_engine(f"sqlite:///{path.as_posix()}")
        MobileAuthBase.metadata.create_all(engine)
        engine.dispose()
    else:
        sqlite3.connect(path).close()
    return f"sqlite+aiosqlite:///{path.as_posix()}"


def _env_without_database():
    env = {k: v for k, v in os.environ.items()
           # conftest disables .env loading; these tests are about the layout's own .env
           if k not in ("DATABASE_URL", "PYTHONPATH", "PYTHON_DOTENV_DISABLED") and not k.startswith(("MOBILE_", "WEBAUTHN_"))}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _run(layout, *args, env=None):
    return subprocess.run(
        [sys.executable, "-m", "app.cli.mobile_auth", *args],
        cwd=layout / "backend", env=env or _env_without_database(),
        capture_output=True, text=True, timeout=120,
    )


def _write_dotenv(layout, url):
    (layout / ".env").write_text(f"DATABASE_URL={url}\n", encoding="utf-8")


def _rows(db_path, table):
    with closing(sqlite3.connect(db_path)) as db:
        return db.execute(f"SELECT * FROM {table}").fetchall()


def test_enrol_uses_the_database_from_the_root_dotenv_and_prints_dialect_and_file(layout, tmp_path):
    db_path = tmp_path / "app.db"
    _write_dotenv(layout, _make_db(db_path))
    r = _run(layout, "enrol")
    assert r.returncode == 0, r.stderr
    assert "sqlite" in r.stdout.lower() and "app.db" in r.stdout
    codes = [line.strip() for line in r.stdout.splitlines() if line.strip().isdigit() and len(line.strip()) == 6]
    assert len(codes) == 1
    rows = _rows(db_path, "mobile_enrol_codes")
    assert len(rows) == 1 and rows[0][0] == hashlib.sha256(codes[0].encode()).hexdigest()
    assert not (layout / "backend" / "dev.db").exists()


def test_list_shows_passkeys_without_key_material(layout, tmp_path):
    db_path = tmp_path / "list.db"
    _write_dotenv(layout, _make_db(db_path))
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO mobile_passkeys (id, credential_id, public_key, sign_count, label, created_at) "
                   "VALUES ('p1', 'cred-abc', x'deadbeef', 0, 'my phone', '2026-12-01 10:00:00.000000')")
    r = _run(layout, "list")
    assert r.returncode == 0, r.stderr
    assert "my phone" in r.stdout and "p1" in r.stdout
    assert "deadbeef" not in r.stdout.lower() and "cred-abc" not in r.stdout


def test_reset_deletes_everything_recounts_and_exits_zero(layout, tmp_path):
    db_path = tmp_path / "reset.db"
    _write_dotenv(layout, _make_db(db_path))
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO mobile_passkeys (id, credential_id, public_key, sign_count, label, created_at) "
                   "VALUES ('p1', 'c1', x'00', 0, 'a', '2026-12-01 10:00:00.000000')")
        db.execute("INSERT INTO mobile_sessions VALUES ('h1', 'c1', '2026-12-01 10:00:00.000000', '2026-12-20 10:00:00.000000')")
        db.execute("INSERT INTO mobile_enrol_codes VALUES ('h2', '2026-12-01 10:10:00.000000', NULL)")
    r = _run(layout, "reset")
    assert r.returncode == 0, r.stderr
    for table in ("mobile_passkeys", "mobile_sessions", "mobile_enrol_codes"):
        assert _rows(db_path, table) == []
    assert "0" in r.stdout


def test_reset_exits_non_zero_when_the_recount_finds_rows_left(layout, tmp_path):
    """A trigger re-creates a code after every delete: the recount after the
    commit must see it and the command must not claim success."""
    db_path = tmp_path / "stuck.db"
    _write_dotenv(layout, _make_db(db_path))
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO mobile_enrol_codes VALUES ('h2', '2026-12-01 10:10:00.000000', NULL)")
        db.execute("CREATE TRIGGER keep_one AFTER DELETE ON mobile_enrol_codes "
                   "BEGIN INSERT INTO mobile_enrol_codes VALUES ('zombie', '2026-12-01 10:10:00.000000', NULL); END")
    r = _run(layout, "reset")
    assert r.returncode != 0
    assert "mobile_enrol_codes" in (r.stdout + r.stderr) or "code" in (r.stdout + r.stderr).lower()


def test_missing_tables_is_an_error_and_the_cli_creates_none(layout, tmp_path):
    db_path = tmp_path / "empty.db"
    _write_dotenv(layout, _make_db(db_path, tables=False))
    for command in ("enrol", "list", "reset"):
        r = _run(layout, command)
        assert r.returncode != 0
        assert "start the backend once" in (r.stdout + r.stderr).lower()
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == []


def test_refuses_the_sqlite_default_while_a_root_dotenv_names_another_database(layout, tmp_path):
    other = _make_db(tmp_path / "real.db")
    _write_dotenv(layout, other)
    env = _env_without_database()
    env["DATABASE_URL"] = _DEFAULT_URL          # the shell overrides the .env with the default
    r = _run(layout, "enrol", env=env)
    assert r.returncode != 0
    assert ".env" in (r.stdout + r.stderr)
    assert not (layout / "backend" / "dev.db").exists()
    assert _rows(tmp_path / "real.db", "mobile_enrol_codes") == []


def test_the_sqlite_default_is_fine_when_no_dotenv_names_another_database(layout):
    env_file = layout / ".env"
    if env_file.exists():
        env_file.unlink()
    r = _run(layout, "list")
    assert r.returncode != 0                    # no tables in a fresh dev.db: error, not a refusal
    assert "start the backend once" in (r.stdout + r.stderr).lower()
    dev = layout / "backend" / "dev.db"
    if dev.exists():
        with closing(sqlite3.connect(dev)) as db:
            assert db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == []
        dev.unlink()


def test_unknown_command_is_a_usage_error(layout, tmp_path):
    _write_dotenv(layout, _make_db(tmp_path / "u.db"))
    r = _run(layout, "frobnicate")
    assert r.returncode != 0
