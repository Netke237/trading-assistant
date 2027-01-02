"""Phone orders: card loading, gates, exit methods, the order draft, and
the confirm, status, cancel and reconcile of an order
(MOBILE-P3-PAPER-TRADE T4/T5, plan 2026-12-11 sections 1, 2, 3.1-3.7).

THE SAFETY RULE: the phone sends references and choices, never a number that
reaches a broker or the database. Every figure here comes from the stored scan
card, a live fetch or the server's own configuration.

`run_gates` is the ONE gate function: the preview runs it, and the confirm runs
it again; the order check (`check_order`) only runs it. Card loading, gates,
the check, exit methods and the preview write nothing and call no broker. The confirm writes only through the two existing paths,
`position_writer.create_position` and `routers.broker._submit`. The status read
changes nothing; only `reconcile_order` (also the second half of a cancel)
changes the books, and only on the broker's own evidence.

A live review (MOBILE-P4, #722) adds `_live_gates` on top of the same preview.

Drafts, exit-method results and the "sending" markers live in memory only
(single backend process): a restart drops them, and the phone starts the review
again.
"""
from __future__ import annotations

import asyncio
import copy
import json
import logging
import math
import secrets
import string
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_DOWN, Decimal
from typing import Mapping
from zoneinfo import ZoneInfo

import httpx
from fastapi import HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.data import market
from app.data.etfs import is_etf
from app.data.ibkr_paper import BrokerOrder
from app.data.market import fetch_contract_quote_async, fetch_price_async
from app.data.strike import format_strike
from app.models.audit_event import AuditEventModel
from app.models.broker_attempt import BrokerAttempt, ExposureHold
from app.models.portfolio import PortfolioPositionModel
from app.routers import contracts as contract_routes
from app.schemas import PortfolioPositionCreate, PricingMethod
from app.services import auto_trader, broker_router, daily_risk, live_trading, mobile_auth, portfolio_risk
from app.services import manual_run_view as manual
from app.services import phone_trade_card, position_writer
from app.services import scan_job_store, scheduled_run_view as run_view
from app.services.audit import log_approval
from app.services.daily_risk_hooks import opening_price
from app.services.portfolio_exposure import lock_exposure, restart_read
from app.services.scan_job_results import is_stale
from app.services.scan_schedule_store import get_scheduled_scan_run, scan_schedule_store

_log = logging.getLogger(__name__)

METHODS = ("ladder", "arithmetic", "monte_carlo", "barrier_race")
BROKER_LABEL = "Tradier paper"
LIVE_BROKER_LABEL = "Tradier LIVE"
_LIVE_WARNING = "This is a real-money order."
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
    return _loaded(ref, card, *found)


def _loaded(ref: dict, card: dict, result: dict, finished_at) -> LoadedCard:
    """The stored card with its run's context, as the gates read it."""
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
    """The stale_run, bearish, spread_card, put_contract and no_contract gates,
    and which contract was chosen."""
    if loaded.finished_at is None or is_stale(loaded.finished_at, now=_now(now)):
        raise PhoneOrderRefused("stale_run", "This scan is from an earlier trading day. Run a new scan.")
    card = loaded.card
    # Direction first: a Bearish spread is refused as bearish.
    if card.get("direction") != "Bullish":
        raise PhoneOrderRefused(
            "bearish", "Bearish setups are not validated yet, so no opening order is placed for them.")
    if card.get("spreadType") not in (None, "", "single"):
        raise PhoneOrderRefused("spread_card", "Only a single call option can be ordered from the phone.")
    missing = PhoneOrderRefused("no_contract", "This card has no usable option contract.")
    alternative = None
    if choice == "auto":
        details = _dict(card.get("contractDetails"))
    else:
        # The same list, in the same order, as the phone's card shows.
        listed = phone_trade_card._items(card, "alternatives") or []
        if not 0 <= choice < len(listed):
            raise missing
        details = alternative = listed[choice]
        if details.get("legs") or details.get("spreadType") not in (None, "", "single"):
            raise missing
        if details.get("symbol") not in (None, "", card.get("symbol")):
            raise missing
    right = details.get("right")
    if right and right != "C":
        raise PhoneOrderRefused("put_contract", "Puts cannot be ordered from the phone.")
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

