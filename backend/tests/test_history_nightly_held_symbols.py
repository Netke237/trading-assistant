"""INDEX-LISTS-AUTO-UPDATE T3 (plan 3.5): a symbol that leaves an index list keeps getting prices when
Kenneth still holds it. ``nightly_universe()`` adds every symbol with an open position, a watchlist
entry, a strategy watch or an alert rule, even when no stored Alpaca row or history-state row exists
(its bars may have come only from another provider).
"""
from __future__ import annotations

import logging
import uuid
from unittest.mock import MagicMock

import pytest
import pytest_asyncio

from app.data import universe_exclusions, universe_presets
from app.data.universe_exclusions import Exclusion
from app.models.alert import AlertRuleModel
from app.models.portfolio import PortfolioPositionModel
from app.models.watchlist import WatchlistSymbolModel
from app.services import ingestion_job as job
from app.services.strategy_watch_store import strategy_watch_store
from tests.test_history_single_provider_ingestion import env, seed_alpaca  # noqa: F401  (fixture + helper)


@pytest.fixture
def universe(monkeypatch):
    by_key = {"SP500": ["AAA", "BBB"], "NDX100": [], "DOW30": []}
    monkeypatch.setattr(universe_presets, "expand_universe", lambda keys: by_key[keys[0]])
    monkeypatch.setattr(universe_exclusions, "load_exclusions",
                        lambda *a, **k: {"XSCAN": Exclusion(symbol="XSCAN", scope="scan", reason="feed ended")})
    monkeypatch.setattr(strategy_watch_store, "list_watches", lambda: [])


@pytest_asyncio.fixture
async def tables(env):
    engine = env["factory"].kw["bind"]
    async with engine.begin() as conn:
        for model in (PortfolioPositionModel, WatchlistSymbolModel, AlertRuleModel):
            await conn.run_sync(model.__table__.create)
    return env["factory"]


async def _add(factory, *objs):
    async with factory() as db:
        db.add_all(objs)
        await db.commit()


def _position(symbol):
    n = uuid.uuid4().hex
    return PortfolioPositionModel(rec_id=n, symbol=symbol, contract=f"{symbol}-{n}", direction="Bullish",
                                  entry_price=1.0, qty=1, entry_date="2026-12-01")


def _rule(symbol):
    return AlertRuleModel(id=uuid.uuid4().hex, name="r", symbol=symbol, interval="1D", rule_json="{}",
                          created_at="2026-12-01")


@pytest.mark.asyncio
async def test_open_position_in_a_symbol_removed_from_every_list_stays_in_the_nightly_universe(tables, universe):
    await _add(tables, _position("CAG"))
    assert await job.nightly_universe() == ["SPY", "AAA", "BBB", "CAG"]


@pytest.mark.asyncio
async def test_watchlist_entry_alert_rule_and_strategy_watch_symbols_stay_too(tables, universe, monkeypatch):
    await _add(tables, WatchlistSymbolModel(symbol="WLST"), _rule("RULE"))
    monkeypatch.setattr(strategy_watch_store, "list_watches",
                        lambda: [{"symbol": "watch", "enabled": True}, {"symbol": "WCHB", "enabled": False}])
    assert await job.nightly_universe() == ["SPY", "AAA", "BBB", "RULE", "WATCH", "WCHB", "WLST"]


@pytest.mark.asyncio
async def test_held_symbol_already_in_a_list_or_stored_is_listed_once(tables, universe):
    await _add(tables, _position("AAA"), _position("AAA"), WatchlistSymbolModel(symbol="EXTRA"))
    await seed_alpaca(tables, "EXTRA")
    assert await job.nightly_universe() == ["SPY", "AAA", "BBB", "EXTRA"]


@pytest.mark.asyncio
async def test_scan_excluded_and_malformed_held_symbols_are_dropped(tables, universe):
    await _add(tables, _position("XSCAN"), WatchlistSymbolModel(symbol="not a ticker"), _rule("BRK.B"))
    assert await job.nightly_universe() == ["SPY", "AAA", "BBB", "BRK.B"]


@pytest.mark.asyncio
async def test_one_unreadable_source_does_not_lose_the_others(tables, universe, monkeypatch, caplog):
    await _add(tables, _position("CAG"))

    def broken():
        raise RuntimeError("yaml unreadable")
    monkeypatch.setattr(strategy_watch_store, "list_watches", broken)
    with caplog.at_level(logging.WARNING, logger=job.logger.name):
        assert await job.nightly_universe() == ["SPY", "AAA", "BBB", "CAG"]
    assert any("strategy watches" in r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING)


@pytest.mark.asyncio
async def test_ingestion_universe_for_manual_requests_is_unchanged(tables, universe):
    await _add(tables, _position("CAG"))
    assert job.ingestion_universe() == ["SPY", "AAA", "BBB"]


@pytest.mark.asyncio
async def test_startup_catch_up_uses_the_universe_with_held_symbols(tables, universe, monkeypatch):
    await seed_alpaca(tables, "SPY")
    await _add(tables, _position("CAG"))
    start = MagicMock(return_value=True)
    monkeypatch.setattr(job, "start_ingestion_task", start)
    assert await job.startup_catch_up() is True
    start.assert_called_once_with(["SPY", "AAA", "BBB", "CAG"], years=6)
