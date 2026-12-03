"""T2-C: the server-minted cell grant and the opening-order refusal (plan 2.3, 9.x).

An OPEN stock order must present an HMAC-signed grant for an ADOPTED cell. The grant is
symbol-bound, expiring and re-checked against the live verdict at send time. CLOSE orders,
TIME_STOP and options orders are untouched. Fixture-driven: no real J1 result is used.
"""
from __future__ import annotations

import base64
import json
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.data.ibkr_paper import OrderResult
from app.routers import broker
from app.services import cell_grant as cg
from app.services import horizon_verdicts as hv
from app.services.broker_router import BrokerRouter
from tests.test_horizon_verdicts import CELL, adopt, edit, template, world  # noqa: F401 (fixtures)

pytestmark = pytest.mark.real_cell_gate

SYMBOL = "AAPL"
NOW = 1_800_000_000


def adopted_verdict(sha="a" * 64, params="b" * 64):
    return hv.CellVerdict(hv.ADOPTED, None, evidence_ref={"report_path": "r", "report_sha256": "c" * 64,
                                                          "code_commit": "d" * 40, "evidence_sha256": sha,
                                                          "params_hash": params},
                          adopted_at="2026-12-01T00:00:00+00:00")


def stale_verdict():
    return hv.CellVerdict(hv.UNVALIDATED, hv.STALE_EVIDENCE)


def serve(monkeypatch, verdict):
    monkeypatch.setattr(hv, "cell_verdict", lambda *a, **k: verdict)


def decode(token):
    body, _, sig = token.partition(".")
    return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))), sig


# ── mint / verify on real fixture verdict files ──────────────────────────────

def test_only_an_adopted_cell_gets_a_grant(world):
    passes_not_adopted = hv.cell_verdict(*CELL, root=world)
    assert passes_not_adopted.reason == hv.PASSES_NOT_ADOPTED
    assert cg.mint_cell_grant(SYMBOL, *CELL, passes_not_adopted, now=NOW) is None
    adopt(world)
    adopted = hv.cell_verdict(*CELL, root=world)
    assert adopted.state == hv.ADOPTED
    token = cg.mint_cell_grant(SYMBOL, *CELL, adopted, now=NOW)
    payload, _ = decode(token)
    assert payload["symbol"] == SYMBOL
    assert (payload["strategy"], payload["direction"], payload["horizon"]) == CELL
    assert payload["evidence_sha256"] == adopted.evidence_ref["evidence_sha256"]
    assert payload["params_hash"] == adopted.evidence_ref["params_hash"]
    assert payload["issued_at"] == NOW and payload["expires_at"] == NOW + cg.GRANT_TTL_SECONDS
    assert cg.verify_cell_grant(token, SYMBOL, now=NOW + 1, root=world).ok


@pytest.mark.parametrize("state", [
    hv.CellVerdict(hv.UNVALIDATED, hv.NO_EVIDENCE), hv.CellVerdict(hv.UNVALIDATED, hv.FAILS_BAR),
    hv.CellVerdict(hv.UNVALIDATED, hv.STALE_EVIDENCE), hv.CellVerdict(hv.UNVALIDATED, hv.RESEARCH_ONLY),
    hv.CellVerdict(hv.BLOCKED_BEARISH, hv.BEARISH_BLOCKED)])
def test_no_grant_for_any_other_state(state):
    assert cg.mint_cell_grant(SYMBOL, *CELL, state, now=NOW) is None


def test_grant_for_a_cell_that_went_stale_is_refused_at_verify(world):
    adopt(world)
    token = cg.mint_cell_grant(SYMBOL, *CELL, hv.cell_verdict(*CELL, root=world), now=NOW)
    assert cg.verify_cell_grant(token, SYMBOL, now=NOW + 1, root=world).ok
    edit(world, "app/helpers/util.py", "return 1", "return 2")          # a verdict input changed
    check = cg.verify_cell_grant(token, SYMBOL, now=NOW + 1, root=world)
    assert (check.ok, check.reason) == (False, "cell_not_adopted")


def test_grant_whose_evidence_was_replaced_is_refused(world):
    adopt(world)
    token = cg.mint_cell_grant(SYMBOL, *CELL, hv.cell_verdict(*CELL, root=world), now=NOW)
    # a re-import changed the stored cell: the adopted block no longer matches it
    path = world / hv.VERDICTS_RELPATH
    path.write_bytes(path.read_bytes().replace(b"verdict_label: passes", b"verdict_label: other"))
    assert not cg.verify_cell_grant(token, SYMBOL, now=NOW + 1, root=world).ok


