"""#1047: a withheld fundamentals score is CAUTION at the gate and null on the wire."""
import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.routers import scan as scan_router
from app.routers import stock_scan as stock_router
from app.schemas.stock_scan import PositionCardOut, StockAnalysisRequest, StockScanRequest
from app.scoring import stock_scorer
from app.scoring.fundamentals_scorer import FundamentalHealth, score_fundamentals
from app.scoring.stock_scorer import RuleResult, score_stock
from tests.test_a4_intraday_regime_bars import DAILY
from tests.test_confidence_gate_stocks import _make_fake_bars, _make_fake_bt, _make_fake_signal
from tests.test_fundamentals_gate_bearish import _GATE, _flat_bars, _health
from tests.test_fundamentals_scorer import _snap

_NO_GROWTH = dict(revenue_growth_yoy=None, eps_growth_yoy=None)


def _withheld(**kwargs) -> FundamentalHealth:
    return score_fundamentals(_snap(**{**_NO_GROWTH, **kwargs}), "Bullish")


@pytest.fixture
def base_pass(monkeypatch):
    """Every base score is PASS, so only the fundamentals gate can demote."""
    monkeypatch.setattr(stock_scorer, "_thresholds", lambda: {"pass": 0, "caution": 0})
    monkeypatch.setattr(stock_scorer, "_rule_pullback",
                        lambda *a, **k: RuleResult(name="pullback", status="PASS", score=80, detail={}))


def _card(fundamentals, direction="Bullish", horizon="Swing", gate=_GATE):
    return score_stock("AAPL", direction=direction, horizon=horizon, bars=_flat_bars(),
                       fundamentals=fundamentals, fundamentals_gate=gate)


def _fund_rules(card):
    return [r for r in card.rules if r.name == "fundamentals"]


@pytest.mark.parametrize("direction", ["Bullish", "Bearish"])
def test_withheld_score_cautions_a_passing_setup(base_pass, direction):
    assert _card(None, direction).status == "PASS"
    card = _card(_withheld(), direction)
    assert card.status == "CAUTION"
    [rule] = _fund_rules(card)
    assert (rule.status, rule.score, rule.measured) == ("CAUTION", None, False)
    assert rule.detail["score_withheld"] is True
    assert rule.detail["missing_metrics"] == ["revenue_growth_yoy", "eps_growth_yoy"]
    cap = next(c for c in card.explanation["caps"] if c["name"] == "fundamentals")
    assert (cap["status"], cap["before"], cap["after"]) == ("CAUTION", "PASS", "CAUTION")
    assert cap["detail"]["score"] is None


def test_safety_flag_still_rejects_a_withheld_score(base_pass):
    health = _withheld(stockholders_eq=-10, debt_to_equity=-3.0)
    assert health.score is None and health.safety_flags == ["negative_equity"]
    card = _card(health)
    assert card.status == "REJECT"
    assert _fund_rules(card)[0].status == "REJECT"


@pytest.mark.parametrize("gate, horizon", [
    ({**_GATE, "enabled": False}, "Swing"),
    (_GATE, "Intraday"),
])
def test_disabled_or_intraday_gate_ignores_a_withheld_score(base_pass, gate, horizon):
    card = _card(_withheld(), horizon=horizon, gate=gate)
    assert card.status == "PASS"
    assert _fund_rules(card) == []


@pytest.mark.parametrize("direction, score, status", [
    ("Bullish", 50, "PASS"), ("Bullish", 44, "CAUTION"), ("Bullish", 29, "REJECT"),
    ("Bearish", 71, "CAUTION"), ("Bearish", 81, "REJECT"),
])
def test_numeric_score_gates_as_before(base_pass, direction, score, status):
    assert _card(_health(score), direction).status == status


