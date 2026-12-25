"""The backend half of the horizon contract (#938 T2): the optional, versioned
``horizon_settings`` request block. The known answers are the golden shared with
Jest (``fixtures/horizon_contract_cases.json``)."""
from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from app.schemas import ScanRequest
from app.schemas.stock_scan import StockScanRequest, StockScanResult

_BACKEND = Path(__file__).resolve().parents[1]
_PRESETS_TS = _BACKEND.parent / "frontend" / "lib" / "horizonPresets.ts"
_CASES = json.loads(
    (Path(__file__).parent / "fixtures" / "horizon_contract_cases.json").read_text(encoding="utf-8"))


def _by_name(rows):
    return pytest.mark.parametrize("case", rows, ids=[r["name"] for r in rows])


def _wire(name: str) -> dict:
    return deepcopy(next(c["wire"] for c in _CASES["valid"] if c["name"] == name))


def _options_body(wire: dict, *, block: bool = True) -> dict:
    """An options request whose legacy fields repeat ``wire``."""
    body = {"universe": ["AAPL"], "direction": "Bullish",
            "horizon": wire["horizon"], "horizon_preset": wire["horizon_preset"],
            "hold_min_days": wire["hold_min_days"], "hold_max_days": wire["hold_max_days"]}
    if block:
        body["horizon_settings"] = deepcopy(wire)
    return body


def _stock_body(wire: dict, *, block: bool = True) -> dict:
    """A stocks request whose legacy fields repeat ``wire``."""
    body = {"universe": ["AAPL"], "direction": "Bullish", "strategy": "pullback_ema",
            "horizon": wire["horizon"], "hold_max_days": wire["hold_max_days"]}
    if wire["params_horizon"] is not None:
        body["params_horizon"] = wire["params_horizon"]
    if block:
        body["horizon_settings"] = deepcopy(wire)
    return body


_BOTH = [(ScanRequest, _options_body), (StockScanRequest, _stock_body)]


@_by_name(_CASES["valid"])
def test_every_golden_case_validates_on_both_requests(case):
    for model, body in _BOTH:
        req = model.model_validate(body(case["wire"]))
        assert req.horizon_settings.model_dump() == case["wire"]


def test_semiannual_keeps_its_identity_and_scores_position():
    wire = _wire("SemiAnnual")
    for model, body in _BOTH:
        block = model.model_validate(body(wire)).horizon_settings
        assert (block.horizon_preset, block.horizon, block.params_horizon) == (
            "SemiAnnual", "Position", "SemiAnnual")
    # Collapsing the identity to the scoring bucket is refused.
    for collapsed in ({"horizon_preset": "Position"}, {"params_horizon": "Position"}):
        for model, body in _BOTH:
            with pytest.raises(ValidationError):
                model.model_validate(body({**wire, **collapsed}))


_LEGACY_OPTIONS = [
    {"universe": ["AAPL"], "direction": "Bullish", "horizon": "Swing"},
    {"universe": ["AAPL"], "direction": "Bearish", "horizon": "Position",
     "horizon_preset": "Weekly", "hold_max_days": 5},
    {"universe": ["AAPL"], "direction": "Bullish", "horizon": "Intraday",
     "horizon_preset": "Swing", "hold_min_days": 5, "hold_max_days": 15},
]
_LEGACY_STOCKS = [
    {"universe": ["AAPL"], "direction": "Bullish", "horizon": "Swing", "strategy": "pullback_ema"},
    {"universe": ["AAPL"], "direction": "Bearish", "horizon": "Position",
     "strategy": "ma_crossover", "hold_max_days": 185, "params_horizon": "Swing"},
]


def test_requests_without_the_block_are_unchanged():
    from app.routers import stock_scan
    from app.services.horizon_profiles import hold_for_backtest

    for model, bodies in ((ScanRequest, _LEGACY_OPTIONS), (StockScanRequest, _LEGACY_STOCKS)):
        for body in bodies:
            req = model.model_validate(deepcopy(body))
            assert req.model_dump()["horizon_settings"] is None
            # ScanRequest has always seeded the absolute IV cut-off.
            seeded = {"iv_abs_threshold": 50.0} if model is ScanRequest else {}
            assert req.model_dump(exclude_unset=True) == {**body, **seeded}

    def readings(req):
        return (stock_scan._params_horizon(req),
                hold_for_backtest(req.horizon, req.strategy, req.hold_max_days),
                stock_scan._resolve_stock_veto_days(req))

    for case in _CASES["valid"]:
        for model, body in _BOTH:
            with_block = model.model_validate(body(case["wire"]))
            without = model.model_validate(body(case["wire"], block=False))
            assert with_block.model_dump(exclude={"horizon_settings"}) == \
                without.model_dump(exclude={"horizon_settings"})
            if model is StockScanRequest:
                assert readings(with_block) == readings(without)


