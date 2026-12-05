/**
 * Which numbers a phone watchlist row may show (MOBILE-P1b B6, #764).
 * GET /api/watchlist carries no time per row: a symbol the scan contained has
 * the scan's price, score and status; any other has a price fetched by that
 * request (0 when that failed), score 0 and status NO_DATA.
 */
import type { MobileLastScan, MobileWatchRow } from './mobileParts';

export type WatchNumbers =
  /** Price, score and status, under the scan's time. */
  | 'scan'
  /** The price alone, under the watchlist request's time. */
  | 'fetched'
  /** Nothing: the row's numbers cannot be dated. */
  | 'none';

export function watchNumbers(row: MobileWatchRow, lastScan: MobileLastScan | null): WatchNumbers {
  // The backend's marker for a symbol the scan did not contain.
  if (row.status === 'NO_DATA' && row.score === 0) return row.price > 0 ? 'fetched' : 'none';
  // `lastScan` is another request: it vouches only for a row it matches.
  const matches = lastScan?.candidates.some(
    (c) => c.symbol === row.symbol && c.price === row.price && c.stockScore === row.score,
  );
  return matches ? 'scan' : 'none';
}
