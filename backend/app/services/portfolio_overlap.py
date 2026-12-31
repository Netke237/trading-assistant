"""Pure, read-only portfolio overlap and exposure-uncertainty engine (P07.2).

This module is strictly informational: it introduces zero new vetoes and never
alters enforceable risk checks, ExposureBook reservations, or order eligibility.
"""
from __future__ import annotations

import logging
import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Final, Literal, Mapping, Sequence

from app.data import index_lists, sector_map
from app.data.option_symbol import option_right
from app.data.strike import parse_strike_text
from app.services.portfolio_exposure import _uncovered_notional, capacity_positions
from app.services.portfolio_risk import PortfolioPosition, check_position_risk
from app.services.premium_stop import is_short_stock_position

logger = logging.getLogger(__name__)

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
    residual_sign: Literal[1, -1] | None = 1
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
        hold_mult = raw_mult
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
        is_stock_hold = parsed.format == "stock_pipe"
        is_option_hold = parsed.format in ("option_pipe", "option_occ")
        if is_option_hold:
            linked_residual_sign: Literal[1, -1] | None = 1
        elif is_stock_hold and linked_row is not None and linked_qty_int > 0:
            if is_short_stock_position(getattr(linked_row, "contract", None), getattr(linked_row, "direction", None)):
                linked_residual_sign = -1
            elif getattr(linked_row, "direction", None) == "Bullish":
                linked_residual_sign = 1
            else:
                linked_residual_sign = None
        else:
            linked_residual_sign = None

        if (
            zero_retained_coverage
            and hold_notional is not None
            and remaining == hold_notional
        ):
            if is_option_hold:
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
                # ExposureHold stores no action/direction column, and broker.py allows
                # SELL OPEN stock orders. Do not assume long when retained direction is unknown.
                unknown_dir_issue = ValidationIssue(
                    code="unknown_hold_direction",
                    severity="warning",
                    message=f"ExposureHold {attempt_id} lacks stored direction for non-option instrument {instrument!r}.",
                    holding_ids=(holding_id,),
                    symbol=symbol or None,
                )
                issues.append(unknown_dir_issue)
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
                        residual_sign=None,
                        signed_qty_reason="unknown_hold_direction",
                        coverage_verified=True,
                        upstream_issues=(*row_issues, unknown_dir_issue),
                    )
                )
        else:
            extra_issues: tuple[ValidationIssue, ...] = tuple(row_issues)
            res_reason = "hold_dollar_residual"
            if linked_residual_sign is None:
                unknown_dir_issue = ValidationIssue(
                    code="unknown_hold_direction",
                    severity="warning",
                    message=f"ExposureHold {attempt_id} residual lacks proven direction for {instrument!r}.",
                    holding_ids=(holding_id,),
                    symbol=symbol or None,
                )
                issues.append(unknown_dir_issue)
                extra_issues = (*extra_issues, unknown_dir_issue)
                res_reason = "unknown_hold_direction"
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
                    residual_sign=linked_residual_sign,
                    signed_qty_reason=res_reason,
                    coverage_verified=True,
                    upstream_issues=extra_issues,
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
    if symbol_mismatch:
        multiplier = None
        multiplier_source = "unknown"
        multiplier_reason = "symbol_contract_mismatch"
    elif holding.multiplier is not None:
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
    elif not _is_aware_datetime(now_utc):
        fx_age_status = "unknown"
    elif (now_utc - fx_rates.as_of).total_seconds() < 0:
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
                if holding.residual_sign == -1:
                    signed_notional_base = -abs_notional_base
                elif holding.residual_sign == 1:
                    signed_notional_base = abs_notional_base
                else:
                    signed_notional_base = None
                    notional_reason = "unknown_hold_direction"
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


# ── T2: Classification, returns/correlation, overlap buckets, risk baseline ─

BucketDimension = Literal["symbol", "sector", "industry", "portfolio"]
OverlapStatus = Literal[
    "none",
    "same_direction",
    "opposing",
    "mixed",
    "neutral_zero_delta",
    "unknown",
]
DirectionBasis = Literal["delta_dollars", "qualitative_sign", "unknown"]
OpposingEffect = Literal["offsets_to_flat", "reduces_exposure", "flips_direction", "unknown"]
QualitativeDirection = Literal["+1", "-1", "mixed", "unknown"]
CorrelationBasis = Literal["underlying_simple_returns", "identity"]
CorrelationStatus = Literal["evaluated", "incomplete", "unknown"]
BaselineStatus = Literal["evaluated", "unknown"]
HoldingsStatus = Literal["evaluated", "empty", "unknown"]

_ZERO_TOL_REL: Final[float] = 1e-9
_CORR_CLAMP_TOL: Final[float] = 1e-12


@dataclass(frozen=True)
class Classification:
    symbol: str
    sector: str | None = None
    sector_etf: str | None = None
    industry: str | None = None


@dataclass(frozen=True)
class ReturnObservation:
    prev_date_iso: str
    date_iso: str
    value: float


@dataclass(frozen=True)
class ReturnSeries:
    symbol: str
    returns: Sequence[ReturnObservation]
    adjustment_basis: str | None


@dataclass(frozen=True)
class ValidatedReturnSeries:
    symbol: str
    observations: tuple[ReturnObservation, ...]
    adjustment_basis: str | None
    valid: bool
    reason: str | None = None


@dataclass(frozen=True)
class CorrelationEntry:
    symbol: str
    correlation: float | None
    paired_count: int
    required_min_paired: int
    overlap_window_days: int
    window_start: str | None
    window_end: str | None
    adjustment_basis: str | None
    basis: CorrelationBasis
    is_same_symbol: bool = False
    reason: str | None = None


@dataclass(frozen=True)
class CorrelationSummary:
    status: CorrelationStatus
    basis: Literal["underlying_simple_returns"] = "underlying_simple_returns"
    reason: str | None = None
    overlap_window_days: int = 60
    min_paired_returns: int = 20
    window_start: str | None = None
    window_end: str | None = None
    entries: tuple[CorrelationEntry, ...] = ()
    peer_correlations: tuple[CorrelationEntry, ...] = ()
    max_abs_peer_correlation: float | None = None
    mean_peer_correlation: float | None = None
    missing_peer_symbols: tuple[str, ...] = ()


@dataclass(frozen=True)
class OverlapBucket:
    dimension: BucketDimension
    bucket_key: str | None
    member_ids: tuple[str, ...]
    unknown_member_ids: tuple[str, ...]
    incomplete_members: tuple[str, ...]
    confirmed_member_ids: tuple[str, ...]
    confirmed_only_qualitative_direction: QualitativeDirection
    classification_incomplete: bool
    overlap_status: OverlapStatus
    direction_basis: DirectionBasis
    opposing_effect: OpposingEffect | None
    existing_signed_notional_base: float | None
    existing_abs_notional_base: float | None
    existing_delta_dollars_base: float | None
    projected_signed_notional_base: float | None
    projected_delta_dollars_base: float | None
    delta_change_base: float | None
    existing_signed_notional_pct: float | None
    existing_abs_notional_pct: float | None
    existing_delta_dollars_pct: float | None
    projected_signed_notional_pct: float | None
    projected_delta_dollars_pct: float | None
    delta_change_pct: float | None
    unknown_reason: str | None = None


