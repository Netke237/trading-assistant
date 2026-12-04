/**
 * The phone chart's bars (MOBILE-P1b B6, #764). The one exception to "every
 * value comes from useMobileData": fetched on demand, never kept in the
 * snapshot. One GET: 1D from /api/candles (daily only, no interval), 1H from
 * /chart/history.
 */
import { getApiBase } from '@/lib/apiBase';
import { reportUnauthorized } from './lockState';
import { FETCH_TIMEOUT_MS } from './mobileData';

export type ChartInterval = '1D' | '1H';

/** Calendar days of hourly bars; the server's default is two years. */
export const HOURLY_DAYS = 60;

export interface ChartBar {
  /** 1D: "YYYY-MM-DD". 1H: Unix seconds, passed on as the desktop does. */
  time: string | number;
  open: number;
  high: number;
  low: number;
  close: number;
}

export type ChartResult =
  | { status: 'ok'; bars: ChartBar[]; requestedAt: number }
  /** No answer within the timeout, or none at all. */
  | { status: 'offline' }
  /** An answer that is not bars. */
  | { status: 'unavailable' };

const path = (symbol: string, interval: ChartInterval): string => (interval === '1D'
  ? `/api/candles/${encodeURIComponent(symbol)}`
  : `/chart/history?symbol=${encodeURIComponent(symbol)}&interval=1h&days=${HOURLY_DAYS}`);

/** Throws unless the body is bars of this interval, oldest first. */
function parseBars(body: unknown, interval: ChartInterval): ChartBar[] {
  if (!Array.isArray(body)) throw new Error('not a list');
  const bars: ChartBar[] = [];
  for (const raw of body as Record<string, unknown>[]) {
    const { time, open, high, low, close } = raw;
    const dated = interval === '1D'
      ? typeof time === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(time)
      : Number.isInteger(time);
    if (!dated) throw new Error('bar time');
    // A bar without a price is left out, as the desktop chart does.
    if (![open, high, low, close].every(Number.isFinite)) continue;
    const bar = { time, open, high, low, close } as ChartBar;
    const last = bars[bars.length - 1];
    if (last && bar.time <= last.time) throw new Error('bar order');
    bars.push(bar);
  }
  return bars;
}

/** Never rejects. */
export async function fetchChart(
  symbol: string, interval: ChartInterval, cancel: AbortSignal,
): Promise<ChartResult> {
  const controller = new AbortController();
  const abort = () => controller.abort();
  cancel.addEventListener('abort', abort);
  let timer: ReturnType<typeof setTimeout> | undefined;
  // Settles on its own: a `fetch` that ignores the abort may never settle.
  const timedOut = new Promise<ChartResult>((resolve) => {
    timer = setTimeout(() => {
      abort();
      resolve({ status: 'offline' });
    }, FETCH_TIMEOUT_MS);
  });

  const request = async (): Promise<ChartResult> => {
    const url = `${getApiBase()}${path(symbol, interval)}`;
    const requestedAt = Date.now();
    let response: Response;
    try {
      response = await fetch(url, { signal: controller.signal, cache: 'no-store', credentials: 'include' });
    } catch {
      return { status: 'offline' };
    }
    if (response.status === 401) reportUnauthorized();
    if (!response.ok) return { status: 'unavailable' };
    try {
      const bars = parseBars(await response.json(), interval);
      // Too late though the timer did not run (a frozen tab).
      if (Date.now() - requestedAt >= FETCH_TIMEOUT_MS) return { status: 'offline' };
      return { status: 'ok', bars, requestedAt };
    } catch {
      return { status: 'unavailable' };
    }
  };

  try {
    return await Promise.race([request(), timedOut]);
  } finally {
    clearTimeout(timer);
    cancel.removeEventListener('abort', abort);
  }
}
