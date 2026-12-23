"""Read-only Options identity checks. Evidence never grants trading authority."""
from __future__ import annotations

import json
import math
import re
from decimal import Decimal, InvalidOperation
from dataclasses import dataclass
from datetime import date
from typing import Literal

from app.data.strike import format_strike, parse_strike_text

Reason = Literal["missing", "flagged", "malformed", "conflict", "unsupported"]
# Which identity field a conflict is about. A name only, never a value; every
# `parts` tuple is in this order and is set only with reason "conflict".
Part = Literal["symbol", "strike", "expiry", "right"]
PARTS: tuple[Part, ...] = ("symbol", "strike", "expiry", "right")


def ordered_parts(*groups) -> tuple[Part, ...]:
    """The union of `groups`, de-duplicated, in `PARTS` order."""
    return tuple(part for part in PARTS if any(part in group for group in groups))


@dataclass(frozen=True)
class Identity:
    symbol: str
    strike: int | float
    expiry: str
    right: str


def differing_parts(a: Identity, b: Identity) -> tuple[Part, ...]:
    """The fields whose values differ."""
    return tuple(part for part in PARTS if getattr(a, part) != getattr(b, part))


@dataclass(frozen=True)
class Selection:
    identity: Identity | None = None
    label: str | None = None
    reason: Reason | None = None
    parts: tuple[Part, ...] = ()


@dataclass(frozen=True)
class Leg:
    index: int
    identity: Identity | None = None
    action: str | None = None
    qty: int | None = None
    reason: Reason | None = None
    parts: tuple[Part, ...] = ()


@dataclass(frozen=True)
class Spread:
    kind: str | None = None
    legs: tuple[Leg, ...] = ()
    reason: Reason | None = None
    parts: tuple[Part, ...] = ()


@dataclass(frozen=True)
class Alternative:
    index: int
    identity: Identity | None = None
    spread: Spread | None = None
    reason: Reason | None = None
    parts: tuple[Part, ...] = ()


@dataclass(frozen=True)
class Candidate:
    index: int
    selected: Selection
    spread: Spread
    alternatives: tuple[Alternative, ...] = ()
    alternatives_reason: Reason | None = None


@dataclass(frozen=True)
class Result:
    candidates: tuple[Candidate, ...] = ()
    reason: Reason | None = None


@dataclass(frozen=True)
class Check:
    """One producer check of an original row: its reason and the conflicting parts."""
    reason: Reason | None = None
    parts: tuple[Part, ...] = ()


@dataclass(frozen=True)
class AltVerdict:
    summary: Reason | None = None
    legs: tuple[Reason | None, ...] = ()
    summaryParts: tuple[Part, ...] = ()     # of the summary and its legs


@dataclass(frozen=True)
class ProducerVerdict:
    """What the producer's ORIGINAL rows said, aligned with the built card."""
    primary: Reason | None = None
    legs: tuple[Reason | None, ...] = ()
    alternatives: tuple[AltVerdict, ...] = ()
    primaryParts: tuple[Part, ...] = ()     # of the primary and its legs


class _Unavailable(Exception):
    """Stop at the nearest independently reportable slot."""

    def __init__(self, reason: Reason, parts: tuple[Part, ...] = ()):
        super().__init__(reason)
        self.reason = reason
        self.parts = parts


def _field(record, key, *, optional=False):
    if type(record) is not dict:
        raise _Unavailable("malformed")
    if record.get(key + "_unavailable", False) is not False:
        raise _Unavailable("flagged")
    value = record.get(key)
    if value is None and not optional:
        raise _Unavailable("missing")
    return value


def _symbol(record):
    symbol = _field(record, "symbol")
    if type(symbol) is not str or not re.fullmatch(r"[A-Z][A-Z0-9.^-]{0,14}", symbol):
        raise _Unavailable("malformed")
    return symbol


def _valid_strike(strike):
    if type(strike) not in (int, float) or not 0 < strike <= 99999.999:
        return False
    try:
        return parse_strike_text(format_strike(strike)) == strike
    except ValueError:
        return False


def _valid_quantity(qty):
    return type(qty) is int and qty > 0


def _identity(record, symbol):
    strike = _field(record, "strike")
    expiry = _field(record, "expiry")
    right = _field(record, "right")
    if not _valid_strike(strike):
        raise _Unavailable("malformed")
    if type(expiry) is not str or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", expiry):
        raise _Unavailable("malformed")
    if right not in ("C", "P"):
        raise _Unavailable("malformed")
    try:
        if date.fromisoformat(expiry).isoformat() != expiry:
            raise _Unavailable("malformed")
    except ValueError:
        raise _Unavailable("malformed") from None
    return Identity(symbol, strike, expiry, right)


