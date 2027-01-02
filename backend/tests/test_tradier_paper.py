import pytest
import respx
import httpx
from app.data.tradier_paper import TradierPaperAdapter, BrokerOrder, OrderResult


def _adapter():
    return TradierPaperAdapter(token="sandbox_tok", account_id="VA12345678")


def test_adapter_builds_equity_params():
    adapter = _adapter()
    order = BrokerOrder(
        symbol="NVDA", action="BUY", effect="OPEN", quantity=20,
        order_type="LMT", limit_price=130.0, tif="DAY"
    )
    params = adapter._build_params(order)
    assert params["class"] == "equity"
    assert params["symbol"] == "NVDA"
    assert params["side"] == "buy"
    assert params["quantity"] == "20"
    assert params["type"] == "limit"
    assert params["price"] == "130.0"


def test_adapter_builds_option_params():
    adapter = _adapter()
    order = BrokerOrder(
        symbol="NVDA", action="BUY", effect="OPEN", quantity=1,
        order_type="LMT", limit_price=3.50, tif="DAY",
        option_symbol="NVDA260620C00130000",
    )
    params = adapter._build_params(order)
    assert params["class"] == "option"
    assert params["option_symbol"] == "NVDA260620C00130000"
    # Tradier rejects plain "buy"/"sell" on option-class orders — entries open a position.
    assert params["side"] == "buy_to_open"


# ── (action, effect) side mapping — options ──────────────────────────────────

def test_option_sell_open_uses_sell_to_open():
    adapter = _adapter()
    order = BrokerOrder(
        symbol="NVDA", action="SELL", effect="OPEN", quantity=1,
        order_type="LMT", limit_price=3.50, tif="DAY",
        option_symbol="NVDA260620C00130000",
    )
    params = adapter._build_params(order)
    assert params["side"] == "sell_to_open"


def test_option_sell_close_uses_sell_to_close():
    adapter = _adapter()
    order = BrokerOrder(
        symbol="NVDA", action="SELL", effect="CLOSE", quantity=1,
        order_type="LMT", limit_price=3.50, tif="DAY",
        option_symbol="NVDA260620C00130000",
    )
    params = adapter._build_params(order)
    assert params["side"] == "sell_to_close"


def test_option_buy_close_uses_buy_to_close():
    adapter = _adapter()
    order = BrokerOrder(
        symbol="NVDA", action="BUY", effect="CLOSE", quantity=1,
        order_type="LMT", limit_price=3.50, tif="DAY",
        option_symbol="NVDA260620C00130000",
    )
    params = adapter._build_params(order)
    assert params["side"] == "buy_to_close"


# ── (action, effect) side mapping — equities ─────────────────────────────────
# Bearish stock entries route through here (SELL+OPEN) — this is the live bug this
# adapter previously had (sent plain "sell", which Tradier treats as closing a long,
# not opening a short).

def test_equity_sell_open_uses_sell_short():
    adapter = _adapter()
    order = BrokerOrder(
        symbol="NVDA", action="SELL", effect="OPEN", quantity=20,
        order_type="LMT", limit_price=130.0, tif="DAY",
    )
    params = adapter._build_params(order)
    assert params["side"] == "sell_short"


def test_equity_sell_close_uses_sell():
    adapter = _adapter()
    order = BrokerOrder(
        symbol="NVDA", action="SELL", effect="CLOSE", quantity=20,
        order_type="LMT", limit_price=130.0, tif="DAY",
    )
    params = adapter._build_params(order)
    assert params["side"] == "sell"


def test_equity_buy_close_uses_buy_to_cover():
    adapter = _adapter()
    order = BrokerOrder(
        symbol="NVDA", action="BUY", effect="CLOSE", quantity=20,
        order_type="LMT", limit_price=130.0, tif="DAY",
    )
    params = adapter._build_params(order)
    assert params["side"] == "buy_to_cover"


@respx.mock
def test_place_order_success():
    respx.post("https://sandbox.tradier.com/v1/accounts/VA12345678/orders").mock(
        return_value=httpx.Response(200, json={"order": {"id": 111222, "status": "ok", "partner_id": "0"}})
    )
    adapter = _adapter()
    order = BrokerOrder(symbol="NVDA", action="BUY", effect="OPEN", quantity=5,
                        order_type="MKT", limit_price=None, tif="DAY")
    result = adapter.place_order(order)
    assert result.order_id == "111222"
    assert result.broker == "tradier_paper"


