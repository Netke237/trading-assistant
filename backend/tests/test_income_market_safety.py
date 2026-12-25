"""INCOME-SCANNER-T3 (#921): market-safety gate tests."""
from __future__ import annotations

import copy
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.services import income_config, income_market_safety

ET = ZoneInfo("America/New_York")
BACKEND = Path(__file__).resolve().parent.parent


def _cfg() -> dict:
    return copy.deepcopy(income_config.load_income_rules())


def _qqq_daily_through(end_day: date, *, trend: str = "up", trading_days: int = 550) -> list[dict]:
    """Build `trading_days` Mon-Fri bars ending on `end_day`."""
    days: list[date] = []
    cur = end_day
    while len(days) < trading_days:
        if cur.weekday() < 5:
            days.append(cur)
        cur -= timedelta(days=1)
    days.reverse()
    out = []
    for i, d in enumerate(days):
        c = 300.0 + i * 0.4 if trend == "up" else 600.0 - i * 0.4
        out.append({"time": d.isoformat(), "open": c, "high": c + 1.0, "low": c - 1.0, "close": c, "volume": 1_000_000})
    return out


def _vix_pair(prev_d: str, prev_c: float, last_d: str, last_c: float) -> list[dict]:
    return [
        {"time": prev_d, "open": prev_c, "high": prev_c, "low": prev_c, "close": prev_c, "volume": 0},
        {"time": last_d, "open": last_c, "high": last_c, "low": last_c, "close": last_c, "volume": 0},
    ]


NOW_SUN = datetime(2026, 12, 20, 15, 0, tzinfo=ET)  # last completed week: W51 ending Fri 2026-12-18


def test_safe_market_returns_safe_and_cash_reserve_text():
    cfg = _cfg()
    safety = income_market_safety.evaluate_market_safety(
        cfg,
        qqq_daily=_qqq_daily_through(date(2026, 12, 18), trend="up"),
        vix_daily=_vix_pair("2026-12-17", 15.0, "2026-12-18", 15.5),
        now=NOW_SUN,
    )
    assert safety.verdict == "safe"
    assert safety.reasons == []
    assert safety.qqq_weekly_green_clouds == 3
    assert safety.vix_latest == 15.5
    assert safety.vix_change_pct == 3.33
    assert safety.macro_events_out_of_date is False
    assert "20%" in safety.cash_reserve_text and "40%" in safety.cash_reserve_text


def test_qqq_weekly_red_stops_scan():
    cfg = _cfg()
    safety = income_market_safety.evaluate_market_safety(
        cfg,
        qqq_daily=_qqq_daily_through(date(2026, 12, 18), trend="down"),
        vix_daily=_vix_pair("2026-12-17", 15.0, "2026-12-18", 15.0),
        now=NOW_SUN,
    )
    assert safety.verdict == "unsafe"
    assert safety.qqq_weekly_green_clouds == 0
    assert any("qqq" in r.lower() for r in safety.reasons)


def test_qqq_insufficient_history_fails_closed():
    cfg = _cfg()
    safety = income_market_safety.evaluate_market_safety(
        cfg,
        qqq_daily=_qqq_daily_through(date(2026, 12, 18), trend="up", trading_days=250),
        vix_daily=_vix_pair("2026-12-17", 15.0, "2026-12-18", 15.0),
        now=NOW_SUN,
    )
    assert safety.verdict == "unsafe"
    assert any("cloud4" in r.lower() or "insufficient" in r.lower() for r in safety.reasons)


