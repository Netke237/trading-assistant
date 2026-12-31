"""Tests for INCOME-STAGE2-STUDY T3 (#1149): trade simulation, de-overlap, pricing scale, and marks.

Synthetic fixtures only: no database, no network.
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import math
import sys
from decimal import Decimal
from pathlib import Path

import pytest

_BACKEND = Path(__file__).resolve().parents[1]
_SCRIPTS = _BACKEND / "scripts"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from app.services import income_config  # noqa: E402
from app.services import income_put_selection  # noqa: E402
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


def _bar(
    d: dt.date,
    close: float,
    *,
    adj_factor: float = 1.0,
) -> dict:
    return {
        "date": d.isoformat(),
        "open": close,
        "high": close * 1.005,
        "low": close * 0.995,
        "close": close,
        "volume": 1_000_000.0,
        "adj_factor": adj_factor,
    }


def _make_bars(
    symbol: str,
    dates: list[dt.date],
    closes: list[float],
    *,
    adj_factors: list[float] | None = None,
) -> ivd.SymbolBars:
    assert len(dates) == len(closes)
    if adj_factors is not None:
        assert len(adj_factors) == len(closes)
    rows = [
        _bar(d, c, adj_factor=1.0 if adj_factors is None else adj_factors[i])
        for i, (d, c) in enumerate(zip(dates, closes))
    ]
    return ivd.make_symbol_bars(symbol, rows)


def _alternating_closes(start_price: float, step_log: float, count: int) -> list[float]:
    closes = [start_price]
    for i in range(1, count):
        mult = math.exp(step_log if i % 2 == 1 else -step_log)
        closes.append(closes[-1] * mult)
    return closes


def _make_vix(dates: list[dt.date], values: list[float]) -> ivd.VixSeries:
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


def _make_fill_candidate(
    signal_date: dt.date,
    fill_date: dt.date,
    symbol: str,
    *,
    mapped_from: str | None = None,
    rsi_tier: str = "atm_put",
    weekly_rsi: float | None = 55.0,
) -> iv.FillCandidate:
    return iv.FillCandidate(
        signal_date=signal_date.isoformat(),
        fill_date=fill_date.isoformat(),
        symbol=symbol,
        mapped_from=mapped_from,
        rsi_tier=rsi_tier,
        iv_status="pass",
        atm_iv_pct=60.0,
        weekly_rsi=weekly_rsi,
        daily_rsi=50.0,
        day_change_pct=-6.0,
        pullback_pct=12.0,
        weekly_green_clouds=3,
        daily_green_clouds=3,
    )


def _make_replay(
    fill_candidates_by_run: dict[str, list[iv.FillCandidate]],
    *,
    start: str,
    end: str,
) -> iv.GateReplayResult:
    full_map = {run: list(fill_candidates_by_run.get(run, [])) for run in iv.RUN_NAMES}
    return iv.GateReplayResult(
        start=start,
        end=end,
        trading_days=[],
        signal_days=[],
        daily_lookback_days=1137,
        funnels={run: {} for run in iv.RUN_NAMES},
        fill_candidates=full_map,
        gate1_by_date={},
        universe_drops=[],
    )


def _base_market_bars(
    dates: list[dt.date],
    *,
    stock_symbol: str = "TSLA",
    stock_start: float = 100.0,
    stock_step_log: float = 0.045,
    vix_level: float = 24.0,
) -> tuple[dict[str, ivd.SymbolBars], ivd.VixSeries]:
    spy = _make_bars("SPY", dates, _alternating_closes(400.0, 0.01, len(dates)))
    qqq = _make_bars("QQQ", dates, _alternating_closes(350.0, 0.01, len(dates)))
    stk = _make_bars(stock_symbol, dates, _alternating_closes(stock_start, stock_step_log, len(dates)))
    vix = _make_vix(dates, [vix_level] * len(dates))
    return {"SPY": spy, "QQQ": qqq, stock_symbol: stk}, vix


# ---------------------------------------------------------------------------
# Acceptance 1: synthetic chain selection, RSI steering, and symbol de-overlap
# ---------------------------------------------------------------------------

def test_synthetic_chain_selection_and_symbol_de_overlap():
    cfg = income_config.load_income_rules()
    dates = _trading_days(dt.date(2024, 1, 2), 140)
    # High-volatility stock (~71% RV) so multiple strikes qualify on monthly_churn & low_risk_weekly.
    bars_map, vix = _base_market_bars(dates, stock_symbol="TSLA", stock_start=100.0, stock_step_log=0.055, vix_level=28.0)
    nvda = _make_bars("NVDA", dates, _alternating_closes(100.0, 0.055, len(dates)))
    bars_map["NVDA"] = nvda

    f_idx = 25
    t_day = dates[f_idx - 1]
    f_day = dates[f_idx]

    # Verify RSI-tier strike steering directly: atm_put picks highest qualifying strike, otm_put picks lowest.
    c_atm = _make_fill_candidate(t_day, f_day, "TSLA", rsi_tier="atm_put")
    c_otm = _make_fill_candidate(t_day, f_day, "TSLA", rsi_tier="otm_put")
    rep_atm = _make_replay({"full": [c_atm]}, start=t_day.isoformat(), end=dates[-1].isoformat())
    rep_otm = _make_replay({"full": [c_otm]}, start=t_day.isoformat(), end=dates[-1].isoformat())

    res_atm = iv.simulate_trades(cfg, rep_atm, bars_map, vix, variants=("monthly_churn",))
    res_otm = iv.simulate_trades(cfg, rep_otm, bars_map, vix, variants=("monthly_churn",))
    assert len(res_atm.trades["full"]["monthly_churn"]) == 1
    assert len(res_otm.trades["full"]["monthly_churn"]) == 1

    trade_atm = res_atm.trades["full"]["monthly_churn"][0]
    trade_otm = res_otm.trades["full"]["monthly_churn"][0]

    # Verify selected expiry comes from synthetic_expiries and satisfies monthly_churn band via evaluate_put_row.
    valid_exps = set(iv.synthetic_expiries(f_day))
    assert trade_atm["expiry"] in valid_exps
    assert trade_otm["expiry"] == trade_atm["expiry"]
    mc_cfg = cfg["put_selection"]["modes"]["monthly_churn"]
    assert mc_cfg["dte_min"] <= trade_atm["dte"] <= mc_cfg["dte_max"]

    chain_fn, spot_fn = iv.make_chain_and_spot_fns(bars_map, vix, as_of=f_day)
    chain = chain_fn("TSLA", mc_cfg["dte_min"], mc_cfg["dte_max"], today_et=f_day)
    assert chain["status"] == "ok" and chain["expiry"] == trade_atm["expiry"]
    spot_f = spot_fn("TSLA")
    assert spot_f is not None
    passing = [
        income_put_selection.evaluate_put_row(cfg, row, spot=spot_f, mode="monthly_churn")
        for row in chain["rows"]
    ]
    passing = [e for e in passing if e["fail"] is None]
    assert len(passing) >= 2, "fixture should produce multiple qualifying strikes for steering check"
    assert trade_atm["strike"] == max(e["strike"] for e in passing)
    assert trade_otm["strike"] == min(e["strike"] for e in passing)
    assert trade_atm["strike"] > trade_otm["strike"]

    # De-overlap per (run, variant, post_swap_symbol):
    # - second TSLA candidate inside [f_day, exit_day] -> skipped_overlap
    # - third TSLA candidate ON exit_day (inclusive!) -> skipped_overlap
    # - fourth TSLA candidate on session AFTER exit_day -> opens!
    # - NVDA candidate during TSLA's open window -> opens!
    # - same overlapping TSLA candidate in a different run (drop_gate1) -> opens!
    exit_iso = trade_atm["exit_date"]
    exit_idx = next(i for i, d in enumerate(dates) if d.isoformat() == exit_iso)
    assert exit_idx > f_idx + 1, "expected trade to stay open past f_day + 1"
    after_idx = exit_idx + 1
    assert after_idx + 35 < len(dates)

    tsla_1 = _make_fill_candidate(dates[f_idx - 1], dates[f_idx], "TSLA", rsi_tier="atm_put")
    tsla_overlap_mid = _make_fill_candidate(dates[f_idx], dates[f_idx + 1], "TSLA", rsi_tier="atm_put")
    tsla_overlap_exit = _make_fill_candidate(dates[exit_idx - 1], dates[exit_idx], "TSLA", rsi_tier="atm_put")
    tsla_after = _make_fill_candidate(dates[after_idx - 1], dates[after_idx], "TSLA", rsi_tier="atm_put")
    nvda_during = _make_fill_candidate(dates[f_idx], dates[f_idx + 1], "NVDA", rsi_tier="atm_put")

    replay = _make_replay(
        {
            "full": [tsla_1, tsla_overlap_mid, tsla_overlap_exit, nvda_during, tsla_after],
            "drop_gate1": [tsla_overlap_mid],
        },
        start=t_day.isoformat(),
        end=dates[-1].isoformat(),
    )
    res = iv.simulate_trades(
        cfg,
        replay,
        bars_map,
        vix,
        variants=("monthly_churn", "low_risk_weekly"),
    )

    mc_counts = res.counts["full"]["monthly_churn"]
    assert mc_counts["candidates"] == 5
    assert mc_counts["skipped_overlap"] == 2
    assert mc_counts["completed"] == 3
    assert mc_counts["no_fill"] == 0
    assert mc_counts["no_put"] == 0
    assert mc_counts["incomplete"] == 0
    assert mc_counts["vix_missing"] == 0

    mc_tsla_trades = [t for t in res.trades["full"]["monthly_churn"] if t["symbol"] == "TSLA"]
    assert [t["fill_date"] for t in mc_tsla_trades] == [f_day.isoformat(), dates[after_idx].isoformat()]
    assert mc_tsla_trades[1]["fill_date"] > mc_tsla_trades[0]["exit_date"]
    assert any(t["symbol"] == "NVDA" and t["fill_date"] == dates[f_idx + 1].isoformat()
               for t in res.trades["full"]["monthly_churn"])

    # Different run opens independently despite full's open put.
    assert res.counts["drop_gate1"]["monthly_churn"]["completed"] == 1
    assert res.counts["drop_gate1"]["monthly_churn"]["skipped_overlap"] == 0

    # Cross-run memoized lifecycle outcomes must not alias mutable marks lists.
    shared_rep = _make_replay(
        {"full": [tsla_1], "drop_gate1": [tsla_1]},
        start=t_day.isoformat(),
        end=dates[-1].isoformat(),
    )
    shared_res = iv.simulate_trades(cfg, shared_rep, bars_map, vix, variants=("monthly_churn",))
    m_full = shared_res.trades["full"]["monthly_churn"][0]["marks"]
    m_dg1 = shared_res.trades["drop_gate1"]["monthly_churn"][0]["marks"]
    assert m_full == m_dg1 and m_full is not m_dg1
    assert m_full[0] is not m_dg1[0]

    # Different variant (low_risk_weekly) maintains its own independent overlap state.
    lrw_counts = res.counts["full"]["low_risk_weekly"]
    assert lrw_counts["candidates"] == 5
    assert lrw_counts["completed"] + lrw_counts["skipped_overlap"] + lrw_counts["no_put"] == 5
    # Verify no two completed trades in any (run, variant, symbol) ever overlap.
    for run in iv.RUN_NAMES:
        for variant in ("monthly_churn", "low_risk_weekly"):
            by_sym: dict[str, list[dict]] = {}
            for t in res.trades[run][variant]:
                by_sym.setdefault(t["symbol"], []).append(t)
            for sym_trades in by_sym.values():
                sym_trades.sort(key=lambda t: t["fill_date"])
                for prev, nxt in zip(sym_trades, sym_trades[1:]):
                    assert nxt["fill_date"] > prev["exit_date"]


@pytest.mark.parametrize("mid", [0.0, -1.0])
def test_haircut_of_non_positive_mid_is_zero_bid_and_ask(mid):
    assert iv.haircut_bid_ask(mid, 8.0) == (Decimal("0.00"), Decimal("0.00"))


def test_put_lifecycle_zero_ask_mark_triggers_early_buyback():
    # A 0.00 haircut ask is at or below the buy-back price, so the put closes that
    # day and is charged the buy-back price (not 0.00) plus both fee legs.
    dates = [dt.date(2024, 1, 2), dt.date(2024, 1, 3), dt.date(2024, 1, 4)]
    status, out = iv.simulate_single_put_lifecycle(
        symbol="XYZ",
        bars=_make_bars("XYZ", dates, [90.0, 95.0, 95.0]),
        vix=None,
        fill_date="2024-01-02",
        expiry="2024-01-04",
        strike=90.0,
        credit=4.80,
        sell_ask_fill=5.20,
        buy_back_price=2.40,
        scale=1.0,
        spread_pct=8.0,
        mid_fn=lambda d_iso, _spot, _t: 0.0,
    )
    assert status == "completed" and out is not None
    assert out["exit_reason"] == "early_buyback"
    assert out["exit_date"] == "2024-01-03"
    assert out["net_pnl"] == 238.70
    assert out["marks"][-1] == {"date": "2024-01-03", "sell_ask": 0.0, "m": 238.70}


# ---------------------------------------------------------------------------
# Acceptance 2: Known-Answer rows 3 & 4 (early buy-back and expiry assignment)
# ---------------------------------------------------------------------------

def test_put_lifecycle_early_buyback_and_expiry_assignment():
    # Entry setup from #1140 Known-Answer rows 3 & 4:
    # strike 90, BS_mid_entry = 5.00, 8% spread -> sellBid = 4.80, sellAsk = 5.20,
    # credit = 4.80, buy_back_price = 2.40, collateral = 9000.00, fee = $0.65/leg.
    bid_d, ask_d = iv.haircut_bid_ask(5.00, 8.0)
    assert bid_d == Decimal("4.80")
    assert ask_d == Decimal("5.20")
    credit = float(bid_d)
    buy_back = 2.40

    dates = [
        dt.date(2024, 1, 2),  # fill f
        dt.date(2024, 1, 3),  # day A: mid 2.35 -> sellAsk 2.45 (stays open)
        dt.date(2024, 1, 4),  # day B: mid 2.30 -> sellAsk 2.40 (closes early)
        dt.date(2024, 1, 5),  # expiry
    ]

    # Row 3: early buy-back on Day B
    bars_early = _make_bars("XYZ", dates, [90.0, 92.0, 93.0, 82.0])
    mids_early = {
        "2024-01-03": 2.35,
        "2024-01-04": 2.30,
    }
    status_e, out_e = iv.simulate_single_put_lifecycle(
        symbol="XYZ",
        bars=bars_early,
        vix=None,
        fill_date="2024-01-02",
        expiry="2024-01-05",
        strike=90.0,
        credit=credit,
        sell_ask_fill=float(ask_d),
        buy_back_price=buy_back,
        scale=1.0,
        spread_pct=8.0,
        mid_fn=lambda d_iso, _spot, _t: mids_early[d_iso],
    )
    assert status_e == "completed" and out_e is not None
    assert out_e["exit_date"] == "2024-01-04"
    assert out_e["days_held"] == 2
    assert out_e["exit_reason"] == "early_buyback"
    assert out_e["assigned"] is False
    assert out_e["assignment_loss"] == 0.0
    assert out_e["collateral"] == 9000.0
    assert out_e["net_pnl"] == 238.70
    assert out_e["return_on_collateral"] == pytest.approx(238.70 / 9000.0, abs=1e-6)
    assert round(out_e["return_on_collateral"] * 100.0, 4) == 2.6522
    assert out_e["marks"] == [
        {"date": "2024-01-02", "sell_ask": 5.20, "m": -40.65},
        {"date": "2024-01-03", "sell_ask": 2.45, "m": 234.35},
        {"date": "2024-01-04", "sell_ask": 2.40, "m": 238.70},
    ]

    # Row 4: never hits buy-back, expires at 82.00 -> assignment loss 8.00, net -320.65
    mids_hold = {
        "2024-01-03": 4.00,  # sellAsk 4.16 > 2.40
        "2024-01-04": 6.50,  # sellAsk 6.76 > 2.40
    }
    status_a, out_a = iv.simulate_single_put_lifecycle(
        symbol="XYZ",
        bars=bars_early,
        vix=None,
        fill_date="2024-01-02",
        expiry="2024-01-05",
        strike=90.0,
        credit=credit,
        sell_ask_fill=float(ask_d),
        buy_back_price=buy_back,
        scale=1.0,
        spread_pct=8.0,
        mid_fn=lambda d_iso, _spot, _t: mids_hold[d_iso],
    )
    assert status_a == "completed" and out_a is not None
    assert out_a["exit_date"] == "2024-01-05"
    assert out_a["days_held"] == 3
    assert out_a["exit_reason"] == "assigned_at_expiry"
    assert out_a["assigned"] is True
    assert out_a["assignment_loss"] == 8.0
    assert out_a["collateral"] == 9000.0
    assert out_a["net_pnl"] == -320.65
    assert out_a["return_on_collateral"] == pytest.approx(-320.65 / 9000.0, abs=1e-6)
    assert round(out_a["return_on_collateral"] * 100.0, 4) == -3.5628
    assert out_a["marks"][-1] == {"date": "2024-01-05", "sell_ask": 8.0, "m": -320.65}

    # Bonus: expired worthless (close 95.00 > strike 90.00) -> 1 leg fee ($0.65)
    bars_worthless = _make_bars("XYZ", dates, [90.0, 91.0, 92.0, 95.0])
    status_w, out_w = iv.simulate_single_put_lifecycle(
        symbol="XYZ",
        bars=bars_worthless,
        vix=None,
        fill_date="2024-01-02",
        expiry="2024-01-05",
        strike=90.0,
        credit=credit,
        sell_ask_fill=float(ask_d),
        buy_back_price=buy_back,
        scale=1.0,
        spread_pct=8.0,
        mid_fn=lambda d_iso, _spot, _t: 3.00,
    )
    assert status_w == "completed" and out_w is not None
    assert out_w["exit_reason"] == "expired_worthless"
    assert out_w["assigned"] is False
    assert out_w["assignment_loss"] == 0.0
    assert out_w["net_pnl"] == 479.35

    # End-to-end check through simulate_trades using real Black-Scholes quotes:
    # Rally triggers early buy-back; crash triggers expiry assignment.
    cfg = income_config.load_income_rules()
    full_dates = _trading_days(dt.date(2024, 1, 2), 80)
    f_idx = 25
    rally_closes = _alternating_closes(100.0, 0.05, len(full_dates))
    for i in range(f_idx + 1, len(full_dates)):
        rally_closes[i] = 180.0
    crash_closes = _alternating_closes(100.0, 0.05, len(full_dates))
    for i in range(f_idx + 1, len(full_dates)):
        crash_closes[i] = 40.0

    spy = _make_bars("SPY", full_dates, _alternating_closes(400.0, 0.01, len(full_dates)))
    qqq = _make_bars("QQQ", full_dates, _alternating_closes(350.0, 0.01, len(full_dates)))
    vix = _make_vix(full_dates, [26.0] * len(full_dates))
    fc = _make_fill_candidate(full_dates[f_idx - 1], full_dates[f_idx], "TSLA", rsi_tier="atm_put")
    rep = _make_replay({"full": [fc]}, start=full_dates[f_idx - 1].isoformat(), end=full_dates[-1].isoformat())

    res_rally = iv.simulate_trades(
        cfg, rep, {"SPY": spy, "QQQ": qqq, "TSLA": _make_bars("TSLA", full_dates, rally_closes)}, vix,
        variants=("monthly_churn",),
    )
    t_rally = res_rally.trades["full"]["monthly_churn"][0]
    assert t_rally["exit_reason"] == "early_buyback"
    assert t_rally["exit_date"] < t_rally["expiry"]
    assert t_rally["net_pnl"] == pytest.approx((t_rally["credit"] - t_rally["buy_back_price"]) * 100.0 - 1.30, abs=1e-9)

    res_crash = iv.simulate_trades(
        cfg, rep, {"SPY": spy, "QQQ": qqq, "TSLA": _make_bars("TSLA", full_dates, crash_closes)}, vix,
        variants=("monthly_churn",),
    )
    t_crash = res_crash.trades["full"]["monthly_churn"][0]
    assert t_crash["exit_reason"] == "assigned_at_expiry"
    assert t_crash["assigned"] is True
    assert t_crash["assignment_loss"] == pytest.approx(t_crash["strike"] - 40.0, abs=1e-9)
    assert t_crash["net_pnl"] == pytest.approx((t_crash["credit"] - t_crash["assignment_loss"]) * 100.0 - 0.65, abs=1e-9)


# ---------------------------------------------------------------------------
# Pricing scale: split inside trade life, split on fill, signal close != fill close
# ---------------------------------------------------------------------------

def test_split_inside_trade_creates_no_artificial_assignment_loss():
    cfg = income_config.load_income_rules()
    dates = _trading_days(dt.date(2024, 1, 2), 90)
    f_idx = 25
    split_idx = f_idx + 5

    # Adjusted path stays around 100.0 (no real price drop).
    adj_closes = _alternating_closes(100.0, 0.055, len(full := dates))
    # 2:1 split at split_idx: pre-split raw = 2 * adj (adj_factor = 0.5); post-split raw = adj (adj_factor = 1.0).
    adj_factors = [0.5 if i < split_idx else 1.0 for i in range(len(full))]
    raw_closes = [adj_closes[i] / adj_factors[i] for i in range(len(full))]

    spy = _make_bars("SPY", full, _alternating_closes(400.0, 0.01, len(full)))
    qqq = _make_bars("QQQ", full, _alternating_closes(350.0, 0.01, len(full)))
    tsla = _make_bars("TSLA", full, raw_closes, adj_factors=adj_factors)
    vix = _make_vix(full, [28.0] * len(full))
    # Keep VIX elevated and post-fill adjusted close slightly above the strike (0.88 * f_adj ->
    # ~186 on pre-split raw scale vs 185 strike, and ~93 post-split raw) so the put rides through
    # the 2:1 split all the way to expiry without hitting early buy-back, proving expiry settlement
    # uses scale=2.0!
    vix_vals = [28.0] * len(full)
    for i in range(f_idx + 1, len(full)):
        vix_vals[i] = 60.0
    vix = _make_vix(full, vix_vals)

    f_adj = adj_closes[f_idx]
    exp_idx = next(i for i, d in enumerate(full) if d.isoformat() == "2024-03-08")
    for i in range(f_idx + 1, len(full)):
        # Flat across the 2:1 split at 0.88 * f_adj (~186 pre-split raw vs 185 strike), with a
        # brief dip the session before expiry so the put stays above buy-back price and settles
        # at expiry (proving expiry intrinsic uses scale=2.0 and never sees raw ~93!).
        mult = 0.80 if i == exp_idx - 1 else 0.88
        adj_closes[i] = f_adj * mult
        raw_closes[i] = adj_closes[i] / adj_factors[i]
    tsla = _make_bars("TSLA", full, raw_closes, adj_factors=adj_factors)

    fc = _make_fill_candidate(full[f_idx - 1], full[f_idx], "TSLA", rsi_tier="atm_put")
    rep = _make_replay({"full": [fc]}, start=full[f_idx - 1].isoformat(), end=full[-1].isoformat())
    res = iv.simulate_trades(cfg, rep, {"SPY": spy, "QQQ": qqq, "TSLA": tsla}, vix, variants=("monthly_churn",))

    assert len(res.trades["full"]["monthly_churn"]) == 1
    trade = res.trades["full"]["monthly_churn"][0]
    assert trade["scale"] == pytest.approx(2.0, abs=1e-9)
    assert trade["raw_scale_unknown"] is False
    # Priced at pre-split raw level (~200), not adjusted (~100).
    assert trade["strike"] > 130.0
    assert trade["strike"] < f_adj * 0.88 * 2.0
    # Marks across the 2:1 split ex-date must stay smooth (no jump to deep ITM).
    marks_by_date = {m["date"]: m for m in trade["marks"]}
    pre_split_ask = marks_by_date[full[split_idx - 1].isoformat()]["sell_ask"]
    on_split_ask = marks_by_date[full[split_idx].isoformat()]["sell_ask"]
    assert on_split_ask < pre_split_ask * 1.05
    assert trade["exit_reason"] == "expired_worthless"
    assert trade["assigned"] is False
    assert trade["assignment_loss"] == 0.0
    assert trade["net_pnl"] > 0.0


def test_split_on_fill_prices_at_raw_close():
    cfg = income_config.load_income_rules()
    dates = _trading_days(dt.date(2024, 1, 2), 90)
    f_idx = 25

    # 2:1 split ex-date IS f_idx: signal day t (f_idx - 1) traded raw ~200 (adj_factor=0.5),
    # fill day f (f_idx) traded raw ~100 (adj_factor=1.0).
    adj_closes = _alternating_closes(100.0, 0.055, len(dates))
    adj_factors = [0.5 if i < f_idx else 1.0 for i in range(len(dates))]
    raw_closes = [adj_closes[i] / adj_factors[i] for i in range(len(dates))]

    spy = _make_bars("SPY", dates, _alternating_closes(400.0, 0.01, len(dates)))
    qqq = _make_bars("QQQ", dates, _alternating_closes(350.0, 0.01, len(dates)))
    tsla = _make_bars("TSLA", dates, raw_closes, adj_factors=adj_factors)
    vix = _make_vix(dates, [28.0] * len(dates))

    fc = _make_fill_candidate(dates[f_idx - 1], dates[f_idx], "TSLA", rsi_tier="atm_put")
    rep = _make_replay({"full": [fc]}, start=dates[f_idx - 1].isoformat(), end=dates[-1].isoformat())
    res = iv.simulate_trades(cfg, rep, {"SPY": spy, "QQQ": qqq, "TSLA": tsla}, vix, variants=("monthly_churn",))

    trade = res.trades["full"]["monthly_churn"][0]
    raw_f = tsla.raw_close_by_date(dates[f_idx].isoformat())
    raw_t = tsla.raw_close_by_date(dates[f_idx - 1].isoformat())
    assert raw_f is not None and raw_t is not None
    assert raw_t > 1.7 * raw_f
    assert trade["scale"] == pytest.approx(1.0, abs=1e-9)
    assert trade["raw_scale_unknown"] is False
    # Put strike must sit on f's raw scale (~100), not t's pre-split raw scale (~200).
    assert 0.50 * raw_f <= trade["strike"] <= 1.10 * raw_f
    assert trade["collateral"] == trade["strike"] * 100.0


def test_signal_close_does_not_price_fill_close_does():
    cfg = income_config.load_income_rules()
    dates = _trading_days(dt.date(2024, 1, 2), 90)
    t_idx = 24
    f_idx = 25

    # High vol so IV clips at IV_MAX (2.50): even changing adj_close_t leaves IV_entry unchanged!
    base_adj = _alternating_closes(100.0, 0.14, len(dates))
    spy = _make_bars("SPY", dates, _alternating_closes(400.0, 0.01, len(dates)))
    qqq = _make_bars("QQQ", dates, _alternating_closes(350.0, 0.01, len(dates)))
    vix = _make_vix(dates, [30.0] * len(dates))
    fc = _make_fill_candidate(dates[t_idx], dates[f_idx], "TSLA", rsi_tier="atm_put")
    rep = _make_replay({"full": [fc]}, start=dates[t_idx].isoformat(), end=dates[-1].isoformat())

    def _run(closes: list[float], adj_factors: list[float]) -> dict:
        tsla = _make_bars("TSLA", dates, closes, adj_factors=adj_factors)
        res = iv.simulate_trades(cfg, rep, {"SPY": spy, "QQQ": qqq, "TSLA": tsla}, vix, variants=("monthly_churn",))
        assert len(res.trades["full"]["monthly_churn"]) == 1
        return res.trades["full"]["monthly_churn"][0]

    # Baseline (non-unit adj_factor on an unrelated early bar so raw_scale_unknown is False).
    af_base = [0.9999 if i == 0 else 1.0 for i in range(len(dates))]
    raw_base = [base_adj[i] / af_base[i] for i in range(len(dates))]
    t_base = _run(raw_base, af_base)

    # 1. Change raw_close_t drastically (compensating adj_factor_t) -> identical credit & strike.
    raw_diff_t = list(raw_base)
    af_diff_t = list(af_base)
    raw_diff_t[t_idx] = base_adj[t_idx] * 2.0
    af_diff_t[t_idx] = 0.5
    t_diff_raw_t = _run(raw_diff_t, af_diff_t)
    assert t_diff_raw_t["strike"] == t_base["strike"]
    assert t_diff_raw_t["credit"] == t_base["credit"]

    # 2. Change close_t itself (with IV pinned at IV_MAX) -> identical credit & strike.
    raw_shifted_t = list(raw_base)
    raw_shifted_t[t_idx] = base_adj[t_idx] * 0.90
    t_diff_close_t = _run(raw_shifted_t, af_base)
    assert t_diff_close_t["strike"] == t_base["strike"]
    assert t_diff_close_t["credit"] == t_base["credit"]

    # 3. Change close_f -> credit and strike change!
    raw_shifted_f = list(raw_base)
    raw_shifted_f[f_idx] = base_adj[f_idx] * 1.35
    t_diff_close_f = _run(raw_shifted_f, af_base)
    assert t_diff_close_f["strike"] != t_base["strike"]
    assert t_diff_close_f["credit"] != t_base["credit"]


# ---------------------------------------------------------------------------
# Edge cases: incomplete, vix_missing, no_fill, no_put, raw_scale_unknown,
# missing expiry bar gap, contracts=1 override
# ---------------------------------------------------------------------------

def test_incomplete_vix_missing_no_fill_no_put_and_raw_scale_unknown():
    cfg = income_config.load_income_rules()
    dates = _trading_days(dt.date(2024, 1, 2), 90)
    f_idx = 25
    t_day = dates[f_idx - 1]
    f_day = dates[f_idx]

    # 1. incomplete: data ends before expiry settlement (even if underlying rallies sharply!).
    short_dates = dates[: f_idx + 10]
    rally_short = _alternating_closes(100.0, 0.055, len(short_dates))
    for i in range(f_idx + 1, len(short_dates)):
        rally_short[i] = 250.0
    bars_short = {
        "SPY": _make_bars("SPY", short_dates, _alternating_closes(400.0, 0.01, len(short_dates))),
        "QQQ": _make_bars("QQQ", short_dates, _alternating_closes(350.0, 0.01, len(short_dates))),
        "TSLA": _make_bars("TSLA", short_dates, rally_short),
    }
    vix_short = _make_vix(short_dates, [28.0] * len(short_dates))
    fc = _make_fill_candidate(t_day, f_day, "TSLA", rsi_tier="atm_put")
    rep = _make_replay({"full": [fc]}, start=t_day.isoformat(), end=short_dates[-1].isoformat())
    res_inc = iv.simulate_trades(cfg, rep, bars_short, vix_short, variants=("monthly_churn",))
    assert res_inc.counts["full"]["monthly_churn"]["incomplete"] == 1
    assert res_inc.counts["full"]["monthly_churn"]["completed"] == 0
    assert res_inc.trades["full"]["monthly_churn"] == []

    # 2. vix_missing: bars cover expiry, but VIX ends 2 trading days after f (well within 7d stale limit!).
    bars_full, _vix_full = _base_market_bars(dates, stock_symbol="TSLA", stock_start=100.0, stock_step_log=0.055, vix_level=28.0)
    vix_trunc = _make_vix(dates[: f_idx + 3], [28.0] * (f_idx + 3))
    res_vix = iv.simulate_trades(cfg, rep, bars_full, vix_trunc, variants=("monthly_churn",))
    assert res_vix.counts["full"]["monthly_churn"]["vix_missing"] == 1
    assert res_vix.counts["full"]["monthly_churn"]["completed"] == 0
    assert res_vix.trades["full"]["monthly_churn"] == []

    # 3. no_fill: fill bar missing on f_day, and separately missing VIX on f_day.
    no_f_dates = [d for i, d in enumerate(dates) if i != f_idx]
    bars_no_f = dict(bars_full)
    bars_no_f["TSLA"] = _make_bars("TSLA", no_f_dates, _alternating_closes(100.0, 0.055, len(no_f_dates)))
    res_nf = iv.simulate_trades(cfg, rep, bars_no_f, _vix_full, variants=("monthly_churn",))
    assert res_nf.counts["full"]["monthly_churn"]["no_fill"] == 1
    assert res_nf.counts["full"]["monthly_churn"]["completed"] == 0

    vix_no_f = _make_vix([d for i, d in enumerate(dates) if i != f_idx], [28.0] * (len(dates) - 1))
    res_nf_vix = iv.simulate_trades(cfg, rep, bars_full, vix_no_f, variants=("monthly_churn",))
    assert res_nf_vix.counts["full"]["monthly_churn"]["no_fill"] == 1
    assert res_nf_vix.counts["full"]["monthly_churn"]["completed"] == 0

    # 4. no_put: impossibly high yield requirement drops at put_selection without crashing.
    cfg_tight = copy.deepcopy(cfg)
    cfg_tight["put_selection"]["modes"]["monthly_churn"]["min_yield_pct"] = 99.0
    res_np = iv.simulate_trades(cfg_tight, rep, bars_full, _vix_full, variants=("monthly_churn",))
    assert res_np.counts["full"]["monthly_churn"]["no_put"] == 1
    assert res_np.counts["full"]["monthly_churn"]["completed"] == 0

    # 5. raw_scale_unknown: all adj_factor == 1.0 -> scale = 1.0, raw_scale_unknown = True on trade.
    res_u = iv.simulate_trades(cfg, rep, bars_full, _vix_full, variants=("monthly_churn",))
    t_u = res_u.trades["full"]["monthly_churn"][0]
    assert t_u["scale"] == 1.0
    assert t_u["raw_scale_unknown"] is True


@pytest.mark.parametrize("later_close", [130.0, 70.0], ids=["winner", "loser"])
def test_trade_living_past_vix_end_is_excluded_whether_it_wins_or_loses(later_close):
    # VIX ends 2026-11-27, expiry is 2026-12-18. A rally would be bought back on
    # 2026-10-16, long before the VIX end; keeping only that side would bias results.
    dates = _trading_days(dt.date(2026, 10, 15), 54)
    assert dates[-1] == dt.date(2026, 12, 31)
    vix_dates = [d for d in dates if d <= dt.date(2026, 11, 27)]
    status, out = iv.simulate_single_put_lifecycle(
        symbol="XYZ",
        bars=_make_bars("XYZ", dates, [100.0] + [later_close] * (len(dates) - 1)),
        vix=_make_vix(vix_dates, [20.0] * len(vix_dates)),
        fill_date="2026-10-15",
        expiry="2026-12-18",
        strike=95.0,
        credit=2.00,
        sell_ask_fill=2.17,
        buy_back_price=1.00,
        scale=1.0,
        iv_entry=0.40,
        vix_entry=20.0,
    )
    assert (status, out) == ("vix_missing", None)


def test_contracts_override_to_one_does_not_mutate_cfg():
    cfg = income_config.load_income_rules()
    cfg["put_selection"]["contracts"] = 5
    dates = _trading_days(dt.date(2024, 1, 2), 90)
    bars_map, vix = _base_market_bars(dates, stock_symbol="TSLA", stock_start=100.0, stock_step_log=0.055, vix_level=28.0)
    fc = _make_fill_candidate(dates[24], dates[25], "TSLA", rsi_tier="atm_put")
    rep = _make_replay({"full": [fc]}, start=dates[24].isoformat(), end=dates[-1].isoformat())
    res = iv.simulate_trades(cfg, rep, bars_map, vix, variants=("monthly_churn",))
    trade = res.trades["full"]["monthly_churn"][0]
    assert trade["collateral"] == trade["strike"] * 100.0
    assert cfg["put_selection"]["contracts"] == 5


def test_missing_expiry_day_bar_settles_on_prior_bar_without_double_count():
    # Expiry is Friday 2024-01-05 (a trading day), omitted from bars while 2024-01-08 exists.
    # Settlement must use 2024-01-04 at intrinsic value, NOT invoke mid_fn on 2024-01-04!
    dates = [
        dt.date(2024, 1, 2),  # fill
        dt.date(2024, 1, 3),  # intermediate
        dt.date(2024, 1, 4),  # last bar <= 2024-01-05 -> settlement bar
        dt.date(2024, 1, 8),  # post-expiry bar so data reaches past settlement date
    ]
    bars = _make_bars("XYZ", dates, [90.0, 91.0, 82.0, 100.0])
    seen_mid_dates: list[str] = []

    def _mid_fn(d_iso: str, _spot: float, _t: float) -> float:
        seen_mid_dates.append(d_iso)
        return 0.05 if d_iso == "2024-01-04" else 4.00

    status, out = iv.simulate_single_put_lifecycle(
        symbol="XYZ",
        bars=bars,
        vix=None,
        fill_date="2024-01-02",
        expiry="2024-01-05",
        strike=90.0,
        credit=4.80,
        sell_ask_fill=5.20,
        buy_back_price=2.40,
        scale=1.0,
        spread_pct=8.0,
        mid_fn=_mid_fn,
    )
    assert status == "completed" and out is not None
    assert seen_mid_dates == ["2024-01-03"]
    assert out["exit_date"] == "2024-01-04"
    assert out["exit_reason"] == "assigned_at_expiry"
    assert out["net_pnl"] == -320.65


# ---------------------------------------------------------------------------
# CLI report integration
# ---------------------------------------------------------------------------

def test_cli_report_includes_trades_summary_and_markdown_table(tmp_path, monkeypatch):
    dates = _trading_days(dt.date(2024, 1, 2), 90)
    bars = {
        "SPY": [_bar(d, c) for d, c in zip(dates, _alternating_closes(400.0, 0.01, len(dates)))],
        "QQQ": [_bar(d, c) for d, c in zip(dates, _alternating_closes(350.0, 0.01, len(dates)))],
        "TSLA": [_bar(d, c) for d, c in zip(dates, _alternating_closes(100.0, 0.055, len(dates)))],
    }
    bars_path = tmp_path / "bars.json"
    bars_path.write_text(json.dumps(bars), encoding="utf-8")
    vix_dir = _write_vix_dir(tmp_path / "vix", dates, [28.0] * len(dates))
    macro_csv = tmp_path / "macro.csv"
    macro_csv.write_text("name,date\nFOMC,2026-12-16\n", encoding="utf-8")
    out_dir = tmp_path / "out"
    monkeypatch.delenv("DATABASE_URL", raising=False)

    rc = study.main([
        "--bars-json", str(bars_path),
        "--vix-dir", str(vix_dir),
        "--macro-csv", str(macro_csv),
        "--symbols", "TSLA",
        "--start", dates[25].isoformat(),
        "--end", dates[-1].isoformat(),
        "--skip-sensitivity",
        "--out", str(out_dir),
    ])
    assert rc == 0

    rj = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
    rm = (out_dir / "report.md").read_text(encoding="utf-8")

    trades_rep = rj["trades"]
    assert set(trades_rep) == set(iv.RUN_NAMES)
    expected_count_keys = {
        "candidates", "no_fill", "no_put", "skipped_overlap",
        "incomplete", "vix_missing", "completed",
    }
    for run in iv.RUN_NAMES:
        assert set(trades_rep[run]) == set(iv.VARIANTS)
        for variant in iv.VARIANTS:
            bucket = trades_rep[run][variant]
            assert set(bucket) == {"counts", "trades_summary"}
            assert set(bucket["counts"]) == expected_count_keys
            c = bucket["counts"]
            assert c["candidates"] == (
                c["no_fill"] + c["no_put"] + c["skipped_overlap"]
                + c["incomplete"] + c["vix_missing"] + c["completed"]
            )
            assert len(bucket["trades_summary"]) == c["completed"]

    mech_mc = trades_rep["mechanical"]["monthly_churn"]
    assert mech_mc["counts"]["completed"] >= 1
    assert mech_mc["counts"]["skipped_overlap"] >= 1
    first = mech_mc["trades_summary"][0]
    assert "marks" not in first
    assert first["marks_count"] >= 2
    assert first["final_mark"] == pytest.approx(first["net_pnl"], abs=1e-6)
    assert first["min_mark"] is not None

    assert "## Trades" in rm
    assert "contracts_per_trade" in rm
    assert "monthly_churn" in rm