def test_options_pre_screen_rejection_serialises_a_withheld_rule(monkeypatch):
    monkeypatch.setattr(stock_scorer, "_thresholds", lambda: {"pass": 101, "caution": 101})

    async def run():
        with patch("app.routers.scan.get_daily_regime_bars", AsyncMock(return_value=DAILY)), \
             patch("app.routers.scan.fetch_price_async", AsyncMock(return_value=181.0)), \
             patch("app.routers.scan.fetch_company_name_async", AsyncMock(return_value="X")), \
             patch("app.routers.scan.fetch_fundamentals_calendar", AsyncMock(return_value={})), \
             patch("app.routers.scan.fetch_calendar_dates_async", AsyncMock(return_value=(None, None))), \
             patch("app.routers.scan._compute_omm", MagicMock(return_value=None)), \
             patch("app.routers.scan._compute_dhmm", MagicMock(return_value=None)), \
             patch("app.routers.scan.log_event"):
            return await scan_router._process_symbol(
                symbol="AAPL", direction="Bullish", horizon="Swing", client=AsyncMock(),
                sem=asyncio.Semaphore(1), scan_id="t", bars_map={"AAPL": DAILY},
                fund_map={"AAPL": _withheld()}, fund_gate=_GATE,
            )

    rejected = asyncio.run(run())
    wire = json.loads(rejected.model_dump_json())
    assert wire["reason"].startswith("Pre-screen:")
    assert wire["breakdown"]["fundamentals"] is None


def _assert_withheld_on_the_wire(fundamentals: dict):
    assert fundamentals["score"] is None
    assert fundamentals["growth_score"] is None
    assert (fundamentals["quality_score"], fundamentals["risk_score"]) == (100, 89)
    assert (fundamentals["quality_label"], fundamentals["risk_label"]) == ("Strong", "Low")


def test_stock_scan_card_serialises_withheld_fundamentals(base_pass, monkeypatch):
    monkeypatch.setattr(stock_router, "_direction_conviction_drop", lambda *a, **k: None)
    signal = _make_fake_signal()
    req = StockScanRequest(universe=["AAPL"], direction="Bullish", horizon="Swing",
                           strategy="pullback_ema")

    async def run():
        with patch("app.routers.stock_scan.get_historical_bars", AsyncMock(return_value=_make_fake_bars())), \
             patch("app.routers.stock_scan.fetch_company_name_async", AsyncMock(return_value="Apple Inc")), \
             patch("app.routers.stock_scan.fetch_price_async", AsyncMock(return_value=152.0)), \
             patch("app.routers.stock_scan.compute_omm", return_value=None), \
             patch("app.routers.stock_scan._get_fundamentals", AsyncMock(return_value=_snap(**_NO_GROWTH))), \
             patch.object(stock_router, "_SIGNAL_FNS", {"pullback_ema": lambda *a, **k: signal}), \
             patch("app.routers.stock_scan._get_backtest_cached", return_value=_make_fake_bt()), \
             patch("app.routers.stock_scan.get_cached",
                   return_value={"confidence": 90, "sample_size": 50}):
            return await stock_router._process_stock("AAPL", req, "scan-1", {}, [], fund_gate=_GATE)

    result = asyncio.run(run())
    assert isinstance(result, PositionCardOut), result
    wire = json.loads(result.model_dump_json())
    _assert_withheld_on_the_wire(wire["fundamentals"])
    assert wire["stock_status"] == "CAUTION"


def test_analysis_serialises_a_null_fundamentals_rule(monkeypatch):
    bars = [{"time": i, "open": 100, "high": 101, "low": 99, "close": 100 + (i % 5),
             "volume": 1_000_000} for i in range(400)]
    none = AsyncMock(return_value=None)
    monkeypatch.setattr(stock_router, "get_historical_bars", AsyncMock(return_value=bars))
    monkeypatch.setattr(stock_router, "fetch_quotes", lambda syms: {})
    monkeypatch.setattr(stock_router, "fetch_company_name_async", AsyncMock(return_value="Test Co"))
    monkeypatch.setattr(stock_router, "fetch_intraday_candles", lambda *a, **k: [])
    monkeypatch.setattr(stock_router, "_market_backdrop", none)
    monkeypatch.setattr(stock_router, "_earnings_lookup_for", AsyncMock(return_value=(None, None)))
    monkeypatch.setattr(stock_router, "build_valuation", none)
    monkeypatch.setattr(stock_router, "build_quarterly_trend", none)
    monkeypatch.setattr(stock_router, "_get_fundamentals", AsyncMock(return_value=_snap(**_NO_GROWTH)))

    out = asyncio.run(stock_router.analyze_stock(
        StockAnalysisRequest(symbol="TEST", direction="Bullish", horizon="Swing",
                             strategy="pullback_ema")))

    wire = json.loads(out.model_dump_json())
    _assert_withheld_on_the_wire(wire["fundamentals"])
    rule = next(r for r in wire["rules"] if r["name"] == "fundamentals")
    assert (rule["status"], rule["score"]) == ("CAUTION", None)
