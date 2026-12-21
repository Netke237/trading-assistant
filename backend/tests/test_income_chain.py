"""INCOME-SCANNER-T5 (#923): Income put-chain fetch, bid-only freshness, and Gate 2 IV tests."""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from app.services import income_chain, income_config

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "income" / "tradier_put_chain_in_session_2026-12-21.json"
ET = ZoneInfo("America/New_York")


@pytest.fixture()
def cfg():
    return income_config.load_income_rules()


def _raw_put(
    *,
    symbol: str = "NVDA",
    option_symbol: str = "NVDA270122P00140000",
    expiry: str = "2027-01-22",
    strike: float = 140.0,
    bid: float | None = 4.60,
    ask: float | None = 5.40,
    mid_iv: float | None = 0.60,
    delta: float | None = -0.45,
    bid_date: int | None = 1_797_871_900_000,
    ask_date: int | None = 1_797_871_910_000,
    include_greeks: bool = True,
    implied_volatility: float | None = None,
    iv_rank: float | None = None,
    root_symbol: str | None = None,
    contract_size: int | float | bool | None = 100,
    option_type: str = "put",
    open_interest: int = 500,
    volume: int = 120,
) -> dict:
    row: dict = {
        "symbol": option_symbol,
        "underlying": symbol,
        "root_symbol": symbol if root_symbol is None else root_symbol,
        "contract_size": contract_size,
        "expiration_date": expiry,
        "option_type": option_type,
        "strike": strike,
        "bid": bid,
        "ask": ask,
        "bid_date": bid_date,
        "ask_date": ask_date,
        "open_interest": open_interest,
        "volume": volume,
    }
    if implied_volatility is not None:
        row["implied_volatility"] = implied_volatility
    if iv_rank is not None:
        row["iv_rank"] = iv_rank
        row["ivRank"] = iv_rank
    if include_greeks:
        g: dict = {"updated_at": "2026-12-21 15:59:05"}
        if mid_iv is not None:
            g["mid_iv"] = mid_iv
        if delta is not None:
            g["delta"] = delta
        row["greeks"] = g
    return row


def _quote_inputs(now_s: float = 1_797_871_920.0, session_open: bool = True, feed_lag_s: float = 0.0, max_age_s: float = 1800.0):
    return (now_s, session_open, feed_lag_s, max_age_s)


# ── Exact DTE band (no 10-day tolerance) ───────────────────────────────────────

def test_pick_income_expiration_enforces_exact_band_no_tolerance():
    today = date(2026, 12, 21)
    # 24 days out (2027-01-14) is outside [25, 35] -> must NOT widen by 10 days.
    assert income_chain.pick_income_expiration(["2027-01-14"], 25, 35, today) is None
    # 36 days out (2027-01-26) is also outside [25, 35].
    assert income_chain.pick_income_expiration(["2027-01-26"], 25, 35, today) is None
    # Inclusive endpoints 25 (2027-01-15) and 35 (2027-01-25).
    assert income_chain.pick_income_expiration(["2027-01-15"], 25, 35, today) == "2027-01-15"
    assert income_chain.pick_income_expiration(["2027-01-25"], 25, 35, today) == "2027-01-25"
    # Midpoint of [25, 35] is 30 -> tie between 28 and 32 picks shorter (28 = 2027-01-18).
    assert income_chain.pick_income_expiration(["2027-01-22", "2027-01-18"], 25, 35, today) == "2027-01-18"
    # Closer to midpoint wins (30 = 2027-01-20 beats 25 = 2027-01-15).
    assert income_chain.pick_income_expiration(["2027-01-15", "2027-01-20"], 25, 35, today) == "2027-01-20"
    # Malformed date is skipped without breaking valid dates.
    assert income_chain.pick_income_expiration(["bad-date", "2027-01-22", ""], 25, 35, today) == "2027-01-22"
    # Low-risk weekly [7, 15] rejects a 24-day expiry.
    assert income_chain.pick_income_expiration(["2027-01-14"], 7, 15, today) is None


