/**
 * MOBILE-P1b B1 (#759): the backend address is read at use time.
 *
 * Every module below is imported BEFORE any override is set, so an override
 * case can only pass when the call site asks for the address when it uses it.
 */
import { getApiBase, getWsBase, setApiBase } from '@/lib/apiBase';
import { api, API_BASE_URL, clearTuningJobs } from '@/lib/api';
import * as apiModule from '@/lib/api';
import { listBrokerAttempts } from '@/lib/brokerAttempts';
import { stockScanFailureReason } from '@/lib/stockScan';
import { useAlertStore } from '@/lib/alertStore';
import { useChartAlertStore } from '@/lib/chartAlertStore';
import { ChartWSClient } from '@/lib/chartWS';
import { useDrawingStore } from '@/lib/drawingStore';
import { usePerformanceStore } from '@/lib/performanceStore';
import { usePortfolioStore } from '@/lib/portfolioStore';

const DEFAULT_BASE = 'http://localhost:8000';
const OVERRIDE = 'https://api.example.test';

const socketUrls: string[] = [];
class FakeWebSocket {
  close = jest.fn();
  constructor(url: string) { socketUrls.push(url); }
}

const originalFetch = global.fetch;
const originalWebSocket = global.WebSocket;
const originalEnv = process.env.NEXT_PUBLIC_API_URL;
let fetchMock: jest.Mock;

beforeEach(() => {
  delete process.env.NEXT_PUBLIC_API_URL;
  socketUrls.length = 0;
  // Every call is refused: only the address it was sent to matters here.
  fetchMock = jest.fn(async () => ({
    ok: false, status: 500, headers: { get: () => null },
    json: async () => ({}), text: async () => '',
  }));
  global.fetch = fetchMock as unknown as typeof fetch;
  global.WebSocket = FakeWebSocket as unknown as typeof WebSocket;
});

afterEach(() => {
  setApiBase(null);
  global.fetch = originalFetch;
  global.WebSocket = originalWebSocket;
  if (originalEnv === undefined) delete process.env.NEXT_PUBLIC_API_URL;
  else process.env.NEXT_PUBLIC_API_URL = originalEnv;
});

describe('apiBase', () => {
  it('defaults to localhost:8000 for http and ws', () => {
    expect(getApiBase()).toBe(DEFAULT_BASE);
    expect(getWsBase()).toBe('ws://localhost:8000');
  });

  it('uses NEXT_PUBLIC_API_URL when there is no override', () => {
    process.env.NEXT_PUBLIC_API_URL = 'http://192.168.1.10:8000';
    expect(getApiBase()).toBe('http://192.168.1.10:8000');
    expect(getWsBase()).toBe('ws://192.168.1.10:8000');
  });

  it('prefers a runtime override, and null removes it', () => {
    process.env.NEXT_PUBLIC_API_URL = 'http://192.168.1.10:8000';
    setApiBase(OVERRIDE);
    expect(getApiBase()).toBe(OVERRIDE);
    expect(getWsBase()).toBe('wss://api.example.test');
    setApiBase(null);
    expect(getApiBase()).toBe('http://192.168.1.10:8000');
  });
});

type Site = [name: string, path: string, run: () => unknown];

const SITES: Site[] = [
  ['api get', '/api/watchlist', () => api.getWatchlist()],
  ['api post', '/api/watchlist', () => api.addWatchlist('AAPL')],
  ['api put', '/settings/scheduling', () => api.putSchedulingTimezone('Europe/Berlin')],
  ['api patch', '/api/strategy-watch/w1', () => api.setStrategyWatchEnabled('w1', true)],
  ['api del', '/api/watchlist/AAPL', () => api.removeWatchlist('AAPL')],
  ['api fresh backtest configuration', '/api/backtest-artifacts/fresh/configuration',
    () => api.getFreshBacktestConfiguration()],
  ['api fresh backtest run', '/api/backtest-artifacts/fresh',
    () => api.runFreshBacktest({} as Parameters<typeof api.runFreshBacktest>[0])],
  ['api original backtest', '/api/backtest-artifacts/a1?symbol=AAPL', () => api.getOriginalBacktest('a1', 'AAPL')],
  ['api clear tuning jobs', '/api/strategy-tuning/jobs', () => clearTuningJobs()],
  ['brokerAttempts (imports API_BASE_URL)', '/broker/attempts', () => listBrokerAttempts()],
  ['alertStore delivery', '/settings/alert-delivery', () => useAlertStore.getState().hydrateDelivery()],
  ['alertStore notify', '/api/alerts/notify', () => {
    useAlertStore.setState({ toasts: [], firedAlerts: {}, suppressedAlerts: {}, episodes: {} });
    useAlertStore.getState().addToast({
      kind: 'info', symbol: 'AAPL', alertType: 'TP_HIT', reason: 'target', recId: 'r1',
    } as unknown as Parameters<ReturnType<typeof useAlertStore.getState>['addToast']>[0]);
  }],
  ['chartAlertStore', '/alerts/history/h1', () => useChartAlertStore.getState().dismissHistory('h1')],
  ['drawingStore', '/chart/drawings/d1', () => useDrawingStore.getState().removeDrawing('d1')],
  ['performanceStore', '/api/portfolio/history', () => usePerformanceStore.getState().fetchHistory()],
  ['portfolioStore', '/api/portfolio', () => usePortfolioStore.getState().syncFromBackend(true)],
];

describe.each(SITES)('call site: %s', (_name, path, run) => {
  async function requestedUrl(): Promise<string> {
    try { await run(); } catch { /* the fake backend refuses every call */ }
    expect(fetchMock).toHaveBeenCalled();
    return String(fetchMock.mock.calls[0][0]);
  }

  it('calls the default address', async () => {
    expect(await requestedUrl()).toBe(`${DEFAULT_BASE}${path}`);
  });

  it('calls an address set after import', async () => {
    setApiBase(OVERRIDE);
    expect(await requestedUrl()).toBe(`${OVERRIDE}${path}`);
  });
});

describe('call site: API_BASE_URL export', () => {
  it('is the default address without an override', () => {
    expect(API_BASE_URL).toBe(DEFAULT_BASE);
  });

  it('follows an override set after import, and its removal', () => {
    setApiBase(OVERRIDE);
    expect(apiModule.API_BASE_URL).toBe(OVERRIDE);
    setApiBase(null);
    expect(apiModule.API_BASE_URL).toBe(DEFAULT_BASE);
  });
});

describe('call site: stockScan backend-unreachable hint', () => {
  const hint = () => stockScanFailureReason(new TypeError('Failed to fetch'));

  it('names the default address', () => {
    expect(hint()).toContain(`could not reach the backend at ${DEFAULT_BASE}`);
  });

  it('names an address set after import', () => {
    setApiBase(OVERRIDE);
    expect(hint()).toContain(`could not reach the backend at ${OVERRIDE}`);
  });
});

describe('call site: chartWS', () => {
  const connect = () => {
    const client = new ChartWSClient('AAPL', '15min');
    client.connect();
    client.destroy();
    return socketUrls[0];
  };

  it('opens the default ws address', () => {
    expect(connect()).toBe('ws://localhost:8000/chart/stream/AAPL?interval=15min');
  });

  it('opens the ws form of an address set after import', () => {
    setApiBase(OVERRIDE);
    expect(connect()).toBe('wss://api.example.test/chart/stream/AAPL?interval=15min');
  });
});
