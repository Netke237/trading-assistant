import '@testing-library/jest-dom';
import { render, screen, fireEvent } from '@testing-library/react';
import Page from '../page';
import { useScanStore } from '@/lib/scanStore';
import type { PositionCardData } from '@/types/stockDomain';
import { PASSES_NOT_ADOPTED, STALE } from '../../../../../test-utils/cellVerdictFixtures';

/* STOCKS-HORIZON-T2 (T2-E): Step 6 shows each expanded candidate's backend cell verdict, read-only. */
jest.mock('next/navigation', () => ({ useRouter: () => ({ push: jest.fn() }) }));
jest.mock('@/components/organisms/StockPositionCard', () => ({ StockPositionCard: () => <div>Full shared card</div> }));
jest.mock('@/components/organisms/StockSendDialog', () => ({ StockSendDialog: () => <div /> }));
jest.mock('@/components/organisms/DirectSendNotesPanel', () => ({ DirectSendNotesPanel: () => <div /> }));
jest.mock('@/components/atoms/WatchStar', () => ({ WatchStar: () => <button>Watch</button> }));
jest.mock('@/components/organisms/SavedScanReportInspector', () => ({ SavedScanReportInspector: () => <div /> }));

const cand = (symbol: string, extra: Partial<PositionCardData> = {}): PositionCardData => ({
  symbol, company: symbol, price: 100, direction: 'Bullish',
  strategy: { strategy: 'pullback_ema', entry_price: 100, stop_price: 95, target_price: 110, rr_ratio: 2, atr: 1, detail: {} },
  backtest: { n_trades: 18, win_rate: 0.6, total_return_pct: 10, max_drawdown_pct: -5, expectancy: 1, sharpe: 1, confidence: 60, passes_gate: true, summary_text: 'summary' },
  stock_score: 70, stock_status: 'CAUTION', shares: 10, dollar_risk: 50, dollar_size: 1000, confidence: null, confidence_text: null,
  next_event_days: 30, sector_rs_pct: 0, ...extra,
});

beforeEach(() => {
  useScanStore.setState({
    stockScanResult: { scan_id: 's', timestamp: 't', candidates: [
      cand('AAPL', { cell_verdict: PASSES_NOT_ADOPTED }), cand('MSFT', { cell_verdict: STALE }), cand('OLD')], rejected: [] },
    stockScanRequest: { strategy: 'pullback_ema', bt_min_trades: 10, bt_min_win_rate: 0.4 } as never,
    stockScanFeedback: { error: null, notice: null }, selectedSymbol: null, stockBasket: [], stockScanAt: null,
  });
});

it('shows no verdict panel until a row is expanded, then that row\'s backend verdict', () => {
  render(<Page />);
  expect(screen.queryByTestId('cell-verdict-state')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Expand AAPL' }));
  expect(screen.getByRole('region', { name: 'Cell verdict AAPL' })).toBeInTheDocument();
  expect(screen.getByTestId('cell-verdict-reason')).toHaveTextContent('Passed the bar; not Adopted yet');
});

it('another row shows its own verdict, and a pre-T2 row says it is unavailable', () => {
  render(<Page />);
  fireEvent.click(screen.getByRole('button', { name: 'Expand MSFT' }));
  expect(screen.getByTestId('cell-verdict-reason')).toHaveTextContent('Evidence is stale');
  fireEvent.click(screen.getByRole('button', { name: 'Expand OLD' }));
  expect(screen.getByText(/Cell verdict unavailable/)).toBeInTheDocument();
});
