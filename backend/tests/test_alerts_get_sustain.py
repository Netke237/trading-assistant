"""ALERTS-GET-SUSTAIN: GET /api/alerts honours alert_delivery.positionSustainMinutes.

The monitor passes the configured sustain delay to generate_alerts; the GET used
to pass none, so a dashboard or phone read recorded (history row, target stamp)
a momentary touch the monitor would ignore.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
import yaml
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import Base
from app.models.portfolio import PortfolioPositionModel
from app.models.position_alert import PositionAlertHistoryModel
from app.services import alert_episodes
from app.services.alert_generator import generate_alerts

OPTION = "AAPL|190|2099-05-16|C"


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


@pytest.fixture
def sustain(tmp_path, monkeypatch):
    """Point the GET's settings read at a temporary file with this delay."""
    def _set(minutes: int) -> None:
        path = tmp_path / "settings.yaml"
        path.write_text(yaml.safe_dump({"alert_delivery": {"positionSustainMinutes": minutes}}))
        monkeypatch.setattr(alert_episodes, "_SETTINGS_PATH", path)
    return _set


def _position(**overrides) -> PortfolioPositionModel:
    base = dict(
        rec_id="REC-SUSTAIN", symbol="AAPL", contract=OPTION, direction="Bullish",
        entry_price=5.0, qty=1, entry_date="2026-12-01", stop=180.0,
        targets=[{"stock_price": 200.0}], dte_total=30, entry_stock_price=190.0,
        alert_state={},
    )
    base.update(overrides)
    return PortfolioPositionModel(**base)


