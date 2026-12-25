/**
 * The phone app's hash routes (MOBILE-P1b B2, #760). One server route, `/m`,
 * so one cached document is enough offline.
 */
import type { OrderOrigin, OrderRef } from './phoneOrders';
import type { CardSource, RunMode, ScanMode } from './scanJobs';

export type TabScreen = 'home' | 'portfolio' | 'watch' | 'scan' | 'more';

export type MobileRoute =
  | { screen: TabScreen | 'enrol' }
  | { screen: 'chart'; symbol: string }
  /** `#/scan/<jobId>`: one scan job and its results (MOBILE-P2-SCAN-JOBS T6). */
  | { screen: 'scan-job'; jobId: string }
  /** `#/scan/scheduled/<runId>`: one scheduled run and its results (MOBILE-SCHEDULED-RESULTS). */
  | { screen: 'scan-run'; runId: string }
  /** `#/scan/manual/<mode>`: the PC's last manual run of that mode (MOBILE-SCAN-RESULTS-812). */
  | { screen: 'scan-manual'; mode: RunMode }
  /** One candidate's read-only trade card, from a manual run, a phone job or a scheduled run. */
  | { screen: 'scan-card'; source: CardSource }
  /** `#/order/<origin>/<id>/<SYM>[/exit|/contract|/review]`: a paper order for one card (MOBILE-P3-PAPER-TRADE). */
  | { screen: 'order'; order: OrderRef; step: OrderStep }
  /** `#/order/status/<recId>`: one phone order's status. */
  | { screen: 'order-status'; recId: string }
  /** `#/order/list`: the phone's orders of the last 7 days. */
  | { screen: 'order-list' };

/** card = screen C, exit = C2, contract = C3, review = D. */
export type OrderStep = 'card' | 'exit' | 'contract' | 'review';

/** The tab bar, in order. */
export const TABS: ReadonlyArray<{ screen: TabScreen; label: string; hash: string }> = [
  { screen: 'home', label: 'Home', hash: '#/home' },
  { screen: 'portfolio', label: 'Portfolio', hash: '#/portfolio' },
  { screen: 'watch', label: 'Watch', hash: '#/watch' },
  { screen: 'scan', label: 'Scan', hash: '#/scan' },
  { screen: 'more', label: 'More', hash: '#/more' },
];

/** A job id is exactly what the server makes: 32 lowercase hex characters. */
const JOB_ID = /^[0-9a-f]{32}$/;
/** A scheduled run's id is the server's str(uuid4()): canonical lowercase text. */
const RUN_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const SYMBOL = /^[A-Z0-9^.=-]{1,15}$/;
/** A card's symbol exactly as the server accepts it (upper case only). */
const CARD_SYMBOL = /^[A-Z][A-Z0-9.\-^]{0,14}$/;
/** A manual scan id: options `YYYYMMDD-xxxxxxxx`, stocks `REC-YYYYMMDD-XXXXXXXX`. */
const SCAN_ID = /^[A-Za-z0-9._-]{1,64}$/;
const isMode = (v: string | undefined): v is ScanMode => v === 'options' || v === 'stocks';

function readCardSymbol(part: string): string | null {
  try {
    const symbol = decodeURIComponent(part);
    return CARD_SYMBOL.test(symbol) ? symbol : null;
  } catch {
    return null;
  }
}

/** The routes under `#/scan/` beyond the plain list; null = malformed. `parts` follow "scan". */
function parseScan(parts: string[]): MobileRoute | null {
  const [first, a, b, c, d] = parts;
  if (first === 'manual') {
    // Income has no trade card, so nothing may follow it.
    if (a === 'income') return b === undefined ? { screen: 'scan-manual', mode: a } : null;
    if (!isMode(a)) return null;
    if (b === undefined) return { screen: 'scan-manual', mode: a };
    const symbol = c !== undefined && d === undefined ? readCardSymbol(c) : null;
    if (!SCAN_ID.test(b) || symbol === null) return null;
    return { screen: 'scan-card', source: { kind: 'manual', mode: a, scanId: b, symbol } };
  }
  if (first === 'scheduled') {
    if (a === undefined || !RUN_ID.test(a)) return null;
    if (b === undefined) return { screen: 'scan-run', runId: a };
    const symbol = c === undefined ? readCardSymbol(b) : null;
    return symbol === null ? null : { screen: 'scan-card', source: { kind: 'scheduled', runId: a, symbol } };
  }
  if (!JOB_ID.test(first)) return null;
  if (a === undefined) return { screen: 'scan-job', jobId: first };
  const symbol = b === undefined ? readCardSymbol(a) : null;
  return symbol === null ? null : { screen: 'scan-card', source: { kind: 'job', jobId: first, symbol } };
}

