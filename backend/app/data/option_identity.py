"""Read-only identity checks for synthetic Options fixtures, independent of trading."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Literal

from app.data.strike import format_strike, parse_strike_text

Reason = Literal["missing", "flagged", "malformed", "conflict", "unsupported"]


@dataclass(frozen=True)
class Identity:
    symbol: str
    strike: int | float
    expiry: str
    right: str


@dataclass(frozen=True)
class Selection:
    identity: Identity | None = None
    label: str | None = None
    reason: Reason | None = None


@dataclass(frozen=True)
class Leg:
    index: int
    identity: Identity | None = None
    action: str | None = None
    qty: int | None = None
    reason: Reason | None = None


@dataclass(frozen=True)
class Spread:
    kind: str | None = None
    legs: tuple[Leg, ...] = ()
    reason: Reason | None = None


@dataclass(frozen=True)
class Alternative:
    index: int
    identity: Identity | None = None
    spread: Spread | None = None
    reason: Reason | None = None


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


class _Unavailable(Exception):
    """Stop at the nearest independently reportable slot."""

    def __init__(self, reason: Reason):
        super().__init__(reason)
        self.reason = reason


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


def _identity(record, symbol):
    strike = _field(record, "strike")
    expiry = _field(record, "expiry")
    right = _field(record, "right")
    if type(strike) not in (int, float) or not 0 < strike <= 99999.999:
        raise _Unavailable("malformed")
    if type(expiry) is not str or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", expiry):
        raise _Unavailable("malformed")
    if right not in ("C", "P"):
        raise _Unavailable("malformed")
    try:
        if date.fromisoformat(expiry).isoformat() != expiry:
            raise _Unavailable("malformed")
        if parse_strike_text(format_strike(strike)) != strike:
            raise _Unavailable("malformed")
    except ValueError:
        raise _Unavailable("malformed") from None
    return Identity(symbol, strike, expiry, right)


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
        if Identity(ticker, strike, expiry, right) != details:
            raise _Unavailable("conflict")
        return Selection(details, label)
    except _Unavailable as error:
        return Selection(reason=error.reason)


def _leg(index, record, symbol):
    try:
        identity = _identity(record, symbol)
        action = _field(record, "action")
        qty = _field(record, "qty")
        if action not in ("BUY", "SELL") or type(qty) is not int or qty <= 0:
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
                raise _Unavailable("conflict")
        return Spread(kind, legs)
    except _Unavailable as error:
        return Spread(legs=legs, reason=error.reason)


def _alternative(index, record, parent_symbol):
    try:
        if _symbol(record) != parent_symbol:
            raise _Unavailable("conflict")
    except _Unavailable as error:
        return Alternative(index, reason=error.reason)

    spread = _spread(record, parent_symbol)
    if spread.reason:
        return Alternative(index, spread=spread, reason=spread.reason)
    try:
        summary = _identity(record, parent_symbol)
        if spread.legs and spread.legs[0].identity != summary:
            raise _Unavailable("conflict")
        return Alternative(index, summary, spread)
    except _Unavailable as error:
        return Alternative(index, spread=spread, reason=error.reason)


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
    """Validate a decoded schema-v3 result in an explicitly supplied fixture mode."""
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
