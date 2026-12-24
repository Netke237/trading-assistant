# backend/tests/test_chart_drawings.py
"""CRUD tests for /chart/drawings — mirroring test_alert_router.py harness."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from httpx import AsyncClient, ASGITransport


async def _make_app():
    from fastapi import FastAPI
    from app.database import Base, get_db
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from app.models.drawing import DrawingModel  # noqa: F401 — registers table with Base.metadata

    engine = create_async_engine('sqlite+aiosqlite:///:memory:', connect_args={'check_same_thread': False})
    Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def override_get_db():
        async with Session() as session:
            yield session

    from app.routers.chart_drawings import router as chart_drawings_router

    app = FastAPI()
    app.include_router(chart_drawings_router)
    app.dependency_overrides[get_db] = override_get_db
    return app


@pytest.mark.asyncio
async def test_create_list_delete_drawing():
    app = await _make_app()
    payload = {
        'id': 'd1',
        'symbol': 'AAPL',
        'interval': '1D',
        'kind': 'hline',
        'points': [{'time': 0, 'price': 150.0}],
        'color': '#fff',
        'width': 1,
        'createdAt': '2026-06-04T00:00:00Z',
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        # POST → 200 or 201
        resp = await client.post('/chart/drawings', json=payload)
        assert resp.status_code in (200, 201), resp.text
        data = resp.json()
        assert data['id'] == 'd1'
        assert data['symbol'] == 'AAPL'

        # GET ?symbol=AAPL&interval=1D → drawing is present
        resp2 = await client.get('/chart/drawings', params={'symbol': 'AAPL', 'interval': '1D'})
        assert resp2.status_code == 200
        drawings = resp2.json()
        assert any(d['id'] == 'd1' for d in drawings)

        # DELETE → 200 or 204
        resp3 = await client.delete('/chart/drawings/d1')
        assert resp3.status_code in (200, 204), resp3.text

        # Confirm gone
        resp4 = await client.get('/chart/drawings', params={'symbol': 'AAPL', 'interval': '1D'})
        assert resp4.status_code == 200
        assert not any(d['id'] == 'd1' for d in resp4.json())


@pytest.mark.asyncio
async def test_upsert_updates_existing():
    """POSTing the same id twice should update in place (upsert)."""
    app = await _make_app()
    payload = {
        'id': 'd2',
        'symbol': 'TSLA',
        'interval': '1H',
        'kind': 'trendline',
        'points': [{'time': 100, 'price': 200.0}, {'time': 200, 'price': 210.0}],
        'color': '#f00',
        'width': 2,
        'createdAt': '2026-06-04T00:00:00Z',
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        resp1 = await client.post('/chart/drawings', json=payload)
        assert resp1.status_code in (200, 201)

        # Upsert with changed color
        updated = {**payload, 'color': '#0f0'}
        resp2 = await client.post('/chart/drawings', json=updated)
        assert resp2.status_code in (200, 201)
        assert resp2.json()['color'] == '#0f0'

        # Only one row
        resp3 = await client.get('/chart/drawings', params={'symbol': 'TSLA', 'interval': '1H'})
        assert len(resp3.json()) == 1


@pytest.mark.asyncio
async def test_delete_nonexistent_returns_404():
    app = await _make_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        resp = await client.delete('/chart/drawings/no-such-id')
        assert resp.status_code == 404


@pytest.mark.asyncio
async def test_list_filters_by_symbol_and_interval():
    app = await _make_app()
    drawings = [
        {'id': 'x1', 'symbol': 'AAPL', 'interval': '1D', 'kind': 'hline',
         'points': [{'time': 1, 'price': 100.0}], 'color': '#aaa', 'width': 1, 'createdAt': '2026-06-04T00:00:00Z'},
        {'id': 'x2', 'symbol': 'AAPL', 'interval': '1H', 'kind': 'hline',
         'points': [{'time': 2, 'price': 200.0}], 'color': '#bbb', 'width': 1, 'createdAt': '2026-06-04T00:00:00Z'},
        {'id': 'x3', 'symbol': 'TSLA', 'interval': '1D', 'kind': 'hline',
         'points': [{'time': 3, 'price': 300.0}], 'color': '#ccc', 'width': 1, 'createdAt': '2026-06-04T00:00:00Z'},
    ]
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        for d in drawings:
            await client.post('/chart/drawings', json=d)

        resp = await client.get('/chart/drawings', params={'symbol': 'AAPL', 'interval': '1D'})
        ids = [d['id'] for d in resp.json()]
        assert ids == ['x1']


@pytest.mark.asyncio
async def test_text_drawing_round_trips_text_field():
    """POSTing a text-box drawing with text='hello' should return text='hello' on GET."""
    app = await _make_app()
    payload = {
        'id': 't1',
        'symbol': 'AAPL',
        'interval': '1D',
        'kind': 'text',
        'points': [{'time': 1000, 'price': 155.0}],
        'color': '#fff',
        'width': 1,
        'createdAt': '2026-06-05T00:00:00Z',
        'text': 'hello',
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        resp = await client.post('/chart/drawings', json=payload)
        assert resp.status_code in (200, 201), resp.text

        resp2 = await client.get('/chart/drawings', params={'symbol': 'AAPL', 'interval': '1D'})
        assert resp2.status_code == 200
        drawings = resp2.json()
        match = next((d for d in drawings if d['id'] == 't1'), None)
        assert match is not None
        assert match['text'] == 'hello'


@pytest.mark.asyncio
async def test_list_by_symbol_returns_every_interval():
    """D8: the frontend loads a stock's drawings with `symbol` alone."""
    app = await _make_app()
    base = {'kind': 'hline', 'points': [{'time': 1, 'price': 100.0}], 'color': '#aaa',
            'width': 1, 'createdAt': '2026-06-04T00:00:00Z'}
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        for drawing_id, symbol, interval in (
            ('e1', 'AAPL', '1D'), ('e2', 'AAPL', '1h'), ('e3', 'AAPL', '15min'), ('e4', 'TSLA', '1D'),
        ):
            resp = await client.post('/chart/drawings', json={**base, 'id': drawing_id, 'symbol': symbol, 'interval': interval})
            assert resp.status_code in (200, 201), resp.text

        resp = await client.get('/chart/drawings', params={'symbol': 'AAPL'})
        assert resp.status_code == 200
        assert sorted(d['id'] for d in resp.json()) == ['e1', 'e2', 'e3']


