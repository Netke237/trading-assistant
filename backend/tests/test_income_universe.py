"""INCOME-SCANNER-T4 (#922): core universe qualification tests (no EDGAR XBRL parser)."""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.data.edgar import FundamentalsSnapshot
from app.services import income_config, income_universe

BACKEND = Path(__file__).resolve().parent.parent


def _cfg() -> dict:
    return copy.deepcopy(income_config.load_income_rules())


def _snap(**kwargs) -> FundamentalsSnapshot:
    defaults = dict(
        symbol="NVDA",
        fiscal_period_end=date(2023, 12, 31),
        filed_date=date(2024, 2, 15),
        cik="0001045810",
        revenue=Decimal("100"),
        net_income=Decimal("20"),
        eps_diluted=Decimal("2.0"),
        gross_profit=Decimal("40"),
        operating_income=Decimal("15"),
        op_cash_flow=Decimal("25"),
        capex=Decimal("5"),
        total_debt=Decimal("50"),
        stockholders_eq=Decimal("100"),
        current_assets=Decimal("60"),
        current_liab=Decimal("40"),
        shares_diluted=Decimal("1000"),
        revenue_growth_yoy=0.075,
        eps_growth_yoy=0.15,
        gross_margin=0.40,
        operating_margin=0.15,
        fcf=Decimal("20"),
        debt_to_equity=0.5,
        current_ratio=1.5,
        share_growth_yoy=0.015,
    )
    defaults.update(kwargs)
    return FundamentalsSnapshot(**defaults)


def test_select_universe_full_and_beginner_deduplicate_in_order():
    cfg = _cfg()
    cfg["universe"]["mega_caps"] = [" nvda ", "AAPL", "nvda", "", "QQQ"]
    cfg["universe"]["beginner_etfs"] = ["QQQ", "IWM", "qqq", "SMH"]
    assert income_universe.select_universe(cfg, beginner_only=False) == ["NVDA", "AAPL", "QQQ", "IWM", "SMH"]
    assert income_universe.select_universe(cfg, beginner_only=True) == ["QQQ", "IWM", "SMH"]


def test_leveraged_and_beginner_etfs_qualify_without_market_cap_lookup():
    cfg = _cfg()
    called: list[str] = []

    def _cap(sym: str):
        called.append(sym)
        return None

    qualified, dropped = income_universe.qualify_universe(
        cfg,
        symbols=["NVDL", "TQQQ", "QQQ", "IWM", "SMH"],
        market_cap_fn=_cap,
    )
    assert called == []
    assert dropped == []
    assert [(c.symbol, c.qualification) for c in qualified] == [
        ("NVDL", "leveraged_etf"),
        ("TQQQ", "leveraged_etf"),
        ("QQQ", "beginner_etf"),
        ("IWM", "beginner_etf"),
        ("SMH", "beginner_etf"),
    ]
    assert all(c.market_cap_billion is None and c.fundamentals_score is None for c in qualified)


def test_market_cap_exact_boundary_and_rounding_and_tiny_value():
    cfg = _cfg()
    caps = {
        "EXACT": 200_000_000_000,
        "BELOW": 199_999_999_999,
        "TINY": 5_000_000,
        "BELOW_TEN_M": 9_999_999,
        "EXACT_TEN_M": 10_000_000,
        "BIG": 200_005_000_000,
    }
    qualified, dropped = income_universe.qualify_universe(
        cfg,
        symbols=list(caps),
        market_cap_fn=lambda s: caps[s],
    )
    assert [(c.symbol, c.qualification, c.market_cap_billion) for c in qualified] == [
        ("EXACT", "market_cap", 200.0),
        ("BIG", "market_cap", 200.01),
    ]
    by_sym = {d.symbol: d for d in dropped}
    assert set(by_sym) == {"BELOW", "TINY", "BELOW_TEN_M", "EXACT_TEN_M"}
    assert all(d.gate == "universe" for d in dropped)
    assert "$199.99B" in by_sym["BELOW"].reason
    assert "$200" in by_sym["BELOW"].reason
    assert "< $0.01B" in by_sym["TINY"].reason and "$0.00B" not in by_sym["TINY"].reason
    assert "< $0.01B" in by_sym["BELOW_TEN_M"].reason
    assert "$0.01B" in by_sym["EXACT_TEN_M"].reason and "< $0.01B" not in by_sym["EXACT_TEN_M"].reason


