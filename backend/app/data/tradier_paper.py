from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass
from typing import Literal, Optional

import httpx

from app.data.option_symbol import to_occ
from app.data.order_errors import OrderAdmissionRefusedError, OrderSubmissionUnknownError

logger = logging.getLogger(__name__)

_SANDBOX_BASE = "https://sandbox.tradier.com/v1"
_LIVE_BASE = "https://api.tradier.com/v1"

OrderType = Literal["MKT", "LMT"]
ActionType = Literal["BUY", "SELL"]
Effect = Literal["OPEN", "CLOSE"]
TIF = Literal["DAY", "GTC"]

# Tradier option orders require explicit open/close side semantics — plain "buy"/"sell"
# is only valid for equity orders. Keyed on (action, effect).
_OPTION_SIDE = {
    ("BUY",  "OPEN"):  "buy_to_open",
    ("SELL", "OPEN"):  "sell_to_open",
    ("SELL", "CLOSE"): "sell_to_close",
    ("BUY",  "CLOSE"): "buy_to_close",
}

# Tradier equity orders also distinguish open vs. close explicitly — sell_short opens
# a new short, buy_to_cover closes one. Plain buy/sell close-a-long/open-a-long only.
_EQUITY_SIDE = {
    ("BUY",  "OPEN"):  "buy",
    ("SELL", "OPEN"):  "sell_short",
    ("SELL", "CLOSE"): "sell",
    ("BUY",  "CLOSE"): "buy_to_cover",
}


class OrderQueryError(RuntimeError):
    """An order status or cancel call gave no usable answer.

    Nothing about the order may be inferred from it: it may be working, filled
    or canceled.
    """


@dataclass
class BrokerOrder:
    symbol: str
    action: ActionType
    effect: Effect  # see ibkr_paper.BrokerOrder.effect — same shape, separate dataclass
    quantity: int
    order_type: OrderType
    limit_price: Optional[float]
    tif: TIF = "DAY"
    option_symbol: Optional[str] = None   # OCC symbol e.g. "AAPL260620C00185000"
    conid: Optional[int] = None           # unused by Tradier, kept for interface compat
    sec_type: str = "STK"                 # unused by Tradier, kept for interface compat


@dataclass
class OrderResult:
    order_id: str
    status: str
    broker: str
    message: str = ""


