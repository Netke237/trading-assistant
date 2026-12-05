"""
WS-39 alert engine tests.

Tests the real portfolio-based alert generation (5 alert types),
deduplication logic (frontend), conflict suppression, and recId propagation.
"""
from __future__ import annotations

import pytest
import pytest_asyncio
from datetime import date, timedelta
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from httpx import AsyncClient, ASGITransport

from unittest.mock import patch

from app.database import Base
from app.models.portfolio import PortfolioPositionModel

TEST_DB_URL = "sqlite+aiosqlite:///:memory:"

test_engine = create_async_engine(TEST_DB_URL, echo=False)
TestSessionLocal = async_sessionmaker(
    test_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)


@pytest_asyncio.fixture(scope="function", autouse=True)
async def setup_db():
    from app.models import portfolio, watchlist, audit_event, position_alert  # noqa: F401
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest.fixture(autouse=True)
def _no_real_sustain_setting(tmp_path, monkeypatch):
    """GET /api/alerts reads positionSustainMinutes from settings.yaml; never
    the developer's real file."""
    from app.services import alert_episodes
    monkeypatch.setattr(alert_episodes, "_SETTINGS_PATH", tmp_path / "no-settings.yaml")


@pytest_asyncio.fixture
async def db_session():
    async with TestSessionLocal() as session:
        yield session


@pytest_asyncio.fixture
async def client(db_session):
    from app.main import app
    from app.database import get_db

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


async def _insert_position(db: AsyncSession, **overrides) -> PortfolioPositionModel:
    defaults = {
        "rec_id": "REC-TEST-001",
        "symbol": "AAPL",
        "contract": "AAPL|190|2026-05-16|C",
        "direction": "Bullish",
        "entry_price": 4.50,
        "qty": 2,
        "entry_date": "2026-04-08",
        "stop": 178.00,
        "targets": [{"stockPrice": 198.0, "stock_price": 198.0}],
        "dte_total": 43,
    }
    defaults.update(overrides)
    pos = PortfolioPositionModel(**defaults)
    db.add(pos)
    await db.commit()
    await db.refresh(pos)
    return pos


# ── Test 1: TP_HIT when current_price >= first target stockPrice ──────────────

@pytest.mark.asyncio
async def test_tp_hit_fires(db_session):
    from app.services.alert_generator import generate_alerts
    await _insert_position(db_session, symbol="AAPL", targets=[{"stockPrice": 190.0, "stock_price": 190.0}])
    prices = {"AAPL": 195.0}
    alerts = await generate_alerts(db_session, prices)
    tp_alerts = [a for a in alerts if a.alertType == "TP_HIT"]
    assert len(tp_alerts) == 1
    assert tp_alerts[0].symbol == "AAPL"
    assert tp_alerts[0].kind == "Action"
    assert "Target reached" in tp_alerts[0].reason


# ── Test 1b: a negative resolved_tp_price falls back to the ladder target,
# it does not make TP_HIT fire on every tick (round-8 audit finding) ──────────

@pytest.mark.asyncio
async def test_tp_hit_ignores_negative_resolved_tp_price_and_falls_back_to_ladder(db_session):
    """A stray negative resolved_tp_price (bypassing the PATCH-boundary floor,
    e.g. a pre-fix row) must not make `price >= resolved_tp_price` trivially
    true on every check for a Bullish position — it should be treated as
    unset and fall back to the ladder target, exactly like 0 already does."""
    from app.services.alert_generator import generate_alerts
    await _insert_position(
        db_session, symbol="AAPL",
        targets=[{"stockPrice": 500.0, "stock_price": 500.0}],  # ladder target NOT hit
        resolved_tp_price=-50.0,
    )
    prices = {"AAPL": 195.0}  # would trivially satisfy `>= -50` if unguarded
    alerts = await generate_alerts(db_session, prices)
    tp_alerts = [a for a in alerts if a.alertType == "TP_HIT"]
    assert len(tp_alerts) == 0


