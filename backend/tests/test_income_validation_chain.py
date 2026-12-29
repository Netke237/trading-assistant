"""Tests for INCOME-STAGE2-STUDY T2a (#1147): synthetic put chain and IV model.

Synthetic fixtures only: no database, no network.
"""
from __future__ import annotations

import ast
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

from app.models import black_scholes as ref_bs  # noqa: E402
from app.schemas.income import IncomeCandidate  # noqa: E402
from app.scoring import stop_cost  # noqa: E402
from app.scoring.contract_validator import hard_reject_liquidity_limits  # noqa: E402
from app.services import income_chain  # noqa: E402
from app.services import income_config  # noqa: E402
from app.services import income_put_selection  # noqa: E402
from app.services import income_validation as iv  # noqa: E402
from app.services import income_validation_data as ivd  # noqa: E402
from app.services.history_gap_detector import get_nyse_trading_days, is_nyse_trading_day  # noqa: E402
import income_validation_study as study  # noqa: E402


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _trading_days(start: dt.date, count: int) -> list[dt.date]:
    days: list[dt.date] = []
    cur = start
    while len(days) < count:
        if is_nyse_trading_day(cur):
            days.append(cur)
        cur += dt.timedelta(days=1)
    return days


def _make_bars_from_closes(
    symbol: str,
    dates: list[dt.date],
    closes: list[float],
    *,
    adj_factors: list[float] | None = None,
) -> ivd.SymbolBars:
    assert len(dates) == len(closes)
    rows = []
    for idx, (d, c) in enumerate(zip(dates, closes)):
        af = 1.0 if adj_factors is None else adj_factors[idx]
        rows.append({
            "date": d.isoformat(),
            "open": c,
            "high": c * 1.01,
            "low": c * 0.99,
            "close": c,
            "volume": 1_000_000.0,
            "adj_factor": af,
        })
    return ivd.make_symbol_bars(symbol, rows)


def _alternating_closes(start_price: float, step_log: float, count: int) -> list[float]:
    closes = [start_price]
    for i in range(1, count):
        mult = math.exp(step_log if i % 2 == 1 else -step_log)
        closes.append(closes[-1] * mult)
    return closes


