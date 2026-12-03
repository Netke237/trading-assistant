/** MOBILE-P0 T3b-2: no budget, sizing or Apply unless the backend's risk limits are loaded. */
import '@testing-library/jest-dom';
import { render, screen, fireEvent, within } from '@testing-library/react';
import { TradeCard } from '@/components/organisms/TradeCard';
import { useRiskStore } from '@/lib/riskStore';
import { useSettingsStore } from '@/lib/settingsStore';
import type { TradeCardData } from '@/types/domain';

jest.mock('@/lib/api', () => ({
  api: {
    getStructuralStop: jest.fn(), getStockQuote: jest.fn(), getContractQuote: jest.fn(),
    getFirstPassageEstimate: jest.fn(), getExitPlan: jest.fn(),
  },
}));
jest.mock('@/components/organisms/InlineChartPanel', () => ({ InlineChartPanel: () => <div /> }));
jest.mock('@/components/molecules/SymbolHeader', () => ({ SymbolHeader: () => <div /> }));
jest.mock('@/components/molecules/ScoreCardPanel', () => ({ ScoreCardPanel: () => <div /> }));
jest.mock('@/components/molecules/LabeledStatusBadge', () => ({ LabeledStatusBadge: () => <div /> }));

const plan = {
  stop: { price: 180, source: 'structural' as const, contractPrice: 2.2,
    rrModel: 'Heston repriced' as const, structuralSource: 'order_block' as const,
    structuralConfidence: 80, structuralPrice: 180, atrFloorPrice: 175, distanceDollar: 5 },
  targets: [], atr: 3.5, computedAt: '2026-10-13T12:00:00Z',
};
const planned = (): TradeCardData => ({
  symbol: 'AAPL', company: 'Apple Inc.', price: 185.2, direction: 'Bullish', status: 'PASS',
  stockScore: 82, stockConfidence: 'PASS',
  stockBreakdown: { trend: 85, pullback: 78, trigger: 72, event: 90, volatility: 65 },
  contract: 'AAPL 190C 05/15', contractScore: 70, contractConfidence: 'PASS',
  contractBreakdown: { dteFit: 80, delta: 65, ivAttractiveness: 55, liquidity: 75, spread: 60 },
  contractDetails: { strike: 190, expiry: '2026-05-15', right: 'C', mid: 5.2, delta: 0.45, theta: -0.09, ivRank: 45, dte: 24 },
  entry: { limit: 5.2, maxFill: 5.4, orderType: 'Limit' },
  exit: {
    invalidation: 179.64, premiumStop: 3.12, timeStopDays: 10, target: 200.02,
    targets: [{ id: 'tp1', stockPrice: 200.02, targetPrice: 200.02, estimatedOptionPrice: 8.0, contractsToSell: 1, status: 'PENDING', rrContribution: 1.0 }],
    exitPlan: plan,
  },
  rrRatio: 2.5, rrModel: 'Heston repriced', finalStatus: 'PASS',
});
const group = () => within(screen.getByRole('region', { name: 'Entry & position size' }));

beforeEach(() => {
  localStorage.clear();
  useSettingsStore.setState({ premiumStopPct: 0.6 });
  useRiskStore.setState({ limits: { ...useRiskStore.getState().limits, portfolioValue: 100000, maxLossPerTradePct: 0.0375 } });
});
afterEach(() => { useRiskStore.setState({ riskStatus: 'ready' }); });

describe.each(['loading', 'unavailable'] as const)('TradeCard while riskStatus is %s', (status) => {
  it('produces no budget, no recommended size, no Apply and no override editor; says why', () => {
    useRiskStore.setState({ riskStatus: status });
    render(<TradeCard data={planned()} contracts={2} />);
    fireEvent.click(screen.getByText('Risk-derived size & budget override'));
    expect(screen.getAllByText('Risk limits unavailable').length).toBeGreaterThan(0);
    expect(group().queryByText(/\$3,750/)).toBeNull();
    expect(group().queryByText(/Risk-derived size:/)).toBeNull();
    expect(screen.queryByRole('button', { name: 'Apply recommended contract size' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Set trade loss budget' })).toBeNull();
  });
});

it('ready: the budget and the risk-derived size appear', () => {
  useRiskStore.setState({ riskStatus: 'ready' });
  render(<TradeCard data={planned()} contracts={2} />);
  fireEvent.click(screen.getByText('Risk-derived size & budget override'));
  expect(group().getByText(/Risk-derived size: 12 contracts/)).toBeVisible();
  expect(screen.queryByText('Risk limits unavailable')).toBeNull();
});
