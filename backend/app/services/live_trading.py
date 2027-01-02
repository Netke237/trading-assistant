"""The live switch and the single-use live grant (MOBILE-P4, #722).

A live order passes `routers.broker._dispatch_order` only with a grant minted
here, and the switch file is read again at the moment the grant is consumed.
Anything that cannot be read or matched means off / refused.
"""
from __future__ import annotations

import secrets
import time
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import yaml

SWITCH_PATH = Path(__file__).parent.parent.parent / "config" / "local_live_trading.yaml"
_LIVE_KEY = "tradier_live"  # the only broker that can ever be switched on
GRANT_TTL_SECONDS = 60


class LiveGrantRefused(Exception):
    pass


@dataclass(frozen=True)
class _Grant:
    attempt_id: str
    instrument: str
    quantity: int
    limit: Decimal
    expires_at: float


_grants: dict[str, _Grant] = {}  # in memory: one backend process


def is_enabled(broker_key: str) -> bool:
    """True only when the switch file, read now, says `enabled: true` for tradier_live."""
    if broker_key != _LIVE_KEY:
        return False
    try:
        data = yaml.safe_load(SWITCH_PATH.read_text(encoding="utf-8"))
        return data[_LIVE_KEY]["enabled"] is True
    except Exception:
        return False


def _decimal(limit) -> Decimal:
    return Decimal(str(limit)).normalize()


def mint_grant(attempt_id: str, instrument: str, quantity: int, limit) -> str:
    token = secrets.token_urlsafe(32)
    _grants[token] = _Grant(
        attempt_id, instrument, quantity, _decimal(limit),
        time.monotonic() + GRANT_TTL_SECONDS,
    )
    return token


def consume_grant(token: str, order, attempt_id: str) -> None:
    """Use the grant up, then raise LiveGrantRefused unless it covers exactly this order."""
    grant = _grants.pop(token, None)
    if grant is None:
        raise LiveGrantRefused("unknown or already used live grant")
    if time.monotonic() >= grant.expires_at:
        raise LiveGrantRefused("the live grant has expired")
    if (order.sec_type, order.action, order.effect, order.order_type, order.tif) != (
        "OPT", "BUY", "OPEN", "LMT", "DAY",
    ):
        raise LiveGrantRefused("only a day limit order buying an option to open can be live")
    if (
        order.limit_price is None
        or attempt_id != grant.attempt_id
        or order.option_symbol != grant.instrument
        or order.quantity != grant.quantity
        or _decimal(order.limit_price) != grant.limit
    ):
        raise LiveGrantRefused("the order is not the one that was confirmed")
    if not is_enabled(_LIVE_KEY):
        raise LiveGrantRefused("live trading is switched off")
