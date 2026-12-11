"""EARNINGS-HOLD-TIERS E3: a position tracked through a confirmed earnings
override carries that mark (`earnings_override` + reason).

Route cases follow test_position_review.py (portfolio router only, file-backed
SQLite, live fetches patched). The migration cases follow test_exit_record.py;
the PostgreSQL variant runs only against EARNINGS_OVERRIDE_TEST_POSTGRES_URL (a
throwaway database) and skips otherwise.
"""
from __future__ import annotations

import asyncio
import os
import sqlite3
from copy import deepcopy
from pathlib import Path
from typing import AsyncGenerator
from unittest.mock import patch

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models  # noqa: F401  (registers all tables on Base.metadata)
from app.config import get_settings
from app.database import Base, get_db
from app.models.portfolio import PortfolioPositionModel
from app.routers.portfolio import router as portfolio_router

_BACKEND = Path(__file__).resolve().parents[1]
_PREV_HEAD = "c5e9a2d7b814"
_REVISION = "f1b8d3a6c472"
_NEW_COLUMNS = {"earnings_override", "earnings_override_reason"}
_REASON = "Earnings in 63d, inside your 105d hold"


@pytest.fixture(autouse=True)
def _account(monkeypatch):
    from app.services import portfolio_risk
    config = deepcopy(portfolio_risk._load_config())
    config.setdefault("portfolio", {})["portfolio_value"] = 1_000_000
    monkeypatch.setattr(portfolio_risk, "_load_config", lambda: config)


@pytest.fixture(autouse=True)
def _market():
    async def quote(_client, _contract):
        return {"price": 10.80, "spread": 0.10}

    async def price(_client, _symbol):
        return 101.0

    with patch("app.routers.portfolio.fetch_contract_quote_async", quote), \
         patch("app.routers.portfolio.fetch_price_async", price):
        yield


@pytest_asyncio.fixture
async def env(tmp_path) -> AsyncGenerator[tuple[AsyncClient, async_sessionmaker], None]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'mark.db'}")
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def _get_db():
        async with maker() as s:
            yield s

    test_app = FastAPI()
    test_app.include_router(portfolio_router)
    test_app.dependency_overrides[get_db] = _get_db
    async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://t") as c:
        yield c, maker
    await engine.dispose()


def _body(**overrides) -> dict:
    body = {
        "recId": "REC-E1", "symbol": "ABT", "contract": "ABT|97|2027-01-15|C",
        "direction": "Bullish", "entryPrice": 10.45, "qty": 4,
        "entryDate": "2026-07-17", "stop": 89.89, "structuralStop": 88.0,
        "targets": [], "dteTotal": 547, "scanStockPrice": 100.0,
    }
    body.update(overrides)
    return body


async def _row(maker) -> PortfolioPositionModel:
    async with maker() as s:
        return (await s.execute(select(PortfolioPositionModel))).scalar_one()


async def _listed(client) -> dict:
    [row] = (await client.get("/api/portfolio")).json()
    return row


@pytest.mark.asyncio
@pytest.mark.parametrize("keys", [
    ("earningsOverride", "earningsOverrideReason"),
    ("earnings_override", "earnings_override_reason"),
])
async def test_create_stores_and_returns_the_mark(env, keys):
    client, maker = env
    r = await client.post("/api/portfolio", json=_body(**{keys[0]: True, keys[1]: _REASON}))
    assert r.status_code == 201, r.text
    assert (r.json()["earningsOverride"], r.json()["earningsOverrideReason"]) == (True, _REASON)
    row = await _row(maker)
    assert (row.earnings_override, row.earnings_override_reason) == (True, _REASON)
    listed = await _listed(client)
    assert (listed["earningsOverride"], listed["earningsOverrideReason"]) == (True, _REASON)


@pytest.mark.asyncio
async def test_create_without_the_fields_reads_false_and_null(env):
    client, maker = env
    r = await client.post("/api/portfolio", json=_body())
    assert r.status_code == 201, r.text
    assert (r.json()["earningsOverride"], r.json()["earningsOverrideReason"]) == (False, None)
    row = await _row(maker)
    assert (row.earnings_override, row.earnings_override_reason) == (False, None)


@pytest.mark.asyncio
async def test_a_reason_without_the_mark_is_not_stored(env):
    client, maker = env
    r = await client.post("/api/portfolio", json=_body(earningsOverrideReason=_REASON))
    assert r.status_code == 201, r.text
    row = await _row(maker)
    assert (row.earnings_override, row.earnings_override_reason) == (False, None)


@pytest.mark.asyncio
async def test_preview_shows_the_mark_and_the_confirmation_stores_it(env):
    client, maker = env
    body = _body(earningsOverride=True, earningsOverrideReason=_REASON)
    preview = await client.post("/api/portfolio/preview", json=body)
    assert preview.status_code == 200, preview.text
    assert preview.json()["position"]["earningsOverride"] is True
    assert preview.json()["position"]["earningsOverrideReason"] == _REASON
    r = await client.post("/api/portfolio", json=body,
                          headers={"X-Review-Fingerprint": preview.json()["fingerprint"]})
    assert r.status_code == 201, r.text
    assert (await _row(maker)).earnings_override is True