def check_chain_row(row, *, symbol, right) -> Check:
    """A producer's original chain row, before any coercion or default. Every
    failing comparison adds its part; the reason stays `conflict`."""
    try:
        identity = _identity(row, symbol)
        parts = []
        if identity.right != right:
            parts.append("right")
        if "symbol" in row and row["symbol"] != symbol:
            parts.append("symbol")
        conflict = bool(parts)
        if "id" in row:
            label = row["id"]
            if type(label) is not str:
                if not conflict:
                    raise _Unavailable("malformed")
            elif label != f"{symbol}|{format_strike(identity.strike)}|{identity.expiry}|{right}":
                conflict = True
                pieces = label.split("|")
                if len(pieces) == len(PARTS):
                    expected = (symbol, format_strike(identity.strike), identity.expiry, right)
                    parts += [part for part, got, want in zip(PARTS, pieces, expected) if got != want]
        if conflict:
            raise _Unavailable("conflict", ordered_parts(parts))
    except _Unavailable as error:
        return Check(error.reason, error.parts)
    return Check()


def check_spread_leg(leg, *, right) -> Check:
    """A producer's original `SpreadLeg`, before `OptionLeg` coerces it."""
    record = {key: getattr(leg, key) for key in ("strike", "expiry", "right", "action", "qty")}
    checked = _leg(0, record, None)
    if checked.reason:
        return Check(checked.reason)
    return Check() if checked.identity.right == right else Check("conflict", ("right",))


def _selected(record, symbol):
    try:
        details = _identity(_field(record, "contractDetails"), symbol)
        label = _field(record, "contract")
        if type(label) is not str or len(label) > 38 or label.count("|") != 3:
            raise _Unavailable("malformed")
        ticker, text, expiry, right = label.split("|")
        try:
            strike = parse_strike_text(text)
        except ValueError:
            raise _Unavailable("malformed") from None
        if format_strike(strike) != text:
            raise _Unavailable("malformed")
        named = Identity(ticker, strike, expiry, right)
        if named != details:
            raise _Unavailable("conflict", differing_parts(named, details))
        return Selection(details, label)
    except _Unavailable as error:
        return Selection(reason=error.reason, parts=error.parts)


def _leg(index, record, symbol):
    try:
        identity = _identity(record, symbol)
        action = _field(record, "action")
        qty = _field(record, "qty")
        if action not in ("BUY", "SELL") or not _valid_quantity(qty):
            raise _Unavailable("malformed")
        return Leg(index, identity, action, qty)
    except _Unavailable as error:
        return Leg(index, reason=error.reason)


def _spread(record, symbol):
    try:
        raw = _field(record, "legs", optional=True)
        if raw is not None and type(raw) is not list:
            raise _Unavailable("malformed")
    except _Unavailable as error:
        return Spread(reason=error.reason)

    legs = tuple(_leg(i, row, symbol) for i, row in enumerate(raw or ()))
    try:
        kind = _field(record, "spreadType", optional=True)
        if kind in (None, "single"):
            if raw is not None:
                raise _Unavailable("conflict")
            return Spread("single")
        if kind not in ("bear_call", "bear_put"):
            raise _Unavailable("unsupported")
        if raw is None:
            raise _Unavailable("missing")
        if len(legs) != 2:
            raise _Unavailable("malformed")
        expected = "C" if kind == "bear_call" else "P"
        for leg in legs:
            if leg.identity is None:
                raise _Unavailable(leg.reason or "malformed")
            if leg.identity.right != expected:
                raise _Unavailable("conflict", ("right",))
        return Spread(kind, legs)
    except _Unavailable as error:
        return Spread(legs=legs, reason=error.reason, parts=error.parts)


def _alternative(index, record, parent_symbol):
    try:
        if _symbol(record) != parent_symbol:
            raise _Unavailable("conflict", ("symbol",))
    except _Unavailable as error:
        return Alternative(index, reason=error.reason, parts=error.parts)

    spread = _spread(record, parent_symbol)
    if spread.reason:
        return Alternative(index, spread=spread, reason=spread.reason, parts=spread.parts)
    try:
        summary = _identity(record, parent_symbol)
        if spread.legs and spread.legs[0].identity != summary:
            raise _Unavailable("conflict", differing_parts(spread.legs[0].identity, summary))
        return Alternative(index, summary, spread)
    except _Unavailable as error:
        return Alternative(index, spread=spread, reason=error.reason, parts=error.parts)


