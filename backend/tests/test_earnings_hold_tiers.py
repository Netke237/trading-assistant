"""EARNINGS-HOLD-TIERS E1: two-tier earnings gate for holds >= 90d, options scan.

Red (REJECT + earningsVeto) is `0 <= d < veto_days`; yellow (CAUTION cap +
earningsHold) is `veto_days <= d < hold_caution_days`. A hold under 90d keeps
veto = max(reject, hold) and has no yellow band. Scores never change.
"""
from datetime import date, timedelta
from unittest.mock import patch

import pytest

import app.services.auto_trader as at
from app.scoring.stock_scorer import (
    LONG_HOLD_DAYS, effective_hold_caution_days, effective_veto_days,
)
from contextlib import ExitStack
from unittest.mock import AsyncMock

from tests.test_scan_stop_cost import _OVERRIDES, _candles, _contract


def test_long_hold_threshold_is_ninety():
    assert LONG_HOLD_DAYS == 90


# Position: YAML reject 30 / caution 60.  (hold, reject override, veto, yellow end)
@pytest.mark.parametrize("hold, reject, veto, caution", [
    (15, 30, 30, None), (45, 30, 45, None), (60, 30, 60, None), (89, 30, 89, None),
    (89, 7, 89, None),
    (90, 30, 30, 90), (105, 30, 30, 105), (199, 30, 30, 199),
    (105, 7, 7, 105), (90, 90, 90, None), (90, 120, 120, None),
])
def test_zone_thresholds(hold, reject, veto, caution):
    ov = {"event_reject_days": reject}
    assert effective_veto_days("Position", ov, hold) == veto
    assert effective_hold_caution_days("Position", ov, hold) == caution


def test_default_hold_never_long_so_no_band():
    for h in ("Intraday", "Swing", "Position"):
        assert effective_hold_caution_days(h, None, None) is None


def _in(days):
    return date.today() + timedelta(days=days)


def _scan(client, days, hold, overrides=None, horizon="Position"):
    """POST /api/scan for one MSFT candidate with earnings `days` out. Same
    fixture as test_scan_earnings_veto._scan_with_calendar, but the chain's
    expiry follows the hold (a contract must outlive the hold by 21 days)."""
    candles = _candles("MSFT")
    price = candles[-1]["close"]
    chain = [_contract(price, strike_mult=1.0, dte=hold + 30)]
    with ExitStack() as stack:
        stack.enter_context(patch("app.services.historical_store.get_bars", AsyncMock(return_value=[])))
        stack.enter_context(patch("app.routers.scan.fetch_quotes", return_value={}))
        stack.enter_context(patch("app.data.confidence_cache.get_cached",
                                  return_value={"confidence": 70, "sample_size": 40}))
        stack.enter_context(patch("app.data.confidence_cache.set_cached", AsyncMock()))
        stack.enter_context(patch("app.routers.scan.fetch_price_async", AsyncMock(return_value=price)))
        stack.enter_context(patch("app.routers.scan.fetch_candles_async", AsyncMock(return_value=candles)))
        stack.enter_context(patch("app.routers.scan.get_daily_regime_bars", AsyncMock(return_value=candles)))
        stack.enter_context(patch("app.routers.scan.fetch_option_chain_async", AsyncMock(return_value=chain)))
        stack.enter_context(patch("app.routers.scan.fetch_company_name_async", AsyncMock(return_value="Test Co")))
        stack.enter_context(patch("app.routers.scan.fetch_fundamentals_calendar", AsyncMock(return_value=None)))
        stack.enter_context(patch("app.routers.scan.fetch_calendar_dates_async",
                                  AsyncMock(return_value=(_in(days), None))))
        stack.enter_context(patch("app.scoring.stock_scorer._thresholds",
                                  return_value={"pass": 25, "caution": 10}))
        r = client.post("/api/scan", json={
            "universe": ["MSFT"], "direction": "Bullish", "horizon": horizon,
            "overrides": {**_OVERRIDES, "min_stock_score": 20, **(overrides or {})},
            "hold_min_days": 0, "hold_max_days": hold,
        })
    assert r.status_code == 200, r.text
    assert r.json()["candidates"], "fixture produced no surviving candidate"
    return r.json()


# (hold, d) -> (red, yellow). Position reject = 30.
@pytest.mark.parametrize("hold, d, red, yellow", [
    (60, 40, True, False), (60, 60, False, False),
    (89, 88, True, False), (89, 89, False, False),
    (105, 10, True, False), (105, 29, True, False),
    (105, 30, False, True), (105, 63, False, True), (105, 104, False, True),
    (105, 105, False, False), (105, 150, False, False),
    (90, 89, False, True), (90, 90, False, False),
])
def test_scan_zones(client, hold, d, red, yellow):
    result = _scan(client, d, hold)
    assert result["candidates"]
    for c in result["candidates"]:
        assert c["earningsVeto"] is red
        assert c["earningsHold"] is yellow
        if red:
            assert c["finalStatus"] == "REJECT"
        elif yellow:
            assert c["finalStatus"] == "CAUTION"
            assert c["earningsReason"] == "You will hold through earnings"
        else:
            assert c["earningsReason"] is None