def test_symbol_bound_expiring_and_signed(monkeypatch):
    serve(monkeypatch, adopted_verdict())
    token = cg.mint_cell_grant(SYMBOL, *CELL, adopted_verdict(), now=NOW)
    assert cg.verify_cell_grant(token, SYMBOL, now=NOW).ok
    assert cg.verify_cell_grant(token, "aapl", now=NOW).ok                       # case-insensitive symbol
    assert cg.verify_cell_grant(token, "MSFT", now=NOW).reason == "symbol_mismatch"
    assert cg.verify_cell_grant(token, SYMBOL, now=NOW + cg.GRANT_TTL_SECONDS).reason == "expired"
    assert cg.verify_cell_grant(token, SYMBOL, now=NOW - 3600).reason == "expired"   # issued in the future
    for bad in (None, "", "garbage", "a.b", token + "x", token[:-2], token.replace(".", "..")):
        check = cg.verify_cell_grant(bad, SYMBOL, now=NOW)
        assert not check.ok and check.reason in ("missing", "malformed", "bad_signature")


def test_forged_grants_are_refused(monkeypatch):
    serve(monkeypatch, adopted_verdict())
    token = cg.mint_cell_grant(SYMBOL, *CELL, adopted_verdict(), now=NOW)
    payload, sig = decode(token)
    # 1. valid-looking payload for another symbol/cell signed with the wrong key
    for tweak in ({"symbol": "MSFT"}, {"strategy": "breakout_base"}, {"horizon": "Position"},
                  {"expires_at": NOW + 10**9}, {"evidence_sha256": "f" * 64}):
        forged = cg._encode({**payload, **tweak}, secret=b"not-the-server-secret")
        assert cg.verify_cell_grant(forged, tweak.get("symbol", SYMBOL), now=NOW).reason == "bad_signature"
    # 2. the genuine signature stapled onto an edited payload
    edited = base64.urlsafe_b64encode(json.dumps({**payload, "symbol": "MSFT"}, sort_keys=True).encode()).decode().rstrip("=")
    assert cg.verify_cell_grant(f"{edited}.{sig}", "MSFT", now=NOW).reason == "bad_signature"
    # 3. a client-supplied "bare cell" is not a grant
    assert not cg.verify_cell_grant(json.dumps({"strategy": "pullback_ema", "direction": "Bullish",
                                                "horizon": "Swing"}), SYMBOL, now=NOW).ok


def test_grant_for_another_cell_that_is_not_adopted_is_refused(monkeypatch):
    serve(monkeypatch, adopted_verdict())
    token = cg.mint_cell_grant(SYMBOL, "pullback_ema", "Bullish", "Position", adopted_verdict(), now=NOW)
    serve(monkeypatch, hv.CellVerdict(hv.UNVALIDATED, hv.FAILS_BAR))      # that cell is not adopted
    assert cg.verify_cell_grant(token, SYMBOL, now=NOW).reason == "cell_not_adopted"


def test_changed_evidence_after_mint_is_refused(monkeypatch):
    token = cg.mint_cell_grant(SYMBOL, *CELL, adopted_verdict(sha="a" * 64), now=NOW)
    serve(monkeypatch, adopted_verdict(sha="9" * 64))
    assert cg.verify_cell_grant(token, SYMBOL, now=NOW).reason == "evidence_changed"
    serve(monkeypatch, adopted_verdict(params="8" * 64))
    assert cg.verify_cell_grant(token, SYMBOL, now=NOW).reason == "evidence_changed"


def test_a_raising_verdict_loader_fails_closed(monkeypatch):
    token = cg.mint_cell_grant(SYMBOL, *CELL, adopted_verdict(), now=NOW)

    def boom(*a, **k):
        raise RuntimeError("loader down")
    monkeypatch.setattr(hv, "cell_verdict", boom)
    assert not cg.verify_cell_grant(token, SYMBOL, now=NOW).ok


# ── the send path ────────────────────────────────────────────────────────────

