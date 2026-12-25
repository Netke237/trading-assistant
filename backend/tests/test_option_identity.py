"""Synthetic Options identity checks on decoded records, before coercion."""
from copy import deepcopy
from dataclasses import FrozenInstanceError

import pytest

from app.data.option_identity import validate_option_identity


DATE = "2027-06-18"


def option(strike=110, right="C", expiry=DATE):
    return dict(strike=strike, right=right, expiry=expiry)


def card(**changes):
    base = dict(symbol="UPS", contract="UPS|110|2027-06-18|C", contractDetails=option())
    return {**base, **changes}


def validate(*cards):
    return validate_option_identity(dict(schema_version=3, candidates=list(cards)), mode="options")


def test_selected_and_immutable_result():
    raw = card(contract_unavailable=False)
    before = deepcopy(raw)
    result = validate(raw)
    again = validate(raw)
    assert raw == before
    assert again == result and again is not result
    assert result.reason is None
    selected = result.candidates[0].selected
    assert selected.label == "UPS|110|2027-06-18|C"
    assert selected.identity.symbol == "UPS"
    assert selected.identity.strike == 110
    assert selected.identity.expiry == DATE
    assert selected.identity.right == "C"
    with pytest.raises(FrozenInstanceError):
        selected.label = "replace"


@pytest.mark.parametrize("label", [
    "IBM|110|2027-06-18|C", "UPS|111|2027-06-18|C",
    "UPS|110|2027-06-19|C", "UPS|110|2027-06-18|P",
])
def test_conflicting_label(label):
    selected = validate(card(contract=label)).candidates[0].selected
    assert selected.reason == "conflict"
    assert selected.identity is selected.label is None


@pytest.mark.parametrize("record,mode,reason", [
    (None, "options", "malformed"),
    (dict(schema_version=3, candidates=[]), "stocks", "unsupported"),
    (dict(schema_version=3, candidates=[], mode="stocks"), "options", "conflict"),
    (dict(schema_version=3.0, candidates=[]), "options", "unsupported"),
    (dict(schema_version=2, candidates=[]), "options", "unsupported"),
    (dict(schema_version=3, candidates={}), "options", "malformed"),
    (dict(schema_version=3, candidates=[card()], candidates_unavailable=True), "options", "flagged"),
    (dict(schema_version=3, candidates=[], schema_version_unavailable=0), "options", "flagged"),
])
def test_root_boundary(record, mode, reason):
    assert validate_option_identity(record).reason == "unsupported"
    verdict = validate_option_identity(record, mode=mode)
    assert verdict.reason == reason and verdict.candidates == ()


@pytest.mark.parametrize("strike", [
    True, 0, -1, "110", 22.5001, 0.0001, float("nan"), float("inf"), 10**400,
])
def test_bad_strike(strike):
    assert validate(card(contractDetails=option(strike))).candidates[0].selected.reason == "malformed"


@pytest.mark.parametrize("expiry", ["2027-02-29", "20270618", "TBD", DATE + " SECRET", "２０２７-06-18"])
def test_bad_date_even_if_label_agrees(expiry):
    record = card(contract=f"UPS|110|{expiry}|C", contractDetails=option(expiry=expiry))
    assert validate(record).candidates[0].selected.reason == "malformed"


@pytest.mark.parametrize("text", ["022.5", "22.500", "２２.５", "22.5 SECRET"])
def test_noncanonical_label(text):
    record = card(contract=f"UPS|{text}|{DATE}|C", contractDetails=option(22.5))
    assert validate(record).candidates[0].selected.reason == "malformed"


@pytest.mark.parametrize("changes,reason", [
    (dict(symbol_unavailable=True), "flagged"),
    (dict(contract_unavailable=None), "flagged"),
    (dict(contractDetails_unavailable=1), "flagged"),
    (dict(contractDetails=dict(option(), expiry_unavailable=True)), "flagged"),
    (dict(contract=None), "missing"),
    (dict(contractDetails=dict(strike=110, dte=185, right="C")), "missing"),
    (dict(symbol="ups", contract="ups|110|2027-06-18|C"), "malformed"),
])
def test_independent_selected_slot(changes, reason):
    result = validate(None, card(**changes), card())
    assert [row.index for row in result.candidates] == [0, 1, 2]
    assert result.candidates[1].selected.reason == reason
    assert result.candidates[2].selected.label == "UPS|110|2027-06-18|C"


