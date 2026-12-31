"""T1 unit tests for portfolio_overlap: core types, parsing, ORM/FX, dual exposures."""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.services.portfolio_overlap import (
    ENFORCEABLE_RULES_CHANGED,
    EvaluatedHolding,
    FxRates,
    HoldingInput,
    OrmHoldingsBundle,
    ParsedContract,
    ValidationIssue,
    evaluate_holding,
    holdings_from_orm,
    parse_contract,
    validate_holdings,
)

NOW_UTC = datetime(2026, 12, 31, 15, 0, 0, tzinfo=timezone.utc)


def _orm_row(
    rec_id: str,
    symbol: str,
    contract: str,
    direction: str,
    entry_price: float,
    qty: int,
):
    return SimpleNamespace(
        rec_id=rec_id,
        symbol=symbol,
        contract=contract,
        direction=direction,
        entry_price=entry_price,
        qty=qty,
    )


def _orm_hold(
    attempt_id: str,
    instrument: str,
    quantity: int,
    limit_price: str | float,
    multiplier: int,
    notional: str | float,
    *,
    effect: str = "OPEN",
    saved_rec_id: str | None = None,
    coverage_quantity: int = 0,
):
    return SimpleNamespace(
        attempt_id=attempt_id,
        instrument=instrument,
        quantity=quantity,
        limit_price=str(limit_price),
        multiplier=multiplier,
        notional=str(notional),
        effect=effect,
        saved_rec_id=saved_rec_id,
        coverage_quantity=coverage_quantity,
    )


# ── Constants ────────────────────────────────────────────────────────────────


def test_enforceable_rules_changed_is_false():
    assert ENFORCEABLE_RULES_CHANGED is False


# ── parse_contract ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "contract_id,expected_symbol",
    [
        ("AAPL|STOCK", "AAPL"),
        ("BRK.B|STOCK", "BRK.B"),
        ("BF.B|STOCK", "BF.B"),
        ("BRK-B|STOCK", "BRK-B"),
    ],
)
def test_parse_contract_stock_pipe_formats(contract_id: str, expected_symbol: str):
    parsed = parse_contract(contract_id)
    assert isinstance(parsed, ParsedContract)
    assert parsed.instrument_kind == "stock"
    assert parsed.parsed_symbol == expected_symbol
    assert parsed.format == "stock_pipe"
    assert parsed.strike is None
    assert parsed.expiry is None
    assert parsed.right is None


@pytest.mark.parametrize(
    "contract_id,expected_symbol,expected_kind,expected_strike,expected_expiry,expected_right",
    [
        ("AAPL|185|2025-05-16|C", "AAPL", "call", 185, "2025-05-16", "C"),
        ("BRK.B|450.5|2027-01-15|P", "BRK.B", "put", 450.5, "2027-01-15", "P"),
        ("SPY|0.5|2025-05-16|C", "SPY", "call", 0.5, "2025-05-16", "C"),
        ("SPX|99999.999|2027-01-15|P", "SPX", "put", 99999.999, "2027-01-15", "P"),
    ],
)
def test_parse_contract_option_pipe_formats(
    contract_id: str,
    expected_symbol: str,
    expected_kind: str,
    expected_strike: int | float,
    expected_expiry: str,
    expected_right: str,
):
    parsed = parse_contract(contract_id)
    assert parsed.instrument_kind == expected_kind
    assert parsed.parsed_symbol == expected_symbol
    assert parsed.format == "option_pipe"
    assert parsed.strike == expected_strike
    assert parsed.expiry == expected_expiry
    assert parsed.right == expected_right


@pytest.mark.parametrize(
    "contract_id,expected_symbol,expected_kind,expected_strike,expected_expiry,expected_right",
    [
        ("AAPL250516C00185000", "AAPL", "call", 185, "2025-05-16", "C"),
        ("SPY250516P00001500", "SPY", "put", 1.5, "2025-05-16", "P"),
        ("F280229C00012500", "F", "call", 12.5, "2028-02-29", "C"),
    ],
)
def test_parse_contract_occ_formats(
    contract_id: str,
    expected_symbol: str,
    expected_kind: str,
    expected_strike: int | float,
    expected_expiry: str,
    expected_right: str,
):
    parsed = parse_contract(contract_id)
    assert parsed.instrument_kind == expected_kind
    assert parsed.parsed_symbol == expected_symbol
    assert parsed.format == "option_occ"
    assert parsed.strike == expected_strike
    assert parsed.expiry == expected_expiry
    assert parsed.right == expected_right


