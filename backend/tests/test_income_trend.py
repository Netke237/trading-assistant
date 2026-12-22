"""INCOME-SCANNER-T7 (#925): Gate 3, the stock trend gate (weekly and daily Ripster clouds).

Weekly under the minimum green clouds -> paused; daily under the minimum -> waiting ("hold off
today"); missing, stale, short or corrupt history -> dropped at the `trend` gate. After a T6
swap, the partner's candles decide (the original is never fetched).
"""
from __future__ import annotations

import copy
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.schemas.income import IncomeCandidate
from app.services import income_config, income_trend
from app.services.history_gap_detector import is_nyse_trading_day

ET = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 20, 15, 0, tzinfo=ET)  # Sunday: completed week and session end 2026-12-18
N = 650


def _trading_days(n: int, end: date = date(2026, 12, 18)) -> list[date]:
    out: list[date] = []
    cur = end
    while len(out) < n:
        if is_nyse_trading_day(cur):
            out.append(cur)
        cur -= timedelta(days=1)
    return out[::-1]


def _bars(closes: list[float], end: date = date(2026, 12, 18)) -> list[dict]:
    return [{"time": d.isoformat(), "open": c, "high": c, "low": c, "close": c, "volume": 100}
            for d, c in zip(_trading_days(len(closes), end), closes)]


def rising(n: int = N, end: date = date(2026, 12, 18)) -> list[dict]:
    return _bars([100 + i * 0.3 for i in range(n)], end)


def falling(n: int = N) -> list[dict]:
    return _bars([400 - i * 0.3 for i in range(n)])


def rise_then_drop() -> list[dict]:
    """Long climb, then 20 sessions down 0.6% of the top each: weekly 2 of 3 green, daily 1 of 3."""
    closes = [100 + i * 0.3 for i in range(N - 20)]
    top = closes[-1]
    closes += [top - (j + 1) * top * 0.006 for j in range(20)]
    return _bars(closes)


@pytest.fixture()
def cfg() -> dict:
    return copy.deepcopy(income_config.load_income_rules())


def _cand(symbol: str, mapped_from: str | None = None) -> IncomeCandidate:
    return IncomeCandidate(symbol=symbol, mapped_from=mapped_from, iv_status="pass")


def _gate(cfg, candidates, series: dict, now=NOW, calls: list | None = None):
    def candles_fn(_cfg, symbol, *, now):
        if calls is not None:
            calls.append(symbol)
        val = series[symbol]
        if isinstance(val, Exception):
            raise val
        return val
    return income_trend.apply_trend_gate(cfg, candidates, now=now, candles_fn=candles_fn)


def test_rising_stock_passes_with_both_green_counts(cfg):
    cands, paused, waiting, dropped = _gate(cfg, [_cand("TSLA")], {"TSLA": rising()})
    assert [c.symbol for c in cands] == ["TSLA"]
    assert cands[0].weekly_green_clouds == 3
    assert cands[0].daily_green_clouds == 3
    assert (paused, waiting, dropped) == ([], [], [])


def test_weekly_red_goes_to_paused_with_the_reason(cfg):
    cands, paused, waiting, dropped = _gate(cfg, [_cand("TSLA")], {"TSLA": falling()})
    assert cands == [] and waiting == [] and dropped == []
    assert [(p.symbol, p.reason) for p in paused] == [
        ("TSLA", "Weekly trend red: 0 of 3 Ripster clouds green (need at least 2)")]


def test_daily_red_holds_off_today_in_waiting(cfg):
    cands, paused, waiting, dropped = _gate(cfg, [_cand("QQQ")], {"QQQ": rise_then_drop()})
    assert cands == [] and paused == [] and dropped == []
    assert [w.symbol for w in waiting] == ["QQQ"]
    assert waiting[0].reason == (
        "Daily trend red: 1 of 3 Ripster clouds green (need at least 2); hold off today")


def test_weekly_red_wins_over_daily_red(cfg):
    _c, paused, waiting, _d = _gate(cfg, [_cand("TSLA")], {"TSLA": falling()})
    assert [p.symbol for p in paused] == ["TSLA"]
    assert waiting == []


def test_partner_candles_decide_after_a_swap_and_the_original_is_never_fetched(cfg):
    calls: list[str] = []
    cands, paused, _w, _d = _gate(cfg, [_cand("NVDL", mapped_from="NVDA")],
                                  {"NVDL": falling(), "NVDA": rising()}, calls=calls)
    assert cands == []
    assert [p.symbol for p in paused] == ["NVDL"]
    assert paused[0].reason.endswith("; mapped from NVDA")
    assert calls == ["NVDL"]

    cands, paused, waiting, dropped = _gate(cfg, [_cand("NVDL", mapped_from="NVDA")],
                                            {"NVDL": rising(), "NVDA": falling()})
    assert [c.symbol for c in cands] == ["NVDL"]
    assert cands[0].mapped_from == "NVDA"
    assert (paused, waiting, dropped) == ([], [], [])


