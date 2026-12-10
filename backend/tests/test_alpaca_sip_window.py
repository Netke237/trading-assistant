"""SIP request window, 403 handling and bad-ticker retry (#804).

Real AlpacaClient over a patched httpx; no live network. `_utcnow` is frozen.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

import httpx
import pytest

from app.data.alpaca import AlpacaClient, fetch_daily_bars_batch
from app.data.governor import Governor

# Tuesday 2026-12-08, 18:00 UTC = 13:00 New York; 20 minutes earlier is the cutoff.
NOW = datetime(2026, 12, 8, 18, 0, tzinfo=timezone.utc)
CUTOFF = "2026-12-08T17:40:00Z"
TODAY = date(2026, 12, 8)


@pytest.fixture(autouse=True)
def governor(monkeypatch):
    gov = Governor.for_testing("alpaca", rate=100000, capacity=100000)
    monkeypatch.setattr("app.data.alpaca.get_governor", lambda: gov)
    return gov


def _freeze(monkeypatch, now: datetime) -> None:
    monkeypatch.setattr("app.data.alpaca._utcnow", lambda: now, raising=False)


@pytest.fixture(autouse=True)
def frozen_now(monkeypatch):
    _freeze(monkeypatch, NOW)


def _resp(status: int, **kwargs) -> httpx.Response:
    request = httpx.Request("GET", "https://data.alpaca.markets/v2/stocks/bars")
    return httpx.Response(status, request=request, **kwargs)


def _ok(symbols: list[str]) -> httpx.Response:
    bars = {s: [{"t": "2026-12-07T05:00:00Z", "o": 10.0, "h": 11.0,
                 "l": 9.0, "c": 10.0, "v": 100}] for s in symbols}
    return _resp(200, json={"bars": bars, "next_page_token": None})


async def _run(symbols, start, end, answer=None, client=None, **kwargs):
    """Fetch through the real client; returns (result, request params in order)."""
    sent: list[dict] = []

    async def mock_get(url, headers=None, params=None):
        sent.append(dict(params))
        asked = params["symbols"].split(",")
        return answer(asked) if answer else _ok(asked)

    with patch("httpx.AsyncClient.get", side_effect=mock_get):
        result = await fetch_daily_bars_batch(
            symbols, start, end, client=client or AlpacaClient("k", "s"), **kwargs
        )
    return result, sent


# -- window -----------------------------------------------------------------

@pytest.mark.parametrize("end", [TODAY, TODAY + timedelta(days=1)], ids=["today", "tomorrow"])
@pytest.mark.asyncio
async def test_recent_end_is_sent_as_the_cutoff_timestamp(end):
    _, sent = await _run(["AAPL"], date(2026, 12, 1), end)
    assert [p["adjustment"] for p in sent] == ["raw", "all"]
    assert [p["end"] for p in sent] == [CUTOFF, CUTOFF]
    assert [p["start"] for p in sent] == ["2026-12-01", "2026-12-01"]
    assert [p["feed"] for p in sent] == ["sip", "sip"]


@pytest.mark.asyncio
async def test_start_is_clamped_to_the_alpaca_history_start():
    _, sent = await _run(["AAPL"], date(2016, 1, 4), TODAY)
    assert [p["start"] for p in sent] == ["2020-07-27", "2020-07-27"]


@pytest.mark.asyncio
async def test_window_is_computed_once_for_raw_adjusted_and_all_pages(monkeypatch):
    ticks = iter(NOW + timedelta(minutes=i) for i in range(100))
    monkeypatch.setattr("app.data.alpaca._utcnow", lambda: next(ticks), raising=False)

    def answer(asked):
        # two pages per adjustment
        token = next(pages)
        return _resp(200, json={"bars": {}, "next_page_token": token})

    pages = iter(["p2", None, "p2", None])
    _, sent = await _run(["AAPL"], date(2026, 12, 1), TODAY, answer=answer)
    assert len(sent) == 4
    assert {p["end"] for p in sent} == {CUTOFF}


@pytest.mark.asyncio
async def test_historical_end_is_sent_as_a_date():
    _, sent = await _run(["AAPL"], date(2022, 3, 7), date(2022, 3, 8))
    assert [(p["start"], p["end"]) for p in sent] == [("2022-03-07", "2022-03-08")] * 2


@pytest.mark.parametrize("end,expected", [
    (date(2026, 12, 8), "2026-12-09T04:59:00Z"),
    (date(2026, 12, 7), "2026-12-07"),
], ids=["on-ny-date", "day-before"])
@pytest.mark.asyncio
async def test_boundary_is_the_new_york_date_of_the_cutoff(monkeypatch, end, expected):
    # 00:19 New York on the 9th: the cutoff is 23:59 on the 8th.
    _freeze(monkeypatch, datetime(2026, 12, 9, 5, 19, tzinfo=timezone.utc))
    _, sent = await _run(["AAPL"], date(2026, 12, 1), end)
    assert [p["end"] for p in sent] == [expected, expected]


@pytest.mark.asyncio
async def test_start_on_the_cutoff_date_is_still_requested():
    _, sent = await _run(["AAPL"], TODAY, TODAY)
    assert [(p["start"], p["end"]) for p in sent] == [("2026-12-08", CUTOFF)] * 2


@pytest.mark.parametrize("start,end", [
    (date(2016, 1, 4), date(2020, 7, 24)),
    (TODAY + timedelta(days=1), TODAY + timedelta(days=2)),
    (date(2022, 3, 9), date(2022, 3, 8)),
], ids=["before-history-start", "after-cutoff-date", "inverted"])
@pytest.mark.asyncio
async def test_empty_window_returns_empty_without_a_request(start, end):
    result, sent = await _run(["AAPL"], start, end)
    assert result == {}
    assert sent == []


@pytest.mark.parametrize("via", ["argument", "client"])
@pytest.mark.asyncio
async def test_explicit_iex_keeps_the_requested_dates(via):
    client = AlpacaClient("k", "s", feed="iex" if via == "client" else "sip")
    kwargs = {"feed": "iex"} if via == "argument" else {}
    result, sent = await _run(["AAPL"], date(2016, 1, 4), TODAY, client=client, **kwargs)
    assert set(result) == {"AAPL"}
    assert [(p["start"], p["end"], p["feed"]) for p in sent] == [
        ("2016-01-04", "2026-12-08", "iex")] * 2


# -- 403 ---------------------------------------------------------------------

@pytest.mark.asyncio
async def test_sip_403_returns_empty_logs_an_error_and_never_asks_iex(caplog):
    client = AlpacaClient("k", "s")
    body = {"message": "subscription does not permit querying recent SIP data"}

    with caplog.at_level(logging.WARNING, logger="app.data.alpaca"):
        result, sent = await _run(["AAPL"], date(2022, 3, 7), TODAY,
                                  answer=lambda asked: _resp(403, json=body), client=client)

    assert result == {}
    assert [p["feed"] for p in sent] == ["sip"]
    assert client.feed == "sip"
    errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1 and "403" in errors[0]


# -- bad ticker --------------------------------------------------------------

def _rejecting(bad: list[str], *, plain_text: bool = False):
    def answer(asked):
        for symbol in bad:
            if symbol in asked:
                message = f"invalid symbol: {symbol}"
                if plain_text:
                    return _resp(400, text=message)
                return _resp(400, json={"message": message})
        return _ok(asked)
    return answer


@pytest.mark.parametrize("plain_text", [False, True], ids=["json", "text"])
@pytest.mark.asyncio
async def test_invalid_symbol_is_dropped_and_the_others_returned(caplog, plain_text):
    with caplog.at_level(logging.WARNING, logger="app.data.alpaca"):
        result, sent = await _run(["AAPL", "L3H", "MSFT"], date(2026, 12, 1), TODAY,
                                  answer=_rejecting(["L3H"], plain_text=plain_text))

    assert set(result) == {"AAPL", "MSFT"}
    assert [(p["adjustment"], p["symbols"]) for p in sent] == [
        ("raw", "AAPL,L3H,MSFT"), ("raw", "AAPL,MSFT"), ("all", "AAPL,MSFT")]
    assert {p["end"] for p in sent} == {CUTOFF}
    assert any("L3H" in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_four_invalid_symbols_are_dropped_without_tripping_the_breaker(governor):
    bad = ["B1", "B2", "B3", "B4"]
    result, sent = await _run([*bad, "AAPL"], date(2026, 12, 1), TODAY, answer=_rejecting(bad))
    assert set(result) == {"AAPL"}
    assert len(sent) == 6  # four refusals, then raw and adjusted
    assert governor.health("alpaca") == "connected"


@pytest.mark.asyncio
async def test_at_most_four_symbols_are_dropped_per_call():
    bad = ["B1", "B2", "B3", "B4", "B5"]
    result, sent = await _run([*bad, "AAPL"], date(2026, 12, 1), TODAY, answer=_rejecting(bad))
    assert result == {}
    assert len(sent) == 5
    assert sent[-1]["symbols"] == "B5,AAPL"


@pytest.mark.asyncio
async def test_only_symbol_invalid_returns_empty_without_an_empty_request():
    result, sent = await _run(["L3H"], date(2026, 12, 1), TODAY, answer=_rejecting(["L3H"]))
    assert result == {}
    assert len(sent) == 1


@pytest.mark.parametrize("status,message", [
    (400, "invalid symbol: ZZZ"),   # not in the request
    (400, "invalid timeframe"),
    (500, "invalid symbol: L3H"),
], ids=["symbol-not-requested", "other-400", "not-400"])
@pytest.mark.asyncio
async def test_any_other_error_is_not_retried(status, message):
    result, sent = await _run(["AAPL", "L3H"], date(2026, 12, 1), TODAY,
                              answer=lambda asked: _resp(status, json={"message": message}))
    assert result == {}
    assert len(sent) == 1