@pytest.mark.asyncio
async def test_tp_hit_from_ladder_fallback_does_not_mislabel_the_tp_method(db_session):
    """Round-9 audit finding: the firing condition correctly falls back to the
    ladder target when resolved_tp_price is negative (guarded with `> 0`), but
    the method-label code re-tested `pos.resolved_tp_price` with plain
    truthiness (-50.0 is truthy in Python) — so a ladder-sourced fire got
    mislabeled with the exit-plan method name that did NOT actually supply
    the price it fired against. The reason text must stay unlabelled here,
    exactly as it would for a genuinely unset resolved_tp_price."""
    from app.services.alert_generator import generate_alerts
    await _insert_position(
        db_session, symbol="AAPL",
        targets=[{"stockPrice": 500.0, "stock_price": 500.0}],  # ladder target IS hit below
        resolved_tp_price=-50.0,  # stray negative -- must not label the fire
        active_tp_method="exit_plan_2r",
    )
    prices = {"AAPL": 501.0}  # hits the ladder target, not the (unset) resolved price
    alerts = await generate_alerts(db_session, prices)
    tp_alerts = [a for a in alerts if a.alertType == "TP_HIT"]
    assert len(tp_alerts) == 1
    assert "2R exit plan" not in tp_alerts[0].reason


# ── Test 2: STOP_REACHED when current_price <= stop ────────────────────────────

@pytest.mark.asyncio
async def test_stop_reached_fires(db_session):
    from app.services.alert_generator import generate_alerts
    await _insert_position(db_session, symbol="AAPL", stop=180.0)
    prices = {"AAPL": 175.0}
    alerts = await generate_alerts(db_session, prices)
    stop_alerts = [a for a in alerts if a.alertType == "STOP_REACHED"]
    assert len(stop_alerts) == 1
    assert stop_alerts[0].kind == "Critical"
    assert "Stop breached" in stop_alerts[0].reason


# ── Test 2b: STRUCTURAL_STOP_BREACHED when current_price <= structural_stop ────

@pytest.mark.asyncio
async def test_structural_stop_breached_fires(db_session):
    from app.services.alert_generator import generate_alerts
    await _insert_position(db_session, symbol="AAPL", structural_stop=182.0)
    prices = {"AAPL": 181.0}
    alerts = await generate_alerts(db_session, prices)
    structural_alerts = [a for a in alerts if a.alertType == "STRUCTURAL_STOP_BREACHED"]
    assert len(structural_alerts) == 1
    assert structural_alerts[0].kind == "Critical"
    assert "Structural level breached" in structural_alerts[0].reason


# ── Test 2c: STRUCTURAL_STOP_BREACHED does not fire when unset (optional field) ─

@pytest.mark.asyncio
async def test_structural_stop_breached_absent_when_unset(db_session):
    from app.services.alert_generator import generate_alerts
    # structural_stop left at its default (None) -- position never ran "Check structure".
    await _insert_position(db_session, symbol="AAPL", stop=180.0)
    prices = {"AAPL": 100.0}   # far below every plausible stop -- would fire if the guard were missing
    alerts = await generate_alerts(db_session, prices)
    assert not [a for a in alerts if a.alertType == "STRUCTURAL_STOP_BREACHED"]


# ── Test 2d: Short stock STRUCTURAL_STOP_BREACHED fires on price rise, not fall ─

@pytest.mark.asyncio
async def test_short_stock_structural_stop_triggers_on_price_rise(db_session):
    """Mirrors test_short_stock_stop_triggers_on_price_rise for STOP_REACHED:
    a short (Bearish) position's structural stop must trigger when price rises
    above it, not below."""
    from app.services.alert_generator import generate_alerts
    await _insert_position(
        db_session, symbol="XYZ", contract="XYZ|STOCK", direction="Bearish",
        stop=None, structural_stop=105.0, targets=[],
    )

    # Price rose above the short's structural stop (105) -> must alert.
    alerts = await generate_alerts(db_session, current_prices={"XYZ": 106.0})
    structural_alerts = [a for a in alerts if a.alertType == "STRUCTURAL_STOP_BREACHED"]
    assert len(structural_alerts) == 1
    assert structural_alerts[0].symbol == "XYZ"
    assert "above" in structural_alerts[0].reason

    # Price still below it -> must not alert.
    alerts = await generate_alerts(db_session, current_prices={"XYZ": 104.0})
    assert not [a for a in alerts if a.alertType == "STRUCTURAL_STOP_BREACHED"]


