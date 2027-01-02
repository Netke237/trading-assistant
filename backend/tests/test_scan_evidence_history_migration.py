"""P04.1 (#1188): the scan_evidence_history migration is additive, and its downgrade
refuses to drop retained rows. Runs on SQLite (temp file) and on PostgreSQL (only
against the explicitly supplied SCAN_EVIDENCE_TEST_POSTGRES_URL, a throwaway
database; skipped otherwise)."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import get_settings
from app.models import scan_report
from app.models.scan_session import ScanSession

_BACKEND = Path(__file__).resolve().parents[1]
_PREV_HEAD = "f7a2c9d41b83"
_REVISION = "b6e1f4a8c2d7"
_TABLE = "scan_evidence_history"
_UNIQUE = "uq_scan_evidence_history_source"
_INDEX = "ix_scan_evidence_history_category_id"
_COLUMNS = ("id", "source", "source_id", "content_sha256", "category", "generation",
            "status", "recorded_at", "schema_version", "envelope_json")
_OWN_TABLES = (_TABLE, "scan_reports", "scan_report_heads", "scan_sessions", "alembic_version")
_SOURCES = ("scan_reports", "scan_report_heads", "scan_sessions")
_INSERT_HISTORY = (
    f"INSERT INTO {_TABLE} (source, source_id, content_sha256, category, status,"
    " recorded_at, schema_version, envelope_json) VALUES ('scan_report', 'run-1', 'abc',"
    " 'stocks', 'complete', '2027-01-01T00:00:00+00:00', 1, '[\"kept\"]')"
)


def _cfg() -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(_BACKEND / "migrations"))
    return cfg


class _Database:
    def __init__(self, url):
        self.url = url

    def run_sync(self, fn):
        async def go():
            engine = create_async_engine(self.url)
            try:
                async with engine.begin() as conn:
                    return await conn.run_sync(fn)
            finally:
                await engine.dispose()

        return asyncio.run(go())

    def execute(self, sql):
        def go(conn):
            result = conn.execute(text(sql))
            return [tuple(r) for r in result] if result.returns_rows else None

        return self.run_sync(go)

    def tables(self):
        return set(self.run_sync(lambda conn: inspect(conn).get_table_names()))

    def describe(self):
        def go(conn):
            insp = inspect(conn)
            return dict(
                columns={c["name"]: c for c in insp.get_columns(_TABLE)},
                primary_key=insp.get_pk_constraint(_TABLE)["constrained_columns"],
                unique={u["name"]: u["column_names"] for u in insp.get_unique_constraints(_TABLE)},
                indexes={i["name"]: (i["column_names"], bool(i["unique"]))
                         for i in insp.get_indexes(_TABLE) if not i.get("duplicates_constraint")},
                foreign_keys=insp.get_foreign_keys(_TABLE),
            )

        return self.run_sync(go)

    def version(self):
        return self.execute("SELECT version_num FROM alembic_version")[0][0]


@pytest.fixture(params=["sqlite", "postgresql"])
def db(request, tmp_path, monkeypatch):
    if request.param == "sqlite":
        url = f"sqlite+aiosqlite:///{(tmp_path / 'existing.db').as_posix()}"
    else:
        url = os.getenv("SCAN_EVIDENCE_TEST_POSTGRES_URL")
        if not url:
            pytest.skip("SCAN_EVIDENCE_TEST_POSTGRES_URL not supplied")
    database = _Database(url)
    existing = database.tables()
    if existing:
        pytest.fail(f"SCAN_EVIDENCE_TEST_POSTGRES_URL is not a throwaway database: {existing}")
    monkeypatch.setenv("DATABASE_URL", url)
    get_settings.cache_clear()
    try:
        yield database
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
        for table in _OWN_TABLES:
            database.execute(f"DROP TABLE IF EXISTS {table}")


def _previous_head(db):
    """A database at the previous head holding one row in each source table."""
    def create(conn):
        scan_report.ScanReport.__table__.create(conn)
        scan_report.ScanReportHead.__table__.create(conn)
        ScanSession.__table__.create(conn)

    db.run_sync(create)
    db.execute("INSERT INTO scan_reports VALUES ('run-1', 'stocks', 1, 'complete', '{\"a\": 1}')")
    db.execute("INSERT INTO scan_report_heads VALUES ('stocks', 1, 'run-1', 'run-1')")
    db.execute("INSERT INTO scan_sessions VALUES ('s-1', 'complete', '{\"r\": 2}', '{\"q\": 3}',"
               " '2026-12-01 00:00:00', '2026-12-02 00:00:00')")
    command.stamp(_cfg(), _PREV_HEAD)


def _source_rows(db):
    return {table: db.execute(f"SELECT * FROM {table}") for table in _SOURCES}


def test_upgrade_adds_the_table_and_leaves_source_rows_unchanged(db):
    script = ScriptDirectory.from_config(_cfg())
    heads = script.get_heads()
    assert len(heads) == 1, heads
    assert _REVISION in {r.revision for r in script.iterate_revisions(heads[0], "base")}
    assert script.get_revision(_REVISION).down_revision == _PREV_HEAD

    _previous_head(db)
    before = _source_rows(db)
    command.upgrade(_cfg(), _REVISION)

    assert db.version() == _REVISION
    shape = db.describe()
    assert tuple(shape["columns"]) == _COLUMNS
    assert shape["primary_key"] == ["id"]
    assert shape["unique"] == {_UNIQUE: ["source", "source_id", "content_sha256"]}
    assert shape["indexes"] == {_INDEX: (["category", "id"], False)}
    assert shape["foreign_keys"] == []
    assert db.execute(f"SELECT COUNT(*) FROM {_TABLE}") == [(0,)]
    assert _source_rows(db) == before


def test_downgrade_drops_an_empty_table_and_upgrade_works_again(db):
    _previous_head(db)
    before = _source_rows(db)
    command.upgrade(_cfg(), _REVISION)

    command.downgrade(_cfg(), _PREV_HEAD)
    assert db.version() == _PREV_HEAD
    assert _TABLE not in db.tables()
    assert _source_rows(db) == before

    command.upgrade(_cfg(), _REVISION)
    assert db.version() == _REVISION
    assert _TABLE in db.tables()


def test_downgrade_refuses_while_a_row_exists(db):
    _previous_head(db)
    command.upgrade(_cfg(), _REVISION)
    db.execute(_INSERT_HISTORY)
    rows = db.execute(f"SELECT * FROM {_TABLE}")
    shape = db.describe()

    with pytest.raises(RuntimeError, match="holds retained evidence; refusing destructive downgrade"):
        command.downgrade(_cfg(), _PREV_HEAD)

    assert db.version() == _REVISION
    assert db.execute(f"SELECT * FROM {_TABLE}") == rows
    assert db.describe()["indexes"] == shape["indexes"]
    assert db.describe()["unique"] == shape["unique"]


def test_model_and_migration_agree(db):
    _previous_head(db)
    command.upgrade(_cfg(), _REVISION)
    model = scan_report.ScanEvidenceHistory.__table__
    shape = db.describe()

    assert model.metadata is scan_report.ScanReportBase.metadata
    assert [c.name for c in model.columns] == list(shape["columns"])
    for column in model.columns:
        migrated = shape["columns"][column.name]
        assert migrated["nullable"] == column.nullable, column.name
        assert migrated["type"]._type_affinity is column.type._type_affinity, column.name
        assert getattr(migrated["type"], "length", None) == getattr(column.type, "length", None), column.name
    assert [c.name for c in model.primary_key] == shape["primary_key"]
    assert {c.name: [col.name for col in c.columns] for c in model.constraints
            if c.name == _UNIQUE} == shape["unique"]
    assert {i.name: ([col.name for col in i.columns], bool(i.unique))
            for i in model.indexes} == shape["indexes"]
    assert not model.foreign_keys


@pytest.mark.parametrize("build", ["migration", "create_all"])
def test_ids_are_never_reused(db, build):
    """The plan's `id` rule on both ways the table gets made: Alembic and the
    SQLite startup bootstrap (`ScanReportBase.metadata.create_all`)."""
    if build == "migration":
        _previous_head(db)
        command.upgrade(_cfg(), _REVISION)
    else:
        db.run_sync(lambda conn: scan_report.ScanEvidenceHistory.__table__.create(conn))
    db.execute(_INSERT_HISTORY)
    first = db.execute(f"SELECT id FROM {_TABLE}")[0][0]
    db.execute(f"DELETE FROM {_TABLE}")
    db.execute(_INSERT_HISTORY)
    assert db.execute(f"SELECT id FROM {_TABLE}")[0][0] > first


def test_retention_is_off_by_default(monkeypatch):
    from app.config import Settings

    monkeypatch.delenv("SCAN_EVIDENCE_HISTORY_ENABLED", raising=False)
    assert Settings(_env_file=None).SCAN_EVIDENCE_HISTORY_ENABLED is False
