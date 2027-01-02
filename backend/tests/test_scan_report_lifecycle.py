"""Lifecycle identity, isolation and credential-free durable projections."""
import asyncio
import json
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.schemas import ScanResult
from app.services.scan_reports import get_latest, get_run
from app.models.scan_report import ScanReportBase


def test_scan_result_has_durable_identity():
    result = ScanResult(scan_id='legacy', timestamp='now', candidates=[], rejected=[])
    assert 'report_run_id' in result.model_dump()
    assert 'report_persistence' in result.model_dump()


@pytest.fixture
async def lifecycle(tmp_path, monkeypatch):
    from app.services import scan_report_lifecycle as lc
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'lifecycle.db'}")
    async with engine.begin() as db:
        await db.run_sync(ScanReportBase.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(lc, 'AsyncSessionLocal', factory)
    yield lc, factory
    await engine.dispose()


@pytest.mark.asyncio
async def test_started_before_callback_and_zero_candidates_complete(lifecycle):
    lc, factory = lifecycle
    async def core():
        async with factory() as db:
            assert (await get_latest(db, 'options'))['latest_attempt']['status'] == 'running'
        lc.observe_resolution(['AAPL'], ['AAPL'], [])
        return ScanResult(scan_id='core', timestamp='now', candidates=[], rejected=[], pipeline=None)
    result = await lc.run_reported_scan({'universe': ['AAPL']}, category='options', trigger='manual', callback=core)
    async with factory() as db:
        run = await get_run(db, result.report_run_id)
    assert run['status'] == 'complete'
    assert run['inputs']['dispatched_symbols'] == ['AAPL']
    assert run['diagnostics_available'] is False


@pytest.mark.asyncio
async def test_context_isolation_and_observations_frozen(lifecycle):
    lc, factory = lifecycle
    async def run(category, symbol):
        settings = {'threshold': 23.5}
        async def core():
            lc.observe_resolution([symbol], [symbol], [])
            lc.observe_configuration('test_gate', settings, symbol=symbol)
            await asyncio.sleep(0)
            settings['threshold'] = 99
            return ScanResult(scan_id=symbol, timestamp='now', candidates=[], rejected=[])
        return await lc.run_reported_scan({'symbols': [symbol]}, category=category, trigger='manual', callback=core)
    results = await asyncio.gather(run('options', 'AAPL'), run('stocks', 'MSFT'))
    async with factory() as db:
        for result, symbol in zip(results, ['AAPL', 'MSFT']):
            report = await get_run(db, result.report_run_id)
            assert report['inputs']['dispatched_symbols'] == [symbol]
            assert report['inputs']['configuration_observations'][0]['values']['threshold'] == 23.5
            assert report['inputs']['configuration_observations'][0]['symbol'] == symbol


@pytest.mark.asyncio
async def test_secret_values_omitted_from_all_duplicate_paths(lifecycle):
    lc, factory = lifecycle
    secret = 'https://user:password@broker'
    req = {'universe': ['AAPL', secret], 'overrides': {'rsi_method': secret, 'rsi_period': 14, 'unknown': secret}}
    async def core():
        lc.observe_resolution(['AAPL'], [], [{'symbol': 'AAPL', 'reason': secret}])
        lc.observe_configuration('gate', {'method': secret, 'threshold': 25.3})
        return ScanResult(scan_id='core', timestamp='now', candidates=[], rejected=[{'symbol': 'AAPL', 'reason': 'Score gate: '+secret}])
    result = await lc.run_reported_scan(req, category='options', trigger='manual', callback=core)
    async with factory() as db:
        run = await get_run(db, result.report_run_id)
    assert secret not in json.dumps(run)
    assert run['dispatch_inputs']['request']['overrides']['rsi_period'] == 14
    assert run['inputs']['excluded'][0]['reason_unavailable']
    assert run['inputs']['effective_configuration_complete'] is False
    assert run['result']['rejected'][0]['reason_unavailable']


@pytest.mark.asyncio
async def test_cancellation_finishes_and_resets_collector(lifecycle):
    lc, factory = lifecycle
    async def core():
        raise asyncio.CancelledError
    with pytest.raises(asyncio.CancelledError):
        await lc.run_reported_scan({}, category='fib', trigger='manual', callback=core)
    async with factory() as db:
        latest = await get_latest(db, 'fib')
    assert latest['latest_attempt']['status'] == 'cancelled'
    assert lc.current_collector() is None


@pytest.mark.asyncio
async def test_failure_keeps_previous_report_and_safe_code(lifecycle):
    from fastapi import HTTPException
    lc, factory = lifecycle
    async def success():
        lc.observe_resolution(['AAPL'], ['AAPL'], [])
        return []
    saved = await lc.run_reported_scan({}, category='prebreakout', trigger='manual', callback=success)
    async with factory() as db:
        previous = (await get_latest(db, 'prebreakout'))['latest_attempt']
    async def fail():
        raise RuntimeError('https://user:password@broker')
    with pytest.raises(HTTPException) as exc:
        await lc.run_reported_scan({}, category='prebreakout', trigger='manual', callback=fail)
    assert exc.value.detail == 'Scan failed'
    async with factory() as db:
        latest = await get_latest(db, 'prebreakout')
    assert latest['previous_report'] == previous
    assert latest['latest_attempt']['error_code'] == 'scan_failed'
    assert latest['latest_attempt']['diagnostics_available'] is False


@pytest.mark.asyncio
async def test_begin_failure_refuses_work_and_finish_failure_marks_current_result(lifecycle, monkeypatch):
    from app.services.scan_reports import ScanReportStorageError
    from fastapi import HTTPException
    lc, factory = lifecycle
    called = []
    async def core():
        called.append(True)
        return ScanResult(scan_id='current', timestamp='now', candidates=[], rejected=[])
    async def broken(*args, **kwargs):
        raise ScanReportStorageError('safe')
    begin = lc.scan_reports.begin_run
    monkeypatch.setattr(lc.scan_reports, 'begin_run', broken)
    with pytest.raises(HTTPException) as exc:
        await lc.run_reported_scan({}, category='options', trigger='manual', callback=core)
    assert exc.value.status_code == 503
    assert called == []
    monkeypatch.setattr(lc.scan_reports, 'begin_run', begin)
    monkeypatch.setattr(lc.scan_reports, 'finish_run', broken)
    result = await lc.run_reported_scan({}, category='options', trigger='manual', callback=core)
    assert result.scan_id == 'current'
    assert result.report_run_id
    assert result.report_persistence == 'unavailable'


@pytest.mark.asyncio
async def test_reverse_completion_and_scheduled_overlap(lifecycle):
    lc, factory = lifecycle
    started, release = asyncio.Event(), asyncio.Event()
    async def older_core():
        lc.observe_resolution(['AAPL'], ['AAPL'], [])
        started.set()
        await release.wait()
        return []
    older = asyncio.create_task(lc.run_reported_scan({}, category='stocks', trigger='scheduled', callback=older_core))
    await started.wait()
    async def newer_core():
        lc.observe_resolution(['MSFT'], ['MSFT'], [])
        return []
    await lc.run_reported_scan({}, category='stocks', trigger='manual', callback=newer_core)
    async with factory() as db:
        newer = (await get_latest(db, 'stocks'))['latest_attempt']
    release.set()
    await older
    async with factory() as db:
        assert (await get_latest(db, 'stocks'))['latest_attempt'] == newer
    assert newer['trigger'] == 'manual'
    assert newer['inputs']['dispatched_symbols'] == ['MSFT']


@pytest.mark.asyncio
async def test_returned_failed_state_and_proven_no_data(lifecycle):
    lc, factory = lifecycle
    async def core():
        return ScanResult(scan_id='failed', timestamp='now', candidates=[], rejected=[], state='FAILED')
    result = await lc.run_reported_scan({}, category='options', trigger='manual', callback=core)
    async with factory() as db:
        assert (await get_run(db, result.report_run_id))['status'] == 'failed'
    async def no_data():
        lc.observe_no_data()
        return []
    await lc.run_reported_scan({}, category='fib', trigger='manual', callback=no_data)
    async with factory() as db:
        assert (await get_latest(db, 'fib'))['latest_attempt']['status'] == 'no_data'


@pytest.mark.asyncio
async def test_interrupted_recovery(lifecycle):
    lc, factory = lifecycle
    async with factory() as db:
        await lc.scan_reports.begin_run(db, category='options', trigger='manual', inputs={})
    assert await lc.recover_interrupted() == 1
    async with factory() as db:
        assert (await get_latest(db, 'options'))['latest_attempt']['status'] == 'interrupted'


@pytest.mark.parametrize("symbol,label,strike,right", [
    ("AAPL", "AAPL|200|2027-01-15|C", 200, "C"),
    ("BRK.B", "BRK.B|22.5|2027-01-15|P", 22.5, "P"),
])
def test_projection_keeps_strict_expiry_and_contract_label(symbol, label, strike, right):
    from app.services.scan_report_lifecycle import persisted_result

    candidate = {
        "symbol": symbol, "contract": label,
        "contractDetails": {"strike": strike, "expiry": "2027-01-15", "right": right},
    }
    assert persisted_result({"schema_version": 3, "candidates": [candidate]}, mode="options")["candidates"] == [candidate]


@pytest.mark.parametrize('key,value', [
    ('expiry', ''), ('expiry', 'TBD'), ('expiry', '2027-1-15'), ('expiry', '2027-13-01'),
    ('expiry', '2027-02-30'), ('expiry', '20270115'), ('expiry', '2027-01-15T00:00:00'),
    ('expiry', '2027-01-15\n'), ('expiry', '2027-01-15 token=abc'), ('expiry', '٢027-01-15'),
    ('contract', 'AAPL 200C 01/15'), ('contract', 'my password is hunter2'),
    ('contract', 'AAPL|200|TBD|C'), ('contract', 'AAPL|200|2027-02-30|C'),
    ('contract', 'aapl|200|2027-01-15|C'), ('contract', 'AAPL|200|2027-01-15|X'),
    ('contract', 'AAPL|-200|2027-01-15|C'), ('contract', 'AAPL|2e2|2027-01-15|C'),
    ('contract', 'AAPL|200|2027-01-15|C|extra'), ('contract', 'AAPL|200|2027-01-15|C\n'),
    ('contract', 'AAPL|200|2027-01-15'),
])
def test_projection_drops_any_other_expiry_or_contract_text(key, value):
    from app.services.scan_report_lifecycle import project
    assert project({key: value}) == {key + '_unavailable': True}


class IdentityStillAvailable(AssertionError):
    """The projection retained a prohibited identity."""


@pytest.mark.parametrize("label", [
    pytest.param("MSFT|110|2027-06-18|C", id="symbol"),
    pytest.param("UPS|115|2027-06-18|C", id="strike"),
    pytest.param("UPS|110|2027-06-25|C", id="date"),
    pytest.param("UPS|110|2027-06-18|P", id="right"),
])
def test_projection_marks_contradictory_selected_option_unavailable(label):
    from app.services.scan_report_lifecycle import persisted_result

    details = {"strike": 110, "expiry": "2027-06-18", "right": "C"}
    raw = {"schema_version": 3, "candidates": [{"symbol": "UPS", "contract": label, "contractDetails": details, "stockScore": 72}]}
    row, = persisted_result(raw, mode="options")["candidates"]
    assert row["symbol"] == "UPS" and row["stockScore"] == 72
    assert raw["candidates"][0]["contract"] == label
    assert raw["candidates"][0]["contractDetails"] == {"strike": 110, "expiry": "2027-06-18", "right": "C"}
    observed = (row.get("contract"), row.get("contract_unavailable"))
    if observed[0] not in ("", None) or observed[1] is not True:
        raise IdentityStillAvailable(f"{label} conflicts with UPS {details=}, projected {observed=}")


@pytest.mark.parametrize("context,slot,key,value", [
    pytest.param("result", "candidates", "expiry", "2027-06-18", id="stock-candidate"),
    pytest.param("result", "setup", "contract", "UPS|110|2027-06-18|C", id="setup"),
    pytest.param("request", "arbitrary", "expiry", "2027-06-18", id="request"),
    pytest.param("diagnostics", "arbitrary", "contract", "UPS|110|2027-06-18|C", id="diagnostics"),
])
def test_projection_marks_wrong_path_option_identity_unavailable(context, slot, key, value):
    from app.services.scan_report_lifecycle import project

    sample = {key: value, "score": 72}
    raw = {slot: [sample]} if slot == "candidates" else {slot: sample}
    output = project(raw, path=context)[slot]
    projected = output[0] if slot == "candidates" else output
    assert sample[key] == value
    assert projected["score"] == 72
    observed = (projected.get(key), projected.get(f"{key}_unavailable"))
    if observed[0] not in ("", None) or observed[1] is not True:
        raise IdentityStillAvailable(f"{context}.{slot}.{key} projected {observed=}")


def test_projection_omits_fake_credentials_in_fields_and_field_names():
    from app.services.scan_report_lifecycle import persisted_result

    secret = "fixture-secret"
    raw = {"candidates": [{
        "symbol": "UPS", "stockScore": 72, "contract": f"UPS|110|2027-06-18|C token={secret}",
        "contractDetails": {"expiry": f"2027-06-18 token={secret}"},
        f"token_{secret}": {"expiry": "2027-06-18"},
        "password": secret,
    }]}
    projected = persisted_result(raw)
    row, = projected["candidates"]
    assert row["stockScore"] == 72
    assert (row["contract"], row["contract_unavailable"]) == ("", True)
    assert row["contractDetails"] == {"expiry": "", "expiry_unavailable": True}
    assert secret not in json.dumps(projected)
    assert "password" not in row

def _projection_candidate():
    return dict(symbol="UPS", contract="UPS|110.125|2027-06-18|C", stockScore=72,
                contractDetails=dict(strike=110.125, expiry="2027-06-18", right="C"))


@pytest.mark.parametrize("mode,version", [
    ("stocks", 3), ("options", None), ("options", 99), (None, 3),
])
def test_projection_requires_trusted_options_mode_and_supported_schema(mode, version):
    from app.services.scan_report_lifecycle import persisted_result

    raw = dict(schema_version=version, mode="options", candidates=[_projection_candidate()])
    row, = persisted_result(raw, mode=mode)["candidates"]
    assert row["contract_unavailable"] and row["contract"] == ""
    assert row["contractDetails"]["expiry_unavailable"]
    assert row["stockScore"] == 72


def test_projection_uses_original_slots_and_independent_spread_expiries():
    from app.services.scan_report_lifecycle import persisted_result

    row = _projection_candidate()
    legs = [dict(strike=115, right="C", expiry="2027-06-18", action="SELL", qty=1),
            dict(strike=120, right="C", expiry="2027-07-16", action="BUY", qty=2)]
    spread = dict(symbol="UPS", strike=115, right="C", expiry="2027-06-18",
                  spreadType="bear_call", legs=legs)
    row["alternatives"] = ["token=private", dict(spread, strike=119), spread]
    row["setup"] = dict(contract=row["contract"], expiry="2027-06-18")
    raw = dict(schema_version=3, candidates=[row])
    original = json.dumps(raw)
    saved = persisted_result(raw, mode="options")
    assert json.dumps(raw) == original
    assert "private" not in json.dumps(saved)
    candidate, = saved["candidates"]
    assert candidate["contract"] == "UPS|110.125|2027-06-18|C"
    assert candidate["contractDetails"]["expiry"] == "2027-06-18"
    assert candidate["setup"]["contract_unavailable"] and candidate["setup"]["expiry_unavailable"]
    hole, conflict, valid = candidate["alternatives"]
    assert not hole.get("expiry")
    assert conflict["expiry_unavailable"] and conflict["expiry"] == ""
    assert valid["expiry"] == "2027-06-18"
    assert valid["legs"] == legs
    assert "result.candidates[0].alternatives[1].expiry" in saved["fields_unavailable"]


@pytest.mark.parametrize("slot", ["inline", "paths", "parent"])
def test_projection_cannot_override_a_refusal_with_a_false_marker(slot):
    from app.services.scan_report_lifecycle import persisted_result

    row = _projection_candidate()
    row["contract_unavailable"] = False
    raw = dict(schema_version=3, candidates=[row])
    if slot == "inline":
        row["contractDetails"]["expiry_unavailable"] = True
    elif slot == "paths":
        raw["fields_unavailable"] = ["result.candidates[0].contractDetails.expiry"]
    else:
        raw["candidates_unavailable"] = True
    projected, = persisted_result(raw, mode="options")["candidates"]
    assert projected["contract"] == "" and projected["contract_unavailable"] is True
    assert projected["contractDetails"]["expiry"] == ""
    assert projected["contractDetails"]["expiry_unavailable"] is True


@pytest.mark.parametrize("changes", [
    {"spreadType": "single", "legs": [{"strike": 120}]},
    {"spreadType": "unsupported"}, {"spreadType_unavailable": True},
    {"legs_unavailable": True},
])
def test_projection_cannot_turn_uncertain_structure_into_a_single_call(changes):
    from app.services.scan_report_lifecycle import persisted_result

    candidate = {**_projection_candidate(), **changes}
    raw = dict(schema_version=3, candidates=[candidate])
    projected, = persisted_result(raw, mode="options")["candidates"]
    assert projected["contract"] == "" and projected["contract_unavailable"]
    assert projected["contractDetails"]["expiry"] == ""


def test_projection_rejects_noncanonical_strike_label_even_with_matching_value():
    from app.services.scan_report_lifecycle import persisted_result

    candidate = _projection_candidate()
    candidate["contract"] = "UPS|110.0|2027-06-18|C"
    candidate["contractDetails"]["strike"] = 110
    saved = persisted_result(dict(schema_version=3, candidates=[candidate]), mode="options")
    projected, = saved["candidates"]
    assert projected["contract_unavailable"] is True
    assert projected["contractDetails"]["expiry_unavailable"] is True


@pytest.mark.parametrize("suffix", [
    ".contractDetails.strike", ".contractDetails", ".legs[0].strike",
    ".alternatives[0].strike", ".alternatives", ".legs",
])
def test_projection_path_only_strike_refusal_survives_phone_round_trip(suffix):
    from app.services.phone_trade_card import options_card_view
    from app.services.scan_report_lifecycle import persisted_result

    row = _projection_candidate()
    row.update(spreadType="bear_call", legs=[
        dict(strike=115, right="C", expiry="2027-06-18", action="SELL", qty=1),
        dict(strike=120, right="C", expiry="2027-07-16", action="BUY", qty=2),
    ], alternatives=[dict(symbol="UPS", strike=130, right="C", expiry="2027-06-18")])
    path = "result.candidates[0]" + suffix
    raw = dict(schema_version=3, candidates=[row], fields_unavailable=[path])
    before = json.dumps(raw)
    saved = persisted_result(raw, mode="options")
    assert json.dumps(raw) == before
    card = options_card_view(json.loads(json.dumps(saved))["candidates"][0])
    assert card["stockScore"] == 72
    if suffix.startswith(".contractDetails"):
        assert card["contractDetails"]["strike"] is None
    elif suffix.startswith(".legs"):
        assert card["legs"][0]["strike"] is None
    else:
        assert card["alternatives"][0]["strike"] is None
    assert path in saved["fields_unavailable"]


@pytest.mark.asyncio
async def test_ups_classic_saved_score_round_trip(lifecycle, monkeypatch):
    """acceptance.md gate U. Synthetic: an arithmetic verification of the Position
    weights plus a saved round trip of the #937 fixture's UPS card. Not a replay of
    any historical report, and no Enhanced grade."""
    from app.scoring import stock_scorer
    from app.scoring.stock_scorer import RuleResult
    from tests.test_alternatives import _MOCK_CANDLES

    # SemiAnnual maps to Position (gate U). Position weights in
    # config/scoring_rules.yaml:
    # 100 x 0.30 + 63 x 0.20 + 10 x 0.20 + 90 x 0.20 + 90 x 0.10 = 71.6 -> 72.
    def rule(name, score):
        return RuleResult(name, "CAUTION", score, {})

    monkeypatch.setattr(stock_scorer, "_rule_trend", lambda *a, **k: rule("trend", 100))
    monkeypatch.setattr(stock_scorer, "_rule_pullback", lambda *a, **k: rule("pullback", 63))
    monkeypatch.setattr(stock_scorer, "_rule_trigger", lambda *a, **k: (rule("trigger", 10), False))
    monkeypatch.setattr(stock_scorer, "_rule_event", lambda *a, **k: rule("event", 90))
    monkeypatch.setattr(stock_scorer, "_rule_vol", lambda *a, **k: rule("vol", 90))
    card = stock_scorer.score_stock("UPS", "Bullish", "Position", bars=_MOCK_CANDLES, scoring_mode="options")
    assert card.score == 72

    fixture = json.loads((Path(__file__).parent / "fixtures/ups_display_parity.json").read_text(encoding="utf-8"))
    typed = ScanResult.model_validate(fixture["scan"])
    typed.candidates = [c for c in typed.candidates if c.symbol == "UPS"]

    lc, factory = lifecycle

    async def core():
        return typed

    result = await lc.run_reported_scan({"universe": ["UPS"]}, category="options", trigger="manual", callback=core)
    async with factory() as db:
        run = await get_run(db, result.report_run_id)
    saved = run["result"]["candidates"][0]
    assert saved["stockScore"] == 72
    components = {"trend": 100, "pullback": 63, "trigger": 10, "event": 90, "volatility": 90}
    assert {name: saved["stockBreakdown"][name] for name in components} == components
    assert (saved["contractScore"], saved["rrRatio"], saved["finalStatus"]) == (59, 1.61, "CAUTION")
    details = saved["contractDetails"]
    assert (saved["contract"], details["strike"], details["expiry"], details["right"], details["dte"],
            details["mid"]) == ("UPS|110|2027-06-18|C", 110, "2027-06-18", "C", 184, 8.4)