# ── Test 3: PREMIUM_STOP when option has lost >= 60% of entry premium ──────────

@pytest.mark.asyncio
async def test_premium_stop_fires(db_session):
    from app.services.alert_generator import generate_alerts
    await _insert_position(db_session, symbol="AAPL", entry_price=5.0)
    prices = {"AAPL": 180.0}
    opt_prices = {"AAPL|190|2026-05-16|C": 1.5}  # 1.5 <= 5.0 * (1 - 0.60) = 2.0 -- lost 70%
    alerts = await generate_alerts(db_session, prices, opt_prices)
    prem_alerts = [a for a in alerts if a.alertType == "PREMIUM_STOP"]
    assert len(prem_alerts) == 1
    assert prem_alerts[0].kind == "Critical"
    assert "Premium stop" in prem_alerts[0].reason


# ── Test 3b: PREMIUM_STOP does NOT fire on a 50% loss (regression guard) ───────
# A price in (entry*(1-pct), entry*pct] -- i.e. a real loss, but short of the
# configured premium_stop_pct -- is the only band that distinguishes the
# correct "opt_price <= entry*(1-pct)" threshold from the inverted
# "opt_price <= entry*pct" bug this test was written to catch: any price that
# fires under the correct formula also fires under the buggy one (the buggy
# threshold is always the larger of the two), so a "does it fire" test alone
# can never prove the formula's direction -- only a "does it NOT fire yet"
# test in this band can.

@pytest.mark.asyncio
async def test_premium_stop_does_not_fire_before_threshold(db_session):
    from app.services.alert_generator import generate_alerts
    await _insert_position(
        db_session, symbol="MSFT", contract="MSFT|400|2026-05-16|C", entry_price=5.0,
        stop=None, targets=[],  # isolate PREMIUM_STOP -- default stop/targets are AAPL-scale
        # and would otherwise fire an unrelated, unasserted TP_HIT against prices["MSFT"].
    )
    prices = {"MSFT": 300.0}
    # 2.5 = a 50% loss -- short of the 60% stop. Correct threshold is
    # 5.0 * (1 - 0.60) = 2.0, so 2.5 must NOT fire. The old inverted formula
    # (5.0 * 0.60 = 3.0) would have wrongly fired here.
    opt_prices = {"MSFT|400|2026-05-16|C": 2.5}
    alerts = await generate_alerts(db_session, prices, opt_prices)
    prem_alerts = [a for a in alerts if a.alertType == "PREMIUM_STOP"]
    assert len(prem_alerts) == 0


# ── Test 3c: PREMIUM_STOP on a stock position says "stock", not "option" ───────
# Round-6 re-audit finding: the reason string was hardcoded to "option at $X.XX"
# regardless of contract shape, unlike the frontend's alertFiresAgainst (which
# already branches on `position.contract.endsWith('|STOCK')`). A stock position
# breaching its premium stop must not claim the user holds an option.

@pytest.mark.asyncio
async def test_premium_stop_stock_position_says_stock_not_option(db_session):
    from app.services.alert_generator import generate_alerts
    await _insert_position(
        db_session, symbol="XYZ", contract="XYZ|STOCK", entry_price=100.0,
        stop=None, targets=[],
    )
    prices = {"XYZ": 90.0}
    opt_prices = {"XYZ|STOCK": 35.0}  # 35 <= 100 * (1 - 0.60) = 40 -- lost 65%
    alerts = await generate_alerts(db_session, prices, opt_prices)
    prem_alerts = [a for a in alerts if a.alertType == "PREMIUM_STOP"]
    assert len(prem_alerts) == 1
    assert "stock at $35.00" in prem_alerts[0].reason
    assert "option" not in prem_alerts[0].reason


# ── Test 4: Backend produces distinct alert types (dedup is frontend logic) ─