# What the user can do about each gate refusal (MOBILE-ORDER-BLOCK-REASONS).
# Wording only: it never decides whether a card can be ordered; run_gates does.
# A test fails if a code the gates raise has no row here.
ORDER_REASON_FIX: dict[str, str] = {
    "card_not_found": "Open the card again from a current scan list.",
    "stale_run": "Run a new scan today, then open the card from it.",
    "bearish": "Nothing to do on the phone: only bullish setups can be ordered.",
    "spread_card": "Nothing to do on the phone: spreads are placed from the PC.",
    "put_contract": "Only calls can be ordered from the phone: run a new scan for a call.",
    "no_contract": "Run a new scan to get a current contract.",
    "earnings_red": "This rule cannot be overridden: wait until after earnings, then run a new scan.",
    "earnings_unverifiable": "Run a new scan so the earnings window is stored.",
    "no_live_quote": "Try again during market hours.",
    "no_stop": "Wait for the price to move back above the stop, or run a new scan.",
    "reject_unconfirmed": "Tick the REJECT box to confirm you still want this order.",
    "daily_count": "Try again tomorrow: today's new-position limit is used up.",
    "live_off": "Turn live orders on in Settings on the PC, or choose Paper.",
    "live_credentials": "Enter the Tradier live token and account in Settings on the PC.",
    "live_market": "Choose a limit order: live orders cannot be market orders.",
    "live_unconfirmed": "Tick the box to confirm this is a real-money order.",
    "live_config": "Set both live order limits in Settings > Risk on the PC.",
    "live_daily_count": "Try again after midnight UTC, or choose Paper.",
    "live_over_notional": "Choose a cheaper contract, try again after midnight UTC, or choose Paper.",
}

# The codes that ask for the user's OK instead of blocking.
NEEDS_OK: frozenset[str] = frozenset({"reject_unconfirmed"})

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


def _earnings_warnings(earnings: dict) -> list[str]:
    """The earnings caution lines of a passing gate run (preview and check)."""
    warnings = []
    if earnings["zone"] == "yellow":
        warnings.append(_HOLD_TEXT)
    if earnings["unknown"]:
        warnings.append("The next earnings date is unknown")
    return warnings


# ── the order check (MOBILE-ORDER-BLOCK-REASONS) ─────────────────────────────

CHECK_LATER = "Size, daily budget and duplicate positions are checked on review."
# Raised by load_card and the first checks of select_contract, before the
# contract is read: every alternative would be refused the same way.
_CARD_WIDE = frozenset({"card_not_found", "stale_run", "bearish", "spread_card"})


def _reason(exc: PhoneOrderRefused) -> dict:
    return {"code": exc.code, "message": exc.message, "fix": ORDER_REASON_FIX.get(exc.code, "")}


async def _try_contract(db: AsyncSession, ref: Mapping, choice: str | int, now: datetime
                        ) -> tuple[GateReport | None, PhoneOrderRefused | None, list[PhoneOrderRefused]]:
    """run_gates for one contract, run again with the REJECT OK only when the
    first run asked for it. Passing: (report, the OK refusal or None, []).
    Refused: (None, None, refusals), the last run's refusal first."""
    try:
        return await run_gates(db, ref, choice, confirm_reject=False, now=now), None, []
    except PhoneOrderRefused as first:
        if first.code not in NEEDS_OK:
            return None, None, [first]
        try:
            return await run_gates(db, ref, choice, confirm_reject=True, now=now), first, []
        except PhoneOrderRefused as second:
            return None, None, [second, first]