def _make_vix_series(dates: list[dt.date], values: list[float]) -> ivd.VixSeries:
    iso = [d.isoformat() for d in dates]
    return ivd.VixSeries(
        dates=iso,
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


def _bar_dict(d: dt.date, close: float, adj_factor: float = 1.0) -> dict:
    return {
        "date": d.isoformat(),
        "open": close,
        "high": close * 1.01,
        "low": close * 0.99,
        "close": close,
        "volume": 1_000_000.0,
        "adj_factor": adj_factor,
    }


# ---------------------------------------------------------------------------
# Import safety, RISK_FREE_RATE pin, and Black-Scholes parity
# ---------------------------------------------------------------------------

def test_income_validation_is_in_income_files():
    from tests.test_income_never_reaches_orders import income_files

    names = {p.name for p in income_files()}
    assert "income_validation.py" in names


def test_risk_free_rate_pin_and_isolated_imports():
    assert iv.RISK_FREE_RATE == stop_cost.RISK_FREE_RATE
    assert iv.RISK_FREE_RATE == 0.05

    src_path = _BACKEND / "app" / "services" / "income_validation.py"
    tree = ast.parse(src_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            mods = [node.module or ""]
        else:
            continue
        for m in mods:
            assert not m.startswith("app.database"), f"forbidden import {m}"
            assert not m.startswith("app.models"), f"forbidden import {m}"
            assert not m.startswith("app.scoring.stop_cost"), f"forbidden import {m}"


@pytest.mark.parametrize(
    "spot,strike,t,sigma,is_call",
    [
        (100.0, 95.0, 30 / 365.0, 0.25, False),
        (100.0, 100.0, 60 / 365.0, 0.55, False),
        (24.5, 20.0, 14 / 365.0, 0.80, False),
        (150.0, 160.0, 90 / 365.0, 0.35, True),
    ],
)
def test_bs_price_and_delta_parity(spot, strike, t, sigma, is_call):
    assert iv.bs_price(spot, strike, t, iv.RISK_FREE_RATE, sigma, is_call=is_call) == pytest.approx(
        ref_bs.bs_price(spot, strike, t, iv.RISK_FREE_RATE, sigma, is_call=is_call),
        rel=0.0,
        abs=1e-12,
    )
    assert iv.bs_delta(spot, strike, t, iv.RISK_FREE_RATE, sigma, is_call=is_call) == pytest.approx(
        ref_bs.bs_delta(spot, strike, t, iv.RISK_FREE_RATE, sigma, is_call=is_call),
        rel=0.0,
        abs=1e-12,
    )


# ---------------------------------------------------------------------------
# §3.1 Synthetic expiries
# ---------------------------------------------------------------------------

def test_synthetic_expiries_weeklies_monthlies_and_holiday_adjustment():
    # Good Friday 2025-04-18 is the 3rd Friday of April 2025 -> Thursday 2025-04-17
    as_of = dt.date(2025, 4, 1)
    exps = iv.synthetic_expiries(as_of)
    assert exps == sorted(set(exps))
    assert "2025-04-17" in exps
    assert "2025-04-18" not in exps
    for iso in exps:
        d = dt.date.fromisoformat(iso)
        assert d > as_of
        assert is_nyse_trading_day(d)

    # Every Friday within 60d (adjusted if closed) is present
    expected_weeklies = []
    for k in range(1, 61):
        cand = as_of + dt.timedelta(days=k)
        if cand.weekday() == 4:
            adj = cand
            while not is_nyse_trading_day(adj):
                adj -= dt.timedelta(days=1)
            expected_weeklies.append(adj.isoformat())
    for w in expected_weeklies:
        assert w in exps

    # Beyond 60d up to 130d: only 3rd Fridays (15 <= day <= 21)
    far = [dt.date.fromisoformat(x) for x in exps if (dt.date.fromisoformat(x) - as_of).days > 60]
    assert far == [
        dt.date(2025, 6, 20),  # 80d (3rd Fri)
        dt.date(2025, 7, 18),  # 108d (3rd Fri)
    ]
    assert "2025-06-13" not in exps  # 2nd Friday, 73d out
    assert "2025-08-15" not in exps  # 136d out (> 130d)

    # Juneteenth 2026-06-19 is a 3rd Friday -> Thursday 2026-06-18
    exps_2026 = iv.synthetic_expiries(dt.date(2026, 3, 1))
    assert "2026-06-18" in exps_2026
    assert "2026-06-19" not in exps_2026

    # Day before Good Friday: adjusted Thursday equals as_of (0 DTE) -> excluded
    exps_gf_eve = iv.synthetic_expiries(dt.date(2024, 3, 28))
    assert "2024-03-28" not in exps_gf_eve
    assert "2024-03-29" not in exps_gf_eve


# ---------------------------------------------------------------------------
# §3.2 IV model (no look-ahead) and skew
# ---------------------------------------------------------------------------

def test_iv_model_rv_k_clips_and_no_lookahead():
    dates = _trading_days(dt.date(2024, 1, 2), 25)
    closes = _alternating_closes(100.0, 0.01, 25)
    bars = _make_bars_from_closes("SPY", dates, closes)

    expected_rv = math.sqrt(20.0 / 19.0) * 0.01 * math.sqrt(252.0)
    as_of_iso = dates[20].isoformat()  # exactly 21 closes ending at index 20
    assert iv.realized_vol_20(bars, as_of_iso) == pytest.approx(expected_rv, rel=1e-12)
    assert iv.realized_vol_20(bars, dates[19].isoformat()) is None  # only 20 closes
    assert iv.realized_vol_20(bars, "2099-01-01") is None  # no bar on date

    # No look-ahead: extreme bar on t+1 does not change rv on t
    extreme_closes = closes[:21] + [1000.0]
    bars_ext = _make_bars_from_closes("SPY", dates[:22], extreme_closes)
    assert iv.realized_vol_20(bars_ext, as_of_iso) == pytest.approx(expected_rv, rel=1e-12)

    # Flat SPY -> rv_spy == 0 -> k_t is None
    assert iv.vol_risk_premium_ratio(20.0, 0.0) is None
    assert iv.vol_risk_premium_ratio(None, 0.16) is None
    assert iv.vol_risk_premium_ratio(20.0, 0.16) == pytest.approx(1.25)
    assert iv.vol_risk_premium_ratio(5.0, 0.50) == pytest.approx(0.80)
    assert iv.vol_risk_premium_ratio(80.0, 0.10) == pytest.approx(2.00)

    # entry_iv clips [0.10, 2.50]
    assert iv.entry_iv(0.0, 1.25) == pytest.approx(0.10)
    assert iv.entry_iv(0.30, 1.50) == pytest.approx(0.45)
    assert iv.entry_iv(2.00, 1.80) == pytest.approx(2.50)

    # iv_on_day scales by VIX_u / VIX_entry and clips [0.10, 2.50]
    assert iv.iv_on_day(0.40, 30.0, 20.0) == pytest.approx(0.60)
    assert iv.iv_on_day(0.20, 5.0, 20.0) == pytest.approx(0.10)
    assert iv.iv_on_day(1.50, 40.0, 20.0) == pytest.approx(2.50)
    assert iv.iv_on_day(0.40, 20.0, 0.0) is None
    assert iv.iv_on_day(0.40, 0.0, 20.0) is None


def test_skew_leaves_atm_unchanged_and_caps_otm_bump():
    assert iv.skewed_iv(0.30, 100.0, 90.0, skew_enabled=False) == pytest.approx(0.30)
    assert iv.skewed_iv(0.30, 100.0, 100.0, skew_enabled=True) == pytest.approx(0.30)
    assert iv.skewed_iv(0.30, 100.0, 105.0, skew_enabled=True) == pytest.approx(0.30)
    # 10% OTM -> +0.05
    assert iv.skewed_iv(0.30, 100.0, 90.0, skew_enabled=True) == pytest.approx(0.35)
    # 50% OTM -> raw +0.25 capped at +0.20
    assert iv.skewed_iv(0.30, 100.0, 50.0, skew_enabled=True) == pytest.approx(0.50)
    # Still clipped to [0.10, 2.50]
    assert iv.skewed_iv(2.40, 100.0, 50.0, skew_enabled=True) == pytest.approx(2.50)

    # Row-level check: OTM bid increases with skew, ATM row unchanged, sellIvPct stays ATM IV
    flat_rows = iv.build_synthetic_put_chain(
        "AAPL", 100.0, "2025-05-16", 30, 0.30, skew_enabled=False
    )
    skew_rows = iv.build_synthetic_put_chain(
        "AAPL", 100.0, "2025-05-16", 30, 0.30, skew_enabled=True
    )
    flat_by_k = {r["strike"]: r for r in flat_rows}
    skew_by_k = {r["strike"]: r for r in skew_rows}
    assert skew_by_k[100]["sellBid"] == flat_by_k[100]["sellBid"]
    assert skew_by_k[85]["sellBid"] > flat_by_k[85]["sellBid"]
    assert skew_by_k[85]["sellIvPct"] == pytest.approx(30.0)


# ---------------------------------------------------------------------------
# §3.3 Strike grid, Decimal haircut rounding, no_bid / no_iv
# ---------------------------------------------------------------------------

def test_strike_grid_boundaries_and_step_sizes():
    g100 = iv.build_strike_grid(100.0)
    assert g100 == list(range(50, 111))
    assert all(type(k) is int for k in g100)

    g20 = iv.build_strike_grid(20.0)
    assert g20[0] == 10 and type(g20[0]) is int
    assert g20[1] == 10.5 and type(g20[1]) is float
    assert g20[-1] == 22 and type(g20[-1]) is int
    assert len(g20) == 25

    g25 = iv.build_strike_grid(25.0)
    assert g25[0] == 13 and g25[-1] == 27
    g2499 = iv.build_strike_grid(24.99)
    assert g2499[0] == 12.5 and g2499[-1] == 27

    # Exact endpoints immune to binary float noise (e.g. 1.10 * 30.0)
    g30 = iv.build_strike_grid(30.0)
    assert g30[0] == 15 and g30[-1] == 33
    g70 = iv.build_strike_grid(70.0)
    assert g70[0] == 35 and g70[-1] == 77


def test_haircut_rounding_known_answers():
    # #1140 Known-Answer row 2: 16% spread around mid 5.00 -> bid 4.60, ask 5.40
    bid16, ask16 = iv.haircut_bid_ask(5.00, spread_pct=16.0)
    assert (bid16, ask16) == (Decimal("4.60"), Decimal("5.40"))

    cfg = income_config.load_income_rules()
    min_oi, _ = hard_reject_liquidity_limits()
    row2 = {
        "optionSymbol": "TEST270122P00100000",
        "symbol": "TEST",
        "strike": 100,
        "expiry": "2027-01-22",
        "dte": 32,
        "sellBid": float(bid16),
        "sellAsk": float(ask16),
        "hasBid": True,
        "crossed": False,
        "sellIvPct": 40.0,
        "sellIvPctDecimal": Decimal("40.0"),
        "delta": -0.20,
        "openInterest": min_oi,
        "volume": 0,
        "bidDateMs": None,
        "askDateMs": None,
        "greeksUpdatedAt": None,
        "quoteState": "live",
        "quoteLive": True,
        "bidAgeS": 0.0,
    }
    ev = income_put_selection.evaluate_put_row(cfg, row2, spot=100.0, mode="monthly_churn")
    assert ev["credit"] == 4.60
    assert ev["yield_pct"] == 4.6
    assert ev["assigned_price"] == 95.40
    assert ev["breakeven_distance_pct"] == 4.6
    assert ev["buy_back_price"] == 2.30
    assert ev["collateral"] == 10000.0
    assert ev["spread_pct"] == 16.0
    assert ev["fail"] == "yield"

    # #1140 Known-Answer row 3: 8% spread around mid 5.00, 2.35 -> 2.45, 2.30 -> 2.40
    assert iv.haircut_bid_ask(5.00, spread_pct=8.0) == (Decimal("4.80"), Decimal("5.20"))
    _, ask_day_a = iv.haircut_bid_ask(2.35, spread_pct=8.0)
    _, ask_day_b = iv.haircut_bid_ask(2.30, spread_pct=8.0)
    assert ask_day_a == Decimal("2.45")
    assert ask_day_b == Decimal("2.40")


def test_low_bid_below_five_cents_is_no_bid_and_atm_no_iv():
    cfg = income_config.load_income_rules()
    rows = iv.build_synthetic_put_chain(
        "TINY", spot_p=100.0, expiry="2025-05-02", dte=7, iv_atm=0.10
    )
    deep_otm = rows[0]  # strike 50, 7 DTE, 10% IV -> bid << $0.05
    assert deep_otm["sellBid"] == 0.0
    assert deep_otm["hasBid"] is False
    assert deep_otm["sellIvPct"] is None
    assert deep_otm["sellIvPctDecimal"] is None
    ev = income_put_selection.evaluate_put_row(cfg, deep_otm, spot=100.0, mode="low_risk_weekly")
    assert ev["fail"] == "no_bid"

    # Tiny spot/IV/DTE where even ATM put bid < $0.05 -> evaluate_iv_gate returns no_iv
    atm_tiny = iv.build_synthetic_put_chain(
        "MICRO", spot_p=1.0, expiry="2025-04-02", dte=1, iv_atm=0.10
    )
    assert atm_tiny
    assert all(not r["hasBid"] and r["sellBid"] == 0.0 for r in atm_tiny)
    gate = income_chain.evaluate_iv_gate(
        cfg,
        chain_result={"status": "ok", "expiry": "2025-04-02", "dte": 1, "rows": atm_tiny, "reason": None},
        spot_price=1.0,
    )
    assert gate["iv_status"] == "no_iv"
    assert gate["atm_iv_pct"] is None


# ---------------------------------------------------------------------------
# Adapters, exact row keys, same-IV-across-bands, scale/spot overrides
# ---------------------------------------------------------------------------

def test_chain_fn_row_keys_and_no_chain_paths():
    dates = _trading_days(dt.date(2024, 1, 2), 25)
    as_of = dates[-1]
    spy = _make_bars_from_closes("SPY", dates, _alternating_closes(500.0, 0.008, 25))
    aapl = _make_bars_from_closes("AAPL", dates, _alternating_closes(180.0, 0.02, 25))
    short = _make_bars_from_closes("SHORT", dates[-10:], _alternating_closes(50.0, 0.02, 10))
    vix = _make_vix_series(dates, [18.0] * 25)
    bars_map = {"SPY": spy, "AAPL": aapl, "SHORT": short}

    chain_fn, spot_fn = iv.make_chain_and_spot_fns(bars_map, vix, as_of=as_of)

    # Missing symbol, missing bar on date, < 21 closes, missing VIX
    assert chain_fn("NOPE", 25, 35, today_et=as_of) == {
        "status": "no_chain", "expiry": None, "dte": None, "rows": [], "reason": f"no bars on {as_of.isoformat()}"
    }
    assert chain_fn("AAPL", 25, 35, today_et=dt.date(2024, 1, 1))["status"] == "no_chain"
    assert chain_fn("SHORT", 25, 35, today_et=as_of)["status"] == "no_chain"

    vix_gap = _make_vix_series(dates[:-1], [18.0] * 24)
    chain_no_vix, _ = iv.make_chain_and_spot_fns(bars_map, vix_gap, as_of=as_of)
    assert chain_no_vix("AAPL", 25, 35, today_et=as_of) == {
        "status": "no_chain", "expiry": None, "dte": None, "rows": [], "reason": f"no bars on {as_of.isoformat()}"
    }

    # No expiry in impossible [1, 1] window
    assert chain_fn("AAPL", 1, 1, today_et=as_of) == {
        "status": "no_expiry_in_window", "expiry": None, "dte": None, "rows": [], "reason": "no expiry in window"
    }

    # Exact row keys match income_chain.build_income_put_row
    res = chain_fn("AAPL", 25, 35, today_et=as_of)
    assert res["status"] == "ok" and res["reason"] is None and res["rows"]
    ref_row = income_chain.build_income_put_row(
        {
            "option_type": "put",
            "expiration_date": res["expiry"],
            "root_symbol": "AAPL",
            "contract_size": 100,
            "strike": 180,
            "bid": 5.0,
            "ask": 5.4,
            "greeks": {"mid_iv": 0.35, "delta": -0.45, "updated_at": None},
            "open_interest": 100,
            "volume": 0,
            "bid_date": None,
            "ask_date": None,
            "symbol": "AAPLX",
        },
        symbol="AAPL",
        expiry=res["expiry"],
        dte=res["dte"],
        quote_inputs=(1000.0, True, 0.0, 1800.0),
    )
    assert ref_row is not None
    expected_keys = set(ref_row.keys())
    min_oi, _ = hard_reject_liquidity_limits()
    for row in res["rows"]:
        assert set(row.keys()) == expected_keys
        assert row["openInterest"] == min_oi
        assert row["quoteState"] == "live"
        assert row["quoteLive"] is True
        assert row["crossed"] is False
        if row["hasBid"]:
            assert isinstance(row["sellIvPctDecimal"], Decimal)
    assert spot_fn("AAPL") == pytest.approx(aapl.raw_close[-1])


@pytest.mark.parametrize("skew_enabled", [False, True])
def test_same_iv_across_all_four_variant_bands(skew_enabled):
    cfg = income_config.load_income_rules()
    dates = _trading_days(dt.date(2024, 1, 2), 25)
    as_of = dates[-1]
    spy = _make_bars_from_closes("SPY", dates, _alternating_closes(500.0, 0.01, 25))
    low_iv = _make_bars_from_closes("LOW", dates, _alternating_closes(100.0, 0.012, 25))   # ~19% rv
    high_iv = _make_bars_from_closes("HIGH", dates, _alternating_closes(100.0, 0.04, 25))  # ~65% rv
    vix = _make_vix_series(dates, [18.0] * 25)
    chain_fn, spot_fn = iv.make_chain_and_spot_fns(
        {"SPY": spy, "LOW": low_iv, "HIGH": high_iv}, vix, as_of=as_of, skew_enabled=skew_enabled
    )

    modes = list(cfg["put_selection"]["modes"].keys())
    assert set(modes) == {"monthly_churn", "low_risk_weekly", "set_and_forget", "aggressive_assignment"}
    cands = [IncomeCandidate(symbol="LOW"), IncomeCandidate(symbol="HIGH")]

    by_mode = {
        mode: {
            c.symbol: c
            for c in income_chain.enrich_candidates_with_iv(
                cfg, cands, mode=mode, chain_fn=chain_fn, spot_fn=spot_fn, today_et=as_of
            )
        }
        for mode in modes
    }
    assert {by_mode[m]["LOW"].iv_status for m in modes} == {"below_min"}
    assert {by_mode[m]["HIGH"].iv_status for m in modes} == {"pass"}
    assert len({by_mode[m]["LOW"].atm_iv_pct for m in modes}) == 1
    assert len({by_mode[m]["HIGH"].atm_iv_pct for m in modes}) == 1


def test_spot_override_and_scale_override():
    dates = _trading_days(dt.date(2024, 1, 2), 25)
    as_of = dates[-1]
    spy = _make_bars_from_closes("SPY", dates, _alternating_closes(500.0, 0.01, 25))
    # adj_factor=0.5 makes adj_close == 0.5 * raw_close
    nvda = _make_bars_from_closes(
        "NVDA", dates, _alternating_closes(200.0, 0.025, 25), adj_factors=[0.5] * 25
    )
    vix = _make_vix_series(dates, [20.0] * 25)
    bars_map = {"SPY": spy, "NVDA": nvda}

    chain_scaled, spot_scaled = iv.make_chain_and_spot_fns(bars_map, vix, as_of=as_of, scale_override=3.0)
    res_s = chain_scaled("NVDA", 25, 35, today_et=as_of)
    assert spot_scaled("NVDA") == pytest.approx(nvda.close[-1] * 3.0)
    assert res_s["status"] == "ok"

    chain_ovr, spot_ovr = iv.make_chain_and_spot_fns(bars_map, vix, as_of=as_of, spot_override=123.0)
    res_o = chain_ovr("NVDA", 25, 35, today_et=as_of)
    assert spot_ovr("NVDA") == 123.0
    assert res_o["rows"][0]["strike"] == 62  # ceil(0.5 * 123.0)
    assert res_o["rows"][-1]["strike"] == 135  # floor(1.1 * 123.0)

    # Default scale equals raw_close / adj_close on as_of -> spot_p == raw_close
    chain_def, spot_def = iv.make_chain_and_spot_fns(bars_map, vix, as_of=as_of)
    assert spot_def("NVDA") == pytest.approx(nvda.raw_close[-1])
    res_d = chain_def("NVDA", 25, 35, today_et=as_of)
    # IV unchanged across pricing scales because IV uses adjusted closes
    iv_s = next(r["sellIvPct"] for r in res_s["rows"] if r["hasBid"])
    iv_d = next(r["sellIvPct"] for r in res_d["rows"] if r["hasBid"])
    assert iv_s == pytest.approx(iv_d)


# ---------------------------------------------------------------------------
# CLI report extension: no_iv_inputs and sample_chains
# ---------------------------------------------------------------------------

def test_cli_reports_no_iv_inputs_and_sample_chains(tmp_path, monkeypatch):
    dates = _trading_days(dt.date(2024, 1, 2), 30)
    start_iso = dates[0].isoformat()
    end_iso = dates[-1].isoformat()
    assert len(get_nyse_trading_days(dates[0], dates[-1])) == 30

    spy_closes = _alternating_closes(480.0, 0.01, 30)
    qqq_closes = _alternating_closes(410.0, 0.015, 30)
    aapl_closes = _alternating_closes(185.0, 0.02, 28)  # ends 2 sessions early

    bars = {
        "SPY": [_bar_dict(d, c) for d, c in zip(dates, spy_closes)],
        "QQQ": [_bar_dict(d, c) for d, c in zip(dates, qqq_closes)],
        "AAPL": [_bar_dict(d, c) for d, c in zip(dates[:28], aapl_closes)],
    }
    bars_path = tmp_path / "bars.json"
    bars_path.write_text(json.dumps(bars), encoding="utf-8")

    # Omit VIX on session index 25 -> 20 warm-up sessions + 1 missing VIX = 21 no_iv_inputs
    vix_dates = [d for idx, d in enumerate(dates) if idx != 25]
    vix_dir = _write_vix_dir(tmp_path / "vix", vix_dates, [18.0] * len(vix_dates))
    macro_csv = tmp_path / "macro.csv"
    macro_csv.write_text("name,date\nFOMC,2024-01-31\n", encoding="utf-8")
    out_dir = tmp_path / "out"
    monkeypatch.delenv("DATABASE_URL", raising=False)

    rc = study.main([
        "--bars-json", str(bars_path),
        "--vix-dir", str(vix_dir),
        "--macro-csv", str(macro_csv),
        "--symbols", "AAPL",
        "--start", start_iso,
        "--end", end_iso,
        "--skip-sensitivity",
        "--out", str(out_dir),
    ])
    assert rc == 0

    rj = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
    rm = (out_dir / "report.md").read_text(encoding="utf-8")

    assert rj["no_iv_inputs"] == 21
    samples = rj["sample_chains"]
    assert set(samples) == {"AAPL", "QQQ", "SPY"}
    assert samples["SPY"]["as_of"] == end_iso
    assert samples["QQQ"]["as_of"] == end_iso
    assert samples["AAPL"]["as_of"] == dates[27].isoformat()
    for sym, entry in samples.items():
        assert entry["status"] == "ok"
        assert 25 <= entry["dte"] <= 35
        assert entry["row_count"] == len(entry["rows"])
        assert entry["row_count"] > 0
    assert "## Synthetic Chains" in rm
    assert "no_iv_inputs" in rm
    assert "AAPL" in rm and "SPY" in rm
