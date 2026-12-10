"""The nightly retries the Tiingo prefix for a few single-source stocks
(HISTORY-NIGHTLY-LIVE-FIXES plan 5.2).

A single-provider symbol that cannot return from stored history (5.1) but has SIP bars tonight
may try, up to ``rejoin_per_night`` a night, the full prefix path with Tiingo only: an older
prefix over ``start .. fifth SIP date``, the five-date seam check, then the prefix and the SIP
bars are written and the basis cleared. Any refusal or error leaves rows and state untouched.

Parts: the pure rotation (``hi.select_rejoins``), the writer (``history.rejoin_single_provider``)
on the provider worlds of ``test_history_incremental_writer``, and the nightly run (real
``run_ingestion`` on the worlds of ``test_history_nightly_run``, then the same run with
``update_history`` mocked for the queue mechanics).
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app.data import tiingo_budget as budget
from app.data.governor import ProviderUnavailable
from app.models.ohlcv_daily import OhlcvDailyModel as M, OhlcvHistoryStateModel as State
from app.services import historical_store as hs
from app.services import history_backfill as history
from app.services import history_incremental as hi
from app.services import ingestion_job as job
from app.services.history_basis import verified_boundary
from tests import test_history_incremental_writer as w
from tests import test_history_nightly_run as nr
from tests.test_history_nightly_run import mocked, nightly, R  # noqa: F401  (fixtures, helper)
from tests.test_history_reseam import forbid_providers, assert_no_provider_request, seed

engines = w.engines

NIGHT = w.SEED               # Tuesday 2020-09-01, 20:00 ET
SEAM = w.SEAM
START = w.START
FIFTH = w.R[4]               # the fifth SIP date: the end of the prefix request


# ── rotation: pure ──────────────────────────────────────────────────────────

CANDIDATES = [f"S{i:02d}" for i in range(10)]


def test_the_default_is_three_a_night():
    assert hi.DEFAULT_PARAMS.rejoin_per_night == 3


def test_the_cap_and_the_rotation_window():
    picked = hi.select_rejoins(CANDIDATES, date(2026, 12, 9), 3)
    assert len(picked) == 3 and set(picked) <= set(CANDIDATES)
    # Three consecutive entries of the sorted list, wrapping at the end.
    start = CANDIDATES.index(picked[0])
    assert picked == [CANDIDATES[(start + i) % len(CANDIDATES)] for i in range(3)]


def test_the_input_order_does_not_matter_and_duplicates_count_once():
    day = date(2026, 12, 9)
    assert hi.select_rejoins(list(reversed(CANDIDATES)) + CANDIDATES, day, 3) == \
        hi.select_rejoins(CANDIDATES, day, 3)


def test_different_dates_give_different_starting_points():
    starts = {hi.select_rejoins(CANDIDATES, date(2026, 12, 1) + timedelta(days=i), 3)[0]
              for i in range(10)}
    assert len(starts) > 1
    a, b = (hi.select_rejoins(CANDIDATES, date(2026, 12, 9) + timedelta(days=i), 3)
            for i in (0, 1))
    assert a != b and not set(a) & set(b)       # the next night starts where this one stopped


@pytest.mark.parametrize("count", [4, 7, 10, 11, 30])
def test_every_candidate_is_reached_over_len_over_three_consecutive_days(count):
    names = [f"X{i:03d}" for i in range(count)]
    for first in (date(2026, 12, 9), date(2027, 1, 1), date(2027, 3, 2)):
        reached = set()
        for day in range(math.ceil(count / 3)):
            night = hi.select_rejoins(names, first + timedelta(days=day), 3)
            assert len(night) == 3
            reached |= set(night)
        assert reached == set(names)


def test_few_candidates_are_all_taken_and_none_gives_none():
    assert hi.select_rejoins([], date(2026, 12, 9), 3) == []
    assert hi.select_rejoins(["B", "A"], date(2026, 12, 9), 3) == ["A", "B"]
    assert hi.select_rejoins(["C", "B", "A"], date(2026, 12, 9), 3) == ["A", "B", "C"]


def test_a_cap_of_zero_or_a_different_cap():
    assert hi.select_rejoins(CANDIDATES, date(2026, 12, 9), 0) == []
    assert len(hi.select_rejoins(CANDIDATES, date(2026, 12, 9), 5)) == 5
    with pytest.raises(ValueError):
        hi.select_rejoins(CANDIDATES, date(2026, 12, 9), -1)


# ── the parameter ───────────────────────────────────────────────────────────

def test_rejoin_per_night_is_read_from_the_block():
    assert hi.load_params({"history_incremental": {"rejoin_per_night": 0}}).rejoin_per_night == 0
    assert hi.load_params({"history_incremental": {"rejoin_per_night": 7}}).rejoin_per_night == 7
    assert hi.load_params({"history_incremental": {}}).rejoin_per_night == 3
    assert hi.load_params(None).rejoin_per_night == 3


@pytest.mark.parametrize("value", [-1, "3", 3.0, 2.5, True, None, []])
def test_rejoin_per_night_is_a_non_negative_integer(value):
    with pytest.raises(hi.IncrementalConfigError,
                       match="history_incremental.rejoin_per_night must be"):
        hi.load_params({"history_incremental": {"rejoin_per_night": value}})


def test_the_settings_example_documents_the_key():
    text = (Path(__file__).resolve().parents[1] / "config" / "settings.example.yaml").read_text(
        encoding="utf-8")
    assert "#   rejoin_per_night: 3" in text


# ── the counters ────────────────────────────────────────────────────────────

def test_the_counters_exist_and_the_result_maps_to_rejoined():
    assert {"rejoined", "rejoin_refused"} <= set(job.RUN_COUNTERS)
    assert job.counters_for(hi.REJOIN_ACTION, hi.REJOIN_REASON) == ["rejoined"]
    assert job.counters_for("RESEAM", "stored_history") == ["reseamed"]
    assert job.counters_for("SINGLE_PROVIDER_RECENT", "window_unchanged") == [
        "single_provider_recent"]


# ── the writer ──────────────────────────────────────────────────────────────

async def rejoin(env, day: date, alpaca="world", **kw):
    env.at(day)
    bars = env.world.alpaca() if alpaca == "world" else alpaca
    return await history.rejoin_single_provider(w.SYMBOL, START, day, bars, **kw)


async def refused(env, day: date, snapshot, **kw) -> str:
    """The attempt is refused (RejoinRefused, never another error), writes nothing, tells no one."""
    env.notify.reset_mock()
    with pytest.raises(history.RejoinRefused) as info:
        await rejoin(env, day, **kw)
    assert await env.snapshot() == snapshot
    env.notify.assert_not_called()
    return str(info.value)


@pytest.mark.parametrize("provider", ["tiingo", "yfinance"])
async def test_success_clears_the_basis_and_writes_prefix_and_sip(monkeypatch, engines, provider):
    env = await w.make_env(monkeypatch, engines)
    await seed(env, provider)
    day = w.wd(NIGHT, 1)
    env.notify.reset_mock()
    env.tiingo.reset_mock()
    result = await rejoin(env, day)
    assert (result.action, result.reason, result.provider) == ("REJOIN", "tiingo_prefix", None)
    assert result.stored == len(w.weekdays(START, day))
    # One Tiingo request: START .. the fifth SIP date (the provider's end is exclusive).
    env.tiingo.assert_awaited_once()
    assert env.tiingo.await_args.args == (w.SYMBOL, START, FIFTH + timedelta(days=1))
    env.yfinance.assert_not_called()                         # Tiingo only, even from yfinance
    rowmap = await env.rowmap()
    assert sorted(rowmap) == w.weekdays(START, day)
    tiingo_bars = {b["time"]: b for b in env.world.reply("tiingo", START, FIFTH)}
    for d, r in rowmap.items():
        if d < SEAM:
            tb = tiingo_bars[d.isoformat()]
            assert r.source == "tiingo" and float(r.close) == tb["close"]
            assert float(r.adj_factor) == tb["adj_factor"] and hs._as_utc(r.fetched_at) == env.now
        else:
            sip_bar = next(b for b in env.world.alpaca() if b["time"] == d.isoformat())
            assert r.source == "alpaca" and float(r.close) == sip_bar["close"]
            assert float(r.adj_factor) == sip_bar["adj_factor"]
    st = await env.state()
    assert st.basis_provider is None and st.basis_rebuilt_at is None
    assert (st.seam_date, st.old_source) == (SEAM, "tiingo")
    # The floor is what Tiingo's prefix showed; F is tonight.
    assert (st.floor_date, st.floor_provider, st.floor_requested_start) == (START, "tiingo", START)
    assert hs._as_utc(st.floor_checked_at) == env.now
    assert st.window_verified_through is None and st.window_verified_at is None
    async with env.factory() as db:
        tuples = history._row_tuples((await db.execute(
            w.select(M).where(M.symbol == w.SYMBOL).order_by(M.date))).scalars().all())
    assert verified_boundary(tuples, st.verified_seam()) == len(w.weekdays(START, SEAM)) - 1
    assert hs.stale_reasons(tuples, st.verified_seam()) is None
    assert await env.stale() is None
    env.notify.assert_called_once_with(w.SYMBOL)


@pytest.mark.parametrize("provider", ["tiingo", "yfinance"])
async def test_the_next_night_is_suffix_only_with_no_provider_request(monkeypatch, engines,
                                                                      provider):
    env = await w.make_env(monkeypatch, engines)
    await seed(env, provider)
    await rejoin(env, w.wd(NIGHT, 1))
    env.tiingo.reset_mock()
    forbid_providers(env)
    prefix_before = await env.rows(before=SEAM)
    result = await env.night(w.wd(NIGHT, 2))
    assert (result.action, result.reason) == ("SUFFIX_ONLY", "trusted")
    assert_no_provider_request(env)
    assert await env.rows(before=SEAM) == prefix_before
    assert (await env.night(w.wd(NIGHT, 3))).action == "SUFFIX_ONLY"
    assert_no_provider_request(env)
    assert await env.stale() is None


async def test_a_tiingo_error_leaves_a_byte_identical_snapshot(monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines)
    await seed(env)
    snapshot = await env.snapshot()
    env.tiingo_error = ProviderUnavailable("tiingo requests_per_day budget exhausted (2/2)")
    await refused(env, w.wd(NIGHT, 1), snapshot)
    env.tiingo.assert_awaited_once()
    env.yfinance.assert_not_called()


async def test_an_empty_tiingo_reply_is_refused_without_yfinance(monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines)
    await seed(env, "yfinance")
    snapshot = await env.snapshot()
    env.tiingo.side_effect = AsyncMock(return_value=[])
    await refused(env, w.wd(NIGHT, 1), snapshot)
    env.yfinance.assert_not_called()


async def test_a_seam_mismatch_leaves_a_byte_identical_snapshot(monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines, w.World(tiingo_bias=0.9))
    await seed(env)                                  # stored consistently with the biased Tiingo
    snapshot = await env.snapshot()
    message = await refused(env, w.wd(NIGHT, 1), snapshot)
    assert "adjusted seam differs" in message
    env.yfinance.assert_not_called()


async def test_a_prefix_that_omits_an_older_stored_date_is_refused(monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines)
    await seed(env)
    snapshot = await env.snapshot()
    omitted = date(2020, 6, 17)

    async def tiingo(symbol, start, end, *, strict_adjustments):
        return [b for b in env.world.reply("tiingo", start, end) if b["time"] != omitted.isoformat()]

    env.tiingo.side_effect = tiingo
    message = await refused(env, w.wd(NIGHT, 1), snapshot)
    assert "omits existing older dates" in message


async def test_a_prefix_that_stops_at_the_seam_is_refused(monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines)
    await seed(env)
    snapshot = await env.snapshot()

    async def tiingo(symbol, start, end, *, strict_adjustments):
        return [b for b in env.world.reply("tiingo", start, end) if b["time"] >= SEAM.isoformat()]

    env.tiingo.side_effect = tiingo
    await refused(env, w.wd(NIGHT, 1), snapshot)


async def test_the_stale_gate_rolls_the_write_back(monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines)
    await seed(env)
    snapshot = await env.snapshot()
    for reason in ("pre_action_fetch", "batch_step", "mixed_basis"):
        monkeypatch.setattr(hs, "stale_reasons", lambda rows, seam=None, r=reason:
                            hs.StaleReport(reasons=["jump", r], earliest=START))
        message = await refused(env, w.wd(NIGHT, 1), snapshot)
        assert "stale series" in message and reason in message
    env.yfinance.assert_not_called()


async def test_a_jump_alone_does_not_block(monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines)
    await seed(env)
    monkeypatch.setattr(hs, "stale_reasons",
                        lambda rows, seam=None: hs.StaleReport(reasons=["jump"], earliest=START))
    assert (await rejoin(env, w.wd(NIGHT, 1))).action == "REJOIN"


async def test_a_stored_day_the_sip_omits_is_refused_before_any_request(monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines)
    await seed(env)
    snapshot = await env.snapshot()
    day = w.wd(NIGHT, 1)
    env.at(day)
    bars = [b for b in env.world.alpaca() if b["time"] != "2020-08-12"]
    env.tiingo.reset_mock()
    message = await refused(env, day, snapshot, alpaca=bars)
    assert "omits existing retained dates" in message
    assert_no_provider_request(env)


@pytest.mark.parametrize("bars", [None, [], "four"])
async def test_no_usable_sip_reply_is_refused_before_any_request(monkeypatch, engines, bars):
    env = await w.make_env(monkeypatch, engines)
    await seed(env)
    snapshot = await env.snapshot()
    env.at(w.wd(NIGHT, 1))
    if bars == "four":                                   # fewer than five settled SIP dates
        bars = env.world.alpaca()[:4]
    env.tiingo.reset_mock()
    await refused(env, w.wd(NIGHT, 1), snapshot, alpaca=bars)
    assert_no_provider_request(env)


async def test_a_reply_from_another_provider_is_refused(monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines)
    await seed(env)
    snapshot = await env.snapshot()
    day = w.wd(NIGHT, 1)
    env.at(day)
    bars = [{**b, "source": "tiingo"} for b in env.world.alpaca()]
    env.tiingo.reset_mock()
    await refused(env, day, snapshot, alpaca=bars)
    assert_no_provider_request(env)


async def test_a_symbol_that_is_not_single_provider_is_refused_before_any_request(
        monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines)
    await env.night(w.SEED)                              # FULL: seam, tiingo prefix, no basis
    snapshot = await env.snapshot()
    env.tiingo.reset_mock()
    env.yfinance.reset_mock()
    await refused(env, w.wd(NIGHT, 1), snapshot)
    assert_no_provider_request(env)


async def test_a_symbol_without_state_is_refused(monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines)
    snapshot = await env.snapshot()
    await refused(env, w.wd(NIGHT, 1), snapshot)
    assert_no_provider_request(env)


async def test_a_refusal_then_success_on_a_later_night(monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines)
    await seed(env)
    snapshot = await env.snapshot()
    env.tiingo_error = ProviderUnavailable("down")
    await refused(env, w.wd(NIGHT, 1), snapshot)
    env.tiingo_error = None
    assert (await rejoin(env, w.wd(NIGHT, 2))).action == "REJOIN"
    assert (await env.state()).basis_provider is None


# ── the nightly run ─────────────────────────────────────────────────────────

LATER = date(2020, 9, 11)        # Friday: ten days after the seed, past 5.1's seven-day limit
# The nightly's shared settings switch the retry off; these runs use its default (three a night).
RETRY_SETTINGS = {"history_incremental": {"revalidate_days": 14, "revalidate_per_night": 10}}


async def seed_stale(env, symbol: str, provider: str = "tiingo", world=None) -> None:
    """A single-provider symbol seeded on the first night: on ``LATER`` its stored series is too
    old to return from stored history (5.1 condition 5), so only the Tiingo retry can rejoin."""
    env.settings = RETRY_SETTINGS
    env.worlds[symbol] = world or nr.World()
    env.night, env.now = nr.SEED, nr.et(nr.SEED)
    start = LATER - timedelta(days=365)           # the run's own window: no row before it
    bars = env.worlds[symbol].reply(provider, start, nr.SEED, nr.SEED)
    async with env.factory() as db:
        await hs._store_bars(symbol, bars, db)
        db.add(State(symbol=symbol, basis_provider=provider, basis_rebuilt_at=env.now,
                     window_verified_through=nr.SEED, window_verified_at=env.now,
                     floor_requested_start=start, floor_date=date.fromisoformat(bars[0]["time"]),
                     floor_provider=provider, floor_checked_at=env.now))
        await db.commit()


def spy_on_rejoin(env, *, check_untouched_on_refusal: bool = False) -> list:
    """Log every call of the nightly's rejoin attempt into ``env.log``; optionally check that a
    refused attempt left every row and state byte-identical."""
    real = job.rejoin_single_provider
    refusals = []

    async def logged(symbol, *args, **kwargs):
        env.log.append(("rejoin", symbol))
        before = await env.snapshot() if check_untouched_on_refusal else None
        try:
            return await real(symbol, *args, **kwargs)
        except Exception as exc:
            refusals.append((symbol, exc))
            if before is not None:
                assert await env.snapshot() == before
            raise
        finally:
            env.log.append(("rejoin_done", symbol))

    env.monkeypatch.setattr(job, "rejoin_single_provider", logged)
    return refusals


def rejoin_calls(env) -> list[str]:
    return [e[1] for e in env.log if e[0] == "rejoin"]


async def test_a_nightly_run_rejoins_the_rotation_window_last_in_pass_two(nightly):  # noqa: F811
    env = nightly
    names = [f"S{i}" for i in range(1, 6)]
    for name in names:
        await seed_stale(env, name)
    env.worlds["FFF"] = nr.World()                       # no state: FULL, in pass 2
    spy_on_rejoin(env)
    result = await env.run(LATER, ["FFF", *names])
    assert result.failed == 0 and result.errors == [], result.errors
    expected = hi.select_rejoins(names, LATER, 3)
    assert rejoin_calls(env) == expected and len(expected) == 3          # the cap
    # Last in pass 2: after every pass-1 and pass-2 update (and revalidation) of the night.
    first_rejoin = next(i for i, e in enumerate(env.log) if e[0] == "rejoin")
    assert all(i < first_rejoin for i, e in enumerate(env.log)
               if e[0] in ("update", "done", "rebuild", "batch"))
    assert ("update", "FFF", True, False) in env.log[:first_rejoin]
    state = job.get_ingestion_state()
    assert (state["rejoined"], state["rejoin_refused"]) == (3, 0)
    assert result.counters["rejoined"] == 3 and result.counters["rejoin_refused"] == 0
    for name in names:
        st = await env.state(name)
        if name in expected:
            assert st.basis_provider is None and (st.seam_date, st.old_source) == (nr.SEAM, "tiingo")
            assert st.window_verified_at is None
        else:
            assert st.basis_provider == "tiingo" and st.seam_date is None
    # Tiingo requests: five recent windows, FFF's full prefix, and one prefix per rejoin.
    assert state["tiingo_requests"] == 5 + 1 + 3
    assert env.tiingo_symbols()[-3:] == expected
    assert (result.rebuilt, result.seam_mismatch) == (0, 0)
    # Counted once, as the symbols pass 1 / pass 2 already counted.
    assert (result.alpaca_count, result.gapfill_count, result.single_provider_updated) == (1, 0, 5)
    # The next night: the three are SUFFIX_ONLY, and the other two, whose recent window was
    # verified tonight, now return from stored history (5.1) with no request and no retry.
    await env.run(w.wd(LATER, 1), names)
    state = job.get_ingestion_state()
    assert (state["suffix_only"], state["reseamed"], state["rejoined"]) == (3, 2, 0)
    assert rejoin_calls(env) == [] and env.tiingo_symbols() == []


async def test_every_candidate_is_reached_over_the_following_nights(nightly):  # noqa: F811
    env = nightly
    names = [f"S{i}" for i in range(1, 5)]
    for name in names:
        await seed_stale(env, name, world=nr.World(tiingo_bias=0.9))     # refused every night
    spy_on_rejoin(env)
    reached = []
    for day in (LATER, w.wd(LATER, 1)):
        await env.run(day, names)
        reached += rejoin_calls(env)
    assert len(rejoin_calls(env)) == 3 and set(reached) == set(names)    # ceil(4 / 3) = 2 nights


async def test_a_refused_attempt_leaves_a_byte_identical_snapshot_and_the_run_completes(
        nightly):  # noqa: F811
    env = nightly
    await seed_stale(env, "BAD", world=nr.World(tiingo_bias=0.9))        # seam check fails
    refusals = spy_on_rejoin(env, check_untouched_on_refusal=True)
    result = await env.run(LATER, ["BAD"])
    assert [s for s, _ in refusals] == ["BAD"]
    assert isinstance(refusals[0][1], history.RejoinRefused)
    state = job.get_ingestion_state()
    assert state["status"] == "completed" and state["error"] is None
    assert (state["rejoined"], state["rejoin_refused"]) == (0, 1)
    assert result.failed == 0 and result.errors == []                    # not a failed update
    assert (result.rebuilt, result.rebuild_refused, result.seam_mismatch) == (0, 0, 0)
    assert [e for e in env.log if e[0] == "rebuild"] == []
    st = await env.state("BAD")
    assert st.basis_provider == "tiingo" and st.seam_date is None        # still single-provider


async def test_a_yfinance_basis_symbol_is_a_candidate_but_only_tiingo_is_asked(nightly):  # noqa: F811
    env = nightly
    await seed_stale(env, "YYY", provider="yfinance")
    spy_on_rejoin(env)
    result = await env.run(LATER, ["YYY"])
    assert result.failed == 0, result.errors
    assert rejoin_calls(env) == ["YYY"] and job.get_ingestion_state()["rejoined"] == 1
    st = await env.state("YYY")
    assert st.basis_provider is None and (st.seam_date, st.old_source) == (nr.SEAM, "tiingo")
    rows = await env.rowmap("YYY")
    assert {r.source for d, r in rows.items() if d < nr.SEAM} == {"tiingo"}
    # yfinance was asked once, by the symbol's own full-window update in pass 1, never by the retry.
    log = env.log
    asked_after = [e for e in log[log.index(("rejoin", "YYY")):] if e[0] == "yfinance"]
    assert asked_after == []


async def test_a_symbol_already_reseamed_in_pass_one_is_not_retried(nightly):  # noqa: F811
    env = nightly
    await seed_stale(env, "RRR")                         # verified on the seed night
    spy_on_rejoin(env)
    result = await env.run(w.wd(nr.SEED, 1), ["RRR"])    # one day later: eligible for 5.1
    assert result.failed == 0, result.errors
    state = job.get_ingestion_state()
    assert state["reseamed"] == 1 and state["rejoined"] == 0 and state["rejoin_refused"] == 0
    assert rejoin_calls(env) == [] and env.tiingo_symbols() == []


async def test_a_symbol_without_sip_bars_is_not_retried(nightly):  # noqa: F811
    env = nightly
    await seed_stale(env, "NOSIP")
    real_batch = env._batch

    async def batch(chunk, start, end, *, client, strict_adjustments):
        got = await real_batch(chunk, start, end, client=client, strict_adjustments=strict_adjustments)
        got["NOSIP"] = []
        return got

    env.monkeypatch.setattr(job, "fetch_daily_bars_batch", batch)
    spy_on_rejoin(env)
    await env.run(LATER, ["NOSIP"])
    assert rejoin_calls(env) == []


async def test_a_symbol_outside_the_run_list_is_not_retried(nightly):  # noqa: F811
    env = nightly
    await seed_stale(env, "OUT")
    env.worlds["IN"] = nr.World()
    spy_on_rejoin(env)
    await env.run(LATER, ["IN"])
    assert rejoin_calls(env) == []


async def test_a_cap_of_zero_turns_the_retry_off(nightly):  # noqa: F811
    env = nightly
    await seed_stale(env, "SSS")
    env.settings = {"history_incremental": {"rejoin_per_night": 0}}
    spy_on_rejoin(env)
    await env.run(LATER, ["SSS"])
    assert rejoin_calls(env) == [] and job.get_ingestion_state()["rejoined"] == 0


async def test_no_room_in_the_tiingo_budget_skips_the_retry(nightly):  # noqa: F811
    env = nightly
    for name in ("S1", "S2"):
        await seed_stale(env, name)
    env.limits = nr.TWO_PER_DAY                          # the nightly stops after two requests
    spy_on_rejoin(env)
    result = await env.run(LATER, ["S1", "S2"])
    assert result.failed == 0, result.errors
    assert env.tiingo_symbols() == ["S1", "S2"]          # the two recent windows used it all
    assert rejoin_calls(env) == []                       # ensure_room refused before each attempt
    state = job.get_ingestion_state()
    assert state["rejoined"] == 0 and state["status"] == "completed"
    assert state["rejoin_refused"] == 2                  # skipped for want of room: counted refused
    assert (await env.state("S1")).basis_provider == "tiingo"


async def test_a_failing_basis_query_skips_the_retry_and_the_run_completes(nightly):  # noqa: F811
    env = nightly
    await seed_stale(env, "SSS")

    async def broken():
        raise RuntimeError("db unavailable")

    env.monkeypatch.setattr(job, "single_provider_symbols", broken)
    spy_on_rejoin(env)
    result = await env.run(LATER, ["SSS"])
    assert rejoin_calls(env) == []
    assert job.get_ingestion_state()["status"] == "completed" and result.failed == 0


# ── the queue mechanics, update_history mocked ──────────────────────────────

async def test_the_retry_runs_after_every_pass_two_entry_and_asks_the_budget_first(mocked):  # noqa: F811
    calls = mocked.calls
    names = ["A", "B", "C", "D", "NEW", "OLD"]

    async def update(symbol, *args, tiingo_allowed=True, revalidate=False, **kwargs):
        calls.append(("update", symbol, tiingo_allowed, revalidate))
        if symbol in {"A", "B", "C", "D"} and not tiingo_allowed:
            return history.HistoryUpdateResult(0, False, False, action="deferred",
                                               reason="SINGLE_PROVIDER_RECENT")
        if revalidate:
            return R("REVALIDATE", "revalidate")
        if symbol in {"A", "B", "C", "D"}:
            return R("SINGLE_PROVIDER_RECENT", "window_unchanged", provider="tiingo")
        return R("SUFFIX_ONLY", "trusted", revalidation_due=True,
                 prefix_age_days={"OLD": 200, "NEW": 100}[symbol])

    async def rejoin(symbol, *args, **kwargs):
        calls.append(("rejoin", symbol))
        return R(hi.REJOIN_ACTION, hi.REJOIN_REASON)

    rooms = []

    async def ensure_room(symbol, caller_name=None):
        rooms.append((symbol, caller_name))
        calls.append(("room", symbol))

    batch = {s: [{"time": "2020-07-27"}] for s in names}
    mocked.monkeypatch.setattr(job, "fetch_daily_bars_batch", AsyncMock(return_value=batch))
    mocked.monkeypatch.setattr(job, "update_history", update)
    mocked.monkeypatch.setattr(job, "rejoin_single_provider", rejoin)
    mocked.monkeypatch.setattr(budget, "ensure_room", ensure_room)
    mocked.monkeypatch.setattr(job, "single_provider_symbols", AsyncMock(return_value={
        s: {"provider": "tiingo"} for s in ("A", "B", "C", "D")}))
    await job.run_ingestion(names)
    picked = hi.select_rejoins(["A", "B", "C", "D"], date.today(), 3)
    last_update = max(i for i, c in enumerate(calls) if c[0] == "update")
    tail = calls[last_update + 1:]
    assert tail == [x for s in picked for x in (("room", s), ("rejoin", s))]
    assert ("update", "OLD", True, True) in calls[:last_update + 1]       # a revalidation ran
    assert {caller for _, caller in rooms} == {"nightly"}
    state = job.get_ingestion_state()
    assert (state["rejoined"], state["rejoin_refused"]) == (3, 0)


async def test_only_single_provider_symbols_with_sip_bars_and_not_reseamed_qualify(mocked):  # noqa: F811
    seen = []

    async def update(symbol, *args, tiingo_allowed=True, **kwargs):
        if symbol == "RES":
            return R(hi.RESEAM_ACTION, hi.RESEAM_REASON)
        return R("SUFFIX_ONLY", "trusted")

    async def rejoin(symbol, *args, **kwargs):
        seen.append(symbol)
        return R(hi.REJOIN_ACTION, hi.REJOIN_REASON)

    batch = {"RES": [{"time": "x"}], "SIP": [{"time": "x"}], "ALP": [{"time": "x"}],
             "NOSIP": [], "YF": [{"time": "x"}]}
    mocked.monkeypatch.setattr(job, "fetch_daily_bars_batch", AsyncMock(return_value=batch))
    mocked.monkeypatch.setattr(job, "update_history", update)
    mocked.monkeypatch.setattr(job, "rejoin_single_provider", rejoin)
    mocked.monkeypatch.setattr(budget, "ensure_room", AsyncMock())
    mocked.monkeypatch.setattr(job, "single_provider_symbols", AsyncMock(return_value={
        "RES": {"provider": "tiingo"},          # reseamed in pass 1 (a stale read still lists it)
        "SIP": {"provider": "tiingo"}, "NOSIP": {"provider": "tiingo"},
        "YF": {"provider": "yfinance"},
        "ELSEWHERE": {"provider": "tiingo"},    # not in tonight's list
    }))
    await job.run_ingestion(["RES", "SIP", "ALP", "NOSIP", "YF"])
    assert sorted(seen) == ["SIP", "YF"]


async def test_a_refusal_an_error_and_a_budget_refusal_never_stop_the_run(mocked):  # noqa: F811
    seen = []

    async def update(symbol, *args, **kwargs):
        return R("SUFFIX_ONLY", "trusted")

    async def rejoin(symbol, *args, **kwargs):
        seen.append(symbol)
        if symbol == "B":
            raise history.RejoinRefused("adjusted seam differs on 2020-07-27")
        if symbol == "C":
            raise RuntimeError("boom")
        return R(hi.REJOIN_ACTION, hi.REJOIN_REASON)

    async def ensure_room(symbol, caller_name=None):
        if symbol == "D":
            raise ProviderUnavailable("tiingo requests_per_day budget exhausted (2/2)")

    names = ["A", "B", "C", "D"]
    mocked.monkeypatch.setattr(job, "fetch_daily_bars_batch", AsyncMock(
        return_value={s: [{"time": "x"}] for s in names}))
    mocked.monkeypatch.setattr(job, "update_history", update)
    mocked.monkeypatch.setattr(job, "rejoin_single_provider", rejoin)
    mocked.monkeypatch.setattr(budget, "ensure_room", ensure_room)
    mocked.monkeypatch.setattr(job, "_load_settings",
                               lambda: {"history_incremental": {"rejoin_per_night": 4}})
    mocked.monkeypatch.setattr(job, "single_provider_symbols", AsyncMock(
        return_value={s: {"provider": "tiingo"} for s in names}))
    result = await job.run_ingestion(names)
    assert seen == ["A", "B", "C"]                      # D never reached the provider
    state = job.get_ingestion_state()
    assert state["status"] == "completed" and result.failed == 0
    assert (state["rejoined"], state["rejoin_refused"]) == (1, 3)    # refusal, error, no budget


@pytest.mark.parametrize("kwargs", [{"force_backfill": True}, {"rebuild": True}])
async def test_not_run_for_force_backfill_or_rebuild_runs(mocked, kwargs):  # noqa: F811
    rejoin = AsyncMock()
    basis = AsyncMock(return_value={"A": {"provider": "tiingo"}})
    mocked.monkeypatch.setattr(job, "fetch_daily_bars_batch", AsyncMock(
        return_value={"A": [{"time": "x"}]}))
    mocked.monkeypatch.setattr(job, "update_history", AsyncMock(return_value=R("FULL", "x")))
    mocked.monkeypatch.setattr(job, "rejoin_single_provider", rejoin)
    mocked.monkeypatch.setattr(job, "single_provider_symbols", basis)
    await job.run_ingestion(["A"], **kwargs)
    rejoin.assert_not_awaited()
    basis.assert_not_awaited()
    assert job.get_ingestion_state()["rejoined"] == 0
