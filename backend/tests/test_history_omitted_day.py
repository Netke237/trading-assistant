"""A stored day the Alpaca reply omits is carried (HISTORY-NIGHTLY-LIVE-FIXES plan 4.3).

The pure helper is tested condition by condition; the writer and the nightly run use the
provider worlds of ``test_history_incremental_writer`` / ``test_history_nightly_run``.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests import test_history_incremental_writer as w
from tests.test_history_nightly_run import mocked, nightly, seed_to_n_minus  # noqa: F401  (fixtures)
from app.models.ohlcv_daily import OhlcvDailyModel as M
from app.services import history_backfill as history
from app.services import history_incremental as hi
from app.services import ingestion_job as job
from app.services.history_basis import verified_boundary

engines = w.engines

DAYS = w.weekdays(w.SEAM, date(2020, 8, 12))      # 13 dates; the reply's fifth is DAYS[4]
STORED_FACTOR = 0.99


def stored_row(d: date, *, close: float = 10.0, source: str = "alpaca", factor=STORED_FACTOR):
    return SimpleNamespace(
        date=d, open=Decimal("10.1000"), high=Decimal("10.5000"), low=Decimal("9.5000"),
        close=Decimal(str(close)), volume=777_000 + d.day,
        adj_factor=None if factor is None else Decimal(str(factor)),
        split_factor=Decimal("1.00000000"), div_cash=Decimal("0.2500"), source=source)


def stored(**over) -> list:
    return [stored_row(d, **over) for d in DAYS]


def reply(*omit: int, factor=lambda i: STORED_FACTOR) -> dict:
    gone = {DAYS[i] for i in omit}
    return {d: w.bar(d, 10.0, factor(i), "alpaca")
            for i, d in enumerate(DAYS) if d not in gone}


def carried_dates(rows, current) -> list[date]:
    return [date.fromisoformat(b["time"]) for b in hi.carry_omitted_days(rows, current)]


def replaced(rows: list, index: int, **over) -> list:
    return [stored_row(r.date, **over) if i == index else r for i, r in enumerate(rows)]


# ── the pure helper ─────────────────────────────────────────────────────────

def test_the_carried_bar_has_the_stored_values_and_the_next_common_ratio():
    rows = stored()
    # Tonight/stored is 1.0003 before the omitted day and 1.0001 after it (both inside
    # rounding): the NEXT common date's ratio is the one applied.
    current = reply(7, factor=lambda i: round(STORED_FACTOR * (1.0003 if i < 7 else 1.0001), 8))
    (bar,) = hi.carry_omitted_days(rows, current)
    assert bar == {
        "time": DAYS[7].isoformat(), "open": 10.1, "high": 10.5, "low": 9.5, "close": 10.0,
        "volume": 777_000 + DAYS[7].day, "adj_factor": 0.990099, "split_factor": 1.0,
        "div_cash": 0.25, "source": "alpaca",
    }


def test_the_carried_factor_is_rounded_to_eight_places():
    current = reply(7, factor=lambda i: 0.99033333)
    rows = replaced(stored(), 7, factor="0.33333333")
    (bar,) = hi.carry_omitted_days(rows, current)
    expected = (Decimal("0.33333333") * (Decimal("0.99033333") / Decimal("0.99"))).quantize(w.Q8)
    assert Decimal(str(bar["adj_factor"])) == expected


@pytest.mark.parametrize("source", ["tiingo", "yfinance", "tiingo_legacy", None])
def test_only_a_stored_alpaca_row_is_carried(source):
    assert carried_dates(stored(), reply(7)) == [DAYS[7]]
    assert carried_dates(replaced(stored(), 7, source=source), reply(7)) == []


@pytest.mark.parametrize("omitted, carried", [(3, False), (4, False), (5, True)])
def test_the_date_must_lie_after_the_replys_fifth_date(omitted, carried):
    assert carried_dates(stored(), reply(omitted)) == ([DAYS[omitted]] if carried else [])


@pytest.mark.parametrize("omitted, carried", [(11, True), (12, False)])
def test_the_date_must_lie_before_the_replys_last_date(omitted, carried):
    assert carried_dates(stored(), reply(omitted)) == ([DAYS[omitted]] if carried else [])


def test_at_most_five_omitted_dates():
    five = range(5, 10)
    assert carried_dates(stored(), reply(*five)) == [DAYS[i] for i in five]
    assert carried_dates(stored(), reply(*range(5, 11))) == []
    # A sixth omitted date counts even though it could not be carried itself.
    assert carried_dates(stored(), reply(*five, 12)) == []


def test_stored_rows_before_the_replys_first_date_are_not_omitted_dates():
    prefix = [stored_row(d, source="tiingo") for d in w.weekdays(w.START, w.wd(w.SEAM, -1))]
    assert carried_dates(prefix + stored(), reply(7)) == [DAYS[7]]


def test_the_ratios_of_the_previous_and_next_common_dates_must_agree():
    # close 10, factor .99: rounding explains about 2e-3 between the two ratios.
    step = lambda x: lambda i: round(STORED_FACTOR * (x if i < 7 else 1), 8)  # noqa: E731
    assert carried_dates(stored(), reply(7, factor=step(1.0015))) == [DAYS[7]]
    assert carried_dates(stored(), reply(7, factor=step(1.0025))) == []
    assert carried_dates(stored(), reply(7, factor=step(0.99))) == []


def test_no_next_common_date_refuses():
    # Stored up to DAYS[7]; tonight omits it and brings only new dates.
    assert carried_dates(stored()[:8], reply(7)) == []


def test_no_previous_common_alpaca_date_refuses():
    rows = [stored_row(d, source="tiingo") if i < 7 else stored_row(d)
            for i, d in enumerate(DAYS)]
    assert carried_dates(rows, reply(7)) == []


@pytest.mark.parametrize("over", [{"factor": None}, {"close": 0}])
def test_an_unusable_stored_row_is_not_carried(over):
    assert carried_dates(replaced(stored(), 7, **over), reply(7)) == []


# ── update_history ──────────────────────────────────────────────────────────

GONE = date(2020, 8, 12)          # a Wednesday well after Alpaca's fifth date


def without(bars: list[dict], *days: date) -> list[dict]:
    gone = {d.isoformat() for d in days}
    return [b for b in bars if b["time"] not in gone]


def values(row) -> tuple:
    return (row.open, row.high, row.low, row.close, row.volume, row.adj_factor,
            row.split_factor, row.div_cash, row.source)


async def mark(env, **over):
    """Give the stored GONE row values no provider reply holds."""
    async def fn(db):
        row = await db.get(M, (w.SYMBOL, GONE))
        for key, value in over.items():
            setattr(row, key, value)
    await env.mutate(fn)


async def test_a_carried_day_is_suffix_only_and_keeps_its_stored_values(
        monkeypatch, engines, caplog):
    env = await w.make_env(monkeypatch, engines)
    await env.night(w.SEED)
    await mark(env, high=Decimal("123.4500"), volume=424_242, div_cash=Decimal("0.1234"))
    before = values((await env.rowmap())[GONE])
    env.tiingo.reset_mock()
    day = w.wd(w.SEED, 1)
    env.at(day)
    with caplog.at_level(logging.INFO, logger="app.services.history_backfill"):
        result = await history.update_history(w.SYMBOL, w.START, day,
                                              alpaca_bars=without(env.world.alpaca(), GONE))
    assert (result.action, result.omitted_days_carried) == ("SUFFIX_ONLY", 1)
    assert env.provider_calls() == 0
    rowmap = await env.rowmap()
    assert values(rowmap[GONE]) == before
    assert w.hs._as_utc(rowmap[GONE].fetched_at) == env.now
    assert sorted(rowmap) == w.weekdays(w.START, day)
    st = await env.state()
    assert st.basis_provider is None and st.seam_date == w.SEAM
    assert await env.stale() is None
    assert any(GONE.isoformat() in r.getMessage() and w.SYMBOL in r.getMessage()
               for r in caplog.records)


async def test_a_carried_day_follows_a_rescale(monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines, w.World([w.Ev(date(2020, 9, 9), 0.995)]))
    await env.night(w.SEED)
    before = (await env.rowmap())[GONE]
    day = date(2020, 9, 9)
    env.at(day)
    result = await history.update_history(w.SYMBOL, w.START, day,
                                          alpaca_bars=without(env.world.alpaca(), GONE))
    assert (result.action, result.omitted_days_carried) == ("RESCALE", 1)
    after = (await env.rowmap())[GONE]
    assert after.close == before.close and after.volume == before.volume
    assert w.rel(float(after.adj_factor), float(before.adj_factor) * 0.995) <= 1e-7
    async with env.factory() as db:
        tuples = history._row_tuples((await db.execute(
            w.select(M).where(M.symbol == w.SYMBOL).order_by(M.date))).scalars().all())
    assert verified_boundary(tuples, (await env.state()).verified_seam()) is not None


async def test_the_full_path_writes_the_carried_day(monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines)
    await env.night(w.SEED)
    await mark(env, volume=424_242)
    day = w.wd(w.SEED, 1)
    result = await env.night(day, alpaca=without(env.world.reply("alpaca", w.SEAM, day), GONE),
                             force_backfill=True)
    assert (result.action, result.omitted_days_carried) == ("FULL", 1)
    row = (await env.rowmap())[GONE]
    assert (row.volume, row.source) == (424_242, "alpaca")


async def test_a_confirm_written_suffix_only_still_reports_the_carried_day(monkeypatch, engines):
    event = date(2020, 9, 9)
    env = await w.make_env(monkeypatch, engines, w.World([w.Ev(event, 0.995)]))
    await env.night(w.SEED)
    await env.night(event)
    env.tiingo_error = RuntimeError("down")
    env.yfinance_empty = True
    day = w.wd(event, w.L)
    env.at(day)
    result = await history.update_history(w.SYMBOL, w.START, day,
                                          alpaca_bars=without(env.world.alpaca(), GONE))
    assert (result.action, result.reason, result.omitted_days_carried) == (
        "SUFFIX_ONLY", "confirm_retry", 1)


async def test_the_carry_applies_when_update_history_fetches_the_bars(monkeypatch, engines):
    from app.data import alpaca
    env = await w.make_env(monkeypatch, engines)
    await env.night(w.SEED)
    day = w.wd(w.SEED, 1)
    env.at(day)
    monkeypatch.setattr(alpaca, "get_alpaca_client", AsyncMock(return_value=object()))
    monkeypatch.setattr(alpaca, "fetch_daily_bars_single",
                        AsyncMock(return_value=without(env.world.alpaca(), GONE)))
    result = await history.update_history(w.SYMBOL, w.START, day)
    assert (result.action, result.omitted_days_carried) == ("SUFFIX_ONLY", 1)


@pytest.mark.parametrize("source", ["tiingo", "yfinance"])
async def test_a_fallback_row_is_never_relabelled_as_alpaca(monkeypatch, engines, source):
    env = await w.make_env(monkeypatch, engines)
    await env.night(w.SEED)
    await mark(env, source=source)
    snapshot = await env.snapshot()
    day = w.wd(w.SEED, 1)
    env.at(day)
    with pytest.raises(history.HistorySeamMismatch, match="omits existing retained dates"):
        await history.update_history(w.SYMBOL, w.START, day,
                                     alpaca_bars=without(env.world.alpaca(), GONE))
    assert await env.snapshot() == snapshot


# ── the nightly run ─────────────────────────────────────────────────────────

async def test_the_nightly_keeps_the_symbol_and_counts_the_carried_day(nightly):  # noqa: F811
    env = nightly
    await seed_to_n_minus(env)
    batch = env._batch

    async def omitting(chunk, start, end, **kwargs):
        got = await batch(chunk, start, end, **kwargs)
        return {s: without(bars, GONE) if s == "AAA" else bars for s, bars in got.items()}

    env.monkeypatch.setattr(job, "fetch_daily_bars_batch", omitting)
    result = await env.run(date(2020, 9, 10), ["AAA"])
    assert result.failed == 0 and result.seam_mismatch == 0 and result.rebuilt == 0
    state = job.get_ingestion_state()
    assert (state["suffix_only"], state["omitted_days_carried"]) == (1, 1)
    assert result.counters["omitted_days_carried"] == 1
    assert env.tiingo_symbols() == []


async def test_a_revalidation_does_not_count_the_same_carried_day_twice(mocked):  # noqa: F811
    async def update(symbol, *args, revalidate=False, tiingo_allowed=True, **kwargs):
        if revalidate:
            return history.HistoryUpdateResult(1, False, False, action="REVALIDATE",
                                               omitted_days_carried=2)
        return history.HistoryUpdateResult(1, False, False, action="SUFFIX_ONLY",
                                           revalidation_due=True, prefix_age_days=200,
                                           omitted_days_carried=2)

    mocked.monkeypatch.setattr(job, "update_history", update)
    mocked.monkeypatch.setattr(job.tiingo_budget, "ensure_room", AsyncMock())
    await job.run_ingestion(["X"])
    state = job.get_ingestion_state()
    assert state["revalidated"] == 1 and state["omitted_days_carried"] == 2
