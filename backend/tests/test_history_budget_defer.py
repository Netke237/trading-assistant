"""An empty Tiingo allowance delays the move to one source by one run
(HISTORY-NIGHTLY-LIVE-FIXES plan 5.3).

In the normal two-pass nightly a seam refusal normally rebuilds the symbol from one provider. When
``tiingo_budget.ensure_room(symbol, "nightly")`` refuses and the symbol's last history write is
under 36 hours old, the rebuild is skipped for tonight (counter ``rebuild_deferred_budget``; rows
and state untouched; not a failure). The age is read only from what ``update_history`` writes: the
``fetched_at`` of the stored seam row, else ``window_verified_at``, else ``floor_checked_at``; never
from the newest bar, which an on-demand ``get_bars`` appends.

Parts: the age lookup on a real in-memory database; the handler with ``update_history`` mocked (every
call site of ``rebuild_after_seam``); and the nightly run night by night on the provider worlds of
``test_history_nightly_run``.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from app.data import tiingo_budget as budget
from app.data.governor import ProviderUnavailable
from app.models.ohlcv_daily import OhlcvDailyModel as M, OhlcvHistoryStateModel as State
from app.models.provider_usage import ProviderRequestLog as Log
from app.services import historical_store as hs
from app.services import history_backfill as history
from app.services import ingestion_job as job
from tests import test_history_nightly_run as nr
from tests.test_history_nightly_run import mocked, nightly, R  # noqa: F401  (fixtures, helper)

NOWV = datetime(2026, 12, 9, 20, 0, tzinfo=timezone.utc)
H = timedelta(hours=1)


def test_the_age_limit_is_36_hours_and_the_counter_exists():
    assert job.REBUILD_DEFER_MAX_AGE == timedelta(hours=36)
    assert "rebuild_deferred_budget" in job.RUN_COUNTERS


# ── the age lookup: only what update_history writes ───────────────────────────

SEAM_DAY = date(2020, 7, 27)


def bar_row(d: date, fetched_at: datetime, symbol: str = "AAA") -> M:
    return M(symbol=symbol, date=d, open=1, high=2, low=1, close=1, volume=10, adj_factor=1,
             split_factor=1, div_cash=0, source="alpaca", fetched_at=fetched_at)


async def put(env, *objects) -> None:
    async with env.factory() as db:
        db.add_all(objects)
        await db.commit()


async def test_age_comes_from_the_stored_seam_row(nightly):
    env = nightly
    await put(env, bar_row(SEAM_DAY, nr.et(nr.SEED)),
              State(symbol="AAA", seam_date=SEAM_DAY, window_verified_at=nr.et(nr.E),
                    floor_checked_at=nr.et(nr.E)))
    assert await job.last_history_write_at("AAA") == nr.et(nr.SEED)    # not the later columns


async def test_without_a_seam_row_the_window_anchor_time_is_used_then_the_floor_check(nightly):
    env = nightly
    await put(env, State(symbol="AAA", seam_date=SEAM_DAY, window_verified_at=nr.et(nr.SEED),
                         floor_checked_at=nr.et(nr.E)),          # seam_date set, row missing
              State(symbol="BBB", window_verified_at=nr.et(nr.SEED), floor_checked_at=nr.et(nr.E)),
              State(symbol="CCC", floor_checked_at=nr.et(nr.E)))
    assert await job.last_history_write_at("AAA") == nr.et(nr.SEED)
    assert await job.last_history_write_at("BBB") == nr.et(nr.SEED)
    assert await job.last_history_write_at("CCC") == nr.et(nr.E)


async def test_no_state_row_or_none_of_the_three_timestamps_gives_none(nightly):
    env = nightly
    await put(env, State(symbol="AAA", seam_date=SEAM_DAY),           # nothing to read
              bar_row(date(2020, 9, 1), nr.et(nr.SEED), symbol="BBB"),     # rows, no state
              State(symbol="DDD"), bar_row(SEAM_DAY, nr.et(nr.SEED), symbol="DDD"))
    assert await job.last_history_write_at("AAA") is None
    assert await job.last_history_write_at("BBB") is None
    assert await job.last_history_write_at("CCC") is None
    assert await job.last_history_write_at("DDD") is None            # seam_date NULL: no seam row


async def test_a_fresh_on_demand_bar_does_not_make_the_write_recent(nightly):
    env = nightly
    await put(env, bar_row(SEAM_DAY, nr.et(nr.SEED)),
              bar_row(date(2020, 9, 15), nr.et(nr.N)),                # appended on demand, newest
              State(symbol="AAA", seam_date=SEAM_DAY))
    assert await job.last_history_write_at("AAA") == nr.et(nr.SEED)


# ── the handler, update_history mocked: every call site of rebuild_after_seam ─

def clock(mocked_env, age: timedelta | None, *, room: bool = False):
    """Now = NOWV; the symbol's last history write is `age` old (None = unknown); the Tiingo
    budget has room or refuses the nightly."""
    mp = mocked_env.monkeypatch
    mp.setattr(hs, "_utcnow", lambda: NOWV)
    write = AsyncMock(return_value=None if age is None else NOWV - age)
    mp.setattr(job, "last_history_write_at", write)

    async def ensure_room(symbol, caller_name=None):
        assert caller_name == "nightly"
        if not room:
            raise ProviderUnavailable("tiingo requests_per_day budget exhausted (2/2)")

    mp.setattr(budget, "ensure_room", ensure_room)
    return write


def mismatch_in_pass_one(mocked_env, bad=("S",)):
    async def update(symbol, *args, tiingo_allowed=True, **kwargs):
        mocked_env.calls.append(("update", symbol, tiingo_allowed))
        if symbol in bad:
            raise history.HistorySeamMismatch("seam moved since classification", 1.01)
        return R("SUFFIX_ONLY", "trusted")

    mocked_env.monkeypatch.setattr(job, "update_history", update)


def mismatch_in_pass_two(mocked_env, bad=("S",)):
    async def update(symbol, *args, tiingo_allowed=True, **kwargs):
        mocked_env.calls.append(("update", symbol, tiingo_allowed))
        if symbol in bad:
            if not tiingo_allowed:
                return history.HistoryUpdateResult(0, False, False, action="deferred", reason="FULL")
            raise history.HistorySeamMismatch("current suffix omits existing retained dates")
        return R("SUFFIX_ONLY", "trusted")

    mocked_env.monkeypatch.setattr(job, "update_history", update)


@pytest.mark.parametrize("raise_in", [mismatch_in_pass_one, mismatch_in_pass_two])
async def test_no_room_and_a_recent_write_defers_the_rebuild(mocked, raise_in, caplog):
    clock(mocked, 20 * H)
    raise_in(mocked)
    with caplog.at_level(logging.INFO, logger="app.services.ingestion_job"):
        result = await job.run_ingestion(["S", "T"])
    assert [c for c in mocked.calls if c[0] == "rebuild"] == []       # not rebuilt
    state = job.get_ingestion_state()
    assert state["rebuild_deferred_budget"] == 1
    assert result.counters["rebuild_deferred_budget"] == 1
    # Not a failure; the seam refusal itself is counted as today.
    assert result.failed == 0 and result.errors == [] and state["failed"] == 0
    assert result.rebuilt == 0 and result.rebuild_refused == 0
    assert result.seam_mismatch_symbols == ["S"] and result.seam_mismatch == 1
    assert state["done"] == 2 and state["status"] == "completed"
    assert any("S" in r.getMessage() and "deferred" in r.getMessage().lower()
               for r in caplog.records)


@pytest.mark.parametrize("raise_in", [mismatch_in_pass_one, mismatch_in_pass_two])
async def test_no_room_and_an_old_write_rebuilds_as_today(mocked, raise_in):
    clock(mocked, 40 * H)
    raise_in(mocked)
    result = await job.run_ingestion(["S", "T"])
    assert [c for c in mocked.calls if c[0] == "rebuild"] == [("rebuild", "S")]
    assert job.get_ingestion_state()["rebuild_deferred_budget"] == 0
    assert result.rebuild_refused_symbols == ["S"] and result.failed == 1      # the mock refuses


async def test_the_limit_is_exactly_36_hours(mocked):
    clock(mocked, timedelta(hours=36) - timedelta(seconds=1))
    mismatch_in_pass_one(mocked)
    await job.run_ingestion(["S"])
    assert job.get_ingestion_state()["rebuild_deferred_budget"] == 1
    assert [c for c in mocked.calls if c[0] == "rebuild"] == []
    mocked.calls.clear()
    clock(mocked, timedelta(hours=36))
    await job.run_ingestion(["S"])
    assert job.get_ingestion_state()["rebuild_deferred_budget"] == 0
    assert [c for c in mocked.calls if c[0] == "rebuild"] == [("rebuild", "S")]


@pytest.mark.parametrize("raise_in", [mismatch_in_pass_one, mismatch_in_pass_two])
async def test_an_unknown_write_time_rebuilds(mocked, raise_in):
    clock(mocked, None)
    raise_in(mocked)
    await job.run_ingestion(["S"])
    assert [c for c in mocked.calls if c[0] == "rebuild"] == [("rebuild", "S")]
    assert job.get_ingestion_state()["rebuild_deferred_budget"] == 0


@pytest.mark.parametrize("raise_in", [mismatch_in_pass_one, mismatch_in_pass_two])
async def test_room_in_the_budget_rebuilds_as_today_whatever_the_age(mocked, raise_in):
    clock(mocked, 1 * H, room=True)
    raise_in(mocked)
    await job.run_ingestion(["S"])
    assert [c for c in mocked.calls if c[0] == "rebuild"] == [("rebuild", "S")]
    assert job.get_ingestion_state()["rebuild_deferred_budget"] == 0


async def test_an_unreadable_age_rebuilds_as_today(mocked):
    clock(mocked, 1 * H)
    job.last_history_write_at.side_effect = RuntimeError("db down")
    mismatch_in_pass_one(mocked)
    await job.run_ingestion(["S"])
    assert [c for c in mocked.calls if c[0] == "rebuild"] == [("rebuild", "S")]
    assert job.get_ingestion_state()["rebuild_deferred_budget"] == 0


async def test_manual_rebuild_never_defers(mocked):
    """rebuild=True: the symbol is rebuilt at once; a seam refusal inside that rebuild is followed
    by the plain rebuild too, even with no room and a recent write."""
    write = clock(mocked, 1 * H)
    calls = []

    async def rebuild(symbol, *args, **kwargs):
        calls.append(symbol)
        if len(calls) == 1:
            raise history.HistorySeamMismatch("seam moved", 1.01)
        raise history.SingleProviderRefused("synthetic refusal")

    mocked.monkeypatch.setattr(job, "rebuild_single_provider", rebuild)
    await job.run_ingestion(["S"], rebuild=True)
    assert calls == ["S", "S"]
    assert job.get_ingestion_state()["rebuild_deferred_budget"] == 0
    write.assert_not_awaited()


async def test_force_backfill_never_defers(mocked):
    write = clock(mocked, 1 * H)

    async def update(symbol, *args, tiingo_allowed=True, **kwargs):
        assert tiingo_allowed is True and kwargs["force_backfill"] is True
        raise history.HistorySeamMismatch("current suffix omits existing retained dates")

    mocked.monkeypatch.setattr(job, "update_history", update)
    await job.run_ingestion(["S"], force_backfill=True)
    assert [c for c in mocked.calls if c[0] == "rebuild"] == [("rebuild", "S")]
    assert job.get_ingestion_state()["rebuild_deferred_budget"] == 0
    write.assert_not_awaited()


async def test_the_counter_resets_with_the_next_run(mocked):
    clock(mocked, 1 * H)
    mismatch_in_pass_one(mocked)
    await job.run_ingestion(["S"])
    assert job.get_ingestion_state()["rebuild_deferred_budget"] == 1
    await job.run_ingestion(["T"])
    assert job.get_ingestion_state()["rebuild_deferred_budget"] == 0


# ── the nightly run, night by night ───────────────────────────────────────────

NIGHT_1 = nr.SEED                        # Tuesday 2020-09-01, 20:00 ET
NIGHT_2 = NIGHT_1 + timedelta(days=1)    # 24 h later: the write is recent
NIGHT_3 = NIGHT_1 + timedelta(days=2)    # 48 h later: the write is old
EMPTY = {"data_providers": {"tiingo": {
    **nr.BIG["data_providers"]["tiingo"], "requests_per_day": 2,
    "nightly_reserve": {"requests_per_day": 1, "symbols_per_month": 1, "bytes_per_month": 1}}}}


@dataclass
class BiasedWorld(nr.World):
    """Alpaca's adjustment factors are `alpaca_bias` times the other providers': a uniform
    restatement of every adjusted close (classified FULL ``unexplained_adjustment``), and the
    Tiingo / yfinance prefix then disagrees with Alpaca's seam (a seam refusal)."""
    alpaca_bias: float = 1.0

    def bar(self, d, provider, night):
        found = super().bar(d, provider, night)
        if provider == "alpaca":
            found["adj_factor"] = round(found["adj_factor"] * self.alpaca_bias, 8)
        return found