@pytest.mark.asyncio
@pytest.mark.parametrize('n_points, expected', [(1, 422), (2, 200), (3, 422)])
async def test_measure_takes_exactly_two_points(n_points, expected):
    app = await _make_app()
    payload = {
        'id': 'm1',
        'symbol': 'AAPL',
        'interval': '1D',
        'kind': 'measure',
        'points': [{'time': i, 'price': 100.0 + i} for i in range(n_points)],
        'color': '#fff',
        'width': 1,
        'createdAt': '2026-12-22T00:00:00Z',
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        resp = await client.post('/chart/drawings', json=payload)
        assert resp.status_code == expected, resp.text
        if expected == 422:
            assert f'measure requires exactly 2 points, got {n_points}' in resp.text
            return
        listed = (await client.get('/chart/drawings', params={'symbol': 'AAPL'})).json()
        assert [(d['kind'], d['points']) for d in listed] == [('measure', payload['points'])]


@pytest.mark.asyncio
@pytest.mark.parametrize('n_points, expected', [(1, 422), (2, 200), (3, 422)])
async def test_fib_takes_exactly_two_points(n_points, expected):
    app = await _make_app()
    payload = {
        'id': 'f1',
        'symbol': 'AAPL',
        'interval': '1D',
        'kind': 'fib',
        'points': [{'time': i, 'price': 100.0 + i} for i in range(n_points)],
        'color': '#fff',
        'width': 1,
        'createdAt': '2026-12-23T00:00:00Z',
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        resp = await client.post('/chart/drawings', json=payload)
        assert resp.status_code == expected, resp.text
        if expected == 422:
            assert f'fib requires exactly 2 points, got {n_points}' in resp.text
            return
        listed = (await client.get('/chart/drawings', params={'symbol': 'AAPL'})).json()
        assert [(d['kind'], d['points']) for d in listed] == [('fib', payload['points'])]


# The frontend's isSavableDrawing reads the same file, so the two cannot drift apart.
_VALIDATION_CASES = json.loads(
    (Path(__file__).parent / 'fixtures' / 'drawing_validation.json').read_text()
)


@pytest.mark.asyncio
@pytest.mark.parametrize('case', _VALIDATION_CASES, ids=lambda c: c['name'])
async def test_validator_on_shared_fixtures(case):
    app = await _make_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        resp = await client.post('/chart/drawings', json=case['drawing'])
        assert resp.status_code == (200 if case['accepted'] else 422), resp.text
        if case['accepted']:
            listed = (await client.get('/chart/drawings', params={'symbol': 'AAPL'})).json()
            assert [(d['kind'], d['points'], d['text']) for d in listed] == [
                (case['drawing']['kind'], case['drawing']['points'], case['drawing']['text'])
            ]


# ── Lock (#1035) ─────────────────────────────────────────────────────────────

_LOCKABLE = {
    'id': 'lk', 'symbol': 'AAPL', 'interval': '1D', 'kind': 'hline',
    'points': [{'time': 0, 'price': 150.0}], 'color': '#fff', 'width': 1,
    'createdAt': '2026-12-24T00:00:00Z',
}


@pytest.mark.asyncio
async def test_upsert_without_locked_keeps_the_stored_lock():
    app = await _make_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        async def stored():
            return (await client.get('/chart/drawings', params={'symbol': 'AAPL'})).json()[0]

        await client.post('/chart/drawings', json={**_LOCKABLE, 'locked': True})
        assert (await stored())['locked'] is True

        # An older client does not send `locked`; null means the same.
        for body in ({**_LOCKABLE, 'color': '#f00'}, {**_LOCKABLE, 'locked': None}):
            resp = await client.post('/chart/drawings', json=body)
            assert resp.json()['locked'] is True
            assert (await stored())['locked'] is True

        await client.post('/chart/drawings', json={**_LOCKABLE, 'locked': False})
        assert (await stored())['locked'] is False


@pytest.mark.asyncio
async def test_a_new_drawing_without_locked_is_unlocked():
    app = await _make_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        resp = await client.post('/chart/drawings', json=_LOCKABLE)
        assert resp.json()['locked'] is False
        assert (await client.get('/chart/drawings')).json()[0]['locked'] is False
