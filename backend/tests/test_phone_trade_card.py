"""MOBILE-SCAN-RESULTS-812 T1: the phone's whitelist trade-card projection."""
from __future__ import annotations

import json
import math

from app.schemas import (
    SCAN_RESULT_SCHEMA_VERSION, AlternativeContract, ContractDetails, ContractScoreBreakdown, EventWindow, FinalStopOut,
    ScanResult, ScoreBreakdown, SentimentData, TargetLevel, TradeCardData, TradeEntry, TradeExit, OptionLeg,
)
from app.schemas.stock_scan import (
    BacktestOut, CellVerdictOut, GateFlag, PositionCardOut, StockScanResult, StrategySignalOut,
)
from app.services.phone_trade_card import options_card_view, stock_card_view
from app.services.scan_report_lifecycle import persisted_result

GRANT = "grant-SECRET-token-123"
ARTIFACT = "0f0f0f0f-1111-2222-3333-444444444444"


def _sentiment():
    return SentimentData(horizon="Swing", timeframe="daily", state="Bull", p_stay=0.9, stability="Stable",
                         regime_age_days=5, avg_regime_duration=9.0, conviction_pct=72,
                         conviction_label="Strong", interpretation="Trend is firm", alignment="Aligned")


def _options_card() -> TradeCardData:
    return TradeCardData(
        symbol="AAPL", company="Apple Inc", price=190.5, direction="Bullish", status="PASS", stockScore=81,
        stockConfidence="PASS",
        stockBreakdown=ScoreBreakdown(trend=50, pullback=51, trigger=52, event=53, volatility=54),
        contract="AAPL|200|2027-01-15|C", contractScore=66, contractConfidence="CAUTION",
        contractBreakdown=ContractScoreBreakdown(dteFit=1, delta=2, ivAttractiveness=3, liquidity=4, spread=5),
        contractDetails=ContractDetails(strike=200, expiry="2027-01-15", right="C", mid=4.2, delta=0.45,
                                        theta=-0.05, ivRank=42, iv=0.3, dte=37),
        entry=TradeEntry(limit=4.2, maxFill=4.3, orderType="Limit"),
        exit=TradeExit(invalidation=180.0, premiumStop=2.1, timeStopDays=10, target=210.0, stockStopLoss=1.24,
                       rrRiskBasis="stock_stop", targetSource="arithmetic"),
        nextEventDays=30, nextEventLabel="earnings", rrRatio=2.4, rrModel="BS repriced (IV-derived)",
        finalStatus="CAUTION", unvalidatedReason=None, earningsDays=30, alternativesCount=2,
        sentiment=_sentiment(), stopCostPct=12.5, stopCostStatus="PASS",
        spreadType="bear_put",
        legs=[OptionLeg(right="P", strike=200, expiry="2027-01-15", action="BUY", qty=1, bid=4.1, ask=4.3)],
        netDebitCredit=1.5, maxProfit=350.0, maxLoss=150.0, breakeven=198.5,
    )


def _stock_card() -> PositionCardOut:
    return PositionCardOut(
        backtest_artifact_id=ARTIFACT, backtest_artifact_status="available",
        symbol="MSFT", company="Microsoft", price=410.0, direction="Bullish",
        strategy=StrategySignalOut(strategy="pullback_ema", entry_price=410.0, stop_price=395.0,
                                   target_price=440.0, targets=[440.0, 460.0], rr_ratio=2.0, atr=5.5, detail={}),
        backtest=BacktestOut(n_trades=30, win_rate=0.6, total_return_pct=12.0, max_drawdown_pct=-4.0,
                             expectancy=0.4, sharpe=1.1, confidence=70, passes_gate=True,
                             summary_text="Looks good", n_time_exits=3, hold_max_days=10),
        stock_score=77, stock_status="PASS",
        gate_flags=[GateFlag(gate="backtest", status="PASS", detail="ok")],
        shares=10, dollar_risk=150.0, dollar_size=4100.0, sizing_basis="measured", confidence=70,
        confidence_text="70% confidence", sector_rs_pct=1.5, next_event_days=3, next_event_label="dividend",
        earnings_days=40, earnings_veto=False, sentiment=_sentiment(), params_horizon="Swing",
        params_source="tuned",
        cell_verdict=CellVerdictOut(state="ADOPTED", reason="pooled ok", failed_criteria=["a"],
                                    evidence_ref={"secret": "x"}),
        cell_grant=GRANT, profile_overridden=False,
    )