@respx.mock
def test_place_order_failure():
    respx.post("https://sandbox.tradier.com/v1/accounts/VA12345678/orders").mock(
        return_value=httpx.Response(400, json={"fault": {"faultstring": "Invalid token"}})
    )
    adapter = _adapter()
    order = BrokerOrder(symbol="NVDA", action="BUY", effect="OPEN", quantity=1,
                        order_type="MKT", limit_price=None, tif="DAY")
    with pytest.raises(RuntimeError, match="Tradier paper order failed"):
        adapter.place_order(order)


# ── OCC conversion in _build_params ──────────────────────────────────────────

def test_build_params_converts_pipe_to_occ():
    """Adapter converts Bamendjou pipe id to OCC when building option params."""
    adapter = _adapter()
    order = BrokerOrder(
        symbol="AAPL", action="BUY", effect="OPEN", quantity=1,
        order_type="LMT", limit_price=2.50, tif="DAY",
        option_symbol="AAPL|185|2025-05-16|C",   # pipe format in
    )
    params = adapter._build_params(order)
    assert params["option_symbol"] == "AAPL250516C00185000"  # OCC out
    assert params["class"] == "option"


def test_build_params_passthrough_occ():
    """Adapter passes already-OCC symbols through unchanged."""
    adapter = _adapter()
    order = BrokerOrder(
        symbol="AAPL", action="BUY", effect="OPEN", quantity=1,
        order_type="LMT", limit_price=2.50, tif="DAY",
        option_symbol="AAPL250516C00185000",   # already OCC
    )
    params = adapter._build_params(order)
    assert params["option_symbol"] == "AAPL250516C00185000"


# ── get_order / cancel_order (MOBILE-P3-PAPER-TRADE plan 3.7) ────────────────

ORDER_URL = "https://sandbox.tradier.com/v1/accounts/VA12345678/orders/111222"


class _Governor:
    def __init__(self, admit=True):
        self.admit = admit
        self.calls = []

    def admit_sync(self, provider, *, admit_timeout, overdraft=False):
        self.calls.append((provider, admit_timeout, overdraft))
        return self.admit


@pytest.fixture
def governor(monkeypatch):
    fake = _Governor()
    monkeypatch.setattr("app.data.governor.get_governor", lambda: fake)
    return fake


def _order_body(**changes):
    order = {
        "id": 111222, "type": "limit", "symbol": "AAPL", "side": "buy_to_open",
        "quantity": 3.00000000, "status": "partially_filled", "duration": "day",
        "price": 2.5, "avg_fill_price": 2.45000000, "exec_quantity": 2.00000000,
        "remaining_quantity": 1.00000000, "class": "option",
    }
    order.update(changes)
    return {"order": order}


@respx.mock
def test_get_order_returns_the_four_fields_as_parsed_numbers(governor):
    route = respx.get(ORDER_URL).mock(return_value=httpx.Response(200, json=_order_body()))
    result = _adapter().get_order("111222")
    assert result == {
        "status": "partially_filled", "quantity": 3.0,
        "exec_quantity": 2.0, "avg_fill_price": 2.45,
    }
    assert isinstance(result["quantity"], float) and isinstance(result["exec_quantity"], float)
    assert route.calls.last.request.headers["Authorization"] == "Bearer sandbox_tok"
    assert route.calls.last.request.headers["Accept"] == "application/json"
    assert governor.calls == [("tradier_paper", 10.0, False)]


@respx.mock
def test_get_order_keeps_a_fractional_quantity_unrounded(governor):
    respx.get(ORDER_URL).mock(return_value=httpx.Response(200, json=_order_body(exec_quantity=1.5)))
    assert _adapter().get_order("111222")["exec_quantity"] == 1.5


@respx.mock
def test_cancel_order_sends_delete_to_the_order_url(governor):
    route = respx.delete(ORDER_URL).mock(
        return_value=httpx.Response(200, json={"order": {"id": 111222, "status": "ok"}})
    )
    assert _adapter().cancel_order("111222") is None
    assert route.call_count == 1
    assert route.calls.last.request.headers["Authorization"] == "Bearer sandbox_tok"
    assert governor.calls == [("tradier_paper", 10.0, False)]