def test_short_history_is_dropped_at_the_trend_gate(cfg):
    _c, _p, _w, dropped = _gate(cfg, [_cand("FBL")], {"FBL": rising(300)})
    assert [(d.symbol, d.gate) for d in dropped] == [("FBL", "trend")]
    assert "weekly history insufficient" in dropped[0].reason


def test_stale_history_is_dropped_at_the_trend_gate(cfg):
    stale = [b for b in rising() if b["time"] <= "2026-12-11"]
    _c, _p, _w, dropped = _gate(cfg, [_cand("TSLA")], {"TSLA": stale})
    assert [(d.symbol, d.gate) for d in dropped] == [("TSLA", "trend")]
    assert "stale" in dropped[0].reason


def test_daily_bars_behind_the_last_session_are_dropped_even_when_weekly_is_current(cfg):
    # Wednesday 15:00: the last completed week ends Fri 12-11 (weekly is current), but the last
    # completed session is Tue 12-15, so daily bars ending 12-11 are stale.
    wednesday = datetime(2026, 12, 16, 15, 0, tzinfo=ET)
    _c, _p, _w, dropped = _gate(cfg, [_cand("TSLA")], {"TSLA": rising(end=date(2026, 12, 11))},
                                now=wednesday)
    assert [(d.symbol, d.gate) for d in dropped] == [("TSLA", "trend")]
    assert dropped[0].reason == "daily bars are stale (latest bar 2026-12-11, expected session 2026-12-15)"


def test_a_failing_fetch_drops_only_that_symbol(cfg):
    cands, _p, _w, dropped = _gate(cfg, [_cand("AAA"), _cand("TSLA")],
                                   {"AAA": RuntimeError("Tradier down"), "TSLA": rising()})
    assert [c.symbol for c in cands] == ["TSLA"]
    assert [(d.symbol, d.gate, d.reason) for d in dropped] == [
        ("AAA", "trend", "daily candles unavailable")]


def test_empty_candles_are_dropped(cfg):
    _c, _p, _w, dropped = _gate(cfg, [_cand("TSLA")], {"TSLA": []})
    assert [(d.symbol, d.gate, d.reason) for d in dropped] == [
        ("TSLA", "trend", "daily candles unavailable")]


def test_corrupt_candles_are_dropped(cfg):
    bars = rising()
    bars[-5] = {**bars[-5], "close": float("nan")}
    _c, _p, _w, dropped = _gate(cfg, [_cand("TSLA")], {"TSLA": bars})
    assert [(d.symbol, d.gate) for d in dropped] == [("TSLA", "trend")]
    assert dropped[0].reason.startswith("daily candles invalid")


def test_todays_forming_bar_is_ignored_during_the_session(cfg):
    monday_noon = datetime(2026, 12, 21, 12, 0, tzinfo=ET)
    bars = rising() + [{"time": "2026-12-21", "open": 10.0, "high": 10.0, "low": 10.0,
                        "close": 10.0, "volume": 100}]
    cands, paused, waiting, dropped = _gate(cfg, [_cand("TSLA")], {"TSLA": bars}, now=monday_noon)
    assert [c.symbol for c in cands] == ["TSLA"]
    assert (cands[0].weekly_green_clouds, cands[0].daily_green_clouds) == (3, 3)
    assert (paused, waiting, dropped) == ([], [], [])


def test_weekly_threshold_comes_from_the_config(cfg):
    _c, paused, waiting, _d = _gate(cfg, [_cand("QQQ")], {"QQQ": rise_then_drop()})
    assert paused == [] and [w.symbol for w in waiting] == ["QQQ"]  # weekly 2 of 3 passes at 2

    cfg["ripster"]["weekly_green_clouds_min"] = 3
    _c, paused, waiting, _d = _gate(cfg, [_cand("QQQ")], {"QQQ": rise_then_drop()})
    assert waiting == []
    assert [(p.symbol, p.reason) for p in paused] == [
        ("QQQ", "Weekly trend red: 2 of 3 Ripster clouds green (need at least 3)")]


def test_candidate_order_is_kept(cfg):
    cands, *_ = _gate(cfg, [_cand("TSLA"), _cand("QQQ"), _cand("NVDL", "NVDA")],
                      {"TSLA": rising(), "QQQ": rising(), "NVDL": rising()})
    assert [c.symbol for c in cands] == ["TSLA", "QQQ", "NVDL"]
