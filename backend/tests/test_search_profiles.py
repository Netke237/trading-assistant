"""CRUD + migration tests for /api/search-profiles (MOBILE-P0 T6, #729).

The snapshot is stored OPAQUE: whatever JSON object the client sends comes
back with the same value, including fields this backend has never heard of.
"""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from httpx import AsyncClient, ASGITransport

from app.config import get_settings

_BACKEND = Path(__file__).resolve().parents[1]
_PREV_HEAD = "a7f3c2d9e1b4"
_REVISION = "b8d4f1a6c235"


async def _make_app():
    from fastapi import FastAPI
    from app.database import Base, get_db
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from app.models.search_profile import SearchProfileModel  # noqa: F401

    engine = create_async_engine('sqlite+aiosqlite:///:memory:', connect_args={'check_same_thread': False})
    Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def override_get_db():
        async with Session() as session:
            yield session

    from app.routers.search_profiles import router

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = override_get_db
    app.state.Session = Session
    return app


def _body(pid='p1', name='Swing', snapshot=None, version=5):
    return {'id': pid, 'name': name, 'snapshot': snapshot if snapshot is not None else {'mode': 'options'}, 'schema_version': version}


@pytest.mark.asyncio
async def test_list_empty():
    app = await _make_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://t') as c:
        r = await c.get('/api/search-profiles')
        assert r.status_code == 200 and r.json() == []


@pytest.mark.asyncio
async def test_create_get_roundtrip_keeps_client_id():
    app = await _make_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://t') as c:
        r = await c.post('/api/search-profiles', json=_body('abc123', 'My profile'))
        assert r.status_code == 201
        d = r.json()
        assert d['id'] == 'abc123' and d['name'] == 'My profile' and d['schema_version'] == 5
        assert d['created_at'] and d['updated_at']
        rows = (await c.get('/api/search-profiles')).json()
        assert [x['id'] for x in rows] == ['abc123']


@pytest.mark.asyncio
async def test_create_existing_id_is_noop_and_never_overwrites():
    app = await _make_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://t') as c:
        await c.post('/api/search-profiles', json=_body('p1', 'Original', {'a': 1}))
        r = await c.post('/api/search-profiles', json=_body('p1', 'Intruder', {'a': 2}, 9))
        assert r.status_code == 201
        assert r.json()['name'] == 'Original' and r.json()['snapshot'] == {'a': 1}
        rows = (await c.get('/api/search-profiles')).json()
        assert len(rows) == 1 and rows[0]['name'] == 'Original' and rows[0]['schema_version'] == 5


@pytest.mark.asyncio
async def test_snapshot_is_opaque_roundtrip():
    snap = {
        'mode': 'stocks',
        'futureField': {'x': [1, 2.5, None, True, 'é'], 'deep': {'n': None}},
        'strategyParams': {'pullbackTolerancePct': 0.0, 'big': 12345678901234, 'neg': -1.5e-7},
        'empty': {}, 'list': [],
    }
    app = await _make_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://t') as c:
        await c.post('/api/search-profiles', json=_body('p1', 'N', snap))
        got = (await c.get('/api/search-profiles')).json()[0]['snapshot']
        assert got == snap
        assert json.dumps(got, sort_keys=True) == json.dumps(snap, sort_keys=True)


@pytest.mark.asyncio
async def test_snapshot_nonfinite_literal_rejected_by_guard():
    """The snapshot is an untyped leaf (numeric-api-inputs plan, #729 extension):
    only the app-wide JSON guard keeps NaN/Infinity out of the stored blob."""
    from app.request_guards import NonFiniteJsonGuard
    app = await _make_app()
    guarded = NonFiniteJsonGuard(app)
    async with AsyncClient(transport=ASGITransport(app=guarded), base_url='http://t') as c:
        for lit in ('NaN', 'Infinity', '-Infinity'):
            raw = '{"id":"p1","name":"N","schema_version":5,"snapshot":{"a":{"b":[%s]}}}' % lit
            r = await c.post('/api/search-profiles', content=raw, headers={'content-type': 'application/json'})
            assert r.status_code == 422, lit
        assert (await c.get('/api/search-profiles')).json() == []


@pytest.mark.asyncio
async def test_put_replaces_and_404_when_missing():
    app = await _make_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://t') as c:
        assert (await c.put('/api/search-profiles/nope', json=_body('nope'))).status_code == 404
        await c.post('/api/search-profiles', json=_body('p1', 'Old', {'a': 1}))
        created = (await c.get('/api/search-profiles')).json()[0]
        r = await c.put('/api/search-profiles/p1', json={'name': 'New', 'snapshot': {'b': 2}, 'schema_version': 6})
        assert r.status_code == 200
        d = r.json()
        assert d['id'] == 'p1' and d['name'] == 'New' and d['snapshot'] == {'b': 2} and d['schema_version'] == 6
        assert d['created_at'] == created['created_at']


