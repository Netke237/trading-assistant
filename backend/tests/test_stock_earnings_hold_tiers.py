"""EARNINGS-HOLD-TIERS E2: the stocks path splits the earnings gate for holds >= 90d.

Red (`earnings_veto`) is `0 <= d < veto_days`; yellow (`earnings_hold`) is
`veto_days <= d < hold_caution_days`. Both cap the status at CAUTION and add an
`earnings` gate flag. A hold under 90d keeps veto_days = max(reject, hold) and
has no yellow band. Position horizon: reject_days 30.
"""
from __future__ import annotations

import pytest

from app.routers import stock_scan as ss
from app.schemas.stock_scan import PositionCardOut, StockAnalysisOut, StockScanResult
from app.scoring.stock_scorer import RuleResult, StockScoreCard
from tests.test_stock_scan_earnings_veto import (  # noqa: F401 -- client/lookups are fixtures
    ENDPOINTS, _earnings_flags, _in, _post, client, lookups,
)


def _red(days: int, veto: int) -> dict:
    # Position reject_days is 30: inside it the sentence names it, else the hold.
    window = "the 30d reject window" if days < 30 else f"your {veto}d hold"
    return {"gate": "earnings", "status": "CAUTION",
            "detail": f"earnings in {days}d is inside {window}"}


def _yellow(days: int) -> dict:
    return {"gate": "earnings", "status": "CAUTION",
            "detail": f"holding through earnings (in {days}d)"}


@pytest.mark.parametrize("endpoint", ENDPOINTS)
@pytest.mark.parametrize("days,status,veto,hold,flags", [
    (10, "CAUTION", True, False, [_red(10, 60)]),
    (40, "CAUTION", True, False, [_red(40, 60)]),
    (59, "CAUTION", True, False, [_red(59, 60)]),
    (60, "PASS", False, False, []),
])
def test_hold_60_has_no_yellow_band(client, lookups, endpoint, days, status, veto, hold, flags):
    _, state = lookups
    state["answer"] = _in(days)
    card, data = _post(client, endpoint, hold_max_days=60)
    assert card["stock_status"] == status
    assert card["earnings_veto"] is veto
    assert card["earnings_hold"] is hold
    assert _earnings_flags(card) == flags
    if endpoint == "stock-scan":
        assert (data["veto_days"], data["hold_caution_days"], data["reject_days"]) == (60, None, 30)


@pytest.mark.parametrize("endpoint", ENDPOINTS)
@pytest.mark.parametrize("days,status,veto,hold,flags", [
    (0, "CAUTION", True, False, [_red(0, 30)]),
    (29, "CAUTION", True, False, [_red(29, 30)]),
    (30, "CAUTION", False, True, [_yellow(30)]),
    (63, "CAUTION", False, True, [_yellow(63)]),
    (104, "CAUTION", False, True, [_yellow(104)]),
    (105, "PASS", False, False, []),
    (200, "PASS", False, False, []),
])
def test_hold_105_splits_red_and_yellow(client, lookups, endpoint, days, status, veto, hold, flags):
    _, state = lookups
    state["answer"] = _in(days)
    card, data = _post(client, endpoint, hold_max_days=105)
    assert card["stock_status"] == status
    assert card["earnings_veto"] is veto
    assert card["earnings_hold"] is hold
    assert card["earnings_days"] == days
    assert _earnings_flags(card) == flags
    assert card["stock_score"] == 75
    if endpoint == "stock-scan":
        assert (data["veto_days"], data["hold_caution_days"], data["reject_days"]) == (30, 105, 30)


@pytest.mark.parametrize("days,veto,hold", [(5, True, False), (63, False, True)])
def test_the_reject_override_moves_the_boundary(client, lookups, days, veto, hold):
    _, state = lookups
    state["answer"] = _in(days)
    card, data = _post(client, "stock-scan", hold_max_days=105,
                       overrides={"event_reject_days": 7})
    assert (card["earnings_veto"], card["earnings_hold"]) == (veto, hold)
    assert (data["veto_days"], data["hold_caution_days"], data["reject_days"]) == (7, 105, 7)


@pytest.mark.parametrize("days", [10, 63, 105])
def test_analysis_equals_the_scans_card(client, lookups, days):
    _, state = lookups
    state["answer"] = _in(days)
    scanned, _ = _post(client, "stock-scan", hold_max_days=105)
    analysed, _ = _post(client, "analyze-stock", hold_max_days=105)
    for key in ("stock_status", "stock_score", "earnings_days", "earnings_veto", "earnings_hold"):
        assert analysed[key] == scanned[key], key
    assert _earnings_flags(analysed) == _earnings_flags(scanned)


@pytest.mark.parametrize("endpoint", ENDPOINTS)
def test_unknown_earnings_is_neither_zone_on_a_long_hold(client, lookups, endpoint):
    _, state = lookups
    state["answer"] = None
    card, _ = _post(client, endpoint, hold_max_days=105)
    assert card["stock_status"] == "PASS"
    assert (card["earnings_veto"], card["earnings_hold"]) == (False, False)
    assert _earnings_flags(card) == []


def test_yellow_never_lifts_a_reject(client, lookups, monkeypatch):
    _, state = lookups
    state["answer"] = _in(63)
    monkeypatch.setattr(ss, "score_stock", lambda **kw: StockScoreCard(
        kw["symbol"], kw["direction"], kw["horizon"], 20, "REJECT",
        [RuleResult("trend", "REJECT", 20, {})]))
    card, _ = _post(client, "analyze-stock", hold_max_days=105)
    assert card["stock_status"] == "REJECT"
    assert card["earnings_hold"] is True


def test_saved_results_without_the_new_fields_read_as_not_hold(client, lookups):
    _, state = lookups
    state["answer"] = _in(63)
    _, data = _post(client, "stock-scan", hold_max_days=105)
    del data["hold_caution_days"], data["reject_days"], data["candidates"][0]["earnings_hold"]
    saved = StockScanResult.model_validate(data)
    assert saved.candidates[0].earnings_hold is False
    assert saved.hold_caution_days is None
    assert saved.reject_days is None
    assert PositionCardOut.model_fields["earnings_hold"].default is False
    assert StockAnalysisOut.model_fields["earnings_hold"].default is False
