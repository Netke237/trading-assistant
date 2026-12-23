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
import { UNVERIFIED_REASON } from '@/lib/contractIdentityGate';
import type { MethodPick, OptionContract, TradeCardData } from '@/types/domain';
import {
  basketDialog, confirmReview, decisionRegion, findInDecision,
} from '../../../../../test-utils/tradeCardQueries';
import { blockedCard, checkedCard } from '../../../../../test-utils/identityFixtures';

/*
 * #936 desktop block — Step 7 refuses every action on a conflicting or
 * unverified contract. Each refusal is asserted on the button AND on what
 * reaches the server: `forceClick` calls the handler behind a disabled button,
 * because a disabled button is not the only guard.
 */

jest.mock('@/lib/api', () => ({
  api: {
    getStockQuote: jest.fn(),
    getContractQuote: jest.fn(),
    postOptionOrder: jest.fn(),
    deletePortfolioPosition: jest.fn(),
    recomputePlan: jest.fn(),
    getAutoTradeStatus: jest.fn(),
    armAutoTrade: jest.fn(),
    disarmAutoTrade: jest.fn(),
    fireAutoTrade: jest.fn(),
    getExitPlan: jest.fn(),
    getFirstPassageEstimate: jest.fn(),
    getStructuralStop: jest.fn(),
  },
}));

const CONFLICT = "This contract's expiry did not match its other saved details, so it cannot be quoted, tracked or ordered. Run a new scan.";

function makeCard(symbol: string, extra: Partial<TradeCardData> = {}): TradeCardData {
  return {
    symbol, company: `${symbol} Inc.`, price: 150, direction: 'Bullish', status: 'PASS',
    stockScore: 80, stockConfidence: 'PASS',
    stockBreakdown: { trend: 80, pullback: 80, trigger: 80, event: 80, volatility: 80 },
    contract: `${symbol} 150C 05/15`, contractScore: 70, contractConfidence: 'PASS',
    contractBreakdown: { dteFit: 80, delta: 65, ivAttractiveness: 55, liquidity: 75, spread: 60 },
    contractDetails: { strike: 150, expiry: '2026-05-15', right: 'C', mid: 2.5, delta: 0.45, theta: -0.09, ivRank: 45, dte: 24 },
    entry: { limit: 2.5, maxFill: 2.63, orderType: 'Limit' },
    exit: { invalidation: 140, premiumStop: 1.5, timeStopDays: 10, target: 160, targets: [] },
    rrRatio: 2.0, rrModel: 'Heston repriced', finalStatus: 'PASS', earningsDays: 120, isEtf: true,
    regimeGate: { headwindCautionPct: -15, headwindRejectPct: -40 },
    ...extra,
  };
}

const OTHER_ID = 'AAA|155|2026-05-15|C';
const otherRow = {
  id: OTHER_ID, strike: 155, expiry: '2026-05-15', right: 'C', price: 2.0, spread: 0.1, delta: 0.4,
  theta: -0.08, ivRank: 40, iv: 0.3, ivPercentile: 40, dte: 24, score: 72, contractConfidence: 'PASS',
} as unknown as OptionContract;

const spreadLeg = (strike: number, action: string) => ({
  strike, right: 'C', expiry: '2026-05-15', qty: 1, action, bid: 1, ask: 1.2, delta: 0.4,
});
const SPREAD = { spreadType: 'vertical', legs: [spreadLeg(150, 'BUY'), spreadLeg(160, 'SELL')] } as never;

const pick = (): MethodPick => ({
  method: 'ladder', rowStockPrice: 160, rowOptionPrice: null, stopBasis: 'stock', pickedAt: '2026-09-14T10:00:00.000Z',
});

function scan(cards: TradeCardData[], checked: boolean) {
  return {
    scan_id: 'test-scan', timestamp: new Date().toISOString(), candidates: cards, rejected: [],
    identity_checked: checked,
  };
}

