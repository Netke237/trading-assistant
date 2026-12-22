"""INCOME-SCANNER-T8 (#926): Gate 4 (entry timing) and Gate 5 (weekly RSI tier router).

Entry: a last-session drop of 5-10% or a 10-20% pullback from the recent high; otherwise
"wait for a red day" (kept visible in `waiting`). RSI tier on weekly RSI: 70+ wait, 60 OTM put,
50 ATM put, 40 and 30 "different instrument, not an income setup" (dropped at `rsi_tier`).
Completed bars only (today's forming bar ignored, as T7). After a swap the partner decides.
"""
from __future__ import annotations

import copy
import math
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.schemas.income import IncomeCandidate
from app.services import income_config, income_entry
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


def _bars(closes: list[float], highs: list[float] | None = None,
          end: date = date(2026, 12, 18)) -> list[dict]:
    highs = highs or closes
    return [{"time": d.isoformat(), "open": c, "high": h, "low": c, "close": c, "volume": 100}
            for d, c, h in zip(_trading_days(len(closes), end), closes, highs)]


def _linear(n: int) -> list[float]:
    return [100 + 0.3 * i for i in range(n)]


# Series of the plan's table (values measured once with the real code; RSI pinned via its tier).
NO_ENTRY = _bars(_linear(N))                                              # +0.10%, waits
ENTRY_ATM = _bars(_linear(N - 1) + [_linear(N - 1)[-1] * 0.94])           # -6.00%, weekly RSI ~53.5
_g2 = [100 * 1.002 ** i for i in range(N - 1)]
ENTRY_OTM = _bars(_g2 + [_g2[-1] * 0.93])                                 # -7.00%, weekly RSI ~64.1
_g3 = [100 * 1.003 ** i for i in range(N - 1)]
RSI_WAIT = _bars(_g3 + [_g3[-1] * 0.94])                                  # -6.00%, weekly RSI ~76.5
_w60 = [100 + 0.3 * i + 5 * math.sin(2 * math.pi * i / 60) for i in range(N - 1)]
BUY_SHARES = _bars(_w60 + [_w60[-1] * 0.94])                              # -6.00%, weekly RSI ~47.7
_w40 = [100 + 0.3 * i + 5 * math.sin(2 * math.pi * i / 40) for i in range(N - 6)]
PULLBACK_LONG_CALL = _bars(_w40 + [_w40[-1] * (1 - 0.025 * (j + 1)) for j in range(6)])  # 15% pullback


@pytest.fixture()
def cfg() -> dict:
    return copy.deepcopy(income_config.load_income_rules())


def _cand(symbol: str, mapped_from: str | None = None) -> IncomeCandidate:
    return IncomeCandidate(symbol=symbol, mapped_from=mapped_from, iv_status="pass",
                           weekly_green_clouds=3, daily_green_clouds=2)


def _gate(cfg, candidates, series: dict, now=NOW, calls: list | None = None):
    def candles_fn(_cfg, symbol, *, now):
        if calls is not None:
            calls.append(symbol)
        val = series[symbol]
        if isinstance(val, Exception):
            raise val
        return val
    return income_entry.apply_entry_gate(cfg, candidates, now=now, candles_fn=candles_fn)


def _flat_then(last_two: tuple[float, float]) -> list[dict]:
    """649 flat sessions at 100, the last two closes replaced: isolates the day change."""
    closes = [100.0] * (N - 2) + list(last_two)
    return _bars(closes, highs=[100.0] * N)


# ---------- Gate 4: day drop boundaries (inclusive, decided on the 2-decimal value) ----------

@pytest.mark.parametrize("last,change,hit", [
    (95.0, -5.0, True),     # exactly -5%
    (95.01, -4.99, False),
    (90.0, -10.0, True),    # exactly -10%
    (89.99, -10.01, False),
])
def test_day_drop_boundaries(cfg, last, change, hit):
    res = income_entry.evaluate_entry(cfg, _flat_then((100.0, last)), now=NOW)
    assert res["day_change_pct"] == change
    assert ("day_drop" in res["entry_triggers"]) is hit


def _pullback_series(last_close: float, high_age: int = 10) -> list[dict]:
    """Closes 80 then 90; one bar `high_age` sessions back has a HIGH of 100 (its close is 90);
    the last two closes equal `last_close`, so the day change is 0 and only the pullback can hit."""
    closes = [80.0] * (N - high_age - 1) + [90.0] * (high_age - 1) + [last_close, last_close]
    highs = list(closes)
    highs[-high_age - 1] = 100.0
    return _bars(closes, highs=highs)