# ── Raw sellBid / sellAsk (never bid / ask, never rebuilt from mid/spread) ────

def test_put_row_preserves_raw_sell_bid_ask_and_excludes_bid_ask_keys():
    # Rounding fixture: bid 4.60 / ask 5.41 -> sellBid MUST be 4.60, NOT 4.59.
    row = income_chain.build_income_put_row(
        _raw_put(bid=4.60, ask=5.41, mid_iv=0.60, delta=-0.30),
        symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=_quote_inputs(),
    )
    assert row is not None
    assert "bid" not in row
    assert "ask" not in row
    assert row["sellBid"] == 4.60
    assert row["sellAsk"] == 5.41
    assert row["hasBid"] is True
    assert row["crossed"] is False
    assert row["sellIvPct"] == pytest.approx(60.0)
    assert row["delta"] == -0.30


def test_one_sided_and_crossed_and_missing_delta_rows():
    one_sided = income_chain.build_income_put_row(
        _raw_put(bid=0.0, ask=0.30, mid_iv=0.85, delta=-0.10),
        symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=_quote_inputs(),
    )
    assert one_sided is not None
    assert one_sided["sellBid"] == 0.0
    assert one_sided["sellAsk"] == 0.30
    assert one_sided["hasBid"] is False
    assert one_sided["sellIvPct"] is None
    assert one_sided["quoteState"] == "one_sided"
    assert one_sided["quoteLive"] is False

    crossed = income_chain.build_income_put_row(
        _raw_put(bid=5.00, ask=4.00, mid_iv=0.60),
        symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=_quote_inputs(),
    )
    assert crossed is not None
    assert crossed["crossed"] is True
    assert crossed["sellIvPct"] is None

    no_delta = income_chain.build_income_put_row(
        _raw_put(delta=None),
        symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=_quote_inputs(),
    )
    assert no_delta is not None
    assert no_delta["delta"] is None

    zero_delta = income_chain.build_income_put_row(
        _raw_put(delta=0.0),
        symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=_quote_inputs(),
    )
    assert zero_delta is not None
    assert zero_delta["delta"] == 0.0


# ── Contract identity guards (T5-PLAN-G3, T5-PLAN-G4) ─────────────────────────

def test_put_row_rejects_wrong_expiry_adjusted_root_and_non_standard_size():
    q = _quote_inputs()
    # Mismatched / missing / malformed expiration_date
    for bad_exp in ("2027-02-19", None, "", "2027-01-22T00:00:00Z"):
        assert income_chain.build_income_put_row(
            _raw_put(expiry=bad_exp),  # type: ignore[arg-type]
            symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=q,
        ) is None
    # Adjusted root_symbol (e.g. TQQQ1)
    assert income_chain.build_income_put_row(
        _raw_put(symbol="TQQQ", root_symbol="TQQQ1"),
        symbol="TQQQ", expiry="2027-01-22", dte=32, quote_inputs=q,
    ) is None
    assert income_chain.build_income_put_row(
        _raw_put(symbol="TQQQ", root_symbol=""),
        symbol="TQQQ", expiry="2027-01-22", dte=32, quote_inputs=q,
    ) is None
    # Non-standard contract_size
    for bad_size in (50, 10, 150, True, None, "100"):
        assert income_chain.build_income_put_row(
            _raw_put(contract_size=bad_size),
            symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=q,
        ) is None
    # Calls ignored
    assert income_chain.build_income_put_row(
        _raw_put(option_type="call"),
        symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=q,
    ) is None


# ── Bid-only freshness ────────────────────────────────────────────────────────