def test_block_and_legacy_fields_must_agree():
    wire = _wire("Custom 60-185")
    mismatches = [
        (ScanRequest, _options_body, {"horizon": "Swing"}),
        (ScanRequest, _options_body, {"horizon_preset": "Annual"}),
        (ScanRequest, _options_body, {"horizon_preset": None}),
        (ScanRequest, _options_body, {"hold_min_days": 59}),
        (ScanRequest, _options_body, {"hold_max_days": 184}),
        (ScanRequest, _options_body, {"hold_min_days": None}),
        (ScanRequest, _options_body, {"hold_max_days": None}),
        (StockScanRequest, _stock_body, {"horizon": "Swing"}),
        (StockScanRequest, _stock_body, {"hold_max_days": 184}),
        (StockScanRequest, _stock_body, {"hold_max_days": None}),
        (StockScanRequest, _stock_body, {"params_horizon": "Swing"}),
        (StockScanRequest, _stock_body, {"params_horizon": None}),
    ]
    for model, body, change in mismatches:
        with pytest.raises(ValidationError, match="horizon_settings"):
            model.model_validate({**body(wire), **change})
    # A block with no tuned horizon beside a request that names one.
    with pytest.raises(ValidationError, match="horizon_settings"):
        StockScanRequest.model_validate(
            {**_stock_body(_wire("Intraday")), "params_horizon": "Swing"})


@pytest.mark.parametrize("engine", ["Enhanced", "Comparison"])
def test_pending_engines_are_refused(engine):
    wire = {**_wire("Swing"), "engine_settings": {"version": 1, "engine": engine}}
    for model, body in _BOTH:
        with pytest.raises(ValidationError, match=f"engine '{engine}' is pending: only Classic can run"):
            model.model_validate(body(wire))


def _refused_blocks():
    rows = _CASES["invalid"] + _CASES["invalid_wire"]
    swing = _wire("Swing")
    rows.append({"name": "extra key in engine settings", "wire": {
        **swing, "engine_settings": {**swing["engine_settings"], "unexpected": True}}})
    return rows


@_by_name(_refused_blocks())
def test_unknown_versions_and_extra_keys_are_refused(case):
    """Every block the golden calls invalid, the block's own fault alone."""
    from app.schemas.scan import HorizonSettings

    with pytest.raises(ValidationError):
        HorizonSettings.model_validate(case["wire"])
    for model, body in _BOTH:
        with pytest.raises(ValidationError):
            model.model_validate(body(case["wire"]))


@pytest.mark.parametrize("name, change", [
    ("Swing", {"horizon": "Position"}),
    ("Swing", {"params_horizon": None}),
    ("Swing", {"hold_min_days": 6}),
    ("Custom 60-185", {"horizon": "Swing"}),
    ("Custom 60-185", {"params_horizon": "SemiAnnual"}),
    ("Custom 60-185", {"hold_max_days": 3651}),
])
def test_a_block_that_contradicts_itself_is_refused(name, change):
    """The legacy fields repeat the block, so only the block can be at fault."""
    for model, body in _BOTH:
        with pytest.raises(ValidationError):
            model.model_validate(body({**_wire(name), **change}))


def test_the_block_is_frozen():
    for model, body in _BOTH:
        block = model.model_validate(body(_wire("Swing"))).horizon_settings
        with pytest.raises(ValidationError, match="frozen"):
            block.hold_max_days = 16
        with pytest.raises(ValidationError, match="frozen"):
            block.engine_settings.engine = "Enhanced"


def test_intraday_never_gets_a_tuned_params_horizon():
    from app.services.horizon_profiles import TUNED_HORIZONS

    assert "Intraday" not in TUNED_HORIZONS
    for name in ("Intraday", "Custom 0-4"):
        wire = {**_wire(name), "params_horizon": "Swing"}
        for model, body in _BOTH:
            with pytest.raises(ValidationError, match="params_horizon"):
                model.model_validate(body(wire))
    # A legacy body keeps its explicit params_horizon.
    legacy = StockScanRequest.model_validate(
        {**_stock_body(_wire("Intraday"), block=False), "params_horizon": "Swing"})
    assert (legacy.params_horizon, legacy.horizon_settings) == ("Swing", None)