@pytest.mark.asyncio
@pytest.mark.parametrize("second", [{}, {"earningsOverride": False}])
async def test_a_duplicate_create_keeps_the_set_mark(env, second):
    client, maker = env
    first = _body(earningsOverride=True, earningsOverrideReason=_REASON)
    assert (await client.post("/api/portfolio", json=first)).status_code == 201
    r = await client.post("/api/portfolio", json=_body(recId="REC-E2", **second))
    assert r.status_code == 409, r.text
    row = await _row(maker)
    assert (row.earnings_override, row.earnings_override_reason) == (True, _REASON)


@pytest.mark.asyncio
async def test_unrelated_updates_do_not_clear_the_mark(env):
    client, maker = env
    first = _body(earningsOverride=True, earningsOverrideReason=_REASON)
    assert (await client.post("/api/portfolio", json=first)).status_code == 201
    r = await client.patch("/api/portfolio/REC-E1", json={"stop": 90.5, "alertOverrides": {}})
    assert r.status_code == 200, r.text
    assert (r.json()["earningsOverride"], r.json()["earningsOverrideReason"]) == (True, _REASON)
    row = await _row(maker)
    assert (row.stop, row.earnings_override, row.earnings_override_reason) == (90.5, True, _REASON)


def test_model_columns_default_to_unmarked():
    cols = PortfolioPositionModel.__table__.columns
    assert cols["earnings_override"].nullable is False
    assert cols["earnings_override"].server_default is not None
    assert cols["earnings_override_reason"].nullable is True
    assert cols["earnings_override_reason"].server_default is None


# ── Migration ────────────────────────────────────────────────────────────────

_CREATE_AT_PREV_HEAD = (
    "CREATE TABLE portfolio_positions ("
    "rec_id VARCHAR PRIMARY KEY, symbol VARCHAR NOT NULL, qty INTEGER NOT NULL)"
)
_INSERT_OLD_ROW = "INSERT INTO portfolio_positions (rec_id, symbol, qty) VALUES ('old-1', 'AAPL', 3)"
_OLD_SELECT = "SELECT rec_id, symbol, qty FROM portfolio_positions"
_OLD_ROW = ("old-1", "AAPL", 3)
_NEW_SELECT = "SELECT earnings_override, earnings_override_reason FROM portfolio_positions"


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


def test_migration_is_on_the_single_head():
    from alembic.script import ScriptDirectory
    script = ScriptDirectory.from_config(_alembic_config())
    heads = script.get_heads()
    assert len(heads) == 1
    assert _REVISION in {rev.revision for rev in script.iterate_revisions(heads[0], "base")}
    assert script.get_revision(_REVISION).down_revision == _PREV_HEAD


def test_sqlite_upgrade_marks_old_rows_unset_and_downgrade_keeps_them(tmp_path):
    db_path = tmp_path / "existing.db"
    with sqlite3.connect(db_path) as db:
        db.execute(_CREATE_AT_PREV_HEAD)
        db.execute(_INSERT_OLD_ROW)

    cfg = _alembic_config()
    with _DatabaseUrl(f"sqlite+aiosqlite:///{db_path.as_posix()}"):
        command.stamp(cfg, _PREV_HEAD)
        get_settings.cache_clear()
        command.upgrade(cfg, _REVISION)
        with sqlite3.connect(db_path) as db:
            cols = {row[1] for row in db.execute("PRAGMA table_info(portfolio_positions)")}
            assert _NEW_COLUMNS <= cols
            assert db.execute(_OLD_SELECT).fetchall() == [_OLD_ROW]
            assert db.execute(_NEW_SELECT).fetchall() == [(0, None)]

        get_settings.cache_clear()
        command.downgrade(cfg, _PREV_HEAD)
        with sqlite3.connect(db_path) as db:
            assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == _PREV_HEAD
            cols = {row[1] for row in db.execute("PRAGMA table_info(portfolio_positions)")}
            assert not (_NEW_COLUMNS & cols)
            assert db.execute(_OLD_SELECT).fetchall() == [_OLD_ROW]


def test_postgres_upgrade_and_downgrade_keep_the_row():
    url = os.getenv("EARNINGS_OVERRIDE_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("EARNINGS_OVERRIDE_TEST_POSTGRES_URL not supplied")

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

    existing = asyncio.run(run([], fetch=(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = current_schema() "
        "AND table_name IN ('portfolio_positions', 'alembic_version')")))
    if existing:
        pytest.fail(f"EARNINGS_OVERRIDE_TEST_POSTGRES_URL is not a throwaway database: {existing}")

    columns_sql = ("SELECT column_name FROM information_schema.columns "
                   "WHERE table_schema = current_schema() AND table_name = 'portfolio_positions'")
    cfg = _alembic_config()
    try:
        asyncio.run(run([_CREATE_AT_PREV_HEAD, _INSERT_OLD_ROW]))
        with _DatabaseUrl(url):
            command.stamp(cfg, _PREV_HEAD)
            get_settings.cache_clear()
            command.upgrade(cfg, _REVISION)
            assert _NEW_COLUMNS <= {c[0] for c in asyncio.run(run([], fetch=columns_sql))}
            assert asyncio.run(run([], fetch=_NEW_SELECT)) == [(False, None)]

            get_settings.cache_clear()
            command.downgrade(cfg, _PREV_HEAD)
            assert not (_NEW_COLUMNS & {c[0] for c in asyncio.run(run([], fetch=columns_sql))})
            assert asyncio.run(run([], fetch=_OLD_SELECT)) == [_OLD_ROW]
    finally:
        asyncio.run(run(["DROP TABLE IF EXISTS portfolio_positions",
                         "DROP TABLE IF EXISTS alembic_version"]))
