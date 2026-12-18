"""T6 (#907): the verdict engine, table-driven. Pure unit tests: no I/O, no network.

The decision table (plan "Decision table implemented"): the setup lane is the only lane that
can say Avoid; valuation and timing can only lower Buy now / Short now to Watch.
"""
from __future__ import annotations

from datetime import date

import pytest

from app.schemas.stock_scan import (
    GateFlag, ValuationOut, ValuationPercentileOut, ValuationPointOut, ValuationWindowOut,
)
from app.services.analysis_verdict import build_verdict

P90 = 0.90
TODAY = date(2026, 12, 17)


def _val(*, price_vs="inside", richer=0.5, cheaper=0.5, current=True, available=True,
         stale=False, windows=True, percentile=True) -> ValuationOut:
    """cheap 80 / fair 100 / rich 120. price_vs: 'above' (130), 'below' (70) or 'inside' (100)."""
    pts = [ValuationPointOut(day=TODAY, cheap=80.0, fair=100.0, rich=120.0, pe=20.0)]
    win = ValuationWindowOut(years=5, available=True, current=current, points=pts) if windows else None
    pct = ValuationPercentileOut(richer_than=richer, cheaper_than=cheaper, years=10, first=date(2016, 1, 1),
                                 last=TODAY, readings=2000) if percentile else None
    return ValuationOut(available=available, reason=None if available else "no_cik", stale_eps=stale,
                        windows=[win] if win else [], percentile=pct)


PRICES = {"above": 130.0, "below": 70.0, "inside": 100.0}


def _v(*, status="PASS", direction="Bullish", horizon="Position", cell="ADOPTED", valuation=None,
       price_vs="inside", veto=False, hold=False, days=None, flags=(), score=80):
    return build_verdict(
        direction=direction, horizon=horizon, stock_status=status, stock_score=score, cell_state=cell,
        gate_flags=list(flags), earnings_veto=veto, earnings_hold=hold, earnings_days=days,
        valuation=valuation, price=PRICES[price_vs], stretched_percentile=P90)


# ------------------------------------------------------------------- setup lane

@pytest.mark.parametrize("direction,status,outcome", [
    ("Bullish", "PASS", "Buy now"), ("Bullish", "CAUTION", "Watch"), ("Bullish", "REJECT", "Avoid"),
    ("Bearish", "PASS", "Short now"), ("Bearish", "CAUTION", "Watch"), ("Bearish", "REJECT", "Avoid"),
])
def test_setup_lane_rows(direction, status, outcome):
    v = _v(direction=direction, status=status)
    assert v.outcome == outcome
    assert v.setup.outcome == outcome


@pytest.mark.parametrize("direction,cell,status,outcome", [
    ("Bullish", "UNVALIDATED", "PASS", "Watch"),
    ("Bearish", "BLOCKED_BEARISH", "PASS", "Watch"),
    ("Bullish", "UNVALIDATED", "CAUTION", "Watch"),
    ("Bullish", "UNVALIDATED", "REJECT", "Avoid"),     # the cap never turns Avoid into Watch
    ("Bearish", "BLOCKED_BEARISH", "REJECT", "Avoid"),
    ("Bullish", "ADOPTED", "PASS", "Buy now"),
])
def test_unvalidated_and_blocked_cells_give_at_most_watch(direction, cell, status, outcome):
    v = _v(direction=direction, cell=cell, status=status)
    assert v.outcome == outcome


def test_capped_cell_is_named_in_the_reason_line():
    v = _v(cell="UNVALIDATED", status="PASS")
    assert any("not validated" in r.lower() for r in v.reasons)


def test_only_the_setup_lane_can_say_avoid():
    # Worst case on both other lanes with a CAUTION setup: still Watch.
    v = _v(status="CAUTION", valuation=_val(richer=0.99), price_vs="above", veto=True, days=10)
    assert v.outcome == "Watch"


# -------------------------------------------------------------- valuation lane

@pytest.mark.parametrize("horizon", ["Position", "Quarterly", "SemiAnnual", "Annual"])
def test_stretched_valuation_lowers_buy_now_for_long_horizons(horizon):
    v = _v(horizon=horizon, valuation=_val(), price_vs="above")
    assert v.outcome == "Watch"
    assert v.valuation.state == "stretched" and v.valuation.lowers is True


