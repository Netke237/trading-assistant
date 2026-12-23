/**
 * STEP3-PARAM-REACH (STEP6-SCAN-CONTRACT-RULES deferred item 3): Step 6 lists
 * the trade card's own contract even when /api/contracts' max_price or limit
 * cut it from the table.
 */
import '@testing-library/jest-dom';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import Step6Page from '../page';
import { api } from '@/lib/api';
import { useScanStore } from '@/lib/scanStore';
import type { TradeCardData } from '@/types/domain';
import { blockedCard, checkedCard } from '../../../../../test-utils/identityFixtures';

jest.mock('next/navigation', () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
  usePathname: () => '/screener/step-6-contracts',
}));

jest.mock('@/lib/api', () => ({
  api: { getContracts: jest.fn(), addWatchedContract: jest.fn().mockResolvedValue({ contract_id: 'x' }) },
}));

const getContracts = api.getContracts as jest.Mock;

const CARD_ID = 'XOM|190|2026-12-18|C';
const row = (id: string, strike: number, score: number) => ({
  id, symbol: 'XOM', strike, expiry: '2026-12-18', right: 'C',
  dte: 40, dteTotal: 40, price: 2.5, delta: 0.45, theta: -0.05, ivRank: 40, iv: 30, ivPercentile: 40,
  spread: 0.1, volume: 100, score, contractConfidence: 'PASS',
});
const OTHER = row('XOM|185|2026-12-18|C', 185, 80);
const CARD_ROW = row(CARD_ID, 190, 70);
const RULES = { min_volume: 20 };

const CARD = {
  symbol: 'XOM', stockScore: 80, direction: 'Bullish', contract: CARD_ID,
  contractDetails: { strike: 190, expiry: '2026-12-18', right: 'C' },
} as TradeCardData;

function setup(
  pickedContracts: Record<string, string> = {},
  { card = checkedCard(CARD), checked = true }: { card?: TradeCardData; checked?: boolean } = {},
) {
  useScanStore.setState({
    scanResult: {
      candidates: [card],
      ...(checked ? { identity_checked: true } : {}),
      rejected: [], scan_id: 'x', timestamp: '', contract_rules: RULES,
    } as never,
    context: { direction: 'Bullish', horizon: 'Swing (5–20d)', holdMin: 5, holdMax: 20 } as never,
    scanOverrides: {},
    pickedContracts,
    contractsBySymbol: {},
  } as never);
}

