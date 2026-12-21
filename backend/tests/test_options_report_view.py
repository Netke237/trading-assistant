"""HTTP display evidence for the original serialized Options report."""
import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.database import get_db
from app.models.scan_report import ScanReport
from app.routers.scan_reports import router
from app.services.scan_reports import begin_run, finish_run
from tests.test_scan_reports import store

pytestmark = pytest.mark.asyncio

LABEL = "UPS|110.125|2027-06-18|C"
TRAP = "BAD|11|2027-09-10|P"


@pytest.fixture
async def api(store):
    async def session():
        async with store() as db:
            yield db

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


async def save(store, *, change=None, pipeline=True):
    async with store() as db:
        head = await begin_run(db, category="options", trigger="scheduled", inputs={
            "request": {"direction": "Bullish", "contract": TRAP, "min_price": 5,
                        "overrides": {"fast_ema": 9, "unapproved_field": 42},
                        "params_override": {"slow_ema": 21, "unapproved_field": 55}},
            "configuration_observations": [{"source": "options.scoring",
                                            "values": {"expiry": "2027-09-10", "threshold": 17}}],
        })
    rid = head["run_id"]
    result = dict(schema_version=3, scan_id="12345678", report_run_id=rid,
                  report_generation=head["generation"], report_persistence="saved",
                  candidates=[dict(symbol="UPS", contract=LABEL, stockScore=72,
                                   contractDetails=dict(strike=110.125, expiry="2027-06-18", right="C"),
                                   alternatives=[None, dict(symbol="UPS", strike=120,
                                                            expiry="2027-07-16", right="C")])])
    if change:
        change(result)
    async with store() as db:
        await finish_run(db, rid, status="complete", result=result,
                         diagnostics={"accepted_symbols": ["UPS"], "contract": TRAP,
                                      **({"pipeline": {"scanned": 4}} if pipeline else {"scanned": 4})})
    return rid


async def original(store, rid, replace=None):
    async with store() as db:
        row = await db.get(ScanReport, rid)
        raw = row.envelope_json
        if replace:
            raw = row.envelope_json = replace(raw)
            await db.commit()
        return raw


async def test_three_http_views_match_and_never_mutate_bytes(store, api):
    rid = await save(store)
    before = await original(store, rid)
    direct = await api.get(f"/api/scan-reports/runs/{rid}")
    latest = await api.get("/api/scan-reports/latest/options")
    assert direct.status_code == latest.status_code == 200
    view = direct.json()
    assert latest.json()["latest_attempt"] == view
    assert TRAP not in direct.text and "2027-09-10" not in direct.text
    assert view["inputs"]["request"]["min_price"] == 5
    assert "unapproved_field" not in direct.text
    assert view["inputs"]["request"]["overrides"] == {"fast_ema": 9}
    assert view["inputs"]["request"]["params_override"] == {"slow_ema": 21}
    assert view["inputs"]["configuration_observations"][0]["values"]["threshold"] == 17
    assert view["diagnostics"]["pipeline"]["scanned"] == 4
    candidate, = view["result"]["candidates"]
    assert candidate["contract"] == LABEL and candidate["stockScore"] == 72
    assert candidate["contractDetails"]["strike"] == 110.125
    hole, second = candidate["alternatives"]
    assert hole["identity_unavailable"] and second["expiry"] == "2027-07-16"
    async with store() as db:
        next_run = await begin_run(db, category="options", trigger="manual", inputs={})
    pair = (await api.get("/api/scan-reports/latest/options")).json()
    assert pair["latest_attempt"]["run_id"] == next_run["run_id"]
    assert pair["previous_report"] == view
    assert await original(store, rid) == before