@pytest.mark.asyncio
async def test_delete_is_idempotent():
    app = await _make_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://t') as c:
        await c.post('/api/search-profiles', json=_body('p1'))
        assert (await c.delete('/api/search-profiles/p1')).status_code == 204
        assert (await c.delete('/api/search-profiles/p1')).status_code == 204
        assert (await c.get('/api/search-profiles')).json() == []


@pytest.mark.asyncio
async def test_list_ordered_by_created_at_then_id():
    from datetime import datetime, timezone
    from app.models.search_profile import SearchProfileModel
    app = await _make_app()
    t1, t2 = datetime(2026, 1, 1, tzinfo=timezone.utc), datetime(2026, 1, 2, tzinfo=timezone.utc)
    async with app.state.Session() as db:
        for pid, ts in (('z', t1), ('b', t2), ('a', t2)):
            db.add(SearchProfileModel(id=pid, name=pid, snapshot={}, schema_version=1, created_at=ts, updated_at=ts))
        await db.commit()
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://t') as c:
        assert [x['id'] for x in (await c.get('/api/search-profiles')).json()] == ['z', 'a', 'b']


@pytest.mark.asyncio
@pytest.mark.parametrize('bad', [
    {'id': '', 'name': 'x', 'snapshot': {}, 'schema_version': 1},
    {'id': 'p', 'name': '', 'snapshot': {}, 'schema_version': 1},
    {'id': 'p', 'name': '   ', 'snapshot': {}, 'schema_version': 1},
    {'id': 'p', 'name': 'x', 'snapshot': [1], 'schema_version': 1},
    {'id': 'p', 'name': 'x', 'snapshot': 'str', 'schema_version': 1},
    {'id': 'p', 'name': 'x', 'snapshot': None, 'schema_version': 1},
    {'id': 'p', 'name': 'x', 'snapshot': {}, 'schema_version': 'one'},
    {'id': 'p', 'name': 'x', 'snapshot': {}, 'schema_version': -1},
    {'id': 'p', 'name': 'x', 'snapshot': {}},
    {'id': 5, 'name': 'x', 'snapshot': {}, 'schema_version': 1},
    {'id': 'p', 'name': 'x', 'snapshot': {'blob': 'y' * (300 * 1024)}, 'schema_version': 1},
])
async def test_create_validation_422(bad):
    app = await _make_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://t') as c:
        assert (await c.post('/api/search-profiles', json=bad)).status_code == 422
        assert (await c.get('/api/search-profiles')).json() == []


@pytest.mark.asyncio
async def test_put_validation_422_leaves_row_untouched():
    app = await _make_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://t') as c:
        await c.post('/api/search-profiles', json=_body('p1', 'Keep', {'a': 1}))
        r = await c.put('/api/search-profiles/p1', json={'name': '', 'snapshot': {'a': 2}, 'schema_version': 1})
        assert r.status_code == 422
        r = await c.put('/api/search-profiles/p1', json={'name': 'x', 'snapshot': {'blob': 'y' * (300 * 1024)}, 'schema_version': 1})
        assert r.status_code == 422
        row = (await c.get('/api/search-profiles')).json()[0]
        assert row['name'] == 'Keep' and row['snapshot'] == {'a': 1}


def test_router_registered_in_main():
    from app.main import app
    paths = set(app.openapi()['paths'])
    assert '/api/search-profiles' in paths and '/api/search-profiles/{profile_id}' in paths


def test_migration_upgrade_creates_table_without_touching_data(tmp_path):
    db_path = tmp_path / 'existing.db'
    with sqlite3.connect(db_path) as db:
        db.execute("CREATE TABLE watchlist_symbols (id TEXT PRIMARY KEY, symbol TEXT)")
        db.execute("INSERT INTO watchlist_symbols VALUES ('1', 'AAPL')")
    cfg = Config()
    cfg.set_main_option('script_location', str(_BACKEND / 'migrations'))
    previous = os.environ.get('DATABASE_URL')
    os.environ['DATABASE_URL'] = f"sqlite+aiosqlite:///{db_path.as_posix()}"
    get_settings.cache_clear()
    try:
        command.stamp(cfg, _PREV_HEAD)
        get_settings.cache_clear()
        command.upgrade(cfg, _REVISION)
        with sqlite3.connect(db_path) as db:
            assert db.execute('SELECT version_num FROM alembic_version').fetchone()[0] == _REVISION
            cols = {r[1] for r in db.execute('PRAGMA table_info(search_profiles)')}
            assert cols == {'id', 'name', 'snapshot', 'schema_version', 'created_at', 'updated_at'}
            assert db.execute('SELECT symbol FROM watchlist_symbols').fetchone() == ('AAPL',)
        from app.models.search_profile import SearchProfileModel
        assert cols == {c.name for c in SearchProfileModel.__table__.columns}
        command.downgrade(cfg, _PREV_HEAD)
        with sqlite3.connect(db_path) as db:
            assert db.execute("SELECT name FROM sqlite_master WHERE name='search_profiles'").fetchone() is None
    finally:
        if previous is None:
            os.environ.pop('DATABASE_URL', None)
        else:
            os.environ['DATABASE_URL'] = previous
        get_settings.cache_clear()
