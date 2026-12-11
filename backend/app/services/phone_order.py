"""Phone paper orders: card loading, gates, exit methods and the order draft
(MOBILE-P3-PAPER-TRADE T4, plan 2026-12-11 sections 1, 2, 3.1-3.4).

THE SAFETY RULE: the phone sends references and choices, never a number that
reaches a broker or the database. Every figure here comes from the stored scan
card, a live fetch or the server's own configuration.

`run_gates` is the ONE gate function: the preview runs it, and the confirm (T5)
runs it again. Nothing in this module writes to the database or calls a broker.

Drafts and exit-method results live in memory only (single backend process): a
restart drops them, and the phone starts the review again.
"""
from __future__ import annotations

import asyncio
import copy
import math
import secrets
import string
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Mapping
from zoneinfo import ZoneInfo

import httpx
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.data import market
from app.data.etfs import is_etf
from app.data.market import fetch_contract_quote_async, fetch_price_async
from app.data.strike import format_strike
from app.models.portfolio import PortfolioPositionModel
from app.routers import contracts as contract_routes
from app.schemas import PortfolioPositionCreate, PricingMethod
from app.services import auto_trader, daily_risk, portfolio_risk
from app.services import manual_run_view as manual
from app.services import phone_trade_card, position_writer
from app.services import scan_job_store, scheduled_run_view as run_view
from app.services.daily_risk_hooks import opening_price
from app.services.scan_job_results import is_stale
from app.services.scan_schedule_store import get_scheduled_scan_run, scan_schedule_store

METHODS = ("ladder", "arithmetic", "monte_carlo", "barrier_race")
BROKER_LABEL = "Tradier paper"
DRAFT_TTL = timedelta(minutes=5)
METHOD_TTL = timedelta(minutes=15)
_NY = ZoneInfo("America/New_York")
_LONG_HOLD_DAYS = 90                       # frontend/lib/earningsGate.ts LONG_HOLD_DAYS
_HOLD_TEXT = "You will hold through earnings"
_PRICING_METHODS = {m.value for m in PricingMethod}
# frontend/lib/horizonPresets.ts: the preset keys a scan context may carry.
_PRESETS = ("Intraday", "Swing", "Position", "Quarterly", "SemiAnnual", "Annual", "Custom")
_RR_KEYS = ("rr_target_r_multiple", "rr_bullish_invalidation_pct", "rr_bearish_invalidation_pct")
_ENTRY_KEYS = ("entry_spread_tolerance_pct", "entry_max_slippage_pct", "entry_min_premium")
_SNAPSHOT_KEYS = ("stockScore", "stockConfidence", "stockBreakdown", "contractScore",
                  "contractConfidence", "contractBreakdown", "rrRatio", "rrModel")


class PhoneOrderRefused(Exception):
    """A refusal with a stable code and a plain message for the phone."""

    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def _now(now: datetime | None = None) -> datetime:
    return now or datetime.now(timezone.utc)


def _number(value) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) else None


def _positive(value) -> float | int | None:
    n = _number(value)
    return n if n is not None and n > 0 else None


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


# ── the card reference (plan 3.1) ────────────────────────────────────────────

@dataclass(frozen=True)
class LoadedCard:
    ref: dict
    card: dict                      # the RAW stored candidate; server side only
    finished_at: datetime | None
    event_window: dict | None
    request_context: dict | None
    rr_overrides: dict
    entry_overrides: dict


def _parse_time(raw) -> datetime | None:
    if not isinstance(raw, str):
        return None
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)


async def _load_result(db: AsyncSession, origin: str, run_id: str) -> tuple[dict, str | None] | None:
    """(trusted options result, finished_at) under the same trust rules as the
    card routes in routers/scan_jobs.py, else None."""
    from app.routers import scan_jobs as cards

    if origin == "manual":
        view = cards._manual_view("options") if manual.SCAN_ID.fullmatch(run_id) else None
        if view is None or view[0]["id"] != run_id or view[1] is None:
            return None
        return view[1], view[0]["finished_at"]
    if origin == "schedule":
        row = await get_scheduled_scan_run(db, run_id) if cards._RUN_ID.fullmatch(run_id) else None
        entry = scan_schedule_store.get(row.schedule_entry_id) if row is not None else None
        summary = run_view.run_summary(row, entry) if isinstance(entry, dict) else None
        if (summary is None or summary["mode"] != "options" or summary["status"] != "succeeded"
                or summary["result_unavailable"]):
            return None
        result = run_view.trusted_result(row.result_json, "options")
        return (result, summary["finished_at"]) if result is not None else None
    if origin == "phone":
        job = (await scan_job_store.get_job(db, run_id, include_result=True)
               if cards._ID.fullmatch(run_id) else None)
        if job is None or job["status"] != "succeeded" or job["mode"] != "options":
            return None
        result = run_view.trusted_parsed(job.get("result"), "options")
        return (result, job["finished_at"]) if result is not None else None
    return None


