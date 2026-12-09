"""A single-source or seam-less symbol returns to the normal group from stored history
(HISTORY-NIGHTLY-LIVE-FIXES plan 5.1).

The pure check (``history_incremental.reseam_from_stored``) is tested condition by condition: a
baseline that is eligible, and for each of the six conditions one fixture that breaks only that
condition. The writer, the next night and the nightly run use the provider worlds of
``test_history_incremental_writer`` / ``test_history_nightly_run``; every Tiingo / yfinance
fetcher is checked to be never awaited.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from tests import test_history_incremental_writer as w
from tests.test_history_nightly_run import nightly  # noqa: F401  (fixture)
from tests import test_history_nightly_run as nr
from app.models.ohlcv_daily import OhlcvDailyModel as M, OhlcvHistoryStateModel as State
from app.services import historical_store as hs
from app.services import history_backfill as history
from app.services import history_incremental as hi
from app.services import ingestion_job as job
from app.services.history_basis import verified_boundary

engines = w.engines

NIGHT = w.SEED               # Tuesday 2020-09-01, 20:00 ET
SEAM = w.SEAM
START = w.START
STEP_EVENT = date(2020, 8, 20)      # a Thursday inside the SIP series; P(E) = 08-19


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """The pure check and ``_validated`` read the module clock: NIGHT at 20:00 ET."""
    monkeypatch.setattr(hs, "_utcnow", lambda: w.et(NIGHT))


# ── pure fixtures ───────────────────────────────────────────────────────────

def sip(night: date = NIGHT, factor=lambda d: 1.0) -> list[dict]:
    return [w.bar(d, w.base_close(d), factor(d), "alpaca") for d in w.weekdays(SEAM, night)]


def row(d: date, source: str = "tiingo", *, factor=lambda d: 1.0, close=None, fetched=None):
    return (d, Decimal(str(w.base_close(d) if close is None else close)),
            None if factor(d) is None else Decimal(str(factor(d))),
            Decimal("1"), Decimal("0"), source, fetched or w.et(NIGHT))


def state(**over):
    values = dict(basis_provider="tiingo", basis_rebuilt_at=w.et(NIGHT), seam_date=None,
                  old_source=None, seam_signature=None, floor_date=START,
                  floor_provider="tiingo", floor_requested_start=START,
                  floor_checked_at=w.et(NIGHT), window_verified_through=NIGHT,
                  window_verified_at=w.et(NIGHT))
    values.update(over)
    return SimpleNamespace(**values)


def scenario(night: date = NIGHT, *, source: str = "tiingo", factor=lambda d: 1.0, **state_over):
    """(state, stored rows, SIP bars): eligible unless a test breaks one thing."""
    rows = [row(d, source, factor=factor) for d in w.weekdays(START, night)]
    return state(**state_over), rows, sip(night, factor)


def check(st, rows, bars, night: date = NIGHT, **kw):
    return hi.reseam_from_stored(st, rows, bars, START, w.et(night), end=night, **kw)


def edited(rows, d: date, **over):
    """``rows`` with the row of ``d`` rebuilt (``source``, ``close``, ``factor``)."""
    out = []
    for r in rows:
        if r[0] == d:
            r = row(d, over.get("source", r[5]), close=over.get("close", r[1]),
                    factor=lambda _d, f=over.get("factor", r[2]): f)
        out.append(r)
    return out


def minus(rows, first: date, last: date):
    return [r for r in rows if not first <= r[0] <= last]


def test_the_baseline_is_eligible():
    st, rows, bars = scenario()
    decision = check(st, rows, bars)
    assert decision.eligible and decision.reason == "stored_history"
    assert decision.seam == SEAM and decision.old_source == "tiingo"
    assert decision.verified_at == w.et(NIGHT)
    assert (decision.floor_date, decision.floor_provider, decision.floor_requested_start) == (
        START, "tiingo", START)


# ── scope and reply ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("st", [
    state(basis_provider=None, seam_date=SEAM, old_source="tiingo", seam_signature="x"),
    state(basis_provider="alpaca"),
])
def test_a_symbol_on_the_normal_path_is_out_of_scope(st):
    _, rows, bars = scenario()
    decision = check(st, rows, bars)
    assert (decision.eligible, decision.reason) == (False, "not_applicable")


def test_a_symbol_without_state_has_no_verification():
    _, rows, bars = scenario()
    assert check(None, rows, bars).reason == "not_verified"


def test_an_alpaca_basis_symbol_without_a_seam_is_in_scope():
    st, rows, bars = scenario(basis_provider=None, window_verified_at=None,
                              window_verified_through=None)
    assert check(st, rows, bars).eligible


@pytest.mark.parametrize("bars, reason", [
    ([], "empty_alpaca"),
    (None, "empty_alpaca"),
    ([{"time": "2020-08-03", "open": 1, "high": 1, "low": 1, "close": 0, "volume": 1,
       "adj_factor": 1, "source": "alpaca"}], "invalid_alpaca"),
])
def test_an_empty_or_invalid_reply_is_refused(bars, reason):
    st, rows, _ = scenario()
    assert check(st, rows, bars).reason == reason


def test_a_reply_from_another_provider_is_refused():
    st, rows, bars = scenario()
    assert check(st, rows, [{**b, "source": "tiingo"} for b in bars]).reason == "invalid_alpaca"


# ── condition 1: five current dates stored, including the first five ────────

def test_1_fewer_than_five_current_dates_refuse():
    night = w.wd(SEAM, 3)                            # four SIP dates, all stored
    st, rows, bars = scenario(night)
    assert len(bars) == 4 and check(st, rows, bars, night).reason == "few_current_dates"
    night = w.wd(SEAM, 4)
    st, rows, bars = scenario(night)
    assert check(st, rows, bars, night).eligible


def test_1_one_of_the_first_five_not_stored_refuses():
    st, rows, bars = scenario()
    assert check(st, minus(rows, w.wd(SEAM, 2), w.wd(SEAM, 2)), bars).reason == "reference_not_stored"
    # ...but a gap after the first five does not matter for this condition.
    assert check(st, minus(rows, w.wd(SEAM, 6), w.wd(SEAM, 6)), bars).eligible


# ── condition 2: one prefix source, no gap, reaching start or the floor ─────

@pytest.mark.parametrize("source", ["yfinance", "alpaca", "tiingo_legacy", None])
def test_2_two_prefix_sources_refuse(source):
    st, rows, bars = scenario()
    rows = edited(rows, date(2020, 6, 17), source=source)
    assert check(st, rows, bars).reason == "prefix_source"


def test_2_a_gap_over_seven_days_refuses():
    st, rows, bars = scenario()
    assert check(st, minus(rows, date(2020, 6, 10), date(2020, 6, 23)), bars).reason == "prefix_gap"
    # Exactly seven days (Monday 06-15 to Monday 06-22) is allowed, eight is not.
    assert check(st, minus(rows, date(2020, 6, 16), date(2020, 6, 19)), bars).eligible
    assert check(st, minus(rows, date(2020, 6, 16), date(2020, 6, 22)), bars).reason == "prefix_gap"


def test_2_the_gap_to_the_seam_counts():
    st, rows, bars = scenario()
    # Prefix ends 07-10; the first SIP date is 07-27: 17 days.
    assert check(st, minus(rows, date(2020, 7, 13), date(2020, 7, 24)), bars).reason == "prefix_gap"


def test_2_a_prefix_not_reaching_start_or_the_floor_refuses():
    st, rows, bars = scenario()
    short = minus(rows, START, date(2020, 6, 19))          # first stored: 06-22 > start + 7
    assert check(st, short, bars).reason == "prefix_short"
    # The recorded provider floor makes it complete.
    st_floor = state(floor_date=date(2020, 6, 22), floor_provider="tiingo")
    decision = check(st_floor, short, bars)
    assert decision.eligible and decision.floor_date == date(2020, 6, 22)
    assert check(state(floor_date=date(2020, 6, 22), floor_provider=None), short, bars
                 ).reason == "prefix_short"
    assert check(state(floor_date=date(2020, 6, 23), floor_provider="tiingo"), short, bars
                 ).reason == "prefix_short"


def test_2_reaching_start_plus_seven_days_is_enough():
    st, rows, bars = scenario()
    assert check(st, minus(rows, START, date(2020, 6, 5)), bars).eligible       # first 06-08
    assert check(st, minus(rows, START, date(2020, 6, 8)), bars).reason == "prefix_short"


def test_2_no_prefix_refuses():
    st, rows, bars = scenario()
    assert check(st, [r for r in rows if r[0] >= SEAM], bars).reason == "no_prefix"


@pytest.mark.parametrize("over", [{"factor": None}, {"factor": Decimal("0")}, {"close": 0}])
def test_2_an_unusable_prefix_row_refuses(over):
    st, rows, bars = scenario()
    assert check(st, edited(rows, date(2020, 6, 17), **over), bars).reason == "bad_stored_row"


# ── condition 3: every stored settled date from the seam on is in current ───

def test_3_a_stored_settled_date_missing_from_current_refuses():
    st, rows, bars = scenario()
    gone = date(2020, 8, 12)
    assert check(st, rows, [b for b in bars if b["time"] != gone.isoformat()]
                 ).reason == "settled_not_in_current"


def test_3_a_current_date_not_stored_is_fine():
    st, rows, bars = scenario()
    assert check(st, minus(rows, w.wd(SEAM, 7), w.wd(SEAM, 7)), bars).eligible


def test_3_an_unsettled_stored_date_is_not_required():
    night = date(2020, 9, 1)
    st, rows, bars = scenario(night)
    rows.append(row(date(2020, 9, 2)))                # the day's bar has not settled
    assert check(st, rows, bars, night).eligible


# ── condition 4: stored adjusted close agrees with the SIP's ────────────────

def test_4_one_date_off_by_more_than_half_a_percent_refuses():
    st, rows, bars = scenario()
    d = date(2020, 8, 12)
    close = w.base_close(d)
    assert check(st, edited(rows, d, close=close * 1.006), bars).reason == "adjusted_close_differs"
    assert check(st, edited(rows, d, close=close * 0.994), bars).reason == "adjusted_close_differs"
    assert check(st, edited(rows, d, close=close * 1.0049), bars).eligible   # one date within 0.5 %


def test_4_the_deviation_counts_on_every_non_alpaca_date_also_before_the_first_five():
    st, rows, bars = scenario()
    d = w.wd(SEAM, 9)
    assert check(st, edited(rows, d, close=w.base_close(d) * 1.006), bars).reason == (
        "adjusted_close_differs")


def test_4_a_median_deviation_over_a_tenth_of_a_percent_refuses():
    st, rows, bars = scenario()
    shifted = [row(r[0], close=float(r[1]) * 1.002) if r[0] >= SEAM else r for r in rows]
    assert check(st, shifted, bars).reason == "adjusted_close_median"
    mild = [row(r[0], close=float(r[1]) * 1.0009) if r[0] >= SEAM else r for r in rows]
    assert check(st, mild, bars).eligible


def test_4_a_few_larger_deviations_do_not_move_the_median():
    st, rows, bars = scenario()
    for d in (date(2020, 8, 4), date(2020, 8, 5), date(2020, 8, 6)):
        rows = edited(rows, d, close=w.base_close(d) * 1.004)
    assert check(st, rows, bars).eligible


def test_4_the_factor_is_part_of_the_stored_adjusted_close():
    st, rows, bars = scenario()
    d = date(2020, 8, 12)
    assert check(st, edited(rows, d, factor=Decimal("1.006")), bars).reason == (
        "adjusted_close_differs")
    # A yfinance row carries adjusted prices with factor 1.
    st_y, rows_y, bars_y = scenario(source="yfinance", basis_provider="yfinance",
                                    floor_provider="yfinance")
    assert check(st_y, rows_y, bars_y).eligible


def test_4_no_stored_non_alpaca_date_to_compare_refuses():
    st, rows, bars = scenario()
    only_alpaca = [r if r[0] < SEAM else row(r[0], "alpaca") for r in rows]
    assert check(st, only_alpaca, bars).reason == "no_stored_overlap"


def test_4_an_unusable_stored_overlap_row_refuses():
    st, rows, bars = scenario()
    assert check(st, edited(rows, date(2020, 8, 12), factor=None), bars).reason == "bad_stored_row"


def test_4_stored_alpaca_rows_are_not_compared():
    st, rows, bars = scenario()
    d = date(2020, 8, 12)
    # A stored Alpaca row (an IEX bar to be overwritten) may be far off.
    assert check(st, edited(rows, d, source="alpaca", close=w.base_close(d) * 1.2), bars).eligible


# ── condition 5: verified within seven calendar days ────────────────────────

def test_5_no_verification_refuses():
    st, rows, bars = scenario(window_verified_at=None, floor_checked_at=None)
    assert check(st, rows, bars).reason == "not_verified"


def test_5_the_window_anchor_wins_over_the_floor_check():
    old, fresh = w.et(NIGHT - timedelta(days=30)), w.et(NIGHT - timedelta(days=1))
    st, rows, bars = scenario(window_verified_at=fresh, floor_checked_at=old)
    decision = check(st, rows, bars)
    assert decision.eligible and decision.verified_at == fresh
    st, rows, bars = scenario(window_verified_at=old, floor_checked_at=fresh)
    assert check(st, rows, bars).reason == "stale_verification"


def test_5_the_floor_check_is_used_without_a_window_anchor():
    fresh = w.et(NIGHT - timedelta(days=3))
    st, rows, bars = scenario(window_verified_at=None, floor_checked_at=fresh)
    decision = check(st, rows, bars)
    assert decision.eligible and decision.verified_at == fresh


def test_5_seven_days_old_passes_and_eight_refuses():
    st, rows, bars = scenario(window_verified_at=w.et(NIGHT - timedelta(days=7)))
    assert check(st, rows, bars).eligible
    st, rows, bars = scenario(window_verified_at=w.et(NIGHT - timedelta(days=8)))
    assert check(st, rows, bars).reason == "stale_verification"


def test_5_the_new_york_date_decides():
    # 21:00 ET on 08-25 is already 08-26 in UTC; its ET date is 08-25: 7 days before NIGHT.
    st, rows, bars = scenario(window_verified_at=w.et(date(2020, 8, 25), 21))
    assert check(st, rows, bars).eligible
    st, rows, bars = scenario(window_verified_at=w.et(date(2020, 8, 24), 21))
    assert check(st, rows, bars).reason == "stale_verification"


# ── condition 6: no SIP event the stored series could have missed ───────────

def stepped(event: date, s: float = 0.99):
    """A factor that steps at ``event`` (factor(P(E)) / factor(E) = s), in both series."""
    return lambda d: s if d < event else 1.0


def test_6_a_lag_exposed_event_refuses():
    factor = stepped(STEP_EVENT)
    # P(E) = 08-19, E + L = 08-27: a series verified on 08-26 may have missed the event.
    st, rows, bars = scenario(factor=factor, window_verified_at=w.et(date(2020, 8, 26)))
    assert check(st, rows, bars).reason == "lag_window"
    st, rows, bars = scenario(factor=factor, window_verified_at=w.et(date(2020, 8, 27)))
    assert check(st, rows, bars).eligible
    st, rows, bars = scenario(factor=factor, window_verified_at=w.et(date(2020, 8, 25)))
    assert check(st, rows, bars).reason == "lag_window"


def test_6_an_event_after_the_verification_refuses():
    event = date(2020, 8, 31)                       # P(E) = 08-28
    st, rows, bars = scenario(factor=stepped(event), window_verified_at=w.et(date(2020, 8, 27)))
    assert check(st, rows, bars).reason == "event_after_verification"


def test_6_an_old_event_is_fine_and_so_is_rounding_noise():
    st, rows, bars = scenario(factor=stepped(STEP_EVENT))
    assert check(st, rows, bars).eligible
    # Factor noise below a cent of a hundred-dollar close is not an event.
    noisy = lambda d: 1.0 + (3e-5 if d.toordinal() % 2 else 0.0)        # noqa: E731
    st, rows, bars = scenario(window_verified_at=w.et(NIGHT - timedelta(days=1)))
    bars = [{**b, "adj_factor": noisy(date.fromisoformat(b["time"]))} for b in bars]
    rows = [r if r[0] < SEAM else row(r[0], factor=noisy) for r in rows]
    assert check(st, rows, bars).eligible


# ── the recorded floor ──────────────────────────────────────────────────────

def test_a_recorded_floor_is_kept_and_a_missing_one_is_taken_from_the_series():
    st, rows, bars = scenario(floor_date=date(2020, 5, 25), floor_provider="yfinance",
                              floor_requested_start=date(2020, 5, 1))
    decision = check(st, rows, bars)
    assert (decision.floor_date, decision.floor_provider, decision.floor_requested_start) == (
        date(2020, 5, 25), "yfinance", date(2020, 5, 1))
    st, rows, bars = scenario(floor_date=None, floor_provider=None, floor_requested_start=None)
    decision = check(st, rows, bars)
    assert (decision.floor_date, decision.floor_provider, decision.floor_requested_start) == (
        START, "tiingo", START)


# ── update_history: the writer ──────────────────────────────────────────────

async def seed(env, provider: str = "tiingo", *, basis: bool = True, floor: bool = True,
               night: date = NIGHT):
    """Rows of one provider from START to ``night`` as the last single-provider (or full-window)
    write left them, with the state that write records."""
    env.at(night)
    bars = env.world.reply(provider, START, night)
    async with env.factory() as db:
        await hs._store_bars(w.SYMBOL, bars, db)
        first = date.fromisoformat(bars[0]["time"])
        db.add(State(
            symbol=w.SYMBOL,
            basis_provider=provider if basis else None,
            basis_rebuilt_at=env.now if basis else None,
            window_verified_through=night if basis else None,
            window_verified_at=env.now if basis else None,
            floor_requested_start=START if floor else None,
            floor_date=first if floor else None,
            floor_provider=provider if floor else None,
            floor_checked_at=env.now))
        await db.commit()
    return first


def forbid_providers(env):
    env.tiingo.side_effect = AssertionError("Tiingo requested")
    env.yfinance.side_effect = AssertionError("yfinance requested")


def assert_no_provider_request(env):
    env.tiingo.assert_not_awaited()
    env.yfinance.assert_not_called()


@pytest.mark.parametrize("provider", ["tiingo", "yfinance"])
async def test_a_single_provider_symbol_returns_to_the_group(monkeypatch, engines, provider):
    env = await w.make_env(monkeypatch, engines)
    first = await seed(env, provider)
    forbid_providers(env)
    prefix_before = await env.rows(before=SEAM)
    seeded_at = env.now
    env.notify.reset_mock()
    day = w.wd(NIGHT, 1)
    result = await env.night(day)
    assert (result.action, result.reason, result.provider) == ("RESEAM", "stored_history", None)
    assert result.stored == len(w.weekdays(SEAM, day)) and not result.backfilled
    assert_no_provider_request(env)
    assert await env.rows(before=SEAM) == prefix_before          # raw, factor, fetched_at
    rowmap = await env.rowmap()
    assert sorted(rowmap) == w.weekdays(START, day)
    for d, r in rowmap.items():
        if d >= SEAM:
            sip_bar = next(b for b in env.world.alpaca() if b["time"] == d.isoformat())
            assert r.source == "alpaca" and float(r.close) == sip_bar["close"]
            assert float(r.adj_factor) == sip_bar["adj_factor"] and hs._as_utc(r.fetched_at) == env.now
        else:
            assert r.source == provider and hs._as_utc(r.fetched_at) == seeded_at
    st = await env.state()
    assert st.basis_provider is None and st.basis_rebuilt_at is None
    assert (st.seam_date, st.old_source) == (SEAM, provider)
    assert (st.floor_date, st.floor_provider, st.floor_requested_start) == (first, provider, START)
    assert hs._as_utc(st.floor_checked_at) == seeded_at
    assert st.window_verified_through is None and st.window_verified_at is None
    async with env.factory() as db:
        tuples = history._row_tuples((await db.execute(
            w.select(M).where(M.symbol == w.SYMBOL).order_by(M.date))).scalars().all())
    assert verified_boundary(tuples, st.verified_seam()) == len(prefix_before)
    assert hs.stale_reasons(tuples, st.verified_seam()) is None
    assert await env.stale() is None
    env.notify.assert_called_once_with(w.SYMBOL)


async def test_an_alpaca_basis_symbol_without_a_seam_returns_to_the_group(monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines)
    first = await seed(env, basis=False, floor=False)            # a full-window write
    forbid_providers(env)
    prefix_before = await env.rows(before=SEAM)
    day = w.wd(NIGHT, 1)
    result = await env.night(day)
    assert (result.action, result.reason, result.provider) == ("RESEAM", "stored_history", None)
    assert_no_provider_request(env)
    assert await env.rows(before=SEAM) == prefix_before
    st = await env.state()
    assert st.basis_provider is None and (st.seam_date, st.old_source) == (SEAM, "tiingo")
    # No floor was recorded: the first stored date, the source and `start`.
    assert (st.floor_date, st.floor_provider, st.floor_requested_start) == (first, "tiingo", START)
    assert await env.stale() is None


async def test_it_needs_no_tiingo_allowance(monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines)
    await seed(env)
    forbid_providers(env)
    result = await env.night(w.wd(NIGHT, 1), tiingo_allowed=False)
    assert result.action == "RESEAM"
    assert_no_provider_request(env)


async def test_the_next_night_is_suffix_only_with_no_provider_request(monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines)
    await seed(env)
    forbid_providers(env)
    await env.night(w.wd(NIGHT, 1))
    prefix_before = await env.rows(before=SEAM)
    st_before = await env.state()
    env.notify.reset_mock()
    result = await env.night(w.wd(NIGHT, 2))
    assert (result.action, result.reason) == ("SUFFIX_ONLY", "trusted")
    assert_no_provider_request(env)
    assert await env.rows(before=SEAM) == prefix_before
    st = await env.state()
    assert (st.seam_date, st.old_source, st.basis_provider) == (SEAM, "tiingo", None)
    assert hs._as_utc(st.floor_checked_at) == hs._as_utc(st_before.floor_checked_at)
    assert await env.stale() is None
    # And the night after that again.
    assert (await env.night(w.wd(NIGHT, 3))).action == "SUFFIX_ONLY"
    assert_no_provider_request(env)


# ── not eligible: exactly today's path ──────────────────────────────────────

async def test_an_ineligible_tiingo_symbol_is_deferred_as_before(monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines)
    await seed(env)

    async def drift(db):
        r = await db.get(M, (w.SYMBOL, date(2020, 8, 12)))
        r.close = r.close * Decimal("1.02")
    await env.mutate(drift)
    snapshot = await env.snapshot()
    result = await env.night(w.wd(NIGHT, 1), tiingo_allowed=False)
    assert (result.action, result.reason) == ("deferred", "SINGLE_PROVIDER_RECENT")
    assert_no_provider_request(env)
    assert await env.snapshot() == snapshot


@pytest.mark.parametrize("kwargs, deferred_kind", [
    ({"force_backfill": True}, "SINGLE_PROVIDER_FULL"),
    ({"alpaca": None}, "SINGLE_PROVIDER_RECENT"),
    ({"alpaca": []}, "SINGLE_PROVIDER_RECENT"),
])
async def test_force_backfill_and_a_missing_or_empty_reply_take_todays_path(
        monkeypatch, engines, kwargs, deferred_kind):
    env = await w.make_env(monkeypatch, engines)
    await seed(env)
    snapshot = await env.snapshot()
    result = await env.night(w.wd(NIGHT, 1), tiingo_allowed=False, **kwargs)
    assert (result.action, result.reason) == ("deferred", deferred_kind)
    assert_no_provider_request(env)
    assert await env.snapshot() == snapshot


async def test_a_current_single_provider_symbol_still_reports_current_without_a_reply(
        monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines)
    await seed(env)
    env.at(NIGHT)
    result = await history.update_history(w.SYMBOL, START, NIGHT, alpaca_bars=None)
    assert (result.action, result.reason) == ("SINGLE_PROVIDER_CURRENT", "current")


async def test_a_symbol_on_the_normal_path_is_not_reseamed(monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines)
    await env.night(w.SEED)                                  # FULL: seam, tiingo prefix
    env.tiingo.reset_mock()
    forbid_providers(env)
    result = await env.night(w.wd(NIGHT, 1))
    assert (result.action, result.reason) == ("SUFFIX_ONLY", "trusted")
    assert_no_provider_request(env)
    assert (await env.stale()) is None


# ── stale_reasons rolls the write back ──────────────────────────────────────

async def test_a_new_dividend_the_prefix_was_fetched_before_rolls_back(monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines)
    await seed(env)
    snapshot = await env.snapshot()
    env.notify.reset_mock()
    day = w.wd(NIGHT, 1)
    env.at(day)
    bars = env.world.alpaca()
    assert bars[-1]["time"] == day.isoformat()
    bars[-1] = {**bars[-1], "div_cash": 0.5}                # a dividend newer than the prefix
    result = await env.night(day, alpaca=bars, tiingo_allowed=False)
    assert (result.action, result.reason) == ("deferred", "SINGLE_PROVIDER_RECENT")
    assert await env.snapshot() == snapshot
    env.notify.assert_not_called()


@pytest.mark.parametrize("reason", ["pre_action_fetch", "batch_step", "mixed_basis"])
async def test_each_blocking_stale_reason_rolls_back(monkeypatch, engines, reason):
    env = await w.make_env(monkeypatch, engines)
    await seed(env)
    snapshot = await env.snapshot()
    env.notify.reset_mock()
    seen = []

    def stale(rows, seam=None):
        seen.append((len(list(rows)), seam))
        return hs.StaleReport(reasons=["jump", reason], earliest=START)

    monkeypatch.setattr(hs, "stale_reasons", stale)
    result = await env.night(w.wd(NIGHT, 1), tiingo_allowed=False)
    assert result.action == "deferred"
    assert seen and seen[0][1]["seam_date"] == SEAM           # the new seam, over every stored row
    assert await env.snapshot() == snapshot
    env.notify.assert_not_called()


async def test_a_jump_alone_does_not_block(monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines)
    await seed(env)
    monkeypatch.setattr(hs, "stale_reasons",
                        lambda rows, seam=None: hs.StaleReport(reasons=["jump"], earliest=START))
    result = await env.night(w.wd(NIGHT, 1), tiingo_allowed=False)
    assert result.action == "RESEAM"


async def test_a_rolled_back_alpaca_basis_symbol_takes_the_full_path(monkeypatch, engines):
    env = await w.make_env(monkeypatch, engines)
    await seed(env, basis=False, floor=False)
    monkeypatch.setattr(hs, "stale_reasons",
                        lambda rows, seam=None: hs.StaleReport(reasons=["batch_step"], earliest=START))
    day = w.wd(NIGHT, 1)
    result = await env.night(day, tiingo_allowed=False)
    assert (result.action, result.reason) == ("deferred", "FULL")
    result = await env.night(day, tiingo_allowed=True)          # the full path, after the rollback
    assert (result.action, result.reason) == ("FULL", "T1")


# ── the nightly run ─────────────────────────────────────────────────────────

SINGLE = "SSS"


async def seed_single(env, symbol: str = SINGLE, provider: str = "tiingo") -> None:
    env.worlds[symbol] = nr.World()
    env.night, env.now = nr.SEED, nr.et(nr.SEED)
    start = nr.SEED - timedelta(days=365)
    bars = env.worlds[symbol].reply(provider, start, nr.SEED, nr.SEED)
    async with env.factory() as db:
        await hs._store_bars(symbol, bars, db)
        db.add(State(symbol=symbol, basis_provider=provider, basis_rebuilt_at=env.now,
                     window_verified_through=nr.SEED, window_verified_at=env.now,
                     floor_requested_start=start, floor_date=date.fromisoformat(bars[0]["time"]),
                     floor_provider=provider, floor_checked_at=env.now))
        await db.commit()


async def prefix_tuples(env, since: date | None = None) -> list[tuple]:
    """The stored rows of SINGLE before the SIP seam (from ``since``), every column."""
    rows, _ = await env.snapshot()
    cols = [c.name for c in M.__table__.columns]
    return [t for t in rows if t[cols.index("symbol")] == SINGLE
            and (since or date.min) <= t[cols.index("date")] < nr.SEAM]


@pytest.mark.parametrize("provider", ["tiingo", "yfinance"])
async def test_a_nightly_run_reseams_a_single_provider_symbol_in_pass_one(nightly, provider):  # noqa: F811
    env = nightly
    await seed_single(env, provider=provider)
    day = w.wd(nr.SEED, 1)
    kept_from = day - timedelta(days=365)                 # the run prunes rows older than this
    prefix_before = await prefix_tuples(env, kept_from)
    assert len(prefix_before) > 100
    first = await env.run(day, [SINGLE])
    assert first.failed == 0 and first.errors == [], first.errors
    state_ = job.get_ingestion_state()
    assert state_["reseamed"] == 1 and first.counters["reseamed"] == 1
    # Booked as an Alpaca symbol, not as a single-provider update.
    assert (first.alpaca_count, first.gapfill_count, first.single_provider_updated) == (1, 0, 0)
    assert (first.rebuilt, first.seam_mismatch) == (0, 0)
    assert state_["tiingo_requests"] == 0 and state_["tiingo_bytes"] == 0
    assert env.tiingo_symbols() == [] and [e for e in env.log if e[0] == "yfinance"] == []
    assert [e[1:3] for e in env.log if e[0] == "update"] == [(SINGLE, False)]   # pass 1 only
    assert [e for e in env.log if e[0] == "rebuild"] == []
    for other in ("suffix_only", "prefix_refetched", "prefix_rescaled", "single_provider_recent",
                  "single_provider_skipped_current", "adjustment_changed"):
        assert state_[other] == 0, other
    st = await env.state(SINGLE)
    assert st.basis_provider is None and (st.seam_date, st.old_source) == (nr.SEAM, provider)
    assert await prefix_tuples(env, kept_from) == prefix_before
    # The next night: suffix only, still no provider request.
    second = await env.run(w.wd(nr.SEED, 2), [SINGLE])
    state_ = job.get_ingestion_state()
    assert second.failed == 0 and (state_["suffix_only"], state_["reseamed"]) == (1, 0)
    assert env.tiingo_symbols() == [] and state_["tiingo_requests"] == 0


def test_the_counter_is_in_the_run_counters_and_in_counters_for():
    assert "reseamed" in job.RUN_COUNTERS
    assert job.counters_for("RESEAM", "stored_history") == ["reseamed"]
    assert job.counters_for("SUFFIX_ONLY", "trusted") == ["suffix_only"]
