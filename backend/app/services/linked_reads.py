"""Linked reads (#936): the phone job and scheduled copies of an Options result,
checked against the saved scan report of the same run.

A phone job (`scan_jobs.result_json`) and a scheduled run
(`scheduled_scan_runs.result_json`) each hold a copy of an Options result whose
report envelope also lives in `scan_reports`, linked by the result's top-level
`report_run_id` / `report_generation` / `report_persistence == "saved"`.
`check` is the ONE function every phone reader of those two origins uses (the
card routes, the job and scheduled lists with their order hints, and
`phone_order._load_result`), so the card the phone shows and the card the order
path loads are the same. The manual origin has no stored sibling: it is checked
from the held result's own stamp (`manual_run_view.manual_view`).

Read-only: it compares the ORIGINAL stored bytes of both copies with
`option_identity.read_linked_option_identity` and works on a private deep copy
of the trusted result. It never writes a row.

* First, every slot the copy itself flags as refused by the producer is blanked,
  whether or not a report is compared with it below.
* Unlinked (no `report_run_id`, or `report_persistence` is not "saved"): no
  cross-copy evidence; nothing more is blanked.
* Linked, report row gone (pruned by a newer completed Options scan, or never
  written): contracts are still shown, but the copy carries
  `IDENTITY_UNVERIFIED: True` with cause "replaced"; `phone_order.order_hint` blocks and
  `phone_order.load_card` refuses with `identity_unverified` (Kenneth
  2026-12-21: "Block them").
* Linked, report present: a whole-result refusal blanks every candidate's
  contracts; otherwise each slot whose verdict carries ANY reason (a cross-copy
  `conflict`, or `malformed` / `flagged` / `missing` / `unsupported` that both
  copies share) is blanked at its own position (no compaction). A spread
  (structure) reason blanks the primary and every leg of the loaded copy and
  never touches `spreadType`, so the `spread_card` gate still refuses it. An
  alternative's own reason, or its own spread's, blanks that alternative; the
  `alternatives_reason` of a candidate blanks all its alternatives.
* The report read fails: fail closed, as a whole-result refusal.

On top of that, the producer's stamp: an Options copy without
`identity_checked: true` was saved before contracts were checked. It goes through
the rules above like any other, then is also marked `IDENTITY_UNVERIFIED` with
cause "unchecked" (which wins over "replaced"). The stamp only adds a block.

"Blanked" means the identity values and every figure computed for that contract
are removed and `<key>_unavailable: true` is set, which the phone card shows as
a dash and which makes `phone_order.select_contract` refuse with `no_contract`
(it reads `strike` / `expiry` / `right` directly). Stock-level fields stay, and
so do the option's quoted price (`mid`, `bid`, `ask`) and `dte` (Kenneth
2026-12-22, decision 2: "Mid, bid, ask + DTE").

A blanked slot also carries a plain reason (`contractBlockedReason` on the card,
`blockedReason` on an alternative; `blocked_reason`) naming the part that
conflicted when known: from this read's verdict, else from the parts the
producer saved in the trusted copy. It only describes. A stored copy can never
pre-set it.
"""
from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.data.option_identity import PARTS, ordered_parts, read_linked_option_identity
from app.services import scan_job_store, scan_reports
from app.services import scheduled_run_view as run_view

# Private markers on the checked copy, read by phone_order (order_hint, load_card).
IDENTITY_UNVERIFIED = "identity_unverified"
IDENTITY_UNVERIFIED_CAUSE = "identity_unverified_cause"
CAUSE_REPLACED = "replaced"             # the saved report was replaced by a newer scan
CAUSE_UNCHECKED = "unchecked"           # saved before contracts were checked

# The identity values and contract-derived figures removed from a disputed slot.
# Every option-contract number `phone_trade_card.options_card_view` or
# `scheduled_run_view.compact_candidate` renders should be here, except the
# quoted price (`mid`, `bid`, `ask`) and `dte`, which stay as stored (decision 2,
# "Mid, bid, ask + DTE"). test_a_disputed_slot_renders_no_option_contract_figure
# renders a fully populated disputed candidate and fails on any other one.
PRIMARY_FIGURES = ("contract", "contractScore", "rrRatio", "netDebitCredit", "maxProfit", "maxLoss",
                   "breakeven", "stopCostPct")
DETAIL_FIELDS = ("strike", "expiry", "right", "spread", "delta", "gamma", "theta", "vega", "iv",
                 "ivRank", "ivPercentile", "openInterest", "volume")
ENTRY_FIGURES = ("limit", "maxFill")
EXIT_FIGURES = ("premiumStop", "stockStopLoss", "stockStopLossAt")
TARGET_FIGURES = ("estimatedOptionPrice",)
ALTERNATIVE_FIELDS = ("strike", "expiry", "right", "spread", "delta", "gamma", "theta", "vega", "iv",
                      "ivRank", "ivPercentile", "score", "rrRatio", "openInterest", "volume")
