/* #936 — the identity stamp and verdicts travel inside `scanResult`: no store
 * version bump. A new scan keeps both across a reload; a blob stored before the
 * check has neither and reads as unverified. */
import { useScanStore } from '@/lib/scanStore';
import { cardIdentityGate } from '@/lib/contractIdentityGate';
import { blockedCard } from '../../test-utils/identityFixtures';
import type { TradeCardData } from '@/types/domain';

const KEY = 'bamendjou-scan-store';
const card = {
  symbol: 'AAA', contract: 'AAA 150C',
  exit: { targets: [{ id: 't1', pricingMethod: 'heston' }] },
} as unknown as TradeCardData;

async function reload(scanResult: Record<string, unknown>) {
  localStorage.clear();
  useScanStore.setState({ scanResult } as never);
  const stored = localStorage.getItem(KEY)!;
  useScanStore.setState({ scanResult: null } as never);
  localStorage.setItem(KEY, stored);
  await useScanStore.persist.rehydrate();
  return useScanStore.getState().scanResult!;
}

describe('scanStore — contract identity', () => {
  it('round-trips identity_checked and contractIdentity', async () => {
    const blocked = blockedCard(card);
    const result = await reload({ scan_id: 's', timestamp: 't', identity_checked: true, candidates: [blocked], rejected: [] });
    expect(result.identity_checked).toBe(true);
    expect(result.candidates[0]!.contractIdentity).toEqual(blocked.contractIdentity);
  });

  it('an old stored scan reads as unverified', async () => {
    const result = await reload({ scan_id: 's', timestamp: 't', candidates: [card], rejected: [] });
    expect(cardIdentityGate(result.identity_checked, result.candidates[0]).shown.status).toBe('unverified');
  });
});