def _ago(minutes: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


@contextmanager
def _quotes(stock: float, option: float | None):
    quote = None if option is None else {"price": option}
    with patch("app.routers.alerts.fetch_quotes", return_value={"AAPL": {"last": stock}}), \
         patch("app.routers.alerts.fetch_contract_quote_async", new=AsyncMock(return_value=quote)):
        yield


async def _add(db, **overrides) -> None:
    db.add(_position(**overrides))
    await db.commit()


async def _get(client, stock: float, option: float | None = 5.0) -> set[str]:
    with _quotes(stock, option):
        resp = await client.get("/api/alerts")
    assert resp.status_code == 200
    return {a["alertType"] for a in resp.json()}


async def _stored(db) -> PortfolioPositionModel:
    return (await db.execute(
        select(PortfolioPositionModel).execution_options(populate_existing=True)
    )).scalar_one()


async def _history(db) -> list[str]:
    rows = (await db.execute(select(PositionAlertHistoryModel.alert_type))).scalars().all()
    return sorted(rows)


TOUCHES = [
    (205.0, 5.0, "TP_HIT"),
    (175.0, 5.0, "STOP_REACHED"),
    (182.0, 5.0, "STRUCTURAL_STOP_BREACHED"),
    (190.0, 1.0, "PREMIUM_STOP"),
]
# Stop levels: 182.0 is past the structural stop (185) and not past the hard stop.
LEVELS = dict(stop=180.0, structural_stop=185.0)


@pytest.mark.asyncio
@pytest.mark.parametrize("stock,option,alert_type", TOUCHES)
async def test_momentary_touch_is_not_returned_or_recorded(
        client, db_session, sustain, stock, option, alert_type):
    sustain(5)
    await _add(db_session, **LEVELS)

    assert alert_type not in await _get(client, stock, option)

    pos = await _stored(db_session)
    assert alert_type not in await _history(db_session)
    if alert_type == "TP_HIT":
        assert pos.target_first_hit_at is None
    assert pos.alert_state == {}  # a read starts no clock


@pytest.mark.asyncio
@pytest.mark.parametrize("stock,option,alert_type", TOUCHES)
async def test_condition_the_monitor_has_tracked_for_the_delay_is_returned(
        client, db_session, sustain, stock, option, alert_type):
    sustain(5)
    clock = {alert_type: _ago(6)}
    await _add(db_session, alert_state=dict(clock), **LEVELS)

    assert alert_type in await _get(client, stock, option)

    pos = await _stored(db_session)
    assert alert_type in await _history(db_session)
    assert (pos.target_first_hit_at is not None) is (alert_type == "TP_HIT")
    assert pos.alert_state == clock


@pytest.mark.asyncio
@pytest.mark.parametrize("entry", ["young", "not-a-timestamp"])
async def test_young_or_unreadable_clock_does_not_fire_and_is_left_alone(
        client, db_session, sustain, entry):
    sustain(30)
    clock = {"STOP_REACHED": _ago(6) if entry == "young" else entry}
    await _add(db_session, alert_state=dict(clock))

    assert await _get(client, 175.0) == set()

    assert await _history(db_session) == []
    assert (await _stored(db_session)).alert_state == clock


@pytest.mark.asyncio
@pytest.mark.parametrize("stock,option", [
    (190.0, 5.0),    # recovered
    (190.0, None),   # no option quote
    (190.0, 0.0),    # option quote rounded to zero
])
async def test_a_read_never_resets_the_monitors_clock(
        client, db_session, sustain, stock, option):
    sustain(5)
    clock = {"STOP_REACHED": _ago(6), "PREMIUM_STOP": _ago(6)}
    await _add(db_session, alert_state=dict(clock))

    assert await _get(client, stock, option) == set()

    assert (await _stored(db_session)).alert_state == clock


@pytest.mark.asyncio
async def test_a_muted_type_still_loses_its_clock(client, db_session, sustain):
    sustain(5)
    await _add(db_session, alert_state={"STOP_REACHED": _ago(6)},
               alert_overrides={"STOP_REACHED": False})

    assert await _get(client, 175.0) == set()

    assert (await _stored(db_session)).alert_state == {}


@pytest.mark.asyncio
async def test_zero_delay_still_fires_on_the_first_touch(client, db_session, sustain):
    sustain(0)
    await _add(db_session)

    assert await _get(client, 205.0) == {"TP_HIT"}
    assert await _history(db_session) == ["TP_HIT"]


@pytest.mark.asyncio
@pytest.mark.parametrize("in_between,fires", [
    # The monitor wrote an elapsed clock after this session loaded the row.
    ({"STOP_REACHED"}, True),
    # The monitor saw a recovery and cleared it: a stale copy must not fire.
    (set(), False),
])
async def test_clock_written_after_the_rows_were_loaded_is_respected(
        tmp_path, in_between, fires):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'two.db'}")
    Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    at_load = {} if in_between else {"STOP_REACHED": _ago(60)}
    async with Session() as db:
        await _add(db, alert_state=at_load)

    try:
        async with Session() as reader:
            loaded = (await reader.execute(select(PortfolioPositionModel))).scalars().all()
            await reader.commit()  # the quote fetch happens here, outside any write
            async with Session() as writer:
                pos = (await writer.execute(select(PortfolioPositionModel))).scalar_one()
                pos.alert_state = {k: _ago(60) for k in in_between}
                await writer.commit()

            alerts = await generate_alerts(
                reader, {"AAPL": 175.0}, sustain_minutes=5, advance_clocks=False)
            await reader.commit()
        assert loaded
        assert any(a.alertType == "STOP_REACHED" for a in alerts) is fires
        async with Session() as db:
            assert set((await _stored(db)).alert_state) == in_between
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_a_read_leaves_a_null_alert_state_unwritten(client, db_session, sustain):
    sustain(5)
    await _add(db_session)
    await db_session.execute(text("UPDATE portfolio_positions SET alert_state = NULL"))
    await db_session.commit()
    db_session.expire_all()

    await _get(client, 190.0)

    raw = (await db_session.execute(
        text("SELECT alert_state FROM portfolio_positions"))).scalar_one()
    assert raw is None


