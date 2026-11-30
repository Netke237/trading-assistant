import { sendStockSaveFirst } from '@/lib/stockDirectSend';
import { usePortfolioStore } from '@/lib/portfolioStore';
import { useDirectSendNotesStore } from '@/lib/directSendNotesStore';
import { useStockOrderOwnershipStore } from '@/lib/stockExecutionSession';
import { buildPaperStockPosition } from '@/lib/paperTrade';
import { api } from '@/lib/api';
import { useRiskStore } from '@/lib/riskStore';
import { act } from '@testing-library/react';
import { ADOPTED, PASSES_NOT_ADOPTED, STALE, BLOCKED_BEARISH } from '../../test-utils/cellVerdictFixtures';

/*
 * STOCKS-HORIZON-T2 (T2-E): the stock send passes the server-minted cell grant on the OPEN order
 * (the backend refuses an opening stock order without it), and refuses locally, before saving
 * anything, when the backend's own verdict says the cell is not Adopted.
 */
// stockExecutionBlock() is the standing "no reviewed C4 authority" gate (always non-null); it is what these
// tests step around so the T2 cell grant path itself is what is exercised.
jest.mock('@/lib/stockExecutionSession', () => ({
  ...jest.requireActual('@/lib/stockExecutionSession'), stockExecutionBlock: jest.fn(() => null),
}));
jest.mock('@/lib/api', () => ({ api: { postStockOrder: jest.fn(), deletePortfolioPosition: jest.fn() } }));
const originalFetch = global.fetch;
let saves: number;

beforeEach(() => {
  jest.clearAllMocks();
  saves = 0;
  useRiskStore.setState({ riskStatus: 'ready' });
  global.fetch = jest.fn().mockImplementation(async (url: string, init?: RequestInit) => {
    if (String(url).endsWith('/api/portfolio') && init?.method === 'POST') {
      saves += 1;
      return { ok: true, status: 201, json: async () => JSON.parse(String(init.body)) };
    }
    return { ok: true, json: async () => ({}) };
  }) as unknown as typeof fetch;
  (api.deletePortfolioPosition as jest.Mock).mockResolvedValue(undefined);
  (api.postStockOrder as jest.Mock).mockResolvedValue({ order_id: 'ORD-1', status: 'Submitted' });
  act(() => {
    usePortfolioStore.setState({ positions: [], lastSyncError: null });
    useDirectSendNotesStore.setState({ notes: [] });
    useStockOrderOwnershipStore.setState({ bySymbol: {} });
  });
});
afterEach(() => { global.fetch = originalFetch; });

const pos = () => buildPaperStockPosition('AAPL', 200, 10, 'Bullish', undefined, { stop: 190, targets: [{ price: 220 }] });
const send = (extra: Record<string, unknown>) => sendStockSaveFirst({
  pos: pos(), broker: 'ibkr_paper', orderType: 'LMT', limitPrice: 200, action: 'BUY',
  addPosition: usePortfolioStore.getState().addPosition, earningsVeto: false, ...extra,
});

it('passes the cell grant on the OPEN order', async () => {
  const out = await send({ cellGrant: 'grant.sig', cellVerdict: ADOPTED });
  expect(out.kind).toBe('placed');
  expect((api.postStockOrder as jest.Mock).mock.calls[0][0]).toMatchObject({ effect: 'OPEN', cell_grant: 'grant.sig' });
});

it.each([['passes the bar, not adopted', PASSES_NOT_ADOPTED], ['stale', STALE], ['bearish blocked', BLOCKED_BEARISH]])(
  'refuses locally, saving nothing and sending nothing, when the cell is %s', async (_n, cellVerdict) => {
    const out = await send({ cellGrant: null, cellVerdict });
    expect(out.kind).toBe('refused');
    expect(out.message).toMatch(/not Adopted|Bearish/);
    expect(saves).toBe(0);
    expect(api.postStockOrder).not.toHaveBeenCalled();
  });

it('an ADOPTED verdict whose grant is missing sends no grant and leaves the refusal to the backend', async () => {
  await send({ cellGrant: null, cellVerdict: ADOPTED });
  const body = (api.postStockOrder as jest.Mock).mock.calls[0][0];
  expect(body.cell_grant ?? null).toBeNull();
});
