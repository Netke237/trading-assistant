/**
 * ANALYSIS-REDESIGN-P1 T9 — valuation states on the analysis page, from fixed
 * responses. The chart is replaced by a stub that records the props it gets.
 */
import '@testing-library/jest-dom';
import { render, screen, act } from '@testing-library/react';
import AnalysisPage from '../page';
import { useAnalysisStore } from '@/lib/analysisStore';
import type { StockAnalysis } from '@/lib/api';

jest.mock('next/navigation', () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
  usePathname: () => '/analysis',
}));
jest.mock('@/lib/api', () => ({
  api: {
    analyzeStock: jest.fn(),
    getCandles: jest.fn().mockResolvedValue([]),
    getNews: jest.fn().mockResolvedValue([]),
  },
  API_BASE_URL: 'http://localhost:8000',
}));
jest.mock('@/components/atoms/WatchStar', () => ({ WatchStar: () => <span /> }));
const chartProps = jest.fn();
jest.mock('@/components/organisms/CandlestickChart', () => ({
  CandlestickChart: (p: unknown) => { chartProps(p); return <div data-testid="chart" />; },
}));

const okValuation = {
  available: true, reason: null, reason_text: null, note: '', price_as_of: '2026-12-16', eps_as_of: '2026-11-05',
  stale_eps: false, latest_ttm_eps: 4, non_raw_bars: 0, splits: [],
  percentile: { richer_than: 0.834, cheaper_than: 0.166, years: 14.6, first: '2012-01-03', last: '2026-12-16', readings: 3500 },
  windows: [],
};

function response(over: Record<string, unknown> = {}, horizon = 'Swing'): StockAnalysis {
  return {
    symbol: 'AMD', company: 'AMD', price: 100, direction: 'Bullish', stock_score: 70, stock_status: 'CAUTION',
    is_index: false, strategy: null, backtest: null, confidence: null, confidence_text: null, sentiment: null,
    fundamentals: null, next_event_days: null, next_event_label: null, rules: [], gate_flags: [], ema_trend: null,
    iv_rank: null, regime_by_horizon: {}, sector: null, sector_rs: null, market_backdrop: null,
    verdict: { outcome: 'Watch', direction: 'Bullish', horizon, held_back: [], reasons: [],
      setup: {}, valuation: {}, timing: {}, entry_note: '', maturity: { state: 'not_available', reason: 'r' },
      reversal_risk: { state: 'not_available', reason: 'r' }, scoring_version: 'x' },
    valuation: okValuation,
    ...over,
  } as unknown as StockAnalysis;
}

async function show(r: StockAnalysis) {
  chartProps.mockClear();
  useAnalysisStore.setState({ symbol: r.symbol, result: r, basis: 'last-scan', loading: false, error: null });
  await act(async () => { render(<AnalysisPage />); });
}
const lastProps = () => chartProps.mock.calls.at(-1)![0] as { valuation?: unknown; valuationDirection?: string };

describe('valuation states', () => {
  it('passes the valuation to the chart and shows the long-history rank', async () => {
    await show(response());
    expect(lastProps().valuation).toBe(okValuation);
    expect(screen.getByTestId('valuation-rank')).toHaveTextContent('Richer than 83% of the last 14.6 years');
  });

  it('no valuation: card with the plain reason, nothing handed to the chart', async () => {
    await show(response({ valuation: { ...okValuation, available: false, reason: 'near_zero', reason_text: 'Earnings are too close to zero.', percentile: null } }));
    expect(lastProps().valuation).toBeUndefined();
    const c = screen.getByTestId('valuation-card');
    expect(c).toHaveTextContent('Earnings are too close to zero.');
    expect(screen.queryByTestId('valuation-rank')).toBeNull();
  });

  it('Intraday: overlay hidden and the card dimmed with a note', async () => {
    await show(response({}, 'Intraday'));
    expect(lastProps().valuation).toBeUndefined();
    expect(screen.getByTestId('valuation-card')).toHaveAttribute('data-state', 'intraday');
    expect(screen.getByTestId('valuation-card')).toHaveTextContent(/not used for intraday/i);
  });

  it('Bearish: mirrored wording and the direction goes to the chart', async () => {
    await show(response({ direction: 'Bearish' }));
    expect(lastProps().valuationDirection).toBe('Bearish');
    expect(screen.getByTestId('valuation-card')).toHaveTextContent(/a rich reading is the favourable side for a short/i);
  });

  it('Bullish wording', async () => {
    await show(response());
    expect(screen.getByTestId('valuation-card')).toHaveTextContent(/a cheap reading is the favourable side for a long/i);
  });

  it('older backend without the section: no card, no valuation prop', async () => {
    await show(response({ valuation: undefined }));
    expect(screen.queryByTestId('valuation-card')).toBeNull();
    expect(lastProps().valuation).toBeUndefined();
  });

  it('missing long-history rank is said, not invented', async () => {
    await show(response({ valuation: { ...okValuation, percentile: null } }));
    expect(screen.getByTestId('valuation-card')).toHaveTextContent(/rank not available/i);
  });
});
