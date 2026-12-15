"""CHART-LEVELS-ATR T0 (#828): GET /api/candles/{symbol} reports whether its
bars are dividend-adjusted via the X-Candles-Adjusted header.

Tradier bars are raw (false); the yfinance fallback uses yfinance's default
auto_adjust (true). Nothing any existing caller receives may change."""
from __future__ import annotations

import asyncio
from datetime import date, timedelta
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

import app.data.market as mkt
from app.main import app

# 260 bars: a same-day cache hit needs len >= the route's default 252 bars.
ROWS = [
    {"time": (date(2025, 1, 1) + timedelta(days=i)).isoformat(), "open": 10.0,
     "high": 11.0, "low": 9.0, "close": 10.5, "volume": 100}
    for i in range(260)
]


def _tradier_resp() -> MagicMock:
    resp = MagicMock()
    resp.status_code = 200
    resp.raise_for_status.return_value = None
    resp.json.return_value = {"history": {"day": [
        {"date": r["time"], "open": r["open"], "high": r["high"], "low": r["low"],
         "close": r["close"], "volume": r["volume"]} for r in ROWS]}}
    return resp


@pytest.fixture
def client():
    return TestClient(app)


def _tradier_serves(monkeypatch):
    monkeypatch.setattr(mkt, "_tradier_get", lambda *a, **k: _tradier_resp())
    monkeypatch.setattr(mkt, "_fetch_daily_yf",
                        lambda s: pytest.fail("yfinance must not be called"))


def _tradier_down(monkeypatch, yf_rows):
    def boom(*a, **k):
        raise RuntimeError("tradier down")
    monkeypatch.setattr(mkt, "_tradier_get", boom)
    monkeypatch.setattr(mkt, "_fetch_daily_yf", lambda s: [dict(r) for r in yf_rows])


def test_header_false_when_tradier_served(client, monkeypatch):
    _tradier_serves(monkeypatch)
    r = client.get("/api/candles/AAPL")
    assert r.status_code == 200
    assert r.headers["X-Candles-Adjusted"] == "false"
    assert isinstance(r.json(), list) and len(r.json()) == 252


def test_header_true_when_yfinance_served(client, monkeypatch):
    _tradier_down(monkeypatch, ROWS)
    r = client.get("/api/candles/AAPL")
    assert r.headers["X-Candles-Adjusted"] == "true"
    assert [c["time"] for c in r.json()] == [x["time"] for x in ROWS[-252:]]


def test_header_survives_same_day_cache_hit(client, monkeypatch):
    _tradier_down(monkeypatch, ROWS)
    client.get("/api/candles/AAPL")
    monkeypatch.setattr(mkt, "_tradier_get",
                        lambda *a, **k: pytest.fail("cache hit must not refetch"))
    r = client.get("/api/candles/AAPL")
    assert r.headers["X-Candles-Adjusted"] == "true"


def test_scanner_async_write_is_tagged_too(client, monkeypatch):
    """A cache entry written by fetch_candles_async (scanner) reports its source."""
    monkeypatch.setattr(mkt, "_fetch_daily_yf", lambda s: [dict(r) for r in ROWS])

    async def run():
        failing = MagicMock()
        async def get(*a, **k):
            raise RuntimeError("down")
        failing.get = get
        return await mkt.fetch_candles_async(failing, "MSFT")
    asyncio.run(run())
    monkeypatch.setattr(mkt, "_tradier_get",
                        lambda *a, **k: pytest.fail("cache hit must not refetch"))
    r = client.get("/api/candles/MSFT")
    assert r.headers["X-Candles-Adjusted"] == "true"


def test_callers_get_identical_rows_and_cache_shape(monkeypatch):
    """fetch_candles returns the same rows as before; the cache entry stays
    (rows, date) so every existing reader/unpacker is unaffected."""
    _tradier_serves(monkeypatch)
    out = mkt.fetch_candles("AAPL")
    assert out == ROWS[-252:]
    entry = mkt._candles_cache["AAPL"]
    assert len(entry) == 2 and entry[0] == ROWS


def test_yf_fallback_rows_unchanged(monkeypatch):
    _tradier_down(monkeypatch, ROWS)
    assert mkt.fetch_candles("AAPL") == ROWS[-252:]
    assert mkt._candles_cache["AAPL"][0] == ROWS


def test_yf_download_still_uses_default_auto_adjust(monkeypatch):
    """O4: adjustment behaviour of _fetch_daily_yf is untouched."""
    import sys, types
    seen = {}
    fake = types.SimpleNamespace(download=lambda *a, **k: seen.update(k) or None)
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    mkt._fetch_daily_yf("AAPL")
    assert "auto_adjust" not in seen


def test_header_is_exposed_to_browsers_via_cors(client, monkeypatch):
    """The frontend (another origin) can only read a custom header if CORS exposes it."""
    _tradier_serves(monkeypatch)
    r = client.get("/api/candles/AAPL", headers={"Origin": "http://localhost:3001"})
    exposed = r.headers.get("access-control-expose-headers", "")
    assert "X-Candles-Adjusted" in exposed
