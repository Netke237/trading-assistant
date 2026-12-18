/**
 * What the user has chosen for one paper order (MOBILE-P3-PAPER-TRADE T6): the contract,
 * limit or market, track only or order, and the exit-method pick. Screens C, C2, C3 and
 * the review read and write it, so a choice survives moving between them.
 *
 * In memory only: nothing is stored, a reload starts again, and no desktop store is used.
 * The loaded card and the last order check answer are kept here too.
 * It is one choice per card (origin, run id and symbol). A request's answer is kept here
 * too, because a pick refers to it by its result id.
 */
import { useSyncExternalStore } from 'react';
import type {
  ContractChoice, ExitMethodName, ExitResult, OrderAction, OrderCheck, OrderPick, OrderRef, OrderType,
} from './phoneOrders';
import type { TradeCardView } from './scanJobs';

export interface OrderChoice {
  contract: ContractChoice;
  orderType: OrderType;
  action: OrderAction;
  /** The calculated exit methods of the CHOSEN contract. */
  results: Partial<Record<ExitMethodName, ExitResult>>;
  pick: OrderPick | null;
  /**
   * The user's REJECT OK, ticked in the card's Paper order box (MOBILE-ORDER-BLOCK-REASONS).
   * The review's first preview sends it. In memory like the rest: never stored.
   */
  confirmReject: boolean;
}

const DEFAULT: OrderChoice = { contract: 'auto', orderType: 'LMT', action: 'order', results: {}, pick: null, confirmReject: false };

const keyOf = (ref: OrderRef): string => `${ref.origin}|${ref.id}|${ref.symbol}`;

const choices = new Map<string, OrderChoice>();
const cards = new Map<string, TradeCardView>();
const checks = new Map<string, OrderCheck>();
const listeners = new Set<() => void>();

function change(ref: OrderRef, next: (current: OrderChoice) => OrderChoice): void {
  choices.set(keyOf(ref), next(getOrderChoice(ref)));
  listeners.forEach((listener) => listener());
}

/** The same object until the choice changes, so it can back `useSyncExternalStore`. */
export function getOrderChoice(ref: OrderRef): OrderChoice {
  const key = keyOf(ref);
  let current = choices.get(key);
  if (!current) {
    current = DEFAULT;
    choices.set(key, current);
  }
  return current;
}

export function useOrderChoice(ref: OrderRef): OrderChoice {
  return useSyncExternalStore(
    (listener) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    () => getOrderChoice(ref),
    () => DEFAULT,
  );
}

/** Another contract recalculates everything on the server: the results and the pick are gone. */
export function chooseContract(ref: OrderRef, contract: ContractChoice): void {
  if (getOrderChoice(ref).contract === contract) return;
  change(ref, (c) => ({ ...c, contract, results: {}, pick: null }));
}

export function setOrderType(ref: OrderRef, orderType: OrderType): void {
  change(ref, (c) => ({ ...c, orderType }));
}

export function setAction(ref: OrderRef, action: OrderAction): void {
  change(ref, (c) => ({ ...c, action }));
}

export function setPick(ref: OrderRef, pick: OrderPick | null): void {
  change(ref, (c) => ({ ...c, pick }));
}

/** The REJECT OK of this card only (ticked or unticked in the Paper order box). */
export function setConfirmReject(ref: OrderRef, confirmReject: boolean): void {
  change(ref, (c) => ({ ...c, confirmReject }));
}

/**
 * Keeps an answer, unless the contract it was calculated for is no longer the chosen one.
 * Calculating a method again replaces its result, so a pick of the old one is gone.
 */
export function saveExitResult(ref: OrderRef, contract: ContractChoice, result: ExitResult): void {
  if (getOrderChoice(ref).contract !== contract) return;
  change(ref, (c) => ({
    ...c,
    results: { ...c.results, [result.method]: result },
    pick: c.pick && c.pick.exitMethod === result.method && c.pick.resultId !== result.result_id ? null : c.pick,
  }));
}

/** The result a method has, if it is still good (the server keeps it 15 minutes). */
export function liveResult(choice: OrderChoice, exitMethod: ExitMethodName, now: number = Date.now()): ExitResult | null {
  const result = choice.results[exitMethod];
  return result && Date.parse(result.expires_at) > now ? result : null;
}

/** The pick, only while the result it refers to is the stored one and has not expired. */
export function usablePick(choice: OrderChoice, now: number = Date.now()): OrderPick | null {
  const { pick } = choice;
  if (!pick) return null;
  const result = liveResult(choice, pick.exitMethod, now);
  return result && result.result_id === pick.resultId ? pick : null;
}

/** The card as loaded, so moving between the order screens does not load it again. */
export function rememberCard(ref: OrderRef, view: TradeCardView): void {
  cards.set(keyOf(ref), view);
}

export function recalledCard(ref: OrderRef): TradeCardView | null {
  return cards.get(keyOf(ref)) ?? null;
}

/**
 * The last order check answer, so the order screens do not ask again while moving between
 * steps. The trade card always asks afresh; the review re-runs every gate anyway.
 */
export function rememberCheck(ref: OrderRef, check: OrderCheck): void {
  checks.set(keyOf(ref), check);
}

export function recalledCheck(ref: OrderRef): OrderCheck | null {
  return checks.get(keyOf(ref)) ?? null;
}

/** Back to a freshly loaded page (tests). */
export function resetOrderChoices(): void {
  choices.clear();
  cards.clear();
  checks.clear();
  listeners.forEach((listener) => listener());
}