def test_bid_only_freshness_ignores_fresh_ask():
    now_s = 1_797_871_920.0
    ask_2s_ms = int((now_s - 2) * 1000)

    # 29-min-old bid + 2s ask -> live (limit 30 min = 1800s)
    bid_29m_ms = int((now_s - 29 * 60) * 1000)
    r_live = income_chain.build_income_put_row(
        _raw_put(bid=4.60, ask=4.80, bid_date=bid_29m_ms, ask_date=ask_2s_ms),
        symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=_quote_inputs(now_s=now_s),
    )
    assert r_live is not None
    assert r_live["quoteState"] == "live"
    assert r_live["quoteLive"] is True
    assert r_live["bidAgeS"] == 1740.0

    # 31-min-old bid + 2s ask -> stale (must NOT use fresher ask!)
    bid_31m_ms = int((now_s - 31 * 60) * 1000)
    r_stale = income_chain.build_income_put_row(
        _raw_put(bid=4.60, ask=4.80, bid_date=bid_31m_ms, ask_date=ask_2s_ms),
        symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=_quote_inputs(now_s=now_s),
    )
    assert r_stale is not None
    assert r_stale["quoteState"] == "stale"
    assert r_stale["quoteLive"] is False
    assert r_stale["bidAgeS"] == 1860.0

    # Session closed overrides young bid timestamp
    r_closed = income_chain.build_income_put_row(
        _raw_put(bid=4.60, ask=4.80, bid_date=ask_2s_ms, ask_date=ask_2s_ms),
        symbol="NVDA", expiry="2027-01-22", dte=32,
        quote_inputs=_quote_inputs(now_s=now_s, session_open=False),
    )
    assert r_closed is not None
    assert r_closed["quoteState"] == "session_closed"
    assert r_closed["quoteLive"] is False

    # Missing bid_date -> stale
    r_nostamp = income_chain.build_income_put_row(
        _raw_put(bid=4.60, ask=4.80, bid_date=None, ask_date=ask_2s_ms),
        symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=_quote_inputs(now_s=now_s),
    )
    assert r_nostamp is not None
    assert r_nostamp["quoteState"] == "stale"
    assert r_nostamp["bidAgeS"] is None


# ── Gate 2 IV evaluation & boundaries ─────────────────────────────────────────

def _chain_result(rows: list[dict], *, expiry: str = "2027-01-22", dte: int = 32) -> dict:
    return {"status": "ok", "expiry": expiry, "dte": dte, "rows": rows, "reason": None}


def test_iv_gate_reads_mid_iv_not_top_level_iv_or_rank(cfg):
    # Fixture: absolute mid_iv 0.45 (45%) with top-level implied_volatility=0.90 and iv_rank=80
    # MUST be treated as 45.00% (below_min), never 80% or 90%.
    row = income_chain.build_income_put_row(
        _raw_put(strike=140.0, mid_iv=0.45, implied_volatility=0.90, iv_rank=80),
        symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=_quote_inputs(),
    )
    assert row is not None
    out = income_chain.evaluate_iv_gate(cfg, chain_result=_chain_result([row]), spot_price=140.2)
    assert out["iv_status"] == "below_min"
    assert out["atm_iv_pct"] == 45.0
    assert out["atm_iv_display"] == "45.00%"
    assert out["iv_in_sweet_spot"] is True
    assert "45.00%" in out["iv_reason"]
    assert "below 50%" in out["iv_reason"]


