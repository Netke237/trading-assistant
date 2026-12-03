import '@testing-library/jest-dom';
import { render, screen } from '@testing-library/react';
import Step7PositionCardPage from '../page';
import { useScanStore } from '@/lib/scanStore';
import type { PositionCardData, StockScanResult } from '@/types/stockDomain';
import { ADOPTED, FAILS_BAR } from '../../../../../test-utils/cellVerdictFixtures';

/* STOCKS-HORIZON-T2 (T2-E): Step 7 shows the backend cell verdict of the selected candidate, read-only. */
jest.mock('@/components/organisms/StockPositionCard', () => ({ StockPositionCard: () => <div>Full shared card</div> }));
jest.mock('@/components/organisms/StockSendDialog', () => ({ StockSendDialog: () => <div /> }));
jest.mock('@/components/organisms/DirectSendNotesPanel', () => ({ DirectSendNotesPanel: () => <div /> }));

const card = (symbol: string, extra: Partial<PositionCardData> = {}): PositionCardData => ({
  symbol, company: symbol, price: 150, direction: 'Bullish',
  strategy: { strategy: 'pullback_ema', entry_price: 150, stop_price: 145, target_price: 160, rr_ratio: 2, atr: 3, detail: {} },
  backtest: { n_trades: 20, win_rate: .6, total_return_pct: 12, max_drawdown_pct: 5, expectancy: .4, sharpe: 1.2, confidence: .7, passes_gate: true, summary_text: 'ok' },
  stock_score: 80, stock_status: 'PASS', shares: 30, dollar_risk: 150, dollar_size: 4500, confidence: .7, confidence_text: 'High',
  ...extra,
});
const load = (cands: PositionCardData[], selected: string) => {
  useScanStore.setState({ stockScanResult: { scan_id: 'S', timestamp: 't', candidates: cands, rejected: [] } as unknown as StockScanResult,
    selectedSymbol: selected, stockBasket: [] });
};

it('renders the selected candidate\'s backend verdict and override flag', () => {
  load([card('AAPL', { cell_verdict: ADOPTED, profile_overridden: true }), card('MSFT', { cell_verdict: FAILS_BAR })], 'AAPL');
  render(<Step7PositionCardPage />);
  expect(screen.getByTestId('cell-verdict-state')).toHaveTextContent('Adopted');
  expect(screen.getByText(/Profile overridden/)).toBeInTheDocument();
});

it('shows the failed criteria of the other candidate when it is selected', () => {
  load([card('AAPL', { cell_verdict: ADOPTED }), card('MSFT', { cell_verdict: FAILS_BAR })], 'MSFT');
  render(<Step7PositionCardPage />);
  expect(screen.getByTestId('cell-verdict-state')).toHaveTextContent('Unvalidated');
  expect(screen.getByText('OOS CI lower bound > 0')).toBeInTheDocument();
});

it('a candidate saved before T2 shows the verdict as unavailable', () => {
  load([card('AAPL')], 'AAPL');
  render(<Step7PositionCardPage />);
  expect(screen.getByText(/Cell verdict unavailable/)).toBeInTheDocument();
});