@pytest.mark.asyncio
async def test_same_recId_produces_distinct_alert_types(db_session):
    from app.services.alert_generator import generate_alerts
    # AAPL: price below stop → STOP_REACHED only
    await _insert_position(
        db_session,
        symbol="AAPL",
        stop=200.0,
        contract="AAPL|190|2028-01-01|C",
        targets=[],
    )
    # MSFT: price above target → TP_HIT only
    await _insert_position(
        db_session,
        rec_id="REC-MSFT-001",
        symbol="MSFT",
        contract="MSFT|420|2028-01-01|C",
        targets=[{"stockPrice": 400.0, "stock_price": 400.0}],
        stop=380.0,
    )
    prices = {"AAPL": 175.0, "MSFT": 450.0}
    alerts = await generate_alerts(db_session, prices)
    alert_types = {a.alertType for a in alerts}
    assert "STOP_REACHED" in alert_types
    assert "TP_HIT" in alert_types


# ── Test 5: Alert carries correct recId field ──────────────────────────────────

@pytest.mark.asyncio
async def test_alert_carries_rec_id(db_session):
    from app.services.alert_generator import generate_alerts
    await _insert_position(db_session, rec_id="REC-XYZ-999", symbol="MSFT", targets=[{"stockPrice": 450.0, "stock_price": 450.0}])
    prices = {"MSFT": 460.0}
    alerts = await generate_alerts(db_session, prices)
    assert len(alerts) >= 1
    assert alerts[0].recId == "REC-XYZ-999"


# ── Test 6: TIME_STOP fires when days_to_expiry <= 3 (bug fix: parse from contract) ─

@pytest.mark.asyncio
async def test_time_stop_fires_for_near_expiry(db_session):
    from app.services.alert_generator import generate_alerts
    near_expiry = (date.today() + timedelta(days=2)).isoformat()
    contract = f"NVDA|920|{near_expiry}|C"
    await _insert_position(db_session, symbol="NVDA", contract=contract, targets=[])
    prices = {"NVDA": 900.0}
    alerts = await generate_alerts(db_session, prices)
    ts_alerts = [a for a in alerts if a.alertType == "TIME_STOP"]
    assert len(ts_alerts) == 1
    assert "Time stop" in ts_alerts[0].reason


# ── Test 7: TIME_STOP does NOT fire when days_to_expiry > 3 ─────────────────────

@pytest.mark.asyncio
async def test_time_stop_does_not_fire_for_distant_expiry(db_session):
    from app.services.alert_generator import generate_alerts
    far_expiry = (date.today() + timedelta(days=30)).isoformat()
    contract = f"NVDA|920|{far_expiry}|C"
    await _insert_position(db_session, symbol="NVDA", contract=contract, targets=[])
    prices = {"NVDA": 900.0}
    alerts = await generate_alerts(db_session, prices)
    ts_alerts = [a for a in alerts if a.alertType == "TIME_STOP"]
    assert len(ts_alerts) == 0


# ── Test 8: Short stock STOP_REACHED fires on price rise, not fall (Critical #5) ─

@pytest.mark.asyncio
async def test_short_stock_stop_triggers_on_price_rise(db_session):
    """A short (Bearish direction) stock position's stop must trigger when price
    rises above the stop, not below it (Critical finding #5, 2026-07-15 audit)."""
    from app.services.alert_generator import generate_alerts
    await _insert_position(
        db_session, symbol="XYZ", contract="XYZ|STOCK", direction="Bearish",
        stop=105.0, targets=[],
    )

    # Price rose above the short's stop (105) -> must alert STOP_REACHED.
    alerts = await generate_alerts(db_session, current_prices={"XYZ": 106.0})
    stop_alerts = [a for a in alerts if a.alertType == "STOP_REACHED"]
    assert len(stop_alerts) == 1
    assert stop_alerts[0].symbol == "XYZ"


@pytest.mark.asyncio
async def test_short_stock_stop_message_says_above_not_below(db_session):
    """A short (Bearish) position's STOP_REACHED message must say the price is
    above the stop, not below — the hardcoded 'below' text predates the fix
    that made short-stock stops actually fire (2026-07-15 audit pass)."""
    from app.services.alert_generator import generate_alerts
    await _insert_position(
        db_session, symbol="XYZ", contract="XYZ|STOCK", direction="Bearish",
        stop=105.0, targets=[],
    )
    alerts = await generate_alerts(db_session, current_prices={"XYZ": 106.0})
    stop_alerts = [a for a in alerts if a.alertType == "STOP_REACHED"]
    assert len(stop_alerts) == 1
    assert "above" in stop_alerts[0].reason
    assert "below" not in stop_alerts[0].reason