@pytest.mark.parametrize("method", ["get_order", "cancel_order"])
@respx.mock
def test_order_call_refused_by_the_governor_sends_nothing(governor, method):
    from app.data.tradier_paper import OrderQueryError
    governor.admit = False
    with pytest.raises(OrderQueryError, match="rate-limit"):
        getattr(_adapter(), method)("111222")
    assert len(respx.calls) == 0


@pytest.mark.parametrize("method", ["get_order", "cancel_order"])
@pytest.mark.parametrize("order_id", ["", "unknown", "111222/../333", "111222?x=1", "111222\n", None])
@respx.mock
def test_order_call_with_an_unusable_id_sends_nothing(governor, method, order_id):
    from app.data.tradier_paper import OrderQueryError
    with pytest.raises(OrderQueryError, match="order id"):
        getattr(_adapter(), method)(order_id)
    assert len(respx.calls) == 0


_BAD_RESPONSES = {
    "http_401": httpx.Response(401, text="Invalid Access Token"),
    "http_404": httpx.Response(404, json=_order_body()),
    "http_500": httpx.Response(500, text="oops"),
    "http_302": httpx.Response(302, json=_order_body()),
    "not_json": httpx.Response(200, text="<html></html>"),
    "list": httpx.Response(200, json=[]),
    "no_order": httpx.Response(200, json={"orders": "null"}),
    "order_not_object": httpx.Response(200, json={"order": "null"}),
}


def _assert_query_error(method):
    from app.data.tradier_paper import OrderQueryError
    with pytest.raises(OrderQueryError):
        getattr(_adapter(), method)("111222")


@pytest.mark.parametrize("method", ["get_order", "cancel_order"])
@pytest.mark.parametrize("case", sorted(_BAD_RESPONSES))
@respx.mock
def test_order_call_bad_response_raises(governor, method, case):
    respx.route(url=ORDER_URL).mock(return_value=_BAD_RESPONSES[case])
    _assert_query_error(method)


@pytest.mark.parametrize("method", ["get_order", "cancel_order"])
@pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ReadTimeout])
@respx.mock
def test_order_call_transport_error_raises(governor, method, error):
    respx.route(url=ORDER_URL).mock(side_effect=error("down"))
    _assert_query_error(method)


@pytest.mark.parametrize("field", ["id", "status", "quantity", "exec_quantity", "avg_fill_price"])
@respx.mock
def test_get_order_missing_field_raises(governor, field):
    body = _order_body()
    del body["order"][field]
    respx.get(ORDER_URL).mock(return_value=httpx.Response(200, json=body))
    _assert_query_error("get_order")


@pytest.mark.parametrize("changes", [
    {"id": 999}, {"status": ""}, {"status": None}, {"status": 1},
    {"quantity": "3"}, {"quantity": None}, {"quantity": True},
    {"exec_quantity": "0"}, {"exec_quantity": None}, {"exec_quantity": False},
    {"avg_fill_price": "2.45"}, {"avg_fill_price": None},
])
@respx.mock
def test_get_order_wrong_field_type_or_other_order_raises(governor, changes):
    respx.get(ORDER_URL).mock(return_value=httpx.Response(200, json=_order_body(**changes)))
    _assert_query_error("get_order")


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
@respx.mock
def test_get_order_non_finite_number_raises(governor, literal):
    body = (
        '{"order": {"id": 111222, "status": "canceled", "quantity": 3, '
        f'"exec_quantity": {literal}, "avg_fill_price": 0}}}}'
    )
    respx.get(ORDER_URL).mock(return_value=httpx.Response(200, text=body))
    _assert_query_error("get_order")


@pytest.mark.parametrize("order", [
    {"id": 111222, "status": "error"}, {"id": 111222}, {"status": "ok"}, {"id": 999, "status": "ok"},
])
@respx.mock
def test_cancel_order_not_acknowledged_raises(governor, order):
    respx.delete(ORDER_URL).mock(return_value=httpx.Response(200, json={"order": order}))
    _assert_query_error("cancel_order")