LEG_FIELDS = ("strike", "expiry", "right", "qty", "action", "delta")
# Whole blocks describing the contract (its score breakdown and explanation text).
CONTRACT_BLOCKS = ("contractBreakdown", "contractExplanation")


_PART_WORDS = {"symbol": "symbol", "strike": "strike", "expiry": "expiry", "right": "call/put"}


def blocked_reason(parts) -> str:
    """Why a slot is blocked, in words. It names parts, never a value."""
    words = [_PART_WORDS[part] for part in ordered_parts(parts)]
    if words:
        named = words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"
        what = f"{named} did not match its other saved details"
    else:
        what = "saved details could not be checked"
    return f"This contract's {what}, so it cannot be quoted, tracked or ordered. Run a new scan."


def known_parts(value) -> tuple:
    """A saved parts list, or () when it is anything but known part words."""
    if isinstance(value, list) and all(isinstance(v, str) and v in PARTS for v in value):
        return ordered_parts(value)
    return ()


def strip_stored_block_markers(card: dict) -> tuple[tuple, list[tuple]]:
    """Drop every reason and part marker a stored card carries, so it can never
    pre-set one; return the saved parts (primary, per alternative position)."""
    card.pop("contractBlockedReason", None)
    primary = known_parts(card.pop("contractIdentityParts", None))
    alternatives = []
    for alt in _rows(card, "alternatives"):
        parts = ()
        if isinstance(alt, dict):
            alt.pop("blockedReason", None)
            parts = known_parts(alt.pop("identityParts", None))
        alternatives.append(parts)
    return primary, alternatives


def _flagged(record, *keys) -> bool:
    return isinstance(record, dict) and any(record.get(k + "_unavailable") is True for k in keys)


def _refused_legs(record) -> bool:
    """A leg the saved copy flags, or one it could not keep at all (`{}`)."""
    return any(leg == {} or _flagged(leg, *LEG_FIELDS) for leg in _rows(record, "legs"))


def blank_producer_refused(card: dict, saved: tuple[tuple, list[tuple]]) -> None:
    """Blank every slot the saved copy itself already flags as refused by the
    producer (`scan_report_lifecycle`), whether or not a report is compared
    with it. `saved` is the card's `strip_stored_block_markers`. A flagged leg
    of the card is a refused spread: primary and every leg."""
    saved_primary, saved_alternatives = saved
    identity = ("strike", "expiry", "right")
    spread = _refused_legs(card)
    alternatives = {
        i: saved_alternatives[i] for i, alt in enumerate(_rows(card, "alternatives"))
        if alt == {} or _flagged(alt, *identity) or _refused_legs(alt)}
    primary = (_flagged(card, "contract", "contractDetails")
               or _flagged(card.get("contractDetails"), *identity))
    blank_refused_slots(card, primary=primary, spread=spread, alternatives=alternatives,
                        primary_parts=saved_primary)


def identity_unverified(result) -> bool:
    return isinstance(result, dict) and result.get(IDENTITY_UNVERIFIED) is True


def clear_markers(result: dict) -> None:
    """Drop both private markers, so a stored copy can never pre-set them."""
    result.pop(IDENTITY_UNVERIFIED, None)
    result.pop(IDENTITY_UNVERIFIED_CAUSE, None)


def mark_unverified(result: dict, cause: Literal["replaced", "unchecked"]) -> None:
    result[IDENTITY_UNVERIFIED] = True
    result[IDENTITY_UNVERIFIED_CAUSE] = cause


def _blank(record, keys) -> None:
    if not isinstance(record, dict):
        return
    for key in keys:
        record.pop(key, None)
        record[key + "_unavailable"] = True


def _rows(record, key) -> list:
    rows = record.get(key) if isinstance(record, dict) else None
    return rows if isinstance(rows, list) else []


def blank_legs(record) -> None:
    for leg in _rows(record, "legs"):
        _blank(leg, LEG_FIELDS)


def blank_primary(card: dict, parts=()) -> None:
    card["contractBlockedReason"] = blocked_reason(parts)
    _blank(card, PRIMARY_FIGURES + CONTRACT_BLOCKS)
    _blank(card.get("contractDetails"), DETAIL_FIELDS)
    _blank(card.get("entry"), ENTRY_FIGURES)
    exit_block = card.get("exit")
    _blank(exit_block, EXIT_FIGURES)
    for target in _rows(exit_block, "targets"):
        _blank(target, TARGET_FIGURES)


def blank_alternative(alt, parts=()) -> None:
    if isinstance(alt, dict):
        alt["blockedReason"] = blocked_reason(parts)
        _blank(alt, ALTERNATIVE_FIELDS + CONTRACT_BLOCKS)
        blank_legs(alt)


