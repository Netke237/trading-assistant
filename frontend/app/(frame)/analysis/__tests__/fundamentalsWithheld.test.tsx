import '@testing-library/jest-dom';
import { render, screen } from '@testing-library/react';
import AnalysisPage from '../page';
import { useAnalysisStore } from '@/lib/analysisStore';

jest.mock('next/navigation', () => ({ useRouter: () => ({ push: jest.fn(), replace: jest.fn() }), usePathname: () => '/analysis' }));
jest.mock('@/lib/api', () => ({
  api: { analyzeStock: jest.fn(), getCandles: jest.fn().mockResolvedValue([]), getNews: jest.fn().mockResolvedValue([]) },
  API_BASE_URL: 'http://localhost:8000',
}));
jest.mock('@/components/organisms/CandlestickChart', () => ({ CandlestickChart: () => <div /> }));
jest.mock('@/components/atoms/WatchStar', () => ({ WatchStar: () => <span /> }));

test('a withheld fundamentals rule shows no raw number and an empty meter', () => {
  useAnalysisStore.setState({
    symbol: 'AAPL', basis: null, loading: false, error: null, openedFrom: undefined,
    result: {
      symbol: 'AAPL', company: 'AAPL', price: 10, direction: 'Bullish', stock_score: 50, stock_status: 'CAUTION',
      is_index: false, strategy: null, backtest: null, confidence: null, confidence_text: null,
      sentiment: null, fundamentals: null, next_event_days: null, next_event_label: null,
      rules: [{ name: 'fundamentals', status: 'CAUTION', score: null, detail: { score: null, score_withheld: true } }],
      gate_flags: [], ema_trend: null, iv_rank: null, regime_by_horizon: {},
      sector: null, sector_rs: null, market_backdrop: null,
    } as never,
  });
  render(<AnalysisPage />);
  const article = screen.getByText('fundamentals').closest('article')!;
  expect(article).not.toHaveTextContent(/null|\/100|NaN/);
  expect(screen.getByText('RAW').parentElement).toHaveTextContent(/^RAW—$/);
  expect(article.querySelector('[aria-hidden]')).toBeInTheDocument();
  expect(article.querySelector('[aria-hidden] > div')).toBeNull();
});
