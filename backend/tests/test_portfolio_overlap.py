"""T1 unit tests for portfolio_overlap: core types, parsing, ORM/FX, dual exposures."""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.services.portfolio_overlap import (
    ENFORCEABLE_RULES_CHANGED,
    Classification,
    CorrelationEntry,
    CorrelationSummary,
    EnforceableBaseline,
    EvaluatedHolding,
    FxRates,
    HoldingInput,
    OrmHoldingsBundle,
    OverlapBucket,
    ParsedContract,
    PortfolioOverlapReport,
    ReturnObservation,
    ReturnSeries,
    ValidatedReturnSeries,
    ValidationIssue,
    analyze_portfolio_overlap,
    evaluate_holding,
    holdings_from_orm,
    load_classification_map,
    parse_contract,
    returns_from_closes,
    validate_holdings,
    validate_return_series,
)
from app.services.portfolio_risk import PortfolioPosition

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
    hold_ep = next(p for p in bundle.enforceable_positions if p.contract_id == "AAPL|185|2027-01-15|C" and p.capital_at_risk == pytest.approx(200.0))
    assert hold_ep.capital_at_risk == pytest.approx(200.0)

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


# ── T2: Classification loader ────────────────────────────────────────────────


def test_load_classification_map_reuses_sector_map_and_index_lists():
    cmap = load_classification_map(["aapl", "ARM", " msft ", "XOM", "ZZZZUNKNOWN"])
    assert set(cmap.keys()) == {"AAPL", "ARM", "MSFT", "XOM", "ZZZZUNKNOWN"}

    aapl = cmap["AAPL"]
    assert isinstance(aapl, Classification)
    assert aapl.symbol == "AAPL"
    assert aapl.sector == "Technology"
    assert aapl.sector_etf == "XLK"
    assert aapl.industry == "Technology Hardware, Storage & Peripherals"

    arm = cmap["ARM"]
    assert arm.sector is None
    assert arm.sector_etf is None
    assert arm.industry == "Semiconductors"

    msft = cmap["MSFT"]
    assert msft.sector == "Technology"
    assert msft.sector_etf == "XLK"
    assert msft.industry == "Systems Software"

    xom = cmap["XOM"]
    assert xom.sector == "Energy"
    assert xom.sector_etf == "XLE"
    assert xom.industry is None

    unk = cmap["ZZZZUNKNOWN"]
    assert unk.sector is None
    assert unk.sector_etf is None
    assert unk.industry is None


# ── T2: Overlap buckets & mutually exclusive decision tree ───────────────────


_BASE_CLS = {
    "AAPL": Classification("AAPL", "Technology", "XLK", "Technology Hardware, Storage & Peripherals"),
    "MSFT": Classification("MSFT", "Technology", "XLK", "Systems Software"),
    "ARM": Classification("ARM", None, None, "Semiconductors"),
    "XOM": Classification("XOM", "Energy", "XLE", None),
    "CVX": Classification("CVX", "Energy", "XLE", "Integrated Oil & Gas"),
    "JPM": Classification("JPM", "Financials", "XLF", "Diversified Banks"),
}


def test_overlap_long_stock_plus_long_call_same_symbol():
    # Long 100 AAPL stock ($15k notional, $15k delta) + proposed long 1 call ($500 premium, $11.4k delta)
    holdings = [HoldingInput("s1", "AAPL", "AAPL|STOCK", 100, 150.0, "USD")]
    proposed = HoldingInput(
        "p1", "AAPL", "AAPL|185|2027-01-15|C", 1, 5.0, "USD",
        underlying_price=190.0, option_delta=0.6,
    )
    report = analyze_portfolio_overlap(
        holdings=holdings,
        proposed=proposed,
        portfolio_value_base=100_000.0,
        classifications=_BASE_CLS,
    )
    assert isinstance(report, PortfolioOverlapReport)
    assert report.enforced is False
    assert report.enforceable_rules_changed is False
    assert report.holdings_status == "evaluated"

    sb = report.symbol_bucket
    assert isinstance(sb, OverlapBucket)
    assert sb.overlap_status == "same_direction"
    assert sb.direction_basis == "delta_dollars"
    assert sb.opposing_effect is None
    assert sb.existing_signed_notional_base == pytest.approx(15_000.0)
    assert sb.existing_delta_dollars_base == pytest.approx(15_000.0)
    assert sb.projected_signed_notional_base == pytest.approx(15_500.0)
    assert sb.projected_delta_dollars_base == pytest.approx(26_400.0)
    assert sb.delta_change_base == pytest.approx(11_400.0)
    assert sb.existing_delta_dollars_pct == pytest.approx(15.0)
    assert sb.projected_delta_dollars_pct == pytest.approx(26.4)


def test_overlap_hedged_bucket_and_all_opposing_effects():
    # Existing hedged bucket: +$15k stock and -$7.5k put -> existing_net = +$7.5k (NOT "mixed")
    stock = HoldingInput("s1", "AAPL", "AAPL|STOCK", 100, 150.0, "USD")
    put = HoldingInput(
        "p_exist", "AAPL", "AAPL|140|2027-01-15|P", 1, 4.0, "USD",
        underlying_price=150.0, option_delta=-0.5,
    )

    # offsets_to_flat: proposed -$7.5k put
    r_flat = analyze_portfolio_overlap(
        holdings=[stock, put],
        proposed=HoldingInput(
            "prop", "AAPL", "AAPL|140|2027-01-15|P", 1, 4.0, "USD",
            underlying_price=150.0, option_delta=-0.5,
        ),
        portfolio_value_base=100_000.0,
        classifications=_BASE_CLS,
    )
    assert r_flat.symbol_bucket.existing_delta_dollars_base == pytest.approx(7_500.0)
    assert r_flat.symbol_bucket.projected_delta_dollars_base == pytest.approx(0.0)
    assert r_flat.symbol_bucket.overlap_status == "opposing"
    assert r_flat.symbol_bucket.direction_basis == "delta_dollars"
    assert r_flat.symbol_bucket.opposing_effect == "offsets_to_flat"

    # reduces_exposure: proposed -$3k put (delta=-0.2, underlying=150)
    r_red = analyze_portfolio_overlap(
        holdings=[stock, put],
        proposed=HoldingInput(
            "prop", "AAPL", "AAPL|140|2027-01-15|P", 1, 2.0, "USD",
            underlying_price=150.0, option_delta=-0.2,
        ),
        portfolio_value_base=100_000.0,
        classifications=_BASE_CLS,
    )
    assert r_red.symbol_bucket.overlap_status == "opposing"
    assert r_red.symbol_bucket.opposing_effect == "reduces_exposure"
    assert r_red.symbol_bucket.projected_delta_dollars_base == pytest.approx(4_500.0)

    # flips_direction: proposed -$15k put (2 contracts * -0.5 * 150 * 100)
    r_flip = analyze_portfolio_overlap(
        holdings=[stock, put],
        proposed=HoldingInput(
            "prop", "AAPL", "AAPL|140|2027-01-15|P", 2, 4.0, "USD",
            underlying_price=150.0, option_delta=-0.5,
        ),
        portfolio_value_base=100_000.0,
        classifications=_BASE_CLS,
    )
    assert r_flip.symbol_bucket.overlap_status == "opposing"
    assert r_flip.symbol_bucket.opposing_effect == "flips_direction"
    assert r_flip.symbol_bucket.projected_delta_dollars_base == pytest.approx(-7_500.0)

    # neutral_zero_delta when existing gross == 0 (deep-OTM call delta == 0.0)
    r_zero = analyze_portfolio_overlap(
        holdings=[
            HoldingInput(
                "z1", "AAPL", "AAPL|300|2027-01-15|C", 1, 0.05, "USD",
                underlying_price=150.0, option_delta=0.0,
            )
        ],
        proposed=HoldingInput("prop", "AAPL", "AAPL|STOCK", 10, 150.0, "USD"),
        portfolio_value_base=100_000.0,
        classifications=_BASE_CLS,
    )
    assert r_zero.symbol_bucket.overlap_status == "neutral_zero_delta"
    assert r_zero.symbol_bucket.direction_basis == "delta_dollars"
    assert r_zero.symbol_bucket.opposing_effect == "unknown"