def blank_everything(card: dict) -> None:
    blank_primary(card)
    blank_legs(card)
    for alt in _rows(card, "alternatives"):
        blank_alternative(alt)


def blank_refused_slots(card: dict, *, primary: bool, spread: bool, alternatives: Mapping[int, tuple],
                        primary_parts=()) -> None:
    """Blank a card's refused slots, each at its own position (no compaction).
    A refused spread takes the primary and every leg; `spreadType` stays.
    `alternatives` maps each refused position to its conflicting parts."""
    if primary or spread:
        blank_primary(card, primary_parts)
    if spread:
        blank_legs(card)
    rows = _rows(card, "alternatives")
    for index, parts in alternatives.items():
        if index < len(rows):
            blank_alternative(rows[index], parts)


def _disputed(verdict) -> bool:
    """The verdict carries any reason: the slot cannot be trusted."""
    return verdict is not None and verdict.reason is not None


def _slot_parts(*verdicts) -> tuple:
    return ordered_parts(*(v.parts for v in verdicts if v is not None))


def _apply(result: dict, verdict, saved: list) -> None:
    """Blank the disputed slots of `result` (a private copy) per the linked verdict.
    `saved` holds each card's `strip_stored_block_markers`, used when the verdict names no part."""
    cards = _rows(result, "candidates")
    if verdict.reason is not None:
        for card in cards:
            if isinstance(card, dict):
                blank_everything(card)
        return
    for row in verdict.candidates:
        card = cards[row.index] if row.index < len(cards) else None
        if not isinstance(card, dict):
            continue
        saved_primary, saved_alternatives = saved[row.index]

        def saved_alternative(index):
            return saved_alternatives[index] if index < len(saved_alternatives) else ()

        if row.alternatives_reason is not None:
            refused = {i: saved_alternative(i) for i in range(len(_rows(card, "alternatives")))}
        else:
            refused = {slot.index: _slot_parts(slot, slot.spread) or saved_alternative(slot.index)
                       for slot in row.alternatives if _disputed(slot) or _disputed(slot.spread)}
        blank_refused_slots(card, primary=_disputed(row.selected), spread=_disputed(row.spread),
                            alternatives=refused,
                            primary_parts=_slot_parts(row.selected, row.spread) or saved_primary)


def _whole_refusal(result: dict) -> dict:
    for card in _rows(result, "candidates"):
        if isinstance(card, dict):
            blank_everything(card)
    return result


async def _compare_with_report(db: AsyncSession, source, result: dict, saved: list) -> dict:
    """`result` (a private Options copy) blanked or marked per its saved report."""
    run_id = result.get("report_run_id")
    if run_id is None or result.get("report_persistence") != "saved":
        return result                                   # unlinked: no cross-copy evidence
    if not isinstance(run_id, str) or not run_id:
        return _whole_refusal(result)
    try:
        envelope = await scan_reports.get_envelope_json(db, run_id)
    except scan_reports.ScanReportStorageError:
        return _whole_refusal(result)                   # the check failed: fail closed
    if envelope is None:
        mark_unverified(result, CAUSE_REPLACED)         # report replaced: shown, never ordered
        return result
    if not isinstance(source, (str, bytes)):
        return _whole_refusal(result)
    generation = result.get("report_generation")
    verdict = read_linked_option_identity(source, envelope, run_id=run_id,
                                          generation=generation if type(generation) is int else 0)
    _apply(result, verdict, saved)
    return result


async def check(db: AsyncSession, source, trusted: dict | None, mode: str) -> dict | None:
    """The trusted result of a phone job or scheduled run as the phone may read it.

    `source` is the ORIGINAL stored result text that `trusted` was parsed from.
    Returns a private copy (never `trusted` itself), or None when `trusted` is
    None. Only Options results are checked; anything else is copied unchanged."""
    if trusted is None:
        return None
    result = copy.deepcopy(trusted)
    clear_markers(result)
    # One entry per card position, read before any decision.
    cards = _rows(result, "candidates")
    saved = [strip_stored_block_markers(card) if isinstance(card, dict) else ((), [])
             for card in cards]
    if mode != "options":
        return result
    for card, markers in zip(cards, saved):
        if isinstance(card, dict):
            blank_producer_refused(card, markers)       # compared below or not
    result = await _compare_with_report(db, source, result, saved)
    if result.get("identity_checked") is not True:
        mark_unverified(result, CAUSE_UNCHECKED)        # saved before the check
    return result


async def checked_job(db: AsyncSession, job: dict) -> dict | None:
    """A phone job's trusted result after `check`, or None when it is not trusted.
    The job routes and the order path (`phone_order._load_result`) both use it."""
    trusted = run_view.trusted_parsed(job.get("result"), job["mode"])
    if trusted is None:
        return None
    return await check(db, await scan_job_store.get_result_json(db, job["id"]), trusted, job["mode"])
