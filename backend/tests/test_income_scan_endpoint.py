"""INCOME-SCANNER-T1 (#919): the empty Income scan endpoint and its result schema."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import create_app
from app.schemas.income import DroppedStock, IncomeScanResult


def _daily_closes(closes: list[float]) -> list[dict]:
    """Daily bars on NYSE trading days ending 2026-12-18 (the stubbed scan clock's last session)."""
    from datetime import date, timedelta
    from app.services.history_gap_detector import is_nyse_trading_day
    days = []
    cur = date(2026, 12, 18)
    while len(days) < len(closes):
        if is_nyse_trading_day(cur):
            days.append(cur)
        cur -= timedelta(days=1)
    days.reverse()
    return [{"time": d.isoformat(), "open": c, "high": c, "low": c, "close": c, "volume": 100}
            for d, c in zip(days, closes)]


RISING = _daily_closes([100 + i * 0.3 for i in range(650)])
FALLING = _daily_closes([400 - i * 0.3 for i in range(650)])
_top = 100 + (630 - 1) * 0.3
RISE_THEN_DROP = _daily_closes([100 + i * 0.3 for i in range(630)]
                               + [_top - (j + 1) * _top * 0.006 for j in range(20)])
# Gates 4-5 (T8): last session -6% on a steady climb -> trend passes (weekly 3, daily 2 green),
# day-drop entry, weekly RSI in the ATM-put tier. The default series, so scans keep candidates.
_lin = [100 + i * 0.3 for i in range(649)]
ENTRY_ATM = _daily_closes(_lin + [_lin[-1] * 0.94])
_g2 = [100 * 1.002 ** i for i in range(649)]
ENTRY_OTM = _daily_closes(_g2 + [_g2[-1] * 0.93])      # -7%, weekly RSI in the OTM-put tier
_g3 = [100 * 1.003 ** i for i in range(649)]
RSI_WAIT = _daily_closes(_g3 + [_g3[-1] * 0.94])       # -6%, weekly RSI 70 or above
import math as _math
_w60 = [100 + 0.3 * i + 5 * _math.sin(2 * _math.pi * i / 60) for i in range(649)]
BUY_SHARES = _daily_closes(_w60 + [_w60[-1] * 0.94])   # -6%, weekly RSI in the 40 tier


def _put(sym, strike, bid, ask, *, delta, oi=500, mid_iv=0.62, bid_age_s=20.0):
    """One live Income put row (T9): the scan clock's quote inputs, fresh bid and ask."""
    from app.services import income_chain
    now_s = 1_797_871_920.0
    raw = {
        "symbol": f"{sym}270122P{int(round(strike * 1000)):08d}", "root_symbol": sym, "contract_size": 100,
        "expiration_date": "2027-01-22", "option_type": "put", "strike": strike, "bid": bid, "ask": ask,
        "bid_date": int((now_s - bid_age_s) * 1000), "ask_date": int((now_s - 10) * 1000),
        "open_interest": oi, "greeks": {"mid_iv": mid_iv, "delta": delta},
    }
    return income_chain.build_income_put_row(raw, symbol=sym, expiry="2027-01-22", dte=32,
                                            quote_inputs=(now_s, True, 0.0, 1800.0))


def _qualifying_put(sym, spot=100.0):
    """T9: a put that meets every Monthly churn rule at `spot` (strike 85% of it, yield 5.29%,
    chance of profit 75%, breakeven 19.5% below), so a stock that passed Gates 1-5 stays a candidate.
    Far from the money, so it never becomes the ATM row that supplies the IV."""
    return _put(sym, round(spot * 0.85, 2), round(spot * 0.045, 2), round(spot * 0.048, 2), delta=-0.25)


@pytest.fixture(autouse=True)
def _no_earnings_network(monkeypatch):
    """Gate 7 (T11): every company's next report is far away, offline."""
    from datetime import date
    from app.services import income_earnings
    monkeypatch.setattr(income_earnings, "lookup_next_earnings", lambda _sym: (date(2099, 1, 1), False))


@pytest.fixture()
def client(monkeypatch):
    from app.services import income_market_safety, income_trend
    monkeypatch.setattr(income_market_safety, "fetch_market_safety_inputs", lambda _cfg: ([], [], None))
    # Gates 3-5 (T7/T8) fetch each candidate's daily candles; default every symbol to a series
    # that passes trend, entry timing and the RSI tier, offline.
    monkeypatch.setattr(income_trend, "fetch_daily_candles", lambda _cfg, _sym, **_kw: ENTRY_ATM)
    return TestClient(create_app())


def _stub_safe_market(monkeypatch) -> None:
    from datetime import date, datetime, timedelta
    from zoneinfo import ZoneInfo
    from app.services import income_market_safety
    et = ZoneInfo("America/New_York")
    days = []
    cur = date(2026, 12, 18)
    while len(days) < 520:
        if cur.weekday() < 5:
            days.append(cur)
        cur -= timedelta(days=1)
    days.reverse()
    qqq = [{"time": d.isoformat(), "open": 300 + i * 0.4, "high": 301 + i * 0.4,
            "low": 299 + i * 0.4, "close": 300 + i * 0.4, "volume": 100} for i, d in enumerate(days)]
    vix = [{"time": "2026-12-17", "open": 15, "high": 15, "low": 15, "close": 15, "volume": 0},
           {"time": "2026-12-18", "open": 15.5, "high": 15.5, "low": 15.5, "close": 15.5, "volume": 0}]
    monkeypatch.setattr(income_market_safety, "fetch_market_safety_inputs", lambda _cfg: (qqq, vix, None))
    monkeypatch.setattr(income_market_safety, "_now_et", lambda: datetime(2026, 12, 20, 15, 0, tzinfo=et))


def test_empty_scan_returns_the_full_shape(client, monkeypatch):
    from app.services import income_universe
    _stub_safe_market(monkeypatch)
    monkeypatch.setattr(income_universe, "qualify_universe", lambda _cfg, **_kw: ([], []))
    r = client.post("/api/income/scan", json={"mode": "monthly_churn"})
    assert r.status_code == 200
    body = r.json()
    assert body["candidates"] == []
    assert body["paused"] == []
    assert body["waiting"] == []
    assert body["dropped"] == []
    assert body["mode"] == "monthly_churn"
    assert body["beginner_only"] is False
    assert body["label"] == "Unvalidated"
    assert "nothing is sent anywhere" in body["nothing_sent_text"].lower()
    assert body["market_safety"]["verdict"] == "safe"
    assert body["market_safety"]["qqq_weekly_green_clouds"] == 3
    assert body["market_safety"]["cash_reserve_text"]


def test_unsafe_scan_stops_and_reports_reason(client, monkeypatch):
    from app.services import income_market_safety, income_universe
    monkeypatch.setattr(income_market_safety, "fetch_market_safety_inputs", lambda _cfg: ([], [], None))
    def _must_not_run(*_a, **_kw):
        raise AssertionError("qualify_universe must not run when market safety is unsafe")
    monkeypatch.setattr(income_universe, "qualify_universe", _must_not_run)
    r = client.post("/api/income/scan", json={"mode": "monthly_churn"})
    assert r.status_code == 200
    body = r.json()
    assert body["market_safety"]["verdict"] == "unsafe"
    assert body["market_safety"]["reasons"]
    assert body["candidates"] == []
    assert body["dropped"] == []
    assert body["market_safety"]["cash_reserve_text"]


def test_scan_qualifies_universe_and_respects_beginner_only(client, monkeypatch):
    from app.services import income_chain, income_universe
    _stub_safe_market(monkeypatch)
    caps = {"NVDA": 3_000_000_000_000, "AAPL": 190_000_000_000}
    monkeypatch.setattr(income_universe, "fetch_market_cap", lambda sym: caps.get(sym))
    monkeypatch.setattr(income_chain, "fetch_income_put_chain", lambda *_a, **_kw: {"status": "no_chain", "expiry": None, "dte": None, "rows": [], "reason": "no option chain"})
    monkeypatch.setattr(income_chain, "fetch_spot_price", lambda _sym: None)
    monkeypatch.setattr(income_universe, "fetch_fundamentals_snapshot", lambda _sym: None, raising=False)
    r = client.post("/api/income/scan", json={"mode": "monthly_churn"})
    assert r.status_code == 200
    body = r.json()
    assert body["beginner_only"] is False
    by_sym = {c["symbol"]: c for c in body["candidates"]}
    assert by_sym["NVDA"]["qualification"] == "market_cap"
    assert by_sym["NVDA"]["market_cap_billion"] == 3000.0
    assert by_sym["NVDA"]["fundamentals_score"] is None
    assert by_sym["QQQ"]["qualification"] == "beginner_etf"
    assert by_sym["TQQQ"]["qualification"] == "leveraged_etf"
    dropped_syms = {d["symbol"]: d for d in body["dropped"]}
    assert dropped_syms["AAPL"]["gate"] == "universe"
    assert "$190.00B" in dropped_syms["AAPL"]["reason"]

    r_beg = client.post("/api/income/scan", json={"mode": "monthly_churn", "beginner_only": True})
    assert r_beg.status_code == 200
    beg = r_beg.json()
    assert beg["beginner_only"] is True
    assert beg["dropped"] == []
    assert {c["symbol"] for c in beg["candidates"]} == {"QQQ", "IWM", "SMH", "TQQQ", "TNA", "SOXL"}


def test_scan_enriches_monthly_churn_with_iv(client, monkeypatch):
    from app.services import income_chain, income_universe
    _stub_safe_market(monkeypatch)
    monkeypatch.setattr(income_universe, "fetch_market_cap", lambda sym: 3_000_000_000_000 if sym == "NVDA" else None)
    monkeypatch.setattr(income_universe, "fetch_fundamentals_snapshot", lambda _sym: None, raising=False)

    def _chain(sym, dte_min, dte_max, **_kw):
        assert (dte_min, dte_max) == (25, 35)
        if sym == "QQQ":
            return {"status": "no_chain", "expiry": None, "dte": None, "rows": [], "reason": "no option chain"}
        if sym == "IWM":
            return {"status": "no_expiry_in_window", "expiry": None, "dte": None, "rows": [], "reason": "no expiry in window"}
        if sym == "TQQQ":
            return {
                "status": "ok", "expiry": "2027-01-22", "dte": 32, "reason": None,
                "rows": [income_chain.build_income_put_row(
                    {
                        "symbol": "TQQQ270122P00080000", "root_symbol": "TQQQ", "contract_size": 100,
                        "expiration_date": "2027-01-22", "option_type": "put", "strike": 80.0,
                        "bid": 4.60, "ask": 5.41, "bid_date": 1_797_871_900_000, "ask_date": 1_797_871_910_000,
                        "greeks": {"mid_iv": 0.62, "delta": -0.35},
                    },
                    symbol="TQQQ", expiry="2027-01-22", dte=32,
                    quote_inputs=(1_797_871_920.0, True, 0.0, 1800.0),
                ), _qualifying_put("TQQQ", spot=80.0)],
            }
        raise RuntimeError("transient Tradier failure")

    monkeypatch.setattr(income_chain, "fetch_income_put_chain", _chain)
    monkeypatch.setattr(income_chain, "fetch_spot_price", lambda sym: 80.0 if sym == "TQQQ" else 100.0)

    r = client.post("/api/income/scan", json={"mode": "monthly_churn", "beginner_only": True})
    assert r.status_code == 200
    body = r.json()
    assert body["iv_thresholds"] == {
        "min_iv_pct": 50.0,
        "iv_sweet_spot_low_pct": 40.0,
        "iv_sweet_spot_high_pct": 70.0,
        "iv_flag_above_pct": 70.0,
    }
    by_sym = {c["symbol"]: c for c in body["candidates"]}
    assert by_sym["TQQQ"]["iv_status"] == "pass"
    assert by_sym["TQQQ"]["atm_iv_display"] == "62.00%"
    assert by_sym["TQQQ"]["iv_in_sweet_spot"] is True
    assert by_sym["QQQ"]["iv_status"] == "no_chain"
    assert by_sym["IWM"]["iv_status"] == "no_expiry_in_window"
    assert by_sym["SMH"]["iv_status"] == "no_chain"  # per-symbol error never crashes scan


def test_scan_trend_gate_uses_the_partner_candles_and_fills_paused_and_waiting(client, monkeypatch):
    from app.services import income_chain, income_trend, income_universe
    _stub_safe_market(monkeypatch)
    caps = {"NVDA": 3_000_000_000_000, "TSLA": 900_000_000_000}
    monkeypatch.setattr(income_universe, "fetch_market_cap", lambda sym: caps.get(sym))
    monkeypatch.setattr(income_universe, "fetch_fundamentals_snapshot", lambda _sym: None, raising=False)
    mids = {"NVDA": 0.45, "NVDL": 0.62, "TSLA": 0.60}

    def _chain(sym, dte_min, dte_max, **_kw):
        if sym not in mids:
            return {"status": "no_chain", "expiry": None, "dte": None, "rows": [], "reason": "no option chain"}
        raw = {
            "symbol": f"{sym}270122P00100000", "root_symbol": sym, "contract_size": 100,
            "expiration_date": "2027-01-22", "option_type": "put", "strike": 100.0,
            "bid": 4.60, "ask": 5.40, "bid_date": 1_797_871_900_000, "ask_date": 1_797_871_910_000,
            "greeks": {"mid_iv": mids[sym], "delta": -0.35},
        }
        row = income_chain.build_income_put_row(raw, symbol=sym, expiry="2027-01-22", dte=32,
                                                quote_inputs=(1_797_871_920.0, True, 0.0, 1800.0))
        return {"status": "ok", "expiry": "2027-01-22", "dte": 32, "reason": None, "rows": [row, _qualifying_put(sym)]}

    monkeypatch.setattr(income_chain, "fetch_income_put_chain", _chain)
    monkeypatch.setattr(income_chain, "fetch_spot_price", lambda _sym: 100.0)

    series = {"NVDA": ENTRY_ATM, "NVDL": FALLING, "TSLA": ENTRY_ATM, "QQQ": RISE_THEN_DROP}
    fetched: list[str] = []

    def _candles(_cfg, sym, **_kw):
        fetched.append(sym)
        if sym == "IWM":
            raise RuntimeError("Tradier history down")
        return series.get(sym, ENTRY_ATM)

    monkeypatch.setattr(income_trend, "fetch_daily_candles", _candles)
    body = client.post("/api/income/scan", json={"mode": "monthly_churn"}).json()

    by_sym = {c["symbol"]: c for c in body["candidates"]}
    assert "NVDA" not in fetched  # the swapped-away original's candles are never read
    assert "NVDL" not in by_sym and "NVDA" not in by_sym
    paused = {p["symbol"]: p["reason"] for p in body["paused"]}
    assert paused["NVDL"] == ("Weekly trend red: 0 of 3 Ripster clouds green (need at least 2)"
                              "; mapped from NVDA")
    assert by_sym["TSLA"]["weekly_green_clouds"] == 3
    assert by_sym["TSLA"]["daily_green_clouds"] == 2  # the last session's -6% turns cloud 2 red
    waiting = {w["symbol"]: w["reason"] for w in body["waiting"]}
    assert waiting["QQQ"].endswith("hold off today")
    trend_drops = {d["symbol"]: d for d in body["dropped"] if d["gate"] == "trend"}
    assert trend_drops["IWM"]["reason"] == "daily candles unavailable"
    listed = ([c["symbol"] for c in body["candidates"]] + list(paused) + list(waiting)
              + [d["symbol"] for d in body["dropped"]])
    assert len(listed) == len(set(listed))


def test_scan_swaps_a_below_min_stock_for_its_leveraged_partner(client, monkeypatch):
    from app.services import income_chain, income_universe
    _stub_safe_market(monkeypatch)
    caps = {"NVDA": 3_000_000_000_000, "TSLA": 900_000_000_000, "MSFT": 3_100_000_000_000}
    monkeypatch.setattr(income_universe, "fetch_market_cap", lambda sym: caps.get(sym))
    monkeypatch.setattr(income_universe, "fetch_fundamentals_snapshot", lambda _sym: None, raising=False)
    mids = {"NVDA": 0.45, "NVDL": 0.62, "TSLA": 0.60, "MSFT": 0.30, "TQQQ": 0.62, "TNA": 0.62, "SOXL": 0.62}
    ranks = {"NVDA": 80, "TSLA": 20}

    def _chain(sym, dte_min, dte_max, **_kw):
        if sym not in mids:
            return {"status": "no_chain", "expiry": None, "dte": None, "rows": [], "reason": "no option chain"}
        raw = {
            "symbol": f"{sym}270122P00100000", "root_symbol": sym, "contract_size": 100,
            "expiration_date": "2027-01-22", "option_type": "put", "strike": 100.0,
            "bid": 4.60, "ask": 5.40, "bid_date": 1_797_871_900_000, "ask_date": 1_797_871_910_000,
            "greeks": {"mid_iv": mids[sym], "delta": -0.35}, "iv_rank": ranks.get(sym, 50),
        }
        row = income_chain.build_income_put_row(raw, symbol=sym, expiry="2027-01-22", dte=32,
                                                quote_inputs=(1_797_871_920.0, True, 0.0, 1800.0))
        return {"status": "ok", "expiry": "2027-01-22", "dte": 32, "reason": None, "rows": [row, _qualifying_put(sym)]}

    monkeypatch.setattr(income_chain, "fetch_income_put_chain", _chain)
    monkeypatch.setattr(income_chain, "fetch_spot_price", lambda _sym: 100.0)
    # MSFT 30% maps to MSFU, which has no chain here: it is listed as "no chain", mapped from MSFT.

    r = client.post("/api/income/scan", json={"mode": "monthly_churn"})
    assert r.status_code == 200
    body = r.json()
    by_sym = {c["symbol"]: c for c in body["candidates"]}
    assert "NVDA" not in by_sym
    assert by_sym["NVDL"]["mapped_from"] == "NVDA"
    assert by_sym["NVDL"]["iv_status"] == "pass"
    assert by_sym["NVDL"]["atm_iv_display"] == "62.00%"
    assert by_sym["NVDL"]["market_cap_billion"] is None
    assert by_sym["TSLA"]["mapped_from"] is None
    assert by_sym["TSLA"]["iv_status"] == "pass"
    assert "TSLL" not in by_sym
    assert by_sym["MSFU"]["mapped_from"] == "MSFT"
    assert by_sym["MSFU"]["iv_status"] == "no_chain"
    symbols = [c["symbol"] for c in body["candidates"]]
    assert len(symbols) == len(set(symbols))
    assert all(c["iv_status"] != "below_min" for c in body["candidates"])
    assert not any(d["symbol"] == "NVDA" for d in body["dropped"])


def test_scan_drops_a_below_min_stock_with_no_partner_at_the_universe_gate(client, monkeypatch):
    from app.services import income_chain, income_config, income_universe
    _stub_safe_market(monkeypatch)
    import copy
    real = copy.deepcopy(income_config.load_income_rules())
    real["leveraged_mapping"].pop("NVDA")
    monkeypatch.setattr(income_config, "load_income_rules", lambda: real)
    monkeypatch.setattr(income_universe, "fetch_market_cap", lambda sym: 3_000_000_000_000 if sym == "NVDA" else None)
    monkeypatch.setattr(income_universe, "fetch_fundamentals_snapshot", lambda _sym: None, raising=False)

    def _chain(sym, *_a, **_kw):
        if sym != "NVDA":
            return {"status": "no_chain", "expiry": None, "dte": None, "rows": [], "reason": "no option chain"}
        raw = {
            "symbol": "NVDA270122P00100000", "root_symbol": "NVDA", "contract_size": 100,
            "expiration_date": "2027-01-22", "option_type": "put", "strike": 100.0,
            "bid": 4.60, "ask": 5.40, "bid_date": 1_797_871_900_000, "ask_date": 1_797_871_910_000,
            "greeks": {"mid_iv": 0.45, "delta": -0.35},
        }
        row = income_chain.build_income_put_row(raw, symbol="NVDA", expiry="2027-01-22", dte=32,
                                                quote_inputs=(1_797_871_920.0, True, 0.0, 1800.0))
        return {"status": "ok", "expiry": "2027-01-22", "dte": 32, "reason": None, "rows": [row, _qualifying_put(sym)]}

    monkeypatch.setattr(income_chain, "fetch_income_put_chain", _chain)
    monkeypatch.setattr(income_chain, "fetch_spot_price", lambda _sym: 100.0)
    body = client.post("/api/income/scan", json={"mode": "monthly_churn"}).json()
    assert "NVDA" not in {c["symbol"] for c in body["candidates"]}
    drop = next(d for d in body["dropped"] if d["symbol"] == "NVDA")
    assert drop["gate"] == "universe"
    assert drop["reason"] == "IV 45.00% below 50% minimum; no leveraged partner"


def test_scan_returns_fundamentals_on_passing_stocks_and_empty_on_etfs(client, monkeypatch):
    from datetime import date
    from decimal import Decimal
    from app.data.edgar import FundamentalsSnapshot
    from app.services import income_chain, income_universe

    _stub_safe_market(monkeypatch)
    caps = {"NVDA": 3_000_000_000_000}
    monkeypatch.setattr(income_universe, "fetch_market_cap", lambda sym: caps.get(sym))
    snap = FundamentalsSnapshot(
        symbol="NVDA",
        fiscal_period_end=date(2023, 12, 31),
        filed_date=date(2024, 2, 15),
        cik="0001045810",
        stockholders_eq=Decimal("100"),
        revenue_growth_yoy=0.075,
        eps_growth_yoy=0.15,
        gross_margin=0.40,
        operating_margin=0.15,
        debt_to_equity=0.5,
        current_ratio=1.5,
        share_growth_yoy=0.015,
    )
    called: list[str] = []

    def _stub_fund(sym: str):
        called.append(sym)
        return snap if sym == "NVDA" else None

    monkeypatch.setattr(income_universe, "fetch_fundamentals_snapshot", _stub_fund)
    monkeypatch.setattr(income_chain, "fetch_income_put_chain", lambda *_a, **_kw: {"status": "no_chain", "expiry": None, "dte": None, "rows": [], "reason": "no option chain"})
    monkeypatch.setattr(income_chain, "fetch_spot_price", lambda _sym: None)

    r = client.post("/api/income/scan", json={"mode": "monthly_churn"})
    assert r.status_code == 200
    by_sym = {c["symbol"]: c for c in r.json()["candidates"]}
    assert by_sym["NVDA"]["fundamentals_score"] == 81
    assert by_sym["NVDA"]["fundamentals_quality"] == "Strong"
    assert by_sym["NVDA"]["fundamentals_risk"] == "Low"
    assert by_sym["NVDA"]["fundamentals_flags"] == []
    assert by_sym["QQQ"]["fundamentals_score"] is None
    assert by_sym["QQQ"]["fundamentals_quality"] is None
    assert by_sym["QQQ"]["fundamentals_risk"] is None
    assert by_sym["QQQ"]["fundamentals_flags"] == []
    assert by_sym["TQQQ"]["fundamentals_score"] is None
    assert by_sym["TQQQ"]["fundamentals_flags"] == []
    assert "QQQ" not in called
    assert "TQQQ" not in called


def test_scan_default_mode_is_monthly_churn(client):
    assert client.post("/api/income/scan", json={}).json()["mode"] == "monthly_churn"


def test_shipped_ripster_periods_raise_no_warning_on_the_result(client):
    body = client.post("/api/income/scan", json={}).json()
    assert body["unverified_ripster_clouds"] == []
    assert not any("ripster" in w for w in body["config_warnings"])


def test_unverified_ripster_periods_are_flagged_on_the_result(client, monkeypatch):
    import copy
    from app.services import income_config
    cfg = copy.deepcopy(income_config.load_income_rules())
    cfg["ripster"]["cloud3"]["verified"] = False
    monkeypatch.setattr(income_config, "load_income_rules", lambda: cfg)
    body = client.post("/api/income/scan", json={}).json()
    assert body["unverified_ripster_clouds"] == ["cloud3"]


def test_unknown_mode_is_refused(client):
    assert client.post("/api/income/scan", json={"mode": "yolo"}).status_code == 422


def test_config_health_endpoint(client):
    r = client.get("/api/income/config-health")
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_scan_refuses_when_the_rules_file_is_unusable(client, monkeypatch):
    from app.services import income_config
    monkeypatch.setattr(income_config, "load_income_rules",
                        lambda: (_ for _ in ()).throw(income_config.IncomeConfigError("broken")))
    r = client.post("/api/income/scan", json={})
    assert r.status_code == 503


def test_dropped_entry_carries_the_gate_that_dropped_it():
    d = DroppedStock(symbol="XYZ", gate="universe", reason="market cap under 200B")
    assert d.gate == "universe"
    with pytest.raises(ValidationError):
        DroppedStock(symbol="XYZ", gate="made_up_gate", reason="x")
    res = IncomeScanResult.model_validate({
        "mode": "monthly_churn", "label": "Unvalidated", "nothing_sent_text": "x",
        "market_safety": {"verdict": "unsafe", "reasons": ["QQQ weekly red"]},
        "candidates": [], "paused": [], "waiting": [],
        "dropped": [{"symbol": "XYZ", "gate": "trend", "reason": "weekly red"}],
        "unverified_ripster_clouds": [],
    })
    assert res.dropped[0].gate == "trend"


def test_existing_scan_routes_are_still_registered(client):
    paths = {getattr(r, "path", None) for r in _walk(client.app.routes)}
    for p in ("/api/stock-scan/scan/prebreakout",):
        assert p in paths or any(x and x.endswith("/scan/prebreakout") for x in paths)
    assert any(x == "/api/scan" or (x and x.startswith("/api/scan")) for x in paths)


def _walk(routes):
    for r in routes:
        orig = getattr(r, "original_router", None)
        if orig is not None:
            yield from _walk(orig.routes)
        else:
            yield r


def test_scan_entry_and_rsi_gates_use_the_partner_candles_once_per_symbol(client, monkeypatch):
    """T8 (#926): NVDA 45% swaps to NVDL; NVDL's own candles (day drop, OTM tier) decide while
    NVDA's (RSI 70+) are never read; no red day waits; the 40 tier is dropped at rsi_tier."""
    from app.services import income_chain, income_trend, income_universe
    _stub_safe_market(monkeypatch)
    caps = {"NVDA": 3_000_000_000_000, "TSLA": 900_000_000_000}
    monkeypatch.setattr(income_universe, "fetch_market_cap", lambda sym: caps.get(sym))
    monkeypatch.setattr(income_universe, "fetch_fundamentals_snapshot", lambda _sym: None, raising=False)
    mids = {"NVDA": 0.45, "NVDL": 0.62, "TSLA": 0.60}

    def _chain(sym, dte_min, dte_max, **_kw):
        if sym not in mids:
            return {"status": "no_chain", "expiry": None, "dte": None, "rows": [], "reason": "no option chain"}
        raw = {
            "symbol": f"{sym}270122P00100000", "root_symbol": sym, "contract_size": 100,
            "expiration_date": "2027-01-22", "option_type": "put", "strike": 100.0,
            "bid": 4.60, "ask": 5.40, "bid_date": 1_797_871_900_000, "ask_date": 1_797_871_910_000,
            "greeks": {"mid_iv": mids[sym], "delta": -0.35},
        }
        row = income_chain.build_income_put_row(raw, symbol=sym, expiry="2027-01-22", dte=32,
                                                quote_inputs=(1_797_871_920.0, True, 0.0, 1800.0))
        return {"status": "ok", "expiry": "2027-01-22", "dte": 32, "reason": None, "rows": [row, _qualifying_put(sym)]}

    monkeypatch.setattr(income_chain, "fetch_income_put_chain", _chain)
    monkeypatch.setattr(income_chain, "fetch_spot_price", lambda _sym: 100.0)

    series = {"NVDA": RSI_WAIT, "NVDL": ENTRY_OTM, "TSLA": RISING, "QQQ": BUY_SHARES}
    fetched: list[str] = []

    def _candles(_cfg, sym, **_kw):
        fetched.append(sym)
        return series.get(sym, ENTRY_ATM)

    monkeypatch.setattr(income_trend, "fetch_daily_candles", _candles)
    body = client.post("/api/income/scan", json={"mode": "monthly_churn"}).json()

    assert "NVDA" not in fetched
    assert len(fetched) == len(set(fetched))  # one fetch per symbol for Gates 3-5
    by_sym = {c["symbol"]: c for c in body["candidates"]}
    nvdl = by_sym["NVDL"]
    assert nvdl["mapped_from"] == "NVDA"
    assert nvdl["rsi_tier"] == "otm_put" and 60 <= nvdl["weekly_rsi"] < 70
    assert nvdl["day_change_pct"] == -7.0 and nvdl["entry_triggers"] == ["day_drop"]
    waiting = {w["symbol"]: w["reason"] for w in body["waiting"]}
    assert waiting["TSLA"].startswith("Wait for a red day: last session +0.10%")
    rsi_drops = {d["symbol"]: d["reason"] for d in body["dropped"] if d["gate"] == "rsi_tier"}
    assert rsi_drops["QQQ"].endswith("buy the shares; different instrument, not an income setup")
    # T9 (#927): stocks with a ranked put come first (here all at the same yield), then the
    # unranked ones; inside each group the lowest weekly RSI still comes first.
    ranked = [c["weekly_rsi"] for c in body["candidates"] if c["put_rank"] is not None]
    unranked = [c["weekly_rsi"] for c in body["candidates"] if c["put_rank"] is None]
    assert ranked and ranked == sorted(ranked) and unranked == sorted(unranked)
    assert [c["put_rank"] is None for c in body["candidates"]] == [False] * len(ranked) + [True] * len(unranked)
    listed = ([c["symbol"] for c in body["candidates"]] + list(waiting)
              + [p["symbol"] for p in body["paused"]] + [d["symbol"] for d in body["dropped"]])
    assert len(listed) == len(set(listed))


def test_scan_picks_and_ranks_the_put_to_sell_with_one_chain_fetch_per_symbol(client, monkeypatch):
    """T9 (#927): TSLA (ATM tier) gets its highest qualifying strike, NVDL (swapped from NVDA,
    OTM tier) its lowest; ranked by yield; QQQ, whose only put fails the rules, drops at
    put_selection; a stock with no chain stays listed, not ranked; every chain is read once and
    the same rows give the IV and the put. Numbers only: no order field anywhere."""
    from app.services import income_chain, income_trend, income_universe
    _stub_safe_market(monkeypatch)
    caps = {"NVDA": 3_000_000_000_000, "TSLA": 900_000_000_000}
    monkeypatch.setattr(income_universe, "fetch_market_cap", lambda sym: caps.get(sym))
    monkeypatch.setattr(income_universe, "fetch_fundamentals_snapshot", lambda _sym: None, raising=False)
    good = lambda sym: [_put(sym, 85, 4.50, 4.80, delta=-0.25), _put(sym, 88, 4.60, 4.90, delta=-0.28),  # noqa: E731
                        _put(sym, 90, 4.80, 5.10, delta=-0.30), _put(sym, 80, 0, 0.30, delta=-0.15)]
    chains = {
        "NVDA": [_put("NVDA", 100, 4.60, 5.40, delta=-0.45, mid_iv=0.45)],
        "NVDL": [_put("NVDL", 100, 4.60, 5.40, delta=-0.45)] + good("NVDL"),
        "TSLA": [_put("TSLA", 100, 4.60, 5.40, delta=-0.45, mid_iv=0.60)] + good("TSLA"),
        "QQQ": [_put("QQQ", 100, 4.60, 5.40, delta=-0.45, mid_iv=0.55)],
    }
    chain_calls: list[str] = []
    spot_calls: list[str] = []

    def _chain(sym, dte_min, dte_max, **_kw):
        chain_calls.append(sym)
        if sym not in chains:
            return {"status": "no_chain", "expiry": None, "dte": None, "rows": [], "reason": "no option chain"}
        return {"status": "ok", "expiry": "2027-01-22", "dte": 32, "reason": None, "rows": chains[sym]}

    def _spot(sym):
        spot_calls.append(sym)
        return 100.0

    monkeypatch.setattr(income_chain, "fetch_income_put_chain", _chain)
    monkeypatch.setattr(income_chain, "fetch_spot_price", _spot)
    series = {"NVDL": ENTRY_OTM, "NVDA": RSI_WAIT}
    monkeypatch.setattr(income_trend, "fetch_daily_candles", lambda _cfg, sym, **_kw: series.get(sym, ENTRY_ATM))

    body = client.post("/api/income/scan", json={"mode": "monthly_churn"}).json()

    assert len(chain_calls) == len(set(chain_calls))  # one chain fetch per symbol per scan
    assert len(spot_calls) == len(set(spot_calls))
    cands = body["candidates"]
    by_sym = {c["symbol"]: c for c in cands}
    tsla, nvdl = by_sym["TSLA"], by_sym["NVDL"]
    assert tsla["rsi_tier"] == "atm_put" and nvdl["rsi_tier"] == "otm_put"
    assert tsla["put"]["strike"] == 90 and nvdl["put"]["strike"] == 85
    p = tsla["put"]
    assert (p["credit"], p["yield_pct"], p["chance_of_profit_pct"]) == (4.80, 5.33, 70.0)
    assert (p["assigned_price"], p["breakeven_distance_pct"], p["collateral"], p["buy_back_price"]) \
        == (85.20, 14.80, 9000.0, 2.40)
    assert (p["open_interest"], p["spread_pct"], p["quote_live"], p["labels"]) == (500, 6.06, True, [])
    assert tsla["atm_iv_display"] == "60.00%"  # the IV still comes from the strike-100 row
    assert nvdl["mapped_from"] == "NVDA"
    assert [c["symbol"] for c in cands[:2]] == ["TSLA", "NVDL"]
    assert (tsla["put_rank"], nvdl["put_rank"]) == (1, 2)
    unranked = cands[2:]
    assert unranked and all(c["put"] is None and c["put_rank"] is None for c in unranked)
    assert by_sym["IWM"]["put_note"] == "not ranked: no chain"
    assert (tsla["earnings_status"], nvdl["earnings_status"]) == ("clear", "clear")
    assert nvdl["earnings_symbol"] == "NVDA"
    assert all(c["earnings_status"] == "not_checked" for c in unranked)
    put_drops = {d["symbol"]: d["reason"] for d in body["dropped"] if d["gate"] == "put_selection"}
    assert put_drops["QQQ"].startswith("No put meets Monthly churn (2027-01-22, 32 days): 1 checked; ")
    assert "QQQ" not in by_sym
    assert not any("order" in key for c in cands for key in list(c) + list(c["put"] or {}))
    listed = ([c["symbol"] for c in cands] + [w["symbol"] for w in body["waiting"]]
              + [p_["symbol"] for p_ in body["paused"]] + [d["symbol"] for d in body["dropped"]])
    assert len(listed) == len(set(listed))


# -- T10 (#928): the other three modes ----------------------------------------------

MODE_WINDOWS = {"monthly_churn": (25, 35), "low_risk_weekly": (7, 15),
                "set_and_forget": (60, 90), "aggressive_assignment": (7, 14)}
# Per window: (dte, ATM mid IV, a put that meets that mode's rules at spot 100).
_BY_WINDOW = {
    (25, 35): (32, 0.60, dict(strike=85, bid=4.50, ask=4.80, delta=-0.25)),
    (7, 15): (11, 0.55, dict(strike=84, bid=1.40, ask=1.46, delta=-0.10)),
    (60, 90): (75, 0.65, dict(strike=90, bid=20.00, ask=21.00, delta=-0.40)),
    (7, 14): (10, 0.75, dict(strike=105, bid=9.00, ask=9.40, delta=-0.45)),
}


def _mode_chain(windows):
    """A chain stub for every mode: the ATM row supplies the IV, the second row qualifies."""
    from app.services import income_chain

    def chain(sym, dte_min, dte_max, **_kw):
        windows.append((dte_min, dte_max))
        dte, mid_iv, good = _BY_WINDOW[(dte_min, dte_max)]
        rows = []
        for spec, iv in ((dict(strike=100, bid=4.60, ask=5.40, delta=-0.45), mid_iv), (good, 0.62)):
            raw = {
                "symbol": f"{sym}270122P{spec['strike'] * 1000:08d}", "root_symbol": sym, "contract_size": 100,
                "expiration_date": "2027-01-22", "option_type": "put", "strike": spec["strike"],
                "bid": spec["bid"], "ask": spec["ask"], "bid_date": 1_797_871_900_000,
                "ask_date": 1_797_871_910_000, "open_interest": 500,
                "greeks": {"mid_iv": iv, "delta": spec["delta"]},
            }
            rows.append(income_chain.build_income_put_row(
                raw, symbol=sym, expiry="2027-01-22", dte=dte, quote_inputs=(1_797_871_920.0, True, 0.0, 1800.0)))
        return {"status": "ok", "expiry": "2027-01-22", "dte": dte, "reason": None, "rows": rows}
    return chain


def _beginner_setup(monkeypatch):
    from app.services import income_universe
    _stub_safe_market(monkeypatch)
    monkeypatch.setattr(income_universe, "fetch_market_cap", lambda _sym: None)
    monkeypatch.setattr(income_universe, "fetch_fundamentals_snapshot", lambda _sym: None, raising=False)


def _scan(client, mode):
    return client.post("/api/income/scan", json={"mode": mode, "beginner_only": True}).json()


@pytest.mark.parametrize("mode", ["low_risk_weekly", "set_and_forget", "aggressive_assignment"])
def test_every_mode_runs_the_chain_trend_and_entry_gates(client, monkeypatch, mode):
    from app.services import income_chain, income_trend
    _beginner_setup(monkeypatch)
    windows: list[tuple] = []
    fetched: list[str] = []
    monkeypatch.setattr(income_chain, "fetch_income_put_chain", _mode_chain(windows))
    monkeypatch.setattr(income_chain, "fetch_spot_price", lambda _sym: 100.0)

    def _candles(_cfg, sym, **_kw):
        fetched.append(sym)
        return ENTRY_ATM

    monkeypatch.setattr(income_trend, "fetch_daily_candles", _candles)
    body = _scan(client, mode)

    assert set(windows) == {MODE_WINDOWS[mode]}
    assert fetched
    cands = body["candidates"]
    assert cands and all(c["iv_status"] == "pass" and c["put"] and c["rsi_tier"] for c in cands)
    assert all(c["weekly_green_clouds"] is not None and c["entry_triggers"] for c in cands)
    assert not any("T10" in w for w in body["config_warnings"])


def test_the_iv_gate_reads_each_modes_own_band(client, monkeypatch):
    from app.services import income_chain
    _beginner_setup(monkeypatch)
    monkeypatch.setattr(income_chain, "fetch_income_put_chain", _mode_chain([]))
    monkeypatch.setattr(income_chain, "fetch_spot_price", lambda _sym: 100.0)
    expected = {"monthly_churn": ("60.00%", 32), "low_risk_weekly": ("55.00%", 11),
                "set_and_forget": ("65.00%", 75), "aggressive_assignment": ("75.00%", 10)}
    for mode, (iv, dte) in expected.items():
        qqq = {c["symbol"]: c for c in _scan(client, mode)["candidates"]}["QQQ"]
        assert qqq["put"] is not None, mode
        assert (qqq["atm_iv_display"], qqq["chain_dte"], qqq["put"]["dte"]) == (iv, dte, dte), mode


def _stub_tradier(monkeypatch, expirations: list[str]):
    """Stub Tradier itself, so the real fetch_income_put_chain picks the expiry. Scan day 2026-12-21."""
    from app.data import market
    from app.services import income_chain
    calls: list[tuple[str, str]] = []

    class _Resp:
        def __init__(self, body):
            self.body = body

        def raise_for_status(self):
            pass

        def json(self):
            return self.body

    def _get(url, **kw):
        params = kw["params"]
        sym = params["symbol"]
        kind = url.rsplit("/", 1)[-1]
        calls.append((kind, sym))
        if kind == "expirations":
            return _Resp({"expirations": {"date": expirations}})
        assert kind == "chains"
        return _Resp({"options": {"option": [{
            "symbol": f"{sym}X", "root_symbol": sym, "contract_size": 100,
            "expiration_date": params["expiration"], "option_type": "put", "strike": 100.0,
            "bid": 28.0, "ask": 29.0, "bid_date": 1_797_871_900_000, "ask_date": 1_797_871_910_000,
            "open_interest": 500, "greeks": {"mid_iv": 0.62, "delta": -0.40},
        }]}})

    monkeypatch.setattr(market, "_now", lambda: 1_797_871_920.0)
    monkeypatch.setattr(market, "_headers", lambda: {})
    monkeypatch.setattr(market, "_tradier_get", _get)
    monkeypatch.setattr(income_chain, "fetch_spot_price", lambda _sym: 100.0)
    return calls


def test_low_risk_weekly_with_only_a_24_day_expiry_is_no_expiry_in_window(client, monkeypatch):
    _beginner_setup(monkeypatch)
    calls = _stub_tradier(monkeypatch, ["2027-01-14"])
    qqq = {c["symbol"]: c for c in _scan(client, "low_risk_weekly")["candidates"]}["QQQ"]
    assert qqq["iv_status"] == "no_expiry_in_window"
    assert qqq["put"] is None
    assert qqq["put_note"] == "not ranked: no expiry in window"
    assert not any(kind == "chains" for kind, _ in calls)


def test_set_and_forget_falls_back_to_the_first_expiry_beyond_the_band(client, monkeypatch):
    _beginner_setup(monkeypatch)
    calls = _stub_tradier(monkeypatch, ["2027-02-04", "2027-04-05"])  # 45 and 105 days
    qqq = {c["symbol"]: c for c in _scan(client, "set_and_forget")["candidates"]}["QQQ"]
    assert (qqq["iv_status"], qqq["atm_iv_display"]) == ("pass", "62.00%")
    assert (qqq["chain_expiry"], qqq["chain_dte"]) == ("2027-04-05", 105)
    assert (qqq["put"]["expiry"], qqq["put"]["dte"]) == ("2027-04-05", 105)
    assert qqq["put"]["labels"] == ["beyond the 90-day band (max 120)"]
    assert calls.count(("expirations", "QQQ")) == 2  # one per window
    assert calls.count(("chains", "QQQ")) == 1


# -- T11 (#929): Gate 7, earnings -----------------------------------------------------

def test_drop_action_lists_the_inside_put_under_dropped_and_renumbers(client, monkeypatch):
    import copy
    from datetime import date
    from app.services import income_chain, income_config, income_earnings, income_trend, income_universe
    _stub_safe_market(monkeypatch)
    cfg = copy.deepcopy(income_config.load_income_rules())
    cfg["earnings"]["action"] = "drop"
    monkeypatch.setattr(income_config, "load_income_rules", lambda: cfg)
    caps = {"NVDA": 3_000_000_000_000, "TSLA": 900_000_000_000}
    monkeypatch.setattr(income_universe, "fetch_market_cap", lambda sym: caps.get(sym))
    monkeypatch.setattr(income_universe, "fetch_fundamentals_snapshot", lambda _sym: None, raising=False)
    mids = {"NVDA": 0.45, "NVDL": 0.62, "TSLA": 0.60}

    def _chain(sym, *_a, **_kw):
        if sym not in mids:
            return {"status": "no_chain", "expiry": None, "dte": None, "rows": [], "reason": "no option chain"}
        rows = [_put(sym, 100, 4.60, 5.40, delta=-0.45, mid_iv=mids[sym]), _put(sym, 90, 4.80, 5.10, delta=-0.30)]
        return {"status": "ok", "expiry": "2027-01-22", "dte": 32, "reason": None, "rows": rows}

    monkeypatch.setattr(income_chain, "fetch_income_put_chain", _chain)
    monkeypatch.setattr(income_chain, "fetch_spot_price", lambda _sym: 100.0)
    monkeypatch.setattr(income_trend, "fetch_daily_candles",
                        lambda _cfg, sym, **_kw: ENTRY_OTM if sym == "NVDL" else ENTRY_ATM)
    monkeypatch.setattr(income_earnings, "lookup_next_earnings",
                        lambda sym: (date(2027, 1, 15) if sym == "TSLA" else date(2099, 1, 1), False))

    body = client.post("/api/income/scan", json={"mode": "monthly_churn"}).json()

    by_sym = {c["symbol"]: c for c in body["candidates"]}
    assert "TSLA" not in by_sym
    drop = next(d for d in body["dropped"] if d["symbol"] == "TSLA")
    assert drop["gate"] == "earnings"
    assert by_sym["NVDL"]["put_rank"] == 1


def test_an_unsafe_market_looks_up_no_earnings(client, monkeypatch):
    from app.services import income_earnings

    def _must_not_run(_sym):
        raise AssertionError("no earnings lookup when market safety is unsafe")

    monkeypatch.setattr(income_earnings, "lookup_next_earnings", _must_not_run)
    body = client.post("/api/income/scan", json={"mode": "monthly_churn"}).json()
    assert body["market_safety"]["verdict"] == "unsafe"
    assert body["candidates"] == []


@pytest.mark.parametrize("today,warned", [((2026, 12, 24), False), ((2028, 1, 1), True)])
def test_macro_list_warning_follows_the_calendar(client, monkeypatch, today, warned):
    import datetime as dt
    from types import SimpleNamespace
    from app.services import income_config, income_market_safety

    class _Clock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return dt.datetime(*today, 12, 0, tzinfo=tz)

    # The scan and the config health check each read their own clock.
    monkeypatch.setattr(income_config, "_dt", SimpleNamespace(date=dt.date, datetime=_Clock))
    monkeypatch.setattr(income_market_safety, "_now_et", lambda: _Clock.now(income_market_safety.MARKET_TZ))

    body = client.post("/api/income/scan", json={"mode": "monthly_churn"}).json()

    assert any("macro" in w.lower() for w in body["config_warnings"]) is warned
