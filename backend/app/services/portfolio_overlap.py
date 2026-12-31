"""Pure, read-only portfolio overlap and exposure-uncertainty primitives (P07.2 T1).

This module is strictly informational: it introduces zero new vetoes and never
alters enforceable risk checks, ExposureBook reservations, or order eligibility.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Final, Literal, Mapping, Sequence

from app.data.option_symbol import option_right
from app.data.strike import parse_strike_text
from app.services.portfolio_exposure import _uncovered_notional, capacity_positions
from app.services.portfolio_risk import PortfolioPosition
from app.services.premium_stop import is_short_stock_position

ENFORCEABLE_RULES_CHANGED: Final[bool] = False

InstrumentKind = Literal["stock", "call", "put", "unknown"]
ContractFormat = Literal["stock_pipe", "option_pipe", "option_occ", "unknown"]
MultiplierSource = Literal["explicit", "stock_suffix", "option_format", "unknown"]
HoldingSource = Literal["position", "hold", "manual", "scenario"]
Severity = Literal["error", "warning", "info"]
FxStatus = Literal[
    "identity",
    "converted",
    "missing_base_currency",
    "missing_currency",
    "fx_base_currency_mismatch",
    "missing_fx_conversion",
]
FxAgeStatus = Literal["ok", "unknown", "naive_timestamp", "clock_skew"]
QuoteAgeStatus = Literal["ok", "unknown", "clock_skew"]
CapitalAtRiskBasis = Literal[
    "stock_notional",
    "long_option_premium",
    "uncovered_hold_notional",
]

# Symbol pattern mirrors app.data.option_identity._symbol (allows dot/dash/caret
# tickers such as BRK.B and BF.B). ASCII digits only for dates and OCC fields.
_STOCK_PIPE_RE = re.compile(r"^([A-Z][A-Z0-9.^-]{0,14})\|STOCK$")
_OPTION_PIPE_RE = re.compile(
    r"^([A-Z][A-Z0-9.^-]{0,14})\|([^|]+)\|([0-9]{4}-[0-9]{2}-[0-9]{2})\|([CP])$"
)
_OCC_RE = re.compile(
    r"^([A-Z]{1,6})([0-9]{2})([0-9]{2})([0-9]{2})([CP])([0-9]{8})$"
)
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    severity: Severity
    message: str
    holding_ids: tuple[str, ...] = ()
    symbol: str | None = None


@dataclass(frozen=True)
class ParsedContract:
    contract_id: str
    instrument_kind: InstrumentKind
    parsed_symbol: str | None
    format: ContractFormat
    strike: int | float | None = None
    expiry: str | None = None
    right: Literal["C", "P"] | None = None


@dataclass(frozen=True)
class FxRates:
    base_currency: str
    rates_to_base: Mapping[str, float]
    as_of: datetime | None = None


@dataclass(frozen=True)
class HoldingInput:
    holding_id: str
    symbol: str
    contract_id: str
    signed_qty: int | None
    unit_price: float | None = None
    currency: str | None = None
    multiplier: int | None = None
    underlying_price: float | None = None
    option_delta: float | None = None
    quote_as_of: datetime | None = None
    price_basis: str | None = None
    source: HoldingSource = "position"
    saved_rec_id: str | None = None
    residual_notional_override: float | None = None
    signed_qty_reason: str | None = None
    coverage_verified: bool = False
    upstream_issues: tuple[ValidationIssue, ...] = ()


@dataclass(frozen=True)
class OrmHoldingsBundle:
    holdings: list[HoldingInput]
    enforceable_positions: list[PortfolioPosition]
    issues: list[ValidationIssue]


@dataclass(frozen=True)
class EvaluatedHolding:
    holding_id: str
    symbol: str
    contract_id: str
    source: HoldingSource
    instrument_kind: InstrumentKind
    format: ContractFormat
    mismatched_parsed_symbol: str | None
    signed_qty: int | None
    unit_price: float | None
    currency: str | None
    base_currency: str | None
    multiplier: int | None
    multiplier_source: MultiplierSource
    fx_rate: float | None
    fx_status: FxStatus
    fx_age_status: FxAgeStatus
    quote_age_s: float | None
    quote_age_status: QuoteAgeStatus
    price_basis: str
    signed_notional_base: float | None
    abs_notional_base: float | None
    capital_at_risk_base: float | None
    capital_at_risk_basis: CapitalAtRiskBasis | None
    delta_dollars_base: float | None
    directional_sign: Literal[1, -1] | None
    is_residual_hold: bool
    residual_notional_override: float | None
    saved_rec_id: str | None
    unknown_reason: str | None
    issues: tuple[ValidationIssue, ...] = ()


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _coerce_positive_finite_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, Decimal):
        if not value.is_finite() or value <= 0:
            return None
        num = float(value)
        return num if math.isfinite(num) and num > 0 else None
    if isinstance(value, (int, float)):
        num = float(value)
        return num if math.isfinite(num) and num > 0 else None
    return None


def _normalize_currency(code: Any) -> str | None:
    if not isinstance(code, str):
        return None
    normalized = code.strip().upper()
    return normalized if _CURRENCY_RE.fullmatch(normalized) else None


def _is_aware_datetime(dt: Any) -> bool:
    return isinstance(dt, datetime) and dt.tzinfo is not None and dt.utcoffset() is not None


def _normalize_price_basis(basis: Any) -> str:
    if isinstance(basis, str):
        stripped = basis.strip()
        if stripped:
            return stripped
    return "unknown"


def _parse_iso_date(text: str) -> str | None:
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        return None
    return text if parsed.isoformat() == text else None


def parse_contract(contract_id: str) -> ParsedContract:
    """Parse exact repo stock-pipe, option-pipe, or OCC contract formats.

    Never strips whitespace or accepts transposed pipe fields. Anything that
    fails strict format, calendar-date, or positive-strike checks is returned
    as ``instrument_kind="unknown"`` with ``parsed_symbol=None``.
    """
    if not isinstance(contract_id, str):
        raw = "" if contract_id is None else str(contract_id)
        return ParsedContract(
            contract_id=raw,
            instrument_kind="unknown",
            parsed_symbol=None,
            format="unknown",
        )

    stock_match = _STOCK_PIPE_RE.fullmatch(contract_id)
    if stock_match is not None:
        return ParsedContract(
            contract_id=contract_id,
            instrument_kind="stock",
            parsed_symbol=stock_match.group(1),
            format="stock_pipe",
        )

    pipe_match = _OPTION_PIPE_RE.fullmatch(contract_id)
    if pipe_match is not None:
        symbol, strike_text, expiry_text, right_text = pipe_match.groups()
        expiry = _parse_iso_date(expiry_text)
        if expiry is not None:
            try:
                strike = parse_strike_text(strike_text)
            except (TypeError, ValueError):
                strike = None
            if strike is not None and math.isfinite(float(strike)) and 0 < float(strike) <= 99999.999:
                right: Literal["C", "P"] = "C" if right_text == "C" else "P"
                return ParsedContract(
                    contract_id=contract_id,
                    instrument_kind="call" if right == "C" else "put",
                    parsed_symbol=symbol,
                    format="option_pipe",
                    strike=strike,
                    expiry=expiry,
                    right=right,
                )

    occ_match = _OCC_RE.fullmatch(contract_id)
    if occ_match is not None:
        symbol, yy_s, mm_s, dd_s, _right_text, strike_millis_s = occ_match.groups()
        strike_millis = int(strike_millis_s)
        if strike_millis > 0:
            try:
                expiry_date = date(2000 + int(yy_s), int(mm_s), int(dd_s))
            except ValueError:
                expiry_date = None
            if expiry_date is not None:
                right = option_right(contract_id)
                strike_val = strike_millis / 1000.0
                strike_out: int | float = int(strike_val) if strike_val.is_integer() else strike_val
                return ParsedContract(
                    contract_id=contract_id,
                    instrument_kind="call" if right == "C" else "put",
                    parsed_symbol=symbol,
                    format="option_occ",
                    strike=strike_out,
                    expiry=expiry_date.isoformat(),
                    right=right,
                )

    return ParsedContract(
        contract_id=contract_id,
        instrument_kind="unknown",
        parsed_symbol=None,
        format="unknown",
    )


def holdings_from_orm(
    rows: Sequence[Any],
    holds: Sequence[Any] = (),
    *,
    currency: str | None = None,
    quote_as_of: datetime | None = None,
    price_basis: str = "entry",
) -> OrmHoldingsBundle:
    """Translate ORM ``PortfolioPositionModel`` and ``ExposureHold`` rows.

    - Prefixes IDs with ``pos:{rec_id}`` and ``hold:{attempt_id}`` so tables
      cannot collide.
    - Detects duplicate ``rec_id`` and ``attempt_id`` before building any lookup
      catalog; when duplicates exist, ``enforceable_positions`` is left empty
      rather than delegating to ``capacity_positions``'s silent dict overwrite.
    - Translates Bearish ``|STOCK`` rows (via ``is_short_stock_position``) to
      negative ``signed_qty`` while keeping Bearish options as long puts.
    - Preserves negative ORM ``qty`` (with warning) and flags ambiguous
      double-negative Bearish ``|STOCK`` rows.
    - Reuses ``portfolio_exposure._uncovered_notional`` for hold residuals,
      emitting a dollar-residual hold whenever partial qty coverage or a
      price-gap residual exists.
    """
    issues: list[ValidationIssue] = []
    holdings: list[HoldingInput] = []

    rec_id_counts = Counter(str(getattr(row, "rec_id", "") or "") for row in rows)
    attempt_id_counts = Counter(str(getattr(hold, "attempt_id", "") or "") for hold in holds)

    duplicate_rec_ids = {rid for rid, count in rec_id_counts.items() if count > 1}
    duplicate_attempt_ids = {aid for aid, count in attempt_id_counts.items() if count > 1}

    for rid in sorted(duplicate_rec_ids):
        issues.append(
            ValidationIssue(
                code="duplicate_holding_id",
                severity="error",
                message=f"Duplicate ORM rec_id {rid!r} found ({rec_id_counts[rid]} rows).",
                holding_ids=(f"pos:{rid}",),
            )
        )
    for aid in sorted(duplicate_attempt_ids):
        issues.append(
            ValidationIssue(
                code="duplicate_holding_id",
                severity="error",
                message=f"Duplicate ExposureHold attempt_id {aid!r} found ({attempt_id_counts[aid]} rows).",
                holding_ids=(f"hold:{aid}",),
            )
        )

    # Build lookup catalog strictly from non-duplicate rec_ids only.
    catalog: dict[str, Any] = {}
    for row in rows:
        rid = str(getattr(row, "rec_id", "") or "")
        if rid and rid not in duplicate_rec_ids:
            catalog[rid] = row

    for row in rows:
        rec_id = str(getattr(row, "rec_id", "") or "")
        holding_id = f"pos:{rec_id}"
        symbol = str(getattr(row, "symbol", "") or "")
        contract_id = str(getattr(row, "contract", "") or "")
        direction = getattr(row, "direction", None)
        raw_qty = getattr(row, "qty", None)
        unit_price = _coerce_positive_finite_float(getattr(row, "entry_price", None))
        parsed = parse_contract(contract_id)
        row_issues: list[ValidationIssue] = []

        signed_qty: int | None = None
        signed_qty_reason: str | None = None

        if not _is_strict_int(raw_qty) or raw_qty == 0:
            signed_qty_reason = "invalid_signed_qty"
            row_issues.append(
                ValidationIssue(
                    code="invalid_signed_qty",
                    severity="error",
                    message=f"ORM row {holding_id} has invalid qty {raw_qty!r}.",
                    holding_ids=(holding_id,),
                    symbol=symbol or None,
                )
            )
        elif raw_qty > 0:
            if parsed.format == "stock_pipe":
                if is_short_stock_position(contract_id, direction):
                    signed_qty = -raw_qty
                elif direction == "Bullish":
                    signed_qty = raw_qty
                else:
                    signed_qty_reason = "invalid_direction"
                    row_issues.append(
                        ValidationIssue(
                            code="invalid_direction",
                            severity="error",
                            message=(
                                f"Stock row {holding_id} has unsupported direction {direction!r}."
                            ),
                            holding_ids=(holding_id,),
                            symbol=symbol or None,
                        )
                    )
            elif parsed.format in ("option_pipe", "option_occ"):
                # Bearish option rows in this repo are long puts, never short calls.
                signed_qty = raw_qty
                if (parsed.instrument_kind == "call" and direction == "Bearish") or (
                    parsed.instrument_kind == "put" and direction == "Bullish"
                ):
                    row_issues.append(
                        ValidationIssue(
                            code="direction_contract_mismatch",
                            severity="warning",
                            message=(
                                f"Option row {holding_id} has direction {direction!r} "
                                f"for {parsed.instrument_kind}; kept as long option."
                            ),
                            holding_ids=(holding_id,),
                            symbol=symbol or None,
                        )
                    )
            else:
                signed_qty = raw_qty
        else:
            # Never silently drop negative ORM qty.
            if is_short_stock_position(contract_id, direction):
                signed_qty_reason = "ambiguous_short_sign"
                row_issues.append(
                    ValidationIssue(
                        code="ambiguous_short_sign",
                        severity="error",
                        message=(
                            f"Stock row {holding_id} combines Bearish direction with "
                            f"negative qty {raw_qty}."
                        ),
                        holding_ids=(holding_id,),
                        symbol=symbol or None,
                    )
                )
            else:
                signed_qty = raw_qty
                row_issues.append(
                    ValidationIssue(
                        code="negative_orm_qty",
                        severity="warning",
                        message=f"ORM row {holding_id} has negative qty {raw_qty}; preserved.",
                        holding_ids=(holding_id,),
                        symbol=symbol or None,
                    )
                )

        issues.extend(row_issues)
        holdings.append(
            HoldingInput(
                holding_id=holding_id,
                symbol=symbol,
                contract_id=contract_id,
                signed_qty=signed_qty,
                unit_price=unit_price,
                currency=currency,
                quote_as_of=quote_as_of,
                price_basis=price_basis,
                source="position",
                signed_qty_reason=signed_qty_reason,
                upstream_issues=tuple(row_issues),
            )
        )

    for hold in holds:
        attempt_id = str(getattr(hold, "attempt_id", "") or "")
        holding_id = f"hold:{attempt_id}"
        instrument = str(getattr(hold, "instrument", "") or "")
        parsed = parse_contract(instrument)
        symbol = parsed.parsed_symbol if parsed.parsed_symbol is not None else ""
        saved_rec_id_raw = getattr(hold, "saved_rec_id", None)
        saved_rec_id = str(saved_rec_id_raw) if saved_rec_id_raw else None
        row_issues = []

        linked_row = None
        if saved_rec_id:
            if saved_rec_id in duplicate_rec_ids:
                # Duplicate rec_id already recorded as an error; do not guess which row backs it.
                linked_row = None
            else:
                linked_row = catalog.get(saved_rec_id)
                if linked_row is None:
                    row_issues.append(
                        ValidationIssue(
                            code="unmatched_coverage_ref",
                            severity="warning",
                            message=(
                                f"Hold {holding_id} references missing pos:{saved_rec_id}; "
                                "keeping full hold notional uncovered."
                            ),
                            holding_ids=(holding_id,),
                            symbol=symbol or None,
                        )
                    )
                else:
                    linked_qty = getattr(linked_row, "qty", None)
                    if _is_strict_int(linked_qty) and linked_qty < 0:
                        row_issues.append(
                            ValidationIssue(
                                code="negative_linked_qty",
                                severity="warning",
                                message=(
                                    f"Hold {holding_id} links to pos:{saved_rec_id} with "
                                    f"negative qty {linked_qty}; full hold remains uncovered."
                                ),
                                holding_ids=(holding_id, f"pos:{saved_rec_id}"),
                                symbol=symbol or None,
                            )
                        )

        remaining = _uncovered_notional(hold, linked_row)
        if remaining <= 0:
            issues.extend(row_issues)
            continue

        try:
            limit_dec = Decimal(str(getattr(hold, "limit_price", None)))
            unit_price = _coerce_positive_finite_float(limit_dec)
        except InvalidOperation:
            unit_price = None

        try:
            hold_notional = Decimal(str(getattr(hold, "notional", None)))
        except InvalidOperation:
            hold_notional = None

        raw_mult = getattr(hold, "multiplier", None)
        hold_mult = raw_mult if (_is_strict_int(raw_mult) or isinstance(raw_mult, bool)) else None
        raw_qty = getattr(hold, "quantity", None)
        hold_qty = raw_qty if _is_strict_int(raw_qty) else None
        coverage_qty = int(getattr(hold, "coverage_quantity", 0) or 0)
        linked_qty_int = (
            int(getattr(linked_row, "qty", 0) or 0) if linked_row is not None else 0
        )
        zero_retained_coverage = (
            linked_row is None or coverage_qty <= 0 or linked_qty_int <= 0
        )

        issues.extend(row_issues)
        if (
            zero_retained_coverage
            and hold_notional is not None
            and remaining == hold_notional
        ):
            valid_qty = hold_qty if (hold_qty is not None and hold_qty > 0) else None
            holdings.append(
                HoldingInput(
                    holding_id=holding_id,
                    symbol=symbol,
                    contract_id=instrument,
                    signed_qty=valid_qty,
                    unit_price=unit_price,
                    currency=currency,
                    multiplier=hold_mult,
                    quote_as_of=quote_as_of,
                    price_basis="limit",
                    source="hold",
                    saved_rec_id=saved_rec_id,
                    signed_qty_reason=None if valid_qty is not None else "invalid_signed_qty",
                    coverage_verified=True,
                    upstream_issues=tuple(row_issues),
                )
            )
        else:
            holdings.append(
                HoldingInput(
                    holding_id=holding_id,
                    symbol=symbol,
                    contract_id=instrument,
                    signed_qty=None,
                    unit_price=unit_price,
                    currency=currency,
                    multiplier=hold_mult,
                    quote_as_of=quote_as_of,
                    price_basis="limit",
                    source="hold",
                    saved_rec_id=saved_rec_id,
                    residual_notional_override=float(remaining),
                    signed_qty_reason="hold_dollar_residual",
                    coverage_verified=True,
                    upstream_issues=tuple(row_issues),
                )
            )

    enforceable_positions: list[PortfolioPosition]
    if duplicate_rec_ids or duplicate_attempt_ids:
        enforceable_positions = []
    else:
        enforceable_positions = capacity_positions(rows, holds)

    return OrmHoldingsBundle(
        holdings=holdings,
        enforceable_positions=enforceable_positions,
        issues=issues,
    )


def evaluate_holding(
    holding: HoldingInput,
    *,
    base_currency: str = "USD",
    fx_rates: FxRates | None = None,
    now_utc: datetime | None = None,
) -> EvaluatedHolding:
    """Resolve contract parsing, FX, multiplier, quote age, and dual exposures."""
    symbol = holding.symbol.strip().upper() if isinstance(holding.symbol, str) else ""
    parsed = parse_contract(holding.contract_id)
    row_issues: list[ValidationIssue] = list(holding.upstream_issues)

    symbol_mismatch = parsed.parsed_symbol is not None and parsed.parsed_symbol != symbol
    mismatched_parsed_symbol = parsed.parsed_symbol if symbol_mismatch else None
    instrument_kind: InstrumentKind = "unknown" if symbol_mismatch else parsed.instrument_kind
    contract_format: ContractFormat = "unknown" if symbol_mismatch else parsed.format

    if symbol_mismatch:
        row_issues.append(
            ValidationIssue(
                code="symbol_contract_mismatch",
                severity="warning",
                message=(
                    f"Holding {holding.holding_id} symbol {symbol!r} disagrees with "
                    f"contract symbol {parsed.parsed_symbol!r}."
                ),
                holding_ids=(holding.holding_id,),
                symbol=symbol or None,
            )
        )

    # Multiplier resolution (never silently default unknown formats to 100).
    multiplier: int | None
    multiplier_source: MultiplierSource
    multiplier_reason: str | None = None
    if holding.multiplier is not None:
        multiplier_source = "explicit"
        if _is_strict_int(holding.multiplier) and holding.multiplier > 0:
            multiplier = holding.multiplier
        else:
            multiplier = None
            multiplier_reason = "invalid_multiplier"
    elif parsed.format == "stock_pipe":
        multiplier = 1
        multiplier_source = "stock_suffix"
    elif parsed.format in ("option_pipe", "option_occ"):
        multiplier = 100
        multiplier_source = "option_format"
    else:
        multiplier = None
        multiplier_source = "unknown"
        multiplier_reason = "missing_multiplier"

    # Signed quantity vs dollar-residual hold.
    is_residual = holding.residual_notional_override is not None
    if is_residual:
        valid_signed_qty: int | None = None
        qty_reason: str | None = "hold_dollar_residual"
    elif _is_strict_int(holding.signed_qty) and holding.signed_qty != 0:
        valid_signed_qty = holding.signed_qty
        qty_reason = None
    else:
        valid_signed_qty = None
        qty_reason = holding.signed_qty_reason or "invalid_signed_qty"

    # Currency and FX conversion.
    norm_base = _normalize_currency(base_currency)
    norm_curr = _normalize_currency(holding.currency)

    fx_age_status: FxAgeStatus
    if fx_rates is None or fx_rates.as_of is None:
        fx_age_status = "unknown"
    elif not _is_aware_datetime(fx_rates.as_of):
        fx_age_status = "naive_timestamp"
    elif _is_aware_datetime(now_utc) and (now_utc - fx_rates.as_of).total_seconds() < 0:
        fx_age_status = "clock_skew"
    else:
        fx_age_status = "ok"

    fx_rate: float | None
    fx_status: FxStatus
    if norm_base is None:
        fx_rate = None
        fx_status = "missing_base_currency"
    elif norm_curr is None:
        fx_rate = None
        fx_status = "missing_currency"
    elif norm_curr == norm_base:
        fx_rate = 1.0
        fx_status = "identity"
    elif fx_rates is None:
        fx_rate = None
        fx_status = "missing_fx_conversion"
    elif _normalize_currency(fx_rates.base_currency) != norm_base:
        fx_rate = None
        fx_status = "fx_base_currency_mismatch"
    else:
        raw_rate = fx_rates.rates_to_base.get(norm_curr)
        if _is_finite_number(raw_rate) and raw_rate > 0:
            fx_rate = float(raw_rate)
            fx_status = "converted"
        else:
            fx_rate = None
            fx_status = "missing_fx_conversion"

    # Quote age & price basis.
    price_basis = _normalize_price_basis(holding.price_basis)
    quote_age_s: float | None
    quote_age_status: QuoteAgeStatus
    if _is_aware_datetime(now_utc) and _is_aware_datetime(holding.quote_as_of):
        quote_age_s = (now_utc - holding.quote_as_of).total_seconds()
        quote_age_status = "clock_skew" if quote_age_s < 0 else "ok"
    else:
        quote_age_s = None
        quote_age_status = "unknown"

    valid_unit_price = (
        float(holding.unit_price)
        if (_is_finite_number(holding.unit_price) and holding.unit_price > 0)
        else None
    )
    valid_underlying_price = (
        float(holding.underlying_price)
        if (_is_finite_number(holding.underlying_price) and holding.underlying_price > 0)
        else None
    )
    valid_residual = (
        float(holding.residual_notional_override)
        if (
            _is_finite_number(holding.residual_notional_override)
            and holding.residual_notional_override > 0
        )
        else None
    )

    signed_notional_base: float | None = None
    abs_notional_base: float | None = None
    capital_at_risk_base: float | None = None
    capital_at_risk_basis: CapitalAtRiskBasis | None = None
    delta_dollars_base: float | None = None
    directional_sign: Literal[1, -1] | None = None
    unknown_reason: str | None = None

    if symbol_mismatch:
        unknown_reason = "symbol_contract_mismatch"
    else:
        notional_reason: str | None = None
        if is_residual:
            if valid_residual is not None and fx_rate is not None:
                abs_notional_base = valid_residual * fx_rate
                signed_notional_base = abs_notional_base
            elif fx_rate is None:
                notional_reason = fx_status
            else:
                notional_reason = "invalid_residual_notional"
        else:
            if (
                valid_signed_qty is not None
                and valid_unit_price is not None
                and multiplier is not None
                and fx_rate is not None
            ):
                signed_notional_base = valid_signed_qty * valid_unit_price * multiplier * fx_rate
                abs_notional_base = abs(signed_notional_base)
            elif valid_signed_qty is None:
                notional_reason = qty_reason
            elif valid_unit_price is None:
                notional_reason = "invalid_unit_price"
            elif multiplier is None:
                notional_reason = multiplier_reason
            else:
                notional_reason = fx_status

        capital_at_risk_reason: str | None = None
        if is_residual:
            if abs_notional_base is not None:
                capital_at_risk_base = abs_notional_base
                capital_at_risk_basis = "uncovered_hold_notional"
            else:
                capital_at_risk_reason = notional_reason
        elif instrument_kind == "stock":
            if abs_notional_base is not None:
                capital_at_risk_base = abs_notional_base
                capital_at_risk_basis = "stock_notional"
            else:
                capital_at_risk_reason = notional_reason
        elif instrument_kind in ("call", "put"):
            if valid_signed_qty is None:
                capital_at_risk_reason = qty_reason
            elif valid_signed_qty < 0:
                capital_at_risk_reason = "short_option_risk_unspecified"
            elif abs_notional_base is not None:
                capital_at_risk_base = abs_notional_base
                capital_at_risk_basis = "long_option_premium"
            else:
                capital_at_risk_reason = notional_reason
        else:
            capital_at_risk_reason = "unknown_instrument_kind"

        delta_reason: str | None = None
        if is_residual:
            delta_reason = "hold_dollar_residual"
        elif instrument_kind == "stock":
            ref_price = valid_underlying_price if valid_underlying_price is not None else valid_unit_price
            if (
                valid_signed_qty is not None
                and ref_price is not None
                and multiplier is not None
                and fx_rate is not None
            ):
                delta_dollars_base = valid_signed_qty * 1.0 * ref_price * multiplier * fx_rate
            elif valid_signed_qty is None:
                delta_reason = qty_reason
            elif ref_price is None:
                delta_reason = "invalid_unit_price"
            elif multiplier is None:
                delta_reason = multiplier_reason
            else:
                delta_reason = fx_status
        elif instrument_kind in ("call", "put"):
            raw_delta = holding.option_delta
            if raw_delta is None:
                delta_reason = "missing_contract_delta"
            elif not _is_finite_number(raw_delta):
                delta_reason = "invalid_option_delta"
            else:
                delta_val = float(raw_delta)
                in_bounds = (
                    (0.0 <= delta_val <= 1.0)
                    if instrument_kind == "call"
                    else (-1.0 <= delta_val <= 0.0)
                )
                if not in_bounds:
                    delta_reason = "invalid_option_delta"
                elif valid_underlying_price is None:
                    delta_reason = "missing_underlying_price"
                elif valid_signed_qty is None:
                    delta_reason = qty_reason
                elif multiplier is None:
                    delta_reason = multiplier_reason
                elif fx_rate is None:
                    delta_reason = fx_status
                else:
                    delta_dollars_base = (
                        valid_signed_qty * delta_val * valid_underlying_price * multiplier * fx_rate
                    )
        else:
            delta_reason = "unknown_instrument_kind"

        if not is_residual and valid_signed_qty is not None:
            if instrument_kind == "stock":
                directional_sign = 1 if valid_signed_qty > 0 else -1
            elif instrument_kind == "call":
                directional_sign = 1 if valid_signed_qty > 0 else -1
            elif instrument_kind == "put":
                directional_sign = -1 if valid_signed_qty > 0 else 1

        for candidate in (notional_reason, delta_reason, capital_at_risk_reason):
            if candidate is not None:
                unknown_reason = candidate
                break

    return EvaluatedHolding(
        holding_id=holding.holding_id,
        symbol=symbol,
        contract_id=holding.contract_id,
        source=holding.source,
        instrument_kind=instrument_kind,
        format=contract_format,
        mismatched_parsed_symbol=mismatched_parsed_symbol,
        signed_qty=valid_signed_qty,
        unit_price=valid_unit_price,
        currency=norm_curr,
        base_currency=norm_base,
        multiplier=multiplier,
        multiplier_source=multiplier_source,
        fx_rate=fx_rate,
        fx_status=fx_status,
        fx_age_status=fx_age_status,
        quote_age_s=quote_age_s,
        quote_age_status=quote_age_status,
        price_basis=price_basis,
        signed_notional_base=signed_notional_base,
        abs_notional_base=abs_notional_base,
        capital_at_risk_base=capital_at_risk_base,
        capital_at_risk_basis=capital_at_risk_basis,
        delta_dollars_base=delta_dollars_base,
        directional_sign=directional_sign,
        is_residual_hold=is_residual,
        residual_notional_override=valid_residual if is_residual else None,
        saved_rec_id=holding.saved_rec_id,
        unknown_reason=unknown_reason,
        issues=tuple(row_issues),
    )


def validate_holdings(holdings: Sequence[HoldingInput]) -> list[ValidationIssue]:
    """Validate duplicate IDs, multi-lot contracts, and unverified manual coverage."""
    issues: list[ValidationIssue] = []

    id_counts = Counter(h.holding_id for h in holdings if h.holding_id)
    for hid, count in sorted(id_counts.items()):
        if count > 1:
            issues.append(
                ValidationIssue(
                    code="duplicate_holding_id",
                    severity="error",
                    message=f"Duplicate holding_id {hid!r} appears {count} times.",
                    holding_ids=(hid,),
                )
            )

    lots_by_contract: dict[str, list[str]] = {}
    for h in holdings:
        if h.contract_id and h.holding_id:
            bucket = lots_by_contract.setdefault(h.contract_id, [])
            if h.holding_id not in bucket:
                bucket.append(h.holding_id)
    for contract_id, hids in sorted(lots_by_contract.items()):
        if len(hids) > 1:
            issues.append(
                ValidationIssue(
                    code="duplicate_contract_lots",
                    severity="info",
                    message=f"Multiple distinct lots share contract {contract_id!r}.",
                    holding_ids=tuple(hids),
                )
            )

    for h in holdings:
        if (
            h.saved_rec_id
            and h.residual_notional_override is None
            and not h.coverage_verified
        ):
            issues.append(
                ValidationIssue(
                    code="unverified_manual_coverage",
                    severity="warning",
                    message=(
                        f"Holding {h.holding_id} carries saved_rec_id={h.saved_rec_id!r} "
                        "without verified _uncovered_notional coverage."
                    ),
                    holding_ids=(h.holding_id,),
                    symbol=h.symbol.strip().upper() or None if isinstance(h.symbol, str) else None,
                )
            )

    return issues