function mount(
  cards: TradeCardData[],
  { checked = true, pickedContracts = {}, rows = {} }: {
    checked?: boolean; pickedContracts?: Record<string, string>; rows?: Record<string, OptionContract[]>;
  } = {},
) {
  localStorage.clear();
  act(() => {
    useScanStore.setState({
      scanResult: scan(cards, checked),
      optionsCardEdits: {
        ...emptyCardEdits(), scanId: 'test-scan',
        picks: {
          'AAA|150|2026-05-15|C': pick(), 'AAA|155|2026-05-15|C': pick(), 'BBB|150|2026-05-15|C': pick(),
        },
      },
      stocksCardEdits: emptyCardEdits(),
      pickedContracts, contractsBySymbol: rows, scanOverrides: {},
    } as never);
    usePortfolioStore.setState({ positions: [], lastSyncError: null });
    useSettingsStore.setState((s) => ({
      ibkrPaper: { ...s.ibkrPaper, accountId: 'ACC', baseUrl: 'https://localhost:7499/v1/api' },
    }) as never);
    useAutoTradeStore.setState({ selectedBroker: 'ibkr_paper', autoMode: 'armed', armed: false, lastOrderId: null });
  });
  return render(<Step7TradeCardPage />);
}

/** Run a button's React handler even though the button is disabled. */
function forceClick(el: HTMLElement) {
  const key = Object.keys(el).find((k) => k.startsWith('__reactProps'))!;
  const props = (el as unknown as Record<string, { onClick: (e: unknown) => void }>)[key];
  act(() => { props!.onClick({ preventDefault() {}, stopPropagation() {} }); });
}

const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

const originalFetch = global.fetch;
const posts = (path: string) => (global.fetch as jest.Mock).mock.calls
  .filter(([url, init]) => String(url).endsWith(path) && init?.method === 'POST')
  .map(([, init]) => JSON.parse(String(init.body)));

beforeEach(() => {
  jest.clearAllMocks();
  useRiskStore.setState({ riskStatus: 'ready' });
  (api.getStockQuote as jest.Mock).mockResolvedValue({ price: 150 });
  (api.getContractQuote as jest.Mock).mockResolvedValue({
    quoteLive: true, price: 2.5, delta: 0.45, theta: -0.09, ivRank: 45, spread: 0.1, volume: 100,
  });
  (api.postOptionOrder as jest.Mock).mockResolvedValue({ order_id: 'ORD-1' });
  (api.getAutoTradeStatus as jest.Mock).mockResolvedValue({ armed: false });
  (api.fireAutoTrade as jest.Mock).mockResolvedValue({ order_id: 'ORD-AUTO' });
  (api.armAutoTrade as jest.Mock).mockResolvedValue({ armed: true });
  (api.getStructuralStop as jest.Mock).mockResolvedValue(null);
  (api.recomputePlan as jest.Mock).mockResolvedValue({
    entry: { limit: 2.0, maxFill: 2.1, orderType: 'Limit' },
    exit: { invalidation: 140, premiumStop: 1.2, timeStopDays: 10, target: 160, targets: [] },
    rrRatio: 2.0, rrModel: 'Heston repriced',
  });
  global.fetch = jest.fn().mockImplementation(async (url: string, init?: RequestInit) => {
    if (String(url).endsWith('/api/portfolio/preview') && init?.method === 'POST') {
      const body = JSON.parse(String(init.body));
      return { ok: true, status: 200, json: async () => ({ fingerprint: `v1:${body.recId}`, position: { ...body, id: '', createdAt: '' }, differences: [] }) };
    }
    return { ok: true, status: 201, json: async () => (init?.body ? JSON.parse(String(init.body)) : {}) };
  }) as unknown as typeof fetch;
});
afterEach(() => { global.fetch = originalFetch; });

const limitButton = () => decisionRegion().getByRole('button', { name: /^place limit/i });
const marketButton = () => decisionRegion().getByRole('button', { name: /right now — market/i });
const trackButton = () => decisionRegion().getByRole('button', { name: /^track basket/i });
const pinButton = () => screen.getByRole('button', { name: /pin to basket|pinned/i });
const armButton = () => decisionRegion().getByRole('button', { name: /^Arm —/ });

/** Every send, pin and arm control is off with `reason`, and calling the
 *  handlers anyway reaches nothing. */