def _walk(value):
    """Every key and string value in a nested structure."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _walk(v)
    elif isinstance(value, list):
        for v in value:
            yield from _walk(v)
    elif isinstance(value, str):
        yield value


FORBIDDEN = ("cell_grant", "backtest_artifact_id", "backtest_artifact_status", "regimeGate", "evidence_ref",
             "grant", "artifact", "fundamentals", "explanation")
ALTERNATIVE_KEYS = {"strike", "expiry", "right", "dte", "mid", "delta", "score", "contractConfidence", "rrRatio",
                    "reason", "blockedReason"}


def _assert_clean(view):
    for s in _walk(view):
        for bad in FORBIDDEN:
            assert bad not in s.lower(), (bad, s)
        assert GRANT not in s and ARTIFACT not in s and "secret" not in s.lower()


def test_options_view_whitelist_and_values():
    card = _options_card().model_dump(mode="json")
    card["regimeGate"] = {"headwindCautionPct": 1.0}
    card["fundamentals"] = {"score": 5}
    v = options_card_view(card)
    _assert_clean(v)
    assert v["symbol"] == "AAPL" and v["company"] == "Apple Inc" and v["price"] == 190.5
    assert v["finalStatus"] == "CAUTION" and v["contract"] == "AAPL|200|2027-01-15|C"
    assert v["contractDetails"]["strike"] == 200 and v["contractDetails"]["expiry"] == "2027-01-15"
    assert v["entry"] == {"limit": 4.2, "maxFill": 4.3, "orderType": "Limit"}
    assert v["exit"]["invalidation"] == 180.0 and v["exit"]["targets"] == []
    assert v["legs"][0]["action"] == "BUY" and v["alternativesCount"] == 2
    assert v["sentiment"]["conviction_pct"] == 72
    assert v["stockBreakdown"] == {"trend": 50, "pullback": 51, "trigger": 52, "event": 53, "volatility": 54}
    assert v["contractBreakdown"]["dteFit"] == 1 and v["stopCostPct"] == 12.5


def test_stock_view_whitelist_and_values():
    card = _stock_card().model_dump(mode="json")
    assert card["cell_grant"] == GRANT
    v = stock_card_view(card)
    _assert_clean(v)
    assert v["symbol"] == "MSFT" and v["stock_status"] == "PASS" and v["shares"] == 10
    assert v["strategy"]["targets"] == [440.0, 460.0] and v["strategy"]["rr_ratio"] == 2.0
    assert v["backtest"]["passes_gate"] is True and v["backtest"]["win_rate"] == 0.6
    assert v["gate_flags"] == [{"gate": "backtest", "status": "PASS", "detail": "ok"}]
    assert v["cell_verdict"] == {"state": "ADOPTED", "reason": "pooled ok", "failed_criteria": ["a"]}
    assert v["sentiment"]["interpretation"] == "Trend is firm"


def test_type_checks_give_none():
    card = _options_card().model_dump(mode="json")
    card["price"] = "190.5"
    card["stockScore"] = True
    card["rrRatio"] = float("nan")
    card["contractScore"] = math.inf
    card["earningsVeto"] = 1
    card["direction"] = "Sideways"
    card["contractDetails"]["strike"] = "200"
    card["company"] = "x" * 500
    v = options_card_view(card)
    assert v["price"] is None and v["stockScore"] is None and v["rrRatio"] is None
    assert v["contractScore"] is None and v["earningsVeto"] is None and v["direction"] is None
    assert v["contractDetails"]["strike"] is None
    assert len(v["company"]) == 200
    s = _stock_card().model_dump(mode="json")
    s["shares"] = False
    s["dollar_risk"] = float("-inf")
    s["strategy"]["targets"] = [1.0, "x", True, float("nan")]
    s["backtest"] = "bad"
    sv = stock_card_view(s)
    assert sv["shares"] is None and sv["dollar_risk"] is None and sv["backtest"] is None
    assert sv["strategy"]["targets"] == [1.0]
    json.dumps(v, allow_nan=False)
    json.dumps(sv, allow_nan=False)


def test_blank_and_unavailable_become_none():
    card = _options_card().model_dump(mode="json")
    card["company"] = ""
    card["contract"] = "AAPL|200|2027-01-15|C"
    card["contract_unavailable"] = True
    card["contractDetails"]["expiry"] = ""
    card["contractDetails"]["dte_unavailable"] = True
    v = options_card_view(card)
    assert v["company"] is None and v["contract"] is None
    assert v["contractDetails"]["expiry"] is None and v["contractDetails"]["dte"] is None


def test_invalid_symbol_or_shape_is_none():
    for bad in (None, "AAPL", [], {}, {"symbol": ""}, {"symbol": "aapl"}, {"symbol": 5}, {"symbol": "A B"}):
        assert options_card_view(bad) is None
        assert stock_card_view(bad) is None


def test_real_persisted_options_result():
    result = ScanResult(scan_id="abc12345", timestamp="2026-12-01T15:00:00+00:00", schema_version=SCAN_RESULT_SCHEMA_VERSION,
                        candidates=[_options_card()], rejected=[])
    stored = persisted_result(result, mode="options")
    raw = stored["candidates"][0]
    assert raw["company"] == "" and raw["company_unavailable"] is True      # the blanking is real
    v = options_card_view(raw)
    _assert_clean(v)
    assert v["symbol"] == "AAPL" and v["price"] == 190.5 and v["stockScore"] == 81 and v["rrRatio"] == 2.4
    assert v["company"] is None and v["contract"] == "AAPL|200|2027-01-15|C"
    cd = v["contractDetails"]
    assert cd["expiry"] == "2027-01-15" and cd["right"] == "C"
    assert cd["strike"] == 200 and cd["mid"] == 4.2 and cd["delta"] == 0.45 and cd["dte"] == 37
    assert v["entry"]["limit"] == 4.2 and v["entry"]["orderType"] == "Limit"
    assert v["exit"]["invalidation"] == 180.0
    assert v["legs"][0]["expiry"] == "2027-01-15" and v["legs"][0]["strike"] == 200
    assert v["sentiment"]["interpretation"] is None and v["sentiment"]["conviction_pct"] == 72
    assert v["finalStatus"] == "CAUTION"


def test_real_persisted_stock_result():
    result = StockScanResult(scan_id="abc12345", timestamp="2026-12-01T15:00:00+00:00",
                             candidates=[_stock_card()], rejected=[])
    raw = persisted_result(result)["candidates"][0]
    assert "cell_grant" not in raw or raw.get("cell_grant") in (None, "")
    v = stock_card_view(raw)
    _assert_clean(v)
    assert v["symbol"] == "MSFT" and v["price"] == 410.0 and v["shares"] == 10
    assert v["company"] is None
    assert v["strategy"]["entry_price"] == 410.0 and v["strategy"]["targets"] == [440.0, 460.0]
    assert v["backtest"]["n_trades"] == 30 and v["backtest"]["summary_text"] is None
    assert v["gate_flags"][0]["gate"] == "backtest" and v["gate_flags"][0]["detail"] is None
    # ADOPTED/UNVALIDATED/BLOCKED_BEARISH are not in lifecycle's 'state' domain, so persisted text blanks them.
    assert v["cell_verdict"]["state"] is None and v["cell_verdict"]["reason"] is None


def _alternative(**changes) -> AlternativeContract:
    fields = dict(
        symbol="AAPL", strike=205, expiry="2027-02-19", right="C", dte=70, mid=5.1, delta=0.41, theta=-0.04,
        ivRank=40, iv=0.31, score=61, contractConfidence="PASS",
        contractBreakdown=ContractScoreBreakdown(dteFit=1, delta=2, ivAttractiveness=3, liquidity=4, spread=5),
        rrRatio=2.1, rrModel="BS repriced (IV-derived)", reason="longer DTE",
    )
    fields.update(changes)
    return AlternativeContract(**fields)


ALTERNATIVE_VIEW = {"strike": 205, "expiry": "2027-02-19", "right": "C", "dte": 70, "mid": 5.1, "delta": 0.41,
                    "score": 61, "contractConfidence": "PASS", "rrRatio": 2.1, "reason": "longer DTE",
                    "blockedReason": None}


def _order_card() -> TradeCardData:
    """A bullish card carrying everything a phone order reads."""
    card = _options_card()
    card.spreadType = None
    card.legs = None
    card.earningsHold = True
    card.earningsReason = "You will hold through earnings"
    card.alternatives = [_alternative()]
    card.alternativesCount = 1
    card.exit.targets = [TargetLevel(targetPrice=210.0, stockPrice=210.0, estimatedOptionPrice=9.5,
                                     pricingMethod="Delta approximation", rrContribution=2.0)]
    card.exit.finalStop = FinalStopOut(price=181.25, source="final_stop", stopSource="structural",
                                       structuralSource="swing_low", structuralPrice=181.25, atrFloorPrice=183.0,
                                       distanceDollar=1.75, atr=3.5, computedAt="2026-12-01T15:00:00+00:00")
    return card


def test_options_view_adds_earnings_alternatives_and_final_stop():
    card = _order_card().model_dump(mode="json")
    v = options_card_view(card)
    _assert_clean(v)
    assert v["earningsHold"] is True and v["earningsReason"] == "You will hold through earnings"
    assert v["alternatives"] == [ALTERNATIVE_VIEW]
    assert v["exit"]["finalStop"] == {
        "price": 181.25, "source": "final_stop", "stopSource": "structural", "structuralSource": "swing_low",
        "structuralPrice": 181.25, "atrFloorPrice": 183.0, "distanceDollar": 1.75, "atr": 3.5,
        "computedAt": "2026-12-01T15:00:00+00:00"}


def test_alternatives_carry_only_the_listed_keys():
    alt = _alternative(contractExplanation=None, spreadType="bear_put", netDebitCredit=1.0, maxLoss=100.0)
    card = _order_card().model_dump(mode="json")
    card["alternatives"] = [{**alt.model_dump(mode="json"), "cell_grant": GRANT, "extra": "x"}]
    v = options_card_view(card)
    _assert_clean(v)
    assert set(v["alternatives"][0]) == ALTERNATIVE_KEYS


def test_new_fields_are_type_checked_and_capped():
    card = _order_card().model_dump(mode="json")
    card["earningsHold"] = 1
    card["earningsReason"] = "x" * 500
    card["alternatives"] = [{"strike": "205", "expiry": 5, "right": None, "dte": True, "mid": float("nan"),
                             "delta": math.inf, "score": "61", "contractConfidence": "MAYBE", "rrRatio": False,
                             "reason": "y" * 500}] * 30
    card["exit"]["finalStop"] = {"price": "181", "source": 4, "atr": float("inf")}
    v = options_card_view(card)
    assert v["earningsHold"] is None and len(v["earningsReason"]) == 200
    assert len(v["alternatives"]) == 20
    first = v["alternatives"][0]
    assert len(first.pop("reason")) == 200 and set(first.values()) == {None}
    assert set(v["exit"]["finalStop"].values()) == {None}
    json.dumps(v, allow_nan=False)


def test_missing_new_fields_are_none():
    card = _options_card().model_dump(mode="json")
    for key in ("earningsHold", "earningsReason", "alternatives"):
        del card[key]
    del card["exit"]["finalStop"]
    v = options_card_view(card)
    assert v["earningsHold"] is None and v["earningsReason"] is None
    assert v["alternatives"] is None and v["exit"]["finalStop"] is None


def test_persisted_result_keeps_what_an_order_reads():
    result = ScanResult(scan_id="abc12345", timestamp="2026-12-01T15:00:00+00:00", schema_version=SCAN_RESULT_SCHEMA_VERSION,
                        candidates=[_order_card()], rejected=[],
                        event_window=EventWindow(reject_days=7, caution_days=14, veto_days=10,
                                                 hold_caution_days=45, hold_max_days=90))
    stored = json.loads(json.dumps(persisted_result(result, mode="options"), allow_nan=False))
    window = stored["event_window"]
    assert (window["veto_days"], window["hold_caution_days"], window["hold_max_days"]) == (10, 45, 90)
    raw = stored["candidates"][0]
    assert raw["contract"] == "AAPL|200|2027-01-15|C"
    assert raw["contractDetails"]["expiry"] == "2027-01-15"
    assert raw["exit"]["stockStopLoss"] == 1.24
    assert raw["exit"]["finalStop"]["price"] == 181.25 and raw["exit"]["finalStop"]["source"] == "final_stop"
    target = raw["exit"]["targets"][0]
    assert (target["targetPrice"], target["stockPrice"], target["estimatedOptionPrice"]) == (210.0, 210.0, 9.5)
    assert raw["alternatives"][0]["expiry"] == "2027-02-19" and raw["alternatives"][0]["strike"] == 205
    v = options_card_view(raw)
    _assert_clean(v)
    assert v["earningsHold"] is True and v["earningsReason"] is None          # free text stays blanked
    assert v["alternatives"] == [{**ALTERNATIVE_VIEW, "reason": None}]
    assert v["exit"]["finalStop"]["price"] == 181.25 and v["exit"]["finalStop"]["computedAt"] is None


def test_persisted_bad_leg_numbers_are_unavailable_without_hiding_valid_siblings():
    card = _options_card()
    card.legs[0].strike = 105.0001
    card.legs.append(OptionLeg(right="P", strike=100.125, expiry="2027-02-19",
                               action="SELL", qty=2, bid=1.0, ask=1.1))
    result = ScanResult(scan_id="abc12345", timestamp="2026-12-01T15:00:00+00:00",
                        schema_version=SCAN_RESULT_SCHEMA_VERSION, candidates=[card], rejected=[])
    saved = json.loads(json.dumps(persisted_result(result, mode="options"), allow_nan=False))
    raw, = saved["candidates"]
    view = options_card_view(raw)
    assert view["legs"][0]["strike"] is None
    assert view["legs"][0]["expiry"] is None
    assert raw["legs"][0]["strike_unavailable"] is True
    assert "result.candidates[0].legs[0].strike" in saved["fields_unavailable"]
    valid = view["legs"][1]
    assert (valid["strike"], valid["expiry"], valid["qty"]) == (100.125, "2027-02-19", 2)
    assert card.legs[0].strike == 105.0001


def test_rejected_numbers_do_not_reach_phone_as_measured_values():
    raw = _order_card().model_dump(mode="json")
    raw["contractDetails"]["strike"] = 0
    raw["alternatives"][0]["strike"] = 205.0001
    raw["legs"] = [dict(strike=205, right="C", expiry="2027-02-19", action="SELL", qty=-2)]
    saved = persisted_result(dict(schema_version=3, candidates=[raw]), mode="options")
    view = options_card_view(saved["candidates"][0])
    assert view["contractDetails"]["strike"] is None
    assert view["alternatives"][0]["strike"] is None
    assert view["legs"][0]["qty"] is None