@pytest.mark.asyncio
async def test_long_stock_stop_message_still_says_below(db_session):
    """A long (Bullish) position's STOP_REACHED message must keep saying
    'below' — this is the pre-existing, correct behavior for longs."""
    from app.services.alert_generator import generate_alerts
    await _insert_position(
        db_session, symbol="ABC", contract="ABC|STOCK", direction="Bullish",
        stop=105.0, targets=[],
    )
    alerts = await generate_alerts(db_session, current_prices={"ABC": 104.0})
    stop_alerts = [a for a in alerts if a.alertType == "STOP_REACHED"]
    assert len(stop_alerts) == 1
    assert "below" in stop_alerts[0].reason


@pytest.mark.asyncio
async def test_short_stock_target_triggers_on_price_fall(db_session):
    """A short (Bearish direction) stock position's target must trigger when price
    falls to/below the target, not above it (same root cause as the STOP_REACHED
    fix, Critical finding #5, 2026-07-15 audit)."""
    from app.services.alert_generator import generate_alerts
    await _insert_position(
        db_session, symbol="XYZ", contract="XYZ|STOCK", direction="Bearish",
        stop=120.0, targets=[{"stockPrice": 95.0, "stock_price": 95.0}],
    )

    # Price fell to the short's target (95) -> must alert TP_HIT.
    alerts = await generate_alerts(db_session, current_prices={"XYZ": 94.0})
    tp_alerts = [a for a in alerts if a.alertType == "TP_HIT"]
    assert len(tp_alerts) == 1
    assert tp_alerts[0].symbol == "XYZ"

# ── Test: STOP_REACHED message includes the triggering price, not just stop ──

@pytest.mark.asyncio
async def test_stop_reached_reason_includes_triggering_price(db_session):
    from app.services.alert_generator import generate_alerts
    await _insert_position(db_session, symbol="AAPL", stop=180.0)
    prices = {"AAPL": 175.0}
    alerts = await generate_alerts(db_session, prices)
    stop_alerts = [a for a in alerts if a.alertType == "STOP_REACHED"]
    assert "$175.00" in stop_alerts[0].reason
    assert "$180.00" in stop_alerts[0].reason


# ── Test: STOP_REACHED writes a structured audit event with price + stop ─────

@pytest.mark.asyncio
async def test_stop_reached_writes_audit_event(db_session):
    from app.services.alert_generator import generate_alerts
    await _insert_position(db_session, symbol="AAPL", stop=180.0, rec_id="REC-AUDIT-1")
    prices = {"AAPL": 175.0}
    with patch("app.services.alert_generator.log_event") as mock_log_event:
        await generate_alerts(db_session, prices)
    calls = [c for c in mock_log_event.call_args_list if c.args[0] == "alert_fired"]
    assert len(calls) == 1
    event_type, rec_id, payload = calls[0].args
    assert rec_id == "REC-AUDIT-1"
    assert payload["alertType"] == "STOP_REACHED"
    assert payload["symbol"] == "AAPL"
    assert payload["price"] == 175.0
    assert payload["stop"] == 180.0


# ── Test: TP_HIT and PREMIUM_STOP also write audit events ────────────────────

@pytest.mark.asyncio
async def test_all_alert_types_write_audit_events(db_session):
    from app.services.alert_generator import generate_alerts
    await _insert_position(
        db_session, rec_id="REC-TP", symbol="TPX", contract="TPX|1|2026-05-16|C",
        targets=[{"stockPrice": 100.0, "stock_price": 100.0}], stop=None,
    )
    await _insert_position(
        db_session, rec_id="REC-STOP", symbol="STOPX", contract="STOPX|1|2026-05-16|C",
        stop=50.0, targets=[],
    )
    await _insert_position(
        db_session, rec_id="REC-PREM", symbol="PREMX", contract="PREMX|1|2026-05-16|C",
        entry_price=5.0, stop=None, targets=[],
    )
    prices = {"TPX": 105.0, "STOPX": 45.0, "PREMX": 200.0}
    opt_prices = {"PREMX|1|2026-05-16|C": 2.0}  # 2.0 <= 5.0 * (1 - 0.60) = 2.0 -- lost exactly 60%

    with patch("app.services.alert_generator.log_event") as mock_log_event:
        await generate_alerts(db_session, prices, opt_prices)

    fired_types = {
        c.args[2]["alertType"]
        for c in mock_log_event.call_args_list
        if c.args[0] == "alert_fired"
    }
    assert fired_types == {"TP_HIT", "STOP_REACHED", "PREMIUM_STOP"}