def test_iv_gate_zero_iv_missing_iv_no_bid_and_missing_spot(cfg):
    q = _quote_inputs()
    # mid_iv == 0.0 with positive bid -> "no IV" (not a swap candidate)
    r_zero = income_chain.build_income_put_row(
        _raw_put(strike=140.0, bid=2.50, ask=2.70, mid_iv=0.0),
        symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=q,
    )
    assert r_zero is not None and r_zero["sellBid"] == 2.50 and r_zero["sellIvPct"] is None
    res_zero = income_chain.evaluate_iv_gate(cfg, chain_result=_chain_result([r_zero]), spot_price=140.0)
    assert res_zero["iv_status"] == "no_iv"
    assert res_zero["atm_iv_pct"] is None
    assert res_zero["atm_iv_display"] is None
    assert "no IV" in res_zero["iv_reason"]

    # Missing greeks -> "no IV"
    r_nog = income_chain.build_income_put_row(
        _raw_put(strike=140.0, include_greeks=False),
        symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=q,
    )
    res_nog = income_chain.evaluate_iv_gate(cfg, chain_result=_chain_result([r_nog]), spot_price=140.0)
    assert res_nog["iv_status"] == "no_iv"
    assert res_nog["atm_iv_pct"] is None

    # Present greeks dict with missing mid_iv -> "no IV"
    r_no_mid_iv = income_chain.build_income_put_row(
        _raw_put(strike=140.0, include_greeks=True, mid_iv=None),
        symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=q,
    )
    res_no_mid_iv = income_chain.evaluate_iv_gate(cfg, chain_result=_chain_result([r_no_mid_iv]), spot_price=140.0)
    assert res_no_mid_iv["iv_status"] == "no_iv"
    assert res_no_mid_iv["atm_iv_pct"] is None

    # bid == 0 with positive mid_iv -> "no IV" (ask-only IV never counts)
    r_nobid = income_chain.build_income_put_row(
        _raw_put(strike=140.0, bid=0.0, ask=0.50, mid_iv=0.80),
        symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=q,
    )
    res_nobid = income_chain.evaluate_iv_gate(cfg, chain_result=_chain_result([r_nobid]), spot_price=140.0)
    assert res_nobid["iv_status"] == "no_iv"
    assert res_nobid["atm_iv_pct"] is None

    # Missing spot price -> "no IV"
    r_ok = income_chain.build_income_put_row(
        _raw_put(strike=140.0, mid_iv=0.60),
        symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=q,
    )
    assert income_chain.evaluate_iv_gate(cfg, chain_result=_chain_result([r_ok]), spot_price=None)["iv_status"] == "no_iv"
    assert income_chain.evaluate_iv_gate(cfg, chain_result=_chain_result([r_ok]), spot_price=0.0)["iv_status"] == "no_iv"

    # ATM selection picks nearest strike ONLY (no silent fallback to a farther strike with a bid)
    r_atm_bad = income_chain.build_income_put_row(
        _raw_put(strike=140.0, bid=0.0, ask=0.50, mid_iv=0.60),
        symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=q,
    )
    r_far_good = income_chain.build_income_put_row(
        _raw_put(strike=130.0, bid=2.00, ask=2.20, mid_iv=0.65),
        symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=q,
    )
    res_atm = income_chain.evaluate_iv_gate(cfg, chain_result=_chain_result([r_far_good, r_atm_bad]), spot_price=140.0)
    assert res_atm["iv_status"] == "no_iv"
    assert res_atm["atm_strike"] == 140


@pytest.mark.parametrize(
    "mid_iv,exp_status,exp_display,exp_sweet,exp_flag",
    [
        (0.50, "pass", "50.00%", True, None),
        (0.4999, "below_min", "49.99%", True, None),
        (0.49999, "below_min", "49.99%", True, None),
        (0.3999, "below_min", "39.99%", False, None),
        (0.40001, "below_min", "40.01%", True, None),
        (0.60, "pass", "60.00%", True, None),
        (0.70, "pass", "70.00%", True, None),
        (0.70001, "pass", "70.01%", False, "iv_above_70"),
        (0.7004, "pass", "70.04%", False, "iv_above_70"),
        (0.75, "pass", "75.00%", False, "iv_above_70"),
        (0.00001, "below_min", "0.01%", False, None),
    ],
)
def test_iv_gate_exact_boundaries_and_directed_display(cfg, mid_iv, exp_status, exp_display, exp_sweet, exp_flag):
    row = income_chain.build_income_put_row(
        _raw_put(strike=140.0, mid_iv=mid_iv),
        symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=_quote_inputs(),
    )
    out = income_chain.evaluate_iv_gate(cfg, chain_result=_chain_result([row]), spot_price=140.0)
    assert out["iv_status"] == exp_status
    assert out["atm_iv_display"] == exp_display
    assert out["iv_in_sweet_spot"] is exp_sweet
    if exp_flag:
        assert exp_flag in out["iv_flags"]
    else:
        assert not any(f.startswith("iv_above_") for f in out["iv_flags"])