def leg(action, strike, right="C", qty=1, expiry=DATE):
    return dict(option(strike, right, expiry), action=action, qty=qty)


def spread():
    return dict(option(110, "P"), symbol="UPS", spreadType="bear_put",
                legs=[leg("BUY", 110, "P"), leg("SELL", 105, "P")])


def test_primary_put_independent_of_call_spread():
    raw = card(symbol="BRK.B", contract="BRK.B|22.5|2027-06-18|P",
               contractDetails=option(22.5, "P"), spreadType="bear_call",
               legs=[leg("SELL", 25), leg("BUY", 30)])
    candidate = validate(raw).candidates[0]
    assert candidate.selected.label == "BRK.B|22.5|2027-06-18|P"
    assert candidate.spread.reason is None
    assert [(slot.index, slot.action, slot.identity.strike, slot.identity.right, slot.qty)
            for slot in candidate.spread.legs] == [(0, "SELL", 25, "C", 1), (1, "BUY", 30, "C", 1)]
    raw["contract"] = None
    assert validate(raw).candidates[0].spread == candidate.spread


def test_keep_all_alternative_indices_and_distinct_leg_evidence():
    first = spread()
    first["legs"][1].update(expiry="2027-07-16", qty=2, contract="SECRET")
    second = dict(option(115), symbol="UPS", contract="SECRET")
    raw = card(alternatives=[None, first, second, 0, second], setup={"contract": "SECRET"})
    before = deepcopy(raw)
    result = validate(raw)
    assert result == validate(raw) and before == raw
    assert "SECRET" not in repr(result)
    slots = result.candidates[0].alternatives
    assert [(slot.index, slot.reason) for slot in slots] == [
        (0, "malformed"), (1, None), (2, None), (3, "malformed"), (4, None)]
    assert [slots[i].identity.strike for i in (1, 2, 4)] == [110, 115, 115]
    left, right = slots[1].spread.legs
    assert (left.identity.expiry, left.qty) == (DATE, 1)
    assert (right.identity.expiry, right.qty) == ("2027-07-16", 2)


@pytest.mark.parametrize("index", [0, 1])
@pytest.mark.parametrize("damage,reason", [
    (None, "malformed"), (dict(qty=True), "malformed"), (dict(qty=0), "malformed"),
    (dict(action="HOLD"), "malformed"), (dict(expiry_unavailable=True), "flagged"),
    (dict(strike=105.0001), "malformed"),
])
def test_bad_leg_does_not_shift_or_hide_other_leg(index, damage, reason):
    alt = spread()
    if damage is None:
        alt["legs"][index] = None
    else:
        alt["legs"][index].update(damage)
    slot = validate(card(alternatives=[alt])).candidates[0].alternatives[0]
    assert slot.identity is None
    assert slot.reason == slot.spread.reason == slot.spread.legs[index].reason == reason
    assert slot.spread.legs[index].identity is None
    assert slot.spread.legs[1 - index].index == 1 - index
    assert slot.spread.legs[1 - index].identity.strike == (105 if index == 0 else 110)


@pytest.mark.parametrize("change", [dict(strike=111), dict(expiry="2027-07-16"), dict(right="C")])
def test_summary_contradiction_retains_first_leg(change):
    alt = dict(spread(), **change)
    slot = validate(card(alternatives=[alt])).candidates[0].alternatives[0]
    assert slot.identity is None and slot.reason == "conflict"
    assert slot.spread.legs[0].identity.strike == 110