def test_step3_reject_override_moves_the_red_edge(client):
    ov = {"event_reject_days": 7}
    y = _scan(client, 63, 105, ov)
    assert y["event_window"]["veto_days"] == 7
    assert y["event_window"]["hold_caution_days"] == 105
    assert all(c["earningsHold"] is True and c["earningsVeto"] is False
               for c in y["candidates"])
    r = _scan(client, 5, 105, ov)
    for c in r["candidates"]:
        assert c["earningsVeto"] is True and c["earningsHold"] is False
        assert c["finalStatus"] == "REJECT"
        assert c["earningsReason"] == "Earnings in 5d, inside the 7d reject window"


def test_red_reason_for_short_hold_names_the_hold(client):
    for c in _scan(client, 40, 60)["candidates"]:
        assert c["earningsReason"] == "Earnings in 40d, inside your 60d hold"


def test_echo_fields_present_for_long_hold_and_absent_otherwise(client):
    long_ = _scan(client, 63, 105)["event_window"]
    assert long_ == {"reject_days": 30, "caution_days": 60, "veto_days": 30,
                     "hold_caution_days": 105, "hold_max_days": 105}
    short = _scan(client, 40, 60)["event_window"]
    assert short == {"reject_days": 30, "caution_days": 60, "veto_days": 60,
                     "hold_caution_days": None, "hold_max_days": 60}


def test_event_window_saved_before_the_change_still_reads():
    from app.schemas import EventWindow
    ew = EventWindow(reject_days=30, caution_days=60, veto_days=105)
    assert ew.hold_caution_days is None and ew.hold_max_days is None


def test_trade_card_defaults_for_results_saved_before():
    from app.schemas import TradeCardData
    f = TradeCardData.model_fields
    assert f["earningsHold"].default is False
    assert f["earningsReason"].default is None


def test_scores_identical_to_a_control_without_the_yellow_band(client):
    yellow = _scan(client, 63, 105)
    with patch("app.routers.scan.effective_hold_caution_days", return_value=None):
        control = _scan(client, 63, 105)
    assert [c["earningsHold"] for c in control["candidates"]] == [False] * len(control["candidates"])
    keys = ("stockScore", "contractScore", "status", "stockConfidence", "contractConfidence", "rrRatio")
    assert [{k: c[k] for k in keys} for c in yellow["candidates"]] == \
           [{k: c[k] for k in keys} for c in control["candidates"]]
    assert all(c["finalStatus"] == "CAUTION" for c in yellow["candidates"])
    # Position's own conviction cap already makes the control CAUTION.
    assert all(c["finalStatus"] == "CAUTION" for c in control["candidates"])


def test_yellow_caps_a_passing_card_at_caution(client):
    """Swing has no conviction cap: the control is PASS, yellow makes it CAUTION."""
    with patch("app.routers.scan.effective_hold_caution_days", return_value=None):
        control = _scan(client, 63, 105, horizon="Swing")
    y = _scan(client, 63, 105, horizon="Swing")
    assert all(c["finalStatus"] == "PASS" for c in control["candidates"])
    assert all(c["finalStatus"] == "CAUTION" and c["earningsHold"] for c in y["candidates"])
    assert [c["stockScore"] for c in y["candidates"]] == [c["stockScore"] for c in control["candidates"]]


def test_hold_caution_failure_means_no_band_but_red_still_vetoes(client):
    with patch("app.routers.scan.effective_hold_caution_days", side_effect=RuntimeError("x")):
        r = _scan(client, 63, 105)
    assert r["event_window"]["hold_caution_days"] is None
    assert all(c["earningsHold"] is False for c in r["candidates"])
    with patch("app.routers.scan.effective_hold_caution_days", side_effect=RuntimeError("x")):
        r = _scan(client, 10, 105)
    assert all(c["earningsVeto"] is True for c in r["candidates"])


# ── auto-trader: both zones refuse, wording differs ─────────────────────────
class _S:
    symbol = "AAPL"
    horizon = "Position"
    direction = "Bullish"
    hold_max_days = 105


@pytest.mark.parametrize("d, text", [
    (10, "inside the hold window"),
    (29, "inside the hold window"),
    (30, "holding through earnings"),
    (63, "holding through earnings"),
    (104, "holding through earnings"),
])
def test_auto_trader_refuses_in_both_zones(monkeypatch, d, text):
    monkeypatch.setattr(at, "_fetch_earnings_date", lambda s: date.today() + timedelta(days=d))
    with pytest.raises(at.EventVetoError) as info:
        at._apply_event_veto(_S())
    assert text in str(info.value)
    assert info.value.unknown is False


def test_auto_trader_passes_at_the_end_of_the_hold(monkeypatch):
    monkeypatch.setattr(at, "_fetch_earnings_date", lambda s: date.today() + timedelta(days=105))
    at._apply_event_veto(_S())


def test_auto_trader_short_hold_keeps_the_old_wording(monkeypatch):
    class _Short(_S):
        hold_max_days = 60
    monkeypatch.setattr(at, "_fetch_earnings_date", lambda s: date.today() + timedelta(days=40))
    with pytest.raises(at.EventVetoError) as info:
        at._apply_event_veto(_Short())
    assert "inside the hold window" in str(info.value)
    assert "holding through" not in str(info.value)