@pytest.mark.parametrize(
    "contract_id",
    [
        "",
        "aapl|STOCK",
        "AAPL|STOCK ",
        "AAPL|2027-01-15|150|C",  # transposed date/strike
        "AAPL|185|2025-02-29|C",  # invalid non-leap date
        "AAPL|185|2025-5-16|C",   # non-padded date
        "AAPL|0|2025-05-16|C",    # zero strike
        "AAPL|100000|2025-05-16|C",  # above OCC max
        "AAPL|185|2025-05-16|X",  # invalid right
        "AAPL250229C00185000",    # invalid OCC non-leap date
        "AAPL251301C00185000",    # invalid OCC month
        "AAPL250516C00000000",    # zero OCC strike
        "123|STOCK",              # symbol must start with letter
        "AAPL|OPT",
        "UNKNOWN",
    ],
)
def test_parse_contract_rejects_invalid_and_unknown_formats(contract_id: str):
    parsed = parse_contract(contract_id)
    assert parsed.instrument_kind == "unknown"
    assert parsed.parsed_symbol is None
    assert parsed.format == "unknown"


# ── symbol_contract_mismatch ─────────────────────────────────────────────────


def test_evaluate_holding_symbol_contract_mismatch_taints_even_with_explicit_multiplier():
    holding = HoldingInput(
        holding_id="h1",
        symbol="XOM",
        contract_id="AAPL|185|2025-05-16|C",
        signed_qty=2,
        unit_price=5.0,
        currency="USD",
        multiplier=100,
        underlying_price=190.0,
        option_delta=0.5,
        quote_as_of=NOW_UTC,
        price_basis="mid",
    )
    ev = evaluate_holding(holding, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert isinstance(ev, EvaluatedHolding)
    assert ev.mismatched_parsed_symbol == "AAPL"
    assert ev.instrument_kind == "unknown"
    assert ev.format == "unknown"
    assert ev.signed_notional_base is None
    assert ev.abs_notional_base is None
    assert ev.capital_at_risk_base is None
    assert ev.capital_at_risk_basis is None
    assert ev.delta_dollars_base is None
    assert ev.directional_sign is None
    assert ev.unknown_reason == "symbol_contract_mismatch"
    assert any(i.code == "symbol_contract_mismatch" for i in ev.issues)


def test_evaluate_holding_symbol_contract_mismatch_taints_residual_hold():
    holding = HoldingInput(
        holding_id="hold:a1",
        symbol="XOM",
        contract_id="AAPL250516C00185000",
        signed_qty=None,
        unit_price=5.0,
        currency="USD",
        multiplier=100,
        price_basis="limit",
        source="hold",
        residual_notional_override=200.0,
    )
    ev = evaluate_holding(holding, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev.mismatched_parsed_symbol == "AAPL"
    assert ev.signed_notional_base is None
    assert ev.abs_notional_base is None
    assert ev.capital_at_risk_base is None
    assert ev.delta_dollars_base is None
    assert ev.directional_sign is None
    assert ev.unknown_reason == "symbol_contract_mismatch"


def test_evaluate_holding_symbol_comparison_is_case_insensitive_and_trimmed():
    holding = HoldingInput(
        holding_id="h1",
        symbol=" aapl ",
        contract_id="AAPL|STOCK",
        signed_qty=10,
        unit_price=150.0,
        currency="USD",
    )
    ev = evaluate_holding(holding, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev.symbol == "AAPL"
    assert ev.mismatched_parsed_symbol is None
    assert ev.instrument_kind == "stock"
    assert ev.signed_notional_base == 1500.0
    assert ev.unknown_reason is None


# ── Multiplier resolution ────────────────────────────────────────────────────


def test_multiplier_resolution_rules():
    unknown_h = HoldingInput(
        holding_id="u1",
        symbol="FOO",
        contract_id="FOO|WEIRD",
        signed_qty=1,
        unit_price=10.0,
        currency="USD",
    )
    ev_unknown = evaluate_holding(unknown_h, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev_unknown.multiplier is None
    assert ev_unknown.multiplier_source == "unknown"
    assert ev_unknown.signed_notional_base is None
    assert ev_unknown.unknown_reason == "missing_multiplier"

    explicit_h = HoldingInput(
        holding_id="e1",
        symbol="FOO",
        contract_id="FOO|WEIRD",
        signed_qty=2,
        unit_price=10.0,
        currency="USD",
        multiplier=50,
    )
    ev_explicit = evaluate_holding(explicit_h, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev_explicit.multiplier == 50
    assert ev_explicit.multiplier_source == "explicit"
    assert ev_explicit.signed_notional_base == 1000.0

    for bad_mult in (0, -10, True, False, 100.0, "100"):
        bad_h = HoldingInput(
            holding_id="b1",
            symbol="AAPL",
            contract_id="AAPL|STOCK",
            signed_qty=1,
            unit_price=10.0,
            currency="USD",
            multiplier=bad_mult,  # type: ignore[arg-type]
        )
        ev_bad = evaluate_holding(bad_h, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
        assert ev_bad.multiplier is None
        assert ev_bad.multiplier_source == "explicit"
        assert ev_bad.signed_notional_base is None
        assert ev_bad.unknown_reason == "invalid_multiplier"

    stock_h = HoldingInput("s1", "AAPL", "AAPL|STOCK", 5, 100.0, "USD")
    ev_stock = evaluate_holding(stock_h, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev_stock.multiplier == 1
    assert ev_stock.multiplier_source == "stock_suffix"

    occ_h = HoldingInput("o1", "AAPL", "AAPL250516C00185000", 1, 5.0, "USD")
    ev_occ = evaluate_holding(occ_h, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev_occ.multiplier == 100
    assert ev_occ.multiplier_source == "option_format"


# ── Currency & FX ────────────────────────────────────────────────────────────


def test_fx_conversion_and_base_currency_mismatch():
    fx_usd = FxRates(
        base_currency="USD",
        rates_to_base={"EUR": 1.08},
        as_of=NOW_UTC - timedelta(minutes=5),
    )
    eur_holding = HoldingInput(
        holding_id="eur1",
        symbol="SAP",
        contract_id="SAP|STOCK",
        signed_qty=10,
        unit_price=200.0,
        currency="EUR",
    )
    ev_ok = evaluate_holding(eur_holding, base_currency="USD", fx_rates=fx_usd, now_utc=NOW_UTC)
    assert ev_ok.fx_rate == pytest.approx(1.08)
    assert ev_ok.fx_status == "converted"
    assert ev_ok.fx_age_status == "ok"
    assert ev_ok.signed_notional_base == pytest.approx(2160.0)
    assert ev_ok.delta_dollars_base == pytest.approx(2160.0)

    fx_wrong_base = FxRates(base_currency="GBP", rates_to_base={"EUR": 0.85}, as_of=NOW_UTC)
    ev_mismatch = evaluate_holding(
        eur_holding, base_currency="USD", fx_rates=fx_wrong_base, now_utc=NOW_UTC
    )
    assert ev_mismatch.fx_rate is None
    assert ev_mismatch.fx_status == "fx_base_currency_mismatch"
    assert ev_mismatch.signed_notional_base is None
    assert ev_mismatch.delta_dollars_base is None
    assert ev_mismatch.unknown_reason == "fx_base_currency_mismatch"

    fx_missing_pair = FxRates(base_currency="USD", rates_to_base={"CAD": 0.74})
    ev_missing = evaluate_holding(
        eur_holding, base_currency="USD", fx_rates=fx_missing_pair, now_utc=NOW_UTC
    )
    assert ev_missing.fx_rate is None
    assert ev_missing.fx_status == "missing_fx_conversion"
    assert ev_missing.unknown_reason == "missing_fx_conversion"


def test_fx_invalid_rates_and_naive_as_of():
    naive_as_of = datetime(2026, 12, 31, 14, 0, 0)
    for bad_rate in (0.0, -1.0, math.nan, math.inf, True):
        fx = FxRates(base_currency="USD", rates_to_base={"EUR": bad_rate}, as_of=naive_as_of)  # type: ignore[dict-item]
        h = HoldingInput("e", "SAP", "SAP|STOCK", 1, 100.0, "EUR")
        ev = evaluate_holding(h, base_currency="USD", fx_rates=fx, now_utc=NOW_UTC)
        assert ev.fx_rate is None
        assert ev.fx_status == "missing_fx_conversion"
        assert ev.fx_age_status == "naive_timestamp"

    h_no_base = HoldingInput("u", "AAPL", "AAPL|STOCK", 1, 100.0, "USD")
    ev_no_base = evaluate_holding(h_no_base, base_currency="", fx_rates=None, now_utc=NOW_UTC)
    assert ev_no_base.fx_status == "missing_base_currency"
    assert ev_no_base.signed_notional_base is None

    h_no_curr = HoldingInput("c", "AAPL", "AAPL|STOCK", 1, 100.0, None)
    ev_no_curr = evaluate_holding(h_no_curr, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev_no_curr.fx_status == "missing_currency"
    assert ev_no_curr.signed_notional_base is None


# ── Quote age & price basis ──────────────────────────────────────────────────


def test_quote_age_preserves_clock_skew_and_rejects_naive():
    past = HoldingInput(
        "p", "AAPL", "AAPL|STOCK", 1, 100.0, "USD",
        quote_as_of=NOW_UTC - timedelta(seconds=42),
        price_basis="mid",
    )
    ev_past = evaluate_holding(past, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev_past.quote_age_s == pytest.approx(42.0)
    assert ev_past.quote_age_status == "ok"
    assert ev_past.price_basis == "mid"

    future = HoldingInput(
        "f", "AAPL", "AAPL|STOCK", 1, 100.0, "USD",
        quote_as_of=NOW_UTC + timedelta(seconds=15),
        price_basis="limit",
    )
    ev_future = evaluate_holding(future, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev_future.quote_age_s == pytest.approx(-15.0)
    assert ev_future.quote_age_status == "clock_skew"
    assert ev_future.price_basis == "limit"

    naive = HoldingInput(
        "n", "AAPL", "AAPL|STOCK", 1, 100.0, "USD",
        quote_as_of=datetime(2026, 12, 31, 14, 59, 0),
        price_basis=None,
    )
    ev_naive = evaluate_holding(naive, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev_naive.quote_age_s is None
    assert ev_naive.quote_age_status == "unknown"
    assert ev_naive.price_basis == "unknown"


# ── Dual exposures & signed_qty ──────────────────────────────────────────────


def test_dual_exposures_stock_and_options():
    long_stock = HoldingInput("ls", "AAPL", "AAPL|STOCK", 100, 150.0, "USD")
    ev_ls = evaluate_holding(long_stock, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev_ls.signed_notional_base == pytest.approx(15_000.0)
    assert ev_ls.abs_notional_base == pytest.approx(15_000.0)
    assert ev_ls.capital_at_risk_base == pytest.approx(15_000.0)
    assert ev_ls.capital_at_risk_basis == "stock_notional"
    assert ev_ls.delta_dollars_base == pytest.approx(15_000.0)
    assert ev_ls.directional_sign == 1
    assert ev_ls.unknown_reason is None

    # underlying_price overrides unit_price for delta_dollars only
    stock_u = HoldingInput("su", "AAPL", "AAPL|STOCK", 100, 150.0, "USD", underlying_price=160.0)
    ev_su = evaluate_holding(stock_u, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev_su.signed_notional_base == pytest.approx(15_000.0)
    assert ev_su.delta_dollars_base == pytest.approx(16_000.0)

    short_stock = HoldingInput("ss", "AAPL", "AAPL|STOCK", -50, 150.0, "USD")
    ev_ss = evaluate_holding(short_stock, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev_ss.signed_notional_base == pytest.approx(-7_500.0)
    assert ev_ss.abs_notional_base == pytest.approx(7_500.0)
    assert ev_ss.capital_at_risk_base == pytest.approx(7_500.0)
    assert ev_ss.capital_at_risk_basis == "stock_notional"
    assert ev_ss.delta_dollars_base == pytest.approx(-7_500.0)
    assert ev_ss.directional_sign == -1

    long_call = HoldingInput(
        "lc", "AAPL", "AAPL|185|2027-01-15|C", 2, 5.0, "USD",
        underlying_price=190.0, option_delta=0.6,
    )
    ev_lc = evaluate_holding(long_call, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev_lc.signed_notional_base == pytest.approx(1_000.0)
    assert ev_lc.capital_at_risk_base == pytest.approx(1_000.0)
    assert ev_lc.capital_at_risk_basis == "long_option_premium"
    assert ev_lc.delta_dollars_base == pytest.approx(2 * 0.6 * 190.0 * 100)
    assert ev_lc.directional_sign == 1

    long_put = HoldingInput(
        "lp", "AAPL", "AAPL|185|2027-01-15|P", 1, 4.0, "USD",
        underlying_price=190.0, option_delta=-0.4,
    )
    ev_lp = evaluate_holding(long_put, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev_lp.signed_notional_base == pytest.approx(400.0)
    assert ev_lp.capital_at_risk_base == pytest.approx(400.0)
    assert ev_lp.delta_dollars_base == pytest.approx(-7_600.0)
    assert ev_lp.directional_sign == -1

    short_put = HoldingInput(
        "sp", "AAPL", "AAPL|185|2027-01-15|P", -1, 4.0, "USD",
        underlying_price=190.0, option_delta=-0.4,
    )
    ev_sp = evaluate_holding(short_put, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev_sp.signed_notional_base == pytest.approx(-400.0)
    assert ev_sp.capital_at_risk_base is None
    assert ev_sp.delta_dollars_base == pytest.approx(7_600.0)
    assert ev_sp.directional_sign == 1
    assert ev_sp.unknown_reason == "short_option_risk_unspecified"

    short_call = HoldingInput(
        "sc", "AAPL", "AAPL|185|2027-01-15|C", -1, 5.0, "USD",
        underlying_price=190.0, option_delta=0.4,
    )
    ev_sc = evaluate_holding(short_call, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev_sc.directional_sign == -1
    assert ev_sc.capital_at_risk_base is None
    assert ev_sc.delta_dollars_base == pytest.approx(-7_600.0)
    assert ev_sc.unknown_reason == "short_option_risk_unspecified"


def test_option_delta_bounds_and_missing_underlying():
    missing_delta = HoldingInput(
        "md", "AAPL", "AAPL|185|2027-01-15|C", 1, 5.0, "USD", underlying_price=190.0
    )
    ev_md = evaluate_holding(missing_delta, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev_md.abs_notional_base == pytest.approx(500.0)
    assert ev_md.delta_dollars_base is None
    assert ev_md.unknown_reason == "missing_contract_delta"

    for contract, bad_delta in [
        ("AAPL|185|2027-01-15|C", -0.01),
        ("AAPL|185|2027-01-15|C", 1.01),
        ("AAPL|185|2027-01-15|C", True),
        ("AAPL|185|2027-01-15|P", 0.01),
        ("AAPL|185|2027-01-15|P", -1.01),
        ("AAPL|185|2027-01-15|P", math.nan),
    ]:
        h = HoldingInput(
            "bd", "AAPL", contract, 1, 5.0, "USD",
            underlying_price=190.0, option_delta=bad_delta,  # type: ignore[arg-type]
        )
        ev = evaluate_holding(h, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
        assert ev.delta_dollars_base is None
        assert ev.unknown_reason == "invalid_option_delta"

    # Boundary deltas 0 and ±1 are valid
    ev_c0 = evaluate_holding(
        HoldingInput("c0", "AAPL", "AAPL|185|2027-01-15|C", 1, 5.0, "USD", underlying_price=100.0, option_delta=0.0),
        base_currency="USD", fx_rates=None, now_utc=NOW_UTC,
    )
    assert ev_c0.delta_dollars_base == 0.0
    ev_p1 = evaluate_holding(
        HoldingInput("p1", "AAPL", "AAPL|185|2027-01-15|P", 1, 5.0, "USD", underlying_price=100.0, option_delta=-1.0),
        base_currency="USD", fx_rates=None, now_utc=NOW_UTC,
    )
    assert ev_p1.delta_dollars_base == pytest.approx(-10_000.0)

    missing_u = HoldingInput(
        "mu", "AAPL", "AAPL|185|2027-01-15|C", 1, 5.0, "USD", option_delta=0.5
    )
    ev_mu = evaluate_holding(missing_u, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev_mu.delta_dollars_base is None
    assert ev_mu.unknown_reason == "missing_underlying_price"


@pytest.mark.parametrize("bad_qty", [0, True, False, 1.0, "1", None])
def test_strict_signed_qty_rejects_invalid_values(bad_qty):
    h = HoldingInput("q", "AAPL", "AAPL|STOCK", bad_qty, 100.0, "USD")  # type: ignore[arg-type]
    ev = evaluate_holding(h, base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev.signed_qty is None
    assert ev.signed_notional_base is None
    assert ev.delta_dollars_base is None
    assert ev.directional_sign is None
    assert ev.unknown_reason == "invalid_signed_qty"


# ── holdings_from_orm ────────────────────────────────────────────────────────


def test_holdings_from_orm_direction_and_negative_qty_mapping():
    rows = [
        _orm_row("R1", "AAPL", "AAPL|STOCK", "Bearish", 150.0, 10),   # short stock -> -10
        _orm_row("R2", "MSFT", "MSFT|STOCK", "Bullish", 300.0, 5),    # long stock -> +5
        _orm_row("R3", "NVDA", "NVDA|STOCK", "Neutral", 100.0, 2),    # invalid direction
        _orm_row("R4", "SPY", "SPY|500|2027-01-15|P", "Bearish", 4.0, 1),  # Bearish put -> +1 long put
        _orm_row("R5", "QQQ", "QQQ|450|2027-01-15|C", "Bearish", 5.0, 1),  # mismatch warning, keep +1
        _orm_row("R6", "AMD", "AMD|STOCK", "Bullish", 120.0, -3),     # negative ORM qty preserved
        _orm_row("R7", "INTC", "INTC|STOCK", "Bearish", 20.0, -4),    # ambiguous double negative
        _orm_row("R8", "META", "META|STOCK", "Bullish", 500.0, 0),    # zero qty invalid
    ]
    bundle = holdings_from_orm(rows, currency="USD", quote_as_of=NOW_UTC)
    assert isinstance(bundle, OrmHoldingsBundle)
    by_id = {h.holding_id: h for h in bundle.holdings}

    assert by_id["pos:R1"].signed_qty == -10
    ev_r1 = evaluate_holding(by_id["pos:R1"], base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev_r1.directional_sign == -1
    assert ev_r1.signed_notional_base == pytest.approx(-1500.0)

    assert by_id["pos:R2"].signed_qty == 5
    assert by_id["pos:R3"].signed_qty is None
    ev_r3 = evaluate_holding(by_id["pos:R3"], base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev_r3.unknown_reason == "invalid_direction"

    assert by_id["pos:R4"].signed_qty == 1
    assert not any(i.code == "direction_contract_mismatch" and "pos:R4" in i.holding_ids for i in bundle.issues)

    assert by_id["pos:R5"].signed_qty == 1
    assert any(i.code == "direction_contract_mismatch" and "pos:R5" in i.holding_ids for i in bundle.issues)

    assert by_id["pos:R6"].signed_qty == -3
    assert any(i.code == "negative_orm_qty" and "pos:R6" in i.holding_ids for i in bundle.issues)

    assert by_id["pos:R7"].signed_qty is None
    assert any(i.code == "ambiguous_short_sign" and "pos:R7" in i.holding_ids for i in bundle.issues)
    ev_r7 = evaluate_holding(by_id["pos:R7"], base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev_r7.unknown_reason == "ambiguous_short_sign"

    assert by_id["pos:R8"].signed_qty is None
    ev_r8 = evaluate_holding(by_id["pos:R8"], base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev_r8.unknown_reason == "invalid_signed_qty"


def test_holdings_from_orm_exposure_hold_price_gap_and_partial_qty_residuals():
    # Case 1: price-gap residual ($500 hold vs 1 open @ $3 -> $200 residual, $500 total)
    row = _orm_row("R1", "AAPL", "AAPL|185|2027-01-15|C", "Bullish", 3.0, 1)
    hold = _orm_hold("A1", "AAPL|185|2027-01-15|C", 1, "5", 100, "500", saved_rec_id="R1", coverage_quantity=1)
    bundle = holdings_from_orm([row], [hold], currency="USD")
    by_id = {h.holding_id: h for h in bundle.holdings}
    ev_open = evaluate_holding(by_id["pos:R1"], base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    ev_hold = evaluate_holding(by_id["hold:A1"], base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev_open.abs_notional_base == pytest.approx(300.0)
    assert ev_hold.is_residual_hold is True
    assert ev_hold.signed_qty is None
    assert ev_hold.price_basis == "limit"
    assert ev_hold.abs_notional_base == pytest.approx(200.0)
    assert ev_hold.capital_at_risk_base == pytest.approx(200.0)
    assert ev_hold.capital_at_risk_basis == "uncovered_hold_notional"
    assert ev_hold.delta_dollars_base is None
    assert ev_hold.directional_sign is None
    assert ev_hold.unknown_reason == "hold_dollar_residual"
    assert ev_open.abs_notional_base + ev_hold.abs_notional_base == pytest.approx(500.0)
    assert bundle.enforceable_positions  # populated when IDs are unique

    # Case 2: partial qty + price gap ($1000 hold for 2 vs 1 open @ $3 -> $700 residual, $1000 total)
    hold2 = _orm_hold("A2", "AAPL|185|2027-01-15|C", 2, "5", 100, "1000", saved_rec_id="R1", coverage_quantity=1)
    bundle2 = holdings_from_orm([row], [hold2], currency="USD")
    ev_h2 = evaluate_holding(
        {h.holding_id: h for h in bundle2.holdings}["hold:A2"],
        base_currency="USD", fx_rates=None, now_utc=NOW_UTC,
    )
    assert ev_h2.is_residual_hold is True
    assert ev_h2.abs_notional_base == pytest.approx(700.0)
    assert ev_h2.price_basis == "limit"

    # Case 3: fully covered hold omitted (no double counting)
    row_full = _orm_row("R1", "AAPL", "AAPL|185|2027-01-15|C", "Bullish", 5.0, 1)
    bundle_full = holdings_from_orm([row_full], [hold], currency="USD")
    assert [h.holding_id for h in bundle_full.holdings] == ["pos:R1"]


def test_holdings_from_orm_occ_hold_negative_linked_qty_and_unmatched_ref():
    neg_row = _orm_row("R1", "AAPL", "AAPL250516C00185000", "Bullish", 3.0, -1)
    hold_occ = _orm_hold(
        "A1", "AAPL250516C00185000", 1, "5", 100, "500", saved_rec_id="R1", coverage_quantity=1
    )
    hold_unmatched = _orm_hold(
        "A2", "MSFT250516P00300000", 2, "4", 100, "800", saved_rec_id="MISSING", coverage_quantity=2
    )
    bundle = holdings_from_orm([neg_row], [hold_occ, hold_unmatched], currency="USD")
    by_id = {h.holding_id: h for h in bundle.holdings}

    h_occ = by_id["hold:A1"]
    assert h_occ.symbol == "AAPL"
    assert h_occ.price_basis == "limit"
    assert h_occ.signed_qty == 1
    assert h_occ.residual_notional_override is None
    assert any(i.code == "negative_linked_qty" for i in bundle.issues)

    h_unm = by_id["hold:A2"]
    assert h_unm.symbol == "MSFT"
    assert h_unm.price_basis == "limit"
    assert h_unm.signed_qty == 2
    assert any(i.code == "unmatched_coverage_ref" and "hold:A2" in i.holding_ids for i in bundle.issues)

    # Verified ORM holds must not trigger unverified_manual_coverage
    val_issues = validate_holdings(bundle.holdings)
    assert not any(i.code == "unverified_manual_coverage" for i in val_issues)


def test_holdings_from_orm_duplicate_rec_id_and_attempt_id_detected_before_catalog():
    rows = [
        _orm_row("DUP", "AAPL", "AAPL|STOCK", "Bullish", 150.0, 10),
        _orm_row("DUP", "AAPL", "AAPL|STOCK", "Bullish", 160.0, 20),
    ]
    holds = [
        _orm_hold("H1", "AAPL|STOCK", 10, "150", 1, "1500", saved_rec_id="DUP", coverage_quantity=10),
        _orm_hold("H1", "AAPL|STOCK", 10, "150", 1, "1500"),
    ]
    bundle = holdings_from_orm(rows, holds, currency="USD")
    dup_issues = [i for i in bundle.issues if i.code == "duplicate_holding_id"]
    assert len(dup_issues) >= 2
    assert bundle.enforceable_positions == []
    assert [h.holding_id for h in bundle.holdings].count("pos:DUP") == 2
    assert [h.holding_id for h in bundle.holdings].count("hold:H1") == 2

    val_issues = validate_holdings(bundle.holdings)
    assert any(i.code == "duplicate_holding_id" and "pos:DUP" in i.holding_ids for i in val_issues)
    assert any(i.code == "duplicate_holding_id" and "hold:H1" in i.holding_ids for i in val_issues)


# ── validate_holdings ────────────────────────────────────────────────────────


def test_validate_holdings_duplicate_ids_lots_and_manual_coverage():
    holdings = [
        HoldingInput("h1", "AAPL", "AAPL|STOCK", 10, 150.0, "USD"),
        HoldingInput("h2", "AAPL", "AAPL|STOCK", 5, 155.0, "USD"),  # same contract, distinct id
        HoldingInput("dup", "MSFT", "MSFT|STOCK", 1, 300.0, "USD"),
        HoldingInput("dup", "MSFT", "MSFT|STOCK", 2, 305.0, "USD"),  # duplicate holding_id
        HoldingInput("hold:m1", "NVDA", "NVDA|STOCK", 3, 100.0, "USD", source="hold", saved_rec_id="R9"),
        HoldingInput(
            "hold:m2", "NVDA", "NVDA|STOCK", None, 100.0, "USD",
            source="hold", saved_rec_id="R9", residual_notional_override=50.0,
        ),
    ]
    issues = validate_holdings(holdings)
    codes = {i.code for i in issues}
    assert "duplicate_holding_id" in codes
    assert "duplicate_contract_lots" in codes
    assert "unverified_manual_coverage" in codes

    dup_issue = next(i for i in issues if i.code == "duplicate_holding_id")
    assert dup_issue.holding_ids == ("dup",)
    assert dup_issue.severity == "error"

    lot_issue = next(i for i in issues if i.code == "duplicate_contract_lots")
    assert set(lot_issue.holding_ids) == {"h1", "h2"}
    assert lot_issue.severity == "info"

    manual_issues = [i for i in issues if i.code == "unverified_manual_coverage"]
    assert len(manual_issues) == 1
    assert manual_issues[0].holding_ids == ("hold:m1",)


def test_residual_hold_fx_conversion():
    fx = FxRates(base_currency="USD", rates_to_base={"EUR": 1.10}, as_of=NOW_UTC)
    h = HoldingInput(
        "hold:e1", "SAP", "SAP|200|2027-01-15|C", None, 5.0, "EUR",
        multiplier=100, price_basis="limit", source="hold",
        residual_notional_override=200.0,
    )
    ev = evaluate_holding(h, base_currency="USD", fx_rates=fx, now_utc=NOW_UTC)
    assert ev.signed_notional_base == pytest.approx(220.0)
    assert ev.abs_notional_base == pytest.approx(220.0)
    assert ev.capital_at_risk_base == pytest.approx(220.0)
    assert ev.capital_at_risk_basis == "uncovered_hold_notional"
    assert ev.delta_dollars_base is None
    assert ev.directional_sign is None
    assert ev.unknown_reason == "hold_dollar_residual"