@dataclass(frozen=True)
class EnforceableBaseline:
    status: BaselineStatus
    reason: str | None = None
    approved: bool | None = None
    reasons: tuple[str, ...] = ()
    adjusted_size: int | None = None
    portfolio_exposure_pct: float | None = None
    judged_size: int | None = None
    max_contracts: int | None = None
    enforced: Literal[False] = False


@dataclass(frozen=True)
class PortfolioOverlapReport:
    base_currency: str | None
    portfolio_value_base: float | None
    holdings_status: HoldingsStatus
    holdings: tuple[EvaluatedHolding, ...]
    proposed: EvaluatedHolding | None
    symbol_bucket: OverlapBucket
    sector_bucket: OverlapBucket
    industry_bucket: OverlapBucket
    portfolio_bucket: OverlapBucket
    correlation: CorrelationSummary
    enforceable_baseline: EnforceableBaseline
    issues: tuple[ValidationIssue, ...]
    enforced: Literal[False] = False
    enforceable_rules_changed: Literal[False] = False


def _clean_label(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    if not stripped or stripped.lower() == "unknown":
        return None
    return stripped


def _dedupe_preserve_order(items: Sequence[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return tuple(out)


def _pct_of_portfolio(value: float | None, portfolio_value_base: float | None) -> float | None:
    if value is None or portfolio_value_base is None:
        return None
    return (value / portfolio_value_base) * 100.0


def load_classification_map(symbols: Sequence[str]) -> dict[str, Classification]:
    """Load sector and industry labels reusing ``sector_map`` and ``index_lists``.

    Missing, empty, or ``"Unknown"`` labels remain ``None``. Seed ``sp500.csv``
    carries no ``industry`` column; ``ndx100.csv`` and ``dow30.csv`` do.
    """
    industry_map: dict[str, str] = {}
    for name in index_lists.LIST_NAMES:
        try:
            rows = index_lists.load_rows(name)
        except index_lists.IndexListError as exc:
            logger.error("portfolio_overlap: index list %s is unavailable: %s", name, exc)
            continue
        for row in rows:
            sym = (row.get("symbol") or "").strip().upper()
            ind = _clean_label(row.get("industry"))
            if sym and ind is not None:
                industry_map.setdefault(sym, ind)

    for row in index_lists.read_retired():
        sym = (row.get("symbol") or "").strip().upper()
        ind = _clean_label(row.get("industry"))
        if sym and ind is not None:
            industry_map.setdefault(sym, ind)

    out: dict[str, Classification] = {}
    for raw_sym in symbols:
        if not isinstance(raw_sym, str):
            continue
        sym = raw_sym.strip().upper()
        if not sym or sym in out:
            continue
        raw_sector, raw_etf = sector_map.sector_for_symbol(sym)
        sector = _clean_label(raw_sector)
        sector_etf = raw_etf if (sector is not None and raw_etf) else None
        out[sym] = Classification(
            symbol=sym,
            sector=sector,
            sector_etf=sector_etf,
            industry=industry_map.get(sym),
        )
    return out


def validate_return_series(series: ReturnSeries) -> ValidatedReturnSeries:
    """Validate a ``ReturnSeries`` and sort observations ascending by ``date_iso``.

    Runs identically on both caller-supplied series and output of
    ``returns_from_closes``.
    """
    if not isinstance(series, ReturnSeries):
        return ValidatedReturnSeries(
            symbol="",
            observations=(),
            adjustment_basis=None,
            valid=False,
            reason="invalid_series",
        )
    symbol = series.symbol.strip().upper() if isinstance(series.symbol, str) else ""
    if not isinstance(series.adjustment_basis, str) or not series.adjustment_basis.strip():
        return ValidatedReturnSeries(
            symbol=symbol,
            observations=(),
            adjustment_basis=None,
            valid=False,
            reason="missing_adjustment_basis",
        )
    basis = series.adjustment_basis.strip()

    raw_returns = series.returns
    if raw_returns is None or isinstance(raw_returns, (str, bytes, dict)):
        return ValidatedReturnSeries(
            symbol=symbol,
            observations=(),
            adjustment_basis=basis,
            valid=False,
            reason="invalid_series",
        )

    seen_dates: set[str] = set()
    seen_pairs: set[tuple[str, str]] = set()
    cleaned: list[ReturnObservation] = []

    try:
        iterator = iter(raw_returns)
    except TypeError:
        return ValidatedReturnSeries(
            symbol=symbol,
            observations=(),
            adjustment_basis=basis,
            valid=False,
            reason="invalid_series",
        )

    for obs in iterator:
        if not isinstance(obs, ReturnObservation):
            return ValidatedReturnSeries(
                symbol=symbol,
                observations=(),
                adjustment_basis=basis,
                valid=False,
                reason="invalid_series",
            )
        prev_d = obs.prev_date_iso
        curr_d = obs.date_iso
        if (
            not isinstance(prev_d, str)
            or not isinstance(curr_d, str)
            or _parse_iso_date(prev_d) is None
            or _parse_iso_date(curr_d) is None
            or prev_d >= curr_d
        ):
            return ValidatedReturnSeries(
                symbol=symbol,
                observations=(),
                adjustment_basis=basis,
                valid=False,
                reason="invalid_series",
            )
        pair = (prev_d, curr_d)
        if curr_d in seen_dates or pair in seen_pairs:
            return ValidatedReturnSeries(
                symbol=symbol,
                observations=(),
                adjustment_basis=basis,
                valid=False,
                reason="duplicate_date",
            )
        if not _is_finite_number(obs.value):
            return ValidatedReturnSeries(
                symbol=symbol,
                observations=(),
                adjustment_basis=basis,
                valid=False,
                reason="non_finite_return",
            )
        seen_dates.add(curr_d)
        seen_pairs.add(pair)
        cleaned.append(ReturnObservation(prev_d, curr_d, float(obs.value)))

    cleaned.sort(key=lambda o: o.date_iso)
    for i in range(1, len(cleaned)):
        if cleaned[i].prev_date_iso < cleaned[i - 1].date_iso:
            return ValidatedReturnSeries(
                symbol=symbol,
                observations=(),
                adjustment_basis=basis,
                valid=False,
                reason="overlapping_interval",
            )
    return ValidatedReturnSeries(
        symbol=symbol,
        observations=tuple(cleaned),
        adjustment_basis=basis,
        valid=True,
        reason=None,
    )


def returns_from_closes(
    symbol: str,
    closes: Sequence[tuple[str, float]] | Mapping[str, float],
    *,
    adjustment_basis: str | None,
) -> ReturnSeries:
    """Compute simple returns ``(prev_date_iso, date_iso, (c_t - c_prev) / c_prev)``.

    Validates strict ISO calendar dates, rejects duplicate dates, and requires
    non-``bool`` finite positive closes and a non-empty ``adjustment_basis``.
    """
    if not isinstance(adjustment_basis, str) or not adjustment_basis.strip():
        raise ValueError("adjustment_basis must be a non-empty string")
    basis = adjustment_basis.strip()
    norm_symbol = symbol.strip().upper() if isinstance(symbol, str) else ""

    raw_items = list(closes.items()) if isinstance(closes, Mapping) else list(closes)
    seen_dates: set[str] = set()
    parsed_closes: list[tuple[str, float]] = []

    for entry in raw_items:
        if not isinstance(entry, (tuple, list)) or len(entry) != 2:
            raise ValueError(f"Expected (date_iso, close) pair, got {entry!r}")
        raw_date, raw_close = entry
        if not isinstance(raw_date, str) or _parse_iso_date(raw_date) is None:
            raise ValueError(f"Invalid ISO date {raw_date!r}")
        if raw_date in seen_dates:
            raise ValueError(f"Duplicate close date {raw_date!r}")
        if not _is_finite_number(raw_close) or raw_close <= 0:
            raise ValueError(f"Invalid close price {raw_close!r} for {raw_date!r}")
        seen_dates.add(raw_date)
        parsed_closes.append((raw_date, float(raw_close)))

    parsed_closes.sort(key=lambda item: item[0])
    observations: list[ReturnObservation] = []
    for i in range(1, len(parsed_closes)):
        prev_d, prev_c = parsed_closes[i - 1]
        curr_d, curr_c = parsed_closes[i]
        ret = (curr_c - prev_c) / prev_c
        if not math.isfinite(ret):
            raise ValueError(f"Non-finite return computed for {prev_d}->{curr_d}")
        observations.append(ReturnObservation(prev_d, curr_d, ret))

    return ReturnSeries(symbol=norm_symbol, returns=tuple(observations), adjustment_basis=basis)


def _compute_correlation_summary(
    *,
    holdings_provided: bool,
    evaluated_holdings: Sequence[EvaluatedHolding],
    proposed_ev: EvaluatedHolding | None,
    return_series: Mapping[str, ReturnSeries] | None,
    overlap_window_days: int,
    min_paired_returns: int,
    as_of_date: str | None,
) -> CorrelationSummary:
    if not _is_strict_int(overlap_window_days) or overlap_window_days < 2:
        raise ValueError("overlap_window_days must be an int >= 2")
    if (
        not _is_strict_int(min_paired_returns)
        or min_paired_returns < 2
        or min_paired_returns > overlap_window_days
    ):
        raise ValueError("min_paired_returns must be an int in [2, overlap_window_days]")
    if as_of_date is not None and (not isinstance(as_of_date, str) or _parse_iso_date(as_of_date) is None):
        raise ValueError("as_of_date must be a strict ISO YYYY-MM-DD string")

    if proposed_ev is None or not proposed_ev.symbol:
        return CorrelationSummary(
            status="unknown",
            reason="missing_proposed_symbol",
            overlap_window_days=overlap_window_days,
            min_paired_returns=min_paired_returns,
        )
    if proposed_ev.unknown_reason == "symbol_contract_mismatch":
        return CorrelationSummary(
            status="unknown",
            reason="symbol_contract_mismatch",
            overlap_window_days=overlap_window_days,
            min_paired_returns=min_paired_returns,
        )
    if not holdings_provided:
        return CorrelationSummary(
            status="unknown",
            reason="holdings_unknown",
            overlap_window_days=overlap_window_days,
            min_paired_returns=min_paired_returns,
        )
    if return_series is None:
        return CorrelationSummary(
            status="unknown",
            reason="missing_returns",
            overlap_window_days=overlap_window_days,
            min_paired_returns=min_paired_returns,
        )

    norm_series: dict[str, ReturnSeries | None] = {}
    colliding_symbols: set[str] = set()
    for raw_k, raw_v in return_series.items():
        if not isinstance(raw_k, str):
            continue
        k = raw_k.strip().upper()
        if not k:
            continue
        if k in norm_series:
            colliding_symbols.add(k)
            norm_series[k] = None
        else:
            norm_series[k] = raw_v

    prop_sym = proposed_ev.symbol
    mismatched_symbols: set[str] = set()
    missing_symbol_markers: list[str] = []
    for h in evaluated_holdings:
        if h.unknown_reason == "symbol_contract_mismatch":
            if h.symbol:
                mismatched_symbols.add(h.symbol)
            if h.mismatched_parsed_symbol:
                mismatched_symbols.add(h.mismatched_parsed_symbol)
        elif not h.symbol:
            missing_symbol_markers.append(f"<missing_symbol:{h.holding_id}>")
    holding_symbols = sorted(
        {h.symbol for h in evaluated_holdings if h.symbol} | mismatched_symbols
    )

    prop_raw = norm_series.get(prop_sym)
    prop_missing = prop_sym not in norm_series
    prop_collision = prop_sym in colliding_symbols
    if prop_collision:
        prop_validated = ValidatedReturnSeries(
            symbol=prop_sym, observations=(), adjustment_basis=None, valid=False, reason="invalid_series"
        )
    elif prop_missing or prop_raw is None:
        prop_validated = None
    else:
        prop_validated = validate_return_series(prop_raw)
        if prop_validated.valid and prop_validated.symbol != prop_sym:
            prop_validated = ValidatedReturnSeries(
                symbol=prop_validated.symbol,
                observations=(),
                adjustment_basis=prop_validated.adjustment_basis,
                valid=False,
                reason="series_symbol_mismatch",
            )

    if prop_validated is None or not prop_validated.valid:
        prop_fail_reason = "missing_returns" if prop_validated is None else (prop_validated.reason or "invalid_series")
        entries: list[CorrelationEntry] = []
        for sym in holding_symbols:
            if sym in mismatched_symbols:
                entries.append(
                    CorrelationEntry(
                        symbol=sym,
                        correlation=None,
                        paired_count=0,
                        required_min_paired=min_paired_returns,
                        overlap_window_days=overlap_window_days,
                        window_start=None,
                        window_end=None,
                        adjustment_basis=None,
                        basis="underlying_simple_returns",
                        is_same_symbol=(sym == prop_sym),
                        reason="symbol_contract_mismatch",
                    )
                )
            elif sym == prop_sym:
                entries.append(
                    CorrelationEntry(
                        symbol=sym,
                        correlation=1.0,
                        paired_count=0,
                        required_min_paired=min_paired_returns,
                        overlap_window_days=overlap_window_days,
                        window_start=None,
                        window_end=None,
                        adjustment_basis=None,
                        basis="identity",
                        is_same_symbol=True,
                        reason=None,
                    )
                )
            else:
                entries.append(
                    CorrelationEntry(
                        symbol=sym,
                        correlation=None,
                        paired_count=0,
                        required_min_paired=min_paired_returns,
                        overlap_window_days=overlap_window_days,
                        window_start=None,
                        window_end=None,
                        adjustment_basis=None,
                        basis="underlying_simple_returns",
                        is_same_symbol=False,
                        reason=prop_fail_reason,
                    )
                )
        entries_t = tuple(entries)
        peers_t = tuple(e for e in entries_t if not e.is_same_symbol and e.reason != "symbol_contract_mismatch")
        missing_peers = tuple(sorted(e.symbol for e in entries_t if e.correlation is None))
        return CorrelationSummary(
            status="unknown",
            reason=prop_fail_reason,
            overlap_window_days=overlap_window_days,
            min_paired_returns=min_paired_returns,
            window_start=None,
            window_end=None,
            entries=entries_t,
            peer_correlations=peers_t,
            max_abs_peer_correlation=None,
            mean_peer_correlation=None,
            missing_peer_symbols=missing_peers,
        )

    eligible = [
        o for o in prop_validated.observations
        if as_of_date is None or o.date_iso <= as_of_date
    ]
    selected = eligible[-overlap_window_days:]
    window_start = selected[0].date_iso if selected else None
    window_end = selected[-1].date_iso if selected else None
    prop_map = {(o.prev_date_iso, o.date_iso): o.value for o in selected}

    entries = []
    for sym in holding_symbols:
        if sym in mismatched_symbols:
            entries.append(
                CorrelationEntry(
                    symbol=sym,
                    correlation=None,
                    paired_count=0,
                    required_min_paired=min_paired_returns,
                    overlap_window_days=overlap_window_days,
                    window_start=window_start,
                    window_end=window_end,
                    adjustment_basis=prop_validated.adjustment_basis,
                    basis="underlying_simple_returns",
                    is_same_symbol=(sym == prop_sym),
                    reason="symbol_contract_mismatch",
                )
            )
            continue

        if sym == prop_sym:
            entries.append(
                CorrelationEntry(
                    symbol=sym,
                    correlation=1.0,
                    paired_count=len(selected),
                    required_min_paired=min_paired_returns,
                    overlap_window_days=overlap_window_days,
                    window_start=window_start,
                    window_end=window_end,
                    adjustment_basis=prop_validated.adjustment_basis,
                    basis="identity",
                    is_same_symbol=True,
                    reason=None,
                )
            )
            continue

        if sym in colliding_symbols:
            entries.append(
                CorrelationEntry(
                    symbol=sym,
                    correlation=None,
                    paired_count=0,
                    required_min_paired=min_paired_returns,
                    overlap_window_days=overlap_window_days,
                    window_start=window_start,
                    window_end=window_end,
                    adjustment_basis=None,
                    basis="underlying_simple_returns",
                    reason="invalid_series",
                )
            )
            continue

        peer_raw = norm_series.get(sym)
        if peer_raw is None:
            entries.append(
                CorrelationEntry(
                    symbol=sym,
                    correlation=None,
                    paired_count=0,
                    required_min_paired=min_paired_returns,
                    overlap_window_days=overlap_window_days,
                    window_start=window_start,
                    window_end=window_end,
                    adjustment_basis=None,
                    basis="underlying_simple_returns",
                    reason="missing_returns",
                )
            )
            continue

        peer_validated = validate_return_series(peer_raw)
        if peer_validated.valid and peer_validated.symbol != sym:
            entries.append(
                CorrelationEntry(
                    symbol=sym,
                    correlation=None,
                    paired_count=0,
                    required_min_paired=min_paired_returns,
                    overlap_window_days=overlap_window_days,
                    window_start=window_start,
                    window_end=window_end,
                    adjustment_basis=peer_validated.adjustment_basis,
                    basis="underlying_simple_returns",
                    reason="series_symbol_mismatch",
                )
            )
            continue
        if not peer_validated.valid:
            entries.append(
                CorrelationEntry(
                    symbol=sym,
                    correlation=None,
                    paired_count=0,
                    required_min_paired=min_paired_returns,
                    overlap_window_days=overlap_window_days,
                    window_start=window_start,
                    window_end=window_end,
                    adjustment_basis=peer_validated.adjustment_basis,
                    basis="underlying_simple_returns",
                    reason=peer_validated.reason or "invalid_series",
                )
            )
            continue

        if peer_validated.adjustment_basis != prop_validated.adjustment_basis:
            entries.append(
                CorrelationEntry(
                    symbol=sym,
                    correlation=None,
                    paired_count=0,
                    required_min_paired=min_paired_returns,
                    overlap_window_days=overlap_window_days,
                    window_start=window_start,
                    window_end=window_end,
                    adjustment_basis=peer_validated.adjustment_basis,
                    basis="underlying_simple_returns",
                    reason="basis_mismatch",
                )
            )
            continue

        if window_start is None or window_end is None:
            entries.append(
                CorrelationEntry(
                    symbol=sym,
                    correlation=None,
                    paired_count=0,
                    required_min_paired=min_paired_returns,
                    overlap_window_days=overlap_window_days,
                    window_start=None,
                    window_end=None,
                    adjustment_basis=prop_validated.adjustment_basis,
                    basis="underlying_simple_returns",
                    reason="insufficient_paired_returns",
                )
            )
            continue

        xs: list[float] = []
        ys: list[float] = []
        for obs in peer_validated.observations:
            if window_start <= obs.date_iso <= window_end:
                key = (obs.prev_date_iso, obs.date_iso)
                if key in prop_map:
                    xs.append(prop_map[key])
                    ys.append(obs.value)

        paired_count = len(xs)
        if paired_count < min_paired_returns:
            entries.append(
                CorrelationEntry(
                    symbol=sym,
                    correlation=None,
                    paired_count=paired_count,
                    required_min_paired=min_paired_returns,
                    overlap_window_days=overlap_window_days,
                    window_start=window_start,
                    window_end=window_end,
                    adjustment_basis=prop_validated.adjustment_basis,
                    basis="underlying_simple_returns",
                    reason="insufficient_paired_returns",
                )
            )
            continue

        # IEEE-754 safe constant-series guard before subtracting means.
        if all(v == xs[0] for v in xs) or all(v == ys[0] for v in ys):
            entries.append(
                CorrelationEntry(
                    symbol=sym,
                    correlation=None,
                    paired_count=paired_count,
                    required_min_paired=min_paired_returns,
                    overlap_window_days=overlap_window_days,
                    window_start=window_start,
                    window_end=window_end,
                    adjustment_basis=prop_validated.adjustment_basis,
                    basis="underlying_simple_returns",
                    reason="zero_variance",
                )
            )
            continue

        mx = math.fsum(xs) / paired_count
        my = math.fsum(ys) / paired_count
        dxs = [x - mx for x in xs]
        dys = [y - my for y in ys]
        ss_x = math.fsum(dx * dx for dx in dxs)
        ss_y = math.fsum(dy * dy for dy in dys)
        if ss_x == 0.0 or ss_y == 0.0:
            entries.append(
                CorrelationEntry(
                    symbol=sym,
                    correlation=None,
                    paired_count=paired_count,
                    required_min_paired=min_paired_returns,
                    overlap_window_days=overlap_window_days,
                    window_start=window_start,
                    window_end=window_end,
                    adjustment_basis=prop_validated.adjustment_basis,
                    basis="underlying_simple_returns",
                    reason="zero_variance",
                )
            )
            continue

        sxy = math.fsum(dx * dy for dx, dy in zip(dxs, dys))
        denom = math.sqrt(ss_x * ss_y)
        r = sxy / denom if denom != 0.0 and math.isfinite(denom) else math.nan
        if not math.isfinite(r) or abs(r) > 1.0 + _CORR_CLAMP_TOL:
            entries.append(
                CorrelationEntry(
                    symbol=sym,
                    correlation=None,
                    paired_count=paired_count,
                    required_min_paired=min_paired_returns,
                    overlap_window_days=overlap_window_days,
                    window_start=window_start,
                    window_end=window_end,
                    adjustment_basis=prop_validated.adjustment_basis,
                    basis="underlying_simple_returns",
                    reason="non_finite_correlation",
                )
            )
            continue
        if 1.0 < abs(r) <= 1.0 + _CORR_CLAMP_TOL:
            r = 1.0 if r > 0 else -1.0

        entries.append(
            CorrelationEntry(
                symbol=sym,
                correlation=r,
                paired_count=paired_count,
                required_min_paired=min_paired_returns,
                overlap_window_days=overlap_window_days,
                window_start=window_start,
                window_end=window_end,
                adjustment_basis=prop_validated.adjustment_basis,
                basis="underlying_simple_returns",
                reason=None,
            )
        )

    entries_t = tuple(entries)
    peers_t = tuple(e for e in entries_t if not e.is_same_symbol and e.reason != "symbol_contract_mismatch")
    missing_peers = tuple(
        sorted({e.symbol for e in entries_t if e.correlation is None} | set(missing_symbol_markers))
    )

    if missing_peers:
        return CorrelationSummary(
            status="incomplete",
            reason="missing_holding_symbol" if missing_symbol_markers else "incomplete_peer_correlations",
            overlap_window_days=overlap_window_days,
            min_paired_returns=min_paired_returns,
            window_start=window_start,
            window_end=window_end,
            entries=entries_t,
            peer_correlations=peers_t,
            max_abs_peer_correlation=None,
            mean_peer_correlation=None,
            missing_peer_symbols=missing_peers,
        )

    if peers_t:
        max_abs = max(abs(e.correlation) for e in peers_t if e.correlation is not None)
        mean_r = math.fsum(e.correlation for e in peers_t if e.correlation is not None) / len(peers_t)
    else:
        max_abs = None
        mean_r = None

    return CorrelationSummary(
        status="evaluated",
        reason=None,
        overlap_window_days=overlap_window_days,
        min_paired_returns=min_paired_returns,
        window_start=window_start,
        window_end=window_end,
        entries=entries_t,
        peer_correlations=peers_t,
        max_abs_peer_correlation=max_abs,
        mean_peer_correlation=mean_r,
        missing_peer_symbols=(),
    )


def _qualitative_direction(members: Sequence[EvaluatedHolding]) -> QualitativeDirection:
    if not members or any(m.directional_sign is None for m in members):
        return "unknown"
    signs = {m.directional_sign for m in members}
    if signs == {1, -1}:
        return "mixed"
    if signs == {1}:
        return "+1"
    if signs == {-1}:
        return "-1"
    return "unknown"


def _build_overlap_bucket(
    *,
    dimension: BucketDimension,
    holdings_provided: bool,
    evaluated_holdings: Sequence[EvaluatedHolding],
    proposed_ev: EvaluatedHolding | None,
    portfolio_value_base: float | None,
    cls_map: Mapping[str, Classification],
    duplicate_ids: set[str],
    scenario_invalid_reason: str | None,
) -> OverlapBucket:
    def _sector_of(sym: str | None) -> str | None:
        if not sym:
            return None
        cls = cls_map.get(sym)
        return _clean_label(cls.sector) if cls is not None else None

    def _industry_of(sym: str | None) -> str | None:
        if not sym:
            return None
        cls = cls_map.get(sym)
        return _clean_label(cls.industry) if cls is not None else None

    prop_sym = proposed_ev.symbol if (proposed_ev is not None and proposed_ev.symbol) else None
    if dimension == "portfolio":
        bucket_key: str | None = "portfolio"
    elif dimension == "symbol":
        bucket_key = prop_sym
    elif dimension == "sector":
        bucket_key = _sector_of(prop_sym) if (proposed_ev is not None and scenario_invalid_reason is None) else None
    else:
        bucket_key = _industry_of(prop_sym) if (proposed_ev is not None and scenario_invalid_reason is None) else None

    confirmed_members: list[EvaluatedHolding] = []
    mismatch_members: list[EvaluatedHolding] = []
    unclassified_members: list[EvaluatedHolding] = []

    if holdings_provided:
        for h in evaluated_holdings:
            is_mismatch = h.unknown_reason == "symbol_contract_mismatch"
            m_sym = h.mismatched_parsed_symbol

            if dimension == "portfolio":
                if is_mismatch:
                    mismatch_members.append(h)
                else:
                    confirmed_members.append(h)
            elif dimension == "symbol":
                if is_mismatch:
                    if bucket_key is None or h.symbol == bucket_key or m_sym == bucket_key:
                        mismatch_members.append(h)
                elif not h.symbol:
                    unclassified_members.append(h)
                elif bucket_key is not None and h.symbol == bucket_key:
                    confirmed_members.append(h)
            elif dimension == "sector":
                if is_mismatch:
                    s1 = _sector_of(h.symbol)
                    s2 = _sector_of(m_sym)
                    if (
                        bucket_key is None
                        or s1 is None
                        or s1 == bucket_key
                        or s2 is None
                        or s2 == bucket_key
                    ):
                        mismatch_members.append(h)
                else:
                    sec = _sector_of(h.symbol)
                    if sec is None:
                        unclassified_members.append(h)
                    elif bucket_key is not None and sec == bucket_key:
                        confirmed_members.append(h)
            else:  # industry
                if is_mismatch:
                    i1 = _industry_of(h.symbol)
                    i2 = _industry_of(m_sym)
                    if (
                        bucket_key is None
                        or i1 is None
                        or i1 == bucket_key
                        or i2 is None
                        or i2 == bucket_key
                    ):
                        mismatch_members.append(h)
                else:
                    ind = _industry_of(h.symbol)
                    if ind is None:
                        unclassified_members.append(h)
                    elif bucket_key is not None and ind == bucket_key:
                        confirmed_members.append(h)

    confirmed_ids = tuple(m.holding_id for m in confirmed_members)
    confirmed_qual = _qualitative_direction(confirmed_members)
    missing_symbol_incomplete = dimension == "symbol" and bool(unclassified_members)
    classification_incomplete = dimension in ("sector", "industry") and bool(unclassified_members)

    # Step 1: tainting / uncertainty conditions force unknown + None totals.
    step1_reason: str | None = None
    step1_incomplete: list[str] = []
    if not holdings_provided:
        step1_reason = "holdings_unknown"
    elif duplicate_ids:
        step1_reason = "duplicate_holding_id"
        step1_incomplete.extend(sorted(duplicate_ids))
    elif scenario_invalid_reason is not None:
        step1_reason = scenario_invalid_reason
    elif dimension in ("sector", "industry") and bucket_key is None:
        step1_reason = "missing_scenario_classification"
    elif mismatch_members:
        step1_reason = "symbol_contract_mismatch"
        step1_incomplete.extend(m.holding_id for m in mismatch_members)
        if classification_incomplete or missing_symbol_incomplete:
            step1_incomplete.extend(m.holding_id for m in unclassified_members)
    elif missing_symbol_incomplete:
        step1_reason = "missing_holding_symbol"
        step1_incomplete.extend(m.holding_id for m in unclassified_members)
    elif classification_incomplete:
        step1_reason = "incomplete_classification_coverage"
        step1_incomplete.extend(m.holding_id for m in unclassified_members)

    if step1_reason is not None:
        inc_t = _dedupe_preserve_order(step1_incomplete)
        all_member_ids = _dedupe_preserve_order(
            [m.holding_id for m in confirmed_members]
            + [m.holding_id for m in mismatch_members]
            + [m.holding_id for m in unclassified_members]
        )
        return OverlapBucket(
            dimension=dimension,
            bucket_key=bucket_key,
            member_ids=all_member_ids,
            unknown_member_ids=inc_t,
            incomplete_members=inc_t,
            confirmed_member_ids=confirmed_ids,
            confirmed_only_qualitative_direction=confirmed_qual,
            classification_incomplete=classification_incomplete,
            overlap_status="unknown",
            direction_basis="unknown",
            opposing_effect="unknown",
            existing_signed_notional_base=None,
            existing_abs_notional_base=None,
            existing_delta_dollars_base=None,
            projected_signed_notional_base=None,
            projected_delta_dollars_base=None,
            delta_change_base=None,
            existing_signed_notional_pct=None,
            existing_abs_notional_pct=None,
            existing_delta_dollars_pct=None,
            projected_signed_notional_pct=None,
            projected_delta_dollars_pct=None,
            delta_change_pct=None,
            unknown_reason=step1_reason,
        )

    assert proposed_ev is not None  # guaranteed by scenario_invalid_reason is None

    # Step 2: zero existing members in bucket.
    if not confirmed_members:
        scen_signed = proposed_ev.signed_notional_base
        scen_delta = proposed_ev.delta_dollars_base
        return OverlapBucket(
            dimension=dimension,
            bucket_key=bucket_key,
            member_ids=(),
            unknown_member_ids=(),
            incomplete_members=(),
            confirmed_member_ids=(),
            confirmed_only_qualitative_direction="unknown",
            classification_incomplete=False,
            overlap_status="none",
            direction_basis="unknown",
            opposing_effect=None,
            existing_signed_notional_base=0.0,
            existing_abs_notional_base=0.0,
            existing_delta_dollars_base=0.0,
            projected_signed_notional_base=scen_signed,
            projected_delta_dollars_base=scen_delta,
            delta_change_base=scen_delta,
            existing_signed_notional_pct=_pct_of_portfolio(0.0, portfolio_value_base),
            existing_abs_notional_pct=_pct_of_portfolio(0.0, portfolio_value_base),
            existing_delta_dollars_pct=_pct_of_portfolio(0.0, portfolio_value_base),
            projected_signed_notional_pct=_pct_of_portfolio(scen_signed, portfolio_value_base),
            projected_delta_dollars_pct=_pct_of_portfolio(scen_delta, portfolio_value_base),
            delta_change_pct=_pct_of_portfolio(scen_delta, portfolio_value_base),
            unknown_reason=(
                proposed_ev.unknown_reason
                if (scen_signed is None or scen_delta is None)
                else None
            ),
        )

    # Aggregate each monetary metric independently with tainting.
    bad_member_ids: list[str] = []
    first_metric_reason: str | None = None
    for m in confirmed_members:
        if (
            m.signed_notional_base is None
            or m.abs_notional_base is None
            or m.delta_dollars_base is None
            or m.directional_sign is None
        ):
            bad_member_ids.append(m.holding_id)
            if first_metric_reason is None and m.unknown_reason is not None:
                first_metric_reason = m.unknown_reason

    existing_signed: float | None = (
        math.fsum(m.signed_notional_base for m in confirmed_members if m.signed_notional_base is not None)
        if all(m.signed_notional_base is not None for m in confirmed_members)
        else None
    )
    existing_abs: float | None = (
        math.fsum(m.abs_notional_base for m in confirmed_members if m.abs_notional_base is not None)
        if all(m.abs_notional_base is not None for m in confirmed_members)
        else None
    )
    existing_delta: float | None = (
        math.fsum(m.delta_dollars_base for m in confirmed_members if m.delta_dollars_base is not None)
        if all(m.delta_dollars_base is not None for m in confirmed_members)
        else None
    )
    projected_signed: float | None = (
        existing_signed + proposed_ev.signed_notional_base
        if (existing_signed is not None and proposed_ev.signed_notional_base is not None)
        else None
    )
    projected_delta: float | None = (
        existing_delta + proposed_ev.delta_dollars_base
        if (existing_delta is not None and proposed_ev.delta_dollars_base is not None)
        else None
    )
    delta_change: float | None = proposed_ev.delta_dollars_base

    # Step 3: numeric delta-dollars classification when both sides are known.
    if existing_delta is not None and proposed_ev.delta_dollars_base is not None:
        direction_basis: DirectionBasis = "delta_dollars"
        existing_net = existing_delta
        existing_gross = math.fsum(
            abs(m.delta_dollars_base) for m in confirmed_members if m.delta_dollars_base is not None
        )
        scen = proposed_ev.delta_dollars_base
        projected = existing_net + scen
        tol_existing = _ZERO_TOL_REL * existing_gross
        tol_projected = _ZERO_TOL_REL * max(existing_gross, abs(scen))

        if abs(existing_net) <= tol_existing:
            overlap_status: OverlapStatus = "mixed" if existing_gross > 0.0 else "neutral_zero_delta"
            opposing_effect: OpposingEffect | None = "unknown"
        elif scen == 0.0 or projected == existing_net:
            overlap_status = "neutral_zero_delta"
            opposing_effect = "unknown"
        elif (existing_net > 0) == (scen > 0):
            overlap_status = "same_direction"
            opposing_effect = None
        else:
            overlap_status = "opposing"
            if abs(projected) <= tol_projected:
                opposing_effect = "offsets_to_flat"
            elif abs(projected) < abs(existing_net) and (projected > 0) == (existing_net > 0):
                opposing_effect = "reduces_exposure"
            else:
                opposing_effect = "flips_direction"
    else:
        # Step 4: qualitative sign fallback when numeric delta-dollars is unavailable.
        direction_basis = "qualitative_sign"
        opposing_effect = "unknown"
        if proposed_ev.directional_sign is None or any(m.directional_sign is None for m in confirmed_members):
            overlap_status = "unknown"
        else:
            signs = {m.directional_sign for m in confirmed_members}
            if signs == {1, -1}:
                overlap_status = "mixed"
            elif next(iter(signs)) == proposed_ev.directional_sign:
                overlap_status = "same_direction"
            else:
                overlap_status = "opposing"

    if first_metric_reason is None and (
        existing_signed is None or existing_delta is None or projected_delta is None
    ):
        first_metric_reason = proposed_ev.unknown_reason

    inc_t = _dedupe_preserve_order(bad_member_ids)
    return OverlapBucket(
        dimension=dimension,
        bucket_key=bucket_key,
        member_ids=confirmed_ids,
        unknown_member_ids=inc_t,
        incomplete_members=inc_t,
        confirmed_member_ids=confirmed_ids,
        confirmed_only_qualitative_direction=confirmed_qual,
        classification_incomplete=False,
        overlap_status=overlap_status,
        direction_basis=direction_basis,
        opposing_effect=opposing_effect,
        existing_signed_notional_base=existing_signed,
        existing_abs_notional_base=existing_abs,
        existing_delta_dollars_base=existing_delta,
        projected_signed_notional_base=projected_signed,
        projected_delta_dollars_base=projected_delta,
        delta_change_base=delta_change,
        existing_signed_notional_pct=_pct_of_portfolio(existing_signed, portfolio_value_base),
        existing_abs_notional_pct=_pct_of_portfolio(existing_abs, portfolio_value_base),
        existing_delta_dollars_pct=_pct_of_portfolio(existing_delta, portfolio_value_base),
        projected_signed_notional_pct=_pct_of_portfolio(projected_signed, portfolio_value_base),
        projected_delta_dollars_pct=_pct_of_portfolio(projected_delta, portfolio_value_base),
        delta_change_pct=_pct_of_portfolio(delta_change, portfolio_value_base),
        unknown_reason=first_metric_reason,
    )


def _has_risk_gate_multiplier_parity(contract_id: str, multiplier: int | None) -> bool:
    if multiplier is None:
        return False
    parsed = parse_contract(contract_id)
    if contract_id.endswith("|STOCK"):
        return parsed.format == "stock_pipe" and multiplier == 1
    return parsed.format in ("option_pipe", "option_occ") and multiplier == 100


def _evaluate_enforceable_baseline(
    *,
    holdings_provided: bool,
    evaluated_holdings: Sequence[EvaluatedHolding],
    proposed_ev: EvaluatedHolding | None,
    portfolio_value_base: float | None,
    base_currency: str | None,
    daily_recommendation_count: int,
    duplicate_ids: set[str],
    enforceable_positions: Sequence[PortfolioPosition] | None,
) -> EnforceableBaseline:
    if not holdings_provided:
        return EnforceableBaseline(status="unknown", reason="holdings_unknown")
    if duplicate_ids:
        return EnforceableBaseline(status="unknown", reason="duplicate_holding_id")
    if base_currency != "USD":
        return EnforceableBaseline(status="unknown", reason="unsupported_base_currency_for_risk_gate")
    if not _is_strict_int(daily_recommendation_count) or daily_recommendation_count < 0:
        return EnforceableBaseline(status="unknown", reason="invalid_daily_recommendation_count")
    if proposed_ev is None or not proposed_ev.symbol:
        return EnforceableBaseline(status="unknown", reason="missing_proposed")
    if proposed_ev.unknown_reason == "symbol_contract_mismatch":
        return EnforceableBaseline(status="unknown", reason="symbol_contract_mismatch")
    if proposed_ev.signed_qty is None:
        return EnforceableBaseline(
            status="unknown", reason=proposed_ev.unknown_reason or "invalid_signed_qty"
        )
    if proposed_ev.signed_qty < 0:
        return EnforceableBaseline(
            status="unknown", reason="short_scenario_not_modeled_by_long_risk_gate"
        )
    if portfolio_value_base is None:
        return EnforceableBaseline(status="unknown", reason="missing_portfolio_value")

    # Precondition 6 applies to proposed and EVERY existing holding (including residual holds).
    for item in (*evaluated_holdings, proposed_ev):
        if item.unknown_reason == "symbol_contract_mismatch":
            return EnforceableBaseline(status="unknown", reason="symbol_contract_mismatch")
        if item.fx_rate is None:
            return EnforceableBaseline(status="unknown", reason=item.fx_status)
        if item.is_residual_hold:
            if item.residual_notional_override is None:
                return EnforceableBaseline(status="unknown", reason="invalid_residual_notional")
            if item.signed_notional_base is None or item.signed_notional_base < 0:
                return EnforceableBaseline(
                    status="unknown", reason="unsupported_or_incomplete_holdings_for_risk_gate"
                )
        else:
            if item.signed_qty is None:
                return EnforceableBaseline(
                    status="unknown", reason=item.unknown_reason or "invalid_signed_qty"
                )
            if item.signed_qty < 0:
                return EnforceableBaseline(
                    status="unknown", reason="short_position_not_modeled_by_long_risk_gate"
                )
        if item.unit_price is None:
            return EnforceableBaseline(status="unknown", reason="invalid_unit_price")
        if not _has_risk_gate_multiplier_parity(item.contract_id, item.multiplier):
            return EnforceableBaseline(
                status="unknown", reason="multiplier_mismatch_for_risk_gate"
            )
        if item.capital_at_risk_base is None:
            return EnforceableBaseline(
                status="unknown", reason=item.unknown_reason or "missing_capital_at_risk"
            )

    has_residual = any(h.is_residual_hold for h in evaluated_holdings)
    risk_portfolio: list[PortfolioPosition]
    if enforceable_positions is not None:
        if any(h.currency != "USD" for h in evaluated_holdings):
            return EnforceableBaseline(status="unknown", reason="non_usd_enforceable_positions")
        risk_portfolio = [
            PortfolioPosition(
                symbol=p.symbol.strip().upper(),
                contract_id=p.contract_id,
                contracts=p.contracts,
                entry_premium=p.entry_premium,
                current_price=p.current_price,
                capital_at_risk=p.capital_at_risk,
            )
            for p in enforceable_positions
        ]
    else:
        if has_residual:
            return EnforceableBaseline(
                status="unknown", reason="missing_enforceable_positions_for_residual_hold"
            )
        risk_portfolio = []
        for h in evaluated_holdings:
            assert h.signed_qty is not None
            assert h.unit_price is not None
            assert h.fx_rate is not None
            assert h.capital_at_risk_base is not None
            usd_price = h.unit_price * h.fx_rate
            risk_portfolio.append(
                PortfolioPosition(
                    symbol=h.symbol,
                    contract_id=h.contract_id,
                    contracts=h.signed_qty,
                    entry_premium=usd_price,
                    current_price=usd_price,
                    capital_at_risk=h.capital_at_risk_base,
                )
            )

    assert proposed_ev.unit_price is not None
    assert proposed_ev.fx_rate is not None
    prop_usd_price = proposed_ev.unit_price * proposed_ev.fx_rate
    result = check_position_risk(
        symbol=proposed_ev.symbol,
        contract_id=proposed_ev.contract_id,
        proposed_contracts=proposed_ev.signed_qty,
        entry_premium=prop_usd_price,
        current_price=prop_usd_price,
        portfolio=risk_portfolio,
        portfolio_value=portfolio_value_base,
        daily_recommendation_count=daily_recommendation_count,
    )
    return EnforceableBaseline(
        status="evaluated",
        reason=None,
        approved=result.approved,
        reasons=tuple(result.reasons),
        adjusted_size=result.adjusted_size,
        portfolio_exposure_pct=result.portfolio_exposure_pct,
        judged_size=result.judged_size,
        max_contracts=result.max_contracts,
        enforced=False,
    )


def analyze_portfolio_overlap(
    *,
    holdings: Sequence[HoldingInput] | None,
    proposed: HoldingInput | None,
    portfolio_value_base: float | None = None,
    base_currency: str = "USD",
    fx_rates: FxRates | None = None,
    classifications: Mapping[str, Classification] | None = None,
    return_series: Mapping[str, ReturnSeries] | None = None,
    overlap_window_days: int = 60,
    min_paired_returns: int = 20,
    as_of_date: str | None = None,
    now_utc: datetime | None = None,
    daily_recommendation_count: int = 0,
    enforceable_positions: Sequence[PortfolioPosition] | None = None,
) -> PortfolioOverlapReport:
    """Compute read-only portfolio overlap, correlation, and enforceable baseline.

    Pure and deterministic: performs zero disk or network I/O. Pass
    ``classifications=load_classification_map(...)`` explicitly when loading
    from the repo's index lists.
    """
    norm_base = _normalize_currency(base_currency)
    valid_pv = (
        float(portfolio_value_base)
        if (_is_finite_number(portfolio_value_base) and portfolio_value_base > 0)
        else None
    )

    holdings_provided = holdings is not None
    raw_holdings = list(holdings) if holdings is not None else []
    validation_issues = validate_holdings(raw_holdings) if holdings_provided else []
    duplicate_ids = {
        hid
        for issue in validation_issues
        if issue.code == "duplicate_holding_id"
        for hid in issue.holding_ids
    }

    evaluated_holdings = tuple(
        evaluate_holding(h, base_currency=base_currency, fx_rates=fx_rates, now_utc=now_utc)
        for h in raw_holdings
    )
    proposed_ev = (
        evaluate_holding(proposed, base_currency=base_currency, fx_rates=fx_rates, now_utc=now_utc)
        if proposed is not None
        else None
    )

    all_issues: list[ValidationIssue] = list(validation_issues)
    for ev in evaluated_holdings:
        all_issues.extend(ev.issues)
    if proposed_ev is not None:
        all_issues.extend(proposed_ev.issues)

    scenario_invalid_reason: str | None
    if proposed_ev is None:
        scenario_invalid_reason = "missing_proposed"
    elif proposed_ev.unknown_reason == "symbol_contract_mismatch":
        scenario_invalid_reason = "symbol_contract_mismatch"
    elif not proposed_ev.symbol:
        scenario_invalid_reason = "missing_proposed_symbol"
    elif proposed_ev.signed_qty is None:
        scenario_invalid_reason = proposed_ev.unknown_reason or "invalid_signed_qty"
    elif proposed_ev.directional_sign is None:
        scenario_invalid_reason = proposed_ev.unknown_reason or "unknown_instrument_kind"
    else:
        scenario_invalid_reason = None

    cls_map: dict[str, Classification] = {}
    if classifications is not None:
        for raw_k, raw_v in classifications.items():
            if isinstance(raw_k, str):
                cls_map[raw_k.strip().upper()] = raw_v

    # Validate correlation parameters even if other inputs are missing.
    correlation = _compute_correlation_summary(
        holdings_provided=holdings_provided,
        evaluated_holdings=evaluated_holdings,
        proposed_ev=proposed_ev,
        return_series=return_series,
        overlap_window_days=overlap_window_days,
        min_paired_returns=min_paired_returns,
        as_of_date=as_of_date,
    )

    bucket_kwargs = dict(
        holdings_provided=holdings_provided,
        evaluated_holdings=evaluated_holdings,
        proposed_ev=proposed_ev,
        portfolio_value_base=valid_pv,
        cls_map=cls_map,
        duplicate_ids=duplicate_ids,
        scenario_invalid_reason=scenario_invalid_reason,
    )
    symbol_bucket = _build_overlap_bucket(dimension="symbol", **bucket_kwargs)
    sector_bucket = _build_overlap_bucket(dimension="sector", **bucket_kwargs)
    industry_bucket = _build_overlap_bucket(dimension="industry", **bucket_kwargs)
    portfolio_bucket = _build_overlap_bucket(dimension="portfolio", **bucket_kwargs)

    enforceable_baseline = _evaluate_enforceable_baseline(
        holdings_provided=holdings_provided,
        evaluated_holdings=evaluated_holdings,
        proposed_ev=proposed_ev,
        portfolio_value_base=valid_pv,
        base_currency=norm_base,
        daily_recommendation_count=daily_recommendation_count,
        duplicate_ids=duplicate_ids,
        enforceable_positions=enforceable_positions,
    )

    holdings_status: HoldingsStatus
    if not holdings_provided:
        holdings_status = "unknown"
    elif not evaluated_holdings:
        holdings_status = "empty"
    else:
        holdings_status = "evaluated"

    return PortfolioOverlapReport(
        base_currency=norm_base,
        portfolio_value_base=valid_pv,
        holdings_status=holdings_status,
        holdings=evaluated_holdings,
        proposed=proposed_ev,
        symbol_bucket=symbol_bucket,
        sector_bucket=sector_bucket,
        industry_bucket=industry_bucket,
        portfolio_bucket=portfolio_bucket,
        correlation=correlation,
        enforceable_baseline=enforceable_baseline,
        issues=tuple(all_issues),
        enforced=False,
        enforceable_rules_changed=False,
    )
