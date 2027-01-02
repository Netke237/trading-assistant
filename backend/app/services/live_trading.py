"""The live switch, the proof it requires, the live caps and the single-use
live grant (MOBILE-P4, #722).

A live order passes `routers.broker._dispatch_order` only with a grant minted
here, and the switch file is read again at the moment the grant is consumed.
The switch is turned on from the PC, only after phone paper orders have proved
that the broker and the books agree. Anything that cannot be read or matched
means off / refused.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import yaml
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_event import AuditEventModel
from app.models.broker_attempt import BrokerAttempt
from app.models.closed_position import ClosedPositionModel
from app.models.portfolio import PortfolioPositionModel
from app.services import broker_router, portfolio_risk
from app.services.credential_store import _restrict_permissions

SWITCH_PATH = Path(__file__).parent.parent.parent / "config" / "local_live_trading.yaml"
# Not in risk_rules.yaml: that file is hashed into the horizon evidence.
CAPS_PATH = SWITCH_PATH.with_name("phone_live.yaml")
_LIVE_KEY = "tradier_live"  # the only broker that can ever be switched on
GRANT_TTL_SECONDS = 60
MIN_CLEAN_PAPER_ORDERS = 10  # the proof bar; changing it is a code change
_PROOF_WINDOW = 50           # newest phone paper orders inspected
_ENDED_AT_BROKER = frozenset({"filled", "canceled", "expired", "rejected"})
_log = logging.getLogger(__name__)


class LiveGrantRefused(Exception):
    pass


class LiveSwitchRefused(Exception):
    pass


class LiveProofNotMet(LiveSwitchRefused):
    def __init__(self, proof: dict) -> None:
        super().__init__(
            f"Paper proof not met: {proof['clean']} of {MIN_CLEAN_PAPER_ORDERS} clean "
            f"orders, {proof['mismatches']} mismatches."
        )
        self.proof = proof


class LiveConfigInvalid(Exception):
    pass


@dataclass(frozen=True)
class _Grant:
    attempt_id: str
    instrument: str
    quantity: int
    limit: Decimal
    expires_at: float


_grants: dict[str, _Grant] = {}  # in memory: one backend process
# One switch change at a time: a Turn off pressed while an Enable is still
# checking the proof waits, and lands last.
_switch_lock = asyncio.Lock()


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


# ── the switch file ─────────────────────────────────────────────────────────

def _utc_text(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_switch() -> dict:
    """{enabled, changed_at, proof} as stored. What cannot be read is None."""
    try:
        entry = yaml.safe_load(SWITCH_PATH.read_text(encoding="utf-8"))[_LIVE_KEY]
        changed_at, stored = entry.get("changed_at"), entry.get("proof")
    except Exception:
        changed_at, stored = None, None
    stored = stored if isinstance(stored, dict) else {}
    proof = {key: stored.get(key) if type(stored.get(key)) is int else None
             for key in ("clean", "mismatches", "inspected")}
    checked_at = stored.get("checked_at")
    proof["checked_at"] = checked_at if isinstance(checked_at, str) else None
    return {
        "enabled": is_enabled(_LIVE_KEY),
        "changed_at": changed_at if isinstance(changed_at, str) else None,
        "proof": proof,
    }


def _write_switch(enabled: bool, proof: dict) -> None:
    """Atomic, owner-only replacement, as credential_store writes its file."""
    entry = {"enabled": enabled, "changed_at": _utc_text(datetime.now(timezone.utc))}
    if proof.get("checked_at"):
        entry["proof"] = proof
    SWITCH_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = SWITCH_PATH.with_suffix(".yaml.tmp")
    tmp.write_text(yaml.safe_dump({_LIVE_KEY: entry}, sort_keys=False), encoding="utf-8")
    _restrict_permissions(tmp)
    os.replace(tmp, SWITCH_PATH)


async def _audit(db: AsyncSession, event_type: str, broker_key: str, proof: dict) -> None:
    db.add(AuditEventModel(
        event_type=event_type, rec_id=broker_key, recommendation_id=broker_key,
        payload={"broker": broker_key, **proof, "at": _utc_text(datetime.now(timezone.utc))},
    ))
    await db.commit()


async def enable(broker_key: str, db: AsyncSession) -> None:
    """Switch live on, or raise and leave the switch as it was.

    LiveSwitchRefused (another broker), LiveProofNotMet (carries the counts) or
    broker_router.LiveBrokerUnavailable (no live credentials).
    """
    if broker_key != _LIVE_KEY:
        raise LiveSwitchRefused(f"live trading via '{broker_key}' cannot be switched on")
    async with _switch_lock:
        record = await paper_track_record(db)
        if not record["passed"]:
            raise LiveProofNotMet(record)
        try:
            broker_router.build_live_tradier_adapter()
        except Exception as exc:
            raise broker_router.LiveBrokerUnavailable(
                "Tradier live credentials are missing.") from exc
        proof = {key: record[key] for key in ("clean", "mismatches", "inspected")}
        proof["checked_at"] = _utc_text(datetime.now(timezone.utc))
        # Audit first: if it cannot be written, live stays off.
        await _audit(db, "live_trading_enabled", broker_key, proof)
        _write_switch(True, proof)


async def disable(broker_key: str, db: AsyncSession) -> None:
    """Switch live off. Never refused, whatever the key, file or database says."""
    async with _switch_lock:
        proof = read_switch()["proof"]
        _write_switch(False, proof)  # first: off must not depend on the audit
        try:
            await _audit(db, "live_trading_disabled", broker_key, proof)
        except Exception:
            _log.error("live trading was switched off; the audit event was not saved",
                       exc_info=True)
            await db.rollback()


# ── the proof check (plan 3.3) ──────────────────────────────────────────────

async def _paper_candidates(db: AsyncSession) -> list[tuple[str, str, int]]:
    """(rec id, broker order id, quantity) of the newest sent phone paper orders."""
    from app.services.phone_order import _UNUSABLE_ORDER_IDS

    rows = (await db.execute(
        select(BrokerAttempt.id, BrokerAttempt.broker_order_id, BrokerAttempt.payload_canonical)
        .where(BrokerAttempt.id.like("phone-REC-%"),
               BrokerAttempt.state.in_(("submitted", "filled")))
        .order_by(BrokerAttempt.created_at.desc(), BrokerAttempt.id))).all()
    out = []
    for attempt_id, broker_order_id, canonical in rows:
        payload = json.loads(canonical)
        order_id = str(broker_order_id or "").strip()
        if payload["broker"] != "tradier_paper" or order_id.lower() in _UNUSABLE_ORDER_IDS:
            continue
        out.append((attempt_id.removeprefix("phone-"), order_id, payload["quantity"]))
        if len(out) == _PROOF_WINDOW:
            break
    return out


def _read_paper_orders(order_ids: list[str]) -> list[dict | None]:
    """One broker read per order; None where the broker could not be read."""
    out = []
    for order_id in order_ids:
        try:
            adapter = broker_router.build_router_from_credentials().resolve("tradier_paper")
            out.append(adapter.get_order(order_id))
        except Exception:
            _log.warning("paper proof: order %s could not be read", order_id, exc_info=True)
            out.append(None)
    return out


async def _booked_quantity(db: AsyncSession, rec_id: str) -> int:
    """Open row quantity plus everything closed from it."""
    open_qty = (await db.execute(
        select(PortfolioPositionModel.qty)
        .where(PortfolioPositionModel.rec_id == rec_id))).scalar_one_or_none()
    closed = (await db.execute(
        select(func.coalesce(func.sum(ClosedPositionModel.qty_closed), 0))
        .where(ClosedPositionModel.rec_id == rec_id))).scalar_one()
    return (open_qty or 0) + closed


async def paper_track_record(db: AsyncSession) -> dict:
    """{clean, mismatches, inspected, unreadable, passed}. Reads only."""
    candidates = await _paper_candidates(db)
    await db.rollback()  # no transaction is held across the broker calls
    found = await asyncio.to_thread(_read_paper_orders, [order_id for _, order_id, _ in candidates])
    clean = mismatches = unreadable = 0
    for (rec_id, _, quantity), order in zip(candidates, found):
        if order is None:
            unreadable += 1
            continue
        status = str(order["status"]).strip().lower()
        if status not in _ENDED_AT_BROKER:
            continue
        filled = float(order["exec_quantity"])
        if (not filled.is_integer()
                or await _booked_quantity(db, rec_id) != filled
                or (status == "filled" and filled != quantity)):
            mismatches += 1
        elif status == "filled":
            clean += 1
    await db.rollback()
    return {
        "clean": clean, "mismatches": mismatches, "inspected": len(candidates),
        "unreadable": unreadable,
        "passed": clean >= MIN_CLEAN_PAPER_ORDERS and mismatches == 0,
    }


# ── caps and today's use (plan 3.4) ─────────────────────────────────────────

def valid_daily_orders(value) -> bool:
    return type(value) is int and value >= 0


def valid_notional_pct(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 1


@dataclass(frozen=True)
class LiveCaps:
    max_daily_orders: int
    max_daily_notional_pct: float
    max_daily_notional: Decimal


def read_caps_file() -> dict:
    """The stored caps mapping, unvalidated; empty when it cannot be read."""
    try:
        stored = yaml.safe_load(CAPS_PATH.read_text(encoding="utf-8"))
    except Exception:
        _log.warning("the live order caps file could not be read", exc_info=True)
        return {}
    return stored if isinstance(stored, dict) else {}


def load_caps() -> LiveCaps:
    """The caps, read now, or LiveConfigInvalid: no live order without them."""
    try:
        stored = read_caps_file()
        orders = stored["max_daily_orders"]
        pct = stored["max_daily_notional_pct"]
        account = portfolio_risk.account_value(portfolio_risk._load_config())
    except Exception as exc:
        raise LiveConfigInvalid(f"the live order caps could not be read: {exc}") from exc
    if not valid_daily_orders(orders) or not valid_notional_pct(pct):
        raise LiveConfigInvalid("the live order caps are not valid numbers")
    return LiveCaps(orders, float(pct), Decimal(str(pct)) * Decimal(str(account)))


async def used_today(db: AsyncSession, now: datetime) -> dict:
    """{orders, notional} of live phone orders on now's UTC date. An order that
    may have reached the broker counts: over-count, never under."""
    start = now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    rows = (await db.execute(
        select(BrokerAttempt.payload_canonical)
        .where(BrokerAttempt.id.like("phone-REC-%"),
               BrokerAttempt.state != "proven-not-submitted",
               BrokerAttempt.created_at >= start,
               BrokerAttempt.created_at < start + timedelta(days=1)))).scalars().all()
    orders, notional = 0, Decimal(0)
    for canonical in rows:
        payload = json.loads(canonical)
        if payload["broker"] != _LIVE_KEY:
            continue
        orders += 1
        notional += payload["quantity"] * Decimal(payload["limit"]) * 100
    return {"orders": orders, "notional": notional}