@pytest.fixture
def monitor(db_session, sustain, monkeypatch):
    """The real monitor tick against the test session, with its I/O stubbed."""
    from app.services import portfolio_alert_monitor as mon

    class _Session:
        async def __aenter__(self):
            return db_session

        async def __aexit__(self, *exc):
            return False

    io = {"stock": 190.0, "fetches": 0, "notified": [], "broadcast": []}

    def _fetch(symbols):
        io["fetches"] += 1
        return {"AAPL": {"last": io["stock"]}}

    async def _notify(*args, **kwargs):
        io["notified"].append(args)

    async def _broadcast(items):
        io["broadcast"].extend(items)

    def _configure(minutes: int, master: bool = True) -> None:
        sustain(minutes)
        path = alert_episodes._SETTINGS_PATH
        path.write_text(yaml.safe_dump({"alert_delivery": {
            "positionSustainMinutes": minutes, "masterEnabled": master}}))
        monkeypatch.setattr(mon, "_SETTINGS_PATH", path)

    monkeypatch.setattr(mon, "AsyncSessionLocal", _Session)
    monkeypatch.setattr(mon, "compute_overall_regime", lambda: "PASS")
    monkeypatch.setattr(mon, "prune_position_alert_history", AsyncMock())
    monkeypatch.setattr(mon, "_maybe_send_daily_summary", AsyncMock())
    monkeypatch.setattr(mon, "notify_alert", _notify)
    monkeypatch.setattr(mon.alert_service, "broadcast", _broadcast)
    monkeypatch.setattr(mon, "forget_alerts", lambda rec_ids: True)
    monkeypatch.setattr("app.services.history_cleanup.prune_old_history", AsyncMock())
    monkeypatch.setattr("app.services.notifications.sent_log.prune_sent_log", lambda days: None)
    monkeypatch.setattr("app.data.market.fetch_quotes", _fetch)
    monkeypatch.setattr("app.data.market.fetch_contract_quote_async", AsyncMock(return_value=None))
    io["configure"] = _configure
    io["run"] = mon._run_once
    io["module"] = mon
    return io


@pytest.mark.asyncio
async def test_monitor_and_get_pass_the_same_configured_delay(
        client, db_session, monitor, monkeypatch):
    monitor["configure"](7)
    seen: list[tuple] = []

    async def _spy(db, prices, option_prices=None, sustain_minutes=0, **kwargs):
        seen.append((sustain_minutes, kwargs))
        return []

    await _add(db_session)
    monkeypatch.setattr("app.routers.alerts.generate_alerts", _spy)
    monkeypatch.setattr(monitor["module"], "generate_alerts", _spy)
    await _get(client, 190.0)
    await monitor["run"]()

    assert seen == [(7, {"advance_clocks": False}), (7, {})]


@pytest.mark.asyncio
async def test_delivery_off_keeps_the_clocks_and_records_nothing(
        client, db_session, monitor, monkeypatch):
    monitor["configure"](5, master=False)
    audit: list = []
    monkeypatch.setattr("app.services.alert_generator.log_event",
                        lambda *a, **k: audit.append(a))
    await _add(db_session, targets=[{"stock_price": 200.0}])
    monitor["stock"] = 205.0

    commits = AsyncMock(wraps=db_session.commit)
    monkeypatch.setattr(db_session, "commit", commits)
    await monitor["run"]()  # starts the clock
    assert commits.await_count == 1
    pos = await _stored(db_session)
    assert set(pos.alert_state) == {"TP_HIT"}

    pos.alert_state = {"TP_HIT": _ago(6)}
    await db_session.commit()
    await monitor["run"]()  # elapsed: still nothing recorded or sent

    assert await _history(db_session) == []
    assert (await _stored(db_session)).target_first_hit_at is None
    assert audit == [] and monitor["notified"] == [] and monitor["broadcast"] == []
    assert await _get(client, 205.0) == {"TP_HIT"}

    monitor["stock"] = 190.0
    await monitor["run"]()  # recovery resets the clock
    assert (await _stored(db_session)).alert_state == {}


@pytest.mark.asyncio
async def test_delivery_off_with_no_delay_fetches_nothing(db_session, monitor):
    monitor["configure"](0, master=False)
    await _add(db_session)

    await monitor["run"]()

    assert monitor["fetches"] == 0


@pytest.mark.asyncio
async def test_delivery_off_sampling_failure_is_swallowed(db_session, monitor, monkeypatch):
    monitor["configure"](5, master=False)
    await _add(db_session)

    def _boom(symbols):
        raise RuntimeError("quotes down")

    monkeypatch.setattr("app.data.market.fetch_quotes", _boom)
    await monitor["run"]()
