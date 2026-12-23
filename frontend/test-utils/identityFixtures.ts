/* #936 — synthetic contract-identity verdicts for tests. */
import type { ContractIdentity, TradeCardData } from '@/types/domain';

/** The verdict block of a card whose every contract was checked and is clear. */
export function clearIdentityFor(card: TradeCardData): ContractIdentity {
  return {
    primary: null,
    legs: (card.legs ?? []).map(() => null),
    alternatives: (card.alternatives ?? []).map((a) => ({
      summary: null, legs: (a.legs ?? []).map(() => null), summaryParts: [],
    })),
    primaryParts: [],
  };
}

export function checkedCard<T extends TradeCardData>(card: T): T {
  return { ...card, contractIdentity: clearIdentityFor(card) };
}

/** The card with its primary contract refused over `parts`. */
export function blockedCard<T extends TradeCardData>(card: T, parts: string[] = ['expiry']): T {
  return {
    ...card,
    contractIdentity: { ...clearIdentityFor(card), primary: 'conflict', primaryParts: parts },
  };
}

/** A scan result as the current producer saves it: stamped, every card clear. */
export function checkedScan<T extends { candidates: TradeCardData[] }>(result: T) {
  return { ...result, identity_checked: true, candidates: result.candidates.map(checkedCard) };
}