async function expectAllRefused(reason: string) {
  await settle();
  for (const button of [limitButton(), marketButton(), armButton(), trackButton(), pinButton()]) {
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute('title', reason);
    forceClick(button);
    await settle();
  }
  expect(screen.queryByRole('region', { name: 'Broker order review' })).not.toBeInTheDocument();
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  expect(pinButton()).toHaveAttribute('aria-pressed', 'false');
  expect(limitButton()).toHaveTextContent(/^Place Limit$/);
  expect(screen.queryByText('What Track basket and direct sends will submit')).not.toBeInTheDocument();
  expect(screen.getAllByText(reason).length).toBeGreaterThan(0);
  expect(posts('/api/portfolio/preview')).toEqual([]);
  expect(posts('/api/portfolio')).toEqual([]);
  expect(api.postOptionOrder).not.toHaveBeenCalled();
  expect(api.armAutoTrade).not.toHaveBeenCalled();
}

describe('step 7 — a conflicting primary contract', () => {
  it('control: a checked, clear card quotes and offers every action', async () => {
    mount([checkedCard(makeCard('AAA'))]);
    await waitFor(() => expect(limitButton()).toBeEnabled());
    expect(marketButton()).toBeEnabled();
    expect(armButton()).toBeEnabled();
    expect(pinButton()).toBeEnabled();
    expect(api.getContractQuote).toHaveBeenCalled();
    expect(screen.getByText('What Track basket and direct sends will submit')).toBeInTheDocument();
    fireEvent.click(pinButton());
    expect(trackButton()).toBeEnabled();
  });

  it('refuses quote, pin, track, send and arm', async () => {
    mount([blockedCard(makeCard('AAA'))]);
    await expectAllRefused(CONFLICT);
    expect(api.getContractQuote).not.toHaveBeenCalled();
  });

  it('refuses the same on a scan saved before the check, with the unverified reason', async () => {
    mount([makeCard('AAA')], { checked: false });
    await expectAllRefused(UNVERIFIED_REASON);
    expect(api.getContractQuote).not.toHaveBeenCalled();
  });

  it('refuses Track basket on the shown blocked card although the basket holds a clear one', async () => {
    mount([checkedCard(makeCard('BBB')), blockedCard(makeCard('AAA'))]);
    await settle();
    fireEvent.click(pinButton());
    fireEvent.click(screen.getByRole('button', { name: /next candidate/i }));
    await settle();
    expect(trackButton()).toBeDisabled();
    expect(trackButton()).toHaveAttribute('title', CONFLICT);
    forceClick(trackButton());
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it.each([
    ['a stored pick whose row is not loaded', { AAA: OTHER_ID }, {}],
    ['a pick equal to the blocked primary', { AAA: 'AAA 150C 05/15' },
      { AAA: [{ ...otherRow, id: 'AAA 150C 05/15', strike: 150 }] }],
  ])('%s does not unblock it', async (_name, pickedContracts, rows) => {
    mount([blockedCard(makeCard('AAA'))], { pickedContracts, rows });
    await expectAllRefused(CONFLICT);
    expect(api.getContractQuote).not.toHaveBeenCalled();
  });

  it('a different loaded Step 6 row is actionable as today', async () => {
    mount([blockedCard(makeCard('AAA'))], { pickedContracts: { AAA: OTHER_ID }, rows: { AAA: [otherRow] } });
    await waitFor(() => expect(limitButton()).toBeEnabled());
    expect(marketButton()).toBeEnabled();
    expect(armButton()).toBeEnabled();
    expect(pinButton()).toBeEnabled();
    expect((api.getContractQuote as jest.Mock).mock.calls[0]![1]).toBe(155);
    fireEvent.click(limitButton());
    await confirmReview();
    await waitFor(() => expect(api.postOptionOrder).toHaveBeenCalledTimes(1));
  });

  it('prices nothing: Check structure runs stock-only, Monte Carlo and Arithmetic are off', async () => {
    mount([blockedCard(makeCard('AAA'))]);
    await settle();
    const check = screen.getByRole('button', { name: /check structure/i });
    fireEvent.click(check);
    await settle();
    expect(api.getStructuralStop).toHaveBeenCalledTimes(1);
    const request = (api.getStructuralStop as jest.Mock).mock.calls[0]![0];
    expect(Object.keys(request).sort()).toEqual(['direction', 'stock_price', 'symbol']);
    // The Arithmetic card is mounted but hidden until compared.
    const arithmetic = document.querySelector('[data-method-card="arithmetic"]')!;
    const compute = [...arithmetic.querySelectorAll('button')].find((b) => /comput/i.test(b.textContent ?? ''))!;
    for (const button of [screen.getByRole('button', { name: /run monte carlo estimate/i }), compute]) {
      expect(button).toBeDisabled();
      expect(button).toHaveAttribute('title', CONFLICT);
      forceClick(button);
      await settle();
    }
    expect(api.getContractQuote).not.toHaveBeenCalled();
    expect(api.getExitPlan).not.toHaveBeenCalled();
    expect(api.getFirstPassageEstimate).not.toHaveBeenCalled();
    expect(api.getStructuralStop).toHaveBeenCalledTimes(1);
  });

  it('keeps Fire now and Disarm for an already-armed order while refusing the card', async () => {
    (api.getAutoTradeStatus as jest.Mock).mockResolvedValue({ armed: true, direction: 'Bullish', symbol: 'AAA' });
    mount([blockedCard(makeCard('AAA'))]);
    const fire = await findInDecision('button', { name: /fire now/i });
    expect(fire).toBeEnabled();
    expect(decisionRegion().getByRole('button', { name: /disarm/i })).toBeEnabled();
    fireEvent.click(fire);
    await waitFor(() => expect(api.fireAutoTrade).toHaveBeenCalledTimes(1));
  });

  it('a review opened before the block can neither be sent nor refreshed', async () => {
    mount([checkedCard(makeCard('AAA'))]);
    await waitFor(() => expect(limitButton()).toBeEnabled());
    await settle();
    fireEvent.click(limitButton());
    const send = await screen.findByRole('button', { name: /^Send to / });
    const quotes = (api.getContractQuote as jest.Mock).mock.calls.length;
    const previews = posts('/api/portfolio/preview').length;
    act(() => { useScanStore.setState({ scanResult: scan([makeCard('AAA')], false) } as never); });
    await settle();
    expect(send).toBeDisabled();
    forceClick(send);
    await settle();
    fireEvent.click(screen.getByRole('button', { name: /refresh/i, hidden: false }));
    await settle();
    expect((api.getContractQuote as jest.Mock).mock.calls.length).toBe(quotes);
    expect(posts('/api/portfolio/preview')).toHaveLength(previews);
    expect(posts('/api/portfolio')).toEqual([]);
    expect(api.postOptionOrder).not.toHaveBeenCalled();
  });

  it('the Track dialog refuses a basket row that became the blocked primary', async () => {
    // Pinned as the user's own pick (actionable), then the pick goes away.
    mount([blockedCard(makeCard('AAA')), checkedCard(makeCard('BBB'))],
      { pickedContracts: { AAA: OTHER_ID }, rows: { AAA: [otherRow] } });
    await waitFor(() => expect(pinButton()).toBeEnabled());
    fireEvent.click(pinButton());
    act(() => { useScanStore.setState({ pickedContracts: {} } as never); });
    fireEvent.click(screen.getByRole('button', { name: /next candidate/i }));
    await settle();
    fireEvent.click(pinButton());
    fireEvent.click(trackButton());
    await settle();
    const confirm = basketDialog().getByRole('button', { name: /add 2 to portfolio/i });
    expect(basketDialog().getByText(CONFLICT)).toBeInTheDocument();
    expect(confirm).toBeDisabled();
    expect(confirm).toHaveAttribute('title', CONFLICT);
    forceClick(confirm);
    await settle();
    expect(posts('/api/portfolio/preview').map((b) => b.symbol)).toEqual(['BBB']);
    expect(posts('/api/portfolio')).toEqual([]);
  });

  it('a pick on a blocked SPREAD card quotes the picked row but cannot pin, track, send or arm', async () => {
    mount([blockedCard(makeCard('AAA', SPREAD))], { pickedContracts: { AAA: OTHER_ID }, rows: { AAA: [otherRow] } });
    await waitFor(() => expect(api.getContractQuote).toHaveBeenCalled());
    await waitFor(() => expect(screen.getByRole('button', { name: /^track basket/i })).toBeInTheDocument());
    await expectAllRefused(CONFLICT);
  });
});