@pytest.mark.parametrize("horizon", ["Position", "Quarterly", "SemiAnnual", "Annual"])
def test_stretched_valuation_lowers_short_now_for_long_horizons_bearish(horizon):
    v = _v(direction="Bearish", horizon=horizon, valuation=_val(), price_vs="below")
    assert v.outcome == "Watch" and v.valuation.lowers is True


def test_stretched_by_percentile_alone_lowers():
    v = _v(valuation=_val(richer=0.90), price_vs="inside")
    assert v.outcome == "Watch"
    v = _v(valuation=_val(richer=0.89), price_vs="inside")
    assert v.outcome == "Buy now"


def test_bearish_percentile_uses_cheaper_than():
    assert _v(direction="Bearish", valuation=_val(cheaper=0.95, richer=0.05)).outcome == "Watch"
    assert _v(direction="Bearish", valuation=_val(cheaper=0.10, richer=0.95)).outcome == "Short now"


def test_bullish_cheap_price_is_not_stretched():
    v = _v(valuation=_val(), price_vs="below")
    assert v.outcome == "Buy now" and v.valuation.state == "not_stretched"


def test_bullish_ignores_the_cheap_side_and_bearish_ignores_the_rich_side():
    assert _v(direction="Bearish", valuation=_val(), price_vs="above").outcome == "Short now"


@pytest.mark.parametrize("status,direction", [("CAUTION", "Bullish"), ("CAUTION", "Bearish")])
def test_valuation_never_moves_watch_to_avoid(status, direction):
    price_vs = "above" if direction == "Bullish" else "below"
    v = _v(status=status, direction=direction, valuation=_val(richer=1.0, cheaper=1.0), price_vs=price_vs)
    assert v.outcome == "Watch"


def test_valuation_never_raises():
    for status, expect in (("CAUTION", "Watch"), ("REJECT", "Avoid")):
        v = _v(status=status, valuation=_val(richer=0.0, cheaper=1.0), price_vs="below")
        assert v.outcome == expect


def test_swing_valuation_is_informational():
    v = _v(horizon="Swing", valuation=_val(), price_vs="above")
    assert v.outcome == "Buy now"
    assert v.valuation.state == "informational" and v.valuation.lowers is False
    assert v.valuation.stretched is True


def test_intraday_valuation_never_lowers_and_is_hidden():
    v = _v(horizon="Intraday", valuation=_val(), price_vs="above")
    assert v.outcome == "Buy now"
    assert v.valuation.state == "hidden" and v.valuation.lowers is False


@pytest.mark.parametrize("val", [
    None,
    _val(available=False, windows=False, percentile=False),
    _val(stale=True),
    _val(current=False, percentile=False),
    _val(windows=False, percentile=False),
])
def test_no_valuation_is_not_assessed_and_never_penalised(val):
    v = _v(valuation=val, price_vs="above")
    assert v.outcome == "Buy now"
    assert v.valuation.state == "not_assessed" and v.valuation.lowers is False
    assert v.valuation.reason
    assert any("valuation not assessed" in r.lower() for r in v.reasons)


def test_not_assessed_is_the_same_verdict_as_a_fair_valuation():
    assert _v(valuation=None).outcome == _v(valuation=_val()).outcome == "Buy now"


# ----------------------------------------------------------------- timing lane

@pytest.mark.parametrize("veto,hold", [(True, False), (False, True)])
def test_earnings_inside_window_lowers_buy_now(veto, hold):
    v = _v(veto=veto, hold=hold, days=20)
    assert v.outcome == "Watch" and v.timing.state == "inside_window" and v.timing.lowers is True


def test_earnings_inside_window_lowers_short_now():
    assert _v(direction="Bearish", hold=True, days=70).outcome == "Watch"


def test_earnings_outside_window_does_not_lower():
    v = _v(days=200)
    assert v.outcome == "Buy now" and v.timing.state == "clear" and v.timing.lowers is False


def test_unknown_earnings_date_is_no_downgrade_shown_as_unknown():
    v = _v(days=None)
    assert v.outcome == "Buy now"
    assert v.timing.state == "unknown" and v.timing.lowers is False


def test_timing_never_changes_watch_or_avoid():
    assert _v(status="CAUTION", veto=True, days=5).outcome == "Watch"
    assert _v(status="REJECT", veto=True, days=5).outcome == "Avoid"


def test_timing_never_raises():
    assert _v(status="CAUTION", days=300).outcome == "Watch"