@pytest.mark.parametrize("last,pullback,hit", [
    (90.0, 10.0, True),     # exactly 10%
    (90.01, 9.99, False),
    (80.0, 20.0, True),     # exactly 20%
    (79.99, 20.01, False),
])
def test_pullback_boundaries_from_the_highest_high(cfg, last, pullback, hit):
    res = income_entry.evaluate_entry(cfg, _pullback_series(last), now=NOW)
    assert res["day_change_pct"] == 0.0
    assert res["recent_high"] == 100.0  # a high, not a close: no close ever reached 100
    assert res["pullback_pct"] == pullback
    assert ("pullback" in res["entry_triggers"]) is hit
    assert "day_drop" not in res["entry_triggers"]


def test_pullback_window_comes_from_the_config(cfg):
    lookback = cfg["entry_timing"]["pullback_lookback_sessions"]
    inside = income_entry.evaluate_entry(cfg, _pullback_series(90.0, high_age=lookback - 1), now=NOW)
    assert inside["recent_high"] == 100.0 and inside["entry_triggers"] == ["pullback"]
    outside = income_entry.evaluate_entry(cfg, _pullback_series(90.0, high_age=lookback), now=NOW)
    assert outside["recent_high"] == 90.0 and outside["pullback_pct"] == 0.0
    assert outside["verdict"] == "wait_red_day"


# ---------- Gate 5: RSI tier boundaries (lower bounds from the config) ----------

@pytest.mark.parametrize("rsi,tier", [
    (70.0, "wait"), (69.99, "otm_put"), (60.0, "otm_put"), (59.99, "atm_put"),
    (50.0, "atm_put"), (49.99, "buy_shares"), (40.0, "buy_shares"), (39.99, "long_call"),
    (30.0, "long_call"), (29.99, "below_tiers"), (100.0, "wait"), (0.0, "below_tiers"),
])
def test_rsi_tier_boundaries(cfg, rsi, tier):
    assert income_entry.rsi_tier(cfg, rsi) == tier


def test_rsi_tier_bounds_come_from_the_config(cfg):
    cfg["rsi_tiers"]["wait_at_or_above"] = 75
    assert income_entry.rsi_tier(cfg, 72.0) == "otm_put"
    assert income_entry.rsi_tier(cfg, 75.0) == "wait"


# ---------- apply_entry_gate: placement on realistic series ----------

def test_no_red_day_waits_visibly_with_the_numbers(cfg):
    cands, waiting, dropped = _gate(cfg, [_cand("TSLA")], {"TSLA": NO_ENTRY})
    assert cands == [] and dropped == []
    assert [w.symbol for w in waiting] == ["TSLA"]
    assert waiting[0].reason == (
        "Wait for a red day: last session +0.10%, 0.00% below the 63-session high "
        "(entry needs a 5-10% one-day drop or a 10-20% pullback)")


def test_day_drop_with_atm_rsi_is_a_candidate_with_its_numbers(cfg):
    cands, waiting, dropped = _gate(cfg, [_cand("TSLA")], {"TSLA": ENTRY_ATM})
    assert (waiting, dropped) == ([], [])
    c = cands[0]
    assert c.symbol == "TSLA"
    assert c.day_change_pct == -6.0
    assert c.pullback_pct == 6.0
    assert c.entry_triggers == ["day_drop"]
    assert c.rsi_tier == "atm_put"
    assert 50 <= c.weekly_rsi < 60
    assert c.daily_rsi is not None and 0 <= c.daily_rsi <= 100
    assert c.recent_high == pytest.approx(100 + 0.3 * (N - 2))
    assert c.weekly_green_clouds == 3  # earlier gates' fields survive


def test_otm_tier_candidate(cfg):
    cands, _, _ = _gate(cfg, [_cand("AAPL")], {"AAPL": ENTRY_OTM})
    assert cands[0].rsi_tier == "otm_put" and 60 <= cands[0].weekly_rsi < 70
    assert cands[0].day_change_pct == -7.0


def test_rsi_70_or_above_waits(cfg):
    cands, waiting, dropped = _gate(cfg, [_cand("META")], {"META": RSI_WAIT})
    assert cands == [] and dropped == []
    r = waiting[0].reason
    assert r.startswith("Weekly RSI ") and ", daily RSI " in r and r.endswith(": 70 or above, wait")


def test_40_tier_is_a_different_instrument(cfg):
    cands, waiting, dropped = _gate(cfg, [_cand("AMZN")], {"AMZN": BUY_SHARES})
    assert cands == [] and waiting == []
    assert dropped[0].gate == "rsi_tier"
    assert dropped[0].reason.startswith("Weekly RSI ") and ", daily RSI " in dropped[0].reason
    assert dropped[0].reason.endswith(
        ": 40 to under 50 tier, buy the shares; different instrument, not an income setup")