class TradierPaperAdapter:
    """Places, reads and cancels orders on Tradier sandbox (paper) account.

    `TradierLiveAdapter` is the same client pointed at the live account.

    Sandbox endpoint: https://sandbox.tradier.com/v1/
    Get a sandbox token at: https://developer.tradier.com/
    """

    _label = "Tradier paper"
    # A live (api.tradier.com) token does NOT work against the sandbox
    # endpoint, and sandbox tokens are rotated/expire — the most common
    # cause of this once-working path breaking. Make the fix actionable
    # instead of surfacing a raw "Invalid Access Token".
    _unauthorized_message = (
        "Tradier paper order rejected: 401 Invalid Access Token. The "
        "sandbox (paper) token is missing or expired. Re-generate it at "
        "developer.tradier.com and paste it under Settings → Brokers → "
        "Tradier Paper. Note: a live api.tradier.com token cannot place "
        "sandbox/paper orders."
    )

    def __init__(
        self, token: str, account_id: str, timeout: float = 10.0, *,
        base_url: str = _SANDBOX_BASE, governor_key: str = "tradier_paper",
        broker_key: str = "tradier_paper",
    ) -> None:
        self._token = token
        self._account = account_id
        self._timeout = timeout
        self._tradier_base = base_url
        self._governor_key = governor_key
        self._broker_key = broker_key

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/json",
        }

    def _build_params(self, order: BrokerOrder) -> dict:
        is_option = bool(order.option_symbol)
        params: dict = {
            "class":    "option" if is_option else "equity",
            "symbol":   order.symbol,
            "side":     (_OPTION_SIDE if is_option else _EQUITY_SIDE)[(order.action, order.effect)],
            "quantity": str(order.quantity),
            "type":     "market" if order.order_type == "MKT" else "limit",
            "duration": order.tif.lower(),
        }
        if order.order_type == "LMT" and order.limit_price is not None:
            params["price"] = str(order.limit_price)
        if is_option:
            params["option_symbol"] = to_occ(order.option_symbol)
        return params

    def place_order(self, order: BrokerOrder) -> OrderResult:
        from app.data.governor import get_governor
        url = f"{self._tradier_base}/accounts/{self._account}/orders"
        # Admitted on this account's own budget before anything is sent
        # (TRADIER-GOVERNOR D4). A typed refusal proves no POST was attempted,
        # allowing dispatch callers to release their durable risk reservation.
        if not get_governor().admit_sync(self._governor_key, admit_timeout=float(self._timeout)):
            msg = f"{self._label} order failed: rate-limit budget busy — order not sent"
            logger.error(msg)
            raise OrderAdmissionRefusedError(msg)
        try:
            resp = httpx.post(
                url, data=self._build_params(order),
                headers=self._headers(), timeout=self._timeout,
            )
        except Exception as exc:
            msg = f"{self._label} order failed: connection error — {exc}"
            logger.error(msg)
            raise OrderSubmissionUnknownError(msg) from exc
        if resp.status_code == 401:
            msg = self._unauthorized_message
            logger.error("%s (raw: %s)", msg, resp.text[:300])
            raise OrderSubmissionUnknownError(msg)
        if resp.status_code >= 400:
            msg = f"{self._label} order failed: HTTP {resp.status_code} — {resp.text[:500]}"
            logger.error(msg)
            raise OrderSubmissionUnknownError(msg)
        try:
            data = resp.json()
        except ValueError as exc:
            msg = f"{self._label} order failed: response was not JSON — {exc}"
            logger.error(msg)
            raise OrderSubmissionUnknownError(msg) from exc
        if not isinstance(data, dict):
            msg = f"{self._label} order failed: response was not an order object"
            logger.error(msg)
            raise OrderSubmissionUnknownError(msg)
        data = data.get("order", {})
        if not isinstance(data, dict):
            msg = f"{self._label} order failed: response was not an order object"
            logger.error(msg)
            raise OrderSubmissionUnknownError(msg)
        return OrderResult(
            order_id=str(data.get("id", "")),
            status=str(data.get("status", "unknown")),
            broker=self._broker_key,
            message=str(data.get("partner_id", "")),
        )

    def get_order(self, order_id: str) -> dict:
        """Return {status, quantity, exec_quantity, avg_fill_price} of one order.

        Numbers are returned as parsed from the broker's JSON (quantities are
        decimals); the caller decides whether they are whole.
        """
        order = self._order_call("GET", order_id)
        status = order.get("status")
        if not isinstance(status, str) or not status:
            raise self._query_error("response had no order status")
        result: dict = {"status": status}
        for key in ("quantity", "exec_quantity", "avg_fill_price"):
            value = order.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise self._query_error(f"response had no usable {key}")
            result[key] = value
        return result

    def cancel_order(self, order_id: str) -> None:
        """Ask Tradier to cancel one order.

        Returning means the request was accepted, not that the order is
        canceled: read it back with get_order.
        """
        if self._order_call("DELETE", order_id).get("status") != "ok":
            raise self._query_error("cancel was not acknowledged")

    def _query_error(self, reason: str) -> OrderQueryError:
        msg = f"{self._label} order query failed: {reason}"
        logger.error(msg)
        return OrderQueryError(msg)

    def _order_call(self, method: Literal["GET", "DELETE"], order_id: str) -> dict:
        """One request on /orders/{id}; returns the response's "order" object.

        Error text never includes the response body or the transport error's
        message: either can echo the Authorization header.
        """
        from app.data.governor import get_governor
        # The id goes into the URL path, so only Tradier's numeric form is sent.
        if not isinstance(order_id, str) or not re.fullmatch(r"[0-9]+", order_id):
            raise self._query_error("not a usable order id")
        if not get_governor().admit_sync(self._governor_key, admit_timeout=float(self._timeout)):
            raise self._query_error("rate-limit budget busy, request not sent")
        url = f"{self._tradier_base}/accounts/{self._account}/orders/{order_id}"
        try:
            if method == "GET":
                resp = httpx.get(url, headers=self._headers(), timeout=self._timeout)
            else:
                resp = httpx.delete(url, headers=self._headers(), timeout=self._timeout)
        except Exception as exc:
            raise self._query_error(f"connection error ({type(exc).__name__})") from None
        if not 200 <= resp.status_code < 300:
            raise self._query_error(f"HTTP {resp.status_code}")
        try:
            data = resp.json()
        except ValueError:
            raise self._query_error("response was not JSON") from None
        order = data.get("order") if isinstance(data, dict) else None
        if not isinstance(order, dict) or str(order.get("id")) != order_id:
            raise self._query_error("response did not describe the requested order")
        return order


class TradierLiveAdapter(TradierPaperAdapter):
    """The live account. Only `broker_router.build_live_tradier_adapter` builds it."""

    _label = "Tradier LIVE"
    _unauthorized_message = (
        "Tradier LIVE order rejected: 401 Invalid Access Token. The live token "
        "is missing or expired. Check it under Settings → Brokers → Tradier Live."
    )

    def __init__(self, token: str, account_id: str, timeout: float = 10.0) -> None:
        super().__init__(
            token, account_id, timeout, base_url=_LIVE_BASE,
            governor_key="tradier_live", broker_key="tradier_live",
        )
