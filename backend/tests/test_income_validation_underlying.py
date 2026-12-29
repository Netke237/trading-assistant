"""Tests for INCOME-STAGE2-STUDY T4 (#1150): Track 3 all-14-symbol underlying entry study.

Synthetic fixtures only: no database, no network.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
import math
import statistics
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
from app.services.history_gap_detector import is_nyse_trading_day  # noqa: E402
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
    # Raw prices are divided by adj_factor so adjusted prices equal (close, high, low).
    adj_h = close * 1.005 if high is None else high
    adj_lo = close * 0.995 if low is None else low
    adj_h = max(adj_h, close)
    adj_lo = min(adj_lo, close)
    return {
        "date": d.isoformat(),
        "open": close / adj_factor,
        "high": adj_h / adj_factor,
        "low": adj_lo / adj_factor,
        "close": close / adj_factor,
        "volume": 1_000_000.0,
        "adj_factor": adj_factor,
    }


def _make_bars(
    symbol: str,
    dates: list[dt.date],
    closes: list[float],
    *,
    highs: list[float] | None = None,
    lows: list[float] | None = None,
    adj_factors: list[float] | None = None,
) -> ivd.SymbolBars:
    assert len(dates) == len(closes)
    rows = [
        _bar_dict(
            d,
            c,
            high=None if highs is None else highs[i],
            low=None if lows is None else lows[i],
            adj_factor=1.0 if adj_factors is None else adj_factors[i],
        )
        for i, (d, c) in enumerate(zip(dates, closes))
    ]
    return ivd.make_symbol_bars(symbol, rows)


def _alternating_closes(start_price: float, step_log: float, count: int) -> list[float]:
    closes = [start_price]
    for i in range(1, count):
        closes.append(closes[-1] * math.exp(step_log if i % 2 == 1 else -step_log))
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
    closes = [start_price]
    for i in range(1, count):
        wave = wave_amp * math.sin(2.0 * math.pi * i / wave_period)
        prev_wave = wave_amp * math.sin(2.0 * math.pi * (i - 1) / wave_period)
        jitter = jitter_log if (i % 2 == 1) else -jitter_log
        closes.append(closes[-1] * math.exp(drift_log + (wave - prev_wave) + jitter))
    return closes


def _make_vix(dates: list[dt.date], values: list[float]) -> ivd.VixSeries:
    return ivd.VixSeries(
        dates=[d.isoformat() for d in dates],
        ords=[d.toordinal() for d in dates],
        values=list(values),
        sha256="b" * 64,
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


def _hand_wilder_atr(
    highs: list[float], lows: list[float], closes: list[float], period: int = 14
) -> list[float | None]:
    n = len(closes)
    out: list[float | None] = [None] * n
    if n <= period:
        return out
    trs = [0.0]
    for i in range(1, n):
        trs.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
    val = sum(trs[1 : period + 1]) / period
    out[period] = val
    for i in range(period + 1, n):
        val = (val * (period - 1) + trs[i]) / period
        out[i] = val
    return out


def _load_options_study_wilder_atr():
    path = _SCRIPTS / "options_profiles_offline_study.py"
    spec = importlib.util.spec_from_file_location("_test_options_profiles_ref", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
        return mod.wilder_atr
    finally:
        sys.modules.pop(spec.name, None)


def _find_entry_ready_idx(
    cfg: dict,
    dates: list[dt.date],
    *,
    start_idx: int,
    end_idx: int,
) -> tuple[int, list[float]]:
    lookback = iv.daily_lookback_days(cfg)
    for idx in range(start_idx, end_idx):
        closes = _wavy_uptrend_closes(
            len(dates),
            start_price=100.0,
            drift_log=0.0012,
            wave_amp=0.04,
            wave_period=15,
            jitter_log=0.015,
        )
        closes[idx] = closes[idx - 1] * 0.94  # -6% red day trigger
        sb = _make_bars("TSLA", dates, closes)
        d = dates[idx]
        candles = sb.candles_in_range((d - dt.timedelta(days=lookback)).isoformat(), d.isoformat())
        now_t = iv.session_now_et(d)
        if (
            income_trend.evaluate_stock_trend(cfg, candles, now=now_t)["verdict"] == "pass"
            and income_entry.evaluate_entry(cfg, candles, now=now_t)["verdict"] == "pass"
        ):
            return idx, closes
    raise AssertionError("could not find an entry-ready session in synthetic fixture")


# ---------------------------------------------------------------------------
# Base universe and Wilder ATR parity
# ---------------------------------------------------------------------------

def test_base_universe_symbols_has_14_unique_and_excludes_stock_partners():
    cfg = income_config.load_income_rules()
    syms = iv.base_universe_symbols(cfg)
    assert len(syms) == 14
    assert len(set(syms)) == 14
    expected = cfg["universe"]["mega_caps"] + cfg["universe"]["beginner_etfs"]
    assert syms == [s.strip().upper() for s in expected]
    # Stock-only leveraged partners must never appear in Track 3.
    for partner in ("NVDL", "TSLL", "AAPU", "MSFU", "AMZU", "GGLL", "FBL", "AVL"):
        assert partner not in syms


def test_wilder_atr_matches_options_profiles_study_and_has_no_lookahead():
    ref_atr = _load_options_study_wilder_atr()
    highs = [100.0 + (i % 5) * 1.3 + (2.0 if i == 17 else 0.0) for i in range(40)]
    lows = [97.0 + (i % 5) * 0.7 - (1.5 if i == 22 else 0.0) for i in range(40)]
    closes = [98.5 + (i % 4) * 0.9 for i in range(40)]

    got = iv.wilder_atr(highs, lows, closes, period=14)
    ref = ref_atr(highs, lows, closes, period=14)
    hand = _hand_wilder_atr(highs, lows, closes, period=14)

    assert got[:14] == [None] * 14
    assert len(got) == len(ref) == len(hand) == 40
    for i in range(14, 40):
        assert got[i] == pytest.approx(ref[i], rel=0, abs=1e-12)
        assert got[i] == pytest.approx(hand[i], rel=0, abs=1e-12)

    # Mutating bar 25 must not change ATR entries <= 24.
    h_mut = list(highs)
    l_mut = list(lows)
    c_mut = list(closes)
    h_mut[25] = 500.0
    l_mut[25] = 1.0
    c_mut[25] = 250.0
    got_mut = iv.wilder_atr(h_mut, l_mut, c_mut, period=14)
    assert got_mut[:25] == got[:25]
    assert got_mut[25] != got[25]


# ---------------------------------------------------------------------------
# Forward returns, MFE/MAE in % and Wilder ATR14 units
# ---------------------------------------------------------------------------

def test_forward_outcomes_pct_and_atr_match_hand_computed():
    cfg = income_config.load_income_rules()
    dates = _trading_days(dt.date(2024, 1, 2), 95)
    # Bounded wavy series with explicit intra-horizon high/low spikes and dips.
    closes = [100.0 + 3.0 * math.sin(i / 4.0) for i in range(len(dates))]
    highs = [c + 1.0 for c in closes]
    lows = [c - 1.0 for c in closes]
    t_idx = 16  # warmed up for ATR14 (bars 0..16)
    # Plant distinctive highs/lows inside (16, 26], (26, 46], and (46, 91].
    highs[20] = closes[t_idx] + 12.0
    lows[23] = closes[t_idx] - 7.5
    highs[35] = closes[t_idx] + 18.0
    lows[40] = closes[t_idx] - 11.0
    highs[70] = closes[t_idx] + 25.0
    lows[80] = closes[t_idx] - 14.0
    closes[t_idx + 10] = closes[t_idx] + 4.0
    closes[t_idx + 30] = closes[t_idx] - 3.0
    closes[t_idx + 75] = closes[t_idx] + 9.0

    # Also keep an all-gap-down horizon on a second entry (t_idx + 1) to pin sign convention:
    # if high stays below entry, MFE < 0; if low stays above entry, MAE < 0.
    aapl = _make_bars("AAPL", dates, closes, highs=highs, lows=lows)
    qqq = _make_bars("QQQ", dates, _alternating_closes(400.0, 0.005, len(dates)))
    vix = _make_vix(dates, [18.0] * len(dates))

    res = iv.run_underlying_entry_study(
        cfg,
        {"AAPL": aapl, "QQQ": qqq},
        vix,
        macro_events=[],
        start=dates[t_idx].isoformat(),
        end=dates[t_idx + 1].isoformat(),  # evaluate t_idx and t_idx + 1
    )

    atr_hand = _hand_wilder_atr(highs, lows, closes, period=14)
    atr_t = atr_hand[t_idx]
    assert atr_t is not None and atr_t > 0
    entry = closes[t_idx]

    obs_t = next(o for o in res.observations if o["symbol"] == "AAPL" and o["date"] == dates[t_idx].isoformat())
    assert obs_t["atr"] == pytest.approx(atr_t, rel=0, abs=1e-12)

    for h in (10, 30, 75):
        j = t_idx + h
        hi = max(highs[t_idx + 1 : j + 1])
        lo = min(lows[t_idx + 1 : j + 1])
        got = obs_t["outcomes"][h]
        assert got["exit_date"] == dates[j].isoformat()
        assert got["split"] == "evaluation"
        assert got["fwd_ret_pct"] == pytest.approx((closes[j] - entry) / entry * 100.0, rel=0, abs=1e-12)
        assert got["fwd_ret_atr"] == pytest.approx((closes[j] - entry) / atr_t, rel=0, abs=1e-12)
        assert got["mfe_pct"] == pytest.approx((hi - entry) / entry * 100.0, rel=0, abs=1e-12)
        assert got["mae_pct"] == pytest.approx((entry - lo) / entry * 100.0, rel=0, abs=1e-12)
        assert got["mfe_atr"] == pytest.approx((hi - entry) / atr_t, rel=0, abs=1e-12)
        assert got["mae_atr"] == pytest.approx((entry - lo) / atr_t, rel=0, abs=1e-12)

    # Check aggregated mean/median over both evaluated sessions (t_idx and t_idx+1) for AAPL h=10.
    aapl_obs = [o for o in res.observations if o["symbol"] == "AAPL"]
    assert len(aapl_obs) == 2
    fwd_pcts = [o["outcomes"][10]["fwd_ret_pct"] for o in aapl_obs]
    fwd_atrs = [o["outcomes"][10]["fwd_ret_atr"] for o in aapl_obs]
    mfe_pcts = [o["outcomes"][10]["mfe_pct"] for o in aapl_obs]
    mae_pcts = [o["outcomes"][10]["mae_pct"] for o in aapl_obs]
    stats_10 = res.per_symbol["AAPL"]["splits"]["evaluation"]["10"]["all"]
    assert stats_10["count"] == 2
    assert stats_10["mean_fwd_ret_pct"] == pytest.approx(statistics.fmean(fwd_pcts), rel=0, abs=1e-12)
    assert stats_10["median_fwd_ret_pct"] == pytest.approx(statistics.median(fwd_pcts), rel=0, abs=1e-12)
    assert stats_10["mean_fwd_ret_atr"] == pytest.approx(statistics.fmean(fwd_atrs), rel=0, abs=1e-12)
    assert stats_10["median_fwd_ret_atr"] == pytest.approx(statistics.median(fwd_atrs), rel=0, abs=1e-12)
    assert stats_10["mean_mfe_pct"] == pytest.approx(statistics.fmean(mfe_pcts), rel=0, abs=1e-12)
    assert stats_10["mean_mae_pct"] == pytest.approx(statistics.fmean(mae_pcts), rel=0, abs=1e-12)
    # Pooled includes AAPL (2) + QQQ (2) = 4 sessions.
    assert res.pooled["splits"]["evaluation"]["10"]["all"]["count"] == 4


# ---------------------------------------------------------------------------
# Missing horizons & warmup skips
# ---------------------------------------------------------------------------

def test_missing_horizon_counts_and_warmup_skipped_per_symbol_and_pooled():
    cfg = income_config.load_income_rules()
    dates = _trading_days(dt.date(2024, 1, 2), 60)
    # AAPL has 60 bars (indices 0..59). Start at idx 10 -> 4 warmup skipped (10,11,12,13),
    # 46 evaluated sessions (14..59):
    #   h=10 defined for 14..49 (36), missing for 50..59 (10)
    #   h=30 defined for 14..29 (16), missing for 30..59 (30)
    #   h=75 defined for none (0), missing for 14..59 (46)
    aapl = _make_bars("AAPL", dates, _alternating_closes(180.0, 0.01, 60))
    # MSFT has 40 bars (indices 0..39). Start at idx 10 -> 4 warmup skipped,
    # 26 evaluated sessions (14..39):
    #   h=10 defined for 14..29 (16), missing for 30..39 (10)
    #   h=30 defined for none (0), missing for 14..39 (26)
    #   h=75 defined for none (0), missing for 14..39 (26)
    msft = _make_bars("MSFT", dates[:40], _alternating_closes(350.0, 0.01, 40))
    vix = _make_vix(dates, [18.0] * len(dates))

    res = iv.run_underlying_entry_study(
        cfg,
        {"AAPL": aapl, "MSFT": msft},
        vix,
        macro_events=[],
        start=dates[10].isoformat(),
        end=dates[-1].isoformat(),
    )

    assert res.warmup_skipped["AAPL"] == 4
    assert res.warmup_skipped["MSFT"] == 4
    assert res.pooled["warmup_skipped"] == 8

    assert res.per_symbol["AAPL"]["sessions"] == 46
    assert res.missing_horizon_counts["AAPL"] == {10: 10, 30: 30, 75: 46}
    assert res.per_symbol["AAPL"]["splits"]["evaluation"]["10"]["all"]["count"] == 36
    assert res.per_symbol["AAPL"]["splits"]["evaluation"]["30"]["all"]["count"] == 16
    assert res.per_symbol["AAPL"]["splits"]["evaluation"]["75"]["all"]["count"] == 0
    assert res.per_symbol["AAPL"]["splits"]["evaluation"]["75"]["all"]["mean_fwd_ret_pct"] is None

    assert res.per_symbol["MSFT"]["sessions"] == 26
    assert res.missing_horizon_counts["MSFT"] == {10: 10, 30: 26, 75: 26}
    assert res.per_symbol["MSFT"]["splits"]["evaluation"]["10"]["all"]["count"] == 16
    assert res.per_symbol["MSFT"]["splits"]["evaluation"]["30"]["all"]["count"] == 0

    assert res.pooled["sessions"] == 72
    assert res.pooled["missing_horizon_counts"] == {"10": 20, "30": 56, "75": 72}
    assert res.pooled["splits"]["evaluation"]["10"]["all"]["count"] == 52
    assert res.pooled["splits"]["evaluation"]["30"]["all"]["count"] == 16
    assert res.pooled["splits"]["evaluation"]["75"]["all"]["count"] == 0

    # Short series triggers gate3/gate4 no_data counts transparently.
    assert res.gate_no_data_counts["AAPL"]["gate3_no_data"] == 46
    assert res.gate_no_data_counts["AAPL"]["gate4_no_data"] == 46
    assert res.gate_no_data_counts["AAPL"]["gate5_no_data"] == 0
    assert res.pooled["gate_no_data_counts"]["gate3_no_data"] == 72


# ---------------------------------------------------------------------------
# Purged split boundary by t + h
# ---------------------------------------------------------------------------

def test_purge_boundary_by_t_plus_h_evaluation_purged_holdout():
    cfg = income_config.load_income_rules()
    dates = _trading_days(dt.date(2024, 10, 1), 110)
    idx_2024_end = dates.index(dt.date(2024, 12, 31))
    idx_2025_start = dates.index(dt.date(2025, 1, 2))
    assert idx_2025_start == idx_2024_end + 1

    # Exactly on boundary for h=10:
    t_eval_idx = idx_2024_end - 10      # exit_date == 2024-12-31 -> evaluation
    t_purged_idx = t_eval_idx + 1       # exit_date == 2025-01-02 -> purged
    t_holdout_idx = idx_2025_start      # t >= 2025-01-01 -> holdout

    aapl = _make_bars("AAPL", dates, _alternating_closes(190.0, 0.01, len(dates)))
    vix = _make_vix(dates, [18.0] * len(dates))

    res = iv.run_underlying_entry_study(
        cfg,
        {"AAPL": aapl},
        vix,
        macro_events=[],
        start=dates[t_eval_idx].isoformat(),
        end=dates[t_holdout_idx + 2].isoformat(),  # includes t_eval..t_holdout+2
    )

    by_date = {o["date"]: o for o in res.observations if o["symbol"] == "AAPL"}
    assert by_date[dates[t_eval_idx].isoformat()]["outcomes"][10]["exit_date"] == "2024-12-31"
    assert by_date[dates[t_eval_idx].isoformat()]["outcomes"][10]["split"] == "evaluation"

    assert by_date[dates[t_purged_idx].isoformat()]["outcomes"][10]["exit_date"] == "2025-01-02"
    assert by_date[dates[t_purged_idx].isoformat()]["outcomes"][10]["split"] == "purged"

    assert by_date[dates[t_holdout_idx].isoformat()]["outcomes"][10]["split"] == "holdout"

    # Exactly 1 evaluation entry (t_eval_idx), 10 purged entries (t_eval_idx+1..idx_2024_end),
    # and 3 holdout entries (t_holdout_idx..t_holdout_idx+2) for h=10.
    assert res.per_symbol["AAPL"]["splits"]["evaluation"]["10"]["all"]["count"] == 1
    assert res.purged_counts["AAPL"][10] == 10
    assert res.pooled["purged_counts"]["10"] == 10
    assert res.per_symbol["AAPL"]["splits"]["holdout"]["10"]["all"]["count"] == 3

    # For h=30, all 11 pre-2025 entries (t_eval_idx..idx_2024_end) cross into 2025 -> purged.
    assert res.per_symbol["AAPL"]["splits"]["evaluation"]["30"]["all"]["count"] == 0
    assert res.purged_counts["AAPL"][30] == 11
    assert res.per_symbol["AAPL"]["splits"]["holdout"]["30"]["all"]["count"] == 3

    # Dates outside [2009-01-01, 2026-12-31] are neither evaluation, holdout, nor purged.
    early_dates = _trading_days(dt.date(2008, 11, 3), 50)
    early_aapl = _make_bars("AAPL", early_dates, _alternating_closes(100.0, 0.01, len(early_dates)))
    early_res = iv.run_underlying_entry_study(
        cfg,
        {"AAPL": early_aapl},
        _make_vix(early_dates, [20.0] * len(early_dates)),
        macro_events=[],
        start=early_dates[15].isoformat(),
        end="2008-12-31",
    )
    assert early_res.per_symbol["AAPL"]["splits"]["evaluation"]["10"]["all"]["count"] == 0
    assert early_res.per_symbol["AAPL"]["splits"]["holdout"]["10"]["all"]["count"] == 0
    assert early_res.purged_counts["AAPL"][10] == 0


# ---------------------------------------------------------------------------
# Signal vs all cohort distinction, adjusted bars only, and no look-ahead
# ---------------------------------------------------------------------------

def test_signal_vs_all_cohort_adjusted_bars_only_and_no_lookahead():
    cfg = income_config.load_income_rules()
    dates = _trading_days(dt.date(2022, 10, 3), 530)
    t_idx, tsla_closes = _find_entry_ready_idx(cfg, dates, start_idx=465, end_idx=500)
    assert t_idx + 15 < len(dates)

    # Make t_idx + 1 a non-red-day (fails Gate 4) and t_idx + 2 unsafe (VIX +40% spike).
    tsla_closes[t_idx + 1] = max(tsla_closes[t_idx - 60 : t_idx + 1]) * 1.02
    tsla_closes[t_idx + 2] = tsla_closes[t_idx + 1] * 0.94  # would pass G4, blocked by G1

    qqq_closes = _wavy_uptrend_closes(len(dates), start_price=300.0, drift_log=0.0012, wave_amp=0.01)
    vix_vals = [20.0] * len(dates)
    vix_vals[t_idx + 2] = 28.0  # +40% spike -> Gate 1 unsafe on t_idx + 2

    # Verify raw_close / adj_factor changes (including a 2:1 split inside the window)
    # do NOT affect Track 3 when adjusted OHLC is identical.
    adj_factors = [0.25 if i < t_idx + 5 else 0.50 for i in range(len(dates))]
    bars_unit = {
        "QQQ": _make_bars("QQQ", dates, qqq_closes),
        "TSLA": _make_bars("TSLA", dates, tsla_closes),
    }
    bars_split = {
        "QQQ": _make_bars("QQQ", dates, qqq_closes, adj_factors=adj_factors),
        "TSLA": _make_bars("TSLA", dates, tsla_closes, adj_factors=adj_factors),
    }
    vix = _make_vix(dates, vix_vals)
    macro_far = [{"name": "FOMC", "date": "2026-12-16"}]

    res_unit = iv.run_underlying_entry_study(
        cfg,
        bars_unit,
        vix,
        macro_events=macro_far,
        start=dates[t_idx].isoformat(),
        end=dates[t_idx + 2].isoformat(),
    )
    res_split = iv.run_underlying_entry_study(
        cfg,
        bars_split,
        vix,
        macro_events=macro_far,
        start=dates[t_idx].isoformat(),
        end=dates[t_idx + 2].isoformat(),
    )

    # Identical across raw scale / split changes.
    assert iv.track3_summary_for_report(res_unit) == iv.track3_summary_for_report(res_split)
    assert res_unit.observations == res_split.observations

    tsla_obs = {o["date"]: o for o in res_unit.observations if o["symbol"] == "TSLA"}
    o0 = tsla_obs[dates[t_idx].isoformat()]
    o1 = tsla_obs[dates[t_idx + 1].isoformat()]
    o2 = tsla_obs[dates[t_idx + 2].isoformat()]

    assert (o0["g1_safe"], o0["g3_pass"], o0["g4_pass"], o0["g5_pass"], o0["is_signal"]) == (
        True, True, True, True, True
    )
    assert o1["g4_pass"] is False and o1["is_signal"] is False
    assert o2["g1_safe"] is False and o2["is_signal"] is False

    tsla_10 = res_unit.per_symbol["TSLA"]["splits"]["evaluation"]["10"]
    assert tsla_10["signal"]["count"] == 1
    assert tsla_10["all"]["count"] == 3
    assert tsla_10["signal"]["mean_fwd_ret_pct"] == pytest.approx(o0["outcomes"][10]["fwd_ret_pct"], abs=1e-12)
    assert tsla_10["all"]["mean_fwd_ret_pct"] == pytest.approx(
        statistics.fmean([o["outcomes"][10]["fwd_ret_pct"] for o in (o0, o1, o2)]), abs=1e-12
    )
    assert tsla_10["signal"]["mean_fwd_ret_pct"] != tsla_10["all"]["mean_fwd_ret_pct"]

    # No look-ahead: shock bar t_idx + 1 with extreme prices and VIX spike.
    tsla_shock = list(tsla_closes)
    qqq_shock = list(qqq_closes)
    vix_shock = list(vix_vals)
    tsla_shock[t_idx + 1] = 1.0
    qqq_shock[t_idx + 1] = 1.0
    vix_shock[t_idx + 1] = 180.0
    res_shock = iv.run_underlying_entry_study(
        cfg,
        {
            "QQQ": _make_bars("QQQ", dates, qqq_shock),
            "TSLA": _make_bars("TSLA", dates, tsla_shock),
        },
        _make_vix(dates, vix_shock),
        macro_events=macro_far,
        start=dates[t_idx].isoformat(),
        end=dates[t_idx].isoformat(),
    )
    o0_shock = next(o for o in res_shock.observations if o["symbol"] == "TSLA")
    assert o0_shock["atr"] == o0["atr"]
    assert (
        o0_shock["g1_safe"], o0_shock["g3_pass"], o0_shock["g4_pass"], o0_shock["g5_pass"], o0_shock["is_signal"]
    ) == (o0["g1_safe"], o0["g3_pass"], o0["g4_pass"], o0["g5_pass"], o0["is_signal"])


# ---------------------------------------------------------------------------
# CLI integration
# ---------------------------------------------------------------------------

def test_cli_writes_track3_to_report_json_and_md(tmp_path, monkeypatch):
    dates = _trading_days(dt.date(2024, 1, 2), 45)
    bars = {
        "SPY": [_bar_dict(d, c) for d, c in zip(dates, _alternating_closes(450.0, 0.008, 45))],
        "QQQ": [_bar_dict(d, c) for d, c in zip(dates, _alternating_closes(400.0, 0.008, 45))],
        "AAPL": [_bar_dict(d, c) for d, c in zip(dates, _alternating_closes(180.0, 0.01, 45))],
        "AAPU": [_bar_dict(d, c) for d, c in zip(dates, _alternating_closes(25.0, 0.03, 45))],
    }
    bars_path = tmp_path / "bars.json"
    bars_path.write_text(json.dumps(bars), encoding="utf-8")
    vix_dir = _write_vix_dir(tmp_path / "vix", dates, [18.0] * len(dates))
    macro_csv = tmp_path / "macro.csv"
    macro_csv.write_text("name,date\nFOMC,2026-12-16\n", encoding="utf-8")
    out_dir = tmp_path / "out"
    monkeypatch.delenv("DATABASE_URL", raising=False)

    rc = study.main([
        "--bars-json", str(bars_path),
        "--vix-dir", str(vix_dir),
        "--macro-csv", str(macro_csv),
        "--symbols", "AAPL", "AAPU",
        "--start", dates[20].isoformat(),
        "--end", dates[-1].isoformat(),
        "--skip-sensitivity",
        "--out", str(out_dir),
    ])
    assert rc == 0

    rj = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
    rm = (out_dir / "report.md").read_text(encoding="utf-8")

    assert "track3" in rj
    t3 = rj["track3"]
    assert t3["horizons"] == [10, 30, 75]
    assert t3["atr_period"] == 14
    assert len(t3["base_symbols"]) == 14
    assert "AAPU" not in t3["base_symbols"]
    assert "AAPU" not in t3["per_symbol"]
    assert set(t3["per_symbol"]) == set(t3["base_symbols"])
    assert t3["per_symbol"]["AAPL"]["in_bars"] is True
    assert t3["per_symbol"]["AAPL"]["sessions"] == 25  # indices 20..44
    assert t3["per_symbol"]["AAPL"]["missing_horizon_counts"] == {"10": 10, "30": 25, "75": 25}
    assert t3["per_symbol"]["MSFT"]["in_bars"] is False
    assert t3["per_symbol"]["MSFT"]["sessions"] == 0
    assert t3["pooled"]["sessions"] == 50  # AAPL (25) + QQQ (25)

    assert "## Track 3: Underlying Entry Study" in rm
    assert "AAPL" in rm
    assert "missing" in rm.lower()
    assert "purged" in rm.lower()
