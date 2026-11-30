import '@testing-library/jest-dom';
import { render, screen, fireEvent, act } from '@testing-library/react';
import { StockSendDialog } from '@/components/organisms/StockSendDialog';
import { stockExecutionIdentity, useStockOrderOwnershipStore } from '@/lib/stockExecutionSession';
import { usePortfolioStore } from '@/lib/portfolioStore';
import { useScanStore } from '@/lib/scanStore';
import { useSettingsStore } from '@/lib/settingsStore';
import { useRiskStore } from '@/lib/riskStore';
import { api } from '@/lib/api';
import type { PositionCardData } from '@/types/stockDomain';
import type { MethodPick } from '@/types/domain';
import { ADOPTED, PASSES_NOT_ADOPTED } from '../../../../test-utils/cellVerdictFixtures';

/* STOCKS-HORIZON-T2 (T2-E): the basket's opening send needs an Adopted cell and carries its grant. */
// stockExecutionBlock() is the standing "no reviewed C4 authority" gate (always non-null); it is what these
// tests step around so the T2 cell grant path itself is what is exercised.
jest.mock('@/lib/stockExecutionSession', () => ({
  ...jest.requireActual('@/lib/stockExecutionSession'), stockExecutionBlock: jest.fn(() => null),
}));
jest.mock('@/lib/api', () => ({
  api: { getBrokerStatus: jest.fn().mockResolvedValue({}), postStockOrder: jest.fn(), deletePortfolioPosition: jest.fn() },
}));

const pick: MethodPick = { method: 'monte_carlo', rowStockPrice: 197.5, rowOptionPrice: 6.24, stopBasis: 'stock', pickedAt: '2026-09-14T10:00:00.000Z' };
const card = (extra: Partial<PositionCardData>): PositionCardData => ({
  symbol: 'AAPL', company: 'AAPL', price: 100, direction: 'Bullish',
  strategy: { strategy: 'pullback_ema', entry_price: 100, stop_price: 95, target_price: 110, rr_ratio: 2, atr: 2, detail: {} },
  backtest: { n_trades: 20, win_rate: 0.6, total_return_pct: 10, max_drawdown_pct: -5, expectancy: 0.5, sharpe: 1.2, confidence: 70, passes_gate: true, summary_text: '' },
  stock_score: 80, stock_status: 'PASS', shares: 10, dollar_risk: 50, dollar_size: 1000, confidence: 70, confidence_text: null, ...extra,
});
const originalFetch = global.fetch;

function open(c: PositionCardData) {
  useScanStore.setState({
    stockScanResult: { scan_id: 'stk-1', timestamp: '2026-09-14T09:00:00Z', candidates: [c] } as never,
    stocksCardEdits: { scanId: 'stk-1', picks: { AAPL: pick }, invalidation: {}, premiumStop: {}, entryLimit: {}, maxLossOverride: {} },
  });
  const state = useScanStore.getState();
  useScanStore.setState({ stockBasketSources: { AAPL: stockExecutionIdentity(state, 'AAPL') }, stockExecution: {} });
  render(<StockSendDialog cards={[c]} onClose={jest.fn()} onSubmit={jest.fn()} />);
  fireEvent.click(screen.getByRole('button', { name: /ibkr paper/i }));
}

beforeEach(() => {
  jest.clearAllMocks();
  useRiskStore.setState({ riskStatus: 'ready' });
  useStockOrderOwnershipStore.setState({ bySymbol: {} });
  usePortfolioStore.setState({ positions: [] });
  useSettingsStore.setState({ ibkrPaper: { baseUrl: 'https://localhost', accountId: 'ACC' } } as never);
  global.fetch = jest.fn(async (_u, init) => ({ ok: true, status: 201, json: async () => (init?.body ? JSON.parse(String(init.body)) : {}) })) as unknown as typeof fetch;
  (api.postStockOrder as jest.Mock).mockResolvedValue({ order_id: 'ORD-1', status: 'Submitted' });
});
afterEach(() => { global.fetch = originalFetch; });

it('an Unvalidated cell blocks the opening send and says why', () => {
  open(card({ cell_verdict: PASSES_NOT_ADOPTED, cell_grant: null }));
  expect(screen.getByText(/cell is not Adopted/)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /submit 1 order/i })).toBeDisabled();
  expect(api.postStockOrder).not.toHaveBeenCalled();
});

it('an Adopted cell sends the opening order with its grant', async () => {
  open(card({ cell_verdict: ADOPTED, cell_grant: 'grant.sig' }));
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: /submit 1 order/i })); });
  expect((api.postStockOrder as jest.Mock).mock.calls[0][0]).toMatchObject({ effect: 'OPEN', symbol: 'AAPL', cell_grant: 'grant.sig' });
});
