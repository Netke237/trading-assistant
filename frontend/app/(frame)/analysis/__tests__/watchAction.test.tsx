/**
 * ANALYSIS-REDESIGN-P1 T11 — Watch action. Only a Watch verdict offers it; one
 * click adds the symbol to the watchlist through the existing store (which
 * calls api.addWatchlist) and nothing else: no order, no broker, no alert call.
 */
import '@testing-library/jest-dom';
import { render, screen, fireEvent, act, waitFor } from '@testing-library/react';
import AnalysisPage from '../page';
import { useAnalysisStore } from '@/lib/analysisStore';
import { useWatchlistStore } from '@/lib/watchlistStore';
import { api } from '@/lib/api';
import type { StockAnalysis } from '@/lib/api';

jest.mock('next/navigation', () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
  usePathname: () => '/analysis',
}));
jest.mock('@/lib/api', () => {
  const calls = new Proxy({}, { get: (t: Record<string, jest.Mock>, k: string) => (t[k] ??= jest.fn().mockResolvedValue(undefined)) });
  return {
    api: new Proxy({
      analyzeStock: jest.fn(),
      getCandles: jest.fn().mockResolvedValue([]),
      getNews: jest.fn().mockResolvedValue([]),
      getWatchlist: jest.fn().mockResolvedValue([]),
      addWatchlist: jest.fn().mockResolvedValue(undefined),
      removeWatchlist: jest.fn().mockResolvedValue(undefined),
    } as Record<string, jest.Mock>, {
      get: (t, k: string) => (k in t ? t[k] : (calls as Record<string, jest.Mock>)[k]),
    }),
    API_BASE_URL: 'http://localhost:8000',
  };
});
jest.mock('@/components/atoms/WatchStar', () => ({ WatchStar: () => <span /> }));
jest.mock('@/components/organisms/CandlestickChart', () => ({ CandlestickChart: () => <div /> }));

function response(outcome: string, symbol = 'AMD'): StockAnalysis {
  return {
    symbol, company: symbol, price: 100, direction: 'Bullish', stock_score: 70, stock_status: 'CAUTION',
    is_index: false, strategy: null, backtest: null, confidence: null, confidence_text: null, sentiment: null,
    fundamentals: null, next_event_days: null, next_event_label: null, rules: [], gate_flags: [], ema_trend: null,
    iv_rank: null, regime_by_horizon: {}, sector: null, sector_rs: null, market_backdrop: null,
    verdict: { outcome, direction: 'Bullish', horizon: 'Swing', held_back: [], reasons: [],
      setup: {}, valuation: {}, timing: {}, entry_note: '', maturity: { state: 'not_available', reason: 'r' },
      reversal_risk: { state: 'not_available', reason: 'r' }, scoring_version: 'x' },
  } as unknown as StockAnalysis;
}

async function show(r: StockAnalysis) {
  useAnalysisStore.setState({ symbol: r.symbol, result: r, basis: 'last-scan', loading: false, error: null });
  await act(async () => { render(<AnalysisPage />); });
}
const addBtn = () => screen.queryByRole('button', { name: /watchlist/i });

beforeEach(() => {
  (api.addWatchlist as jest.Mock).mockClear();
  (api.removeWatchlist as jest.Mock).mockClear();
  (api.analyzeStock as jest.Mock).mockClear();
  useWatchlistStore.setState({ added: [], loaded: true, error: false });
});

describe('Watch action', () => {
  it.each(['Buy now', 'Short now', 'Avoid'])('is absent on %s', async (o) => {
    await show(response(o));
    expect(addBtn()).toBeNull();
  });

  it('is absent with no verdict', async () => {
    const r = response('Watch');
    (r as unknown as { verdict: unknown }).verdict = undefined;
    await show(r);
    expect(addBtn()).toBeNull();
  });

  it('on Watch, one click adds the symbol through the watchlist helper only', async () => {
    await show(response('Watch'));
    fireEvent.click(addBtn()!);
    await waitFor(() => expect(api.addWatchlist).toHaveBeenCalledWith('AMD'));
    expect(api.addWatchlist).toHaveBeenCalledTimes(1);
    // nothing else fetched: no re-analysis, no removal, no alert/order/broker call
    expect(api.analyzeStock).not.toHaveBeenCalled();
    expect(api.removeWatchlist).not.toHaveBeenCalled();
    for (const k of ['createAlertRule', 'placeOrder', 'sendOrder', 'submitOrder']) {
      expect((api as unknown as Record<string, jest.Mock>)[k]).not.toHaveBeenCalled();
    }
  });

  it('is idempotent: an already-watched symbol shows that state and a click adds nothing', async () => {
    useWatchlistStore.setState({ added: ['AMD'], loaded: true, error: false });
    await show(response('Watch'));
    const b = screen.getByRole('button', { name: /already on your watchlist/i });
    expect(b).toBeDisabled();
    fireEvent.click(b);
    expect(api.addWatchlist).not.toHaveBeenCalled();
    expect(api.removeWatchlist).not.toHaveBeenCalled();
  });
});
