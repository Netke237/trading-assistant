import '@testing-library/jest-dom';
import { render, screen, fireEvent, waitFor, act, within } from '@testing-library/react';
import Step7TradeCardPage from '../page';
import TradeCardContextRail from '../../../@contextRail/screener/step-7-trade-card/page';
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

// The context rail is rendered beside the page in the rail tests; its hydration
// gate and quick-look cards are not what they are about.
jest.mock('@/components/organisms/ScreenerStepGate', () => ({
  ScreenerStepGate: ({ children }: { children: unknown }) => children,
}));
jest.mock('@/components/organisms/ContextRail/QuickLook', () => ({ RailQuickLook: () => null }));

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
    getIvThresholds: jest.fn(() => Promise.reject(new Error('offline'))),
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

/* ── Display (#936 part B). The figures below are sentinels: each appears on a
 * clear card and nowhere on a blocked one. ──────────────────────────────── */

const ALT = {
  symbol: 'AAA', strike: 145, expiry: '2026-05-15', right: 'C', dte: 31, mid: 3.1,
  delta: 0.58, theta: -0.17, ivRank: 71, score: 63, contractConfidence: 'PASS',
  contractBreakdown: { dteFit: 80, delta: 65, ivAttractiveness: 55, liquidity: 75, spread: 60 },
  rrRatio: 1.7, rrModel: 'Heston repriced', reason: 'Cheaper premium',
};

function figures(extra: Partial<TradeCardData> = {}): TradeCardData {
  return makeCard('AAA', {
    contractDetails: { strike: 150, expiry: '2026-05-15', right: 'C', mid: 2.5, delta: 0.47, theta: -0.13, ivRank: 67, dte: 24 },
    entry: { limit: 2.61, maxFill: 2.74, orderType: 'Limit' },
    exit: {
      invalidation: 140, premiumStop: 1.57, timeStopDays: 10, target: 160,
      rrRiskBasis: 'full_premium',
      targets: [{ id: 'tp1', stockPrice: 160, targetPrice: 160, estimatedOptionPrice: 3.79, rrContribution: 1.23, contractsToSell: 1 }],
      exitPlan: {
        computedAt: '2026-05-01T10:00:00.000Z', atr: 2,
        stop: {
          price: 138.5, source: 'structural', contractPrice: 0.97, rrModel: 'Heston repriced',
          structuralSource: null, structuralConfidence: null, structuralPrice: null,
          atrFloorPrice: 137, distanceDollar: null,
        },
        targets: [],
      },
    } as never,
    alternatives: [ALT] as never,
    ...extra,
  });
}

const blockedAlt = <T extends TradeCardData>(card: T): T => {
  const id = checkedCard(card).contractIdentity!;
  return {
    ...card,
    contractIdentity: { ...id, alternatives: [{ summary: 'conflict', legs: [], summaryParts: ['expiry'] }] },
  };
};

const cardRoot = () => document.querySelector('[data-presentation="options-v2"]') as HTMLElement;
const finalStatus = () => cardRoot().querySelector('[data-identity="final-status"]') as HTMLElement;
const details = () => within(screen.getByRole('region', { name: 'Contract Details' }));
const cell = (label: string) => details().getByText(label).nextElementSibling!.textContent;
/** The value beside a key/value label, anywhere in `root`. */
const kv = (label: string | RegExp, root: HTMLElement = cardRoot()) =>
  within(root).getAllByText(label)[0]!.nextElementSibling!.textContent;

// `$1.50` is the premium stop as a clear card shows it (global 60% of the live
// mid); a blocked card has no quote, so its own would be the scan's `1.57`.
const SENTINELS = ['0.47', '0.13', '2.61', '2.74', '3.79', '0.97', '1.2x', '$250'];

