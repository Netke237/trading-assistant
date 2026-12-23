import '@testing-library/jest-dom';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import Step7TradeCardPage from '../page';
import { useScanStore } from '@/lib/scanStore';
import { emptyCardEdits } from '@/lib/cardEdits';
import { usePortfolioStore } from '@/lib/portfolioStore';
import { useSettingsStore } from '@/lib/settingsStore';
import { useAutoTradeStore } from '@/lib/autoTradeStore';
import { useRiskStore } from '@/lib/riskStore';
import { api } from '@/lib/api';
import type { TradeCardData, MethodPick } from '@/types/domain';
import { decisionRegion, findInDecision } from '../../../../../test-utils/tradeCardQueries';
import { checkedScan } from '../../../../../test-utils/identityFixtures';

/** MOBILE-P0 T3b-2: no direct send, basket send or arm from Step 7 unless the
 *  backend's risk limits are loaded; "Risk limits unavailable" instead. */
const CONTRACT_KEY = 'AAA|150|2026-05-15|C';
const pick = (): MethodPick => ({ method: 'ladder', rowStockPrice: 160, rowOptionPrice: null, stopBasis: 'stock', pickedAt: '2026-09-14T10:00:00.000Z' });

jest.mock('@/lib/api', () => ({
  api: {
    getStockQuote: jest.fn().mockResolvedValue({ price: 150 }),
    getContractQuote: jest.fn().mockResolvedValue({ quoteLive: true, price: 2.5, delta: 0.45, theta: -0.09, ivRank: 45, spread: 0.1, volume: 100 }),
    postOptionOrder: jest.fn().mockResolvedValue({ order_id: 'ORD-1' }),
    deletePortfolioPosition: jest.fn().mockResolvedValue(undefined),
    recomputePlan: jest.fn(),
    getAutoTradeStatus: jest.fn().mockResolvedValue({ armed: false }),
    armAutoTrade: jest.fn().mockResolvedValue({ armed: true }),
    disarmAutoTrade: jest.fn().mockResolvedValue({ armed: false }),
    fireAutoTrade: jest.fn().mockResolvedValue({ order_id: 'ORD-AUTO' }),
  },
}));

const card = (): TradeCardData => ({
  symbol: 'AAA', company: 'AAA Inc.', price: 150, direction: 'Bullish', status: 'PASS',
  stockScore: 80, stockConfidence: 'PASS',
  stockBreakdown: { trend: 80, pullback: 80, trigger: 80, event: 80, volatility: 80 },
  contract: 'AAA 150C 05/15', contractScore: 70, contractConfidence: 'PASS',
  contractBreakdown: { dteFit: 80, delta: 65, ivAttractiveness: 55, liquidity: 75, spread: 60 },
  contractDetails: { strike: 150, expiry: '2026-05-15', right: 'C', mid: 2.5, delta: 0.45, theta: -0.09, ivRank: 45, dte: 24 },
  entry: { limit: 2.5, maxFill: 2.63, orderType: 'Limit' },
  exit: { invalidation: 138, premiumStop: 1.5, timeStopDays: 10, target: 160, targets: [] },
  rrRatio: 2.0, rrModel: 'Heston repriced', finalStatus: 'PASS',
});

function mount() {
  localStorage.clear();
  act(() => {
    useScanStore.setState({
      scanResult: checkedScan({ scan_id: 'test-scan', timestamp: '2026-09-14T10:00:00', candidates: [card()] }) as never,
      optionsCardEdits: { ...emptyCardEdits(), scanId: 'test-scan', picks: { [CONTRACT_KEY]: pick() } },
      stocksCardEdits: emptyCardEdits(), pickedContracts: {}, contractsBySymbol: {}, scanOverrides: {},
    } as never);
    usePortfolioStore.setState({ positions: [], lastSyncError: null });
    useSettingsStore.setState((s) => ({ ibkrPaper: { ...s.ibkrPaper, accountId: 'ACC', baseUrl: 'https://localhost:7499/v1/api' } }) as never);
    useAutoTradeStore.setState({ selectedBroker: null, autoMode: 'manual', armed: false, lastOrderId: null });
  });
  return render(<Step7TradeCardPage />);
}
async function selectBroker() {
  fireEvent.click(decisionRegion().getByRole('button', { name: /ibkr paper/i }));
  await findInDecision('button', { name: /place limit/i });
}

beforeEach(() => { jest.clearAllMocks(); });
afterEach(() => { useRiskStore.setState({ riskStatus: 'ready' }); });

describe.each(['loading', 'unavailable'] as const)('step-7-trade-card while riskStatus is %s', (status) => {
  it('says "Risk limits unavailable"; direct sends, basket send and Arm are disabled; no order is posted', async () => {
    useRiskStore.setState({ riskStatus: status });
    mount();
    await waitFor(() => expect(screen.getByLabelText('Edit Limit')).toBeInTheDocument());
    await selectBroker();
    expect(screen.getAllByText('Risk limits unavailable').length).toBeGreaterThan(0);
    const lmt = decisionRegion().getByRole('button', { name: /place limit/i });
    const mkt = decisionRegion().getByRole('button', { name: /right now — market/i });
    expect(lmt).toBeDisabled();
    expect(mkt).toBeDisabled();
    fireEvent.click(lmt); fireEvent.click(mkt);
    expect(decisionRegion().getByRole('button', { name: /send to broker|track basket|add .* to portfolio/i })).toBeDisabled();
    fireEvent.click(screen.getByText('Execution requirements, tracking & auto-trade'));
    fireEvent.click(decisionRegion().getByRole('button', { name: 'Armed — fire on next qualifying condition' }));
    expect(decisionRegion().getByRole('button', { name: /^Arm —/ })).toBeDisabled();
    await act(async () => {});
    expect(api.postOptionOrder).not.toHaveBeenCalled();
    expect(api.armAutoTrade).not.toHaveBeenCalled();
  });
});

it('ready: the direct sends are enabled and no unavailable message is shown', async () => {
  useRiskStore.setState({ riskStatus: 'ready' });
  mount();
  await waitFor(() => expect(screen.getByLabelText('Edit Limit')).toBeInTheDocument());
  await selectBroker();
  expect(decisionRegion().getByRole('button', { name: /place limit/i })).toBeEnabled();
  expect(screen.queryByText('Risk limits unavailable')).toBeNull();
});
