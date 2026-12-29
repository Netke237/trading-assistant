"""Tests for INCOME-STAGE2-STUDY T2 (#1148): Stage 1 gate replay, ablations, and mechanical baseline.

Synthetic fixtures only: no database, no network.
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import math
import sys
from pathlib import Path

import pytest

_BACKEND = Path(__file__).resolve().parents[1]
_SCRIPTS = _BACKEND / "scripts"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from app.services import income_config  # noqa: E402
from app.services import income_entry  # noqa: E402
from app.services import income_trend  # noqa: E402
from app.services import income_validation as iv  # noqa: E402
from app.services import income_validation_data as ivd  # noqa: E402
from app.services.history_gap_detector import get_nyse_trading_days, is_nyse_trading_day  # noqa: E402
import income_validation_study as study  # noqa: E402


# ---------------------------------------------------------------------------
# Fixture helpers
# ---------------------------------------------------------------------------

def _trading_days(start: dt.date, count: int) -> list[dt.date]:
    days: list[dt.date] = []
    cur = start
    while len(days) < count:
        if is_nyse_trading_day(cur):
            days.append(cur)
        cur += dt.timedelta(days=1)
    return days


def _bar_dict(
    d: dt.date,
    close: float,
    *,
    high: float | None = None,
    low: float | None = None,
    adj_factor: float = 1.0,
) -> dict:
    h = close * 1.005 if high is None else high
    lo = close * 0.995 if low is None else low
    return {
        "date": d.isoformat(),
        "open": close,
        "high": max(h, close),
        "low": min(lo, close),
        "close": close,
        "volume": 1_000_000.0,
        "adj_factor": adj_factor,
    }


def _make_bars_from_closes(
    symbol: str,
    dates: list[dt.date],
    closes: list[float],
    *,
    highs: list[float] | None = None,
    lows: list[float] | None = None,
    adj_factor: float = 1.0,
) -> ivd.SymbolBars:
    assert len(dates) == len(closes)
    rows = [
        _bar_dict(
            d,
            c,
            high=None if highs is None else highs[i],
            low=None if lows is None else lows[i],
            adj_factor=adj_factor,
        )
        for i, (d, c) in enumerate(zip(dates, closes))
    ]
    return ivd.make_symbol_bars(symbol, rows)


def _alternating_closes(start_price: float, step_log: float, count: int) -> list[float]:
    closes = [start_price]
    for i in range(1, count):
        mult = math.exp(step_log if i % 2 == 1 else -step_log)
        closes.append(closes[-1] * mult)
    return closes


def _wavy_uptrend_closes(
    count: int,
    *,
    start_price: float = 100.0,
    drift_log: float = 0.0012,
    wave_amp: float = 0.032,
    wave_period: int = 12,
    jitter_log: float = 0.0,
) -> list[float]:
    """Gentle uptrend with periodic waves so Ripster clouds stay green and RSI stays mid-high."""
    closes = [start_price]
    for i in range(1, count):
        wave = wave_amp * math.sin(2.0 * math.pi * i / wave_period)
        prev_wave = wave_amp * math.sin(2.0 * math.pi * (i - 1) / wave_period)
        jitter = jitter_log if (i % 2 == 1) else -jitter_log
        closes.append(closes[-1] * math.exp(drift_log + (wave - prev_wave) + jitter))
    return closes


def _make_vix_series(dates: list[dt.date], values: list[float]) -> ivd.VixSeries:
    return ivd.VixSeries(
        dates=[d.isoformat() for d in dates],
        ords=[d.toordinal() for d in dates],
        values=list(values),
        sha256="a" * 64,
        manifest_verified=True,
    )


def _write_vix_dir(vix_dir: Path, dates: list[dt.date], values: list[float]) -> Path:
    vix_dir.mkdir(parents=True, exist_ok=True)
    lines = ["DATE,OPEN,HIGH,LOW,CLOSE"]
    for d, v in zip(dates, values):
        lines.append(f"{d.month:02d}/{d.day:02d}/{d.year:04d},{v:.2f},{v:.2f},{v:.2f},{v:.2f}")
    text = "\n".join(lines) + "\n"
    (vix_dir / "VIX.csv").write_bytes(text.encode("utf-8"))
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    (vix_dir / "MANIFEST.json").write_text(
        json.dumps({"files": {"VIX.csv": {"sha256": sha}}}, indent=2) + "\n",
        encoding="utf-8",
    )
    return vix_dir


def _build_entry_ready_history(
    dates: list[dt.date],
    *,
    drop_indices: set[int] = (),  # type: ignore[assignment]
    drop_pct: float = 0.06,
    high_vol_jitter: float = 0.036,
) -> list[float]:
    """High-volatility wavy uptrend (>50% IV) with controlled -6% entry drops on chosen indices."""
    closes = _wavy_uptrend_closes(
        len(dates),
        start_price=100.0,
        drift_log=0.0012,
        wave_amp=0.04,
        wave_period=15,
        jitter_log=high_vol_jitter,
    )
    for idx in sorted(drop_indices):
        if idx > 0:
            closes[idx] = closes[idx - 1] * (1.0 - drop_pct)
    return closes


def _find_clean_entry_date(
    cfg: dict,
    dates: list[dt.date],
    *,
    start_idx: int,
    require_weekday: int | None = None,
    drop_pct: float = 0.06,
) -> tuple[int, list[float], dict, dict]:
    """Find a signal index whose base series passes Gates 3, 4, and 5 with IV >= 50%."""
    spy = _make_bars_from_closes("SPY", dates, _alternating_closes(400.0, 0.01, len(dates)))
    vix = _make_vix_series(dates, [22.0] * len(dates))
    lookback = iv.daily_lookback_days(cfg)
    for idx in range(start_idx, len(dates) - 2):
        d = dates[idx]
        if require_weekday is not None and d.weekday() != require_weekday:
            continue
        closes = _build_entry_ready_history(dates, drop_indices={idx}, drop_pct=drop_pct)
        sb = _make_bars_from_closes("TSLA", dates, closes)
        now_t = iv.session_now_et(d)
        start_iso = (d - dt.timedelta(days=lookback)).isoformat()
        candles = sb.candles_in_range(start_iso, d.isoformat())
        trend = income_trend.evaluate_stock_trend(cfg, candles, now=now_t)
        entry = income_entry.evaluate_entry(cfg, candles, now=now_t)
        iv_pair = iv.compute_entry_iv(sb, {"SPY": spy, "TSLA": sb}, vix, d.isoformat())
        if (
            trend["verdict"] == "pass"
            and entry["verdict"] == "pass"
            and iv_pair is not None
            and iv_pair[0] * 100.0 >= cfg["universe"]["min_iv_pct"]
        ):
            return idx, closes, trend, entry
    raise AssertionError("could not find a clean entry date in synthetic fixture")


# ---------------------------------------------------------------------------
# Helpers / config invariants
# ---------------------------------------------------------------------------

def test_daily_lookback_days_computed_from_ripster_config():
    cfg = income_config.load_income_rules()
    assert iv.daily_lookback_days(cfg) == 1137

    wider = copy.deepcopy(cfg)
    wider["ripster"]["cloud4"]["slow"] = 120
    assert iv.daily_lookback_days(wider) == int(max(650, 120 * 7) * 1.75)


def test_mechanical_skips_weekly_rsi_and_sets_atm_put():
    cfg = income_config.load_income_rules()
    # Only 25 sessions: enough for RV20 / IV, far too short for Ripster or weekly RSI.
    dates = _trading_days(dt.date(2024, 1, 2), 25)
    spy = _make_bars_from_closes("SPY", dates, _alternating_closes(450.0, 0.01, 25))
    qqq = _make_bars_from_closes("QQQ", dates, _alternating_closes(400.0, 0.01, 25))
    tsla = _make_bars_from_closes("TSLA", dates, _alternating_closes(200.0, 0.04, 25))
    vix = _make_vix_series(dates, [22.0] * 25)

    res = iv.replay_gates(
        cfg,
        {"SPY": spy, "QQQ": qqq, "TSLA": tsla},
        vix,
        macro_events=[],
        start=dates[0].isoformat(),
        end=dates[-1].isoformat(),
        symbols=["TSLA"],
    )
    assert res.funnels["full"]["signals"] == 0
    assert res.funnels["drop_gate1"]["signals"] == 0
    assert res.funnels["drop_gate3"]["signals"] == 0
    assert res.funnels["drop_gate4"]["signals"] == 0
    assert res.funnels["drop_gate5"]["signals"] == 0

    mech = res.fill_candidates["mechanical"]
    # 20 warm-up sessions (indices 0..19), last signal index is 23 (fill is 24) -> indices 20,21,22,23
    assert len(mech) == 4
    assert res.funnels["mechanical"]["signals"] == 4
    assert res.funnels["mechanical"]["no_fill_gate1"] == 0
    for fc in mech:
        assert fc.symbol == "TSLA"
        assert fc.rsi_tier == "atm_put"
        assert fc.weekly_rsi is None
        assert fc.daily_rsi is None
        assert fc.day_change_pct is None
        assert fc.pullback_pct is None
        assert fc.weekly_green_clouds is None
        assert fc.daily_green_clouds is None


# ---------------------------------------------------------------------------
# Acceptance test: Gate 1 Market Safety (QQQ red, VIX spike, macro on t & f)
# ---------------------------------------------------------------------------

def test_historical_market_safety_blocks_entries(tmp_path):
    cfg = income_config.load_income_rules()
    dates = _trading_days(dt.date(2022, 10, 3), 520)

    # Pick a Friday entry day (next NYSE session Monday is 3 calendar days later,
    # so a Wednesday macro event is 2 days after f and 5 days after t!).
    fri_idx, tsla_closes, _trend, _entry = _find_clean_entry_date(
        cfg, dates, start_idx=465, require_weekday=4, drop_pct=0.06
    )
    t_fri = dates[fri_idx]
    f_mon = dates[fri_idx + 1]
    assert (f_mon - t_fri).days == 3, "expected a normal Fri -> Mon weekend gap"
    ev_wed = f_mon + dt.timedelta(days=2)  # 2 days after f, 5 days after t
    assert (ev_wed - t_fri).days == 5

    # Fixture macro CSV covering FOMC, CPI, and JOBS rows
    macro_csv = tmp_path / "macro_fixture.csv"
    macro_lines = [
        "name,date",
        f"FOMC,{ev_wed.isoformat()}",
    ]
    macro_csv.write_text("\n".join(macro_lines) + "\n", encoding="utf-8")
    macro_data = ivd.load_macro_events_csv(macro_csv)

    spy = _make_bars_from_closes("SPY", dates, _alternating_closes(400.0, 0.01, len(dates)))
    qqq = _make_bars_from_closes("QQQ", dates, _wavy_uptrend_closes(len(dates), start_price=300.0, drift_log=0.0012, wave_amp=0.01))
    tsla = _make_bars_from_closes("TSLA", dates, tsla_closes)
    vix = _make_vix_series(dates, [22.0] * len(dates))
    bars_map = {"SPY": spy, "QQQ": qqq, "TSLA": tsla}

    # Case 1: Event 2 days after f (5 days after t) -> Gate 1 safe on t, unsafe on f -> no_fill_gate1
    res_f = iv.replay_gates(
        cfg,
        bars_map,
        vix,
        macro_events=macro_data.events,
        start=t_fri.isoformat(),
        end=f_mon.isoformat(),
        symbols=["TSLA"],
    )
    assert res_f.gate1_by_date[t_fri.isoformat()]["verdict"] == "safe"
    assert res_f.gate1_by_date[f_mon.isoformat()]["verdict"] == "unsafe"
    assert any("FOMC" in r for r in res_f.gate1_by_date[f_mon.isoformat()]["reasons"])
    for run in ("full", "drop_gate3", "drop_gate4", "drop_gate5"):
        assert res_f.funnels[run]["signals"] == 1
        assert res_f.funnels[run]["no_fill_gate1"] == 1
        assert res_f.funnels[run]["fill_candidates"] == 0
        assert res_f.fill_candidates[run] == []
    for run in ("drop_gate1", "mechanical"):
        assert res_f.funnels[run]["no_fill_gate1"] == 0
        assert res_f.funnels[run]["fill_candidates"] == 1
        assert res_f.fill_candidates[run][0].signal_date == t_fri.isoformat()
        assert res_f.fill_candidates[run][0].fill_date == f_mon.isoformat()

    # Case 2: Safe baseline (event far away) -> full emits a fill candidate
    res_safe = iv.replay_gates(
        cfg,
        bars_map,
        vix,
        macro_events=[{"name": "JOBS", "date": "2026-12-04"}],
        start=t_fri.isoformat(),
        end=f_mon.isoformat(),
        symbols=["TSLA"],
    )
    assert res_safe.gate1_by_date[t_fri.isoformat()]["verdict"] == "safe"
    assert res_safe.gate1_by_date[f_mon.isoformat()]["verdict"] == "safe"
    assert res_safe.funnels["full"]["signals"] == 1
    assert res_safe.funnels["full"]["no_fill_gate1"] == 0
    assert res_safe.funnels["full"]["fill_candidates"] == 1

    # Case 3: Macro event within 2 days of t (test FOMC at 0d, JOBS at 1d, CPI at 2d)
    # Find a clean Wednesday for exact weekday macro events at 0, 1, and 2 calendar days away
    wed_idx, wed_closes, _, _ = _find_clean_entry_date(
        cfg, dates, start_idx=465, require_weekday=2, drop_pct=0.06
    )
    t_wed = dates[wed_idx]
    f_thu = dates[wed_idx + 1]
    bars_wed = {"SPY": spy, "QQQ": qqq, "TSLA": _make_bars_from_closes("TSLA", dates, wed_closes)}
    for ev_name, offset in (("FOMC", 0), ("JOBS", 1), ("CPI", 2)):
        ev_d = t_wed + dt.timedelta(days=offset)
        assert ev_d.weekday() < 5
        mcsv = tmp_path / f"macro_{ev_name}.csv"
        mcsv.write_text(f"name,date\n{ev_name},{ev_d.isoformat()}\n", encoding="utf-8")
        md = ivd.load_macro_events_csv(mcsv)
        res_m = iv.replay_gates(
            cfg,
            bars_wed,
            vix,
            macro_events=md.events,
            start=t_wed.isoformat(),
            end=f_thu.isoformat(),
            symbols=["TSLA"],
        )
        assert res_m.gate1_by_date[t_wed.isoformat()]["verdict"] == "unsafe"
        assert any(ev_name in r for r in res_m.gate1_by_date[t_wed.isoformat()]["reasons"])
        assert res_m.funnels["full"]["gate1_unsafe_sessions"] == 1
        assert res_m.funnels["full"]["signals"] == 0
        assert res_m.fill_candidates["full"] == []
        assert res_m.funnels["drop_gate1"]["fill_candidates"] == 1
        assert res_m.funnels["mechanical"]["fill_candidates"] == 1

    # Case 4: VIX 1-day spike >= 20% (exact 20.0% spike blocks; 19.9% does not)
    vix_vals_spike = [20.0] * len(dates)
    vix_vals_spike[wed_idx] = 24.0  # exactly +20.00%
    res_vix_spike = iv.replay_gates(
        cfg,
        bars_wed,
        _make_vix_series(dates, vix_vals_spike),
        macro_events=[{"name": "FOMC", "date": "2026-12-16"}],
        start=t_wed.isoformat(),
        end=f_thu.isoformat(),
        symbols=["TSLA"],
    )
    assert res_vix_spike.gate1_by_date[t_wed.isoformat()]["verdict"] == "unsafe"
    assert any("VIX spiking" in r for r in res_vix_spike.gate1_by_date[t_wed.isoformat()]["reasons"])
    assert res_vix_spike.funnels["full"]["signals"] == 0
    assert res_vix_spike.funnels["drop_gate1"]["fill_candidates"] == 1

    vix_vals_ok = [20.0] * len(dates)
    vix_vals_ok[wed_idx] = 23.98  # +19.90%
    res_vix_ok = iv.replay_gates(
        cfg,
        bars_wed,
        _make_vix_series(dates, vix_vals_ok),
        macro_events=[{"name": "FOMC", "date": "2026-12-16"}],
        start=t_wed.isoformat(),
        end=f_thu.isoformat(),
        symbols=["TSLA"],
    )
    assert res_vix_ok.gate1_by_date[t_wed.isoformat()]["verdict"] == "safe"
    assert res_vix_ok.funnels["full"]["fill_candidates"] == 1

    # Case 5: QQQ weekly Ripster clouds red blocks entries
    qqq_down = _make_bars_from_closes(
        "QQQ", dates, [400.0 * math.exp(-0.002 * i) for i in range(len(dates))]
    )
    res_qqq_red = iv.replay_gates(
        cfg,
        {"SPY": spy, "QQQ": qqq_down, "TSLA": bars_wed["TSLA"]},
        vix,
        macro_events=[{"name": "FOMC", "date": "2026-12-16"}],
        start=t_wed.isoformat(),
        end=f_thu.isoformat(),
        symbols=["TSLA"],
    )
    g1_red = res_qqq_red.gate1_by_date[t_wed.isoformat()]
    assert g1_red["verdict"] == "unsafe"
    assert g1_red["qqq_weekly_green_clouds"] < cfg["market_safety"]["qqq_weekly_green_clouds_min"]
    assert res_qqq_red.funnels["full"]["signals"] == 0
    assert res_qqq_red.funnels["drop_gate1"]["fill_candidates"] == 1
    assert res_qqq_red.funnels["mechanical"]["fill_candidates"] == 1


# ---------------------------------------------------------------------------
# Acceptance test: pre-launch leveraged partner drop (put-proxy half; T4 extends)
# ---------------------------------------------------------------------------

def test_pre_launch_partner_drops_cleanly_without_synthetic_bars():
    cfg = income_config.load_income_rules()
    dates = _trading_days(dt.date(2024, 1, 2), 60)
    launch_idx = 30
    launch_date = dates[launch_idx]

    spy = _make_bars_from_closes("SPY", dates, _alternating_closes(480.0, 0.01, len(dates)))
    qqq = _make_bars_from_closes("QQQ", dates, _alternating_closes(420.0, 0.01, len(dates)))
    # Calm AAPL (~19% RV, < 50% min IV) -> triggers swap to AAPU every session
    aapl = _make_bars_from_closes("AAPL", dates, _alternating_closes(180.0, 0.012, len(dates)))
    # Real AAPU bars begin only at launch_idx (high vol -> IV >= 50%)
    aapu = _make_bars_from_closes(
        "AAPU", dates[launch_idx:], _alternating_closes(25.0, 0.04, len(dates) - launch_idx)
    )
    # Also include MSFT with missing bars on index 25..29 to confirm base "no bars" drop
    msft_dates = [d for i, d in enumerate(dates) if not (25 <= i <= 29)]
    msft = _make_bars_from_closes("MSFT", msft_dates, _alternating_closes(400.0, 0.04, len(msft_dates)))
    vix = _make_vix_series(dates, [18.0] * len(dates))
    bars_map = {"SPY": spy, "QQQ": qqq, "AAPL": aapl, "AAPU": aapu, "MSFT": msft}

    res = iv.replay_gates(
        cfg,
        bars_map,
        vix,
        macro_events=[],
        start=dates[20].isoformat(),  # AAPL already has 21 closes warm-up
        end=dates[-1].isoformat(),
        symbols=["AAPL", "MSFT"],
    )

    # No synthetic pre-launch bars created
    assert bars_map["AAPU"].first_date == launch_date.isoformat()
    assert len(bars_map["AAPU"]) == len(dates) - launch_idx

    pre_launch_drops = [
        d for d in res.universe_drops
        if d.symbol == "AAPU" and d.date < launch_date.isoformat()
    ]
    assert len(pre_launch_drops) == launch_idx - 20  # indices 20..29 inclusive
    for drop in pre_launch_drops:
        assert drop.gate == "universe"
        assert drop.mapped_from == "AAPL"
        assert drop.reason == "leveraged partner not yet listed"

    no_bar_drops = [
        d for d in res.universe_drops
        if d.symbol == "MSFT" and d.reason == "no bars"
    ]
    assert [d.date for d in no_bar_drops] == [dates[i].isoformat() for i in range(25, 30)]

    mech_aapu = [fc for fc in res.fill_candidates["mechanical"] if fc.symbol == "AAPU"]
    # Zero pre-launch or warm-up fill candidates for AAPU; proceeds once 21 closes exist (idx 30 + 20 = 50)
    assert all(fc.signal_date >= dates[50].isoformat() for fc in mech_aapu)
    assert [fc.signal_date for fc in mech_aapu] == [
        dates[i].isoformat() for i in range(50, len(dates) - 1)
    ]
    assert all(fc.mapped_from == "AAPL" for fc in mech_aapu)
    assert all(fc.symbol != "AAPL" for fc in res.fill_candidates["mechanical"])
    assert res.funnels["mechanical"]["gate2_partner_not_listed"] == launch_idx - 20
    assert res.funnels["mechanical"]["gate2_no_bars"] == 5

    # Track 3 underlying-study half: AAPL stays on its own adjusted bars across
    # pre-launch sessions (no swap, no IV gate, no synthetic bars), and AAPU is excluded.
    t3 = iv.run_underlying_entry_study(
        cfg,
        bars_map,
        vix,
        macro_events=[],
        start=dates[20].isoformat(),
        end=dates[-1].isoformat(),
        gate1_by_date=res.gate1_by_date,
    )
    assert "AAPL" in t3.base_symbols
    assert "AAPL" in t3.per_symbol
    assert "AAPU" not in t3.base_symbols
    assert "AAPU" not in t3.per_symbol
    assert bars_map["AAPU"].first_date == launch_date.isoformat()
    assert len(bars_map["AAPU"]) == len(dates) - launch_idx

    pre_launch_aapl = [
        o for o in t3.observations
        if o["symbol"] == "AAPL" and o["date"] < launch_date.isoformat()
    ]
    assert [o["date"] for o in pre_launch_aapl] == [
        dates[i].isoformat() for i in range(20, launch_idx)
    ]
    assert all(10 in o["outcomes"] for o in pre_launch_aapl)
    assert t3.per_symbol["AAPL"]["sessions"] == len(dates) - 20  # indices 20..59
    assert t3.per_symbol["AAPL"]["splits"]["evaluation"]["10"]["all"]["count"] == len(dates) - 20 - 10
    assert t3.missing_horizon_counts["AAPL"][10] == 10
    assert t3.missing_horizon_counts["AAPL"][30] == 30
    assert t3.missing_horizon_counts["AAPL"][75] == 40
    # MSFT dropped 5 bars (25..29), so it has 35 evaluated sessions (no synthetic fills)
    assert t3.per_symbol["MSFT"]["sessions"] == len(dates) - 20 - 5
    missing_msft_dates = {dates[i].isoformat() for i in range(25, 30)}
    assert all(
        o["date"] not in missing_msft_dates
        for o in t3.observations
        if o["symbol"] == "MSFT"
    )


# ---------------------------------------------------------------------------
# Acceptance test: strict no look-ahead
# ---------------------------------------------------------------------------

def test_no_lookahead_extreme_future_bar_changes_no_decision():
    cfg = income_config.load_income_rules()
    dates = _trading_days(dt.date(2022, 10, 3), 500)
    t_idx, tsla_closes, _, _ = _find_clean_entry_date(cfg, dates, start_idx=465, drop_pct=0.06)
    t_date = dates[t_idx]
    f_date = dates[t_idx + 1]
    t2_date = dates[t_idx + 2]

    qqq_closes = _wavy_uptrend_closes(len(dates), start_price=300.0, drift_log=0.0012, wave_amp=0.01)
    spy_closes = _alternating_closes(400.0, 0.01, len(dates))
    vix_vals = [22.0] * len(dates)
    macro_far = [{"name": "FOMC", "date": "2026-12-16"}]

    def _run(end_idx: int, crash_idx: int | None):
        ts = list(tsla_closes[: end_idx + 1])
        qq = list(qqq_closes[: end_idx + 1])
        sp = list(spy_closes[: end_idx + 1])
        vv = list(vix_vals[: end_idx + 1])
        if crash_idx is not None:
            ts[crash_idx] = 0.05
            qq[crash_idx] = 0.05
            sp[crash_idx] = 0.05
            vv[crash_idx] = 180.0
        ds = dates[: end_idx + 1]
        return iv.replay_gates(
            cfg,
            {
                "SPY": _make_bars_from_closes("SPY", ds, sp),
                "QQQ": _make_bars_from_closes("QQQ", ds, qq),
                "TSLA": _make_bars_from_closes("TSLA", ds, ts),
            },
            _make_vix_series(ds, vv),
            macro_events=macro_far,
            start=t_date.isoformat(),
            end=ds[-1].isoformat(),
            symbols=["TSLA"],
        )

    base = _run(t_idx + 1, crash_idx=None)
    # Append extreme bar at t+1 (f_date): nothing decided on t may change
    shock_t1 = _run(t_idx + 1, crash_idx=t_idx + 1)
    assert shock_t1.gate1_by_date[t_date.isoformat()] == base.gate1_by_date[t_date.isoformat()]
    assert [d for d in shock_t1.universe_drops if d.date == t_date.isoformat()] == [
        d for d in base.universe_drops if d.date == t_date.isoformat()
    ]
    assert [c for c in shock_t1.fill_candidates["drop_gate1"] if c.signal_date == t_date.isoformat()] == [
        c for c in base.fill_candidates["drop_gate1"] if c.signal_date == t_date.isoformat()
    ]
    assert [c for c in shock_t1.fill_candidates["mechanical"] if c.signal_date == t_date.isoformat()] == [
        c for c in base.fill_candidates["mechanical"] if c.signal_date == t_date.isoformat()
    ]
    assert shock_t1.funnels["full"]["signals"] == base.funnels["full"]["signals"]

    # Append extreme bar at t+2 (after fill session): even full's fill candidate from t is untouched
    base_t2 = _run(t_idx + 2, crash_idx=None)
    shock_t2 = _run(t_idx + 2, crash_idx=t_idx + 2)
    assert [c for c in shock_t2.fill_candidates["full"] if c.signal_date == t_date.isoformat()] == [
        c for c in base_t2.fill_candidates["full"] if c.signal_date == t_date.isoformat()
    ]
    assert t2_date > f_date


# ---------------------------------------------------------------------------
# Acceptance test: all 6 run configs distinct in CLI report.json & report.md
# ---------------------------------------------------------------------------

def test_all_six_runs_produce_distinct_funnel_counts_in_cli_report(tmp_path, monkeypatch):
    cfg = income_config.load_income_rules()
    dates = _trading_days(dt.date(2022, 10, 3), 520)

    # Pick a clean base entry date idx_ok where TSLA passes Gates 3, 4, and 5
    idx_ok, base_closes, _, _ = _find_clean_entry_date(cfg, dates, start_idx=465, drop_pct=0.06)

    # Build a single-symbol TSLA series over [dates[0], dates[last]] with specific regime sessions:
    # We'll inspect a window spanning four distinct sessions where each run differs uniquely:
    #   s1: macro event on s1 -> Gate 1 unsafe, passes G3/G4/G5 (drop_gate1 keeps, full blocks)
    #   s2: safe G1, passes G3, green day / no pullback -> fails G4 (drop_gate4 keeps, full waits)
    #   s3: safe G1, passes G3/G4, weekly RSI >= 70 -> fails G5 (drop_gate5 keeps, full waits)
    #   s4: safe G1, fails G3 (daily trend red), passes G4/G5 (drop_gate3 keeps, full holds)
    #   s5: safe G1, passes G2/G3/G4/G5 (all 6 runs keep)
    # Find indices matching each condition cleanly using the real Stage 1 functions.
    lookback = iv.daily_lookback_days(cfg)
    qqq_closes = _wavy_uptrend_closes(len(dates), start_price=300.0, drift_log=0.0012, wave_amp=0.01)
    spy_closes = _alternating_closes(400.0, 0.01, len(dates))
    vix_vals = [22.0] * len(dates)

    # Series A (TSLA): entry-ready uptrend on idx_ok (all gates pass)
    tsla_closes = list(base_closes)
    # Series B (NVDA): high-IV strong recent run-up so weekly RSI >= 70 while Gate 3 passes
    nvda_closes = [
        100.0 * math.exp(0.012 * i + (0.036 if i % 2 == 1 else -0.036))
        for i in range(len(dates))
    ]
    nvda_closes[idx_ok] = nvda_closes[idx_ok - 1] * 0.94  # -6% drop -> Gate 4 passes, Gate 5 RSI >= 70

    # Verify each synthetic symbol hits its exact intended Gate verdict on idx_ok
    def _eval_one(sym: str, closes: list[float], idx: int):
        sb = _make_bars_from_closes(sym, dates, closes)
        d = dates[idx]
        candles = sb.candles_in_range((d - dt.timedelta(days=lookback)).isoformat(), d.isoformat())
        now_t = iv.session_now_et(d)
        t_res = income_trend.evaluate_stock_trend(cfg, candles, now=now_t)
        e_res = income_entry.evaluate_entry(cfg, candles, now=now_t)
        return t_res, e_res

    t_tsla, e_tsla = _eval_one("TSLA", tsla_closes, idx_ok)
    assert t_tsla["verdict"] == "pass" and e_tsla["verdict"] == "pass"

    t_nvda, e_nvda = _eval_one("NVDA", nvda_closes, idx_ok)
    assert t_nvda["verdict"] == "pass" and e_nvda["verdict"] == "wait_rsi", (t_nvda, e_nvda)

    # Series C (SMH): gentle uptrend then brief noisy drop so weekly clouds stay >=2 green,
    # daily clouds turn red (Gate 3 hold), Gate 4+5 pass, and 20d IV stays >= 50%.
    spy_bars_tmp = _make_bars_from_closes("SPY", dates, spy_closes)
    vix_tmp = _make_vix_series(dates, vix_vals)
    found_smh = None
    for tail_len in range(10, 60):
        cand_smh = _wavy_uptrend_closes(
            len(dates), start_price=150.0, drift_log=0.0018, wave_amp=0.01, wave_period=20, jitter_log=0.036
        )
        for j in range(idx_ok - tail_len, idx_ok + 1):
            jitter = 0.036 if j % 2 == 1 else -0.036
            step = 0.995 * math.exp(jitter) if j != idx_ok else 0.94
            cand_smh[j] = cand_smh[j - 1] * step
        t_s, e_s = _eval_one("SMH", cand_smh, idx_ok)
        if t_s["verdict"] == "hold" and e_s["verdict"] == "pass":
            sb_smh = _make_bars_from_closes("SMH", dates, cand_smh)
            iv_p = iv.compute_entry_iv(sb_smh, {"SPY": spy_bars_tmp, "SMH": sb_smh}, vix_tmp, dates[idx_ok].isoformat())
            if iv_p is not None and iv_p[0] * 100.0 >= cfg["universe"]["min_iv_pct"]:
                found_smh = cand_smh
                break
    assert found_smh is not None, "could not construct Gate-3-fail / Gate-4+5-pass high-IV SMH series"
    smh_closes = found_smh

    # Ensure TSLA ALSO has a non-red-day session right after (idx_ok + 1): bounce back near recent high
    tsla_closes[idx_ok + 1] = max(tsla_closes[idx_ok - 60 : idx_ok + 1]) * 1.01
    t_tsla2, e_tsla2 = _eval_one("TSLA", tsla_closes, idx_ok + 1)
    assert t_tsla2["verdict"] == "pass" and e_tsla2["verdict"] == "wait_red_day", (t_tsla2, e_tsla2)

    # Macro event on idx_ok + 2 -> blocks Gate 1 on idx_ok + 2 only (Wait: keep idx_ok+1 fill safe by putting event 3+ days after idx_ok+1!)
    # Run window: [dates[idx_ok], dates[idx_ok + 4]] (4 signal sessions)
    # Wait: even cleaner -> trigger a VIX spike on idx_ok + 2 so idx_ok and idx_ok + 1 stay completely safe!
    vix_vals[idx_ok + 2] = 30.0  # +36% spike from 22.0 -> unsafe on idx_ok + 2 only
    # Give TSLA a -6% drop on idx_ok + 2 so drop_gate1 captures it while full blocks it!
    tsla_closes[idx_ok + 2] = tsla_closes[idx_ok + 1] * 0.94

    # Keep NVDA, SMH calm on idx_ok + 1 and idx_ok + 2, and make AVGO stay calm/no-entry except wait — 3 stocks + QQQ is plenty!
    # Wait: QQQ is in beginner_etfs so it runs too; verify its verdicts or exclude it via bars? No, QQQ is required for Gate 1!
    # Check what each run sees across [idx_ok, idx_ok + 3]:
    # Compute expected counts explicitly using replay_gates? NO — check independent concrete assertions!
    # Give QQQ calm low vol (< 50% IV) so it swaps to TQQQ which has no bars in our fixture -> QQQ drops cleanly at universe!
    # That makes the funnel crystal clear: ONLY TSLA, NVDA, and SMH reach Gates 3-5!
    bars = {
        "SPY": [_bar_dict(d, c) for d, c in zip(dates, spy_closes)],
        "QQQ": [_bar_dict(d, c) for d, c in zip(dates, qqq_closes)],
        "TSLA": [_bar_dict(d, c) for d, c in zip(dates, tsla_closes)],
        "NVDA": [_bar_dict(d, c) for d, c in zip(dates, nvda_closes)],
        "SMH": [_bar_dict(d, c) for d, c in zip(dates, smh_closes)],
    }
    bars_path = tmp_path / "bars.json"
    bars_path.write_text(json.dumps(bars), encoding="utf-8")
    vix_dir = _write_vix_dir(tmp_path / "vix", dates, vix_vals)
    macro_csv = tmp_path / "macro.csv"
    macro_csv.write_text("name,date\nFOMC,2026-12-16\n", encoding="utf-8")
    out_dir = tmp_path / "out"
    monkeypatch.delenv("DATABASE_URL", raising=False)

    # Signal days: idx_ok, idx_ok+1, idx_ok+2; fill day for idx_ok+2 is idx_ok+3 (safe VIX=22).
    # Note: idx_ok+1 has fill day idx_ok+2 (VIX spike -> unsafe on f!), so idx_ok+1 is tested for no_fill_gate1 on any Gate 1 run!
    rc = study.main([
        "--bars-json", str(bars_path),
        "--vix-dir", str(vix_dir),
        "--macro-csv", str(macro_csv),
        "--symbols", "TSLA", "NVDA", "SMH",
        "--start", dates[idx_ok].isoformat(),
        "--end", dates[idx_ok + 3].isoformat(),
        "--skip-sensitivity",
        "--out", str(out_dir),
    ])
    assert rc == 0

    rj = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
    rm = (out_dir / "report.md").read_text(encoding="utf-8")

    gr = rj["gate_replay"]
    runs = gr["runs"]
    assert set(runs) == set(iv.RUN_NAMES)
    assert gr["signal_sessions"] == 3
    assert gr["trading_days"] == 4
    assert gr["daily_lookback_days"] == 1137

    # All 6 runs have pairwise-distinct funnel vectors!
    vectors = {
        name: (
            f["gate1_unsafe_sessions"],
            f["gate3_paused"] + f["gate3_hold"],
            f["gate4_wait_red_day"],
            f["gate5_wait_rsi"] + f["gate5_other_instrument"],
            f["signals"],
            f["fill_candidates"],
        )
        for name, f in runs.items()
    }
    assert len(set(vectors.values())) == 6, f"expected 6 distinct funnels, got {vectors}"

    # Verify ordering invariants: every ablation & mechanical strictly beats full on signals
    full_sig = runs["full"]["signals"]
    assert full_sig >= 1
    assert runs["drop_gate1"]["signals"] > full_sig
    assert runs["drop_gate3"]["signals"] > full_sig
    assert runs["drop_gate4"]["signals"] > full_sig
    assert runs["drop_gate5"]["signals"] > full_sig
    assert runs["mechanical"]["signals"] == 9  # 3 stocks x 3 signal sessions (QQQ -> TQQQ unlisted)
    assert runs["mechanical"]["gate1_unsafe_sessions"] == 0
    assert runs["mechanical"]["fill_candidates"] == 9
    assert runs["mechanical"]["gate2_partner_not_listed"] == 3  # QQQ -> TQQQ on all 3 sessions

    # Report markdown renders the Gate Replay section and every run name
    assert "## Gate Replay" in rm
    for name in iv.RUN_NAMES:
        assert name in rm