describe('step 7 — what a conflicting contract shows', () => {
  it('control: the clear card prints the sentinel figures', async () => {
    mount([checkedCard(figures())]);
    await settle();
    const text = cardRoot().textContent!;
    for (const figure of [...SENTINELS, '$1.50']) expect(text).toContain(figure);
    expect(finalStatus()).toHaveTextContent('PASS');
    expect(screen.queryByText('Contract blocked')).not.toBeInTheDocument();
    expect(text).not.toMatch(/BLOCKED|UNVERIFIED/);
  });

  it('keeps the saved identity, Mid and DTE, shows BLOCKED and dashes every contract figure', async () => {
    mount([blockedCard(figures())]);
    await settle();
    expect(screen.getByText('Contract blocked')).toBeInTheDocument();
    expect(screen.getByText('$150 Call')).toBeInTheDocument();
    expect(screen.getByText('Expires 15 May 2026')).toBeInTheDocument();
    expect(screen.getByText('24 days to expiry · Option mid $2.50 / share')).toBeInTheDocument();
    expect(finalStatus()).toHaveTextContent('BLOCKED');
    expect(finalStatus()).not.toHaveTextContent(/PASS|CAUTION|REJECT/);
    expect(screen.getAllByText(`BLOCKED — ${CONFLICT}`).length).toBeGreaterThan(0);
    expect([cell('Strike'), cell('Expiry'), cell('Right'), cell('Mid'), cell('DTE')])
      .toEqual(['$150', '2026-05-15', 'Call', '$2.50', '24d']);
    expect(details().getByText('AAA 150C 05/15')).toBeInTheDocument();
    expect([cell('Delta'), cell('Theta / day'), cell('IV rank'), cell('Capital at risk')])
      .toEqual(['—', '—', '—', '—']);
    expect(kv('Premium stop')).toBe('—');
    expect(screen.getByText('Loss: —')).toBeInTheDocument();
    expect(screen.getByText('Remaining: —')).toBeInTheDocument();
    expect(kv('Limit')).toBe('—');
    expect(screen.getByText('Order type Limit · Max fill —')).toBeInTheDocument();
    expect(kv('Full-premium exposure')).toBe('—');
    expect(cardRoot()).not.toHaveTextContent('70/100');
    // Stock-level figures stay.
    expect(screen.getByRole('button', { name: 'Edit Invalidation' })).toHaveTextContent('$140.00');
    const ladder = screen.getByRole('table', { name: 'Ladder targets', hidden: true });
    const row = ladder.querySelector('[data-target-row]')!;
    expect(row.querySelector('[data-field="stock"]')).toHaveTextContent('$160.00');
    for (const field of ['option', 'outcome', 'outcome-rung']) {
      expect(row.querySelector(`[data-field="${field}"]`)!.textContent).toMatch(/^—/);
    }
    expect(cardRoot().querySelector('[data-field="rr"]')!.textContent).toBe('—');
    for (const figure of [...SENTINELS, '1.57', '1.50']) expect(cardRoot().textContent).not.toContain(figure);
  });

  it('a blocked alternative keeps its name, DTE and Mid, and loses score, Δ, θ, IV, R/R and note', async () => {
    mount([blockedAlt(figures())]);
    await settle();
    fireEvent.click(screen.getByRole('button', { name: /alternative contracts/i }));
    const row = screen.getByText('AAA 145C 2026-05-15').closest('[data-alternative]') as HTMLElement;
    expect(row).toHaveTextContent('DTE 31');
    expect(kv('Mid', row)).toBe('$3.10');
    expect(within(row).getByText('BLOCKED')).toBeInTheDocument();
    expect(within(row).getByText(CONFLICT)).toBeInTheDocument();
    for (const label of ['Δ', 'θ', 'IV rank', 'R/R']) expect(kv(label, row)).toBe('—');
    expect(row).not.toHaveTextContent(/63|PASS|Cheaper premium/);
  });

  it('a clear alternative on a blocked card stays as it is', async () => {
    mount([blockedCard(figures())]);
    await settle();
    fireEvent.click(screen.getByRole('button', { name: /alternative contracts/i }));
    const row = screen.getByText('AAA 145C 2026-05-15').closest('[data-alternative]') as HTMLElement;
    expect(kv('Δ', row)).toBe('0.58');
    expect(row).toHaveTextContent('Cheaper premium');
    expect(row).not.toHaveTextContent('BLOCKED');
  });

  it('an unverified card stays fully visible, with its badge and an amber note', async () => {
    mount([figures()], { checked: false });
    await settle();
    expect(finalStatus()).toHaveTextContent('PASS');
    expect(screen.getAllByText(`UNVERIFIED — ${UNVERIFIED_REASON}`).length).toBeGreaterThan(0);
    expect(screen.queryByText('Contract blocked')).not.toBeInTheDocument();
    const text = cardRoot().textContent!;
    expect(text).not.toContain('BLOCKED');
    for (const figure of SENTINELS) expect(text).toContain(figure);
  });

  const SPREAD_FIGURES = {
    ...(SPREAD as object), netDebitCredit: -4.17, maxProfit: 583.25, maxLoss: 417.75, breakeven: 154.17,
  } as Partial<TradeCardData>;
  const spreadPanel = () => screen.getByText(/^Spread Legs —/).closest('section') as HTMLElement;
  const SUMMARY = ['Net debit / credit', 'Max profit', 'Max loss', 'Breakeven'];

  it('a pick on a blocked spread card leaves the legs BLOCKED and the four spread figures dashed', async () => {
    mount([blockedCard(makeCard('AAA', SPREAD_FIGURES))], { pickedContracts: { AAA: OTHER_ID }, rows: { AAA: [otherRow] } });
    await waitFor(() => expect(cardRoot()).not.toBeNull());
    await settle();
    expect(finalStatus()).not.toHaveTextContent('BLOCKED');
    expect(within(spreadPanel()).getAllByText('BLOCKED')).toHaveLength(2);
    expect(within(spreadPanel()).getByText(CONFLICT)).toBeInTheDocument();
    expect(SUMMARY.map((l) => kv(l, spreadPanel()))).toEqual(['—', '—', '—', '—']);
    expect(spreadPanel()).toHaveTextContent('$160');
    expect(cardRoot()).not.toHaveTextContent(/4\.17|583\.25|417\.75|154\.17/);
  });

  it('an unverified spread keeps its legs and figures', async () => {
    mount([makeCard('AAA', SPREAD_FIGURES)], { checked: false });
    await settle();
    expect(spreadPanel()).not.toHaveTextContent('BLOCKED');
    expect(SUMMARY.map((l) => kv(l, spreadPanel()))).toEqual(['−$4.17', '$583.25', '$417.75', '$154.17']);
  });
});

