"""HISTORY-NIGHTLY-LIVE-FIXES T4 (plan 4.4): the scheduled and startup runs also cover every
stored non-index symbol that has an Alpaca row or a history-state row, scan exclusions aside.

A manual ingest request is not changed (``test_ingest_skip_excluded.py`` keeps guarding that).
"""
from __future__ import annotations

import logging
from datetime import date
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from app.data import universe_exclusions, universe_presets
from app.data.universe_exclusions import Exclusion
from app.models.ohlcv_daily import OhlcvHistoryStateModel as State
from app.services import historical_store as hs, ingestion_job as job
from app.services.strategy_watch_store import strategy_watch_store
from tests.test_history_single_provider_ingestion import (  # noqa: F401  (fixture + helpers)
    SEAM, STALE, bars, days, env, rows, seed_alpaca,
)

EXCLUSIONS = {"XSCAN": Exclusion(symbol="XSCAN", scope="scan", reason="price feed ended")}


@pytest.fixture
def universe(monkeypatch):
    by_key = {"SP500": ["AAA", "BBB"], "NDX100": [], "DOW30": []}
    monkeypatch.setattr(universe_presets, "expand_universe", lambda keys: by_key[keys[0]])
    monkeypatch.setattr(universe_exclusions, "load_exclusions", lambda *a, **k: dict(EXCLUSIONS))
    # held symbols have their own tests (test_history_nightly_held_symbols.py); the repo's real
    # strategy_watches.yaml must not leak a symbol into these exact-list assertions
    monkeypatch.setattr(strategy_watch_store, "list_watches", lambda: [])


async def seed_tiingo(factory, symbol):
    async with factory() as db:
        await hs._store_bars(symbol, bars(SEAM, STALE, source="tiingo"), db)
        await db.commit()


async def seed_state(factory, symbol):
    async with factory() as db:
        db.add(State(symbol=symbol))
        await db.commit()


@pytest.mark.asyncio
async def test_stored_symbol_with_alpaca_rows_is_in_the_list_after_the_index_list(env, universe):
    await seed_alpaca(env["factory"], "EXTRA")
    assert await job.nightly_universe() == ["SPY", "AAA", "BBB", "EXTRA"]


@pytest.mark.asyncio
async def test_stored_symbol_with_a_state_row_and_no_alpaca_row_is_in_the_list(env, universe):
    await seed_tiingo(env["factory"], "REBUILT")
    await seed_state(env["factory"], "REBUILT")
    assert await job.nightly_universe() == ["SPY", "AAA", "BBB", "REBUILT"]


@pytest.mark.asyncio
async def test_scan_excluded_and_unqualified_symbols_are_not_added(env, universe):
    factory = env["factory"]
    await seed_alpaca(factory, "XSCAN")            # scan-excluded: keeps its IEX rows, not refreshed
    await seed_state(factory, "XSCAN")
    await seed_tiingo(factory, "PLAIN")            # stored rows, no Alpaca row, no state row
    await seed_state(factory, "NOROWS")            # state row but nothing stored
    assert await job.nightly_universe() == ["SPY", "AAA", "BBB"]


@pytest.mark.asyncio
async def test_index_symbols_and_spy_are_not_listed_twice_and_spy_stays_first(env, universe):
    factory = env["factory"]
    for sym in ("SPY", "AAA", "ZZZ", "EXTRA"):
        await seed_alpaca(factory, sym)
    assert await job.nightly_universe() == ["SPY", "AAA", "BBB", "EXTRA", "ZZZ"]


@pytest.mark.asyncio
async def test_failing_query_leaves_the_index_list(env, universe, monkeypatch, caplog):
    await seed_alpaca(env["factory"], "EXTRA")

    def broken():
        raise RuntimeError("db down")

    monkeypatch.setattr(job, "AsyncSessionLocal", broken)
    with caplog.at_level(logging.WARNING, logger=job.logger.name):
        assert await job.nightly_universe() == ["SPY", "AAA", "BBB"]
    assert any("stored symbols" in r.getMessage() for r in caplog.records
               if r.levelno >= logging.WARNING)


def test_index_only_function_is_unchanged_and_still_synchronous(universe):
    assert job.ingestion_universe() == ["SPY", "AAA", "BBB"]


@pytest.mark.asyncio
async def test_scheduled_run_starts_with_the_extended_list(env, universe, monkeypatch):
    from app.services import history_retention as retention, ingestion_scheduler
    await seed_alpaca(env["factory"], "EXTRA")
    monkeypatch.setattr(retention, "_load_settings", lambda: {"scheduling": {"history_years": 19}})
    start = Mock()
    monkeypatch.setattr(job, "start_ingestion_task", start)
    monkeypatch.setattr(ingestion_scheduler, "_run_nightly_maintenance", AsyncMock())
    await ingestion_scheduler._run_nightly()
    start.assert_called_once_with(["SPY", "AAA", "BBB", "EXTRA"], years=19)


@pytest.mark.asyncio
async def test_startup_catch_up_starts_with_the_extended_list(env, universe, monkeypatch):
    await seed_alpaca(env["factory"], "SPY")
    await seed_alpaca(env["factory"], "EXTRA")
    start = MagicMock(return_value=True)
    monkeypatch.setattr(job, "start_ingestion_task", start)
    assert await job.startup_catch_up() is True
    start.assert_called_once_with(["SPY", "AAA", "BBB", "EXTRA"], years=6)


@pytest.mark.asyncio
async def test_run_over_the_list_gives_the_extra_symbol_its_new_bars(env, universe):
    factory = env["factory"]
    await seed_alpaca(factory, "EXTRA")
    env["provider"]["tiingo_factor"] = 1.0      # the seam agrees: only the new bars are appended
    assert (await rows(factory, "EXTRA"))[-1].date == STALE
    symbols = await job.nightly_universe()
    assert "EXTRA" in symbols
    await job.run_ingestion(["EXTRA"])
    stored = await rows(factory, "EXTRA")
    assert stored[-1].date == date(2026, 10, 12)
    assert {r.source for r in stored if r.date >= SEAM} == {"alpaca"}
    assert [r.date for r in stored if r.date > STALE] == days(date(2026, 10, 10), date(2026, 10, 12))


@pytest.mark.asyncio
async def test_extra_symbol_rebuilt_by_one_run_is_in_the_next_runs_list(env, universe):
    factory = env["factory"]
    await seed_alpaca(factory, "EXTRA")
    env["provider"]["tiingo_factor"] = 0.9      # seam refused: the symbol is rebuilt from Tiingo
    result = await job.run_ingestion(["EXTRA"])
    assert result.rebuilt_symbols == ["EXTRA"]
    assert {r.source for r in await rows(factory, "EXTRA")} == {"tiingo"}   # no Alpaca row left
    assert await job.nightly_universe() == ["SPY", "AAA", "BBB", "EXTRA"]