def _candidate(index, record):
    try:
        symbol = _symbol(record)
    except _Unavailable as error:
        reason = error.reason
        return Candidate(index, Selection(reason=reason), Spread(reason=reason),
                         alternatives_reason=reason)
    selected = _selected(record, symbol)
    spread = _spread(record, symbol)
    try:
        raw = _field(record, "alternatives", optional=True)
        if "alternatives" in record and type(raw) is not list:
            raise _Unavailable("malformed")
        slots = tuple(_alternative(i, row, symbol) for i, row in enumerate(raw or ()))
        return Candidate(index, selected, spread, slots)
    except _Unavailable as error:
        return Candidate(index, selected, spread, alternatives_reason=error.reason)


def validate_option_identity(result, *, mode=None):
    """Validate a decoded schema-v3 result in an explicitly supplied scan mode."""
    try:
        if mode != "options":
            raise _Unavailable("unsupported")
        declared = _field(result, "mode", optional=True)
        if "mode" in result and declared != mode:
            raise _Unavailable("conflict")
        version = _field(result, "schema_version")
        if type(version) is not int or version != 3:
            raise _Unavailable("unsupported")
        candidates = _field(result, "candidates")
        if type(candidates) is not list:
            raise _Unavailable("malformed")
        return Result(tuple(_candidate(i, row) for i, row in enumerate(candidates)))
    except _Unavailable as error:
        return Result(reason=error.reason)


def _unique_object(pairs):
    """An ambiguous document cannot establish provenance, even for a sibling."""
    record = {}
    for key, value in pairs:
        if key in record:
            raise ValueError("ambiguous serialized record")
        record[key] = value
    return record


def _invalid_constant(_):
    raise ValueError("nonfinite JSON value")


def _exact_number(text):
    # JSON's default float parser can turn 110.0000000000000001 into 110.
    # A non-round-tripping decimal must fail the existing numeric type check
    # at its own slot. Never round a rejected strike into a valid neighbor.
    number = float(text)
    if math.isfinite(number) and Decimal(text) == Decimal(str(number)):
        return number
    return _INVALID_NUMBER


_INVALID_NUMBER = object()


def _decode(source):
    try:
        if isinstance(source, bytes):
            source = source.decode("utf-8")
        return json.loads(source, object_pairs_hook=_unique_object,
                          parse_constant=_invalid_constant, parse_float=_exact_number)
    except (ValueError, TypeError, RecursionError, InvalidOperation):
        raise _Unavailable("malformed") from None


def _apply_paths(raw, *, unavailable=None):
    """Honor trusted path shapes only. The argument is a private decode."""
    paths = _field(raw, "fields_unavailable", optional=True)
    if "fields_unavailable" not in raw:
        paths = []
    if type(paths) is not list or any(type(p) is not str for p in paths):
        raise _Unavailable("malformed")
    flagged = set(paths)
    if "result" in flagged or "result.fields_unavailable" in flagged:
        raise _Unavailable("flagged")

    children = {"result": ("candidates",), "candidates": ("alternatives", "legs"),
                "alternatives": ("legs",)}

    def visit(record, path, kind, parent_blocked=False):
        if type(record) is not dict:
            return
        # Mark each invalid number independently. A rejected expiry alone
        # must not hide a genuine strike or another leg's quantity.
        if unavailable is not None and kind in ("details", "alternatives", "legs"):
            if "strike" in record and not _valid_strike(record["strike"]):
                record["strike_unavailable"] = True
            if kind == "legs" and "qty" in record and not _valid_quantity(record["qty"]):
                record["qty_unavailable"] = True
        for key in ("schema_version", "mode", "scan_id", "report_run_id",
                    "report_generation", "report_persistence", "candidates",
                    "symbol", "contract", "contractDetails", "alternatives",
                    "spreadType", "legs", "right", "strike", "expiry", "qty", "action"):
            child = f"{path}.{key}"
            marker = key + "_unavailable"
            if (child in flagged or record.get(marker, False) is not False
                    or (parent_blocked and key in record)):
                record[marker] = True
                if unavailable is not None:
                    unavailable.append(child)
        if kind == "candidates":
            visit(record.get("contractDetails"), path + ".contractDetails", "details",
                  record.get("contractDetails_unavailable", False))
        for key in children.get(kind, ()):
            rows = record.get(key)
            if type(rows) is list:
                for index, row in enumerate(rows):
                    slot = f"{path}.{key}[{index}]"
                    if slot in flagged:
                        rows[index] = None
                    else:
                        visit(row, slot, key, record.get(key + "_unavailable", False))

    visit(raw, "result", "result")


