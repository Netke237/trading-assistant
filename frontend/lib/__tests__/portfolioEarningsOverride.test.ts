/** EARNINGS-HOLD-TIERS E3: the override mark travels on the create body and is
 *  read back from the server row; an unmarked row sends neither key. */
import { parsePreview, previewPosition } from '../portfolioStore';
import type { PortfolioPosition } from '@/types/domain';

const base = {
  recId: 'REC-E1', symbol: 'ABT', contract: 'ABT|97|2027-01-15|C', direction: 'Bullish',
  entryPrice: 10.45, contracts: 4, entryDate: '2026-07-17', stop: 89.89, targets: [],
} as unknown as PortfolioPosition;

const reason = 'Earnings in 63d, inside your 105d hold';

async function sentBody(p: PortfolioPosition): Promise<Record<string, unknown>> {
  const fetchMock = jest.fn().mockResolvedValue({ ok: false, status: 422, json: async () => ({}) });
  global.fetch = fetchMock as unknown as typeof fetch;
  await previewPosition(p, 100000);
  return JSON.parse(fetchMock.mock.calls[0][1].body);
}

it('sends the mark and the reason when set', async () => {
  const body = await sentBody({ ...base, earningsOverride: true, earningsOverrideReason: reason });
  expect(body).toMatchObject({ earningsOverride: true, earningsOverrideReason: reason });
});

it('sends neither key for an unmarked row', async () => {
  const body = await sentBody(base);
  expect(body).not.toHaveProperty('earningsOverride');
  expect(body).not.toHaveProperty('earningsOverrideReason');
});

it('reads the mark from a server row', () => {
  const preview = parsePreview({
    fingerprint: 'v1:x',
    position: {
      recId: 'REC-E1', symbol: 'ABT', contract: base.contract, direction: 'Bullish',
      entryPrice: 10.8, qty: 4, entryDate: '2026-07-17', stop: null,
      earningsOverride: true, earningsOverrideReason: reason,
    },
  });
  expect(preview?.position.earningsOverride).toBe(true);
  expect(preview?.position.earningsOverrideReason).toBe(reason);
});
