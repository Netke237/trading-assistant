"""T2-C: the pooled per-cell gate on the stock scan, the Analysis/Step 6-7 re-evaluation and the
persisted candidate. The cell verdict decides PASS eligibility; the per-symbol confidence check
shrinks to an enough-data check. Fixture-driven: no real J1 result is used (plan 2.3, 2.4, Q1-Q6).
"""
from __future__ import annotations

import pytest

from app.routers import stock_scan as ss
from app.services import cell_grant as cg
from app.services import horizon_verdicts as hv
from app.services import stock_cell_gate as gate
from app.services.unvalidated import BEARISH_UNVALIDATED_MESSAGE
from tests.test_horizon_verdicts import CELL, adopt, edit, template, world  # noqa: F401 (fixtures)
from tests.test_scan_bearish_unvalidated import stock_client  # noqa: F401 (fixture)

pytestmark = pytest.mark.real_cell_gate

POSITION_CELL = ("pullback_ema", "Bullish", "Position")        # fails the bar in the fixture run
MISSING_CELL = ("pullback_ema", "Bullish", "Annual")            # no row in the fixture run


# ── the missing / stale evidence matrix, built from real fixture verdict files ──

def _no_file(w):
    (w / hv.VERDICTS_RELPATH).unlink()
    return CELL


def _corrupt(w):
    (w / hv.VERDICTS_RELPATH).write_text("::: not [valid yaml", encoding="utf-8")
    return CELL


def _stale(w):
    edit(w, "app/helpers/util.py", "return 1", "return 2")
    return CELL


def _adopted(w):
    adopt(w)
    return CELL


def _adopted_then_stale(w):
    adopt(w)
    edit(w, "app/helpers/util.py", "return 1", "return 2")
    return CELL


# name -> (builder, expected (state, reason))
MATRIX = {
    "no_file": (_no_file, (hv.UNVALIDATED, hv.NO_EVIDENCE)),
    "corrupt_file": (_corrupt, (hv.UNVALIDATED, hv.NO_EVIDENCE)),
    "cell_missing": (lambda w: MISSING_CELL, (hv.UNVALIDATED, hv.NO_EVIDENCE)),
    "cell_stale": (_stale, (hv.UNVALIDATED, hv.STALE_EVIDENCE)),
    "fails_bar": (lambda w: POSITION_CELL, (hv.UNVALIDATED, hv.FAILS_BAR)),
    "passes_not_adopted": (lambda w: CELL, (hv.UNVALIDATED, hv.PASSES_NOT_ADOPTED)),
    "adopted": (_adopted, (hv.ADOPTED, None)),
    "adopted_then_stale": (_adopted_then_stale, (hv.UNVALIDATED, hv.STALE_EVIDENCE)),
}


@pytest.fixture(params=sorted(MATRIX))
def scenario(request, world):
    build, expected = MATRIX[request.param]
    cell = build(world)
    verdict = hv.cell_verdict(*cell, root=world)
    assert (verdict.state, verdict.reason) == expected          # the fixture builds the state it names
    return request.param, verdict, world


def serve_verdict(monkeypatch, verdict, calls=None):
    def fake(strategy, direction, horizon, **kw):
        if calls is not None:
            calls.append((strategy, direction, horizon))
        return verdict
    monkeypatch.setattr(gate, "verdict_for", fake)


def post(client, endpoint, direction="Bullish", **extra):
    body = {"direction": direction, "horizon": "Swing", "strategy": "pullback_ema", "params_horizon": "Swing", **extra}
    body.update({"universe": ["TEST"], "symbols": ["TEST"]} if endpoint == "stock-scan" else {"symbol": "TEST"})
    response = client.post(f"/api/{endpoint}", json=body)
    assert response.status_code == 200, response.text
    data = response.json()
    if endpoint == "stock-scan":
        assert len(data["candidates"]) == 1, data["rejected"]
        return data["candidates"][0]
    return data


def unvalidated_flags(card):
    return [g for g in card["gate_flags"] if g["gate"] == "unvalidated"]


# ── the policy itself ────────────────────────────────────────────────────────

def test_policy_caps_pass_for_every_non_adopted_state_and_never_lowers_a_reject(scenario):
    name, verdict, _ = scenario
    for status in ("PASS", "CAUTION", "REJECT"):
        out, flags = gate.apply_cell_policy(status, verdict, profile_overridden=False)
        if verdict.state == hv.ADOPTED:
            assert (out, flags) == (status, [])
        else:
            assert out == ("CAUTION" if status == "PASS" else status)
            assert [f["gate"] for f in flags] == ["unvalidated"] and flags[0]["status"] == "CAUTION"
            assert flags[0]["detail"]


