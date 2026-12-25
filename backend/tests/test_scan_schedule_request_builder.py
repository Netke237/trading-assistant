"""MOBILE-P2-SCAN-JOBS T2: characterization of how a schedule entry becomes a
scan request, then the extracted shared builder (used by the scheduler and,
later, the phone job runner).

Section 1 drives `_run_scheduled_entry` and passed on the code before the
extraction; section 2 pins the extracted function directly."""
from __future__ import annotations

from copy import deepcopy
from unittest.mock import AsyncMock

import pytest

from app.services.scan_schedule_store import ScanScheduleStore, list_scheduled_scan_runs
from tests.test_scan_schedule import _options_entry_body

_STOCK_REQ = {"universe": ["AAPL"], "direction": "Bullish", "horizon": "Swing",
              "strategy": "pullback_ema"}


def _stocks_entry(entry_id: str, **req) -> dict:
    return dict(id=entry_id, **_options_entry_body(
        mode="stocks", resolved_request={**_STOCK_REQ, **req}))


def _options_entry(entry_id: str, **req) -> dict:
    return dict(id=entry_id, **_options_entry_body(resolved_request={
        "universe": ["AAPL"], "direction": "Bullish", "horizon": "Swing", **req}))


async def _run(monkeypatch, tmp_path, entry):
    """Run the scheduler on `entry` with both cores and reporting stubbed;
    returns (options_core, stock_core, error_notifier, runs)."""
    from app.services import scan_schedule_scheduler as sss
    from tests.conftest import _TestSession
    import app.database as dbmod
    import app.routers.scan as scan
    import app.routers.stock_scan as stock_scan
    from app.schemas import ScanResult
    from app.schemas.stock_scan import StockScanResult

    store = ScanScheduleStore(tmp_path / "schedule.yaml")
    store.upsert(deepcopy(entry))
    monkeypatch.setattr(sss, "scan_schedule_store", store)
    monkeypatch.setattr(dbmod, "AsyncSessionLocal", _TestSession)
    opt_core = AsyncMock(return_value=ScanResult(
        scan_id="x", timestamp="2026-01-01T00:00:00Z", candidates=[], rejected=[]))
    stk_core = AsyncMock(return_value=StockScanResult(
        scan_id="x", timestamp="2026-01-01T00:00:00Z", candidates=[], rejected=[]))
    monkeypatch.setattr(scan, "_execute_scan_core", opt_core)
    monkeypatch.setattr(stock_scan, "_execute_stock_scan_core", stk_core)

    async def reported(req, *, callback, **kwargs):
        return await callback()

    monkeypatch.setattr(sss, "run_reported_scan", AsyncMock(side_effect=reported))
    err = AsyncMock()
    monkeypatch.setattr(sss, "_notify_scan_schedule_error", err)
    monkeypatch.setattr(sss, "_notify_scan_schedule_success", AsyncMock())
    await sss._run_scheduled_entry(entry["id"])
    async with _TestSession() as db:
        runs = await list_scheduled_scan_runs(db, entry["id"])
    return opt_core, stk_core, err, runs


# ── Section 1: characterization through _run_scheduled_entry ────────────────

@pytest.mark.asyncio
async def test_options_entry_drops_min_stock_score_keeps_other_overrides(monkeypatch, tmp_path):
    entry = _options_entry("b-opt-1", overrides={
        "min_stock_score": 40, "contract_min_stock_score": 30, "min_volume": 10})
    opt, stk, err, runs = await _run(monkeypatch, tmp_path, entry)
    opt.assert_awaited_once()
    stk.assert_not_called()
    assert opt.call_args.args[0].overrides == {"contract_min_stock_score": 30, "min_volume": 10}
    assert runs[0].status == "success"


@pytest.mark.asyncio
@pytest.mark.parametrize("caps", [{"min_cap_usd": 25}, {"max_cap_usd": 25},
                                  {"min_cap_usd": 2_000_000_000}])
async def test_options_legacy_cap_units_refused_with_fixed_message(monkeypatch, tmp_path, caps):
    opt, stk, err, runs = await _run(monkeypatch, tmp_path, _options_entry("b-opt-2", **caps))
    opt.assert_not_called()
    assert runs[0].status == "error"
    assert runs[0].error.startswith("Re-save the Search Profile and confirm market-cap filter units")
    assert err.call_args.args[1] == runs[0].error


@pytest.mark.asyncio
async def test_options_confirmed_cap_units_pass_through(monkeypatch, tmp_path):
    entry = _options_entry("b-opt-3", min_cap_usd=25_000_000, cap_filter_units_version=1)
    opt, _, err, runs = await _run(monkeypatch, tmp_path, entry)
    opt.assert_awaited_once()
    assert opt.call_args.args[0].min_cap_usd == 25_000_000
    assert runs[0].status == "success"


