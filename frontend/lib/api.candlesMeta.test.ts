import { api } from './api';

function respond(header: string | null, body: unknown = [], ok = true, status = 200) {
  return {
    ok,
    status,
    headers: { get: (k: string) => (k.toLowerCase() === 'x-candles-adjusted' ? header : null) },
    json: async () => body,
    text: async () => JSON.stringify(body),
  } as unknown as Response;
}

const bars = [{ time: '2026-12-10', open: 1, high: 2, low: 0.5, close: 1.5, volume: 10 }];

describe('api.getCandlesWithMeta', () => {
  const realFetch = global.fetch;
  afterEach(() => { global.fetch = realFetch; });

  it.each([
    ['true', true],
    ['false', false],
    [null, null],
    ['yes', null],
  ])('header %p -> adjusted %p, candles passed through', async (header, adjusted) => {
    global.fetch = jest.fn(async () => respond(header, bars)) as unknown as typeof fetch;
    const out = await api.getCandlesWithMeta('BRK.B');
    expect(out).toEqual({ candles: bars, adjusted });
    expect((global.fetch as jest.Mock).mock.calls[0][0]).toMatch(/\/api\/candles\/BRK\.B$/);
  });

  it('throws on an HTTP error', async () => {
    global.fetch = jest.fn(async () => respond(null, { detail: 'boom' }, false, 500)) as unknown as typeof fetch;
    await expect(api.getCandlesWithMeta('AAPL')).rejects.toThrow(/500/);
  });
});