async def load_card(db: AsyncSession, ref: Mapping) -> LoadedCard:
    ref = {"origin": ref["origin"], "id": ref["id"], "symbol": ref["symbol"]}
    found = None
    if manual.SYMBOL.fullmatch(ref["symbol"]):
        found = await _load_result(db, ref["origin"], ref["id"])
    card = manual.find_card(found[0], ref["symbol"]) if found else None
    if card is None:
        raise PhoneOrderRefused("card_not_found", "That trade card is not available any more.", 404)
    result, finished_at = found
    window, context = result.get("event_window"), result.get("request_context")
    return LoadedCard(
        ref=ref, card=card, finished_at=_parse_time(finished_at),
        event_window=window if isinstance(window, dict) else None,
        request_context=context if isinstance(context, dict) else None,
        rr_overrides=_dict(result.get("rr_overrides")),
        entry_overrides=_dict(result.get("entry_overrides")),
    )


@dataclass(frozen=True)
class Contract:
    choice: str | int               # "auto" or the index in the card's alternatives
    strike: float | int
    expiry: str
    right: str
    dte: int | None
    option_symbol: str              # SYMBOL|STRIKE|YYYY-MM-DD|C
    alternative: dict | None


def select_contract(loaded: LoadedCard, choice: str | int, *, now: datetime | None = None) -> Contract:
    """The stale_run, bearish and no_contract gates, and which contract was chosen."""
    if loaded.finished_at is None or is_stale(loaded.finished_at, now=_now(now)):
        raise PhoneOrderRefused("stale_run", "This scan is from an earlier trading day. Run a new scan.")
    card = loaded.card
    bearish = PhoneOrderRefused("bearish", "Only bullish call options can be ordered from the phone.")
    if card.get("direction") != "Bullish" or card.get("spreadType") not in (None, "", "single"):
        raise bearish
    missing = PhoneOrderRefused("no_contract", "This card has no usable option contract.")
    alternative = None
    if choice == "auto":
        details = _dict(card.get("contractDetails"))
    else:
        # The same list, in the same order, as the phone's card shows.
        listed = phone_trade_card._items(card, "alternatives")
        if not 0 <= choice < len(listed):
            raise missing
        details = alternative = listed[choice]
        if details.get("legs") or details.get("spreadType") not in (None, "", "single"):
            raise missing
        if details.get("symbol") not in (None, "", card.get("symbol")):
            raise missing
    right = details.get("right")
    if right and right != "C":
        raise bearish
    strike, expiry = _positive(details.get("strike")), details.get("expiry")
    if right != "C" or strike is None or not isinstance(expiry, str):
        raise missing
    try:
        expires = date.fromisoformat(expiry)
        text = format_strike(strike)
    except (ValueError, TypeError):
        raise missing from None
    if expires < _now(now).astimezone(_NY).date():
        raise PhoneOrderRefused("no_contract", "This contract has expired.")
    dte = details.get("dte")
    return Contract(
        choice=choice, strike=strike, expiry=expiry, right=right,
        dte=dte if isinstance(dte, int) and not isinstance(dte, bool) else None,
        option_symbol=f"{card['symbol']}|{text}|{expiry}|{right}", alternative=alternative,
    )


# ── the scan's context, as the PC reads it ───────────────────────────────────

def _scan_context(loaded: LoadedCard) -> dict | None:
    """frontend/lib/scanContextFromResult.ts: all of the context or none of it."""
    ctx = _dict(loaded.request_context)
    lo, hi = ctx.get("hold_min_days"), ctx.get("hold_max_days")
    whole = all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
                and v >= 0 and v == int(v) for v in (lo, hi))
    if (ctx.get("direction") not in ("Bullish", "Bearish")
            or ctx.get("horizon") not in ("Intraday", "Swing", "Position")
            or ctx.get("horizon_preset") not in _PRESETS or not whole or hi < lo):
        return None
    return {"horizon_preset": ctx["horizon_preset"], "hold_min": int(lo), "hold_max": int(hi)}


def _gate_horizon(loaded: LoadedCard) -> str | None:
    """TradeCard/index.tsx gateHorizon (resolveParamsHorizon)."""
    ctx = _scan_context(loaded)
    if ctx is None:
        return None
    if ctx["horizon_preset"] != "Custom":
        return ctx["horizon_preset"]
    return "Intraday" if ctx["hold_max"] <= 4 else "Swing" if ctx["hold_max"] <= 20 else "Position"