def test_qqq_partial_mid_week_bars_are_dropped():
    cfg = _cfg()
    # On Wed 2026-12-23 12:00 ET, expected completed week is W51 (Fri 2026-12-18).
    # Crash on Mon-Tue (W52) must NOT pollute W51 completed weekly clouds.
    now_wed = datetime(2026, 12, 23, 12, 0, tzinfo=ET)
    rows = _qqq_daily_through(date(2026, 12, 18), trend="up") + [
        {"time": "2026-12-21", "open": 500, "high": 500, "low": 10, "close": 10, "volume": 100},
        {"time": "2026-12-22", "open": 10, "high": 10, "low": 10, "close": 10, "volume": 100},
    ]
    safety = income_market_safety.evaluate_market_safety(
        cfg,
        qqq_daily=rows,
        vix_daily=_vix_pair("2026-12-21", 15.0, "2026-12-22", 15.0),
        now=now_wed,
    )
    assert safety.verdict == "safe"
    assert safety.qqq_weekly_green_clouds == 3


def test_qqq_stale_weekly_bars_fail_closed():
    cfg = _cfg()
    safety = income_market_safety.evaluate_market_safety(
        cfg,
        qqq_daily=_qqq_daily_through(date(2026, 12, 11), trend="up"),  # W50, stale on Sun W51
        vix_daily=_vix_pair("2026-12-17", 15.0, "2026-12-18", 15.0),
        now=NOW_SUN,
    )
    assert safety.verdict == "unsafe"
    assert any("stale" in r.lower() for r in safety.reasons)


def test_qqq_incomplete_final_week_fails_closed():
    cfg = _cfg()
    # Same ISO week W51 as Sun 2026-12-20, but ends Thu 2026-12-17 (missing Fri 2026-12-18 close).
    safety_thu = income_market_safety.evaluate_market_safety(
        cfg,
        qqq_daily=_qqq_daily_through(date(2026, 12, 17), trend="up"),
        vix_daily=_vix_pair("2026-12-17", 15.0, "2026-12-18", 15.0),
        now=NOW_SUN,
    )
    assert safety_thu.verdict == "unsafe"
    assert safety_thu.qqq_weekly_green_clouds is None
    assert any("2026-12-17" in r and "2026-12-18" in r for r in safety_thu.reasons)

    # Holiday Friday week (Christmas 2026): Thu 2026-12-24 IS the final trading day of W52.
    now_xmas_sun = datetime(2026, 12, 27, 15, 0, tzinfo=ET)
    safety_xmas = income_market_safety.evaluate_market_safety(
        cfg,
        qqq_daily=_qqq_daily_through(date(2026, 12, 24), trend="up"),
        vix_daily=_vix_pair("2026-12-23", 15.0, "2026-12-24", 15.0),
        now=now_xmas_sun,
    )
    assert safety_xmas.verdict == "safe"
    assert safety_xmas.qqq_weekly_green_clouds == 3

    # Missing Thu 2026-12-24 (ends Wed 2026-12-23) in W52 must fail closed.
    safety_xmas_wed = income_market_safety.evaluate_market_safety(
        cfg,
        qqq_daily=_qqq_daily_through(date(2026, 12, 23), trend="up"),
        vix_daily=_vix_pair("2026-12-23", 15.0, "2026-12-24", 15.0),
        now=now_xmas_sun,
    )
    assert safety_xmas_wed.verdict == "unsafe"
    assert safety_xmas_wed.qqq_weekly_green_clouds is None
    assert any("2026-12-23" in r and "2026-12-24" in r for r in safety_xmas_wed.reasons)


def test_qqq_corrupt_trailing_bar_and_unsorted_fail_closed():
    cfg = _cfg()
    rows = _qqq_daily_through(date(2026, 12, 18), trend="up")
    bad = rows + [{"time": "bad-date", "open": 1, "high": 1, "low": 1, "close": 1}]
    safety = income_market_safety.evaluate_market_safety(
        cfg, qqq_daily=bad, vix_daily=_vix_pair("2026-12-17", 15.0, "2026-12-18", 15.0), now=NOW_SUN,
    )
    assert safety.verdict == "unsafe"
    assert any("invalid" in r.lower() for r in safety.reasons)