describe('Step 6 always lists the card\'s own contract', () => {
  beforeEach(() => getContracts.mockReset());

  it('cut from the table → fetched by expiry + strike with the same grading, and listed', async () => {
    getContracts.mockImplementation((_s: string, _r: string, ctx: { strikes?: number[] }) =>
      Promise.resolve(ctx.strikes ? [CARD_ROW] : [OTHER]));
    setup();
    render(<Step6Page />);
    await waitFor(() => expect(getContracts).toHaveBeenCalledTimes(2));
    const [base, rescue] = getContracts.mock.calls.map((c) => c[2]);
    expect(rescue).toMatchObject({ expiry: '2026-12-18', strikes: [190] });
    expect(rescue.limit).toBeUndefined();
    expect(rescue.max_price).toBeUndefined();
    for (const k of ['contract_rules', 'hold_min_days', 'hold_max_days', 'stock_score', 'direction', 'horizon']) {
      expect(rescue[k]).toEqual(base[k]);
    }
    expect(await screen.findByText(/190C/)).toBeInTheDocument();
    expect(useScanStore.getState().contractsBySymbol.XOM?.map((c) => c.id)).toEqual([OTHER.id, CARD_ID]);
  });

  it('already in the table → no second request', async () => {
    getContracts.mockResolvedValue([OTHER, CARD_ROW]);
    setup();
    render(<Step6Page />);
    await waitFor(() => expect(useScanStore.getState().contractsBySymbol.XOM).toHaveLength(2));
    // The rescue would be called in the same continuation that writes
    // contractsBySymbol, so by now it would already have been called.
    expect(getContracts).toHaveBeenCalledTimes(1);
  });

  it('a failed rescue leaves the table as fetched and does not read as offline', async () => {
    getContracts.mockImplementation((_s: string, _r: string, ctx: { strikes?: number[] }) =>
      ctx.strikes ? Promise.reject(new Error('503')) : Promise.resolve([OTHER]));
    setup();
    render(<Step6Page />);
    await waitFor(() => expect(getContracts).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(useScanStore.getState().contractsBySymbol.XOM).toHaveLength(1));
    expect(screen.queryByText(/Backend not running/)).not.toBeInTheDocument();
    expect(screen.queryByText(/not in filtered table/)).not.toBeInTheDocument();
  });

  /** The contract label in the row right after the "A — RECOMMENDED" label. */
  const recommendedLabel = () => {
    const label = screen.queryByText('A — RECOMMENDED');
    return label?.parentElement?.nextElementSibling?.textContent ?? null;
  };

  it('the rescued row is marked and never Recommended, even when it scores highest', async () => {
    const CARD_TOP = { ...CARD_ROW, score: 95 };
    getContracts.mockImplementation((_s: string, _r: string, ctx: { strikes?: number[] }) =>
      Promise.resolve(ctx.strikes ? [CARD_TOP] : [OTHER]));
    setup();
    render(<Step6Page />);
    expect(await screen.findByText(/not in filtered table/)).toBeInTheDocument();
    expect(recommendedLabel()).toMatch(/185C/);
    expect(recommendedLabel()).not.toMatch(/190C/);
  });

  it('every row over the cap → no Recommended row, the card contract listed in the chain', async () => {
    getContracts.mockImplementation((_s: string, _r: string, ctx: { strikes?: number[] }) =>
      Promise.resolve(ctx.strikes ? [CARD_ROW] : []));
    setup();
    render(<Step6Page />);
    expect(await screen.findByText(/not in filtered table/)).toBeInTheDocument();
    expect(screen.queryByText('A — RECOMMENDED')).not.toBeInTheDocument();
    expect(screen.getByText('B — FULL CHAIN')).toBeInTheDocument();
  });

  it('the table is on screen before the rescue answers', async () => {
    let release: (v: unknown) => void = () => {};
    getContracts.mockImplementation((_s: string, _r: string, ctx: { strikes?: number[] }) =>
      ctx.strikes ? new Promise((r) => { release = r; }) : Promise.resolve([OTHER]));
    setup();
    render(<Step6Page />);
    expect(await screen.findByText(/185C/)).toBeInTheDocument();
    expect(getContracts).toHaveBeenCalledTimes(2);
    expect(screen.queryByText(/190C/)).not.toBeInTheDocument();
    release([CARD_ROW]);
    expect(await screen.findByText(/190C/)).toBeInTheDocument();
  });

  /** The text of the row whose pick dot reads 'Selected'. */
  const selectedRow = () => {
    const dots = screen.queryAllByLabelText('Selected');
    return dots.map((d) => d.parentElement?.textContent ?? '').join(' | ');
  };
  it('a top-scoring rescued row is never the auto-pick', async () => {
    getContracts.mockImplementation((_s: string, _r: string, ctx: { strikes?: number[] }) =>
      Promise.resolve(ctx.strikes ? [{ ...CARD_ROW, score: 99 }] : [OTHER]));
    setup();
    render(<Step6Page />);
    expect(await screen.findByText(/not in filtered table/)).toBeInTheDocument();
    expect(selectedRow()).toMatch(/185C/);
    expect(selectedRow()).not.toMatch(/190C/);
  });

  it('the user\'s own stored pick of the card contract is restored once it is rescued', async () => {
    getContracts.mockImplementation((_s: string, _r: string, ctx: { strikes?: number[] }) =>
      Promise.resolve(ctx.strikes ? [CARD_ROW] : [OTHER]));
    setup({ XOM: CARD_ID });
    render(<Step6Page />);
    expect(await screen.findByText(/not in filtered table/)).toBeInTheDocument();
    await waitFor(() => expect(selectedRow()).toMatch(/190C/));
  });

  it('a click made while the rescue is in flight is not overridden by the stored pick', async () => {
    let release: (v: unknown) => void = () => {};
    getContracts.mockImplementation((_s: string, _r: string, ctx: { strikes?: number[] }) =>
      ctx.strikes ? new Promise((r) => { release = r; }) : Promise.resolve([OTHER, { ...OTHER, id: 'XOM|180|2026-12-18|C', strike: 180, score: 60 }]));
    setup({ XOM: CARD_ID });
    render(<Step6Page />);
    await screen.findByText(/180C/);
    fireEvent.click(screen.getAllByLabelText('Select').find((b) => b.parentElement?.textContent?.match(/180C/))!.parentElement!);
    await waitFor(() => expect(selectedRow()).toMatch(/180C/));
    expect(useScanStore.getState().pickedContracts.XOM).toBe('XOM|180|2026-12-18|C');
    await act(async () => { release([CARD_ROW]); });
    expect(await screen.findByText(/not in filtered table/)).toBeInTheDocument();
    expect(selectedRow()).toMatch(/180C/);
  });

  it('unmounting mid-rescue writes nothing more', async () => {
    let release: (v: unknown) => void = () => {};
    getContracts.mockImplementation((_s: string, _r: string, ctx: { strikes?: number[] }) =>
      ctx.strikes ? new Promise((r) => { release = r; }) : Promise.resolve([OTHER]));
    setup();
    const { unmount } = render(<Step6Page />);
    await waitFor(() => expect(getContracts).toHaveBeenCalledTimes(2));
    unmount();
    await act(async () => { release([CARD_ROW]); });
    expect(useScanStore.getState().contractsBySymbol.XOM?.map((c) => c.id)).toEqual([OTHER.id]);
  });

  it('every filtered row over the cap → the user\'s stored pick of the card contract is still selected', async () => {
    getContracts.mockImplementation((_s: string, _r: string, ctx: { strikes?: number[] }) =>
      Promise.resolve(ctx.strikes ? [CARD_ROW] : []));
    setup({ XOM: CARD_ID });
    render(<Step6Page />);
    expect(await screen.findByText(/not in filtered table/)).toBeInTheDocument();
    await waitFor(() => expect(selectedRow()).toMatch(/190C/));
  });

  it('the Refresh control is usable while the rescue is still in flight', async () => {
    getContracts.mockImplementation((_s: string, _r: string, ctx: { strikes?: number[] }) =>
      ctx.strikes ? new Promise(() => {}) : Promise.resolve([OTHER]));
    setup();
    render(<Step6Page />);
    await waitFor(() => expect(getContracts).toHaveBeenCalledTimes(2));
    expect(await screen.findByRole('button', { name: 'Refresh prices' })).toBeEnabled();
  });

  it('a card with no real expiry (the scan\'s TBD) is not asked for', async () => {
    getContracts.mockResolvedValue([OTHER]);
    useScanStore.setState({
      scanResult: {
        identity_checked: true,
        candidates: [checkedCard({ symbol: 'XOM', stockScore: 80, direction: 'Bullish', contract: CARD_ID,
          contractDetails: { strike: 190, expiry: 'TBD', right: 'C' } } as TradeCardData)],
        rejected: [], scan_id: 'y', timestamp: '', contract_rules: RULES,
      } as never,
      context: { direction: 'Bullish', horizon: 'Swing (5–20d)', holdMin: 5, holdMax: 20 } as never,
      scanOverrides: {}, pickedContracts: {}, contractsBySymbol: {},
    } as never);
    render(<Step6Page />);
    await waitFor(() => expect(useScanStore.getState().contractsBySymbol.XOM).toHaveLength(1));
    expect(getContracts).toHaveBeenCalledTimes(1);
  });

  it('Refresh clicked mid-rescue: the stale rescue writes nothing and moves no pick', async () => {
    const releases: Array<(v: unknown) => void> = [];
    getContracts.mockImplementation((_s: string, _r: string, ctx: { strikes?: number[] }) =>
      ctx.strikes ? new Promise((r) => { releases.push(r); }) : Promise.resolve([OTHER]));
    setup();
    render(<Step6Page />);
    await waitFor(() => expect(getContracts).toHaveBeenCalledTimes(2));
    fireEvent.click(await screen.findByRole('button', { name: 'Refresh prices' }));
    await waitFor(() => expect(getContracts).toHaveBeenCalledTimes(4));
    await act(async () => { releases[0]!([CARD_ROW]); });
    expect(screen.queryByText(/not in filtered table/)).not.toBeInTheDocument();
    expect(useScanStore.getState().contractsBySymbol.XOM?.map((c) => c.id)).toEqual([OTHER.id]);
    expect(selectedRow()).toMatch(/185C/);
    await act(async () => { releases[1]!([CARD_ROW]); });
    expect(await screen.findByText(/not in filtered table/)).toBeInTheDocument();
  });

  it('a stored pick whose row is not (yet) listed shows no row selected, never the auto-pick', async () => {
    getContracts.mockImplementation((_s: string, _r: string, ctx: { strikes?: number[] }) =>
      ctx.strikes ? Promise.reject(new Error('503')) : Promise.resolve([OTHER]));
    setup({ XOM: CARD_ID });
    render(<Step6Page />);
    await waitFor(() => expect(getContracts).toHaveBeenCalledTimes(2));
    await screen.findByText(/185C/);
    expect(selectedRow()).toBe('');
  });

  /* #936 — a gated card's own contract is never asked for, appended or
   * preselected, so Step 6 cannot carry it into Step 7. */
  it.each<[string, { card?: TradeCardData; checked?: boolean }]>([
    ['conflicting', { card: blockedCard(CARD) }],
    ['unverified', { checked: false }],
  ])('a %s card contract is not requested or listed', async (_name, options) => {
    getContracts.mockImplementation((_s: string, _r: string, ctx: { strikes?: number[] }) =>
      Promise.resolve(ctx.strikes ? [CARD_ROW] : [OTHER]));
    setup({}, options);
    render(<Step6Page />);
    await waitFor(() => expect(useScanStore.getState().contractsBySymbol.XOM).toHaveLength(1));
    await act(async () => {});
    expect(getContracts).toHaveBeenCalledTimes(1);
    expect(screen.queryByText(/190C/)).not.toBeInTheDocument();
  });

  it('a gated card contract listed by the chain itself is not preselected', async () => {
    getContracts.mockResolvedValue([CARD_ROW, OTHER]);
    setup({}, { card: blockedCard(CARD) });
    render(<Step6Page />);
    await waitFor(() => expect(selectedRow()).toMatch(/185C/));
    expect(selectedRow()).not.toMatch(/190C/);
  });

  it('a stored pick of a gated card contract is ignored: the first other row is selected', async () => {
    getContracts.mockResolvedValue([CARD_ROW, OTHER]);
    setup({ XOM: CARD_ID }, { card: blockedCard(CARD) });
    render(<Step6Page />);
    await waitFor(() => expect(selectedRow()).toMatch(/185C/));
    expect(selectedRow()).not.toMatch(/190C/);
  });
});