def _numbers(source: dict, keys) -> dict:
    return {k: source[k] for k in keys if _number(source.get(k)) is not None}


# ── earnings (plan 3.2; frontend/lib/earningsGate.ts) ────────────────────────

def _earnings_window(loaded: LoadedCard) -> tuple[float, float | None, float | None]:
    """(veto_days, reject_days, hold_caution_days) as earningsGate.ts:194-228
    (scanVetoDays / scanHoldCautionDays). Raises earnings_unverifiable."""
    unverifiable = PhoneOrderRefused(
        "earnings_unverifiable",
        "This scan stored no earnings window, so earnings risk cannot be checked. Run a new scan.")
    window = loaded.event_window
    if window is None:
        raise unverifiable
    reject, veto = _number(window.get("reject_days")), window.get("veto_days")
    hold = None
    held = _number(_dict(loaded.request_context).get("hold_max_days"))
    if held is not None:
        low = _number(_dict(loaded.request_context).get("hold_min_days")) or 0
        hold = max(max(0, math.floor(low + 0.5)), math.floor(held + 0.5))
    if veto is None:
        if reject is None:
            raise unverifiable
        veto = reject if hold is None or hold >= _LONG_HOLD_DAYS else max(reject, hold)
    elif _number(veto) is None:
        raise unverifiable
    caution = _number(window.get("hold_caution_days"))
    if caution is None and hold is not None and hold >= _LONG_HOLD_DAYS and hold > veto:
        caution = hold
    return veto, reject, caution


def _zone_reason(days, veto: float, reject: float | None) -> str:
    if days is not None and reject is not None and days < reject:
        return f"Earnings in {days}d, inside the {reject:g}d reject window"
    if days is not None and days < veto:
        return f"Earnings in {days}d, inside your {veto:g}d hold"
    return "Earnings fall inside the veto window"


def scan_earnings(loaded: LoadedCard, *, now: datetime | None = None) -> dict:
    """The scan's own earnings value, aged by calendar days since the run
    (earningsGate.ts:113-148)."""
    veto_days, reject_days, caution_days = _earnings_window(loaded)
    card = loaded.card
    age = 0
    if loaded.finished_at is not None:
        age = max(0, (_now(now).astimezone().date() - loaded.finished_at.astimezone().date()).days)
    at_scan = _number(card.get("earningsDays"))
    aged = at_scan - age if at_scan is not None else None
    passed = aged is not None and aged < 0
    days = None if aged is None or passed else int(aged)
    veto = not passed and (card.get("earningsVeto") is True or (days is not None and days < veto_days))
    hold = not passed and not veto and (
        card.get("earningsHold") is True
        or (days is not None and caution_days is not None and days < caution_days))
    return {
        "days": days, "zone": "red" if veto else "yellow" if hold else "none",
        "unknown": card.get("earningsUnknown") is True or passed,
        "reason": _zone_reason(days, veto_days, reject_days) if veto else _HOLD_TEXT if hold else None,
    }


def _fetch_earnings(symbol: str):
    """The auto-trader's own lookup (auto_trader._apply_event_veto), same source."""
    with market.tradier_fire_path():
        return auto_trader._fetch_earnings_date(symbol)


async def _fresh_earnings_days(symbol: str) -> int | None:
    try:
        found = await asyncio.to_thread(_fetch_earnings, symbol)
        if found is None:
            return None
        days = (found - date.today()).days
    except Exception:  # an unreadable date is "unknown", never "no earnings"
        return None
    return days if days >= 0 else None


async def _earnings(loaded: LoadedCard, *, now: datetime | None) -> dict:
    """The STRICTER of the aged scan value and a fresh lookup."""
    veto_days, reject_days, caution_days = _earnings_window(loaded)
    scan = scan_earnings(loaded, now=now)
    etf = loaded.card.get("isEtf") is True or is_etf(loaded.card["symbol"])
    fresh = None if etf else await _fresh_earnings_days(loaded.card["symbol"])
    known = [d for d in (scan["days"], fresh) if d is not None]
    days = min(known) if known else None
    if scan["zone"] == "red" or (fresh is not None and fresh < veto_days):
        zone, reason = "red", _zone_reason(days, veto_days, reject_days)
    elif scan["zone"] == "yellow" or (fresh is not None and caution_days is not None and fresh < caution_days):
        zone, reason = "yellow", _HOLD_TEXT
    else:
        zone, reason = "none", None
    return {"days": days, "zone": zone, "reason": reason,
            "unknown": scan["unknown"] or (not etf and days is None)}


