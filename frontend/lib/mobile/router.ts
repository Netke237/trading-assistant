/**
 * The phone app's hash routes (MOBILE-P1b B2, #760). One server route, `/m`,
 * so one cached document is enough offline.
 */
export type TabScreen = 'home' | 'portfolio' | 'watch' | 'scan' | 'more';

export type MobileRoute =
  | { screen: TabScreen | 'enrol' }
  | { screen: 'chart'; symbol: string }
  /** `#/scan/<jobId>`: one scan job and its results (MOBILE-P2-SCAN-JOBS T6). */
  | { screen: 'scan-job'; jobId: string }
  /** `#/scan/scheduled/<runId>`: one scheduled run and its results (MOBILE-SCHEDULED-RESULTS). */
  | { screen: 'scan-run'; runId: string };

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
  const [screen, argument, extra, rest] = hash.replace(/^#\/?/, '').split('/');
  if (screen === 'scan' && argument === 'scheduled' && extra !== undefined && rest === undefined) {
    if (RUN_ID.test(extra)) return { screen: 'scan-run', runId: extra };
  } else if (extra === undefined) {
    if (screen === 'scan' && argument !== undefined) {
      if (JOB_ID.test(argument)) return { screen: 'scan-job', jobId: argument };
    } else if (screen === 'chart') {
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
