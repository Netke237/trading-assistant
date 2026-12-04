/**
 * Test doubles for the phone app's data layer (MOBILE-P1b B4, #762): a `fetch`
 * whose every request is answered by the test, and one wire body per part.
 */
export interface PendingRequest {
  url: string;
  path: string;
  init: RequestInit | undefined;
  /** Answers with a JSON body. */
  answer: (body: unknown, status?: number) => void;
  /** Answers 200 with a body that is not JSON (a proxy's error page). */
  answerHtml: () => void;
  /** A dead network. */
  fail: () => void;
  answered: boolean;
}

export const API = 'https://api.example';

export function installDataServer(options: { honorAbort?: boolean } = {}) {
  const requests: PendingRequest[] = [];

  const fetch = jest.fn((input: string, init?: RequestInit) => new Promise((resolve, reject) => {
    const url = String(input);
    const reply = (status: number, json: () => Promise<unknown>) => {
      pending.answered = true;
      resolve({ status, ok: status >= 200 && status < 300, json });
    };
    const pending: PendingRequest = {
      url,
      path: url.replace(API, ''),
      init,
      answered: false,
      answer: (body, status = 200) => reply(status, async () => JSON.parse(JSON.stringify(body))),
      answerHtml: () => reply(200, async () => { throw new SyntaxError('Unexpected token <'); }),
      fail: () => { pending.answered = true; reject(new TypeError('Failed to fetch')); },
    };
    requests.push(pending);
    if (options.honorAbort) {
      init?.signal?.addEventListener('abort', () => {
        pending.answered = true;
        reject(new DOMException('aborted', 'AbortError'));
      });
    }
  }));
  window.fetch = fetch as unknown as typeof window.fetch;

  /** The oldest unanswered request for `path`. */
  const take = (path: string): PendingRequest => {
    const found = requests.find((r) => r.path === path && !r.answered);
    if (!found) throw new Error(`no unanswered request for ${path}`);
    return found;
  };

  return { fetch, requests, take, paths: () => requests.map((r) => r.path) };
}

export const PATHS = {
  positions: '/api/portfolio',
  watchlist: '/api/watchlist',
  watchedContracts: '/api/watched-contracts/detail',
  regime: '/api/regime',
  lastScan: '/api/scan/last',
  alerts: '/api/alerts',
  health: '/health',
  configHealth: '/api/config/health',
  dataSources: '/api/data-sources',
  risk: '/settings/risk',
  alertDelivery: '/settings/notifications',
  passkeys: '/api/mobile-auth/passkeys',
} as const;

export const wirePosition = (over: Record<string, unknown> = {}) => ({
  id: 'p1', recId: 'rec-1', symbol: 'AAPL', contract: 'AAPL|200|2027-01-15|C', direction: 'Bullish',
  entryPrice: 5, qty: 3, entryDate: '2026-11-01', stop: 180, structuralStop: null, targets: [],
  dteTotal: 75, dteRemaining: 44, createdAt: '2026-11-01T00:00:00+00:00', currentPrice: 6,
  currentStockPrice: 205, entryStockPrice: 195, pnlDollar: 300, pnlPct: 20, quoteUnavailable: false,
  delta: 0.5, theta: -0.1, ...over,
});

export const wire = {
  positions: [wirePosition()],
  watchlist: [{
    symbol: 'AAPL', company: 'Apple', price: 205.5, direction: 'Bullish', horizon: 'Swing', score: 82,
    rankDelta: 0, scoreDelta: null, status: 'PASS', breakdown: {},
  }],
  watchedContracts: [{
    contract_id: 'AAPL|200|2027-01-15|C',
    grading: { contract_rules: { min_open_interest: 100 }, hold_min_days: 5, hold_max_days: 20, stock_score: 82 },
  }],
  regime: {
    overall: 'PASS', headline: 'VIX 15.0',
    metrics: [{ label: 'VIX', value: '15.0', status: 'PASS', trend: 'down' }],
  },
  lastScan: {
    scan_id: 's1', timestamp: '2026-12-02T08:00:00.123456+00:00', rejected: [],
    candidates: [{ symbol: 'AAPL', price: 205.5, stockScore: 82, status: 'PASS', contract: 'x' }],
  },
  alerts: [{
    id: 'a1', kind: 'Action', symbol: 'AAPL', reason: 'target', timestamp: '2026-12-02T09:00:00+00:00',
    recId: 'rec-1', alertType: 'TP_HIT',
  }],
  health: { status: 'ok' },
  configHealth: {
    ok: true, checked: ['scoring_rules'], not_checked: [], pid: 1, errors: [], warnings: [], stale: [], delivery: [],
  },
  dataSources: [{ id: 'tiingo', label: 'Tiingo', status: 'connected', provides: ['daily OHLCV'], detail: null }],
  risk: {
    premiumStopPct: 0.6, portfolioValue: 50000, portfolioValueUpdatedAt: null, maxSinglePositionPct: 0.05,
    maxLossPerTradePct: 0.0375, maxTotalExposurePct: 0.25, maxSingleStockPositionPct: 0.2,
    maxTotalStockExposurePct: 0.6, maxConcurrentPositions: 10, maxDailyRecommendations: 5,
    targetT1Pct: 0.2, targetT2Pct: 0.35, targetT3Pct: 0.5,
  },
  alertDelivery: {
    gmail: { enabled: true, to: 'someone@example.test', smtp_user: 'sender@example.test' },
    telegram: { enabled: false, chat_id: '123456789' },
  },
  passkeys: [{ id: 'k1', label: 'Phone', createdAt: '2026-12-01T00:00:00+00:00', lastUsedAt: null }],
} as const;