# ── live data and the plan for the chosen contract ───────────────────────────

async def _live(symbol: str, option_symbol: str) -> tuple[dict | None, float | None]:
    """(contract quote, stock price); either is None when it cannot be read."""
    async with httpx.AsyncClient(timeout=8) as client:
        quote, price = await asyncio.gather(
            fetch_contract_quote_async(client, option_symbol),
            fetch_price_async(client, symbol),
            return_exceptions=True,
        )
    return (quote if isinstance(quote, dict) else None,
            None if isinstance(price, BaseException) else _positive(price))


async def _plan(loaded: LoadedCard, contract: Contract, quote: dict | None,
                stock_price: float | None) -> dict:
    """The card the order is built from. The auto contract uses the stored plan;
    an alternative gets the PC's recompute (tradeCardOverride.ts
    applyPickedContract + mergePlan, inputs as step-7-trade-card/page.tsx:914-932)."""
    card = copy.deepcopy(loaded.card)
    alt = contract.alternative
    if alt is None:
        return card
    quote = quote or {}
    exit_block = _dict(card.get("exit"))
    spread = _number(quote.get("spread"))
    if spread is None:
        spread = _number(alt.get("spread")) or 0.0
    quote_live = quote.get("quoteLive")
    if not isinstance(quote_live, bool):
        quote_live = True                           # a picked contract: noLiveQuote false
    inputs = dict(
        symbol=card["symbol"], direction=card["direction"],
        stock_price=stock_price or card.get("price"), strike=contract.strike, dte=contract.dte,
        premium=_positive(quote.get("price")) or alt.get("mid"), delta=alt.get("delta"),
        spread=spread, quote_live=quote_live, final_stop=exit_block.get("finalStop"),
        **_numbers(loaded.rr_overrides, _RR_KEYS), **_numbers(loaded.entry_overrides, _ENTRY_KEYS),
        **(_scan_context(loaded) or {}),
    )
    if exit_block.get("targetSource"):
        inputs.update(target_stock_price=exit_block.get("target"), target_source=exit_block["targetSource"])
    try:
        plan = (await contract_routes.recompute_plan(
            contract_routes.RecomputePlanRequest(**inputs))).model_dump(mode="json")
    except (HTTPException, ValueError, TypeError):
        raise PhoneOrderRefused(
            "method_unavailable", "The trade plan for that contract could not be calculated.") from None
    new_exit = plan["exit"]
    if new_exit.get("finalStop") is None and exit_block.get("finalStop"):
        new_exit = {**new_exit, "finalStop": exit_block["finalStop"],
                    "invalidation": exit_block.get("invalidation")}
    card.update(
        contract=contract.option_symbol, noLiveQuote=False,
        contractScore=alt.get("score"), contractConfidence=alt.get("contractConfidence"),
        contractBreakdown=alt.get("contractBreakdown") or card.get("contractBreakdown"),
        contractExplanation=alt.get("contractExplanation"),
        contractDetails={k: alt.get(k) for k in (
            "strike", "expiry", "right", "mid", "spread", "delta", "theta", "ivRank", "iv",
            "ivPercentile", "dte")},
        entry=plan["entry"], exit=new_exit, rrRatio=plan["rrRatio"], rrModel=plan["rrModel"],
    )
    return card


# ── the gates (plan 3.2) ─────────────────────────────────────────────────────

@dataclass(frozen=True)
class GateReport:
    loaded: LoadedCard
    contract: Contract
    card: dict                      # the planned card
    quote: dict
    stock_price: float
    earnings: dict


async def _rows_today(db: AsyncSession, now: datetime) -> int:
    start = now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    return (await db.execute(
        select(func.count()).select_from(PortfolioPositionModel)
        .where(PortfolioPositionModel.created_at >= start))).scalar_one()


