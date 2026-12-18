/**
 * ANALYSIS-REDESIGN-P1 T10 — Deep dive from a Step 5 result row.
 * Pins the explicit hand-off: the symbol, horizon and direction of the scan
 * travel to /analysis, the chip says so, a direct open or a free search shows
 * no chip, and the analysis request itself is the same one as before.
 */
import '@testing-library/jest-dom';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import Step6 from '../../screener/step-6-backtest/page';
import AnalysisPage from '../page';
import { useAnalysisStore } from '@/lib/analysisStore';
import { useScanStore } from '@/lib/scanStore';
import { useScanParamsStore } from '@/lib/scanParamsStore';
import { api } from '@/lib/api';
import type { PositionCardData } from '@/types/stockDomain';

const push = jest.fn();
jest.mock('next/navigation', () => ({
  useRouter: () => ({ push, replace: jest.fn() }),
  usePathname: () => '/screener/step-6-backtest',
}));
jest.mock('@/lib/api', () => ({
  api: {
    analyzeStock: jest.fn(),
    getCandles: jest.fn().mockResolvedValue([]),
    getNews: jest.fn().mockResolvedValue([]),
  },
  API_BASE_URL: 'http://localhost:8000',
}));
jest.mock('@/components/organisms/StockPositionCard', () => ({ StockPositionCard: () => <div /> }));
jest.mock('@/components/organisms/StockSendDialog', () => ({ StockSendDialog: () => <div /> }));
jest.mock('@/components/organisms/DirectSendNotesPanel', () => ({ DirectSendNotesPanel: () => <div /> }));
jest.mock('@/components/organisms/SavedScanReportInspector', () => ({ SavedScanReportInspector: () => <div /> }));
jest.mock('@/components/atoms/WatchStar', () => ({ WatchStar: () => <span /> }));
jest.mock('@/components/organisms/CandlestickChart', () => ({ CandlestickChart: () => <div /> }));

function candidate(symbol: string): PositionCardData {
  return {
    symbol, company: symbol, price: 100, direction: 'Bullish',
    strategy: { strategy: 'pullback_ema', entry_price: 100, stop_price: 95, target_price: 110, rr_ratio: 2, atr: 1, detail: {} },
    backtest: { n_trades: 18, win_rate: .6, total_return_pct: 10, max_drawdown_pct: -5, expectancy: 1, sharpe: 1, confidence: 60, passes_gate: true, summary_text: 'summary' },
    stock_score: 70, stock_status: 'PASS', shares: 10, dollar_risk: 50, dollar_size: 1000,
    confidence: null, confidence_text: null, next_event_days: 30, sector_rs_pct: 0,
  };
}

const SCAN_REQUEST = {
  strategy: 'pullback_ema', direction: 'Bearish', horizon: 'Position',
  universe: ['AAPL', 'MSFT'], bt_min_trades: 10, bt_min_win_rate: 0.4,
};

const analysis = (symbol: string) => ({
  symbol, company: symbol, price: 10, direction: 'Bearish', stock_score: 50, stock_status: 'CAUTION',
  is_index: false, strategy: null, backtest: null, confidence: null, confidence_text: null,
  sentiment: null, fundamentals: null, next_event_days: null, next_event_label: null,
  rules: [], gate_flags: [], ema_trend: null, iv_rank: null, regime_by_horizon: {},
  sector: null, sector_rs: null, market_backdrop: null,
});

beforeEach(() => {
  push.mockReset();
  (api.analyzeStock as jest.Mock).mockReset();
  (api.analyzeStock as jest.Mock).mockImplementation(async (r: { symbol: string }) => analysis(r.symbol));
  useAnalysisStore.setState({ symbol: '', result: null, basis: null, loading: false, error: null, openedFrom: undefined });
  useScanParamsStore.setState({ eventFilter: 'include' });
  useScanStore.setState({
    stockScanResult: { scan_id: 's', timestamp: 't', candidates: [candidate('AAPL'), candidate('MSFT')], rejected: [] },
    stockScanRequest: SCAN_REQUEST as never,
    stockScanFeedback: { error: null, notice: null },
    selectedSymbol: null, stockBasket: [], stockScanAt: null,
  });
});

it('Deep dive carries the symbol, horizon and direction of the scan and opens /analysis', async () => {
  render(<Step6 />);
  fireEvent.click(screen.getByRole('button', { name: 'Deep dive MSFT' }));
  expect(push).toHaveBeenCalledWith('/analysis');
  const s = useAnalysisStore.getState();
  expect(s.symbol).toBe('MSFT');
  expect(s.openedFrom).toEqual({ horizon: 'Position', direction: 'Bearish' });
  await waitFor(() => expect(api.analyzeStock).toHaveBeenCalledTimes(1));
});

it('the request is the scan request with the symbol in place of the universe, as before', async () => {
  render(<Step6 />);
  fireEvent.click(screen.getByRole('button', { name: 'Deep dive MSFT' }));
  await waitFor(() => expect(api.analyzeStock).toHaveBeenCalled());
  expect((api.analyzeStock as jest.Mock).mock.calls[0][0]).toEqual({
    strategy: 'pullback_ema', direction: 'Bearish', bt_min_trades: 10, bt_min_win_rate: 0.4,
    symbol: 'MSFT', horizon: 'Position',
  });
});

it('the analysis page shows the chip after a Deep dive', async () => {
  const { unmount } = render(<Step6 />);
  fireEvent.click(screen.getByRole('button', { name: 'Deep dive AAPL' }));
  unmount();
  render(<AnalysisPage />);
  expect(await screen.findByText('Opened from scan: Position, Bearish')).toBeInTheDocument();
});

it('opening Analysis directly shows no chip', async () => {
  render(<AnalysisPage />);
  fireEvent.change(screen.getByLabelText('Symbol search'), { target: { value: 'amd' } });
  fireEvent.submit(screen.getByLabelText('Symbol search').closest('form')!);
  await waitFor(() => expect(api.analyzeStock).toHaveBeenCalled());
  await waitFor(() => expect(useAnalysisStore.getState().result).not.toBeNull());
  expect(screen.queryByText(/Opened from scan/)).toBeNull();
});

it('a free search after a Deep dive drops the chip', async () => {
  useAnalysisStore.setState({ openedFrom: { horizon: 'Position', direction: 'Bearish' } });
  render(<AnalysisPage />);
  expect(screen.getByText('Opened from scan: Position, Bearish')).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('Symbol search'), { target: { value: 'amd' } });
  await act(async () => { fireEvent.submit(screen.getByLabelText('Symbol search').closest('form')!); });
  await waitFor(() => expect(useAnalysisStore.getState().result?.symbol).toBe('AMD'));
  expect(screen.queryByText(/Opened from scan/)).toBeNull();
  expect(useAnalysisStore.getState().openedFrom).toBeUndefined();
});