@pytest.fixture
def env(nightly, monkeypatch):
    monkeypatch.setattr(job, "_prune_old_rows", AsyncMock(return_value=0))  # a deferral writes nothing
    nightly.worlds["AAA"] = BiasedWorld()
    return nightly


async def first_night(env) -> None:
    result = await env.run(NIGHT_1, ["AAA"])
    assert result.failed == 0 and result.rebuilt == 0, result.errors
    state = await env.state("AAA")
    assert state.seam_date == nr.SEAM and state.basis_provider is None
    assert hs._as_utc((await env.rowmap("AAA"))[nr.SEAM].fetched_at) == nr.et(NIGHT_1)


async def restate(env) -> None:
    """From the next night on Alpaca restates every adjusted close by 1 %."""
    env.worlds["AAA"].alpaca_bias = 1.01


async def empty_allowance(env, day: date) -> None:
    """The nightly's Tiingo share is used up on `day` (one on-demand request an hour ago)."""
    env.limits = EMPTY
    async with env.ledger() as db:
        db.add(Log(provider="tiingo", requested_at=nr.et(day) - H, symbol="ZZZ",
                   response_bytes=1, status_code=200, caller="on_demand"))
        await db.commit()


async def test_a_deferral_after_a_recent_write_changes_nothing_and_the_next_run_rebuilds(env):
    await first_night(env)
    await restate(env)
    before = await env.snapshot()
    await empty_allowance(env, NIGHT_2)
    result = await env.run(NIGHT_2, ["AAA"])
    state = job.get_ingestion_state()
    assert state["status"] == "completed"
    assert result.seam_mismatch_symbols == ["AAA"]
    assert state["rebuild_deferred_budget"] == 1 and result.counters["rebuild_deferred_budget"] == 1
    assert result.rebuilt == 0 and result.failed == 0 and result.errors == []
    assert ("rebuild", "AAA") not in env.log
    assert await env.snapshot() == before                           # byte-identical rows and state
    # The next run (past 36 h since the last write) rebuilds as today, still with no room.
    await empty_allowance(env, NIGHT_3)
    again = await env.run(NIGHT_3, ["AAA"])
    assert again.rebuilt_symbols == ["AAA"] and again.failed == 0, again.errors
    assert job.get_ingestion_state()["rebuild_deferred_budget"] == 0
    assert again.rebuild_details["AAA"]["trigger"] == "seam_refusal"
    assert (await env.state("AAA")).basis_provider is not None