async def run_gates(db: AsyncSession, ref: Mapping, choice: str | int, *, confirm_reject: bool,
                    planned_card: dict | None = None, now: datetime | None = None) -> GateReport:
    """Every gate, in one place; raises PhoneOrderRefused. `planned_card` is the
    plan the user has already seen (an alternative's recompute); without it the
    plan is built here."""
    loaded = await load_card(db, ref)
    contract = select_contract(loaded, choice, now=now)
    earnings = await _earnings(loaded, now=now)
    if earnings["zone"] == "red":
        raise PhoneOrderRefused("earnings_red", earnings["reason"] + ". No order or tracking.")
    quote, stock = await _live(loaded.card["symbol"], contract.option_symbol)
    if (quote is None or quote.get("quoteLive") is not True
            or _positive(quote.get("price")) is None or stock is None):
        raise PhoneOrderRefused(
            "no_live_quote", "There is no live quote for this contract right now. Try again in market hours.")
    card = planned_card if planned_card is not None else await _plan(loaded, contract, quote, stock)
    stop = _positive(_dict(card.get("exit")).get("invalidation"))
    if stop is None or stop >= stock:
        raise PhoneOrderRefused("no_stop", "There is no stock stop below the current price.")
    if loaded.card.get("finalStatus") == "REJECT" and not confirm_reject:
        raise PhoneOrderRefused("reject_unconfirmed", "The scan rated this REJECT. Confirm to continue.")
    limit = portfolio_risk._load_config()["portfolio"]["max_daily_recommendations"]
    if await _rows_today(db, _now(now)) >= limit:
        raise PhoneOrderRefused("daily_count", f"The limit of {limit} new positions a day is reached.")
    return GateReport(loaded=loaded, contract=contract, card=card, quote=quote,
                      stock_price=stock, earnings=earnings)



# ── memory stores ────────────────────────────────────────────────────────────

class _Store:
    """Expiring entries keyed by a random id; bounded, oldest dropped first."""

    def __init__(self, maximum: int = 200):
        self._items: OrderedDict = OrderedDict()
        self._lock = threading.Lock()
        self._maximum = maximum

    def put(self, key: str, item) -> None:
        with self._lock:
            self._items[key] = item
            while len(self._items) > self._maximum:
                self._items.popitem(last=False)

    def get(self, key: str, *, now: datetime | None = None):
        with self._lock:
            item = self._items.get(key)
        return item if item is not None and _now(now) < item.expires_at else None

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


@dataclass(frozen=True)
class OrderDraft:
    """What the user reviewed. T5's confirm consumes it; nothing in it came from
    the phone except the choices."""
    draft_id: str                   # also the passkey step-up binding
    rec_id: str
    credential_id: str
    ref: dict
    contract: str | int             # the choice, to hand back to run_gates
    action: str                     # "order" | "track"
    order_type: str | None          # "LMT" | "MKT"; None for track
    limit_price: float | None       # LMT orders only
    quantity: int
    symbol: str
    option_symbol: str              # SYMBOL|STRIKE|YYYY-MM-DD|C
    confirm_reject: bool
    card: dict                      # the planned card: run_gates(planned_card=...)
    body: dict                      # PortfolioPositionCreate(**body)
    fingerprint: str                # create_position(review_fingerprint=...)
    review: dict
    expires_at: datetime


class DraftStore(_Store):
    def consume(self, draft_id: str, credential_id: str, *, now: datetime | None = None) -> OrderDraft | None:
        """Single use. None for unknown, expired, used or another credential's
        draft (which stays, so only its owner can spend it)."""
        with self._lock:
            draft = self._items.get(draft_id)
            if draft is None or draft.credential_id != credential_id or _now(now) >= draft.expires_at:
                return None
            del self._items[draft_id]
            return draft

    def holds_rec(self, rec_id: str, *, now: datetime | None = None) -> bool:
        """An unconsumed, unexpired draft holds this rec_id (T5 status "sending")."""
        with self._lock:
            return any(d.rec_id == rec_id and _now(now) < d.expires_at for d in self._items.values())


@dataclass(frozen=True)
class MethodResult:
    result_id: str
    credential_id: str
    ref: dict
    contract: str | int
    method: str
    option_symbol: str
    rows: list
    card: dict                      # the planned card these rows were computed on
    structural_stop: float | None
    exit_plan: dict | None
    expires_at: datetime


drafts = DraftStore()
method_results = _Store()


def reset_runtime_state() -> None:
    drafts.clear()
    method_results.clear()


# ── exit methods (plan 3.3) ──────────────────────────────────────────────────

def _row(index: int, label: str, *, price, stock=None, option=None, estimated=None, days=None) -> dict:
    return {"row": index, "label": label, "price": price, "stock_price": stock, "option_price": option,
            "estimated_option_price": estimated, "days": days}


def _pct_label(fraction: float) -> str:
    return f"T{math.floor(fraction * 100 + 0.5)}%"


def _ladder_rows(card: dict) -> list:
    rows = []
    for i, t in enumerate(_dict(card.get("exit")).get("targets") or []):
        target = _dict(t)
        price = _number(target.get("targetPrice"))
        if price is None:
            price = _number(target.get("stockPrice"))
        label = str(target["id"]).upper() if target.get("id") else f"T{i + 1}"
        rows.append(_row(i, label, price=price, stock=price,
                         estimated=_number(target.get("estimatedOptionPrice"))))
    return rows


