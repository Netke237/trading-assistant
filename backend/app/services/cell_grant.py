"""Server-minted cell grant for OPEN stock orders (STOCKS-HORIZON-T2, ticket T2-C; plan 2.3).

Order schemas carry no strategy or horizon, so the cell an order belongs to cannot be taken from the
client. Instead the stock scan / Analysis response carries, for ``ADOPTED`` cells only, an HMAC-signed
grant ``{symbol, strategy, direction, horizon, evidence_sha256, params_hash, issued_at, expires_at}``.
``POST /broker/stock-order`` requires it for an OPEN order and verifies, in this order: signature,
expiry, symbol == the order's symbol, then re-runs the verdict (staleness included) and compares the
evidence and params hashes. Anything else fails closed: the order is refused with 422 before any
reservation or broker call. There is no client-supplied "bare cell" alternative.

CLOSE orders are never checked (a position must always be closable); options orders are not stock
cells and keep today's behaviour. TIME_STOP alerts never reach this module.

The secret is per process unless ``BAMENDJOU_CELL_GRANT_SECRET`` is set, so a restart invalidates
every outstanding grant (the user rescans) rather than letting an old one open a position.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from app.services import horizon_verdicts as hv

log = logging.getLogger(__name__)

GRANT_TTL_SECONDS = 3600
SECRET_ENV = "BAMENDJOU_CELL_GRANT_SECRET"
_PROCESS_SECRET = secrets.token_bytes(32)

_FIELDS = {"symbol": str, "strategy": str, "direction": str, "horizon": str, "evidence_sha256": str,
           "params_hash": str, "issued_at": (int, float), "expires_at": (int, float)}

REASON_TEXT = {
    "missing": "no cell grant was presented (scan again and send from the card)",
    "malformed": "the cell grant is malformed",
    "bad_signature": "the cell grant is not signed by this server",
    "expired": "the cell grant has expired (scan again)",
    "symbol_mismatch": "the cell grant was issued for a different symbol",
    "cell_not_adopted": "the strategy x direction x horizon cell is no longer Adopted",
    "evidence_changed": "the cell's evidence changed since the grant was issued (scan again)",
}


@dataclass(frozen=True)
class GrantCheck:
    ok: bool
    reason: str = "ok"
    payload: dict | None = None


def _secret() -> bytes:
    configured = os.environ.get(SECRET_ENV)
    return configured.encode("utf-8") if configured else _PROCESS_SECRET


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(body: str, secret: bytes) -> str:
    return hmac.new(secret, body.encode("ascii"), hashlib.sha256).hexdigest()


def _encode(payload: dict, secret: bytes | None = None) -> str:
    body = _b64(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    return f"{body}.{_sign(body, secret if secret is not None else _secret())}"


def mint_cell_grant(symbol: str, strategy: str, direction: str, horizon: str, verdict: Any,
                    *, now: float | None = None) -> str | None:
    """A signed grant for ``symbol`` in this cell, or ``None`` unless the cell is ADOPTED (and so
    Bullish and not research-only: ``hv.cell_verdict`` never adopts anything else)."""
    if getattr(verdict, "state", None) != hv.ADOPTED or direction != "Bullish":
        return None
    ref = getattr(verdict, "evidence_ref", None) or {}
    sha, params = ref.get("evidence_sha256"), ref.get("params_hash")
    if not sha or not params or strategy in hv.RESEARCH_ONLY_STRATEGIES:
        return None
    issued = int(time.time() if now is None else now)
    return _encode({"symbol": str(symbol).upper(), "strategy": strategy, "direction": direction,
                    "horizon": horizon, "evidence_sha256": sha, "params_hash": params,
                    "issued_at": issued, "expires_at": issued + GRANT_TTL_SECONDS})


def verify_cell_grant(token: Any, symbol: str, *, now: float | None = None, root: Path | str | None = None,
                      verdicts_path: Path | str | None = None) -> GrantCheck:
    """Never raises; ``GrantCheck.ok`` only when every check passes."""
    try:
        return _verify(token, symbol, time.time() if now is None else now, root, verdicts_path)
    except Exception:  # noqa: BLE001 - fail closed
        log.exception("cell_grant: verification failed; refusing")
        return GrantCheck(False, "malformed")


def _verify(token: Any, symbol: str, now: float, root, verdicts_path) -> GrantCheck:
    if not isinstance(token, str) or not token:
        return GrantCheck(False, "missing")
    parts = token.split(".")
    if len(parts) != 2 or not all(parts):
        return GrantCheck(False, "malformed")
    body, sig = parts
    try:
        expected = _sign(body, _secret()).encode("ascii")
        genuine = hmac.compare_digest(expected, sig.encode("ascii"))
    except (UnicodeEncodeError, ValueError):
        return GrantCheck(False, "malformed")
    if not genuine:
        return GrantCheck(False, "bad_signature")
    try:
        payload = json.loads(_unb64(body).decode("utf-8"))
    except Exception:  # noqa: BLE001
        return GrantCheck(False, "malformed")
    if not isinstance(payload, dict) or not all(
            isinstance(payload.get(k), t) and not isinstance(payload.get(k), bool) for k, t in _FIELDS.items()):
        return GrantCheck(False, "malformed")
    if not (payload["issued_at"] <= now < payload["expires_at"]):
        return GrantCheck(False, "expired", payload)
    if str(symbol).strip().upper() != payload["symbol"]:
        return GrantCheck(False, "symbol_mismatch", payload)
    try:
        current = hv.cell_verdict(payload["strategy"], payload["direction"], payload["horizon"],
                                  root=root, verdicts_path=verdicts_path)
    except Exception:  # noqa: BLE001
        return GrantCheck(False, "cell_not_adopted", payload)
    if current.state != hv.ADOPTED or payload["direction"] != "Bullish":
        return GrantCheck(False, "cell_not_adopted", payload)
    ref = current.evidence_ref or {}
    if ref.get("evidence_sha256") != payload["evidence_sha256"] or ref.get("params_hash") != payload["params_hash"]:
        return GrantCheck(False, "evidence_changed", payload)
    return GrantCheck(True, "ok", payload)


def require_stock_open_grant(order: Any, token: Any) -> None:
    """Refuse an OPEN stock order (422) unless ``token`` is a valid grant for its symbol. CLOSE orders
    and non-stock orders are returned untouched."""
    if getattr(order, "effect", None) != "OPEN" or getattr(order, "sec_type", None) != "STK":
        return
    check = verify_cell_grant(token, order.symbol)
    if not check.ok:
        raise HTTPException(status_code=422, detail=(
            f"Opening stock order refused: {REASON_TEXT.get(check.reason, check.reason)} [{check.reason}]. "
            "Only an Adopted strategy x direction x horizon cell can open a stock position."))