def test_iv_gate_uses_custom_config_thresholds_never_hardcoded():
    custom = json.loads(json.dumps(income_config.load_income_rules()))
    custom["universe"]["min_iv_pct"] = 45
    custom["universe"]["iv_sweet_spot_low_pct"] = 49.995
    custom["universe"]["iv_sweet_spot_high_pct"] = 65
    custom["universe"]["iv_flag_above_pct"] = 65

    r_low = income_chain.build_income_put_row(
        _raw_put(strike=140.0, mid_iv=0.42),
        symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=_quote_inputs(),
    )
    out_low = income_chain.evaluate_iv_gate(custom, chain_result=_chain_result([r_low]), spot_price=140.0)
    assert out_low["iv_status"] == "below_min"
    assert "below 45%" in out_low["iv_reason"]
    assert "50%" not in out_low["iv_reason"]

    r_high = income_chain.build_income_put_row(
        _raw_put(strike=140.0, mid_iv=0.68),
        symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=_quote_inputs(),
    )
    out_high = income_chain.evaluate_iv_gate(custom, chain_result=_chain_result([r_high]), spot_price=140.0)
    assert out_high["iv_status"] == "pass"
    assert "iv_above_65" in out_high["iv_flags"]
    assert "IV above 65%: quality check" == out_high["iv_reason"]
    assert "70%" not in out_high["iv_reason"]

    # Tight sub-0.01 thresholds (49.995 vs 50) fall back to exact normalized % with trailing '%'
    r_tight = income_chain.build_income_put_row(
        _raw_put(strike=140.0, mid_iv=0.49999),
        symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=_quote_inputs(),
    )
    custom["universe"]["min_iv_pct"] = 50
    out_tight = income_chain.evaluate_iv_gate(custom, chain_result=_chain_result([r_tight]), spot_price=140.0)
    assert out_tight["atm_iv_display"] == "49.999%"
    assert "49.999%" in out_tight["iv_reason"]


def test_real_t2_fixture_parses_cleanly_and_handles_zero_iv(cfg):
    data = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    nvda_rows = data["symbols"]["NVDA"]["rows"]
    q = _quote_inputs(now_s=1_797_871_939.0, session_open=True)
    parsed = [
        income_chain.build_income_put_row(r, symbol="NVDA", expiry="2027-01-22", dte=32, quote_inputs=q)
        for r in nvda_rows
    ]
    parsed = [p for p in parsed if p is not None]
    assert len(parsed) == len(nvda_rows)
    for p in parsed:
        assert "bid" not in p and "ask" not in p

    # Verify real zero-IV rows with positive bid stay bid-present with sellIvPct == None
    zero_iv_with_bid = [
        (raw, row)
        for raw, row in zip(nvda_rows, parsed)
        if (raw.get("greeks") or {}).get("mid_iv") == 0 and (raw.get("bid") or 0) > 0
    ]
    assert zero_iv_with_bid, "expected real T2 fixture to include mid_iv == 0 with positive bid"
    for raw, row in zero_iv_with_bid:
        assert row["sellBid"] == raw["bid"]
        assert row["hasBid"] is True
        assert row["sellIvPct"] is None

    # Verify real NVDL rows parse cleanly from greeks.mid_iv with no bid/ask keys
    nvdl_rows = data["symbols"]["NVDL"]["rows"]
    nvdl_parsed = [
        income_chain.build_income_put_row(r, symbol="NVDL", expiry="2027-01-22", dte=32, quote_inputs=q)
        for r in nvdl_rows
    ]
    nvdl_parsed = [p for p in nvdl_parsed if p is not None]
    assert len(nvdl_parsed) == len(nvdl_rows)
    assert all("bid" not in p and "ask" not in p for p in nvdl_parsed)
    assert any(p["sellIvPct"] is not None and p["sellIvPct"] > 100.0 for p in nvdl_parsed)

    # Verify real QQQ ~30 DTE put evaluates to below_min (< 50%)
    qqq_rows = [
        income_chain.build_income_put_row(r, symbol="QQQ", expiry="2027-01-22", dte=32, quote_inputs=q)
        for r in data["symbols"]["QQQ"]["rows"]
    ]
    qqq_rows = [p for p in qqq_rows if p is not None]
    res = income_chain.evaluate_iv_gate(cfg, chain_result=_chain_result(qqq_rows), spot_price=658.0)
    assert res["iv_status"] == "below_min"
    assert res["atm_iv_pct"] is not None and 20.0 < res["atm_iv_pct"] < 25.0