def test_overlap_ieee754_tolerances_and_float64_absorption():
    # Float64 absorption: +100_000.0 stock vs option_delta=-1e-15, underlying_price=50.0 (scen = -5e-12)
    r_abs = analyze_portfolio_overlap(
        holdings=[HoldingInput("s1", "AAPL", "AAPL|STOCK", 1000, 100.0, "USD")],
        proposed=HoldingInput(
            "p1", "AAPL", "AAPL|100|2027-01-15|P", 1, 0.01, "USD",
            underlying_price=50.0, option_delta=-1e-15,
        ),
        portfolio_value_base=200_000.0,
        classifications=_BASE_CLS,
    )
    assert r_abs.symbol_bucket.overlap_status == "neutral_zero_delta"
    assert r_abs.symbol_bucket.opposing_effect == "unknown"

    # IEEE-754 float-offset: price=10.2 with deltas 0.15, 0.35, -0.5 -> offsets_to_flat
    r_off = analyze_portfolio_overlap(
        holdings=[
            HoldingInput(
                "c1", "AAPL", "AAPL|10|2027-01-15|C", 1, 1.0, "USD",
                underlying_price=10.2, option_delta=0.15,
            ),
            HoldingInput(
                "c2", "AAPL", "AAPL|10|2027-01-15|C", 1, 1.5, "USD",
                underlying_price=10.2, option_delta=0.35,
            ),
        ],
        proposed=HoldingInput(
            "p1", "AAPL", "AAPL|10|2027-01-15|P", 1, 1.0, "USD",
            underlying_price=10.2, option_delta=-0.5,
        ),
        portfolio_value_base=50_000.0,
        classifications=_BASE_CLS,
    )
    assert r_off.symbol_bucket.overlap_status == "opposing"
    assert r_off.symbol_bucket.opposing_effect == "offsets_to_flat"

    # IEEE-754 flat hedged bucket: 185.3 / fx=1.08 -> "mixed"
    fx = FxRates(base_currency="USD", rates_to_base={"EUR": 1.08}, as_of=NOW_UTC)
    r_hedged_fx = analyze_portfolio_overlap(
        holdings=[
            HoldingInput("s1", "SAP", "SAP|STOCK", 100, 185.3, "EUR"),
            HoldingInput(
                "p1", "SAP", "SAP|185|2027-01-15|P", 1, 5.0, "EUR",
                underlying_price=185.3, option_delta=-1.0,
            ),
        ],
        proposed=HoldingInput("prop", "SAP", "SAP|STOCK", 10, 185.3, "EUR"),
        portfolio_value_base=100_000.0,
        fx_rates=fx,
        classifications={"SAP": Classification("SAP", "Technology", "XLK", "Application Software")},
    )
    assert r_hedged_fx.symbol_bucket.overlap_status == "mixed"
    assert r_hedged_fx.symbol_bucket.direction_basis == "delta_dollars"
    assert r_hedged_fx.symbol_bucket.opposing_effect == "unknown"


def test_overlap_qualitative_sign_fallback_when_delta_unavailable():
    holdings = [
        HoldingInput("c1", "AAPL", "AAPL|185|2027-01-15|C", 1, 5.0, "USD", underlying_price=190.0),
    ]
    proposed = HoldingInput("p1", "AAPL", "AAPL|STOCK", 10, 190.0, "USD")
    report = analyze_portfolio_overlap(
        holdings=holdings,
        proposed=proposed,
        portfolio_value_base=100_000.0,
        classifications=_BASE_CLS,
    )
    sb = report.symbol_bucket
    assert sb.overlap_status == "same_direction"
    assert sb.direction_basis == "qualitative_sign"
    assert sb.opposing_effect == "unknown"
    assert sb.existing_delta_dollars_base is None
    assert sb.existing_signed_notional_base == pytest.approx(500.0)


def test_overlap_classification_uncertainty_taints_bucket_even_with_confirmed_match():
    # MSFT matches Technology + Systems Software; ARM has sector=None (taints sector bucket!)
    holdings = [
        HoldingInput("m1", "MSFT", "MSFT|STOCK", 10, 400.0, "USD"),
        HoldingInput("a1", "ARM", "ARM|STOCK", 20, 150.0, "USD"),
    ]
    proposed = HoldingInput("p1", "MSFT", "MSFT|STOCK", 5, 400.0, "USD")
    report = analyze_portfolio_overlap(
        holdings=holdings,
        proposed=proposed,
        portfolio_value_base=100_000.0,
        classifications=_BASE_CLS,
    )
    sec = report.sector_bucket
    assert sec.classification_incomplete is True
    assert sec.overlap_status == "unknown"
    assert sec.direction_basis == "unknown"
    assert sec.opposing_effect == "unknown"
    assert sec.existing_signed_notional_base is None
    assert sec.existing_delta_dollars_base is None
    assert sec.projected_delta_dollars_base is None
    assert sec.existing_delta_dollars_pct is None
    assert sec.unknown_reason == "incomplete_classification_coverage"
    assert "a1" in sec.incomplete_members
    assert sec.confirmed_member_ids == ("m1",)
    assert sec.confirmed_only_qualitative_direction == "+1"

    # Industry bucket has complete coverage (MSFT=Systems Software, ARM=Semiconductors)
    ind = report.industry_bucket
    assert ind.classification_incomplete is False
    assert ind.overlap_status == "same_direction"
    assert ind.existing_delta_dollars_base == pytest.approx(4_000.0)

    # Now test S&P-only XOM (industry=None) tainting AAPL's industry bucket
    report2 = analyze_portfolio_overlap(
        holdings=[
            HoldingInput("aa", "AAPL", "AAPL|STOCK", 10, 200.0, "USD"),
            HoldingInput("xx", "XOM", "XOM|STOCK", 10, 100.0, "USD"),
        ],
        proposed=HoldingInput("p2", "AAPL", "AAPL|STOCK", 5, 200.0, "USD"),
        portfolio_value_base=100_000.0,
        classifications=_BASE_CLS,
    )
    ind2 = report2.industry_bucket
    assert ind2.classification_incomplete is True
    assert ind2.overlap_status == "unknown"
    assert ind2.existing_delta_dollars_base is None
    assert ind2.unknown_reason == "incomplete_classification_coverage"
    assert "xx" in ind2.incomplete_members
    assert ind2.confirmed_member_ids == ("aa",)
    assert ind2.confirmed_only_qualitative_direction == "+1"