@pytest.mark.parametrize("change", [
    lambda r: r.update(schema_version=99),
    lambda r: r.update(report_generation=True),
    lambda r: r.update(fields_unavailable=["result.report_generation"]),
    lambda r: r.update(report_run_id="wrong"),
    lambda r: r.update(fields_unavailable=["result.candidates[0].contractDetails.strike"]),
    lambda r: r["candidates"][0].update(contract=TRAP),
    lambda r: r["candidates"][0].pop("contract"),
    lambda r: r["candidates"][0].update(contractDetails_unavailable=True),
])
async def test_bad_identity_is_not_a_displayable_contract(store, api, change):
    rid = await save(store, change=change)
    before = await original(store, rid)
    view = (await api.get(f"/api/scan-reports/runs/{rid}")).json()
    row, = view["result"]["candidates"]
    assert row["identity_unavailable"] and row["identity_reason"] in {
        "unsupported", "conflict", "flagged", "missing", "malformed"}
    assert row["stockScore"] == 72 and row["symbol"] == "UPS"
    assert row.get("contract") is None
    assert row["contractDetails"].get("expiry") is None
    assert row["contractDetails"].get("strike") is None
    assert await original(store, rid) == before


async def test_numeric_lexeme_checked_before_float_decoding(store, api):
    rid = await save(store)
    old = await original(store, rid, lambda s: s.replace('"strike":110.125', '"strike":110.1250000000000001'))
    response = await api.get(f"/api/scan-reports/runs/{rid}")
    row, = response.json()["result"]["candidates"]
    assert row["identity_unavailable"] and row["contractDetails"].get("strike") is None
    assert row["alternatives"][1]["strike"] == 120
    assert await original(store, rid) == old


@pytest.mark.parametrize("replace", [
    lambda s: s.replace('"schema_version":1', '"schema_version":2', 1),
    lambda s: s.replace('"symbol":"UPS"', '"symbol":"BAD","symbol":"UPS"', 1),
    lambda s: s.replace('"category":"options"', '"category":"stocks"', 1),
    lambda s: s.replace('"generation":1', '"generation":true', 1),
])
async def test_ambiguous_envelope_fails_without_exposing_raw_bytes(store, api, replace):
    rid = await save(store)
    old = await original(store, rid, replace)
    for endpoint in [f"runs/{rid}", "latest/options"]:
        response = await api.get("/api/scan-reports/" + endpoint)
        assert response.status_code == 503
        assert "UPS" not in response.text
    assert await original(store, rid) == old


async def test_shared_inspector_response_matches_http(store, api):
    rid = await save(store, change=contradictory_spread, pipeline=False)
    response = await api.get(f"/api/scan-reports/runs/{rid}")
    assert response.status_code == 200
    view = response.json()
    expected = json.loads((Path(__file__).parent / "fixtures/options_report_view.json").read_text())
    expected["result"]["report_run_id"] = rid
    assert {k: view[k] for k in expected} == expected
    assert "2027-09-10" not in response.text and TRAP not in response.text


async def test_independent_spread_dates_ratios_and_marker_positions(store, api):
    def spread(raw):
        raw["candidates"][0].update(spreadType="bear_call", legs=[
            dict(action="SELL", strike=115, right="C", expiry="2027-06-18", qty=1),
            dict(action="BUY", strike=120, right="C", expiry="2027-07-16", qty=2)])
        raw["fields_unavailable"] = ["result.candidates[0].legs[0].strike"]

    rid = await save(store, change=spread)
    before = await original(store, rid)
    response = await api.get(f"/api/scan-reports/runs/{rid}")
    row, = response.json()["result"]["candidates"]
    assert row["contract"] == LABEL
    first, second = row["legs"]
    assert first["identity_unavailable"] and first["identity_reason"] == "flagged"
    assert "strike" not in first and "expiry" not in first
    assert (second["strike"], second["right"], second["expiry"], second["qty"], second["action"]) == (
        120, "C", "2027-07-16", 2, "BUY")
    assert await original(store, rid) == before


def contradictory_spread(raw):
    raw["candidates"][0].update(spreadType="bear_call", legs=[
        dict(action="BUY", strike=110, right="P", expiry="2027-06-18", qty=1),
        dict(action="SELL", strike=105, right="P", expiry="2027-06-18", qty=1)])


async def test_conflicting_spread_is_reported_independently_of_primary(store, api):
    rid = await save(store, change=contradictory_spread)
    response = await api.get(f"/api/scan-reports/runs/{rid}")
    row, = response.json()["result"]["candidates"]
    assert row["contract"] == LABEL
    assert row["spread_unavailable"] is True and row["spread_reason"] == "conflict"
    assert "spreadType" not in row
    assert [leg["strike"] for leg in row["legs"]] == [110, 105]