async def _arithmetic(loaded, contract, card, stock, premium) -> tuple[list, dict]:
    """TradeCard/index.tsx:1049-1076."""
    plan = await contract_routes.exit_plan(contract_routes.ExitPlanRequest(
        symbol=card["symbol"], direction=card["direction"], entry_price=stock,
        strike=contract.strike, dte=contract.dte, premium=premium,
        trend_score=_dict(card.get("stockBreakdown")).get("trend"),
        target_r_multiple=_number(loaded.rr_overrides.get("rr_target_r_multiple")),
        horizon_preset=_gate_horizon(loaded),
    ))
    data = plan.model_dump(mode="json")
    rows = [_row(i, f"{t['rrRatio']:g}:1", price=t["price"], stock=t["price"],
                 estimated=t.get("contractPrice"), days=t.get("expectedDays"))
            for i, t in enumerate(data["targets"])]
    computed = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return rows, {**data, "computedAt": computed}


async def _structural(loaded, contract, card, stock, premium) -> float | None:
    """The structural-stop check the PC runs before a simulation. A failure or a
    partial answer means "no level", never an error."""
    try:
        found = await contract_routes.structural_stop(contract_routes.StructuralStopRequest(
            symbol=card["symbol"], direction=card["direction"], stock_price=stock,
            strike=contract.strike, dte=contract.dte, premium=premium,
            horizon_preset=_gate_horizon(loaded),
        ))
    except Exception:
        return None
    if not found.available or None in (found.price, found.source, found.confidence, found.distancePct):
        return None
    return found.price


async def _first_passage(loaded, contract, card, stock, premium, delta):
    """TradeCard/index.tsx:1162-1405. Target levels and the premium stop come
    from the server's configuration."""
    structural = await _structural(loaded, contract, card, stock, premium)
    invalidation = structural if structural is not None else _dict(card.get("exit")).get("invalidation")
    inputs = dict(
        symbol=card["symbol"], direction=card["direction"], stock_price=stock, strike=contract.strike,
        dte=contract.dte, premium=premium, trend_score=_dict(card.get("stockBreakdown")).get("trend"),
        invalidation_price=invalidation, **(_scan_context(loaded) or {}),
    )
    if delta is not None:
        inputs["delta"] = delta
    estimate = await contract_routes.first_passage(contract_routes.FirstPassageRequest(**inputs))
    return estimate.model_dump(mode="json"), structural


async def compute_exit_method(db: AsyncSession, ref: Mapping, choice: str | int, method: str,
                              credential_id: str) -> MethodResult:
    loaded = await load_card(db, ref)
    contract = select_contract(loaded, choice)
    quote, live_stock = await _live(loaded.card["symbol"], contract.option_symbol)
    card = await _plan(loaded, contract, quote, live_stock)
    details = _dict(card.get("contractDetails"))
    stock = live_stock or card.get("price")
    premium = _positive((quote or {}).get("price")) or details.get("mid")
    delta = _number((quote or {}).get("delta"))
    if delta is None:
        delta = _number(details.get("delta"))
    unavailable = PhoneOrderRefused(
        "method_unavailable", "That exit method cannot be calculated for this contract right now.")
    structural = exit_plan = None
    try:
        if method == "ladder":
            rows = _ladder_rows(card)
        elif method == "arithmetic":
            rows, exit_plan = await _arithmetic(loaded, contract, card, stock, premium)
        else:
            estimate, structural = await _first_passage(loaded, contract, card, stock, premium, delta)
            if method == "monte_carlo":
                rows = [_row(i, _pct_label(t["pct"]), price=t.get("optionPrice"), stock=t.get("stockPrice"),
                             option=t.get("optionPrice"), days=t.get("expectedDays"))
                        for i, t in enumerate(estimate["targets"])]
            else:
                race = estimate.get("race") or {}
                rows = [_row(i, _pct_label(o["targetPct"]), price=o.get("targetOptionPrice"),
                             option=o.get("targetOptionPrice"), days=o.get("daysTarget"))
                        for i, o in enumerate(race.get("outcomes") or [])]
    except (HTTPException, ValueError, TypeError, KeyError):
        raise unavailable from None
    if method != "ladder" and not rows:
        raise unavailable
    result = MethodResult(
        result_id=secrets.token_urlsafe(18), credential_id=credential_id, ref=loaded.ref,
        contract=choice, method=method, option_symbol=contract.option_symbol, rows=rows, card=card,
        structural_stop=structural, exit_plan=exit_plan,
        expires_at=_now() + METHOD_TTL,
    )
    method_results.put(result.result_id, result)
    return result