def test_overlap_symbol_contract_mismatch_taints_both_symbols_and_unrelated_dimensions():
    # (a) holding XOM with AAPL contract taints BOTH XOM and AAPL buckets and correlation
    bad_h = HoldingInput(
        "bad", "XOM", "AAPL|185|2025-05-16|C", 2, 5.0, "USD",
        multiplier=100, underlying_price=190.0, option_delta=0.5,
    )
    ok_aapl = HoldingInput("aa", "AAPL", "AAPL|STOCK", 10, 190.0, "USD")
    dates = _business_dates(25)
    rs = {
        "AAPL": _linear_returns("AAPL", dates, 0.001),
        "XOM": _linear_returns("XOM", dates, 0.002),
        "MSFT": _linear_returns("MSFT", dates, 0.003),
    }
    r_xom = analyze_portfolio_overlap(
        holdings=[bad_h, ok_aapl],
        proposed=HoldingInput("px", "XOM", "XOM|STOCK", 10, 110.0, "USD"),
        portfolio_value_base=100_000.0,
        classifications=_BASE_CLS,
        return_series=rs,
    )
    assert r_xom.symbol_bucket.overlap_status == "unknown"
    assert r_xom.symbol_bucket.existing_delta_dollars_base is None
    assert r_xom.symbol_bucket.unknown_reason == "symbol_contract_mismatch"
    assert "bad" in r_xom.symbol_bucket.incomplete_members
    assert r_xom.sector_bucket.overlap_status == "unknown"
    assert r_xom.industry_bucket.overlap_status == "unknown"
    xom_corr = next(e for e in r_xom.correlation.entries if e.symbol == "XOM")
    assert xom_corr.correlation is None
    assert xom_corr.reason == "symbol_contract_mismatch"

    r_aapl = analyze_portfolio_overlap(
        holdings=[bad_h, ok_aapl, HoldingInput("m1", "MSFT", "MSFT|STOCK", 5, 400.0, "USD")],
        proposed=HoldingInput("pa", "AAPL", "AAPL|STOCK", 10, 190.0, "USD"),
        portfolio_value_base=100_000.0,
        classifications=_BASE_CLS,
        return_series=rs,
    )
    assert r_aapl.symbol_bucket.overlap_status == "unknown"
    assert r_aapl.symbol_bucket.existing_delta_dollars_base is None
    assert r_aapl.symbol_bucket.unknown_reason == "symbol_contract_mismatch"
    assert "bad" in r_aapl.symbol_bucket.incomplete_members
    aapl_corr = next(e for e in r_aapl.correlation.entries if e.symbol == "AAPL")
    assert aapl_corr.correlation is None
    assert aapl_corr.reason == "symbol_contract_mismatch"
    assert r_aapl.correlation.max_abs_peer_correlation is None
    assert r_aapl.correlation.status == "incomplete"

    # (a2) empty-symbol mismatched holding must still taint parsed symbol in correlation summary
    r_empty_sym = analyze_portfolio_overlap(
        holdings=[
            HoldingInput("b", "", "MSFT|100|2027-01-15|C", 1, 5.0, "USD"),
            HoldingInput("x1", "XOM", "XOM|STOCK", 10, 110.0, "USD"),
        ],
        proposed=HoldingInput("pa", "AAPL", "AAPL|STOCK", 10, 190.0, "USD"),
        portfolio_value_base=100_000.0,
        classifications=_BASE_CLS,
        return_series=rs,
    )
    assert r_empty_sym.correlation.status == "incomplete"
    assert r_empty_sym.correlation.max_abs_peer_correlation is None
    assert "MSFT" in r_empty_sym.correlation.missing_peer_symbols
    msft_empty_corr = next(e for e in r_empty_sym.correlation.entries if e.symbol == "MSFT")
    assert msft_empty_corr.correlation is None
    assert msft_empty_corr.reason == "symbol_contract_mismatch"

    # (b) proposed carrying symbol_contract_mismatch -> correlation summary unknown, no identity 1.0
    r_bad_prop = analyze_portfolio_overlap(
        holdings=[HoldingInput("x1", "XOM", "XOM|STOCK", 10, 110.0, "USD"), HoldingInput("m1", "MSFT", "MSFT|STOCK", 5, 400.0, "USD")],
        proposed=HoldingInput("px", "XOM", "AAPL|185|2025-05-16|C", 1, 5.0, "USD", underlying_price=190.0, option_delta=0.5),
        portfolio_value_base=100_000.0,
        classifications=_BASE_CLS,
        return_series=rs,
    )
    assert r_bad_prop.correlation.status == "unknown"
    assert r_bad_prop.correlation.reason == "symbol_contract_mismatch"
    assert r_bad_prop.correlation.entries == ()
    assert r_bad_prop.correlation.max_abs_peer_correlation is None
    assert r_bad_prop.correlation.mean_peer_correlation is None

    # (c) holding MSFT with ARM contract (ARM sector=None) taints unrelated Energy sector bucket
    r_sec_taint = analyze_portfolio_overlap(
        holdings=[
            HoldingInput("t1", "MSFT", "ARM|100|2027-01-15|C", 1, 5.0, "USD"),
            HoldingInput("x1", "XOM", "XOM|STOCK", 10, 110.0, "USD"),
        ],
        proposed=HoldingInput("pc", "CVX", "CVX|STOCK", 5, 150.0, "USD"),
        portfolio_value_base=100_000.0,
        classifications=_BASE_CLS,
    )
    assert r_sec_taint.sector_bucket.overlap_status == "unknown"
    assert r_sec_taint.sector_bucket.existing_delta_dollars_base is None
    assert r_sec_taint.sector_bucket.unknown_reason == "symbol_contract_mismatch"
    assert "t1" in r_sec_taint.sector_bucket.incomplete_members

    # (d) holding AAPL with XOM contract (XOM industry=None) taints unrelated Systems Software industry bucket
    r_ind_taint = analyze_portfolio_overlap(
        holdings=[
            HoldingInput("t2", "AAPL", "XOM|100|2027-01-15|C", 1, 5.0, "USD"),
            HoldingInput("m1", "MSFT", "MSFT|STOCK", 5, 400.0, "USD"),
        ],
        proposed=HoldingInput("pm", "MSFT", "MSFT|STOCK", 5, 400.0, "USD"),
        portfolio_value_base=100_000.0,
        classifications=_BASE_CLS,
    )
    assert r_ind_taint.industry_bucket.overlap_status == "unknown"
    assert r_ind_taint.industry_bucket.existing_delta_dollars_base is None
    assert r_ind_taint.industry_bucket.unknown_reason == "symbol_contract_mismatch"
    assert "t2" in r_ind_taint.industry_bucket.incomplete_members