@pytest.mark.parametrize("change,reason", [
    (dict(legs=None), "missing"), (dict(legs=[]), "malformed"),
    (dict(legs="SECRET"), "malformed"), (dict(legs_unavailable=True), "flagged"),
    (dict(spreadType_unavailable=True), "flagged"), (dict(spreadType="unknown"), "unsupported"),
    (dict(spreadType="single"), "conflict"), (dict(spreadType="bear_call"), "conflict"),
    (dict(symbol="IBM"), "conflict"),
])
def test_bad_structure_or_wrong_parent(change, reason):
    slot = validate(card(alternatives=[dict(spread(), **change)])).candidates[0].alternatives[0]
    assert slot.reason == reason and slot.identity is None
    if "spreadType" in change or "spreadType_unavailable" in change:
        assert [(leg.index, leg.identity.strike, leg.identity.right)
                for leg in slot.spread.legs] == [(0, 110, "P"), (1, 105, "P")]
    assert "SECRET" not in repr(slot)


def test_container_markers_and_path_traps():
    result = validate(card(alternatives=[spread()], alternatives_unavailable=True),
                      card(alternatives={"candidates": [card()]}))
    assert result.candidates[0].alternatives_reason == "flagged"
    assert result.candidates[1].alternatives_reason == "malformed"
    assert all(row.alternatives == () for row in result.candidates)
    assert validate(card(request=card(), diagnostics=card(), arbitrary=card())) == validate(card())


def test_serialized_source_blocks_precision_loss_and_preserves_neighbors():
    from app.data.option_identity import read_option_identity
    raw = b'{"schema_version":3,"candidates":[null,{"symbol":"UPS","contract":"UPS|110|2027-06-18|C","contractDetails":{"strike":110.0000000000000001,"expiry":"2027-06-18","right":"C"}},{"symbol":"UPS","contract":"UPS|110.125|2027-06-18|C","contractDetails":{"strike":110.125,"expiry":"2027-06-18","right":"C"}}]}'
    result = read_option_identity(raw, mode="options")
    assert [c.index for c in result.candidates] == [0, 1, 2]
    assert result.candidates[0].selected.reason == "malformed"
    assert result.candidates[1].selected.reason == "malformed"
    assert result.candidates[2].selected.label == "UPS|110.125|2027-06-18|C"


@pytest.mark.parametrize("source", [
    b'{"schema_version":2,"schema_version":3,"candidates":[]}',
    b'{"schema_version":3,"candidates":[{"symbol":"BAD","symbol":"UPS"}]}',
    b'{"schema_version":3,"candidates":[],"extra":NaN}',
    b'{"schema_version":3,"candidates":[],"extra":Infinity}',
    b'{"schema_version":3,"candidates":[',
    b'\xff',
])
def test_serialized_ambiguous_source_fails_closed(source):
    from app.data.option_identity import read_option_identity
    result = read_option_identity(source, mode="options")
    assert result.reason == "malformed"
    assert not result.candidates


def test_serialized_source_requires_explicit_options_and_version():
    from app.data.option_identity import read_option_identity
    raw = '{"schema_version":3,"candidates":[]}'
    assert read_option_identity(raw, mode="stocks").reason == "unsupported"
    assert read_option_identity(raw.replace("3", "2"), mode="options").reason == "unsupported"


def linked_pair():
    result = dict(schema_version=3, scan_id="synthetic", report_run_id="run-1", report_generation=7,
                  report_persistence="saved", candidates=[card(), card(
                      symbol="BRK.B", contract="BRK.B|22.5|2027-06-18|P",
                      contractDetails=option(22.5, "P"))])
    report = dict(schema_version=1, category="options", run_id="run-1", generation=7,
                  status="complete", persistence="saved", result=deepcopy(result))
    return result, report


def linked(result, report):
    import json
    from app.data.option_identity import read_linked_option_identity
    return read_linked_option_identity(json.dumps(result), json.dumps(report),
                                       run_id="run-1", generation=7)


def test_linked_report_validates_original_identity_and_keeps_unaffected_candidate():
    result, report = linked_pair()
    assert linked(result, report).candidates[0].selected.identity.strike == 110
    report["result"]["candidates"][0] = card(contract="UPS|111|2027-06-18|C",
                                              contractDetails=option(111))
    first, second = linked(result, report).candidates
    assert first.selected.identity is None and first.selected.reason == "conflict"
    assert second.selected.label == "BRK.B|22.5|2027-06-18|P"