async def check_order(db: AsyncSession, ref: Mapping, *, now: datetime | None = None) -> dict:
    """Whether the card can be ordered now, and why not: only run_gates answers.
    The card's own contract first; then, unless the refusal is card-wide, each
    listed alternative in the card's order until one passes. Writes nothing,
    drafts nothing and calls no broker; it makes the gates' own live reads."""
    now = _now(now)
    ref = {"origin": ref["origin"], "id": ref["id"], "symbol": ref["symbol"]}
    answer = {"state": "blocked", "reasons": [], "alternatives_tried": [],
              "orderable_alternative": None, "needs_ok": False, "warnings": [], "contract": None,
              "checked_at": now.isoformat(), "later": CHECK_LATER}
    try:
        loaded = await load_card(db, ref)
    except PhoneOrderRefused as exc:
        answer["reasons"] = [_reason(exc)]
        return answer
    try:
        answer["contract"] = select_contract(loaded, "auto", now=now).option_symbol
    except PhoneOrderRefused:
        pass

    report, asked, refusals = await _try_contract(db, ref, "auto", now)
    if report is not None:
        answer.update(state="ready" if asked is None else "confirm", needs_ok=asked is not None,
                      reasons=[] if asked is None else [_reason(asked)],
                      warnings=_earnings_warnings(report.earnings))
        return answer
    answer["reasons"] = [_reason(exc) for exc in refusals]
    if refusals[0].code in _CARD_WIDE:
        return answer

    for index in range(len(phone_trade_card._items(loaded.card, "alternatives") or [])):
        report, asked, alt_refusals = await _try_contract(db, ref, index, now)
        if report is not None:
            answer.update(state="contract", orderable_alternative=index, needs_ok=asked is not None,
                          warnings=_earnings_warnings(report.earnings))
            return answer
        exc = alt_refusals[0]
        answer["alternatives_tried"].append({"index": index, "code": exc.code, "message": exc.message})
    return answer


# ── the list line (MOBILE-ORDER-BLOCK-REASONS T4) ────────────────────────────

HINT_OPEN = "open the card for the live check"
HINT_NOT_PHONE = "not from the phone"
HINT_REJECT = "needs your OK: rated REJECT"


def _hint(state: str, code: str | None, text: str) -> dict:
    return {"state": state, "code": code, "text": text}


def order_hint(result: dict, card: dict, mode: str, *, origin: str, run_id: str,
               finished_at, now: datetime | None = None) -> dict | None:
    """The "Order: ..." line of one result-list card, from the STORED scan only:
    no live read, so it never says "ready". The caller passes only a result that
    passes the order path's trust rule for its origin (as `_load_result`).

    `blocked` only for reasons that hold for every contract and are at least as
    strict live: `select_contract`'s card-wide refusals (stale_run, bearish,
    spread_card) and the scan's own earnings value (red, or no window stored;
    the live `_earnings` is never less strict). Any other `select_contract`
    refusal for the own contract opens the card (an alternative may pass); then
    a REJECT asks for the OK; otherwise open the card. None when the card cannot
    be loaded the way the order path loads it."""
    if mode == "stocks":
        return _hint("not_phone", None, HINT_NOT_PHONE)
    symbol = card.get("symbol")
    if mode != "options" or not isinstance(symbol, str) or not manual.SYMBOL.fullmatch(symbol):
        return None
    stored = manual.find_card(result, symbol)          # the card load_card would load
    if stored is None:
        return None
    loaded = _loaded({"origin": origin, "id": run_id, "symbol": symbol}, stored, result, finished_at)
    own = None
    try:
        select_contract(loaded, "auto", now=now)
    except PhoneOrderRefused as exc:
        if exc.code in _CARD_WIDE:
            return _hint("blocked", exc.code, f"blocked: {exc.message}")
        own = exc
    try:
        scan = scan_earnings(loaded, now=now)
    except PhoneOrderRefused as exc:                  # earnings_unverifiable
        return _hint("blocked", exc.code, f"blocked: {exc.message}")
    if scan["zone"] == "red":                         # run_gates' earnings_red message
        return _hint("blocked", "earnings_red", f"blocked: {scan['reason']}. No order or tracking.")
    if own is not None:
        return _hint("open_card", own.code,
                     f"own contract: {own.message.rstrip('.')}; open the card to check the other contracts")
    if stored.get("finalStatus") == "REJECT":
        return _hint("confirm", "reject_unconfirmed", HINT_REJECT)
    return _hint("open_card", None, HINT_OPEN)



# ── the live gates (MOBILE-P4, plan 3.5) ─────────────────────────────────────

@dataclass(frozen=True)
class LiveRoom:
    orders_left: int
    notional_left: Decimal          # today's, before this order
    fits: int                       # contracts that fit in it at the limit


def _money(amount: Decimal) -> float:
    """What is left, for the phone: whole cents, rounded down, never below 0."""
    return float(max(amount, Decimal(0)).quantize(Decimal("0.01"), rounding=ROUND_DOWN))


