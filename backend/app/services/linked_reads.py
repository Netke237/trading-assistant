"""Linked reads (#936): the phone job and scheduled copies of an Options result,
checked against the saved scan report of the same run.

A phone job (`scan_jobs.result_json`) and a scheduled run
(`scheduled_scan_runs.result_json`) each hold a copy of an Options result whose
report envelope also lives in `scan_reports`, linked by the result's top-level
`report_run_id` / `report_generation` / `report_persistence == "saved"`.
`check` is the ONE function every phone reader of those two origins uses (the
card routes, the job and scheduled lists with their order hints, and
`phone_order._load_result`), so the card the phone shows and the card the order
path loads are the same. The manual origin has no stored sibling and is not
checked.

Read-only: it compares the ORIGINAL stored bytes of both copies with
`option_identity.read_linked_option_identity` and works on a private deep copy
of the trusted result. It never writes a row.

* Unlinked (no `report_run_id`, or `report_persistence` is not "saved"): no
  cross-copy evidence; the copy reads exactly as before.
* Linked, report row gone (pruned by a newer completed Options scan, or never
  written): contracts are still shown, but the copy carries
  `IDENTITY_UNVERIFIED: True`; `phone_order.order_hint` blocks and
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

"Blanked" means the identity values and every figure computed for that contract
are removed and `<key>_unavailable: true` is set, which the phone card shows as
a dash and which makes `phone_order.select_contract` refuse with `no_contract`
(it reads `strike` / `expiry` / `right` directly). Stock-level fields stay.
"""
from __future__ import annotations

import copy

from sqlalchemy.ext.asyncio import AsyncSession

from app.data.option_identity import read_linked_option_identity
from app.services import scan_job_store, scan_reports
from app.services import scheduled_run_view as run_view

# A private marker on the checked copy, read by phone_order (order_hint, load_card).
IDENTITY_UNVERIFIED = "identity_unverified"

# The identity values and contract-derived figures removed from a disputed slot.
# Every option-contract number `phone_trade_card.options_card_view` or
# `scheduled_run_view.compact_candidate` renders should be here;
# test_a_disputed_slot_renders_no_option_contract_figure renders a fully populated
# disputed candidate and fails on any option-contract number that survives.
PRIMARY_FIGURES = ("contract", "contractScore", "rrRatio", "netDebitCredit", "maxProfit", "maxLoss",
                   "breakeven", "stopCostPct")
DETAIL_FIELDS = ("strike", "expiry", "right", "mid", "bid", "ask", "spread", "delta", "gamma", "theta",
                 "vega", "iv", "ivRank", "ivPercentile", "dte", "openInterest", "volume")
ENTRY_FIGURES = ("limit", "maxFill")
EXIT_FIGURES = ("premiumStop",)
TARGET_FIGURES = ("estimatedOptionPrice",)
ALTERNATIVE_FIELDS = ("strike", "expiry", "right", "dte", "mid", "bid", "ask", "spread", "delta", "gamma",
                      "theta", "vega", "iv", "ivRank", "ivPercentile", "score", "rrRatio", "openInterest",
                      "volume")
LEG_FIELDS = ("strike", "expiry", "right", "qty", "action", "bid", "ask", "mid", "delta")
# Whole blocks describing the contract (its score breakdown and explanation text).
CONTRACT_BLOCKS = ("contractBreakdown", "contractExplanation")


def identity_unverified(result) -> bool:
    return isinstance(result, dict) and result.get(IDENTITY_UNVERIFIED) is True


def _blank(record, keys) -> None:
    if not isinstance(record, dict):
        return
    for key in keys:
        record.pop(key, None)
        record[key + "_unavailable"] = True


def _rows(record, key) -> list:
    rows = record.get(key) if isinstance(record, dict) else None
    return rows if isinstance(rows, list) else []


def _blank_legs(record) -> None:
    for leg in _rows(record, "legs"):
        _blank(leg, LEG_FIELDS)


def _blank_primary(card: dict) -> None:
    _blank(card, PRIMARY_FIGURES + CONTRACT_BLOCKS)
    _blank(card.get("contractDetails"), DETAIL_FIELDS)
    _blank(card.get("entry"), ENTRY_FIGURES)
    exit_block = card.get("exit")
    _blank(exit_block, EXIT_FIGURES)
    for target in _rows(exit_block, "targets"):
        _blank(target, TARGET_FIGURES)


def _blank_alternative(alt) -> None:
    if isinstance(alt, dict):
        _blank(alt, ALTERNATIVE_FIELDS + CONTRACT_BLOCKS)
        _blank_legs(alt)


def _blank_everything(card: dict) -> None:
    _blank_primary(card)
    _blank_legs(card)
    for alt in _rows(card, "alternatives"):
        _blank_alternative(alt)


def _disputed(verdict) -> bool:
    """The verdict carries any reason: the slot cannot be trusted."""
    return verdict is not None and verdict.reason is not None


def _apply(result: dict, verdict) -> None:
    """Blank the disputed slots of `result` (a private copy) per the linked verdict."""
    cards = _rows(result, "candidates")
    if verdict.reason is not None:
        for card in cards:
            if isinstance(card, dict):
                _blank_everything(card)
        return
    for row in verdict.candidates:
        card = cards[row.index] if row.index < len(cards) else None
        if not isinstance(card, dict):
            continue
        structure = _disputed(row.spread)
        if structure or _disputed(row.selected):
            _blank_primary(card)
        if structure:
            _blank_legs(card)                   # every leg of this copy; spreadType stays
        alts = _rows(card, "alternatives")
        if row.alternatives_reason is not None:
            for alt in alts:
                _blank_alternative(alt)
            continue
        for slot in row.alternatives:
            if (_disputed(slot) or _disputed(slot.spread)) and slot.index < len(alts):
                _blank_alternative(alts[slot.index])   # at its own position


def _whole_refusal(result: dict) -> dict:
    for card in _rows(result, "candidates"):
        if isinstance(card, dict):
            _blank_everything(card)
    return result


async def check(db: AsyncSession, source, trusted: dict | None, mode: str) -> dict | None:
    """The trusted result of a phone job or scheduled run as the phone may read it.

    `source` is the ORIGINAL stored result text that `trusted` was parsed from.
    Returns a private copy (never `trusted` itself), or None when `trusted` is
    None. Only Options results are checked; anything else is copied unchanged."""
    if trusted is None:
        return None
    result = copy.deepcopy(trusted)
    result.pop(IDENTITY_UNVERIFIED, None)
    if mode != "options":
        return result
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
        result[IDENTITY_UNVERIFIED] = True              # report replaced: shown, never ordered
        return result
    if not isinstance(source, (str, bytes)):
        return _whole_refusal(result)
    generation = result.get("report_generation")
    verdict = read_linked_option_identity(source, envelope, run_id=run_id,
                                          generation=generation if type(generation) is int else 0)
    _apply(result, verdict)
    return result


async def checked_job(db: AsyncSession, job: dict) -> dict | None:
    """A phone job's trusted result after `check`, or None when it is not trusted.
    The job routes and the order path (`phone_order._load_result`) both use it."""
    trusted = run_view.trusted_parsed(job.get("result"), job["mode"])
    if trusted is None:
        return None
    return await check(db, await scan_job_store.get_result_json(db, job["id"]), trusted, job["mode"])
