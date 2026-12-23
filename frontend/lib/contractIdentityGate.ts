/**
 * #936 (ADR 0007) — the one reading of a contract's identity verdict on the
 * desktop screens. A conflicting or unverified contract is shown but refused
 * for quote, pin, track, order and auto-trade arming; it is never repaired.
 * Exits, closes, cancels, emergency controls, the risk monitor and already-armed
 * strategies do not read this.
 *
 * Screen-level only (Kenneth 2026-12-22, decision 6): the server does not
 * re-check a desktop order.
 *
 * Two readings:
 *  - `scanIdentityFor` judges the SCAN card's slots (primary, each alternative).
 *  - `cardIdentityGate` judges the RESOLVED card (`applyPickedContract`'s
 *    output): only `_userOverride` is the user's own contract. Never judge by
 *    the stored pick id — a pick whose row is not loaded resolves to the scan's
 *    own contract.
 */
import type { ContractRefusal, TradeCardData } from '@/types/domain';

export type IdentityStatus = 'clear' | 'conflicting' | 'unverified';

export interface IdentitySlot {
  status: IdentityStatus;
  /** Why the slot is refused; null when clear. Names parts, never a value. */
  reason: string | null;
}

export interface ScanCardIdentity {
  primary: IdentitySlot;
  /** Aligned with `card.alternatives`. */
  alternatives: IdentitySlot[];
  /** A spread card whose scan primary is not clear: its legs, net debit/credit,
   *  max profit/loss and breakeven stay blocked whatever the user picks. */
  spreadLegsBlocked: boolean;
}

export interface IdentityActions {
  canQuote: boolean;
  canPin: boolean;
  canTrack: boolean;
  canPlace: boolean;
  canArm: boolean;
}

export interface CardIdentityGate {
  /** The contract the card shows: the user's own pick is clear. */
  shown: IdentitySlot;
  scan: ScanCardIdentity;
  actions: IdentityActions;
  /** The sentence every refused control carries; null when nothing is refused. */
  blockReason: string | null;
}

export const UNVERIFIED_REASON =
  'This scan was saved before contracts were checked, so its contracts cannot be verified. Run a new scan to trade.';

const PART_WORDS: Record<string, string> = { symbol: 'symbol', strike: 'strike', expiry: 'expiry', right: 'call/put' };

/** The backend's `linked_reads.blocked_reason(known_parts(parts))`: parts in a
 *  fixed order; a list holding any unknown word reads as no parts. */
export function identityReason(parts?: unknown): string {
  const known = Array.isArray(parts) && parts.every((p) => typeof p === 'string' && Object.hasOwn(PART_WORDS, p))
    ? Object.keys(PART_WORDS).filter((p) => parts.includes(p)).map((p) => PART_WORDS[p]!)
    : [];
  const named = known.length > 1 ? `${known.slice(0, -1).join(', ')} and ${known[known.length - 1]}` : known[0];
  const what = named ? `${named} did not match its other saved details` : 'saved details could not be checked';
  return `This contract's ${what}, so it cannot be quoted, tracked or ordered. Run a new scan.`;
}

const CLEAR: IdentitySlot = { status: 'clear', reason: null };
const UNVERIFIED: IdentitySlot = { status: 'unverified', reason: UNVERIFIED_REASON };

/** A verdict is clear only when it is literally null. */
function slot(verdicts: (ContractRefusal | null | undefined)[], parts: unknown): IdentitySlot {
  return verdicts.every((v) => v === null) ? CLEAR : { status: 'conflicting', reason: identityReason(parts) };
}

/** The card's verdict block, only when it covers exactly the card's contracts. */
function alignedIdentity(card: TradeCardData) {
  const id = card.contractIdentity;
  const alternatives = card.alternatives ?? [];
  if (!id || !Array.isArray(id.legs) || !Array.isArray(id.alternatives)) return null;
  if (id.legs.length !== (card.legs ?? []).length || id.alternatives.length !== alternatives.length) return null;
  const aligned = id.alternatives.every(
    (v, i) => Array.isArray(v?.legs) && v.legs.length === (alternatives[i]!.legs ?? []).length,
  );
  return aligned ? id : null;
}

export function scanIdentityFor(
  identityChecked: boolean | undefined,
  card: TradeCardData,
): ScanCardIdentity {
  const alternatives = card.alternatives ?? [];
  const id = identityChecked === true ? alignedIdentity(card) : null;
  // Fail closed: a checked card without a matching block blocks every slot.
  const uniform = identityChecked !== true ? UNVERIFIED
    : id ? null
    : slot([undefined], undefined);
  const primary = uniform ?? slot([id!.primary, ...id!.legs], id!.primaryParts);
  const isSpread = (card.spreadType != null && card.spreadType !== 'single') || (card.legs?.length ?? 0) > 0;
  return {
    primary,
    alternatives: alternatives.map((_, i) => uniform
      ?? slot([id!.alternatives[i]!.summary, ...id!.alternatives[i]!.legs], id!.alternatives[i]!.summaryParts)),
    spreadLegsBlocked: isSpread && primary.status !== 'clear',
  };
}

/** Why the card's SCAN primary is blocked on screen: non-null only when it is
 *  conflicting. Unverified stays fully visible, so it reads null. */
export function conflictingPrimaryReason(
  identityChecked: boolean | undefined,
  card: TradeCardData,
): string | null {
  const { status, reason } = scanIdentityFor(identityChecked, card).primary;
  return status === 'conflicting' ? reason : null;
}

const NO_CARD: CardIdentityGate = {
  shown: CLEAR,
  scan: { primary: CLEAR, alternatives: [], spreadLegsBlocked: false },
  actions: { canQuote: false, canPin: false, canTrack: false, canPlace: false, canArm: false },
  blockReason: null,
};

export function cardIdentityGate(
  identityChecked: boolean | undefined,
  card: (TradeCardData & { _userOverride?: boolean }) | null | undefined,
): CardIdentityGate {
  if (!card) return NO_CARD;
  const scan = scanIdentityFor(identityChecked, card);
  const shown = card._userOverride ? CLEAR : scan.primary;
  const canQuote = shown.status === 'clear';
  const canSend = canQuote && !scan.spreadLegsBlocked;
  return {
    shown,
    scan,
    actions: { canQuote, canPin: canSend, canTrack: canSend, canPlace: canSend, canArm: canSend },
    blockReason: canSend ? null : shown.reason ?? scan.primary.reason,
  };
}
