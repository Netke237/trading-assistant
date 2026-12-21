"""INCOME-SCANNER-T1 (#919): the empty Income scan endpoint and its result schema."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import create_app
from app.schemas.income import DroppedStock, IncomeScanResult


@pytest.fixture()
def client():
    return TestClient(create_app())


def test_empty_scan_returns_the_full_shape(client, monkeypatch):
    from app.services import income_universe
    monkeypatch.setattr(income_universe, "qualify_universe", lambda _cfg, **_kw: ([], []))
    r = client.post("/api/income/scan", json={"mode": "monthly_churn"})
    assert r.status_code == 200
    body = r.json()
    assert body["candidates"] == []
    assert body["paused"] == []
    assert body["waiting"] == []
    assert body["dropped"] == []
    assert body["mode"] == "monthly_churn"
    assert body["beginner_only"] is False
    assert body["label"] == "Unvalidated"
    assert "nothing is sent anywhere" in body["nothing_sent_text"].lower()
    assert body["market_safety"]["verdict"] == "not_checked"


def test_scan_qualifies_universe_and_respects_beginner_only(client, monkeypatch):
    from app.services import income_universe
    caps = {"NVDA": 3_000_000_000_000, "AAPL": 190_000_000_000}
    monkeypatch.setattr(income_universe, "fetch_market_cap", lambda sym: caps.get(sym))
    r = client.post("/api/income/scan", json={"mode": "monthly_churn"})
    assert r.status_code == 200
    body = r.json()
    assert body["beginner_only"] is False
    by_sym = {c["symbol"]: c for c in body["candidates"]}
    assert by_sym["NVDA"]["qualification"] == "market_cap"
    assert by_sym["NVDA"]["market_cap_billion"] == 3000.0
    assert by_sym["NVDA"]["fundamentals_score"] is None
    assert by_sym["QQQ"]["qualification"] == "beginner_etf"
    assert by_sym["TQQQ"]["qualification"] == "leveraged_etf"
    dropped_syms = {d["symbol"]: d for d in body["dropped"]}
    assert dropped_syms["AAPL"]["gate"] == "universe"
    assert "$190.00B" in dropped_syms["AAPL"]["reason"]

    r_beg = client.post("/api/income/scan", json={"mode": "monthly_churn", "beginner_only": True})
    assert r_beg.status_code == 200
    beg = r_beg.json()
    assert beg["beginner_only"] is True
    assert beg["dropped"] == []
    assert {c["symbol"] for c in beg["candidates"]} == {"QQQ", "IWM", "SMH", "TQQQ", "TNA", "SOXL"}


def test_scan_default_mode_is_monthly_churn(client):
    assert client.post("/api/income/scan", json={}).json()["mode"] == "monthly_churn"


def test_unverified_ripster_periods_are_flagged_on_the_result(client):
    body = client.post("/api/income/scan", json={}).json()
    assert body["unverified_ripster_clouds"] == ["cloud3", "cloud4"]


def test_unknown_mode_is_refused(client):
    assert client.post("/api/income/scan", json={"mode": "yolo"}).status_code == 422


def test_config_health_endpoint(client):
    r = client.get("/api/income/config-health")
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_scan_refuses_when_the_rules_file_is_unusable(client, monkeypatch):
    from app.services import income_config
    monkeypatch.setattr(income_config, "load_income_rules",
                        lambda: (_ for _ in ()).throw(income_config.IncomeConfigError("broken")))
    r = client.post("/api/income/scan", json={})
    assert r.status_code == 503


def test_dropped_entry_carries_the_gate_that_dropped_it():
    d = DroppedStock(symbol="XYZ", gate="universe", reason="market cap under 200B")
    assert d.gate == "universe"
    with pytest.raises(ValidationError):
        DroppedStock(symbol="XYZ", gate="made_up_gate", reason="x")
    res = IncomeScanResult.model_validate({
        "mode": "monthly_churn", "label": "Unvalidated", "nothing_sent_text": "x",
        "market_safety": {"verdict": "unsafe", "reasons": ["QQQ weekly red"]},
        "candidates": [], "paused": [], "waiting": [],
        "dropped": [{"symbol": "XYZ", "gate": "trend", "reason": "weekly red"}],
        "unverified_ripster_clouds": [],
    })
    assert res.dropped[0].gate == "trend"


def test_existing_scan_routes_are_still_registered(client):
    paths = {getattr(r, "path", None) for r in _walk(client.app.routes)}
    for p in ("/api/stock-scan/scan/prebreakout",):
        assert p in paths or any(x and x.endswith("/scan/prebreakout") for x in paths)
    assert any(x == "/api/scan" or (x and x.startswith("/api/scan")) for x in paths)


def _walk(routes):
    for r in routes:
        orig = getattr(r, "original_router", None)
        if orig is not None:
            yield from _walk(orig.routes)
        else:
            yield r