# ── the position body (plan 3.4 step 3) ──────────────────────────────────────

def _targets(card: dict) -> list:
    """The card's targets. A stored background result blanks `pricingMethod`;
    it is labelled with the enum's own "Unavailable". No number changes."""
    out = []
    for target in _dict(card.get("exit")).get("targets") or []:
        target = dict(target)
        if "pricingMethod" in target and target["pricingMethod"] not in _PRICING_METHODS:
            target["pricingMethod"] = PricingMethod.UNAVAILABLE.value
        target.pop("pricingMethod_unavailable", None)
        out.append(target)
    return out


def build_create_body(card: dict, *, action: str, order_type: str | None, quantity: int,
                      live_price: float | None, pick: dict, structural_stop: float | None,
                      exit_plan: dict | None, rec_id: str, entry_date: str,
                      portfolio_value: float) -> dict:
    """The PortfolioPositionCreate body the PC would send for this card:
    submissionDraft.ts (trackingRequest / directPosition) through
    portfolioStore.ts toBackendPayload and createPayload. Untouched PC fields:
    no typed stop or limit, no premium stop, no max-loss override."""
    details = _dict(card.get("contractDetails"))
    entry, exit_block = _dict(card.get("entry")), _dict(card.get("exit"))
    contract = card.get("contract")
    if action == "order" and details:
        contract = (f"{card['symbol']}|{format_strike(details['strike'])}|"
                    f"{details['expiry']}|{details['right']}")
    snapshot = {k: card[k] for k in _SNAPSHOT_KEYS if k in card}
    snapshot["strike"] = details.get("strike")
    dte = details.get("dte")
    body = {
        "recId": rec_id, "symbol": card["symbol"], "contract": contract, "direction": card["direction"],
        "entryPrice": _positive(live_price) or _positive(details.get("mid")) or entry.get("limit"),
        "qty": quantity, "entryDate": entry_date,
        "stop": _positive(exit_block.get("invalidation")),
        "structuralStop": _positive(structural_stop),
        "exitPlan": exit_plan, "maxLossOverride": None,
        "premiumStopDollar": None, "premiumStopPct": None,
        "targets": _targets(card), "dteTotal": dte if dte is not None else 24,
        "portfolioValue": portfolio_value, "scanStockPrice": card.get("price"),
        "stopIsUserSet": False, "tradeCardSnapshot": snapshot,
        "pickedMethod": pick["method"], "pickedRowStockPrice": pick["rowStockPrice"],
        "pickedRowOptionPrice": pick["rowOptionPrice"], "pickedStopBasis": pick["stopBasis"],
        "pickedAt": pick["pickedAt"], "holdMaxDays": None,
    }
    if action == "order":
        body["orderType"] = order_type
        body["orderLimitPrice"] = entry.get("limit") if order_type == "LMT" else None
    return body


# ── the preview (plan 3.4) ───────────────────────────────────────────────────

def _new_rec_id() -> str:
    suffix = "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(4))
    return f"REC-{int(time.time() * 1000)}-{suffix}"


async def _writer_preview(db: AsyncSession, body: dict):
    await db.rollback()             # the writer's preview needs no open transaction
    try:
        return await position_writer.preview_position(
            PortfolioPositionCreate(**body), db,
            quote_fetcher=fetch_contract_quote_async, price_fetcher=fetch_price_async)
    except HTTPException as exc:
        if exc.status_code == 409:
            raise PhoneOrderRefused("duplicate_contract", str(exc.detail), 409) from None
        if exc.status_code == 422:
            raise PhoneOrderRefused("over_limit", str(exc.detail)) from None
        raise
    except ValueError:
        raise PhoneOrderRefused("over_limit", "The position could not be checked against the limits.") from None


