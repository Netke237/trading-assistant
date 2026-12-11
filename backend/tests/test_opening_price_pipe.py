"""opening_price accepts the pipe contract form (MOBILE-P3-PAPER-TRADE plan 3.4).

The market-order price feeds the daily risk budget, so the only contract that may
be priced is exactly the one named: strike, expiry and right.
"""
import httpx
import pytest

from app.data import market
from app.services import daily_risk
from app.services.daily_risk_hooks import opening_price

QUOTES = {
    "AAPL261016C00185000": 2.5,
    "AAPL261016P00185000": 7.0,
    "AAPL261016C00022000": 160.0,
    "AAPL261016C00022500": 159.5,
    "AAPL261023C00185000": 3.1,
}


@pytest.fixture
def quotes(monkeypatch):
    """Fake Tradier quote endpoint: answers for exactly the symbol asked."""
    class Fake:
        asked: list[str] = []
        answer_symbol = None  # set to make the broker answer for another contract

    fake = Fake()
    fake.asked = []

    async def get(client, url, *, headers, params, retries):
        assert url.endswith("/v1/markets/quotes") and retries == 0
        symbol = params["symbols"]
        fake.asked.append(symbol)
        answered = fake.answer_symbol or symbol
        body = (
            {"quotes": {"quote": {"symbol": answered, "ask": QUOTES[answered]}}}
            if answered in QUOTES else {"quotes": {"unmatched_symbols": {"symbol": symbol}}}
        )
        return httpx.Response(200, json=body, request=httpx.Request("GET", url))

    monkeypatch.setattr(market, "_tradier_get_async", get)
    monkeypatch.setattr(market, "_tradier_base", lambda: "https://quotes.invalid")
    monkeypatch.setattr(market, "_headers", lambda: {})
    return fake


@pytest.mark.parametrize("instrument,occ", [
    ("AAPL|185|2026-10-16|C", "AAPL261016C00185000"),
    ("AAPL|185.0|2026-10-16|C", "AAPL261016C00185000"),
    ("AAPL|185|2026-10-16|P", "AAPL261016P00185000"),
    ("AAPL|22|2026-10-16|C", "AAPL261016C00022000"),
    ("AAPL|22.5|2026-10-16|C", "AAPL261016C00022500"),
    ("AAPL|185|2026-10-23|C", "AAPL261023C00185000"),
])
async def test_pipe_form_prices_exactly_that_contract(quotes, instrument, occ):
    assert await opening_price(instrument, "MKT", None) == QUOTES[occ]
    assert quotes.asked == [occ]


async def test_occ_form_is_unchanged(quotes):
    assert await opening_price("AAPL261016C00185000", "MKT", None) == 2.5
    assert quotes.asked == ["AAPL261016C00185000"]


@pytest.mark.parametrize("answered", [
    "AAPL261016P00185000",  # other right
    "AAPL261016C00022000",  # other strike
    "AAPL261023C00185000",  # other expiry
])
async def test_pipe_form_refuses_a_quote_for_another_contract(quotes, answered):
    quotes.answer_symbol = answered
    with pytest.raises(daily_risk.DailyRiskError, match="did not identify"):
        await opening_price("AAPL|185|2026-10-16|C", "MKT", None)


async def test_pipe_form_unlisted_contract_is_refused(quotes):
    with pytest.raises(daily_risk.DailyRiskError, match="did not identify"):
        await opening_price("AAPL|186|2026-10-16|C", "MKT", None)
    assert quotes.asked == ["AAPL261016C00186000"]


@pytest.mark.parametrize("instrument", [
    "AAPL|22.5004|2026-10-16|C",   # would round to the 22.5 contract
    "AAPL|184.9999|2026-10-16|C",  # would round to the 185 contract
    "AAPL|185|1926-10-16|C",       # OCC drops the century
    "AAPL|185|2126-10-16|C",
    "AAPL|185|2026-13-16|C",
    "AAPL|185|2026-02-30|C",
    "AAPL|185|2026-10-16|C\n",
    "AAPL|185|2026-10-16|c",
    "AAPL|185|2026-10-16|X",
    "AAPL|185|2026-10-16",
    "AAPL|185|2026-10-16|C|C",
    "AAPL|0|2026-10-16|C",
    "AAPL|100000|2026-10-16|C",
    "AAPL|-185|2026-10-16|C",
    "AAPL|1e2|2026-10-16|C",
    "AAPL|١٨٥|2026-10-16|C",       # non-ASCII digits
    "aapl|185|2026-10-16|C",
    "|185|2026-10-16|C",
    "AAPL 185C 10/16",
    "AAPL",
    "",
])
async def test_anything_else_is_refused_without_a_quote_request(quotes, instrument):
    with pytest.raises(daily_risk.DailyRiskError, match="identifiable option"):
        await opening_price(instrument, "MKT", None)
    assert quotes.asked == []