@pytest.mark.parametrize("key,value", [
    ("schema_version", True), ("schema_version", 3), ("category", "stocks"),
    ("run_id", "run-2"), ("generation", 7.0), ("status", "running"),
    ("result_unavailable", True), ("persistence", "unavailable"),
])
def test_linked_report_requires_distinct_v1_envelope_and_matching_revision(key, value):
    result, report = linked_pair()
    report[key] = value
    assert linked(result, report).reason is not None


@pytest.mark.parametrize("key,value", [
    ("schema_version", 1), ("report_run_id", "run-2"),
    ("report_generation", 8), ("report_persistence", "unavailable"),
    ("report_run_id_unavailable", True),
])
def test_linked_report_checks_both_v3_copies(key, value):
    for side in ("job", "nested"):
        job, report = linked_pair()
        (job if side == "job" else report["result"])[key] = value
        assert linked(job, report).reason is not None


def test_linked_disagreement_does_not_shift_alternatives_or_replace_selected():
    job, report = linked_pair()
    slots = [None, spread(), dict(symbol="UPS", **option(120))]
    job["candidates"][0]["alternatives"] = slots
    copy = report["result"]["candidates"][0]
    copy["alternatives"] = deepcopy(slots)
    copy["alternatives"][1]["legs"][1]["qty"] = 3
    first = linked(job, report).candidates[0]
    assert first.selected.identity.strike == 110
    assert [a.index for a in first.alternatives] == [0, 1, 2]
    assert first.alternatives[1].reason == "conflict"
    assert first.alternatives[2].identity.strike == 120
    copy["alternatives"].pop(0)
    assert linked(job, report).candidates[0].alternatives_reason == "conflict"


def test_linked_copies_cannot_disagree_about_scan_or_candidate_count():
    job, report = linked_pair()
    report["result"]["scan_id"] = "other-scan"
    assert linked(job, report).reason == "conflict"
    report["result"]["scan_id"] = job["scan_id"]
    job["candidates"].pop()
    assert linked(job, report).reason == "conflict"

@pytest.mark.parametrize("path", [
    "result.candidates[0].contractDetails.expiry",
    "result.candidates[0].contractDetails", "result.candidates[0].contract",
    "result.candidates[0]", "result.candidates",
])
def test_serialized_unavailable_paths_override_intact_fields(path):
    import json
    from app.data.option_identity import read_option_identity
    job, report = linked_pair()
    job["fields_unavailable"] = [path]
    view = read_option_identity(json.dumps(job), mode="options")
    if path == "result.candidates":
        assert view.reason == "flagged"
    else:
        assert view.candidates[0].selected.identity is None
        assert view.candidates[1].selected.identity.strike == 22.5
    match = linked(job, report)
    assert match.reason or match.candidates[0].selected.identity is None


def test_serialized_marker_on_leg_keeps_later_choices_in_place():
    job, report = linked_pair()
    for raw in [job, report["result"]]:
        raw["candidates"][0]["alternatives"] = [spread(), dict(symbol="UPS", **option(120))]
        raw["fields_unavailable"] = ["result.candidates[0].alternatives[0].legs[0].expiry",
                                     "result.candidates[0].company"]
    row = linked(job, report).candidates[0]
    assert row.alternatives[0].identity is None
    assert row.alternatives[1].identity.strike == 120
    assert row.selected.identity.strike == 110

@pytest.mark.parametrize("alternative", [False, True])
def test_linked_leg_conflict_preserves_matching_leg_and_both_positions(alternative):
    job, report = linked_pair()
    for raw in [job, report["result"]]:
        row = raw["candidates"][0]
        if alternative:
            row["alternatives"] = [spread()]
        else:
            row.update(spreadType="bear_put", legs=spread()["legs"])
    other = report["result"]["candidates"][0]
    changed = other["alternatives"][0] if alternative else other
    changed["legs"][1]["qty"] = 2
    merged = linked(job, report).candidates[0]
    result = merged.alternatives[0].spread if alternative else merged.spread
    assert result.reason == "conflict"
    first, second = result.legs
    assert (first.index, first.identity.strike, first.qty) == (0, 110, 1)
    assert (second.index, second.identity, second.reason) == (1, None, "conflict")
    if alternative:
        assert merged.alternatives[0].identity is None