@pytest.fixture
def endpoint(monkeypatch):
    broker._idempotency_cache.clear()
    broker._idempotency_inflight.clear()
    adapter = MagicMock()
    adapter.place_order.return_value = OrderResult(order_id="B1", status="ok", broker="ibkr_paper")
    router = BrokerRouter(adapters={"ibkr_paper": adapter})
    hooks, audit = MagicMock(), MagicMock()
    monkeypatch.setattr(broker, "build_router_from_credentials", lambda: router)
    monkeypatch.setattr("app.services.portfolio_risk.account_value", lambda: 100_000)
    monkeypatch.setattr("app.services.daily_risk_hooks.capture_daily_risk_hooks", lambda: hooks)
    monkeypatch.setattr(broker, "log_event", audit)
    app = FastAPI()
    app.include_router(broker.router)
    with TestClient(app) as client:
        yield client, adapter, hooks, audit
    broker._idempotency_cache.clear()
    broker._idempotency_inflight.clear()


_QTY = iter(range(1, 10_000))


def order(path="stock-order", **over):
    # a fresh quantity per order keeps the durable attempt layer from replaying an earlier test's send
    body = dict(broker="ibkr_paper", symbol=SYMBOL, action="BUY", effect="OPEN", quantity=next(_QTY),
                order_type="LMT", limit_price=2.5)
    if path == "option-order":
        body["option_symbol"] = "AAPL250516C00185000"
        body["quantity"] = 1                                 # a large option quantity trips the exposure cap
        body["limit_price"] = 3.11                           # distinct fingerprint: never replays another test's send
    body.update(over)
    return body


def fresh_grant(monkeypatch, symbol=SYMBOL):
    serve(monkeypatch, adopted_verdict())
    return cg.mint_cell_grant(symbol, *CELL, adopted_verdict())


def assert_refused(client, adapter, hooks, audit, body, reason):
    for _ in range(2):                                       # the retry claim is released each time
        response = client.post("/broker/stock-order", json=body)
        assert response.status_code == 422, response.text
        assert reason in response.json()["detail"]
        assert not broker._idempotency_inflight and not broker._idempotency_cache
    adapter.place_order.assert_not_called()
    hooks.reserve.assert_not_called()
    failed = [a for a, _ in audit.call_args_list if a[0] == "broker_order_failed"]
    assert len(failed) == 2 and all(a[2]["http_status"] == 422 for a in failed)


def test_open_without_a_grant_is_refused_before_reservation_or_dispatch(endpoint, monkeypatch):
    serve(monkeypatch, adopted_verdict())
    assert_refused(*endpoint, order(), "missing")


@pytest.mark.parametrize("token", ["garbage", "a.b", ""])
def test_open_with_a_malformed_grant_is_refused(endpoint, token):
    assert_refused(*endpoint, order(cell_grant=token), "")


def test_open_with_a_forged_grant_is_refused(endpoint, monkeypatch):
    serve(monkeypatch, adopted_verdict())
    payload, _ = decode(cg.mint_cell_grant(SYMBOL, *CELL, adopted_verdict()))
    assert_refused(*endpoint, order(cell_grant=cg._encode(payload, secret=b"attacker")), "bad_signature")


def test_open_with_a_grant_for_another_symbol_is_refused(endpoint, monkeypatch):
    assert_refused(*endpoint, order(cell_grant=fresh_grant(monkeypatch, "MSFT")), "symbol_mismatch")


def test_open_with_an_expired_grant_is_refused(endpoint, monkeypatch):
    serve(monkeypatch, adopted_verdict())
    old = cg.mint_cell_grant(SYMBOL, *CELL, adopted_verdict(), now=1)
    assert_refused(*endpoint, order(cell_grant=old), "expired")


def test_open_with_a_grant_whose_cell_went_stale_is_refused_at_send(endpoint, monkeypatch):
    token = fresh_grant(monkeypatch)
    serve(monkeypatch, stale_verdict())
    assert_refused(*endpoint, order(cell_grant=token), "cell_not_adopted")


def test_open_with_a_valid_grant_dispatches_once(endpoint, monkeypatch):
    client, adapter, hooks, _ = endpoint
    response = client.post("/broker/stock-order", json=order(cell_grant=fresh_grant(monkeypatch)))
    assert response.status_code == 200, response.text
    adapter.place_order.assert_called_once()
    assert hooks.reserve.call_count == 1


