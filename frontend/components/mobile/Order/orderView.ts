/**
 * What the order screens print about a card and a contract choice (MOBILE-P3-PAPER-TRADE T6).
 * Only values the stored card carries are shown, exactly as stored: no money value is worked
 * out here. A figure the server recalculates for another contract (limit, stop, quantity,
 * max loss) is "set on review".
 */
import type { ContractChoice, ExitRow } from '@/lib/mobile/phoneOrders';
import type { OptionsAlternative, OptionsCard } from '@/lib/mobile/scanJobs';

export const DASH = '—';
export const REVIEW_LATER = 'set on review';
export const RUN_AGAIN = 'Run the scan again';
export const NOT_ORDERABLE = 'Only bullish call options can be ordered from the phone.';

export const money = (value: number | null | undefined): string => (
  value === null || value === undefined ? DASH : `$${value.toFixed(2)}`);

/** "AAPL 195C 01/15/27" from the stored parts; null when one is missing. */
export function contractLabel(
  symbol: string, strike: number | null, expiry: string | null, right: string | null,
): string | null {
  const match = expiry === null ? null : /^(\d{4})-(\d{2})-(\d{2})$/.exec(expiry);
  if (strike === null || right === null || match === null) return null;
  return `${symbol} ${strike}${right} ${match[2]}/${match[3]}/${match[1].slice(2)}`;
}

/** "AAPL|195|2027-01-15|C" (the server's contract name) as "AAPL 195C 01/15/27"; any other text as it is. */
export function pipeLabel(contract: string): string {
  const [symbol, strike, expiry, right] = contract.split('|');
  const number = Number(strike);
  if (!symbol || !right || strike === '' || !Number.isFinite(number)) return contract;
  return contractLabel(symbol, number, expiry, right) ?? contract;
}

/** Why the card cannot be ordered at all, or null. The server decides again at every step. */
export function blockReason(card: OptionsCard): string | null {
  const spread = card.spreadType !== null && card.spreadType !== 'single';
  return card.direction !== 'Bullish' || spread || card.contractDetails?.right === 'P' ? NOT_ORDERABLE : null;
}

export interface ChosenContract {
  label: string;
  dte: number | null;
  delta: number | null;
  /** Only the card's own contract has one. */
  ivRank: number | null;
  /** The card's own plan; another contract's is recalculated by the server. */
  limit: number | null;
  stockStop: number | null;
  onCard: boolean;
}

/** The contract the choice names, or null when the stored card cannot give a whole one (an old run). */
export function chosenContract(card: OptionsCard, choice: ContractChoice): ChosenContract | null {
  if (choice === 'auto') {
    const d = card.contractDetails;
    const label = d ? contractLabel(card.symbol, d.strike, d.expiry, d.right) : null;
    if (!d || label === null || d.right !== 'C') return null;
    return {
      label, dte: d.dte, delta: d.delta, ivRank: d.ivRank, limit: card.entry?.limit ?? null,
      stockStop: card.exit?.invalidation ?? null, onCard: true,
    };
  }
  const alt = card.alternatives?.[choice];
  const label = alt ? contractLabel(card.symbol, alt.strike, alt.expiry, alt.right) : null;
  if (!alt || label === null || alt.right !== 'C') return null;
  return { label, dte: alt.dte, delta: alt.delta, ivRank: null, limit: null, stockStop: null, onCard: false };
}

export interface ListedAlternative { index: number; label: string; alt: OptionsAlternative }

/** The alternatives that can be ordered, each with its place in the card's list (what the server is told). */
export function orderableAlternatives(card: OptionsCard): ListedAlternative[] {
  const listed: ListedAlternative[] = [];
  (card.alternatives ?? []).forEach((alt, index) => {
    const label = contractLabel(card.symbol, alt.strike, alt.expiry, alt.right);
    if (label !== null && alt.right === 'C') listed.push({ index, label, alt });
  });
  return listed;
}

/** "$202.00 stock" for a row whose number is a stock price, "$9.10 option" for an option price. */
export function rowPrice(row: ExitRow): string {
  if (row.price === null) return DASH;
  if (row.stock_price !== null && row.stock_price === row.price) return `${money(row.price)} stock`;
  return row.option_price !== null || row.stock_price === null ? `${money(row.price)} option` : money(row.price);
}

/** The other figures of a row, as the server sent them. */
export function rowDetail(row: ExitRow): string {
  const parts: string[] = [];
  const priceIsStock = row.stock_price !== null && row.stock_price === row.price;
  if (!priceIsStock && row.stock_price !== null) parts.push(`${money(row.stock_price)} stock`);
  if (priceIsStock && row.estimated_option_price !== null) parts.push(`option est. ${money(row.estimated_option_price)}`);
  if (row.days !== null) parts.push(`~${row.days} days`);
  return parts.join(' · ');
}

export const METHOD_LABEL = {
  ladder: 'Ladder', arithmetic: 'Arithmetic', monte_carlo: 'Monte Carlo', barrier_race: 'Barrier race',
} as const;