def test_vix_exact_decimal_boundary_and_calm_below():
    cfg = _cfg()
    # In IEEE 754 float: ((19.2 - 16.0) / 16.0) * 100.0 == 19.999999999999996!
    exact = income_market_safety.check_vix_spike(_vix_pair("2026-12-17", 16.0, "2026-12-18", 19.2), 20, now=NOW_SUN)
    assert exact["ok"] is True
    assert exact["spiking"] is True
    assert exact["change_pct"] == 20.0

    below = income_market_safety.check_vix_spike(_vix_pair("2026-12-17", 16.0, "2026-12-18", 19.19), 20, now=NOW_SUN)
    assert below["ok"] is True
    assert below["spiking"] is False
    assert below["change_pct"] == 19.94


def test_vix_rejects_missing_prior_session_and_non_adjacent_gap():
    # Tue 10:00 ET missing Monday bar -> stale (T3-R3-F1).
    now_tue = datetime(2026, 12, 22, 10, 0, tzinfo=ET)
    stale = income_market_safety.check_vix_spike(_vix_pair("2026-12-17", 15.0, "2026-12-18", 15.5), 20, now=now_tue)
    assert stale["ok"] is False

    # Tue live quote paired with Friday close (missing Monday bar) -> gap rejected (T3-R3-F2).
    gap = income_market_safety.check_vix_spike(
        _vix_pair("2026-12-17", 15.0, "2026-12-18", 16.0),
        20,
        now=now_tue,
        live_vix={"last": 18.5, "trade_date": date(2026, 12, 22)},
    )
    assert gap["ok"] is False

    # Good Friday holiday (Thu 2026-04-02 -> Mon 2026-04-06) passes adjacency!
    now_mon = datetime(2026, 4, 6, 17, 0, tzinfo=ET)
    hol = income_market_safety.check_vix_spike(_vix_pair("2026-04-02", 15.0, "2026-04-06", 15.5), 20, now=now_mon)
    assert hol["ok"] is True and hol["spiking"] is False

    # Black Friday early close at 13:00 ET: at 14:00 ET, Wed bar is stale (T3-R4-F1).
    now_bf = datetime(2026, 11, 27, 14, 0, tzinfo=ET)
    bf_stale = income_market_safety.check_vix_spike(_vix_pair("2026-11-24", 15.0, "2026-11-25", 15.5), 20, now=now_bf)
    assert bf_stale["ok"] is False


def test_vix_live_quote_catches_intraday_spike_and_ignores_weekend_rollover():
    # Mon 11:00 ET: daily ends Fri 14.8, live quote Mon 20.0 -> +35.14% spike.
    now_mon_am = datetime(2026, 12, 21, 11, 0, tzinfo=ET)
    sp = income_market_safety.check_vix_spike(
        _vix_pair("2026-12-17", 14.5, "2026-12-18", 14.8),
        20,
        now=now_mon_am,
        live_vix={"last": 20.0, "prev_close": 20.0, "trade_date": date(2026, 12, 21)},
    )
    assert sp["ok"] is True and sp["spiking"] is True and sp["change_pct"] == 35.14

    # Tue 08:00 ET pre-market: daily has Fri 14.8 -> Mon 20.0, quote rolled prevclose=20.0.
    now_tue_pre = datetime(2026, 12, 22, 8, 0, tzinfo=ET)
    ro = income_market_safety.check_vix_spike(
        _vix_pair("2026-12-18", 14.8, "2026-12-21", 20.0),
        20,
        now=now_tue_pre,
        live_vix={"last": 20.0, "prev_close": 20.0, "trade_date": date(2026, 12, 21)},
    )
    assert ro["ok"] is True and ro["spiking"] is True and ro["change_pct"] == 35.14

    # Empty vix_daily fails closed even if live_vix is present.
    empty = income_market_safety.check_vix_spike(
        [], 20, now=now_mon_am, live_vix={"last": 15.0, "prev_close": 15.0, "trade_date": date(2026, 12, 21)},
    )
    assert empty["ok"] is False

    # Post-close same-day quote does NOT overwrite settled daily close (T3-CODE-F2).
    now_mon_post = datetime(2026, 12, 21, 16, 5, tzinfo=ET)
    post = income_market_safety.check_vix_spike(
        _vix_pair("2026-12-18", 16.0, "2026-12-21", 19.2),
        20,
        now=now_mon_post,
        live_vix={"last": 19.0, "trade_date": date(2026, 12, 21)},
    )
    assert post["ok"] is True and post["spiking"] is True and post["latest_close"] == 19.2 and post["change_pct"] == 20.0