def test_overlap_holdings_none_vs_empty_and_missing_portfolio_value():
    proposed = HoldingInput("p1", "AAPL", "AAPL|STOCK", 10, 150.0, "USD")

    r_none = analyze_portfolio_overlap(
        holdings=None, proposed=proposed, portfolio_value_base=100_000.0, classifications=_BASE_CLS
    )
    assert r_none.holdings_status == "unknown"
    assert r_none.symbol_bucket.overlap_status == "unknown"
    assert r_none.symbol_bucket.existing_delta_dollars_base is None
    assert r_none.portfolio_bucket.overlap_status == "unknown"
    assert r_none.correlation.status == "unknown"
    assert r_none.enforceable_baseline.status == "unknown"

    r_empty = analyze_portfolio_overlap(
        holdings=[], proposed=proposed, portfolio_value_base=100_000.0, classifications=_BASE_CLS
    )
    assert r_empty.holdings_status == "empty"
    assert r_empty.symbol_bucket.overlap_status == "none"
    assert r_empty.symbol_bucket.opposing_effect is None
    assert r_empty.symbol_bucket.existing_delta_dollars_base == 0.0
    assert r_empty.symbol_bucket.projected_delta_dollars_base == pytest.approx(1_500.0)
    assert r_empty.symbol_bucket.projected_delta_dollars_pct == pytest.approx(1.5)

    for bad_pv in (None, 0.0, -10_000.0, True, math.nan):
        r_pv = analyze_portfolio_overlap(
            holdings=[], proposed=proposed, portfolio_value_base=bad_pv, classifications=_BASE_CLS  # type: ignore[arg-type]
        )
        assert r_pv.portfolio_value_base is None
        assert r_pv.symbol_bucket.projected_delta_dollars_pct is None
        assert r_pv.symbol_bucket.projected_signed_notional_pct is None

    # Missing/zero/bool scenario size
    for bad_qty in (None, 0, True):
        r_bq = analyze_portfolio_overlap(
            holdings=[HoldingInput("s1", "AAPL", "AAPL|STOCK", 10, 150.0, "USD")],
            proposed=HoldingInput("p", "AAPL", "AAPL|STOCK", bad_qty, 150.0, "USD"),  # type: ignore[arg-type]
            portfolio_value_base=100_000.0,
            classifications=_BASE_CLS,
        )
        assert r_bq.symbol_bucket.overlap_status == "unknown"
        assert r_bq.symbol_bucket.existing_delta_dollars_base is None


def test_overlap_missing_fx_taints_affected_bucket_and_portfolio_only():
    fx = FxRates(base_currency="USD", rates_to_base={"CAD": 0.74}, as_of=NOW_UTC)
    holdings = [
        HoldingInput("e1", "SAP", "SAP|STOCK", 10, 200.0, "EUR"),  # missing EUR FX
        HoldingInput("x1", "XOM", "XOM|STOCK", 10, 100.0, "USD"),  # unaffected Energy
    ]
    cls = {
        **_BASE_CLS,
        "SAP": Classification("SAP", "Technology", "XLK", "Application Software"),
    }
    report = analyze_portfolio_overlap(
        holdings=holdings,
        proposed=HoldingInput("pc", "CVX", "CVX|STOCK", 5, 100.0, "USD"),
        portfolio_value_base=100_000.0,
        fx_rates=fx,
        classifications=cls,
    )
    assert report.sector_bucket.existing_delta_dollars_base == pytest.approx(1_000.0)
    assert report.sector_bucket.overlap_status == "same_direction"
    assert report.portfolio_bucket.existing_signed_notional_base is None
    assert report.portfolio_bucket.existing_delta_dollars_base is None
    assert "e1" in report.portfolio_bucket.incomplete_members

    # Affected Technology bucket (SAP with missing EUR FX) must be tainted to None
    r_tech = analyze_portfolio_overlap(
        holdings=holdings,
        proposed=HoldingInput("pa", "AAPL", "AAPL|STOCK", 5, 190.0, "USD"),
        portfolio_value_base=100_000.0,
        fx_rates=fx,
        classifications=cls,
    )
    assert r_tech.sector_bucket.existing_delta_dollars_base is None
    assert "e1" in r_tech.sector_bucket.incomplete_members


# ── T2: Correlation analysis ─────────────────────────────────────────────────


def _business_dates(count: int, start_str: str = "2026-01-05") -> list[str]:
    from datetime import date as _date
    d = _date.fromisoformat(start_str)
    out: list[str] = []
    while len(out) < count:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def _linear_returns(symbol: str, dates: list[str], offset: float, basis: str = "adj_close") -> ReturnSeries:
    obs = [
        ReturnObservation(dates[i - 1], dates[i], offset + 0.001 * ((i % 7) - 3))
        for i in range(1, len(dates))
    ]
    return ReturnSeries(symbol=symbol, returns=obs, adjustment_basis=basis)