@pytest.mark.parametrize("bad_cap", [None, 0, -1, float("nan"), float("inf"), True, "250000000000"])
def test_invalid_market_cap_drops_with_unavailable_reason(bad_cap):
    qualified, dropped = income_universe.qualify_universe(
        _cfg(), symbols=["BAD"], market_cap_fn=lambda _s: bad_cap,
    )
    assert qualified == []
    assert len(dropped) == 1
    assert dropped[0].gate == "universe"
    assert "unavailable" in dropped[0].reason.lower()


def test_market_cap_exception_drops_instead_of_crashing():
    def _boom(_s: str):
        raise RuntimeError("yfinance timeout")

    qualified, dropped = income_universe.qualify_universe(_cfg(), symbols=["ERR"], market_cap_fn=_boom)
    assert qualified == []
    assert dropped[0].gate == "universe"
    assert "unavailable" in dropped[0].reason.lower()


def test_beginner_only_drops_explicit_corporate_stock():
    qualified, dropped = income_universe.qualify_universe(
        _cfg(),
        beginner_only=True,
        symbols=["NVDA", "QQQ", "TQQQ"],
        market_cap_fn=lambda _s: 3_000_000_000_000,
    )
    assert [c.symbol for c in qualified] == ["QQQ", "TQQQ"]
    assert [(d.symbol, d.gate) for d in dropped] == [("NVDA", "universe")]


def test_runtime_isolation_loads_no_forbidden_module():
    code = (
        "import json, sys\n"
        "from app.services import income_config, income_universe\n"
        "income_universe.qualify_universe(income_config.load_income_rules(), symbols=['QQQ', 'NVDA'], market_cap_fn=lambda _: 3e12)\n"
        "print(json.dumps(sorted(sys.modules)))\n"
    )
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
    assert "app.services.fundamentals_store" not in loaded
    assert "app.database" not in loaded


def test_summarize_fundamentals_snapshot_strict_withholding():
    assert income_universe.summarize_fundamentals_snapshot(None) == (None, None, None, [])

    all_none = _snap(
        revenue_growth_yoy=None, eps_growth_yoy=None,
        gross_margin=None, operating_margin=None,
        debt_to_equity=None, current_ratio=None, share_growth_yoy=None,
    )
    score, qual, risk, flags = income_universe.summarize_fundamentals_snapshot(all_none)
    assert (score, qual, risk) == (None, None, None)
    assert "incomplete_fundamentals" in flags

    missing_eps = _snap(eps_growth_yoy=None)
    score, qual, risk, flags = income_universe.summarize_fundamentals_snapshot(missing_eps)
    assert score is None
    assert qual == "Strong"
    assert risk == "Low"
    assert "incomplete_fundamentals" in flags

    partial_margins = _snap(operating_margin=None)
    score, qual, risk, flags = income_universe.summarize_fundamentals_snapshot(partial_margins)
    assert score is None
    assert qual is None
    assert risk == "Low"
    assert "incomplete_fundamentals" in flags

    missing_de = _snap(debt_to_equity=None)
    score, qual, risk, flags = income_universe.summarize_fundamentals_snapshot(missing_de)
    assert score is None
    assert qual == "Strong"
    assert risk is None
    assert "incomplete_fundamentals" in flags

    neg_eq_cfg = {"safety": {"reject_on_negative_equity": False}}
    neg_eq = _snap(stockholders_eq=Decimal("-10"))
    score, qual, risk, flags = income_universe.summarize_fundamentals_snapshot(neg_eq, cfg=neg_eq_cfg)
    assert score is None
    assert qual == "Strong"
    assert risk is None
    assert "negative_equity" in flags

    neg_de = _snap(stockholders_eq=Decimal("10"), debt_to_equity=-0.5)
    score, qual, risk, flags = income_universe.summarize_fundamentals_snapshot(neg_de, cfg=neg_eq_cfg)
    assert score is None
    assert risk is None
    assert "negative_equity" in flags

    complete = _snap()
    assert income_universe.summarize_fundamentals_snapshot(complete) == (81, "Strong", "Low", [])


