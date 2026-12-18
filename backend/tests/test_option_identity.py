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