# ── fetch_income_put_chain (Tradier HTTP mocked) ──────────────────────────────

def test_fetch_income_put_chain_states_and_include_all_roots_false(monkeypatch):
    from app.data import market

    seen_params: list[dict] = []
    # Fixed ET clock: 2026-12-21 12:00 ET (Mon, in session)
    fixed_now = datetime(2026, 12, 21, 12, 0, tzinfo=ET).timestamp()
    monkeypatch.setattr(market, "_now", lambda: fixed_now)
    monkeypatch.setattr(market, "_tradier_base", lambda: "https://api.tradier.com")
    monkeypatch.setattr(market, "_headers", lambda: {"Authorization": "Bearer test"})
    monkeypatch.setattr(market, "intraday_feed_lag_seconds", lambda: 0)
    monkeypatch.setattr(income_chain, "max_quote_age_seconds", lambda: 1800.0)

    def _make_resp(payload: dict):
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: payload)

    # 1. Only a 24-day expiry (2027-01-14) exists under [25, 35] -> no_expiry_in_window
    def _fake_get_out_of_band(url, *, headers=None, params=None, timeout=10):
        seen_params.append({"url": url, "params": dict(params or {})})
        return _make_resp({"expirations": {"date": "2027-01-14"}})  # single string normalized!

    monkeypatch.setattr(market, "_tradier_get", _fake_get_out_of_band)
    out = income_chain.fetch_income_put_chain("NVDA", 25, 35)
    assert out["status"] == "no_expiry_in_window"
    assert out["reason"] == "no expiry in window"
    assert seen_params[0]["params"]["includeAllRoots"] == "false"

    # 2. Empty expirations -> no_chain
    monkeypatch.setattr(market, "_tradier_get", lambda *a, **kw: _make_resp({"expirations": None}))
    assert income_chain.fetch_income_put_chain("NVDA", 25, 35)["status"] == "no_chain"

    # 3. Single-dict option payload inside [25, 35] -> ok
    def _fake_get_single_row(url, *, headers=None, params=None, timeout=10):
        if "expirations" in url:
            return _make_resp({"expirations": {"date": ["2027-01-22"]}})
        return _make_resp({"options": {"option": _raw_put(bid=4.60, ask=5.41, mid_iv=0.60, bid_date=int((fixed_now - 10) * 1000))}})

    monkeypatch.setattr(market, "_tradier_get", _fake_get_single_row)
    ok = income_chain.fetch_income_put_chain("NVDA", 25, 35)
    assert ok["status"] == "ok"
    assert ok["expiry"] == "2027-01-22"
    assert ok["dte"] == 32
    assert len(ok["rows"]) == 1
    assert ok["rows"][0]["sellBid"] == 4.60
    assert ok["rows"][0]["quoteLive"] is True

    # 4. Request exception -> no_chain (never crashes scan)
    def _boom(*_a, **_kw):
        raise RuntimeError("timeout")

    monkeypatch.setattr(market, "_tradier_get", _boom)
    assert income_chain.fetch_income_put_chain("NVDA", 25, 35)["status"] == "no_chain"

    # 5. All-malformed or empty expirations.date -> no_chain (not no_expiry_in_window)
    monkeypatch.setattr(market, "_tradier_get", lambda *a, **kw: _make_resp({"expirations": {"date": ["bad-date", ""]}}))
    assert income_chain.fetch_income_put_chain("NVDA", 25, 35)["status"] == "no_chain"

    # 6. Empty chain payload and chain-stage HTTP failure -> no_chain
    def _fake_empty_chain(url, *, headers=None, params=None, timeout=10):
        if "expirations" in url:
            return _make_resp({"expirations": {"date": ["2027-01-22"]}})
        return _make_resp({"options": None})

    monkeypatch.setattr(market, "_tradier_get", _fake_empty_chain)
    assert income_chain.fetch_income_put_chain("NVDA", 25, 35)["status"] == "no_chain"

    def _fake_chain_http_err(url, *, headers=None, params=None, timeout=10):
        if "expirations" in url:
            return _make_resp({"expirations": {"date": ["2027-01-22"]}})
        def _raise():
            raise RuntimeError("HTTP 502")
        return SimpleNamespace(raise_for_status=_raise, json=lambda: {})

    monkeypatch.setattr(market, "_tradier_get", _fake_chain_http_err)
    assert income_chain.fetch_income_put_chain("NVDA", 25, 35)["status"] == "no_chain"

    # 7. Late-evening ET (2026-12-21 22:00 ET == 2026-12-22 03:00 UTC): DTE MUST use ET date (2026-12-21 -> 25d, not 24d)
    late_et_ts = datetime(2026, 12, 21, 22, 0, tzinfo=ET).timestamp()
    monkeypatch.setattr(market, "_now", lambda: late_et_ts)

    def _fake_late_et(url, *, headers=None, params=None, timeout=10):
        if "expirations" in url:
            return _make_resp({"expirations": {"date": ["2027-01-15"]}})
        return _make_resp({"options": {"option": _raw_put(expiry="2027-01-15", bid=4.60, ask=5.41, mid_iv=0.60, bid_date=int((late_et_ts - 10) * 1000))}})

    monkeypatch.setattr(market, "_tradier_get", _fake_late_et)
    late_ok = income_chain.fetch_income_put_chain("NVDA", 25, 35)
    assert late_ok["status"] == "ok"
    assert late_ok["dte"] == 25
    assert late_ok["rows"][0]["quoteState"] == "session_closed"