def test_correlation_exact_hand_computed_pearson_and_self_exclusion():
    dates = _business_dates(21)  # 20 consecutive trading-day return intervals
    xs = [float(i - 10) / 100.0 for i in range(1, 21)]
    ys = [2.0 * x + 0.01 if i % 2 == 0 else -0.5 * x for i, x in enumerate(xs)]

    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    expected_r = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / math.sqrt(
        sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys)
    )

    rs = {
        "AAPL": ReturnSeries(
            "AAPL",
            [ReturnObservation(dates[i - 1], dates[i], xs[i - 1]) for i in range(1, 21)],
            adjustment_basis="adj_close",
        ),
        "MSFT": ReturnSeries(
            "MSFT",
            [ReturnObservation(dates[i - 1], dates[i], ys[i - 1]) for i in range(1, 21)],
            adjustment_basis="adj_close",
        ),
    }
    report = analyze_portfolio_overlap(
        holdings=[
            HoldingInput("a1", "AAPL", "AAPL|STOCK", 10, 150.0, "USD"),
            HoldingInput("m1", "MSFT", "MSFT|STOCK", 5, 400.0, "USD"),
        ],
        proposed=HoldingInput("pa", "AAPL", "AAPL|STOCK", 5, 150.0, "USD"),
        portfolio_value_base=100_000.0,
        classifications=_BASE_CLS,
        return_series=rs,
        overlap_window_days=20,
        min_paired_returns=20,
    )
    corr = report.correlation
    assert isinstance(corr, CorrelationSummary)
    assert corr.status == "evaluated"
    assert corr.basis == "underlying_simple_returns"
    assert corr.window_start == dates[1]
    assert corr.window_end == dates[20]
    assert corr.missing_peer_symbols == ()

    by_sym = {e.symbol: e for e in corr.entries}
    assert by_sym["AAPL"].is_same_symbol is True
    assert by_sym["AAPL"].basis == "identity"
    assert by_sym["AAPL"].correlation == 1.0

    msft_e = by_sym["MSFT"]
    assert isinstance(msft_e, CorrelationEntry)
    assert msft_e.basis == "underlying_simple_returns"
    assert msft_e.paired_count == 20
    assert msft_e.correlation == pytest.approx(expected_r, rel=1e-12, abs=1e-12)
    assert msft_e.reason is None

    # Self-symbol AAPL excluded from peer_correlations / summary stats
    assert [e.symbol for e in corr.peer_correlations] == ["MSFT"]
    assert corr.max_abs_peer_correlation == pytest.approx(abs(expected_r), rel=1e-12, abs=1e-12)
    assert corr.mean_peer_correlation == pytest.approx(expected_r, rel=1e-12, abs=1e-12)


def test_correlation_missing_day_gap_not_paired_while_weekend_pairs_cleanly():
    # 22 business days -> 21 returns; remove Tuesday index 2 from AAPL closes only
    dates = _business_dates(22)  # dates[0]=Mon, [1]=Tue, [2]=Wed, [3]=Thu, [4]=Fri, [5]=Mon
    aapl_closes = [(d, 100.0 + i * 0.7 + (i % 3) * 0.4) for i, d in enumerate(dates) if i != 1]
    msft_closes = [(d, 200.0 + i * 1.1 + (i % 4) * 0.3) for i, d in enumerate(dates)]

    aapl_rs = returns_from_closes("AAPL", aapl_closes, adjustment_basis="adj_close")
    msft_rs = returns_from_closes("MSFT", msft_closes, adjustment_basis="adj_close")
    # AAPL has (Mon, Wed) bridged interval while MSFT has (Tue, Wed)
    assert any(o.prev_date_iso == dates[0] and o.date_iso == dates[2] for o in aapl_rs.returns)
    assert any(o.prev_date_iso == dates[1] and o.date_iso == dates[2] for o in msft_rs.returns)
    # Normal weekend (Fri, Mon) present in both
    assert any(o.prev_date_iso == dates[4] and o.date_iso == dates[5] for o in aapl_rs.returns)
    assert any(o.prev_date_iso == dates[4] and o.date_iso == dates[5] for o in msft_rs.returns)

    report = analyze_portfolio_overlap(
        holdings=[HoldingInput("m1", "MSFT", "MSFT|STOCK", 5, 200.0, "USD")],
        proposed=HoldingInput("pa", "AAPL", "AAPL|STOCK", 5, 100.0, "USD"),
        return_series={"AAPL": aapl_rs, "MSFT": msft_rs},
        overlap_window_days=20,
        min_paired_returns=18,
    )
    msft_e = report.correlation.entries[0]
    # Out of 20 AAPL intervals, (Mon, Wed) MUST NOT pair with MSFT's (Tue, Wed) -> 19 pairs, NOT 20!
    assert msft_e.paired_count == 19
    assert msft_e.reason is None


def test_correlation_ieee754_constant_series_zero_variance_guard():
    dates = _business_dates(30)
    alt = [0.01 if i % 2 == 0 else -0.01 for i in range(21)]
    alt29 = [0.01 if i % 2 == 0 else -0.01 for i in range(29)]
    cases = [
        ([0.01] * 20, [0.01] * 20, 20),
        ([0.01] * 20, [0.07] * 20, 20),
        ([0.01] * 21, alt, 21),
        ([0.01] * 29, alt29, 29),
    ]
    for xs, ys, n in cases:
        rs = {
            "AAPL": ReturnSeries(
                "AAPL",
                [ReturnObservation(dates[i - 1], dates[i], xs[i - 1]) for i in range(1, n + 1)],
                adjustment_basis="adj_close",
            ),
            "MSFT": ReturnSeries(
                "MSFT",
                [ReturnObservation(dates[i - 1], dates[i], ys[i - 1]) for i in range(1, n + 1)],
                adjustment_basis="adj_close",
            ),
        }
        report = analyze_portfolio_overlap(
            holdings=[HoldingInput("m1", "MSFT", "MSFT|STOCK", 5, 200.0, "USD")],
            proposed=HoldingInput("pa", "AAPL", "AAPL|STOCK", 5, 100.0, "USD"),
            return_series=rs,
            overlap_window_days=n,
            min_paired_returns=20,
        )
        msft_e = report.correlation.entries[0]
        assert msft_e.correlation is None
        assert msft_e.reason == "zero_variance"


