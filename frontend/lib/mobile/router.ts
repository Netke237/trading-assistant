/**
 * The phone app's hash routes (MOBILE-P1b B2, #760). One server route, `/m`,
 * so one cached document is enough offline.
 */
export type TabScreen = 'home' | 'portfolio' | 'watch' | 'more';

export type MobileRoute =
  | { screen: TabScreen | 'enrol' }
  | { screen: 'chart'; symbol: string };

/** The tab bar, in order. */
export const TABS: ReadonlyArray<{ screen: TabScreen; label: string; hash: string }> = [
  { screen: 'home', label: 'Home', hash: '#/home' },
  { screen: 'portfolio', label: 'Portfolio', hash: '#/portfolio' },
  { screen: 'watch', label: 'Watch', hash: '#/watch' },
  { screen: 'more', label: 'More', hash: '#/more' },
];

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
  const [screen, argument, extra] = hash.replace(/^#\/?/, '').split('/');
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