# ── Test: GET /api/alerts actually commits its position_alert_history writes ──

@pytest.mark.asyncio
async def test_get_alerts_endpoint_commits_position_alert_history(client, db_session):
    """log_position_alert() no longer self-commits (see its docstring) — it
    writes inside a SAVEPOINT and leaves the final commit to the caller.
    get_alerts() is one of three real call paths and was the one initially
    missed when that change landed: get_db() only closes the session, never
    commits, so without get_alerts() owning an explicit commit, every write
    from a poll through this endpoint was silently discarded.

    Asserting on read-after-write via `db_session` alone would NOT catch a
    missing commit here, because this test's `client` fixture overrides
    get_db() to reuse the exact same `db_session` the test queries with —
    an uncommitted write is trivially visible to a later query on the SAME
    session/transaction regardless of whether commit() was ever called
    (this masked the original bug entirely on SQLite, since a SAVEPOINT
    release with no real outer BEGIN commits immediately there anyway,
    which asyncpg/Postgres — the deployed database — does not do). Spying
    on commit() itself, independent of read visibility, is the only way to
    actually prove the commit happens.
    """
    from unittest.mock import AsyncMock
    await _insert_position(db_session, symbol="AAPL", stop=180.0, rec_id="REC-GET-COMMIT")

    real_commit = db_session.commit
    commit_spy = AsyncMock(wraps=real_commit)
    db_session.commit = commit_spy

    # This is the first test in this file to hit the router directly (rather
    # than calling generate_alerts() in-process) — get_alerts() calls the real
    # (synchronous) fetch_quotes for live stock prices and fetch_contract_
    # quote_async for live option prices, both of which must be mocked here
    # to keep the test hermetic (no real network call).
    with patch("app.routers.alerts.fetch_quotes", return_value={"AAPL": {"last": 175.0}}), \
         patch("app.routers.alerts.fetch_contract_quote_async", new=AsyncMock(return_value=None)):
        resp = await client.get("/api/alerts")
    assert resp.status_code == 200

    assert commit_spy.await_count >= 1, "GET /api/alerts must commit its position_alert_history writes"

    db_session.commit = real_commit
    from sqlalchemy import select
    from app.models.position_alert import PositionAlertHistoryModel
    rows = (await db_session.execute(
        select(PositionAlertHistoryModel).where(PositionAlertHistoryModel.rec_id == "REC-GET-COMMIT")
    )).scalars().all()
    assert len(rows) == 1
    assert rows[0].alert_type == "STOP_REACHED"


@pytest.mark.asyncio
async def test_get_alerts_endpoint_surfaces_premium_stop(client, db_session):
    """Regression guard: GET /api/alerts previously never fetched live option
    prices at all, so current_option_prices stayed None on every call and
    PREMIUM_STOP could never fire through this endpoint — the one thing that
    feeds the Dashboard's "Latest Alert" rail. Email/Telegram delivery (via
    portfolio_alert_monitor.py's separate background job) always worked fine,
    which is what let this go unnoticed: the in-app widget silently could
    never show a PREMIUM_STOP even while the user got emailed one."""
    from unittest.mock import AsyncMock

    await _insert_position(
        db_session, symbol="AAPL", rec_id="REC-GET-PREMIUM",
        contract="AAPL|190|2026-05-16|C", entry_price=5.0,
    )

    with patch("app.routers.alerts.fetch_quotes", return_value={"AAPL": {"last": 180.0}}), \
         patch("app.routers.alerts.fetch_contract_quote_async",
               new=AsyncMock(return_value={"price": 1.5})):  # 1.5 <= 5.0*0.4 -- 70% loss
        resp = await client.get("/api/alerts")
    assert resp.status_code == 200

    fired_types = {a["alertType"] for a in resp.json()}
    assert "PREMIUM_STOP" in fired_types