def test_fetch_history_uncached_preserves_nan_so_caller_fails_closed(monkeypatch):
    # T3-CODE-F3: NaN rows from Tradier must NOT be silently dropped before validation.
    from app.data import market

    class _Resp:
        def raise_for_status(self): pass
        def json(self):
            return {"history": {"day": [
                {"date": "2026-12-17", "open": 10, "high": 10, "low": 10, "close": "NaN", "volume": 100},
                {"date": "2026-12-18", "open": 10, "high": 10, "low": 10, "close": 10, "volume": 100},
            ]}}

    monkeypatch.setattr(market, "_tradier_get", lambda *a, **k: _Resp())
    rows = income_market_safety._fetch_history_uncached("QQQ", calendar_days=10, end_date=date(2026, 12, 20))
    assert len(rows) == 2
    safety = income_market_safety.evaluate_market_safety(_cfg(), qqq_daily=rows, vix_daily=rows, now=NOW_SUN)
    assert safety.verdict == "unsafe"
    assert any("invalid" in r.lower() for r in safety.reasons)


def test_macro_events_window_and_malformed_and_freshness():
    ms = {"event_window_days": 2, "macro_events": [{"name": "FOMC", "date": "2026-12-22"}], "macro_events_valid_through": "2027-01-31"}
    assert income_market_safety.check_macro_events(ms, today=date(2026, 12, 20))["blocking_reasons"]  # +2 days
    assert income_market_safety.check_macro_events(ms, today=date(2026, 12, 22))["blocking_reasons"]  # today
    assert not income_market_safety.check_macro_events(ms, today=date(2026, 12, 19))["blocking_reasons"]  # +3 days
    assert not income_market_safety.check_macro_events(ms, today=date(2026, 12, 23))["blocking_reasons"]  # yesterday

    bad = {"event_window_days": 2, "macro_events": [{"name": "CPI", "date": "20261222"}], "macro_events_valid_through": "2027-01-31"}
    assert income_market_safety.check_macro_events(bad, today=date(2026, 12, 20))["blocking_reasons"]

    empty = {"event_window_days": 2, "macro_events": [], "macro_events_valid_through": None}
    res = income_market_safety.check_macro_events(empty, today=date(2026, 12, 20))
    assert not res["blocking_reasons"] and res["out_of_date"] is True


def test_every_shipped_macro_event_stops_a_scan():
    ms = _cfg()["market_safety"]
    assert len(ms["macro_events"]) == 31
    for event in ms["macro_events"]:
        day = date.fromisoformat(event["date"])
        for today in (day - timedelta(days=2), day):
            reasons = income_market_safety.check_macro_events(ms, today=today)["blocking_reasons"]
            assert any(f"{event['name']} on {event['date']}" in r for r in reasons), (event, today)