def test_preset_ranges_match_frontend():
    """The backend mirror of HORIZON_PRESETS and scoringHorizonForHold."""
    from app.services.horizon_profiles import (
        PRESET_HOLD_RANGES, PRESET_SCORING_HORIZON, scoring_horizon_for_hold,
    )

    text = _PRESETS_TS.read_text(encoding="utf-8")
    rows = {
        m["key"]: m for m in re.finditer(
            r"key:\s*'(?P<key>\w+)'[^}]*?holdMin:\s*(?P<lo>\d+)[^}]*?holdMax:\s*(?P<hi>\d+)"
            r"[^}]*?scoringHorizon:\s*'(?P<scoring>\w+)'", text)
        if m["key"] != "Custom"
    }
    assert {k: (int(m["lo"]), int(m["hi"])) for k, m in rows.items()} == PRESET_HOLD_RANGES
    assert {k: m["scoring"] for k, m in rows.items()} == PRESET_SCORING_HORIZON
    body = text.split("export function scoringHorizonForHold", 1)[1].split("\n}", 1)[0]
    intraday, swing = (int(x) for x in re.findall(r"holdMax <= (\d+)", body))
    assert [scoring_horizon_for_hold(d) for d in (intraday, intraday + 1, swing, swing + 1)] == \
        ["Intraday", "Swing", "Swing", "Position"]


def test_classic_reads_no_new_field():
    """No scorer or router names the block; only the schemas and their mirror do."""
    found = {
        p.relative_to(_BACKEND / "app").as_posix()
        for p in (_BACKEND / "app").rglob("*.py")
        if "horizon_settings" in p.read_text(encoding="utf-8")
    }
    allowed = {"schemas/__init__.py", "schemas/stock_scan.py", "schemas/scan.py",
               "services/horizon_profiles.py"}
    assert {"schemas/__init__.py", "schemas/stock_scan.py"} <= found <= allowed


@pytest.mark.parametrize("engine, status", [("Classic", 200), ("Enhanced", 422)])
def test_stock_scan_endpoint_refuses_a_pending_engine(client, monkeypatch, engine, status):
    from app.routers import stock_scan

    for name in ("_last_stock_request", "_last_stock_result", "_last_stock_status",
                 "_last_stock_updated_at", "_completed_scan_id"):
        monkeypatch.setattr(stock_scan, name, getattr(stock_scan, name))
    core = AsyncMock(return_value=StockScanResult(
        scan_id="x", timestamp="2026-01-01T00:00:00Z", candidates=[], rejected=[]))
    monkeypatch.setattr(stock_scan, "_execute_stock_scan_core", core)

    async def reported(req, *, callback, **kwargs):
        return await callback()

    monkeypatch.setattr(stock_scan, "run_reported_scan", reported)
    client.app.include_router(stock_scan.router)
    wire = {**_wire("Swing"), "engine_settings": {"version": 1, "engine": engine}}

    response = client.post("/api/stock-scan", json=_stock_body(wire))

    assert response.status_code == status
    assert core.await_count == (1 if status == 200 else 0)


@pytest.mark.asyncio
async def test_last_stock_request_round_trip_keeps_the_block(monkeypatch):
    from app.routers import stock_scan
    from tests.conftest import _TestSession

    for name in ("_last_stock_request", "_last_stock_result", "_last_stock_status",
                 "_last_stock_updated_at"):
        monkeypatch.setattr(stock_scan, name, getattr(stock_scan, name))
    monkeypatch.setattr(stock_scan, "AsyncSessionLocal", _TestSession)

    wire = _wire("SemiAnnual")
    for body, block in ((_stock_body(wire), wire), (_stock_body(wire, block=False), None)):
        req = StockScanRequest.model_validate(body)
        async with _TestSession() as db:
            await stock_scan._upsert_stock_session(db, req, None)
        stock_scan._last_stock_request = None
        await stock_scan.restore_stock_from_db()
        restored = stock_scan._last_stock_request
        assert restored == req
        assert restored.model_dump()["horizon_settings"] == block


def test_saved_report_request_keeps_the_block():
    from app.services.scan_report_lifecycle import project

    for name in ("SemiAnnual", "Intraday"):
        for engine in ("Classic", "Enhanced", "Comparison"):
            request = _options_body(
                {**_wire(name), "engine_settings": {"version": 1, "engine": engine}})
            unavailable: list[str] = []
            assert project(request, unavailable=unavailable) == request
            assert unavailable == []
    assert project({"engine": "something else"}) == {"engine_unavailable": True}