@pytest.mark.parametrize("method", ["get_order", "cancel_order"])
@pytest.mark.parametrize("failure", ["transport", "http", "body"])
@respx.mock
def test_order_call_never_exposes_the_token(governor, caplog, method, failure):
    """Neither the log nor the raised error (with its cause) may carry the token,
    even when the transport error text or the response body echoes it."""
    import traceback
    from app.data.tradier_paper import OrderQueryError
    if failure == "transport":
        respx.route(url=ORDER_URL).mock(
            side_effect=httpx.LocalProtocolError("Illegal header value b'Bearer sandbox_tok'"))
    elif failure == "http":
        respx.route(url=ORDER_URL).mock(return_value=httpx.Response(401, text="bad token sandbox_tok"))
    else:
        respx.route(url=ORDER_URL).mock(return_value=httpx.Response(200, text="sandbox_tok"))
    with caplog.at_level("DEBUG"), pytest.raises(OrderQueryError) as info:
        getattr(_adapter(), method)("111222")
    assert "sandbox_tok" not in "".join(traceback.format_exception(info.value))
    assert "sandbox_tok" not in caplog.text


# ── MOBILE-P4 T1: the live adapter ───────────────────────────────────────────

_LIVE_ORDERS = "https://api.tradier.com/v1/accounts/LIVE1/orders"


def _live_rig(monkeypatch):
    from app.data import governor
    from app.data.tradier_paper import TradierLiveAdapter
    keys = []

    class _Gov:
        def admit_sync(self, key, admit_timeout=None):
            keys.append(key)
            return True

    monkeypatch.setattr(governor, "get_governor", lambda: _Gov())
    return TradierLiveAdapter("live-token", "LIVE1"), keys


def _live_option():
    return BrokerOrder(
        symbol="NVDA", action="BUY", effect="OPEN", quantity=1, order_type="LMT",
        limit_price=3.5, tif="DAY", option_symbol="NVDA260620C00130000",
    )


@respx.mock
def test_live_adapter_uses_the_live_endpoint_budget_and_broker_key(monkeypatch):
    adapter, keys = _live_rig(monkeypatch)
    route = respx.post(_LIVE_ORDERS).mock(
        return_value=httpx.Response(200, json={"order": {"id": 5, "status": "ok"}}),
    )
    result = adapter.place_order(_live_option())
    assert route.calls.last.request.headers["authorization"] == "Bearer live-token"
    assert (result.order_id, result.broker) == ("5", "tradier_live")
    assert keys == ["tradier_live"]


@respx.mock
def test_live_adapter_reads_and_cancels_on_the_live_endpoint(monkeypatch):
    adapter, keys = _live_rig(monkeypatch)
    respx.get(f"{_LIVE_ORDERS}/5").mock(return_value=httpx.Response(200, json={"order": {
        "id": 5, "status": "open", "quantity": 1.0, "exec_quantity": 0.0, "avg_fill_price": 0.0,
    }}))
    cancel = respx.delete(f"{_LIVE_ORDERS}/5").mock(
        return_value=httpx.Response(200, json={"order": {"id": 5, "status": "ok"}}),
    )
    assert adapter.get_order("5")["status"] == "open"
    adapter.cancel_order("5")
    assert cancel.called
    assert keys == ["tradier_live", "tradier_live"]


@respx.mock
def test_live_adapter_errors_never_mention_the_sandbox(monkeypatch):
    from app.data.order_errors import OrderSubmissionUnknownError
    from app.data.tradier_paper import OrderQueryError
    adapter, _ = _live_rig(monkeypatch)
    for status in (401, 500):
        respx.post(_LIVE_ORDERS).mock(return_value=httpx.Response(status, text="no"))
        with pytest.raises(OrderSubmissionUnknownError) as failed:
            adapter.place_order(_live_option())
        message = str(failed.value)
        assert message.startswith("Tradier LIVE order")
        assert "sandbox" not in message.lower() and "paper" not in message.lower()
    respx.get(f"{_LIVE_ORDERS}/5").mock(return_value=httpx.Response(500))
    with pytest.raises(OrderQueryError, match="^Tradier LIVE order query failed: HTTP 500$"):
        adapter.get_order("5")
