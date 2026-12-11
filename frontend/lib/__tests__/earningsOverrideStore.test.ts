/* EARNINGS-HOLD-TIERS E4 — the red-zone override: per symbol, tied to the scan
 * result it was made on, never persisted. */
import { useEarningsOverrideStore } from '@/lib/earningsOverrideStore';
import { useScanStore, type ScanResult } from '@/lib/scanStore';

const SCAN_A = '2026-10-05T14:30:00';
const SCAN_B = '2026-10-06T09:00:00';
const REASON = 'Earnings in 63d, inside your 105d hold';
const result = (timestamp: string): ScanResult => ({ scan_id: timestamp, timestamp, candidates: [], rejected: [] });
const store = () => useEarningsOverrideStore.getState();

beforeEach(() => {
  useEarningsOverrideStore.setState({ overrides: {} });
  localStorage.clear();
});

describe('earningsOverrideStore', () => {
  it('is active for the confirmed symbol on the same scan only', () => {
    store().confirm('CMG', REASON, SCAN_A);
    expect(store().overrides.CMG).toEqual({ reason: REASON, scanTimestamp: SCAN_A });
    expect(store().isActive('CMG', SCAN_A)).toBe(true);
    expect(store().isActive('AAPL', SCAN_A)).toBe(false);
    expect(store().isActive('CMG', SCAN_B)).toBe(false);
    expect(store().isActive('CMG', undefined)).toBe(false);
  });

  it('keeps one override per symbol', () => {
    store().confirm('CMG', REASON, SCAN_A);
    store().confirm('AAPL', 'other', SCAN_A);
    expect(store().isActive('CMG', SCAN_A)).toBe(true);
    expect(store().isActive('AAPL', SCAN_A)).toBe(true);
  });

  it('is cleared when scanStore stores a new scan result, even one with the same timestamp', () => {
    store().confirm('CMG', REASON, SCAN_A);
    useScanStore.getState().setScanResult(result(SCAN_A));
    expect(store().overrides).toEqual({});
    expect(store().isActive('CMG', SCAN_A)).toBe(false);
  });

  it('is not persisted', () => {
    store().confirm('CMG', REASON, SCAN_A);
    expect((useEarningsOverrideStore as unknown as { persist?: unknown }).persist).toBeUndefined();
    const stored = Array.from({ length: localStorage.length }, (_, i) => localStorage.getItem(localStorage.key(i)!));
    expect(stored.join('')).not.toContain(REASON);
  });
});
