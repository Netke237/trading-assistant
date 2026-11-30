import { api } from '@/lib/api';

/*
 * STOCKS-HORIZON-T2 (T2-E): the horizon-cell endpoints, and the cell grant on a stock order.
 * An OPEN stock order presents the server-minted grant; a CLOSE order carries none.
 */
function mockOk(body: unknown) {
  const fn = jest.fn().mockResolvedValue({ ok: true, status: 200, headers: { get: () => null }, json: async () => body });
  global.fetch = fn as unknown as typeof fetch;
  return fn;
}
const sent = (fn: jest.Mock) => JSON.parse(String(fn.mock.calls[0][1].body));

describe('horizon cell endpoints', () => {
  it('GETs the verdict view for one cell', async () => {
    const fn = mockOk({ cell_verdict: { state: 'UNVALIDATED' }, state_version: 'v' });
    await api.getHorizonCell('pullback_ema', 'Bullish', 'SemiAnnual');
    expect(String(fn.mock.calls[0][0])).toMatch(/\/api\/stocks\/horizon-cells\/pullback_ema\/Bullish\/SemiAnnual$/);
  });

  it('POSTs the adopt click with the evidence sha and the state version only', async () => {
    const fn = mockOk({ ok: true, already_adopted: false, cell_verdict: {}, state_version: 'v2' });
    await api.adoptHorizonCell('pullback_ema', 'Bullish', 'Swing', { evidence_sha256: 'e1', expected_state_version: 'v1' });
    expect(String(fn.mock.calls[0][0])).toMatch(/\/api\/stocks\/horizon-cells\/pullback_ema\/Bullish\/Swing\/adopt$/);
    expect(fn.mock.calls[0][1].method).toBe('POST');
    expect(sent(fn)).toEqual({ evidence_sha256: 'e1', expected_state_version: 'v1' });
  });
});

describe('postStockOrder cell grant', () => {
  const base = { broker: 'ibkr_paper', symbol: 'AAPL', quantity: 10, order_type: 'LMT' as const, limit_price: 100, tif: 'DAY' as const };

  it('an OPEN order carries cell_grant', async () => {
    const fn = mockOk({ order_id: '1', status: 'Submitted', broker: 'ibkr_paper' });
    await api.postStockOrder({ ...base, action: 'BUY', effect: 'OPEN', cell_grant: 'grant.sig' });
    expect(sent(fn)).toMatchObject({ effect: 'OPEN', cell_grant: 'grant.sig' });
  });

  it('a CLOSE order carries no cell_grant', async () => {
    const fn = mockOk({ order_id: '2', status: 'Submitted', broker: 'ibkr_paper' });
    await api.postStockOrder({ ...base, action: 'SELL', effect: 'CLOSE' });
    expect(sent(fn)).not.toHaveProperty('cell_grant');
  });
});