def test_fetch_spot_price_branches(monkeypatch):
    from app.data import market

    monkeypatch.setattr(market, "_tradier_base", lambda: "https://api.tradier.com")
    monkeypatch.setattr(market, "_headers", lambda: {"Authorization": "Bearer test"})

    def _resp(payload: dict):
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: payload)

    monkeypatch.setattr(market, "_tradier_get", lambda *a, **kw: _resp({"quotes": {"quote": {"last": 141.25, "close": 140.0}}}))
    assert income_chain.fetch_spot_price("NVDA") == 141.25

    # List-wrapped quote falls back to close when last is invalid/missing
    monkeypatch.setattr(market, "_tradier_get", lambda *a, **kw: _resp({"quotes": {"quote": [{"last": None, "close": 139.5}]}}))
    assert income_chain.fetch_spot_price("NVDA") == 139.5

    # Reject bool, zero, negative, NaN
    for bad in (True, 0, -5.0, float("nan"), "140"):
        monkeypatch.setattr(market, "_tradier_get", lambda *a, _b=bad, **kw: _resp({"quotes": {"quote": {"last": _b, "close": _b}}}))
        assert income_chain.fetch_spot_price("NVDA") is None

    # Request failure -> None
    monkeypatch.setattr(market, "_tradier_get", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("network")))
    assert income_chain.fetch_spot_price("NVDA") is None