async def test_an_old_write_rebuilds_even_though_a_fresh_bar_was_appended_on_demand(env):
    await first_night(env)
    await restate(env)
    # An on-demand get_bars appended tonight's bar a moment ago: the newest bar is brand new,
    # but the last history write (the seam row) is 48 h old.
    stored = (await env.rowmap("AAA"))[NIGHT_1]
    async with env.factory() as db:
        db.add(M(symbol="AAA", date=NIGHT_3, open=stored.open, high=stored.high, low=stored.low,
                 close=stored.close, volume=stored.volume, adj_factor=stored.adj_factor,
                 split_factor=stored.split_factor, div_cash=stored.div_cash, source="alpaca",
                 fetched_at=nr.et(NIGHT_3) - timedelta(minutes=1)))
        await db.commit()
    await empty_allowance(env, NIGHT_3)
    result = await env.run(NIGHT_3, ["AAA"])
    assert result.rebuilt_symbols == ["AAA"] and result.failed == 0, result.errors
    assert job.get_ingestion_state()["rebuild_deferred_budget"] == 0


async def test_with_room_a_recent_write_still_rebuilds(env):
    await first_night(env)
    await restate(env)
    result = await env.run(NIGHT_2, ["AAA"])                         # BIG limits: room
    assert result.seam_mismatch_symbols == ["AAA"]
    assert result.rebuilt_symbols == ["AAA"] and result.failed == 0, result.errors
    assert job.get_ingestion_state()["rebuild_deferred_budget"] == 0


async def test_manual_rebuild_and_force_backfill_runs_do_not_defer(env):
    await first_night(env)
    await restate(env)
    await empty_allowance(env, NIGHT_2)
    forced = await env.run(NIGHT_2, ["AAA"], force_backfill=True)
    assert forced.rebuilt_symbols == ["AAA"], forced.errors
    assert job.get_ingestion_state()["rebuild_deferred_budget"] == 0
    manual = await env.run(NIGHT_2, ["AAA"], rebuild=True)
    assert manual.rebuilt_symbols == ["AAA"], manual.errors
    assert job.get_ingestion_state()["rebuild_deferred_budget"] == 0
