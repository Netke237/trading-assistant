"""T13 (#914): verdict history. Append-only rows written best-effort after the analysis response.

Seam 4: rows are read back from a private temporary SQLite file; the app database is never touched.
"""
from __future__ import annotations

import asyncio
import logging

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.models.verdict_history import VerdictHistory, VerdictHistoryBase
from app.routers import stock_scan as ss
from app.services import verdict_history as vh
from tests.test_stock_scan_earnings_veto import _in, client, lookups  # noqa: F401 -- fixtures


class HistoryDb:
    def __init__(self, tmp_path):
        self.engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'history.db'}", poolclass=NullPool)
        self.maker = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)

        async def _create():
            async with self.engine.begin() as conn:
                await conn.run_sync(VerdictHistoryBase.metadata.create_all)
        asyncio.run(_create())

    def rows(self):
        async def _go():
            async with self.maker() as db:
                return list((await db.execute(select(VerdictHistory).order_by(VerdictHistory.id))).scalars())
        return asyncio.run(_go())


@pytest.fixture
def hist(monkeypatch, tmp_path):
    """The real writer, pointed at a private file (the suite default is a no-op writer)."""
    db = HistoryDb(tmp_path)
    monkeypatch.setattr(vh, "AsyncSessionLocal", db.maker)
    monkeypatch.setattr(ss, "record_verdict_snapshot", vh.record_verdict_snapshot)
    return db


def _post(client, **extra):
    body = {"symbol": "TEST", "direction": "Bullish", "horizon": "Position", "strategy": "pullback_ema", **extra}
    r = client.post("/api/analyze-stock", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_an_analysis_writes_one_row_with_the_verdict_and_its_inputs(client, lookups, hist):
    data = _post(client)
    rows = hist.rows()
    assert len(rows) == 1
    r = rows[0]
    assert (r.symbol, r.direction, r.strategy) == ("TEST", "Bullish", "pullback_ema")
    assert r.horizon == data["verdict"]["horizon"]
    assert r.verdict == data["verdict"]["outcome"]
    assert r.scoring_version == data["verdict"]["scoring_version"]
    assert r.analyzed_at is not None
    import json
    lanes = json.loads(r.lanes_json)
    assert set(lanes) == {"setup", "valuation", "timing"}
    assert lanes["setup"]["state"] == data["verdict"]["setup"]["state"]
    inputs = json.loads(r.inputs_json)
    assert inputs["stock_status"] == data["stock_status"] and inputs["stock_score"] == data["stock_score"]
    assert "price" not in inputs  # the live price would defeat the dedupe


def test_the_data_dates_are_stored(client, lookups, hist):
    lookups[1]["answer"] = _in(30)
    _post(client)
    r = hist.rows()[0]
    assert r.earnings_date == _in(30)
    assert r.prices_as_of is None and r.eps_as_of is None  # no valuation for this fixture symbol


def test_an_identical_analysis_adds_nothing(client, lookups, hist):
    _post(client)
    _post(client)
    assert len(hist.rows()) == 1


def test_a_different_verdict_input_adds_a_row_and_a_return_to_an_old_state_too(client, lookups, hist):
    _post(client)
    lookups[1]["answer"] = _in(2)          # earnings now inside the window: a different snapshot
    _post(client)
    lookups[1]["answer"] = _in(365)        # back to the first state: compared with the LATEST only
    _post(client)
    assert len(hist.rows()) == 3


def test_a_different_key_is_a_different_series(client, lookups, hist):
    _post(client)
    _post(client, direction="Bearish")
    keys = {(r.direction, r.horizon) for r in hist.rows()}
    assert len(hist.rows()) == 2 and len(keys) == 2


def test_the_scoring_version_is_part_of_the_key(client, lookups, hist, monkeypatch):
    _post(client)
    rows = hist.rows()
    real = vh.record_verdict_snapshot

    async def _newer(out, strategy):
        out = out.model_copy(update={"verdict": out.verdict.model_copy(update={"scoring_version": "next"})})
        await real(out, strategy)
    monkeypatch.setattr(ss, "record_verdict_snapshot", _newer)
    _post(client)
    assert [r.scoring_version for r in hist.rows()][-1] == "next" and len(hist.rows()) == len(rows) + 1


def test_a_write_failure_leaves_the_response_intact_and_is_logged(client, lookups, hist, monkeypatch, caplog):
    before = _post(client)

    def _boom():
        raise RuntimeError("disk full")
    monkeypatch.setattr(vh, "AsyncSessionLocal", _boom)
    with caplog.at_level(logging.WARNING):
        after = _post(client)
    assert {k: v for k, v in after.items() if k != "cell_grant"} == {k: v for k, v in before.items() if k != "cell_grant"}  # the grant is a per-call signed token
    assert any("verdict history" in m.lower() for m in caplog.messages)


def test_the_write_is_queued_after_the_response_not_awaited_in_the_handler(client, lookups, hist, monkeypatch):
    from fastapi import BackgroundTasks
    from app.schemas.stock_scan import StockAnalysisRequest
    ran = []

    async def _spy(out, strategy):
        ran.append(strategy)
    monkeypatch.setattr(ss, "record_verdict_snapshot", _spy)
    tasks = BackgroundTasks()
    out = asyncio.run(ss.analyze_stock(StockAnalysisRequest(symbol="TEST", strategy="pullback_ema"), tasks))
    assert out.verdict is not None
    assert ran == [] and len(tasks.tasks) == 1     # queued, not yet run
    asyncio.run(tasks())
    assert ran == ["pullback_ema"]


def test_the_default_suite_writer_never_touches_the_app_database(client, lookups):
    # No `hist` fixture: the autouse no-op writer is in place.
    assert ss.record_verdict_snapshot is not vh.record_verdict_snapshot
    _post(client)


def _out_with_day_text(days: int):
    from fastapi import BackgroundTasks
    from app.schemas.stock_scan import StockAnalysisRequest
    out = asyncio.run(ss.analyze_stock(StockAnalysisRequest(symbol="TEST", strategy="pullback_ema"), BackgroundTasks()))
    v = out.verdict.model_copy(update={
        "reasons": [f"Earnings in {days} days"],
        "held_back": [h.model_copy(update={"detail": f"earnings in {days} days"}) for h in out.verdict.held_back]})
    return out.model_copy(update={"verdict": v})


def test_day_varying_text_does_not_change_the_hash_but_a_real_change_does(client, lookups, hist):
    lookups[1]["answer"] = _in(10)
    day1 = _out_with_day_text(10)
    day2 = _out_with_day_text(9)                       # next day: only the "days to earnings" text moved
    assert vh.build_snapshot(day1, "pullback_ema")["content_hash"] == vh.build_snapshot(day2, "pullback_ema")["content_hash"]
    asyncio.run(vh.record_verdict_snapshot(day1, "pullback_ema"))
    asyncio.run(vh.record_verdict_snapshot(day2, "pullback_ema"))
    assert len(hist.rows()) == 1
    changed = day2.model_copy(update={"verdict": day2.verdict.model_copy(update={"outcome": "Avoid"})})
    asyncio.run(vh.record_verdict_snapshot(changed, "pullback_ema"))
    dated = day2.model_copy(update={"earnings_detail": day2.earnings_detail.model_copy(update={"date": _in(40)})})
    asyncio.run(vh.record_verdict_snapshot(dated, "pullback_ema"))
    assert len(hist.rows()) == 3