async def _budget_quantity(option_symbol: str, order_type: str, limit: float | None) -> tuple[float, int, int]:
    """(order price, contracts that fit today's remaining budget, cents left)."""
    try:
        price = await opening_price(option_symbol, order_type, limit)
        left = await daily_risk.service.remaining()
    except daily_risk.DailyRiskError as exc:
        raise PhoneOrderRefused("over_limit", str(exc)) from None
    per_contract_cents = Decimal(str(price)) * 100 * 100
    return price, int(Decimal(left) // per_contract_cents), left


async def build_preview(db: AsyncSession, *, ref: Mapping, choice: str | int, action: str,
                        order_type: str, quantity: int | None, pick: Mapping | None,
                        confirm_reject: bool, credential_id: str) -> OrderDraft:
    ref = {"origin": ref["origin"], "id": ref["id"], "symbol": ref["symbol"]}
    pick_required = PhoneOrderRefused("pick_required", "Choose an exit method first.")
    chosen = method_results.get(pick["result_id"]) if pick else None
    if (chosen is None or chosen.credential_id != credential_id or chosen.ref != ref
            or chosen.contract != choice or chosen.method != pick["method"]
            or (pick["row"] is not None and not 0 <= pick["row"] < len(chosen.rows))):
        raise pick_required

    report = await run_gates(db, ref, choice, confirm_reject=confirm_reject, planned_card=chosen.card)
    card = report.card
    row = chosen.rows[pick["row"]] if pick["row"] is not None else {}
    picked_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    order = action == "order"
    kind = order_type if order else None
    limit = _positive(_dict(card.get("entry")).get("limit")) if kind == "LMT" else None
    if kind == "LMT" and limit is None:
        raise PhoneOrderRefused("method_unavailable", "This card has no limit price. Use a market order.")
    config = portfolio_risk._load_config()
    try:
        account = portfolio_risk.account_value(config)
    except portfolio_risk.AccountValueError as exc:
        raise PhoneOrderRefused("over_limit", str(exc)) from None
    rec_id = _new_rec_id()

    def body_for(qty: int) -> dict:
        return build_create_body(
            card, action=action, order_type=kind, quantity=qty, live_price=report.quote.get("price"),
            pick={"method": chosen.method, "rowStockPrice": _positive(row.get("stock_price")),
                  "rowOptionPrice": _positive(row.get("option_price")),
                  "stopBasis": pick["stop_basis"], "pickedAt": picked_at},
            structural_stop=chosen.structural_stop, exit_plan=chosen.exit_plan,
            rec_id=rec_id, entry_date=date.today().isoformat(), portfolio_value=account)

    sized = await _writer_preview(db, body_for(config["sizing"]["max_contracts_per_trade"]))
    maximum = sized.position.qty
    price = None
    if order:
        price, fits, left = await _budget_quantity(report.contract.option_symbol, kind, limit)
        if fits < 1:
            raise PhoneOrderRefused(
                "over_limit", f"Today's daily risk budget has ${left / 100:,.2f} left; "
                              f"one contract costs ${price * 100:,.2f}.")
        maximum = min(maximum, fits)
    if maximum < 1:
        raise PhoneOrderRefused("over_limit", "The risk limits allow no contracts for this trade.")
    final = maximum if quantity is None else quantity
    if final > maximum:
        raise PhoneOrderRefused("over_limit", f"The most you can take is {maximum} contract(s).")

    body = body_for(final)
    resolved = await _writer_preview(db, body)
    if resolved.position.qty != final:
        raise PhoneOrderRefused("over_limit", f"The limits now allow {resolved.position.qty} contract(s).")
    stop = _positive(resolved.position.stop)
    if stop is None:
        raise PhoneOrderRefused("no_stop", "There is no usable stock stop at the current price.")
    if price is None:
        price = resolved.position.entry_price

    warnings = []
    if report.earnings["zone"] == "yellow":
        warnings.append(_HOLD_TEXT)
    if report.earnings["unknown"]:
        warnings.append("The next earnings date is unknown")
    if report.loaded.card.get("finalStatus") == "REJECT":
        warnings.append("The scan rated this trade REJECT")

    draft_id = secrets.token_urlsafe(24)
    expires_at = _now() + DRAFT_TTL
    review = {
        "draft_id": draft_id, "rec_id": rec_id, "expires_at": expires_at.isoformat(),
        "action": action, "broker": BROKER_LABEL if order else None,
        "symbol": card["symbol"], "contract": report.contract.option_symbol,
        "order_type": kind, "limit_price": limit,
        "quantity": final, "max_quantity": maximum,
        "stock_stop": stop, "max_loss": round(price * final * 100, 2),
        "scan_price": card.get("price"), "live_price": report.stock_price,
        "option_price": report.quote.get("price"),
        "earnings": report.earnings, "warnings": warnings,
        "pick": {"method": chosen.method, "row": pick["row"], "stop_basis": pick["stop_basis"],
                 "rows": chosen.rows},
    }
    draft = OrderDraft(
        draft_id=draft_id, rec_id=rec_id, credential_id=credential_id, ref=ref, contract=choice,
        action=action, order_type=kind, limit_price=limit, quantity=final, symbol=card["symbol"],
        option_symbol=report.contract.option_symbol, confirm_reject=confirm_reject, card=card,
        body=body, fingerprint=resolved.fingerprint, review=review, expires_at=expires_at,
    )
    drafts.put(draft_id, draft)
    return draft