describe('Step 6 candidate spread snapshot (#936)', () => {
  beforeEach(() => { getContracts.mockReset(); getContracts.mockResolvedValue([OTHER, CARD_ROW]); });

  const spread = {
    ...CARD, spreadType: 'bear_call', netDebitCredit: -4.17, maxProfit: 583.25, maxLoss: 417.75, breakeven: 154.17,
  } as TradeCardData;
  const snapshot = () => screen.getByText(/Candidate spread snapshot/).parentElement!;
  const FIGURES = /4\.17|583\.25|417\.75|154\.17/;

  it('dashes the four figures of a conflicting spread primary and says why', async () => {
    setup({}, { card: blockedCard(spread) });
    render(<Step6Page />);
    await screen.findByText(/Candidate spread snapshot/);
    expect(snapshot()).not.toHaveTextContent(FIGURES);
    for (const label of ['Net D/C', 'Max Gain', 'Max Loss', 'Breakeven']) {
      expect(snapshot()).toHaveTextContent(`${label}: —`);
    }
    expect(snapshot()).toHaveTextContent("This contract's expiry did not match its other saved details");
  });

  it('keeps them on an unverified scan', async () => {
    setup({}, { card: spread, checked: false });
    render(<Step6Page />);
    await screen.findByText(/Candidate spread snapshot/);
    expect(snapshot()).toHaveTextContent('$583.25');
  });
});
