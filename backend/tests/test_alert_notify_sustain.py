"""ALERT-NOTIFY-SUSTAIN: POST /api/alerts/notify honours positionSustainMinutes.

The browser engine applies no sustain delay and POSTs each new fire, so a
momentary touch was recorded (history row, target stamp) and notified even
though the monitor and GET /api/alerts would ignore it.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
import yaml
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import Base
from app.models.portfolio import PortfolioPositionModel
from app.models.position_alert import PositionAlertHistoryModel
from app.services import alert_episodes
from app.services.alert_generator import generate_alerts

SUSTAINED = ["TP_HIT", "STOP_REACHED", "STRUCTURAL_STOP_BREACHED", "PREMIUM_STOP"]


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with Session() as session:
        yield session
    await engine.dispose()


@pytest_asyncio.fixture
async def client(db_session):
    from app.database import get_db
    from app.main import app

    async def _override():
        yield db_session

    app.dependency_overrides[get_db] = _override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def sustain(tmp_path, monkeypatch):
    """Point the settings read at a temporary file; no delay until set."""
    path = tmp_path / "settings.yaml"
    monkeypatch.setattr(alert_episodes, "_SETTINGS_PATH", path)

    def _set(minutes: int) -> None:
        path.write_text(yaml.safe_dump({"alert_delivery": {"positionSustainMinutes": minutes}}))

    return _set


def _ago(minutes: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


async def _add(db, **overrides) -> None:
    base = dict(
        rec_id="REC-SUSTAIN", symbol="AAPL", contract="AAPL|190|2099-05-16|C",
        direction="Bullish", entry_price=5.0, qty=1, entry_date="2026-12-01",
        stop=180.0, structural_stop=185.0, targets=[{"stock_price": 200.0}],
        dte_total=30, alert_state={},
    )
    base.update(overrides)
    db.add(PortfolioPositionModel(**base))
    await db.commit()


async def _notify(client, alert_type: str, **extra):
    with patch("app.routers.alerts.notify_alert", new=AsyncMock(return_value=True)) as m:
        resp = await client.post("/api/alerts/notify", json={
            "symbol": "AAPL", "alertType": alert_type, "reason": "x",
            "recId": "REC-SUSTAIN", **extra,
        })
    assert resp.status_code == 200
    return resp.json(), m


async def _stored(db) -> PortfolioPositionModel:
    return (await db.execute(
        select(PortfolioPositionModel).execution_options(populate_existing=True)
    )).scalar_one()


async def _history(db) -> list[tuple[str, str]]:
    rows = await db.execute(select(
        PositionAlertHistoryModel.alert_type, PositionAlertHistoryModel.source))
    return [tuple(r) for r in rows.all()]


async def _assert_dropped(db, client, alert_type: str, clock: dict) -> None:
    body, notify = await _notify(client, alert_type)
    assert body == {"sent": False, "reason": "not_sustained"}
    notify.assert_not_called()
    assert await _history(db) == []
    pos = await _stored(db)
    assert pos.target_first_hit_at is None
    assert pos.alert_state == clock  # the POST neither starts nor resets a clock


async def _assert_accepted(db, client, alert_type: str, clock: dict) -> None:
    body, notify = await _notify(client, alert_type)
    assert body == {"sent": True}
    notify.assert_called_once()
    assert await _history(db) == [(alert_type, "frontend")]
    pos = await _stored(db)
    assert (pos.target_first_hit_at is not None) is (alert_type == "TP_HIT")
    assert pos.alert_state == clock


@pytest.mark.asyncio
@pytest.mark.parametrize("alert_type", SUSTAINED)
async def test_momentary_touch_is_not_recorded_or_notified(client, db_session, sustain, alert_type):
    sustain(5)
    await _add(db_session)
    await _assert_dropped(db_session, client, alert_type, {})


@pytest.mark.asyncio
@pytest.mark.parametrize("alert_type", SUSTAINED)
async def test_young_clock_is_not_enough(client, db_session, sustain, alert_type):
    sustain(5)
    clock = {alert_type: _ago(4)}
    await _add(db_session, alert_state=dict(clock))
    await _assert_dropped(db_session, client, alert_type, clock)


@pytest.mark.asyncio
@pytest.mark.parametrize("alert_type", SUSTAINED)
async def test_elapsed_clock_is_recorded_and_notified(client, db_session, sustain, alert_type):
    sustain(5)
    clock = {alert_type: _ago(6)}
    await _add(db_session, alert_state=dict(clock))
    await _assert_accepted(db_session, client, alert_type, clock)


@pytest.mark.asyncio
async def test_another_types_clock_does_not_count(client, db_session, sustain):
    sustain(5)
    clock = {"STOP_REACHED": _ago(60)}
    await _add(db_session, alert_state=dict(clock))
    await _assert_dropped(db_session, client, "TP_HIT", clock)


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["not-a-date", "2020-01-01T00:00:00", 12345])
async def test_unreadable_clock_does_not_count(client, db_session, sustain, bad):
    sustain(5)
    clock = {"STOP_REACHED": bad}
    await _add(db_session, alert_state=dict(clock))
    await _assert_dropped(db_session, client, "STOP_REACHED", clock)


@pytest.mark.asyncio
@pytest.mark.parametrize("alert_type", SUSTAINED)
async def test_no_delay_records_at_once(client, db_session, sustain, alert_type):
    sustain(0)
    await _add(db_session)
    await _assert_accepted(db_session, client, alert_type, {})


@pytest.mark.asyncio
@pytest.mark.parametrize("alert_type", ["TIME_STOP", "EVENT_RISK"])
async def test_types_without_a_sustain_clock_are_not_delayed(client, db_session, sustain, alert_type):
    sustain(5)
    await _add(db_session)
    await _assert_accepted(db_session, client, alert_type, {})


@pytest.mark.asyncio
async def test_unknown_position_still_reports_position_not_found(client, sustain):
    sustain(5)
    body, notify = await _notify(client, "STOP_REACHED")
    assert body == {"sent": False, "reason": "position_not_found"}
    notify.assert_not_called()


@pytest.mark.asyncio
async def test_short_stock_premium_stop_waits_for_the_clock(client, db_session, sustain):
    sustain(5)
    await _add(db_session, contract="AAPL|STOCK", direction="Bearish", stop=None,
               structural_stop=None, targets=[])
    body, notify = await _notify(client, "PREMIUM_STOP", stopSide="short-stock")
    assert body["reason"] == "not_sustained"
    notify.assert_not_called()


@pytest.mark.asyncio
async def test_monitor_clock_then_browser_post(client, db_session, sustain):
    """The clock the monitor itself starts is the one the POST is judged on."""
    sustain(5)
    await _add(db_session, structural_stop=None, targets=[])

    # Monitor sees the breach for the first time: a clock, nothing else.
    assert await generate_alerts(db_session, {"AAPL": 175.0}, None, 5, record=False) == []
    await db_session.commit()
    body, _ = await _notify(client, "STOP_REACHED")
    assert body["reason"] == "not_sustained"

    # The same clock, six minutes older.
    pos = await _stored(db_session)
    pos.alert_state = {"STOP_REACHED": _ago(6)}
    await db_session.commit()
    body, _ = await _notify(client, "STOP_REACHED")
    assert body == {"sent": True}

    # Price recovers: the monitor drops the clock and the POST waits again.
    await generate_alerts(db_session, {"AAPL": 190.0}, None, 5, record=False)
    await db_session.commit()
    body, _ = await _notify(client, "STOP_REACHED")
    assert body["reason"] == "not_sustained"


@pytest.mark.asyncio
async def test_monitor_does_not_restart_a_young_clock(db_session):
    """Restarting it on every tick would mean no clock ever elapses."""
    clock = {"STOP_REACHED": _ago(4)}
    await _add(db_session, structural_stop=None, targets=[], alert_state=dict(clock))
    assert await generate_alerts(db_session, {"AAPL": 175.0}, None, 5, record=False) == []
    await db_session.commit()
    assert (await _stored(db_session)).alert_state == clock