def test_correlation_return_series_validation_and_newest_first_sorting():
    dates = _business_dates(121)

    # Duplicate date
    dup = validate_return_series(
        ReturnSeries(
            "AAPL",
            [ReturnObservation(dates[0], dates[1], 0.01), ReturnObservation(dates[0], dates[1], 0.02)],
            "adj_close",
        )
    )
    assert isinstance(dup, ValidatedReturnSeries)
    assert dup.valid is False
    assert dup.reason == "duplicate_date"

    # Bool return
    b_ret = validate_return_series(
        ReturnSeries("AAPL", [ReturnObservation(dates[0], dates[1], True)], "adj_close")  # type: ignore[arg-type]
    )
    assert b_ret.valid is False
    assert b_ret.reason == "non_finite_return"

    # NaN / +Inf / -Inf return
    for bad_val in (math.nan, math.inf, -math.inf):
        bad_ret = validate_return_series(
            ReturnSeries("AAPL", [ReturnObservation(dates[0], dates[1], bad_val)], "adj_close")
        )
        assert bad_ret.valid is False
        assert bad_ret.reason == "non_finite_return"

    # Non-padded date
    bad_d = validate_return_series(
        ReturnSeries("AAPL", [ReturnObservation("2026-6-1", "2026-06-02", 0.01)], "adj_close")
    )
    assert bad_d.valid is False
    assert bad_d.reason == "invalid_series"

    # Empty adjustment_basis
    empty_b = validate_return_series(
        ReturnSeries("AAPL", [ReturnObservation(dates[0], dates[1], 0.01)], "   ")
    )
    assert empty_b.valid is False
    assert empty_b.reason == "missing_adjustment_basis"

    # Invalid window / as_of_date parameters raise ValueError
    with pytest.raises(ValueError):
        analyze_portfolio_overlap(
            holdings=[], proposed=HoldingInput("p", "AAPL", "AAPL|STOCK", 1, 100.0, "USD"),
            overlap_window_days=True,  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError):
        analyze_portfolio_overlap(
            holdings=[], proposed=HoldingInput("p", "AAPL", "AAPL|STOCK", 1, 100.0, "USD"),
            min_paired_returns=61, overlap_window_days=60,
        )
    with pytest.raises(ValueError):
        analyze_portfolio_overlap(
            holdings=[], proposed=HoldingInput("p", "AAPL", "AAPL|STOCK", 1, 100.0, "USD"),
            as_of_date="2026-6-1",
        )

    # Newest-first 120 rows must be sorted ascending before [-60:] slice
    obs_asc = [ReturnObservation(dates[i - 1], dates[i], 0.001 * i) for i in range(1, 121)]
    obs_newest_first = list(reversed(obs_asc))
    rs = {
        "AAPL": ReturnSeries("AAPL", obs_newest_first, "adj_close"),
        "MSFT": ReturnSeries("MSFT", obs_asc, "adj_close"),
    }
    report = analyze_portfolio_overlap(
        holdings=[HoldingInput("m1", "MSFT", "MSFT|STOCK", 5, 200.0, "USD")],
        proposed=HoldingInput("pa", "AAPL", "AAPL|STOCK", 5, 100.0, "USD"),
        return_series=rs,
        overlap_window_days=60,
        min_paired_returns=20,
    )
    assert report.correlation.window_start == obs_asc[-60].date_iso
    assert report.correlation.window_end == obs_asc[-1].date_iso
    assert report.correlation.entries[0].paired_count == 60
    assert report.correlation.entries[0].correlation == pytest.approx(1.0)


def test_correlation_sparse_peer_does_not_stretch_window_and_incomplete_peer_taints_summary():
    dates = _business_dates(41)
    aapl_obs = [ReturnObservation(dates[i - 1], dates[i], 0.002 * ((i % 5) - 2)) for i in range(1, 41)]
    msft_obs = [ReturnObservation(dates[i - 1], dates[i], 0.002 * ((i % 5) - 2)) for i in range(21, 41)]
    # XOM only has 19 observations inside the 20-day window (exact boundary min_paired_returns - 1)
    xom_obs = [ReturnObservation(dates[i - 1], dates[i], 0.003 * ((i % 5) - 2)) for i in range(22, 41)]
    rs = {
        "AAPL": ReturnSeries("AAPL", aapl_obs, "adj_close"),
        "MSFT": ReturnSeries("MSFT", msft_obs, "adj_close"),
        "XOM": ReturnSeries("XOM", xom_obs, "adj_close"),
    }
    report = analyze_portfolio_overlap(
        holdings=[
            HoldingInput("m1", "MSFT", "MSFT|STOCK", 5, 200.0, "USD"),
            HoldingInput("x1", "XOM", "XOM|STOCK", 5, 100.0, "USD"),
        ],
        proposed=HoldingInput("pa", "AAPL", "AAPL|STOCK", 5, 100.0, "USD"),
        return_series=rs,
        overlap_window_days=20,
        min_paired_returns=20,
    )
    corr = report.correlation
    assert corr.window_start == aapl_obs[-20].date_iso
    assert corr.window_end == aapl_obs[-1].date_iso
    by_sym = {e.symbol: e for e in corr.entries}
    assert by_sym["MSFT"].correlation == pytest.approx(1.0)
    assert by_sym["XOM"].paired_count == 19
    assert by_sym["XOM"].correlation is None
    assert by_sym["XOM"].reason == "insufficient_paired_returns"
    # Incomplete peer taints summary stats (never drops XOM to report reassuringly low max)
    assert corr.max_abs_peer_correlation is None
    assert corr.mean_peer_correlation is None
    assert corr.missing_peer_symbols == ("XOM",)
    assert corr.status == "incomplete"

    # Basis mismatch
    rs_basis = {
        "AAPL": ReturnSeries("AAPL", aapl_obs, "adj_close"),
        "MSFT": ReturnSeries("MSFT", msft_obs, "raw_close"),
    }
    r_bm = analyze_portfolio_overlap(
        holdings=[HoldingInput("m1", "MSFT", "MSFT|STOCK", 5, 200.0, "USD")],
        proposed=HoldingInput("pa", "AAPL", "AAPL|STOCK", 5, 100.0, "USD"),
        return_series=rs_basis,
        overlap_window_days=20,
        min_paired_returns=20,
    )
    assert r_bm.correlation.entries[0].correlation is None
    assert r_bm.correlation.entries[0].reason == "basis_mismatch"


def test_returns_from_closes_rejects_bad_inputs():
    with pytest.raises(ValueError):
        returns_from_closes("AAPL", [("2026-01-05", 100.0), ("2026-01-05", 101.0)], adjustment_basis="adj")
    with pytest.raises(ValueError):
        returns_from_closes("AAPL", [("2026-1-5", 100.0), ("2026-01-06", 101.0)], adjustment_basis="adj")
    with pytest.raises(ValueError):
        returns_from_closes("AAPL", [("2026-01-05", True), ("2026-01-06", 101.0)], adjustment_basis="adj")  # type: ignore[list-item]
    with pytest.raises(ValueError):
        returns_from_closes("AAPL", [("2026-01-05", 0.0), ("2026-01-06", 101.0)], adjustment_basis="adj")
    with pytest.raises(ValueError):
        returns_from_closes("AAPL", [("2026-01-05", 100.0), ("2026-01-06", 101.0)], adjustment_basis="")


# ── T2: EnforceableBaseline ──────────────────────────────────────────────────