describe('step 7 — the pre-trade checklist of a contract that is not clear', () => {
  const CONTRACT_GATES = ['IV acceptable', 'R:R ≥ 2.0', 'Spread < 5% of price'];
  const gate = (label: string) => document.querySelector(`[data-gate-label="${label}"]`) as HTMLElement;

  const withRail = async (card: TradeCardData, checked = true) => {
    mount([card], { checked });
    render(<TradeCardContextRail />);
    await settle();
  };

  it.each([
    ['conflicting', () => blockedCard(figures()), true, 'REJECT', `BLOCKED — ${CONFLICT}`, CONFLICT],
    ['unverified', () => figures(), false, 'CAUTION', `UNVERIFIED — ${UNVERIFIED_REASON}`, UNVERIFIED_REASON],
  ])('%s: the contract gates carry the reason and no figure', async (_n, card, checked, status, note, reason) => {
    await withRail(card(), checked);
    for (const label of CONTRACT_GATES) {
      expect(gate(label)).toHaveAttribute('data-status', status);
      // Dot tooltip, label and note: the reason, and no figure.
      expect(gate(label).textContent).toBe(`${reason}${label}${note}`);
    }
  });

  it.each([
    ['conflicting', (c: TradeCardData) => blockedCard(c), true, 'BLOCKED', CONFLICT],
    ['unverified', (c: TradeCardData) => c, false, 'UNVERIFIED', UNVERIFIED_REASON],
  ])('%s: the Score gate is graded on the stock score alone', async (_n, gated, checked, word, reason) => {
    // A contract score low enough to REJECT the mixed gate if it still counted.
    await withRail(gated({ ...figures(), stockScore: 83, contractScore: 12 }), checked);
    const score = gate('Score ≥ 55');
    expect(score).toHaveAttribute('data-status', 'PASS');
    expect(score).toHaveTextContent('Stock score 83');
    expect(score).toHaveTextContent(`Contract score ${word} — ${reason}`);
    expect(score.textContent).not.toMatch(/12/);
  });

  it('control: a clear card is graded on its figures', async () => {
    await withRail(checkedCard(figures()));
    for (const label of CONTRACT_GATES) {
      expect(gate(label)).not.toHaveTextContent(/BLOCKED|UNVERIFIED/);
    }
    expect(gate('R:R ≥ 2.0')).toHaveTextContent('2.0×');
  });
});