const REC_ID = /^REC-[0-9]{13}-[A-Z0-9]{4}$/;
const ORDER_ID: Record<OrderOrigin, RegExp> = { manual: SCAN_ID, phone: JOB_ID, schedule: RUN_ID };
const ORDER_STEPS: Record<string, OrderStep> = { exit: 'exit', contract: 'contract', review: 'review' };

/** The routes under `#/order/`; null = malformed. `parts` follow "order". */
function parseOrder(parts: string[]): MobileRoute | null {
  const [first, a, b, c, d] = parts;
  if (first === 'list') return a === undefined ? { screen: 'order-list' } : null;
  if (first === 'status') {
    return a !== undefined && b === undefined && REC_ID.test(a) ? { screen: 'order-status', recId: a } : null;
  }
  if (first !== 'manual' && first !== 'phone' && first !== 'schedule') return null;
  const symbol = b === undefined ? null : readCardSymbol(b);
  const step = c === undefined ? 'card' : ORDER_STEPS[c];
  if (a === undefined || !ORDER_ID[first].test(a) || symbol === null || step === undefined || d !== undefined) return null;
  return { screen: 'order', order: { origin: first, id: a, symbol }, step };
}

function readSymbol(part: string): string | null {
  try {
    const symbol = decodeURIComponent(part).toUpperCase();
    return SYMBOL.test(symbol) ? symbol : null;
  } catch {
    return null;
  }
}

/** Anything unknown or malformed is Home. */
export function parseRoute(hash: string): MobileRoute {
  const parts = hash.replace(/^#\/?/, '').split('/');
  const [screen, argument, extra] = parts;
  if (screen === 'scan' && argument !== undefined) {
    return parseScan(parts.slice(1)) ?? { screen: 'home' };
  }
  if (screen === 'order' && argument !== undefined) {
    return parseOrder(parts.slice(1)) ?? { screen: 'home' };
  }
  if (extra === undefined) {
    if (screen === 'chart') {
      const symbol = argument ? readSymbol(argument) : null;
      if (symbol) return { screen: 'chart', symbol };
    } else if (argument === undefined) {
      if (screen === 'enrol') return { screen };
      const tab = TABS.find((t) => t.screen === screen);
      if (tab) return { screen: tab.screen };
    }
  }
  return { screen: 'home' };
}

export function chartHash(symbol: string): string {
  return `#/chart/${encodeURIComponent(symbol)}`;
}

export function scanJobHash(jobId: string): string {
  return `#/scan/${jobId}`;
}

export function scanRunHash(runId: string): string {
  return `#/scan/scheduled/${runId}`;
}

export function scanManualHash(mode: RunMode): string {
  return `#/scan/manual/${mode}`;
}

/** The hash of one candidate's trade card; the symbol is URL-encoded. */
export function cardHash(source: CardSource): string {
  const symbol = encodeURIComponent(source.symbol);
  switch (source.kind) {
    case 'manual': return `#/scan/manual/${source.mode}/${source.scanId}/${symbol}`;
    case 'job': return `#/scan/${source.jobId}/${symbol}`;
    case 'scheduled': return `#/scan/scheduled/${source.runId}/${symbol}`;
  }
}

/** The hash of one paper order's screen; the symbol is URL-encoded. */
export function orderHash(order: OrderRef, step: OrderStep = 'card'): string {
  const base = `#/order/${order.origin}/${order.id}/${encodeURIComponent(order.symbol)}`;
  return step === 'card' ? base : `${base}/${step}`;
}

export function orderListHash(): string {
  return '#/order/list';
}

export function orderStatusHash(recId: string): string {
  return `#/order/status/${recId}`;
}

/** The paper order of an options card; null for a card that has none (a stocks run). */
export function orderRefOf(source: CardSource): OrderRef | null {
  switch (source.kind) {
    case 'manual': return source.mode === 'options' ? { origin: 'manual', id: source.scanId, symbol: source.symbol } : null;
    case 'job': return { origin: 'phone', id: source.jobId, symbol: source.symbol };
    case 'scheduled': return { origin: 'schedule', id: source.runId, symbol: source.symbol };
  }
}

/** The card an order was made from. */
export function cardSourceOf(order: OrderRef): CardSource {
  switch (order.origin) {
    case 'manual': return { kind: 'manual', mode: 'options', scanId: order.id, symbol: order.symbol };
    case 'phone': return { kind: 'job', jobId: order.id, symbol: order.symbol };
    case 'schedule': return { kind: 'scheduled', runId: order.id, symbol: order.symbol };
  }
}

/** The list of results the order's card is in. */
export function orderResultsHash(order: OrderRef): string {
  switch (order.origin) {
    case 'manual': return scanManualHash('options');
    case 'phone': return scanJobHash(order.id);
    case 'schedule': return scanRunHash(order.id);
  }
}