def test_enforceable_baseline_all_preconditions_and_fx_conversion():
    proposed_ok = HoldingInput("p1", "NVDA", "NVDA|STOCK", 10, 100.0, "USD")

    # Evaluated baseline (enforced=False)
    r_ok = analyze_portfolio_overlap(
        holdings=[HoldingInput("m1", "MSFT", "MSFT|STOCK", 10, 400.0, "USD")],
        proposed=proposed_ok,
        portfolio_value_base=100_000.0,
        daily_recommendation_count=0,
    )
    eb = r_ok.enforceable_baseline
    assert isinstance(eb, EnforceableBaseline)
    assert eb.status == "evaluated"
    assert eb.approved is True
    assert eb.enforced is False
    assert eb.portfolio_exposure_pct == pytest.approx(5.0)

    # Non-USD base_currency rejected
    r_eur_base = analyze_portfolio_overlap(
        holdings=[],
        proposed=HoldingInput("p1", "NVDA", "NVDA|STOCK", 10, 100.0, "EUR"),
        portfolio_value_base=100_000.0,
        base_currency="EUR",
    )
    assert r_eur_base.enforceable_baseline.status == "unknown"
    assert r_eur_base.enforceable_baseline.reason == "unsupported_base_currency_for_risk_gate"

    # Case-insensitive duplicate symbol caught ("aapl" vs "AAPL")
    r_dup_sym = analyze_portfolio_overlap(
        holdings=[HoldingInput("a1", "aapl", "AAPL|STOCK", 10, 150.0, "USD")],
        proposed=HoldingInput("pa", "AAPL", "AAPL|STOCK", 5, 150.0, "USD"),
        portfolio_value_base=100_000.0,
    )
    assert r_dup_sym.enforceable_baseline.status == "evaluated"
    assert r_dup_sym.enforceable_baseline.approved is False
    assert "duplicate_symbol_already_open" in r_dup_sym.enforceable_baseline.reasons

    # FX-converted both existing holding and proposed unit_price into USD
    fx = FxRates(base_currency="USD", rates_to_base={"EUR": 2.0}, as_of=NOW_UTC)
    r_fx = analyze_portfolio_overlap(
        holdings=[HoldingInput("s1", "SAP", "SAP|STOCK", 10, 100.0, "EUR")],  # $2,000 USD
        proposed=HoldingInput("p1", "NVDA", "NVDA|STOCK", 10, 150.0, "EUR"),  # $3,000 USD
        portfolio_value_base=100_000.0,
        fx_rates=fx,
    )
    assert r_fx.enforceable_baseline.status == "evaluated"
    assert r_fx.enforceable_baseline.approved is True
    assert r_fx.enforceable_baseline.portfolio_exposure_pct == pytest.approx(5.0)

    # Non-USD holding with enforceable_positions passthrough rejected
    r_non_usd_ep = analyze_portfolio_overlap(
        holdings=[HoldingInput("s1", "SAP", "SAP|STOCK", 10, 100.0, "EUR")],
        proposed=proposed_ok,
        portfolio_value_base=100_000.0,
        fx_rates=fx,
        enforceable_positions=[
            PortfolioPosition("SAP", "SAP|STOCK", 10, 100.0, 100.0, 1_000.0)
        ],
    )
    assert r_non_usd_ep.enforceable_baseline.status == "unknown"
    assert r_non_usd_ep.enforceable_baseline.reason == "non_usd_enforceable_positions"

    # Dollar-residual hold without enforceable_positions rejected
    row = _orm_row("R1", "AAPL", "AAPL|185|2027-01-15|C", "Bullish", 3.0, 1)
    hold = _orm_hold("A1", "AAPL|185|2027-01-15|C", 1, "5", 100, "500", saved_rec_id="R1", coverage_quantity=1)
    bundle = holdings_from_orm([row], [hold], currency="USD")
    r_no_ep = analyze_portfolio_overlap(
        holdings=bundle.holdings,
        proposed=proposed_ok,
        portfolio_value_base=100_000.0,
    )
    assert r_no_ep.enforceable_baseline.status == "unknown"
    assert r_no_ep.enforceable_baseline.reason == "missing_enforceable_positions_for_residual_hold"

    # Dollar-residual hold WITH enforceable_positions succeeds (enforced=False)
    r_with_ep = analyze_portfolio_overlap(
        holdings=bundle.holdings,
        proposed=proposed_ok,
        portfolio_value_base=100_000.0,
        enforceable_positions=bundle.enforceable_positions,
    )
    assert r_with_ep.enforceable_baseline.status == "evaluated"
    assert r_with_ep.enforceable_baseline.approved is True
    assert r_with_ep.enforceable_baseline.enforced is False

    # Existing non-|STOCK contract with multiplier=1 rejected
    r_bad_mult = analyze_portfolio_overlap(
        holdings=[HoldingInput("w1", "FOO", "FOO|WEIRD", 1, 100.0, "USD", multiplier=1)],
        proposed=proposed_ok,
        portfolio_value_base=100_000.0,
    )
    assert r_bad_mult.enforceable_baseline.status == "unknown"
    assert r_bad_mult.enforceable_baseline.reason == "multiplier_mismatch_for_risk_gate"

    # Residual hold with bad multiplier rejected
    r_res_mult = analyze_portfolio_overlap(
        holdings=[
            HoldingInput(
                "hold:a1", "AAPL", "AAPL|185|2027-01-15|C", None, 5.0, "USD",
                multiplier=50, source="hold", residual_notional_override=200.0,
            )
        ],
        proposed=proposed_ok,
        portfolio_value_base=100_000.0,
        enforceable_positions=[PortfolioPosition("AAPL", "AAPL|185|2027-01-15|C", 1, 5.0, 5.0, 200.0)],
    )
    assert r_res_mult.enforceable_baseline.status == "unknown"
    assert r_res_mult.enforceable_baseline.reason == "multiplier_mismatch_for_risk_gate"

    # Short scenario rejected
    r_short = analyze_portfolio_overlap(
        holdings=[],
        proposed=HoldingInput("ps", "NVDA", "NVDA|STOCK", -10, 100.0, "USD"),
        portfolio_value_base=100_000.0,
    )
    assert r_short.enforceable_baseline.status == "unknown"
    assert r_short.enforceable_baseline.reason == "short_scenario_not_modeled_by_long_risk_gate"

    # Bool / negative daily_recommendation_count rejected
    for bad_cnt in (True, False, -1, 1.0):
        r_cnt = analyze_portfolio_overlap(
            holdings=[],
            proposed=proposed_ok,
            portfolio_value_base=100_000.0,
            daily_recommendation_count=bad_cnt,  # type: ignore[arg-type]
        )
        assert r_cnt.enforceable_baseline.status == "unknown"
        assert r_cnt.enforceable_baseline.reason == "invalid_daily_recommendation_count"

    # Duplicate holding_id taints buckets AND enforceable baseline
    r_dup_id = analyze_portfolio_overlap(
        holdings=[
            HoldingInput("d1", "MSFT", "MSFT|STOCK", 5, 400.0, "USD"),
            HoldingInput("d1", "MSFT", "MSFT|STOCK", 5, 400.0, "USD"),
        ],
        proposed=proposed_ok,
        portfolio_value_base=100_000.0,
        classifications=_BASE_CLS,
    )
    assert r_dup_id.portfolio_bucket.overlap_status == "unknown"
    assert r_dup_id.portfolio_bucket.unknown_reason == "duplicate_holding_id"
    assert r_dup_id.enforceable_baseline.status == "unknown"
    assert r_dup_id.enforceable_baseline.reason == "duplicate_holding_id"


# ── Code audit round 1 regression tests (F1–F4) ──────────────────────────────


