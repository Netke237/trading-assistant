/**
 * The "no quote" rule (MOBILE-P1b B5, #763): a flagged position, or one whose
 * price is the backend's 0 default. Neither is a price. Used by the phone app
 * and by the desktop close dialog (ClosePositionDrawer, #1038), where a row
 * without a quote must not prefill an exit price: changing this rule changes
 * what that dialog prefills.
 */
import type { PortfolioPosition } from '@/types/domain';

export const hasQuote = (p: PortfolioPosition): boolean => !p.quoteUnavailable && p.currentPrice > 0;

/** Flags every row without a quote, so lib/portfolioTotals.ts leaves it out. */
export const flagUnquoted = (positions: PortfolioPosition[]): PortfolioPosition[] =>
  positions.map((p) => (hasQuote(p) ? p : { ...p, quoteUnavailable: true }));