def test_bearish_open_is_still_refused_with_the_bearish_message_even_with_a_grant(endpoint, monkeypatch):
    from app.services.unvalidated import BEARISH_UNVALIDATED_MESSAGE
    client, adapter, _, _ = endpoint
    response = client.post("/broker/stock-order", json=order(action="SELL", cell_grant=fresh_grant(monkeypatch)))
    assert response.status_code == 422 and response.json() == {"detail": BEARISH_UNVALIDATED_MESSAGE}
    adapter.place_order.assert_not_called()


STATES = {"adopted": adopted_verdict(), "stale": stale_verdict(),
          "no_evidence": hv.CellVerdict(hv.UNVALIDATED, hv.NO_EVIDENCE),
          "fails_bar": hv.CellVerdict(hv.UNVALIDATED, hv.FAILS_BAR),
          "passes_not_adopted": hv.CellVerdict(hv.UNVALIDATED, hv.PASSES_NOT_ADOPTED),
          "research_only": hv.CellVerdict(hv.UNVALIDATED, hv.RESEARCH_ONLY),
          "bearish": hv.CellVerdict(hv.BLOCKED_BEARISH, hv.BEARISH_BLOCKED)}


@pytest.mark.parametrize("name", sorted(STATES))
@pytest.mark.parametrize("action", ["SELL", "BUY"])
@pytest.mark.parametrize("with_grant", [False, True])
def test_closing_send_is_never_blocked_in_any_state(endpoint, monkeypatch, name, action, with_grant):
    client, adapter, hooks, _ = endpoint
    serve(monkeypatch, STATES[name])
    body = order(action=action, effect="CLOSE")
    if with_grant:
        body["cell_grant"] = "garbage"                       # even a bad grant on a close is ignored
    response = client.post("/broker/stock-order", json=body)
    assert response.status_code == 200, response.text
    adapter.place_order.assert_called_once()
    assert adapter.place_order.call_args.args[0].effect == "CLOSE"
    hooks.reserve.assert_not_called()


@pytest.mark.parametrize("name", sorted(STATES))
def test_opening_send_matrix_only_an_adopted_grant_passes(endpoint, monkeypatch, name):
    """A grant is minted only while the cell is ADOPTED; every other state has none to present,
    and a grant minted earlier does not survive the state changing."""
    client, adapter, _, _ = endpoint
    earlier = cg.mint_cell_grant(SYMBOL, *CELL, adopted_verdict())          # minted while adopted
    serve(monkeypatch, STATES[name])
    now_grant = cg.mint_cell_grant(SYMBOL, *CELL, STATES[name])
    assert (now_grant is not None) == (name == "adopted")
    for token in (None, earlier, now_grant):
        response = client.post("/broker/stock-order", json=order(**({"cell_grant": token} if token else {})))
        should_pass = name == "adopted" and token is not None
        assert response.status_code == (200 if should_pass else 422), (name, token, response.text)
        broker._idempotency_cache.clear()
    assert adapter.place_order.call_count == (2 if name == "adopted" else 0)


# ── options orders are neither newly refused nor newly exempted ──────────────

def test_option_open_neither_requires_nor_is_exempted_by_a_grant(endpoint, monkeypatch):
    client, adapter, _, _ = endpoint
    serve(monkeypatch, stale_verdict())
    ok = client.post("/broker/option-order", json=order("option-order"))
    assert ok.status_code == 200, ok.text                                      # no grant needed, as today
    adapter.place_order.assert_called_once()
    broker._idempotency_cache.clear()
    adapter.reset_mock()
    bearish = client.post("/broker/option-order", json=order("option-order", option_symbol="AAPL250516P00185000"))
    assert bearish.status_code == 422                                          # still refused as today
    from app.services.unvalidated import BEARISH_UNVALIDATED_MESSAGE
    assert bearish.json() == {"detail": BEARISH_UNVALIDATED_MESSAGE}
    broker._idempotency_cache.clear()
    serve(monkeypatch, adopted_verdict())
    still_bearish = client.post("/broker/option-order", json={
        **order("option-order", option_symbol="AAPL250516P00185000"), "cell_grant": fresh_grant(monkeypatch)})
    assert still_bearish.status_code == 422                                    # a grant exempts nothing
    adapter.place_order.assert_not_called()


def test_option_request_schema_has_no_cell_grant_field():
    assert "cell_grant" not in broker.OptionOrderRequest.model_fields
    assert "cell_grant" in broker.StockOrderRequest.model_fields