@pytest.mark.asyncio
async def test_stocks_entry_has_no_cap_refusal_and_keeps_min_stock_score(monkeypatch, tmp_path):
    """Stocks mode today neither refuses unconfirmed cap units nor strips
    min_stock_score (a real StockScanRequest field there)."""
    entry = _stocks_entry("b-stk-1", min_cap_usd=25, min_stock_score=55,
                          overrides={"min_stock_score": 40, "x": 1})
    opt, stk, err, runs = await _run(monkeypatch, tmp_path, entry)
    stk.assert_awaited_once()
    opt.assert_not_called()
    req = stk.call_args.args[0]
    assert (req.min_cap_usd, req.min_stock_score) == (25, 55)
    assert req.overrides == {"min_stock_score": 40, "x": 1}
    assert runs[0].status == "success"


@pytest.mark.asyncio
async def test_unknown_mode_records_scan_failed(monkeypatch, tmp_path):
    entry = _options_entry("b-bad-1")
    entry["mode"] = "futures"
    opt, stk, err, runs = await _run(monkeypatch, tmp_path, entry)
    opt.assert_not_called()
    stk.assert_not_called()
    assert (runs[0].status, runs[0].error) == ("error", "scan_failed")


@pytest.mark.asyncio
async def test_invalid_stored_request_records_scan_failed_not_validation_text(monkeypatch, tmp_path):
    entry = _options_entry("b-bad-2", direction="Sideways")
    opt, _, err, runs = await _run(monkeypatch, tmp_path, entry)
    opt.assert_not_called()
    assert (runs[0].status, runs[0].error) == ("error", "scan_failed")


# ── Section 2: the extracted shared builder ─────────────────────────────────

def test_builder_options_returns_validated_request_without_mutating_entry():
    from app.schemas import ScanRequest
    from app.services.scan_schedule_scheduler import build_request_from_entry
    entry = _options_entry("c1", overrides={"min_stock_score": 40, "min_volume": 10})
    before = deepcopy(entry)
    req = build_request_from_entry(entry)
    assert isinstance(req, ScanRequest)
    assert req.overrides == {"min_volume": 10}
    assert entry == before


@pytest.mark.parametrize("caps", [{"min_cap_usd": 25}, {"max_cap_usd": -25}])
def test_builder_options_refuses_legacy_cap_units(caps):
    from app.services.scan_schedule_scheduler import (
        _LegacyCapUnitsError, build_request_from_entry)
    with pytest.raises(_LegacyCapUnitsError, match="Re-save the Search Profile"):
        build_request_from_entry(_options_entry("c2", **caps))


def test_builder_options_accepts_zero_and_confirmed_caps():
    from app.services.scan_schedule_scheduler import build_request_from_entry
    assert build_request_from_entry(_options_entry("c3", min_cap_usd=0)).min_cap_usd == 0
    req = build_request_from_entry(
        _options_entry("c4", max_cap_usd=2_000_000_000, cap_filter_units_version=1))
    assert req.max_cap_usd == 2_000_000_000


def test_builder_stocks_returns_stock_request_unmodified():
    from app.schemas.stock_scan import StockScanRequest
    from app.services.scan_schedule_scheduler import build_request_from_entry
    req = build_request_from_entry(_stocks_entry(
        "c5", min_cap_usd=25, min_stock_score=55, overrides={"min_stock_score": 40}))
    assert isinstance(req, StockScanRequest)
    assert (req.min_cap_usd, req.min_stock_score) == (25, 55)
    assert req.overrides == {"min_stock_score": 40}


def test_builder_unknown_mode_raises_value_error():
    from app.services.scan_schedule_scheduler import build_request_from_entry
    entry = _options_entry("c6")
    entry["mode"] = "futures"
    with pytest.raises(ValueError, match="unknown schedule entry mode"):
        build_request_from_entry(entry)


# ── Section 3: the horizon contract block (#938) ────────────────────────────

_SWING_BLOCK = {
    "contract_version": 1, "horizon_preset": "Swing", "hold_min_days": 5, "hold_max_days": 15,
    "horizon": "Swing", "params_horizon": "Swing",
    "engine_settings": {"version": 1, "engine": "Classic"},
}


def test_dispatch_carries_the_stored_block_unchanged():
    from app.services.scan_schedule_scheduler import build_request_from_entry

    for entry in (
        _options_entry("h-opt", horizon_preset="Swing", hold_min_days=5, hold_max_days=15,
                       horizon_settings=deepcopy(_SWING_BLOCK)),
        _stocks_entry("h-stk", hold_max_days=15, params_horizon="Swing",
                      horizon_settings=deepcopy(_SWING_BLOCK)),
    ):
        stored = deepcopy(entry)
        req = build_request_from_entry(entry)
        assert req.horizon_settings.model_dump() == _SWING_BLOCK
        assert entry == stored


def test_legacy_entry_dispatches_with_no_block():
    from app.services.scan_schedule_scheduler import build_request_from_entry

    # ScanRequest has always seeded the absolute IV cut-off.
    for entry, seeded in (
        (_options_entry("h-old-opt", horizon_preset="Weekly", hold_max_days=5),
         {"iv_abs_threshold": 50.0}),
        (_stocks_entry("h-old-stk", hold_max_days=185), {}),
    ):
        stored = deepcopy(entry)
        req = build_request_from_entry(entry)
        assert req.horizon_settings is None
        assert req.model_dump(exclude_unset=True) == {**stored["resolved_request"], **seeded}
        assert entry == stored