@pytest.mark.parametrize("now,vix,verdict", [
    # Wed, 2 days before the 2027-01-08 jobs report.
    (datetime(2027, 1, 6, 10, 0, tzinfo=ET), ("2027-01-04", "2027-01-05"), "unsafe"),
    # Tue, 3 days before it. 2027-01-01 is a holiday.
    (datetime(2027, 1, 5, 10, 0, tzinfo=ET), ("2026-12-31", "2027-01-04"), "safe"),
])
def test_whole_gate_around_the_january_jobs_report(now, vix, verdict):
    safety = income_market_safety.evaluate_market_safety(
        _cfg(),
        qqq_daily=_qqq_daily_through(date(2026, 12, 31), trend="up"),
        vix_daily=_vix_pair(vix[0], 15.0, vix[1], 15.0),
        now=now,
    )
    assert safety.verdict == verdict
    assert safety.macro_events_out_of_date is False
    expected = [] if verdict == "safe" else [
        "Macro event imminent: JOBS on 2027-01-08 (2 days away; window is 2 days)"
    ]
    assert safety.reasons == expected


def test_october_2027_strategy_meeting_does_not_stop_a_scan():
    ms = _cfg()["market_safety"]
    for today in (date(2027, 10, 26), date(2027, 10, 27)):
        assert income_market_safety.check_macro_events(ms, today=today)["blocking_reasons"] == []


def test_fetch_market_safety_inputs_bypasses_candles_cache(monkeypatch):
    from app.data import market
    stale = [{"time": "2020-01-02", "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1}]
    monkeypatch.setitem(market._candles_cache, "QQQ", (stale, date.today().isoformat()))
    monkeypatch.setitem(market._candles_cache, "VIX", (stale, date.today().isoformat()))
    monkeypatch.setattr(market, "_tradier_get", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline")))
    monkeypatch.setattr(market, "_fetch_daily_yf", lambda sym: [{"time": "2026-12-18", "open": 10, "high": 10, "low": 10, "close": 10, "volume": 1}])
    qqq, vix, live = income_market_safety.fetch_market_safety_inputs(_cfg())
    assert qqq[0]["time"] == "2026-12-18"
    assert vix[0]["time"] == "2026-12-18"
    assert live is None


def test_runtime_execution_loads_no_forbidden_module():
    code = (
        "import json, sys\n"
        "from datetime import date, datetime, timedelta\n"
        "from zoneinfo import ZoneInfo\n"
        "from app.services import income_config, income_market_safety\n"
        "et = ZoneInfo('America/New_York')\n"
        "end = date(2026, 12, 18)\n"
        "days = []\n"
        "cur = end\n"
        "while len(days) < 520:\n"
        "    if cur.weekday() < 5: days.append(cur)\n"
        "    cur -= timedelta(days=1)\n"
        "days.reverse()\n"
        "qqq = [{'time': d.isoformat(), 'open': 300+i*0.4, 'high': 301+i*0.4, 'low': 299+i*0.4, 'close': 300+i*0.4, 'volume': 1} for i, d in enumerate(days)]\n"
        "vix = [{'time': '2026-12-17', 'open': 15, 'high': 15, 'low': 15, 'close': 15, 'volume': 0}, {'time': '2026-12-18', 'open': 15.5, 'high': 15.5, 'low': 15.5, 'close': 15.5, 'volume': 0}]\n"
        "income_market_safety.evaluate_market_safety(income_config.load_income_rules(), qqq_daily=qqq, vix_daily=vix, now=datetime(2026, 12, 20, 15, 0, tzinfo=et))\n"
        "print(json.dumps(sorted(sys.modules)))\n"
    )
    import json, os
    env = dict(os.environ)
    env["PYTHON_DOTENV_DISABLED"] = "1"
    out = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, check=True, env=env)
    loaded = json.loads(out.stdout.strip().splitlines()[-1])
    forbidden = (
        "broker", "auto_trade", "auto_trader", "daily_risk", "portfolio_risk", "exposure",
        "alpaca_paper_execution", "ibkr_paper", "tastytrade_paper", "tradier_paper",
        "phone_orders", "order_errors", "execution", "conviction_sizing", "money_config",
    )
    bad = [m for m in loaded if m.startswith("app.") and any(f in p for p in m.split(".") for f in forbidden)]
    assert bad == []