def test_policy_bearish_keeps_the_existing_message_and_override_caps_an_adopted_pass():
    out, flags = gate.apply_cell_policy("PASS", hv.CellVerdict(hv.BLOCKED_BEARISH, hv.BEARISH_BLOCKED), False)
    assert out == "CAUTION"
    assert flags == [{"gate": "unvalidated", "status": "CAUTION", "detail": BEARISH_UNVALIDATED_MESSAGE}]
    adopted = hv.CellVerdict(hv.ADOPTED, None)
    out, flags = gate.apply_cell_policy("PASS", adopted, profile_overridden=True)
    assert out == "CAUTION" and [f["gate"] for f in flags] == ["profile_overridden"]
    assert gate.apply_cell_policy("REJECT", adopted, True)[0] == "REJECT"
    assert gate.apply_cell_policy("CAUTION", adopted, True)[0] == "CAUTION"


def test_policy_text_names_the_reason():
    seen = set()
    for reason in (hv.NO_EVIDENCE, hv.STALE_EVIDENCE, hv.FAILS_BAR, hv.PASSES_NOT_ADOPTED, hv.RESEARCH_ONLY,
                   hv.PARAMS_MISMATCH):
        detail = gate.apply_cell_policy("PASS", hv.CellVerdict(hv.UNVALIDATED, reason), False)[1][0]["detail"]
        assert detail not in seen
        seen.add(detail)


def test_verdict_for_without_a_tuned_horizon_or_with_a_broken_file_is_unvalidated(tmp_path):
    none_horizon = gate.verdict_for("pullback_ema", "Bullish", None)
    assert (none_horizon.state, none_horizon.reason) == (hv.UNVALIDATED, hv.NO_EVIDENCE)
    bad = tmp_path / "v.yaml"
    bad.write_text("{{{ nope", encoding="utf-8")
    broken = gate.verdict_for("pullback_ema", "Bullish", "Swing", verdicts_path=bad)
    assert (broken.state, broken.reason) == (hv.UNVALIDATED, hv.NO_EVIDENCE)
    assert gate.verdict_for("pullback_ema", "Bearish", "Swing").state == hv.BLOCKED_BEARISH


# ── scan, Analysis (the Step 6/7 re-evaluation) and the persisted candidate ──

@pytest.mark.parametrize("endpoint", ["stock-scan", "analyze-stock"])
def test_matrix_on_scan_and_analysis(scenario, stock_client, monkeypatch, endpoint):
    name, verdict, world = scenario
    calls: list = []
    serve_verdict(monkeypatch, verdict, calls)
    card = post(stock_client, endpoint)
    assert calls and set(calls) == {("pullback_ema", "Bullish", "Swing")}      # one cell: strategy x dir x horizon
    shown = card["cell_verdict"]
    assert (shown["state"], shown["reason"]) == (verdict.state, verdict.reason)
    assert shown["failed_criteria"] == list(verdict.failed_criteria)
    assert set(shown) == {"state", "reason", "failed_criteria", "evidence_ref", "adopted_at"}
    if verdict.state == hv.ADOPTED:
        assert card["stock_status"] == "PASS" and not unvalidated_flags(card)
        assert cg.verify_cell_grant(card["cell_grant"], "TEST", root=world).ok
    else:
        assert card["stock_status"] == "CAUTION"                               # visible, listed, never PASS
        assert len(unvalidated_flags(card)) == 1
        assert card["cell_grant"] is None
    assert card["profile_overridden"] is False


def test_step6_and_step7_read_the_same_verdict_as_the_scan(scenario, stock_client, monkeypatch):
    """Steps 6 and 7 render the persisted scan candidate: GET /stock-scan/last must carry the
    scan's own verdict, grant and flags unchanged (one verdict, three screens)."""
    name, verdict, _ = scenario
    serve_verdict(monkeypatch, verdict)
    card = post(stock_client, "stock-scan")
    last = stock_client.get("/api/stock-scan/last")
    assert last.status_code == 200
    stored = last.json()["candidates"][0]
    for key in ("cell_verdict", "cell_grant", "profile_overridden", "stock_status", "gate_flags"):
        assert stored[key] == card[key], key


def test_corrupt_verdict_file_never_crashes_a_scan(stock_client, monkeypatch, tmp_path):
    bad = tmp_path / "v.yaml"
    bad.write_text("]]] not yaml", encoding="utf-8")
    real = hv.cell_verdict
    monkeypatch.setattr(hv, "cell_verdict", lambda *a, **k: real(*a, verdicts_path=bad, **{
        key: value for key, value in k.items() if key != "verdicts_path"}))
    for endpoint in ("stock-scan", "analyze-stock"):
        card = post(stock_client, endpoint)
        assert card["stock_status"] == "CAUTION"
        assert card["cell_verdict"]["reason"] == hv.NO_EVIDENCE and card["cell_grant"] is None


def test_bearish_is_blocked_with_the_existing_message_on_both_surfaces(stock_client):
    for endpoint in ("stock-scan", "analyze-stock"):
        card = post(stock_client, endpoint, "Bearish")
        assert card["cell_verdict"]["state"] == hv.BLOCKED_BEARISH and card["cell_grant"] is None
        assert card["stock_status"] == "CAUTION"
        assert card["gate_flags"] == [{"gate": "unvalidated", "status": "CAUTION", "detail": BEARISH_UNVALIDATED_MESSAGE}]