def test_pullback_entry_with_30_tier_is_a_different_instrument(cfg):
    res = income_entry.evaluate_entry(cfg, PULLBACK_LONG_CALL, now=NOW)
    assert res["entry_triggers"] == ["pullback"] and res["pullback_pct"] == 15.0
    cands, waiting, dropped = _gate(cfg, [_cand("MSFT")], {"MSFT": PULLBACK_LONG_CALL})
    assert cands == [] and waiting == []
    assert dropped[0].gate == "rsi_tier"
    assert dropped[0].reason.endswith(
        ": 30 to under 40 tier, long-dated call; different instrument, not an income setup")


def test_candidates_are_ordered_by_lowest_weekly_rsi(cfg):
    cands, _, _ = _gate(cfg, [_cand("OTM"), _cand("ATM")], {"OTM": ENTRY_OTM, "ATM": ENTRY_ATM})
    assert [c.symbol for c in cands] == ["ATM", "OTM"]
    cands2, _, _ = _gate(cfg, [_cand("ATM"), _cand("OTM")], {"OTM": ENTRY_OTM, "ATM": ENTRY_ATM})
    assert [c.symbol for c in cands2] == ["ATM", "OTM"]


# ---------- the partner decides after a swap (ticket fixture) ----------

def test_partner_candles_decide_and_the_original_is_never_fetched(cfg):
    calls: list[str] = []
    cands, waiting, dropped = _gate(cfg, [_cand("NVDL", "NVDA")],
                                    {"NVDL": RSI_WAIT, "NVDA": ENTRY_ATM}, calls=calls)
    assert calls == ["NVDL"]
    assert cands == [] and dropped == []
    assert waiting[0].symbol == "NVDL" and waiting[0].reason.endswith("; mapped from NVDA")

    _, waiting2, _ = _gate(cfg, [_cand("NVDL", "NVDA")], {"NVDL": NO_ENTRY, "NVDA": ENTRY_ATM})
    assert waiting2[0].reason.startswith("Wait for a red day: last session +0.10%")
    assert waiting2[0].reason.endswith("; mapped from NVDA")

    cands3, _, _ = _gate(cfg, [_cand("NVDL", "NVDA")], {"NVDL": ENTRY_OTM, "NVDA": RSI_WAIT})
    assert cands3[0].symbol == "NVDL" and cands3[0].mapped_from == "NVDA"
    assert cands3[0].rsi_tier == "otm_put" and cands3[0].day_change_pct == -7.0


# ---------- completed bars only and data failures ----------

def test_todays_forming_bar_is_ignored(cfg):
    monday_noon = datetime(2026, 12, 21, 12, 0, tzinfo=ET)
    crash = {"time": "2026-12-21", "open": 200.0, "high": 200.0, "low": 200.0,
             "close": NO_ENTRY[-1]["close"] * 0.92, "volume": 100}
    cands, waiting, dropped = _gate(cfg, [_cand("TSLA")], {"TSLA": NO_ENTRY + [crash]},
                                    now=monday_noon)
    assert cands == [] and dropped == []
    assert waiting[0].reason.startswith("Wait for a red day: last session +0.10%")


def test_failing_fetch_drops_only_that_symbol(cfg):
    cands, waiting, dropped = _gate(cfg, [_cand("IWM"), _cand("TSLA")],
                                    {"IWM": RuntimeError("down"), "TSLA": ENTRY_ATM})
    assert [c.symbol for c in cands] == ["TSLA"]
    assert [(d.symbol, d.gate, d.reason) for d in dropped] == [
        ("IWM", "entry_timing", "daily candles unavailable")]


def test_missing_previous_session_is_dropped_not_shown_as_a_day_change(cfg):
    gap = [b for b in ENTRY_ATM if b["time"] != "2026-12-17"]
    cands, waiting, dropped = _gate(cfg, [_cand("TSLA")], {"TSLA": gap})
    assert cands == [] and waiting == []
    assert dropped[0].gate == "entry_timing"
    assert dropped[0].reason.startswith("previous session bar missing")


def test_history_shorter_than_the_pullback_window_is_dropped(cfg):
    lookback = cfg["entry_timing"]["pullback_lookback_sessions"]
    short = ENTRY_ATM[-(lookback - 1):]
    cands, waiting, dropped = _gate(cfg, [_cand("TSLA")], {"TSLA": short})
    assert cands == [] and waiting == []
    assert dropped[0].gate == "entry_timing"
    assert f"{lookback}-session pullback window" in dropped[0].reason


def test_stale_history_is_dropped(cfg):
    stale = [b for b in ENTRY_ATM if b["time"] <= "2026-12-11"]
    _, _, dropped = _gate(cfg, [_cand("TSLA")], {"TSLA": stale})
    assert dropped[0].gate == "entry_timing" and "stale" in dropped[0].reason