# ── #936 phone slice: a conflict names the parts that differ ─────────────────

def test_differing_parts_names_every_differing_field_in_fixed_order():
    from app.data.option_identity import Identity, differing_parts
    a = Identity("UPS", 110, DATE, "C")
    assert differing_parts(a, a) == ()
    assert differing_parts(a, Identity("IBM", 111, "2027-07-16", "P")) == (
        "symbol", "strike", "expiry", "right")
    assert differing_parts(a, Identity("UPS", 110, "2027-07-16", "P")) == ("expiry", "right")


@pytest.mark.parametrize("label,parts", [
    ("UPS|111|2027-06-18|C", ("strike",)),
    ("IBM|110|2027-06-18|C", ("symbol",)),
    ("UPS|110|2027-06-19|P", ("expiry", "right")),
])
def test_a_conflicting_label_names_its_parts(label, parts):
    selected = validate(card(contract=label)).candidates[0].selected
    assert (selected.reason, selected.parts) == ("conflict", parts)


def test_structure_and_alternative_conflicts_name_their_parts():
    wrong_leg = dict(spread(), legs=[leg("BUY", 110, "P"), leg("SELL", 105, "C")])
    row = validate(card(spreadType="bear_put", legs=wrong_leg["legs"],
                        alternatives=[dict(spread(), symbol="IBM"), dict(spread(), strike=111),
                                      dict(spread(), right="C"), wrong_leg,
                                      dict(spread(), spreadType="single")])).candidates[0]
    assert (row.spread.reason, row.spread.parts) == ("conflict", ("right",))
    assert [(a.reason, a.parts) for a in row.alternatives] == [
        ("conflict", ("symbol",)), ("conflict", ("strike",)), ("conflict", ("right",)),
        ("conflict", ("right",)), ("conflict", ())]


def test_a_non_conflict_reason_names_no_part():
    row = validate(card(contractDetails=option(0), alternatives=[None])).candidates[0]
    assert (row.selected.reason, row.selected.parts) == ("malformed", ())
    assert (row.alternatives[0].reason, row.alternatives[0].parts) == ("malformed", ())


def _linked_copies(change):
    job, report = linked_pair()
    for raw in [job, report["result"]]:
        raw["candidates"][0].update(spreadType="bear_put", legs=spread()["legs"],
                                    alternatives=[dict(symbol="UPS", **option(120)), spread()])
    change(report["result"]["candidates"][0])
    return linked(job, report).candidates[0]


def test_two_copies_that_differ_name_the_differing_parts():
    def strike(row):
        row.update(contract="UPS|111|2027-06-18|C", contractDetails=option(111))
        row["alternatives"][0]["strike"] = 121
        row["legs"][0]["expiry"] = "2027-07-16"
        row["legs"][1]["strike"] = 104
        row["alternatives"][1]["legs"][1]["expiry"] = "2027-07-16"

    row = _linked_copies(strike)
    assert row.selected.parts == ("strike",)
    assert (row.spread.reason, row.spread.parts) == ("conflict", ("strike", "expiry"))
    assert [leg_.parts for leg_ in row.spread.legs] == [("expiry",), ("strike",)]
    assert [a.parts for a in row.alternatives] == [("strike",), ("expiry",)]


def test_a_quantity_difference_or_a_side_without_an_identity_names_no_part():
    def change(row):
        row["legs"][1]["qty"] = 3
        row["contract"] = "UPS|111|2027-06-18|C"          # no identity on that side
        row["alternatives"][1]["legs"][1]["qty"] = 3

    row = _linked_copies(change)
    assert (row.selected.reason, row.selected.parts) == ("conflict", ())
    assert (row.spread.reason, row.spread.parts) == ("conflict", ())
    assert (row.alternatives[1].reason, row.alternatives[1].parts) == ("conflict", ())
