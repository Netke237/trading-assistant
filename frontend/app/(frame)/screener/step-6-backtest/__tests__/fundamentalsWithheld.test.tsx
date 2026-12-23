import '@testing-library/jest-dom';
import { render, screen } from '@testing-library/react';
import Page from '../page';
import { useScanStore } from '@/lib/scanStore';
import { useScanParamsStore } from '@/lib/scanParamsStore';

jest.mock('next/navigation', () => ({ useRouter: () => ({ push: jest.fn() }) }));
jest.mock('@/components/organisms/StockPositionCard', () => ({ StockPositionCard: () => <div /> }));
jest.mock('@/components/organisms/StockSendDialog', () => ({ StockSendDialog: () => <div /> }));
jest.mock('@/components/organisms/DirectSendNotesPanel', () => ({ DirectSendNotesPanel: () => <div /> }));
jest.mock('@/components/atoms/WatchStar', () => ({ WatchStar: () => <span /> }));
jest.mock('@/components/organisms/SavedScanReportInspector', () => ({ SavedScanReportInspector: () => <div /> }));

test('the health cell of a withheld score shows a dash with the withheld explanation', () => {
  useScanParamsStore.setState({ eventFilter: 'include' });
  useScanStore.setState({
    stockScanResult: { scan_id: 's', timestamp: 't', rejected: [], candidates: [{
      symbol: 'AAPL', company: 'AAPL', price: 100, direction: 'Bullish',
      strategy: { strategy: 'pullback_ema', entry_price: 100, stop_price: 95, target_price: 110, rr_ratio: 2, atr: 1, detail: {} },
      backtest: { n_trades: 18, win_rate: .6, total_return_pct: 10, max_drawdown_pct: -5, expectancy: 1, sharpe: 1, confidence: 60, passes_gate: true, summary_text: 'summary' },
      stock_score: 70, stock_status: 'CAUTION', shares: 10, dollar_risk: 50, dollar_size: 1000,
      confidence: null, confidence_text: null, next_event_days: 30, sector_rs_pct: 0,
      fundamentals: { score: null, quality_label: null, risk_label: null, growth_score: null, quality_score: null, risk_score: null, safety_flags: [], detail: {} },
    }] } as never,
    stockScanRequest: { strategy: 'pullback_ema', bt_min_trades: 10, bt_min_win_rate: 0.4 } as never,
    stockScanFeedback: { error: null, notice: null },
    selectedSymbol: null, stockBasket: [], stockScanAt: null,
  });
  render(<Page />);
  const tooltip = screen.getByText('Overall fundamental health, 0–100 — withheld: a growth, quality or risk group has no usable filing data, or equity is negative.');
  expect(tooltip.parentElement).toHaveTextContent(/^—Overall/);
});