# ------------------------------------------------------------- reason line etc

def test_reason_line_has_at_most_three_items_in_order_of_effect():
    v = _v(valuation=_val(), price_vs="above", veto=True, days=None, horizon="Position")
    assert len(v.reasons) == 3                      # earnings, valuation, then the setup basis
    assert v.outcome == "Watch"
    assert "earnings" in v.reasons[0].lower() and "valuation" in v.reasons[1].lower()
    # never more than three even when every note applies
    w = _v(status="CAUTION", valuation=None, days=None, cell="UNVALIDATED")
    assert len(w.reasons) <= 3


def test_reason_line_is_never_empty():
    assert _v().reasons
    assert _v(status="REJECT").reasons


def test_lowering_reasons_come_before_the_setup_basis():
    v = _v(veto=True, days=10)
    assert "earnings" in v.reasons[0].lower()


def test_held_back_lists_only_non_pass_gate_flags():
    flags = [GateFlag(gate="trend", status="PASS", detail="ok"),
             GateFlag(gate="earnings", status="CAUTION", detail="earnings in 40d is inside your 60d hold"),
             GateFlag(gate="liquidity", status="REJECT", detail="thin")]
    v = _v(status="CAUTION", flags=flags)
    assert [(h.gate, h.status) for h in v.held_back] == [("earnings", "CAUTION"), ("liquidity", "REJECT")]
    assert v.held_back[0].detail.startswith("earnings in 40d")
    assert _v(flags=flags[:1]).held_back == []


def test_entry_sentence_uses_phase_1_facts_only():
    v = _v(valuation=_val(), price_vs="above", score=77)
    s = v.entry_note
    assert "PASS" in s and "77" in s
    assert "120.00" in s and "100.00" in s            # rich and fair lines today
    assert "support and resistance" in s.lower() and "later" in s.lower()
    b = _v(direction="Bearish", valuation=_val(), price_vs="below").entry_note
    assert "80.00" in b                                # cheap line for a Bearish view


def test_entry_sentence_without_valuation_still_honest():
    s = _v(valuation=None).entry_note
    assert "no valuation line" in s.lower() and "later" in s.lower()


def test_maturity_and_reversal_risk_are_always_not_available():
    for kwargs in ({}, {"status": "REJECT"}, {"direction": "Bearish"}, {"valuation": _val()}):
        v = _v(**kwargs)
        for row in (v.maturity, v.reversal_risk):
            assert row.state == "not_available" and row.reason
            assert set(row.model_dump()) == {"state", "reason"}   # no value field can ever appear


def test_carries_the_scoring_version():
    from app.scoring.stock_scorer import SCORING_VERSION
    assert _v().scoring_version == SCORING_VERSION and SCORING_VERSION


def test_unknown_horizon_never_lowers():
    v = _v(horizon="Weird", valuation=_val(), price_vs="above")
    assert v.outcome == "Buy now" and v.valuation.lowers is False


# ------------------------------------------------------------------ the endpoint

from tests.test_stock_scan_earnings_veto import _in, _post, client, lookups  # noqa: E402,F401
from tests.test_analyze_earnings_sections import _no_sec  # noqa: E402,F401


def test_endpoint_has_a_verdict_and_leaves_score_status_and_flags_alone(client, lookups):
    data, _ = _post(client, "analyze-stock", hold_max_days=60)
    assert data["verdict"]["outcome"] == "Buy now"
    assert data["stock_score"] == 75 and data["stock_status"] == "PASS"
    assert data["gate_flags"] == []
    assert data["verdict"]["maturity"] == {"state": "not_available", "reason": data["verdict"]["maturity"]["reason"]}


def test_endpoint_earnings_inside_window_gives_watch_and_leaves_status(client, lookups):
    _, state = lookups
    state["answer"] = _in(40)
    data, _ = _post(client, "analyze-stock", hold_max_days=60)
    assert data["stock_status"] == "CAUTION" and data["stock_score"] == 75
    assert data["verdict"]["outcome"] == "Watch"
    assert [h["gate"] for h in data["verdict"]["held_back"]] == ["earnings"]


def test_endpoint_unknown_earnings_is_unknown_not_lowered(client, lookups):
    _, state = lookups
    state["answer"] = None
    data, _ = _post(client, "analyze-stock")
    assert data["verdict"]["timing"]["state"] == "unknown"
    assert data["verdict"]["outcome"] == "Buy now"
