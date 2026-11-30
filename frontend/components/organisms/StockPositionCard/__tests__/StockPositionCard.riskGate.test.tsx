/** MOBILE-P0 T3b-2: no concentration verdict, share-apply or broker send unless
 *  the backend's risk limits are loaded; "Risk limits unavailable" instead. */
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { StockPositionCard } from '@/components/organisms/StockPositionCard';
import { usePortfolioStore } from '@/lib/portfolioStore';
import { useSettingsStore } from '@/lib/settingsStore';
import { useScanStore } from '@/lib/scanStore';
import { useRiskStore } from '@/lib/riskStore';
import { api } from '@/lib/api';
import type { PositionCardData, StockExitPlan } from '@/types/stockDomain';
import type { MethodPick } from '@/types/domain';

jest.mock('@/lib/api', () => ({
  api: {
    getBrokerStatus: jest.fn().mockResolvedValue({}),
    getStockFirstPassage: jest.fn(), getStructuralStop: jest.fn(), getStockExitPlan: jest.fn(),
    postStockOrder: jest.fn(),
  },
}));
jest.mock('@/components/organisms/StockAutoTradeArm', () => ({ StockAutoTradeArm: () => null }));
jest.mock('@/components/molecules/MarketSentiment', () => ({ MarketSentiment: () => null }));
jest.mock('@/components/molecules/FundamentalHealthCard', () => ({ FundamentalHealthCard: () => null }));

const pick = (): MethodPick => ({ method: 'ladder', rowStockPrice: 242.97, rowOptionPrice: null, stopBasis: 'stock', pickedAt: '2026-09-14T10:00:00.000Z' });
const card = (): PositionCardData => ({
  symbol: 'AAPL', company: 'Apple Inc.', price: 211.59, direction: 'Bullish',
  strategy: { strategy: 'pullback_ema', entry_price: 211.59, stop_price: 195.90, target_price: 242.97, rr_ratio: 2, atr: 5, detail: {}, targets: [242.97] },
  backtest: { n_trades: 20, win_rate: 0.6, total_return_pct: 12, max_drawdown_pct: 5, expectancy: 0.4, sharpe: 1.2, confidence: 0.7, passes_gate: true, summary_text: 'ok' },
  stock_score: 80, stock_status: 'PASS', shares: 30, dollar_risk: 150, dollar_size: 4500,
  confidence: 0.7, confidence_text: 'High', sentiment: null, fundamentals: null,
});
const plan = (): StockExitPlan => ({
  stop: { price: 195.90, source: 'structural', structuralSource: 'swing_low', structuralConfidence: 60, structuralPrice: 195.90, atrFloorPrice: 194.0, distanceDollar: 15.69, riskPerShare: 15.69, probability: 0.34, expectedDays: 6 },
  targets: [{ rrRatio: 2, arithmeticPrice: 242.97, price: 242.97, tpSource: 'arithmetic', structuralPrice: null, distanceDollar: null, toleranceDollar: 0.9, rewardPerShare: 31.38, probability: 0.41, expectedDays: 7, qualityGood: true, qualityReasons: [] }],
  atr: 5.0, recommendedShares: 239, riskBudget: 3750.0, daysBasis: 'trading', horizonDays: 10, modelCaveat: null, race: null,
});

beforeEach(() => {
  usePortfolioStore.setState({ positions: [], lastSyncError: null });
  useSettingsStore.setState({ ibkrPaper: { baseUrl: 'https://localhost:7499/v1/api', accountId: 'ACC' } } as never);
  useScanStore.setState({
    stockScanResult: { scan_id: 'stk-1', timestamp: '2026-09-14T09:00:00Z' } as never,
    stocksCardEdits: { scanId: 'stk-1', picks: { AAPL: pick() }, invalidation: {}, premiumStop: {}, entryLimit: {}, maxLossOverride: {} },
  });
  (api.getStockExitPlan as jest.Mock).mockResolvedValue(plan());
  useRiskStore.setState({ limits: { ...useRiskStore.getState().limits, portfolioValue: 100000, maxSingleStockPositionPct: 0.2 } });
});
afterEach(() => { useRiskStore.setState({ riskStatus: 'ready' }); jest.clearAllMocks(); });

async function withPlan() {
  render(<StockPositionCard card={card()} strategyKey="pullback_ema" />);
  fireEvent.click(screen.getByText('Arithmetic plan'));
  await waitFor(() => expect(screen.getByText('RISK/SHARE')).toBeTruthy());
}

describe.each(['loading', 'unavailable'] as const)('StockPositionCard while riskStatus is %s', (status) => {
  beforeEach(() => { useRiskStore.setState({ riskStatus: status }); });

  it('shows "Risk limits unavailable": no concentration verdict and no Apply-shares action', async () => {
    await withPlan();
    expect(screen.getByText('Risk limits unavailable')).toBeInTheDocument();
    expect(screen.queryByText(/^Concentration:/)).toBeNull();
    expect(screen.queryByText('Apply 239 shares')).toBeNull();
  });

  it('disables the broker Limit and Market sends and sends nothing', () => {
    render(<StockPositionCard card={card()} strategyKey="pullback_ema" />);
    fireEvent.click(screen.getByRole('button', { name: /ibkr paper/i }));
    const lmt = screen.getByRole('button', { name: /limit @/i });
    const mkt = screen.getByRole('button', { name: /market order/i });
    expect(lmt).toBeDisabled();
    expect(mkt).toBeDisabled();
    fireEvent.click(lmt);
    expect(api.postStockOrder).not.toHaveBeenCalled();
  });
});

it('ready: the concentration verdict and Apply appear and the sends are enabled', async () => {
  await withPlan();
  expect(screen.queryByText('Risk limits unavailable')).toBeNull();
  expect(screen.getByText(/^Concentration:/)).toBeInTheDocument();
  expect(screen.getByText('Apply 239 shares')).toBeInTheDocument();
});

it('ready: the broker sends are enabled', () => {
  render(<StockPositionCard card={card()} strategyKey="pullback_ema" />);
  fireEvent.click(screen.getByRole('button', { name: /ibkr paper/i }));
  expect(screen.getByRole('button', { name: /limit @/i })).toBeEnabled();
});