def projection_text(raw, *, mode, unavailable):
    """Apply refusal markers and authorize exact text on a private result copy."""
    if mode != "options":
        return {}
    try:
        _apply_paths(raw, unavailable=unavailable)
    except _Unavailable:
        # A corrupt marker list cannot establish which identity fields are safe.
        if type(raw) is dict:
            raw.pop("fields_unavailable", None)
            raw.pop("fields_unavailable_unavailable", None)
            raw["candidates_unavailable"] = True
            _apply_paths(raw, unavailable=unavailable)
        return {}
    allowed = {}

    def add_legs(base, spread):
        if spread:
            for leg in spread.legs:
                if leg.identity:
                    allowed[f"{base}.legs[{leg.index}].expiry"] = leg.identity.expiry

    for row in validate_option_identity(raw, mode=mode).candidates:
        base = f"result.candidates[{row.index}]"
        # A primary may be independent of a declared spread. Keep its evidence
        # only if the existing non-single gate will still see that declaration.
        record = raw["candidates"][row.index]
        explicit_spread = (isinstance(record, dict)
                           and record.get("spreadType") in ("bear_put", "bear_call")
                           and record.get("spreadType_unavailable", False) is False)
        if row.selected.identity and (not row.spread.reason or explicit_spread):
            allowed[base + ".contract"] = row.selected.label
            allowed[base + ".contractDetails.expiry"] = row.selected.identity.expiry
        add_legs(base, row.spread)
        for alt in row.alternatives:
            slot = f"{base}.alternatives[{alt.index}]"
            if alt.identity:
                allowed[slot + ".expiry"] = alt.identity.expiry
            add_legs(slot, alt.spread)
    return allowed


def read_option_identity(source: bytes | str, *, mode: str) -> Result:
    """Inspect an original serialized result before model defaults or coercion."""
    if mode != "options":
        return Result(reason="unsupported")
    try:
        raw = _decode(source)
        _apply_paths(raw)
        return validate_option_identity(raw, mode=mode)
    except _Unavailable as error:
        return Result(reason=error.reason)


def _require(record, **expected):
    for key, value in expected.items():
        actual = _field(record, key)
        if type(actual) is not type(value) or actual != value:
            raise _Unavailable("conflict")


def _differences(a: Identity | None, b: Identity | None) -> tuple[Part, ...]:
    """What two copies' identities disagree about; a side without one names nothing."""
    return () if a is None or b is None else differing_parts(a, b)


def _agree_spread(left, right):
    if left == right:
        return left
    if left is None or right is None or len(left.legs) != len(right.legs):
        return Spread(reason="conflict")
    legs = tuple(a if a == b else Leg(a.index, reason="conflict",
                                      parts=_differences(a.identity, b.identity))
                 for a, b in zip(left.legs, right.legs, strict=True))
    return Spread(legs=legs, reason="conflict",
                  parts=ordered_parts(*(leg.parts for leg in legs)))


def _agree_alternative(left, right):
    if left == right:
        return left
    spread = _agree_spread(left.spread, right.spread)
    return Alternative(left.index, spread=spread, reason="conflict",
                       parts=ordered_parts(_differences(left.identity, right.identity),
                                           spread.parts if spread else ()))


def _agree(left, right):
    selected = left.selected
    if left.selected != right.selected:
        selected = Selection(reason="conflict", parts=_differences(left.selected.identity,
                                                                   right.selected.identity))
    spread = _agree_spread(left.spread, right.spread)
    if (left.alternatives_reason != right.alternatives_reason
            or len(left.alternatives) != len(right.alternatives)):
        return Candidate(left.index, selected, spread, alternatives_reason="conflict")
    slots = tuple(_agree_alternative(a, b)
                  for a, b in zip(left.alternatives, right.alternatives, strict=True))
    return Candidate(left.index, selected, spread, slots, left.alternatives_reason)


def read_linked_option_identity(source: bytes | str, envelope: bytes | str, *,
                                run_id: str, generation: int) -> Result:
    """Compare original job/schedule and report bytes against a trusted Options revision.

    This is read-only evidence. Agreement does not grant action eligibility.
    """
    if type(run_id) is not str or not run_id or type(generation) is not int or generation < 1:
        return Result(reason="malformed")
    try:
        report = _decode(envelope)
        _require(report, schema_version=1, category="options", run_id=run_id,
                 generation=generation, status="complete", persistence="saved")
        scan_id = _field(_field(report, "result"), "scan_id")
        if type(scan_id) is not str or not scan_id:
            return Result(reason="malformed")
        copies = []
        for raw in (_decode(source), _field(report, "result")):
            _apply_paths(raw)
            _require(raw, scan_id=scan_id, report_run_id=run_id, report_generation=generation,
                     report_persistence="saved")
            view = validate_option_identity(raw, mode="options")
            if view.reason:
                return view
            copies.append(view.candidates)
        left, right = copies
        if len(left) != len(right):
            return Result(reason="conflict")
        return Result(tuple(_agree(a, b) for a, b in zip(left, right, strict=True)))
    except _Unavailable as error:
        return Result(reason=error.reason)