async def _live_gates(db: AsyncSession, *, order_type: str | None, confirm_live: bool,
                      limit: float | None, now: datetime | None = None) -> LiveRoom:
    """The refusals a live order adds to run_gates, in plan order. Reads the
    switch, the caps and today's use fresh; calls no broker."""
    if not live_trading.is_enabled("tradier_live"):
        raise PhoneOrderRefused("live_off", "Live orders from the phone are switched off.")
    try:
        broker_router.build_live_tradier_adapter()
    except Exception:
        raise PhoneOrderRefused("live_credentials", "Tradier live credentials are missing.") from None
    if order_type != "LMT":
        raise PhoneOrderRefused("live_market", "A live order must be a limit order.")
    if confirm_live is not True:
        raise PhoneOrderRefused("live_unconfirmed", "Confirm that this is a real-money order.")
    try:
        caps = live_trading.load_caps()
    except live_trading.LiveConfigInvalid:
        _log.warning("live order refused: the caps are unusable", exc_info=True)
        raise PhoneOrderRefused("live_config", "The live order limits could not be read.") from None
    used = await live_trading.used_today(db, _now(now))
    if used["orders"] >= caps.max_daily_orders:
        raise PhoneOrderRefused(
            "live_daily_count", f"The limit of {caps.max_daily_orders} live order(s) a day is reached.")
    left = caps.max_daily_notional - used["notional"]
    per_contract = Decimal(str(limit)) * 100
    fits = int(left // per_contract)
    if fits < 1:
        raise PhoneOrderRefused(
            "live_over_notional", f"Today's live limit has ${_money(left):,.2f} left; "
                                  f"one contract costs ${per_contract:,.2f}.")
    return LiveRoom(caps.max_daily_orders - used["orders"], left, fits)


async def live_state(db: AsyncSession, *, now: datetime | None = None) -> dict:
    """The switch and what today's caps leave, for the phone's banner and review
    screen. The three cap values are None when the caps are unusable."""
    state = {"enabled": live_trading.is_enabled("tradier_live"),
             "max_daily_orders": None, "orders_left": None, "notional_left": None}
    try:
        caps = live_trading.load_caps()
    except live_trading.LiveConfigInvalid:
        _log.warning("the live order caps are unusable", exc_info=True)
        return state
    used = await live_trading.used_today(db, _now(now))
    state.update(max_daily_orders=caps.max_daily_orders,
                 orders_left=max(caps.max_daily_orders - used["orders"], 0),
                 notional_left=_money(caps.max_daily_notional - used["notional"]))
    return state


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
    account: str                    # "paper" | "live"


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
# rec_ids whose confirm is running right now (status "sending").
sending: set[str] = set()


def reset_runtime_state() -> None:
    drafts.clear()
    method_results.clear()
    sending.clear()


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
                        confirm_reject: bool, credential_id: str, account: str = "paper",
                        confirm_live: bool = False) -> OrderDraft:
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
    live = None
    if account == "live":
        live = await _live_gates(db, order_type=kind, confirm_live=confirm_live, limit=limit)
    config = portfolio_risk._load_config()
    try:
        account_value = portfolio_risk.account_value(config)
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
            rec_id=rec_id, entry_date=date.today().isoformat(), portfolio_value=account_value)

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
    if live is not None:
        maximum = min(maximum, live.fits)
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

    warnings = _earnings_warnings(report.earnings)
    if report.loaded.card.get("finalStatus") == "REJECT":
        warnings.append("The scan rated this trade REJECT")
    if live is not None:
        warnings.append(_LIVE_WARNING)

    draft_id = secrets.token_urlsafe(24)
    expires_at = _now() + DRAFT_TTL
    review = {
        "draft_id": draft_id, "rec_id": rec_id, "expires_at": expires_at.isoformat(),
        "action": action, "account": account,
        "broker": LIVE_BROKER_LABEL if live is not None else BROKER_LABEL if order else None,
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
    if live is not None:
        review["live_caps"] = {"orders_left": live.orders_left, "notional_left": _money(live.notional_left)}
    draft = OrderDraft(
        draft_id=draft_id, rec_id=rec_id, credential_id=credential_id, ref=ref, contract=choice,
        action=action, order_type=kind, limit_price=limit, quantity=final, symbol=card["symbol"],
        option_symbol=report.contract.option_symbol, confirm_reject=confirm_reject, card=card,
        body=body, fingerprint=resolved.fingerprint, review=review, expires_at=expires_at,
        account=account,
    )
    drafts.put(draft_id, draft)
    return draft


# ── confirm (plan 3.6) ───────────────────────────────────────────────────────

def attempt_id_for(rec_id: str) -> str:
    return f"phone-{rec_id}"


# frontend/lib/directOrder.ts:70-116, ported. A row is deleted ONLY when the
# failure provably happened before the broker received the order.
_TERMINAL_KEEP = frozenset(
    {"inactive", "error", "canceled", "cancelled", "expired", "removed", "partially removed"})
_UNUSABLE_ORDER_IDS = frozenset({"", "unknown", "none", "null"})


def classify_failure(status: int, detail: str) -> tuple[str, str, str | None]:
    """("delete" | "keep", why, None) for an error answer of the order send."""
    pre_submit = (
        status == 422
        or (status == 503 and detail.startswith("Broker credentials unavailable"))
        or (status == 400 and detail.startswith(("live trading via", "Unknown broker")))
        # A PREFIX match: other adapters echo broker text into their 502s.
        or (status == 502 and detail.startswith("IBKR did not place the order:"))
    )
    return ("delete" if pre_submit else "keep"), detail, None


def classify_reply(body) -> tuple[str, str | None, str | None]:
    """("placed" | "delete" | "keep", why, order id) for a 200 answer."""
    reply = body if isinstance(body, dict) else {}
    raw = reply.get("status")
    raw = "" if raw is None else str(raw)
    status = raw.strip().lower().removeprefix("orderstatus.")
    given = reply.get("order_id")
    order_id = given.strip() if isinstance(given, str) else ""
    usable = None if order_id.lower() in _UNUSABLE_ORDER_IDS else order_id
    if status == "rejected":
        return "delete", f"broker status {raw}", None
    if status in _TERMINAL_KEEP:
        return "keep", f"broker status {raw}", usable
    if usable is None:
        return "keep", "broker reply had no usable order ID" + (f" (status {raw})" if raw else ""), None
    return "placed", None, usable


def _confirm_answer(draft: OrderDraft, result: str, quantity: int, *, order_id: str | None = None,
                    reason: str | None = None) -> dict:
    return {
        "result": result, "rec_id": draft.rec_id, "action": draft.action,
        "contract": draft.option_symbol, "quantity": quantity, "order_type": draft.order_type,
        "limit_price": draft.limit_price, "order_id": order_id, "reason": reason,
    }


_UNCONFIRMED = "The outcome could not be confirmed."


async def confirm_order(db: AsyncSession, draft_id: str, assertion: dict, credential_id: str, *,
                        rp_id: str, origin: str, source: str) -> dict:
    """Spend the draft, verify the passkey, run the gates again, save the row and
    (for an order) send it. The draft is single use: whatever happens after it is
    consumed, a failed passkey included, it can never send a second order."""
    try:
        mobile_auth.step_up_limiter.check(source)
    except mobile_auth.MobileAuthError as exc:
        raise PhoneOrderRefused("too_many_attempts", exc.detail, exc.status_code) from None
    gone = PhoneOrderRefused(
        "draft_gone", "This review has expired or was already used. Review the order again.", 409)
    pending = drafts.get(draft_id)
    if pending is None or pending.credential_id != credential_id:
        raise gone
    # Set BEFORE the draft is consumed (no await in between), so the status read
    # never finds neither of the two while an order can still be sent.
    sending.add(pending.rec_id)
    try:
        draft = drafts.consume(draft_id, credential_id)
        if draft is None:
            raise gone
        try:
            await mobile_auth.finish_step_up(
                db, assertion, credential_id, draft.draft_id, rp_id=rp_id, origin=origin)
        except mobile_auth.StepUpError as exc:
            mobile_auth.step_up_limiter.fail(source)
            raise PhoneOrderRefused(exc.code, exc.detail, exc.status_code) from None
        if draft.account == "live":
            # Until #1183 builds the live send: _send only knows the paper broker.
            return _confirm_answer(
                draft, "not_sent", draft.quantity,
                reason="Live orders cannot be confirmed yet. Nothing was saved or sent.")
        await run_gates(db, draft.ref, draft.contract, confirm_reject=draft.confirm_reject,
                        planned_card=draft.card)
        quantity = await _save_row(db, draft)
        if quantity is None:
            return _confirm_answer(draft, "unknown", draft.quantity, reason=_UNCONFIRMED)
        if draft.action == "track":
            return _confirm_answer(draft, "tracked", quantity)
        try:
            return await _send(db, draft, quantity)
        except Exception:
            # The row is saved: this is never "not sent".
            _log.exception("phone order %s: unhandled error after the row was saved", draft.rec_id)
            return _confirm_answer(draft, "unknown", quantity, reason=_UNCONFIRMED)
    finally:
        sending.discard(pending.rec_id)


async def _save_row(db: AsyncSession, draft: OrderDraft) -> int | None:
    """The saved quantity. None when the writer failed in a way that may have
    left the row behind."""
    await db.rollback()
    try:
        outcome = await position_writer.create_position(
            PortfolioPositionCreate(**draft.body), db,
            quote_fetcher=fetch_contract_quote_async, price_fetcher=fetch_price_async,
            review_fingerprint=draft.fingerprint)
    except position_writer.ReviewRequired:
        raise PhoneOrderRefused(
            "review_changed", "The values changed since you reviewed them. Nothing was saved or sent. "
                              "Review the order again.", 412) from None
    except HTTPException as exc:
        if exc.status_code == 409:
            raise PhoneOrderRefused("duplicate_contract", str(exc.detail), 409) from None
        if exc.status_code == 422:
            raise PhoneOrderRefused("over_limit", str(exc.detail)) from None
        raise
    except Exception:
        try:
            await db.rollback()
            saved = await _saved_row(db, draft.rec_id) is not None
        except Exception:
            saved = True
        if not saved:
            raise
        _log.exception("phone order %s: the writer failed after saving", draft.rec_id)
        return None
    quantity = int(outcome.position.qty)
    # As POST /api/portfolio does after the create; never fatal.
    try:
        await log_approval(draft.rec_id, draft.body["tradeCardSnapshot"], db)
    except Exception:
        _log.error("log_approval failed for %s", draft.rec_id, exc_info=True)
    return quantity


async def _send(db: AsyncSession, draft: OrderDraft, quantity: int) -> dict:
    from app.routers import broker, portfolio

    request = broker.OptionOrderRequest(
        broker="tradier_paper", action="BUY", effect="OPEN", quantity=quantity,
        order_type=draft.order_type, limit_price=draft.limit_price if draft.order_type == "LMT" else None,
        tif="DAY", symbol=draft.symbol, option_symbol=draft.option_symbol,
        attempt_id=attempt_id_for(draft.rec_id), saved_rec_id=draft.rec_id)
    order = BrokerOrder(
        symbol=request.symbol, action=request.action, effect=request.effect, quantity=request.quantity,
        order_type=request.order_type, limit_price=request.limit_price, tif=request.tif,
        conid=request.conid, sec_type="OPT", option_symbol=request.option_symbol)
    await db.rollback()             # the durable attempt opens its own transactions
    try:
        reply = await broker._submit("option", request, order, db)
    except HTTPException as exc:
        verdict, why, order_id = classify_failure(exc.status_code, str(exc.detail))
    else:
        if isinstance(reply, JSONResponse):
            detail = json.loads(reply.body).get("detail")
            verdict, why, order_id = classify_failure(reply.status_code, str(detail or ""))
        else:
            verdict, why, order_id = classify_reply(reply)
    if verdict == "placed":
        return _confirm_answer(draft, "sent", quantity, order_id=order_id)
    if verdict == "keep":
        return _confirm_answer(draft, "unknown", quantity, order_id=order_id, reason=why)
    await db.rollback()
    try:
        await portfolio.delete_position(draft.rec_id, db)
    except HTTPException as exc:
        if exc.status_code != 404:          # already removed on the PC
            raise
    return _confirm_answer(draft, "not_sent", quantity, reason=why)


# ── status, list, cancel and reconcile (plan 3.7) ────────────────────────────

# Tradier's order status words. Anything else is "unreadable", never terminal.
_BROKER_STATUS = {
    "open": "working", "pending": "working", "partially_filled": "partially_filled",
    "filled": "filled", "canceled": "canceled", "rejected": "rejected", "expired": "expired",
}
_ENDED = frozenset({"canceled", "rejected", "expired"})
_LIST_WINDOW = timedelta(days=7)
_BOOK_MESSAGES = {
    "removed": "Nothing was filled. The position was removed from your Portfolio.",
    "reduced": "Partly filled. The Portfolio position now holds the filled quantity.",
    "released": "Your Portfolio already matches this order.",
    "left_alone": "The position was changed on the PC, so it was left as it is and nothing was "
                  "released. Check it there.",
    "unchanged": None,
}


async def _saved_row(db: AsyncSession, rec_id: str) -> PortfolioPositionModel | None:
    return (await db.execute(select(PortfolioPositionModel).where(
        PortfolioPositionModel.rec_id == rec_id))).scalar_one_or_none()


def _limit_number(payload: dict) -> float | None:
    return None if payload.get("limit") is None else float(payload["limit"])


def _broker_adapter():
    from app.routers import broker

    return broker.build_router_from_credentials().resolve("tradier_paper")


async def _read_order(db: AsyncSession, rec_id: str) -> tuple[dict, str | None]:
    """(status answer, broker order id). The id is set only when the broker was
    asked, i.e. there is an order that can be cancelled or reconciled. Writes
    nothing."""
    answer = {"rec_id": rec_id, "status": "sending", "contract": None, "quantity": None,
              "order_type": None, "limit_price": None, "filled_quantity": None, "avg_fill_price": None}
    # Rules 1 and 2: never report "no order" while one can still be sent.
    if rec_id in sending or drafts.holds_rec(rec_id):
        return answer, None
    await db.rollback()             # a fresh read
    attempt = await db.get(BrokerAttempt, attempt_id_for(rec_id), populate_existing=True)
    if attempt is None:
        row = await _saved_row(db, rec_id)
        if row is None:
            answer["status"] = "not_sent"                                   # rule 6
        else:
            answer.update(status="unknown" if row.prepared_order else "tracked",    # rules 4, 5
                          contract=row.contract, quantity=row.qty)
        await db.rollback()
        return answer, None
    payload = json.loads(attempt.payload_canonical)                         # rule 3
    state, order_id = attempt.state, str(attempt.broker_order_id or "").strip()
    await db.rollback()             # no transaction is held across the broker call
    answer.update(contract=payload["instrument"], quantity=payload["quantity"],
                  order_type=payload["order_type"], limit_price=_limit_number(payload))
    if state == "proven-not-submitted":
        answer["status"] = "not_sent"
        return answer, None
    if state not in ("submitted", "filled") or order_id.lower() in _UNUSABLE_ORDER_IDS:
        answer["status"] = "unknown"
        return answer, None
    answer["status"] = "unreadable"
    try:
        found = await asyncio.to_thread(lambda: _broker_adapter().get_order(order_id))
        status = _BROKER_STATUS.get(str(found["status"]).strip().lower())
        filled = float(found["exec_quantity"])
        price = _positive(found.get("avg_fill_price"))
    except Exception:
        _log.warning("phone order %s: the broker status could not be read", rec_id, exc_info=True)
        return answer, order_id
    # Tradier sends quantities as decimals: only a whole number is usable.
    if status is not None and filled.is_integer():
        answer.update(status=status, filled_quantity=int(filled), avg_fill_price=price)
    return answer, order_id


async def order_status(db: AsyncSession, rec_id: str) -> dict:
    return (await _read_order(db, rec_id))[0]


async def list_orders(db: AsyncSession, *, now: datetime | None = None) -> list[dict]:
    """The phone's orders of the last 7 days, newest first. No broker calls."""
    attempts = (await db.execute(
        select(BrokerAttempt)
        .where(BrokerAttempt.id.like("phone-REC-%"),
               BrokerAttempt.created_at >= _now(now) - _LIST_WINDOW)
        .order_by(BrokerAttempt.created_at.desc(), BrokerAttempt.id))).scalars().all()
    out = []
    for attempt in attempts:
        payload = json.loads(attempt.payload_canonical)
        created = attempt.created_at
        if created.tzinfo is None:          # SQLite hands UTC columns back naive
            created = created.replace(tzinfo=timezone.utc)
        out.append({
            "rec_id": attempt.id.removeprefix("phone-"), "label": _label(payload["instrument"]),
            "quantity": payload["quantity"], "order_type": payload["order_type"],
            "limit_price": _limit_number(payload), "created_at": created.isoformat(),
        })
    return out


def _label(instrument: str) -> str:
    """frontend/types/domain.ts contractLabel: "AAPL 190C 05/16/26"."""
    parts = instrument.split("|")
    if len(parts) != 4 or len(parts[2].split("-")) != 3:
        return instrument
    symbol, strike, expiry, right = parts
    year, month, day = expiry.split("-")
    return f"{symbol} {strike}{right} {month}/{day}/{year[2:]}"


async def _apply_books(db: AsyncSession, rec_id: str, ordered: int, filled: int,
                       price: float | None) -> str:
    """The row change and the hold delete, in ONE transaction under the exposure
    lock. `filled` is the broker's proof that the order ended with that many."""
    attempt_id = attempt_id_for(rec_id)
    await restart_read(db)
    try:
        await lock_exposure(db)
        db.expire_all()
        row = await _saved_row(db, rec_id)
        linked = row is not None and row.order_attempt_id == attempt_id and row.qty == ordered
        if row is None or (filled > 0 and not linked and row.qty == filled):
            done = "released"
        elif not linked:
            await db.rollback()
            return "left_alone"
        elif filled == 0:
            # As the delete route does: the approval record goes with the row.
            await db.execute(delete(AuditEventModel).where(AuditEventModel.rec_id == rec_id))
            await db.delete(row)
            done = "removed"
        else:
            from app.routers.portfolio import _cap_rungs_to_qty

            row.qty = filled
            if price is not None:
                row.entry_price = price
            row.targets = _cap_rungs_to_qty(row.targets, filled)
            done = "reduced"
        await db.execute(delete(ExposureHold).where(ExposureHold.attempt_id == attempt_id))
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return done


async def reconcile_order(db: AsyncSession, rec_id: str) -> dict:
    """Re-read the order and apply the books. Acts only on an order the broker
    says has ended with less than the ordered quantity filled; running it twice
    is harmless."""
    answer, order_id = await _read_order(db, rec_id)
    done = "unchanged"
    filled, ordered = answer["filled_quantity"], answer["quantity"]
    if order_id is not None and answer["status"] in _ENDED and 0 <= filled < ordered:
        done = await _apply_books(db, rec_id, ordered, filled, answer["avg_fill_price"])
        if filled == 0 and done != "left_alone":
            # On EVERY run that gets here, so a run that failed after the commit
            # above is repaired by the next one.
            await _release_daily(rec_id)
    return {**answer, "books": done, "message": _BOOK_MESSAGES[done]}


async def _release_daily(rec_id: str) -> None:
    failed = PhoneOrderRefused(
        "release_failed", "The position was updated, but today's risk budget could not be released. "
                          "Try again.", 503)
    try:
        await daily_risk.resolve(
            attempt_id_for(rec_id), definitely_not_submitted=True, outcome="canceled-unfilled")
    except daily_risk.DailyRiskError as exc:
        if "not reserved" not in str(exc):
            _log.exception("daily risk release failed for %s", rec_id)
            raise failed from None
    except Exception:
        _log.exception("daily risk release failed for %s", rec_id)
        raise failed from None


async def cancel_order(db: AsyncSession, rec_id: str) -> dict:
    """Ask the broker to cancel, then reconcile. An order that has not ended yet
    answers "cancel_requested" and nothing changes."""
    answer, order_id = await _read_order(db, rec_id)
    if order_id is None:
        return {**answer, "books": "unchanged", "message": None}
    acknowledged = True
    try:
        await asyncio.to_thread(lambda: _broker_adapter().cancel_order(order_id))
    except Exception:
        _log.warning("phone order %s: the cancel request failed", rec_id, exc_info=True)
        acknowledged = False
    result = await reconcile_order(db, rec_id)
    if result["status"] in _ENDED or result["status"] == "filled":
        return result
    if not acknowledged:
        raise PhoneOrderRefused(
            "cancel_failed", "The broker did not accept the cancel request. Check the order status "
                             "and try again.", 502)
    return {**result, "status": "cancel_requested"}
