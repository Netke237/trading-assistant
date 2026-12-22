"""Stamp a synthetic typed result as a POST-check run (#936 restore): the stamp
plus an all-clear `contractIdentity` shaped like each card."""
from __future__ import annotations

from app.schemas import AlternativeIdentity, ContractIdentity, ScanResult


def clean_identity(card) -> ContractIdentity:
    return ContractIdentity(
        primary=None, legs=[None] * len(card.legs or []),
        alternatives=[AlternativeIdentity(summary=None, legs=[None] * len(a.legs or []))
                      for a in card.alternatives or []])


def stamped(result: ScanResult) -> ScanResult:
    result.identity_checked = True
    for card in result.candidates:
        card.contractIdentity = clean_identity(card)
    return result