def test_no_tuned_horizon_means_no_evidence_not_a_pass(stock_client):
    body = {"direction": "Bullish", "horizon": "Swing", "strategy": "pullback_ema",
            "universe": ["TEST"], "symbols": ["TEST"]}                  # no params_horizon, no hold
    card = stock_client.post("/api/stock-scan", json=body).json()["candidates"][0]
    assert card["cell_verdict"]["reason"] == hv.NO_EVIDENCE and card["stock_status"] == "CAUTION"


# ── profile override (Q3) ────────────────────────────────────────────────────

def test_override_of_a_profile_value_caps_an_adopted_pass(stock_client, monkeypatch):
    serve_verdict(monkeypatch, hv.CellVerdict(hv.ADOPTED, None, evidence_ref={
        "evidence_sha256": "a" * 64, "params_hash": "b" * 64, "report_path": "r", "report_sha256": "c" * 64,
        "code_commit": "d" * 40}))
    plain = post(stock_client, "stock-scan")
    assert plain["profile_overridden"] is False and plain["stock_status"] == "PASS"
    monkeypatch.setattr(ss, "get_profile", lambda s, d, h: ({"tolerance": 0.05, "ema_period": 21}, "tuned"))
    same = post(stock_client, "stock-scan", pullback_tolerance_pct=0.05)           # equals the profile value
    assert same["profile_overridden"] is False and same["stock_status"] == "PASS"
    for endpoint in ("stock-scan", "analyze-stock"):
        card = post(stock_client, endpoint, pullback_tolerance_pct=0.11)              # differs from the profile
        assert card["profile_overridden"] is True
        assert card["cell_verdict"]["state"] == hv.ADOPTED                              # the cell itself is unchanged
        assert card["stock_status"] == "CAUTION"
        assert [g["gate"] for g in card["gate_flags"] if g["gate"] == "profile_overridden"] == ["profile_overridden"]


# ── per-symbol confidence is an enough-data check; thresholds are an optional filter ──

def test_confidence_value_alone_never_changes_the_verdict(stock_client, monkeypatch):
    serve_verdict(monkeypatch, hv.CellVerdict(hv.ADOPTED, None, evidence_ref={
        "evidence_sha256": "a" * 64, "params_hash": "b" * 64, "report_path": "r", "report_sha256": "c" * 64,
        "code_commit": "d" * 40}))
    for confidence in (3, 40, 95):
        monkeypatch.setattr(ss, "get_cached", lambda *a, c=confidence: {"confidence": c, "sample_size": 50})
        for endpoint in ("stock-scan", "analyze-stock"):
            card = post(stock_client, endpoint)                                       # no thresholds sent
            assert card["stock_status"] == "PASS" and card["confidence"] == confidence
            assert not [g for g in card["gate_flags"] if g["gate"] == "confidence"]


def test_not_enough_data_is_always_on_and_caps_at_caution(stock_client, monkeypatch):
    serve_verdict(monkeypatch, hv.CellVerdict(hv.ADOPTED, None, evidence_ref={
        "evidence_sha256": "a" * 64, "params_hash": "b" * 64, "report_path": "r", "report_sha256": "c" * 64,
        "code_commit": "d" * 40}))
    monkeypatch.setattr(ss, "get_cached", lambda *a: {"confidence": None, "sample_size": 3})
    for endpoint in ("stock-scan", "analyze-stock"):
        card = post(stock_client, endpoint)
        assert card["confidence"] is None and card["stock_status"] == "CAUTION"


def test_confidence_thresholds_still_filter_when_explicitly_set(stock_client, monkeypatch):
    serve_verdict(monkeypatch, hv.CellVerdict(hv.ADOPTED, None, evidence_ref={
        "evidence_sha256": "a" * 64, "params_hash": "b" * 64, "report_path": "r", "report_sha256": "c" * 64,
        "code_commit": "d" * 40}))
    monkeypatch.setattr(ss, "get_cached", lambda *a: {"confidence": 40, "sample_size": 50})
    caution = post(stock_client, "stock-scan", confidence_caution_below=50.0)
    assert caution["stock_status"] == "CAUTION"
    response = stock_client.post("/api/stock-scan", json={
        "direction": "Bullish", "horizon": "Swing", "strategy": "pullback_ema", "params_horizon": "Swing",
        "universe": ["TEST"], "symbols": ["TEST"], "confidence_reject_below": 45.0})
    assert response.json()["candidates"] == [] and "confidence gate REJECT" in response.json()["rejected"][0]["reason"]


# ── Pre-Breakout / Fib cells are research only ───────────────────────────────

def test_prebreakout_and_fib_cells_are_always_research_only():
    for strategy in ("breakout_setup", "fibonacci_pullback"):
        v = gate.verdict_for(strategy, "Bullish", "Swing")
        assert (v.state, v.reason) == (hv.UNVALIDATED, hv.RESEARCH_ONLY)
        assert gate.apply_cell_policy("PASS", v, False)[0] == "CAUTION"
        assert cg.mint_cell_grant("AAPL", strategy, "Bullish", "Swing", v) is None