def test_audit_r1_f1_unparseable_or_empty_symbol_holding_taints_symbol_and_correlation():
    hold = _orm_hold("A1", "AAPL|OPT", 1, "5", 100, "500")
    bundle = holdings_from_orm([], [hold], currency="USD")
    dates = _business_dates(25)
    rs = {
        "AAPL": ReturnSeries(
            "AAPL",
            [ReturnObservation(dates[i - 1], dates[i], 0.002 * ((i % 5) - 2)) for i in range(1, 22)],
            "adj_close",
        ),
        "MSFT": ReturnSeries(
            "MSFT",
            [ReturnObservation(dates[i - 1], dates[i], 0.002 * ((i % 5) - 2)) for i in range(1, 22)],
            "adj_close",
        ),
    }
    report = analyze_portfolio_overlap(
        holdings=bundle.holdings + [HoldingInput("m1", "MSFT", "MSFT|STOCK", 1, 100.0, "USD")],
        proposed=HoldingInput("p1", "AAPL", "AAPL|STOCK", 10, 150.0, "USD"),
        portfolio_value_base=100_000.0,
        classifications=_BASE_CLS,
        return_series=rs,
        overlap_window_days=20,
        min_paired_returns=20,
    )
    assert report.symbol_bucket.overlap_status == "unknown"
    assert report.symbol_bucket.unknown_reason == "missing_holding_symbol"
    assert report.symbol_bucket.existing_signed_notional_base is None
    assert report.symbol_bucket.existing_delta_dollars_base is None
    assert "hold:A1" in report.symbol_bucket.incomplete_members
    assert report.correlation.status == "incomplete"
    assert report.correlation.reason == "missing_holding_symbol"
    assert report.correlation.max_abs_peer_correlation is None
    assert report.correlation.mean_peer_correlation is None
    assert "<missing_symbol:hold:A1>" in report.correlation.missing_peer_symbols


def test_audit_r1_f2_short_stock_and_unlinked_stock_exposure_holds():
    # (1) Linked Bearish |STOCK residual hold must carry negative signed notional (-50, total -1550).
    short_row = _orm_row("R1", "AAPL", "AAPL|STOCK", "Bearish", 150.0, 10)
    short_hold = _orm_hold("A1", "AAPL|STOCK", 10, "155", 1, "1550", saved_rec_id="R1", coverage_quantity=10)
    b1 = holdings_from_orm([short_row], [short_hold], currency="USD")
    r1 = analyze_portfolio_overlap(
        holdings=b1.holdings,
        proposed=HoldingInput("p1", "AAPL", "AAPL|STOCK", 5, 155.0, "USD"),
        portfolio_value_base=100_000.0,
        classifications=_BASE_CLS,
    )
    assert r1.symbol_bucket.existing_signed_notional_base == pytest.approx(-1_550.0)
    assert r1.symbol_bucket.existing_abs_notional_base == pytest.approx(1_550.0)
    assert r1.enforceable_baseline.status == "unknown"

    # (2) Unlinked |STOCK ExposureHold lacks stored direction (SELL OPEN allowed by broker.py).
    unlinked_stk = _orm_hold("A2", "AAPL|STOCK", 10, "150", 1, "1500")
    b2 = holdings_from_orm([], [unlinked_stk], currency="USD")
    assert any(iss.code == "unknown_hold_direction" for iss in b2.issues)
    ev2 = evaluate_holding(b2.holdings[0], base_currency="USD", fx_rates=None, now_utc=NOW_UTC)
    assert ev2.signed_qty is None
    assert ev2.signed_notional_base is None
    assert ev2.abs_notional_base == pytest.approx(1_500.0)
    assert ev2.capital_at_risk_base == pytest.approx(1_500.0)
    assert ev2.delta_dollars_base is None
    assert ev2.directional_sign is None
    r2 = analyze_portfolio_overlap(
        holdings=b2.holdings,
        proposed=HoldingInput("p1", "AAPL", "AAPL|STOCK", 5, 150.0, "USD"),
        portfolio_value_base=100_000.0,
        classifications=_BASE_CLS,
    )
    assert r2.symbol_bucket.overlap_status == "unknown"
    assert r2.enforceable_baseline.status == "unknown"


def test_audit_r1_f3_series_symbol_mismatch_rejected():
    dates = _business_dates(25)
    obs = [ReturnObservation(dates[i - 1], dates[i], 0.002 * ((i % 5) - 2)) for i in range(1, 22)]
    # Peer key MSFT carries ReturnSeries(symbol="AAPL")
    rs_peer_bad = {
        "AAPL": ReturnSeries("AAPL", obs, "adj_close"),
        "MSFT": ReturnSeries("AAPL", obs, "adj_close"),
    }
    r_peer = analyze_portfolio_overlap(
        holdings=[HoldingInput("m1", "MSFT", "MSFT|STOCK", 5, 200.0, "USD")],
        proposed=HoldingInput("pa", "AAPL", "AAPL|STOCK", 5, 100.0, "USD"),
        return_series=rs_peer_bad,
        overlap_window_days=20,
        min_paired_returns=20,
    )
    assert r_peer.correlation.status == "incomplete"
    assert r_peer.correlation.entries[0].correlation is None
    assert r_peer.correlation.entries[0].reason == "series_symbol_mismatch"
    assert r_peer.correlation.max_abs_peer_correlation is None

    # Proposed key AAPL carries ReturnSeries(symbol="MSFT")
    rs_prop_bad = {
        "AAPL": ReturnSeries("MSFT", obs, "adj_close"),
        "MSFT": ReturnSeries("MSFT", obs, "adj_close"),
    }
    r_prop = analyze_portfolio_overlap(
        holdings=[HoldingInput("m1", "MSFT", "MSFT|STOCK", 5, 200.0, "USD")],
        proposed=HoldingInput("pa", "AAPL", "AAPL|STOCK", 5, 100.0, "USD"),
        return_series=rs_prop_bad,
        overlap_window_days=20,
        min_paired_returns=20,
    )
    assert r_prop.correlation.status == "unknown"
    assert r_prop.correlation.reason == "series_symbol_mismatch"
    assert r_prop.correlation.max_abs_peer_correlation is None


def test_audit_r1_f4_validate_return_series_rejects_overlapping_intervals():
    dates = _business_dates(25)
    # Cumulative-from-start overlapping intervals sharing prior trading days
    cum_obs = [ReturnObservation(dates[0], dates[i], 0.001 * i) for i in range(1, 22)]
    res = validate_return_series(ReturnSeries("AAPL", cum_obs, "adj_close"))
    assert res.valid is False
    assert res.reason == "overlapping_interval"

    # Non-overlapping intervals with a gap remain valid
    gapped = [
        ReturnObservation(dates[0], dates[2], 0.01),
        ReturnObservation(dates[2], dates[3], -0.005),
        ReturnObservation(dates[4], dates[5], 0.002),
    ]
    res_ok = validate_return_series(ReturnSeries("AAPL", gapped, "adj_close"))
    assert res_ok.valid is True