def test_qualify_universe_attaches_display_only_fundamentals_and_skips_etfs():
    cfg = _cfg()
    weak = _snap(
        symbol="WEAK",
        revenue_growth_yoy=-0.20,
        eps_growth_yoy=-0.15,
        gross_margin=0.05,
        operating_margin=-0.05,
        debt_to_equity=2.5,
        current_ratio=1.5,
        share_growth_yoy=0.10,
    )
    neg = _snap(symbol="NEGEQ", stockholders_eq=Decimal("-5"), debt_to_equity=-1.0)
    snaps = {"GOOD": _snap(symbol="GOOD"), "WEAK": weak, "NEGEQ": neg}
    called: list[str] = []

    def _fund(sym: str):
        called.append(sym)
        if sym == "BOOM":
            raise RuntimeError("sec down")
        return snaps.get(sym)

    qualified, dropped = income_universe.qualify_universe(
        cfg,
        symbols=["QQQ", "TQQQ", "GOOD", "WEAK", "NEGEQ", "BOOM"],
        market_cap_fn=lambda _s: 500_000_000_000,
        fundamentals_fn=_fund,
    )
    assert dropped == []
    assert "QQQ" not in called
    assert "TQQQ" not in called
    by_sym = {c.symbol: c for c in qualified}
    assert by_sym["GOOD"].fundamentals_score == 81
    assert by_sym["GOOD"].fundamentals_quality == "Strong"
    assert by_sym["GOOD"].fundamentals_risk == "Low"
    assert by_sym["GOOD"].fundamentals_flags == []

    # Display-only: weak, negative-equity, and errored snapshots all still qualify.
    assert by_sym["WEAK"].qualification == "market_cap"
    assert by_sym["WEAK"].fundamentals_score == 5
    assert by_sym["WEAK"].fundamentals_quality == "Weak"
    assert by_sym["WEAK"].fundamentals_risk == "High"

    assert by_sym["NEGEQ"].qualification == "market_cap"
    assert by_sym["NEGEQ"].fundamentals_score is None
    assert by_sym["NEGEQ"].fundamentals_risk is None
    assert "negative_equity" in by_sym["NEGEQ"].fundamentals_flags

    assert by_sym["BOOM"].qualification == "market_cap"
    assert by_sym["BOOM"].fundamentals_score is None
    assert by_sym["BOOM"].fundamentals_flags == []

    assert by_sym["QQQ"].fundamentals_score is None
    assert by_sym["QQQ"].fundamentals_flags == []


@pytest.mark.parametrize("info_payload,expected", [
    ({"currency": "USD", "marketCap": 250_000_000_000}, 250_000_000_000.0),
    ({"currency": "JPY", "marketCap": 250_000_000_000}, None),
    ({"currency": "EUR", "marketCap": 250_000_000_000}, None),
    ({"currency": "GBp", "marketCap": 250_000_000_000}, None),
    ({"currency": "usd", "marketCap": 250_000_000_000}, None),
    ({"currency": "USD ", "marketCap": 250_000_000_000}, None),
    ({"marketCap": 250_000_000_000}, None),
    ({"currency": None, "marketCap": 250_000_000_000}, None),
    ({"currency": "USD", "marketCap": 0}, None),
    ({"currency": "USD", "marketCap": float("nan")}, None),
    ({"currency": "USD", "marketCap": True}, None),
    (None, None),
])
def test_fetch_market_cap_requires_exact_usd_currency_and_valid_number(monkeypatch, info_payload, expected):
    import yfinance as yf

    class _FakeTicker:
        def __init__(self, _sym: str):
            self.info = info_payload

    monkeypatch.setattr(yf, "Ticker", _FakeTicker)
    assert income_universe.fetch_market_cap("TEST") == expected


def test_fetch_market_cap_returns_none_on_provider_error(monkeypatch):
    import yfinance as yf

    class _BoomTicker:
        def __init__(self, _sym: str):
            raise RuntimeError("network down")

    monkeypatch.setattr(yf, "Ticker", _BoomTicker)
    assert income_universe.fetch_market_cap("TEST") is None
