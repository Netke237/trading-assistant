/**
 * #1043 -- a just-booked row has no quote until the next sync.
 *
 * `withServerEntry` resets a row's mark to the server's entry (P2-09). That
 * entry is not a quote: until GET /api/portfolio brings a live mark, the row
 * must read as unquoted everywhere `hasQuote` / `quoteUnavailable` is read --
 * above all in the close dialog, which would otherwise prefill the entry as
 * "the live price" and book a fake $0 realized P&L (the #1038 incident).
 */
import { act } from '@testing-library/react';
import {
  usePortfolioStore, applyPersistedPosition, withServerEntry, adoptSavedRow,
} from '@/lib/portfolioStore';
import { useRiskStore } from '@/lib/riskStore';
import { hasQuote } from '@/lib/mobile/positionQuote';
import { openTotals } from '@/lib/portfolioTotals';
import type { PortfolioPosition } from '@/types/domain';

let n = 0;
const card = (o: Partial<PortfolioPosition> = {}): PortfolioPosition => ({
  symbol: 'BMY', contract: `BMY|67.5|2027-03-19|C${++n}`, direction: 'Bullish',
  entryDate: '2026-12-19', expiry: '2027-03-19', dteRemaining: 87, dteTotal: 90,
  entryPrice: 6.10, currentPrice: 6.10, pnlDollar: 0, pnlPct: 0,
  stop: 60, targets: [], status: 'PASS', contracts: 2, recId: `REC-1043-${n}`,
  ...o,
});
const json = (body: unknown, status = 201) =>
  ({ ok: status < 400, status, json: async () => body }) as unknown as Response;

const originalFetch = global.fetch;
beforeEach(() => {
  useRiskStore.setState({ riskStatus: 'ready', limits: { ...useRiskStore.getState().limits, portfolioValue: 50000 } } as never);
  act(() => {
    usePortfolioStore.setState({
      positions: [], lastSyncError: null, lastPremiumStopDropped: null, premiumStopDropQueue: [],
    });
  });
});
afterEach(() => { global.fetch = originalFetch; localStorage.clear(); });

const expectUnquoted = (row: PortfolioPosition) => {
  expect(row.entryPrice).toBe(5.78);
  expect(row.quoteUnavailable).toBe(true);
  expect(hasQuote(row)).toBe(false);
  // The totals leave it out and count it as unquoted, not as $0 P&L at cost.
  expect(openTotals([row]).unquoted).toBe(1);
  expect(openTotals([row]).deployed).toBe(0);
};

describe('#1043 -- withServerEntry marks the row as having no quote', () => {
  it('the helper itself: flag set, mark still the entry, P&L 0', () => {
    const row = withServerEntry(card(), 5.78);
    expectUnquoted(row);
    expect(row.currentPrice).toBe(5.78);
    expect(row.pnlDollar).toBe(0);
    expect(row.pnlPct).toBe(0);
  });

  it('a stock row too', () => {
    const row = withServerEntry(card({ contract: 'BMY|STOCK', currentStockPrice: 61 }), 5.78);
    expectUnquoted(row);
    expect(row.currentStockPrice).toBe(5.78);
  });

  it('no reported entry: the row is returned unchanged, flag untouched', () => {
    const r = card();
    expect(withServerEntry(r, null)).toBe(r);
    expect(withServerEntry(r, undefined)).toBe(r);
    expect(hasQuote(r)).toBe(true);
  });

  it('site 1: applyPersistedPosition', async () => {
    global.fetch = jest.fn();
    const add = usePortfolioStore.getState().addPosition;
    await act(async () => {
      applyPersistedPosition({ ok: true, premiumStopPct: 0.5, entryPrice: 5.78 }, card(), add);
    });
    expectUnquoted(usePortfolioStore.getState().positions[0]!);
  });

  it('site 2: addPosition ok path', async () => {
    global.fetch = jest.fn().mockResolvedValue(json({ premiumStopPct: 0.5, entryPrice: 5.78 }));
    await act(async () => { await usePortfolioStore.getState().addPosition(card()); });
    expectUnquoted(usePortfolioStore.getState().positions[0]!);
  });

  it('site 3: pending retry in syncFromBackend', async () => {
    act(() => usePortfolioStore.setState({ positions: [{ ...card(), syncStatus: 'pending' }] }));
    global.fetch = jest.fn((_url: string, init?: RequestInit) =>
      Promise.resolve(init?.method === 'POST' ? json({ premiumStopPct: 0.5, entryPrice: 5.78 }) : json([], 200)),
    ) as unknown as typeof fetch;
    await act(async () => { await usePortfolioStore.getState().syncFromBackend(true); });
    expectUnquoted(usePortfolioStore.getState().positions[0]!);
  });

  it('site 4: adoptSavedRow (reviewed Track-basket create, 409 adopt)', () => {
    const local = card({ reviewFingerprint: 'fp-1043' } as Partial<PortfolioPosition>);
    const row = adoptSavedRow(local, {
      id: local.recId, recId: local.recId, symbol: local.symbol, contract: local.contract,
      direction: local.direction, entryPrice: 5.78, qty: 2, entryDate: local.entryDate,
      stop: 60, targets: [], dteTotal: 90, createdAt: '2026-12-19T15:00:00Z',
      currentPrice: 6.25, pnlDollar: 94, pnlPct: 8.13, quoteUnavailable: false,
    } as never);
    expectUnquoted(row);
    expect(row.currentPrice).toBe(5.78);
  });

  it('the next sync with a live mark clears the flag', async () => {
    const booked = card();
    global.fetch = jest.fn().mockResolvedValue(json({ premiumStopPct: 0.5, entryPrice: 5.78 }));
    await act(async () => { await usePortfolioStore.getState().addPosition(booked); });
    expect(usePortfolioStore.getState().positions[0]!.quoteUnavailable).toBe(true);

    global.fetch = jest.fn().mockResolvedValue(json([{
      id: booked.recId, recId: booked.recId, symbol: booked.symbol, contract: booked.contract,
      direction: booked.direction, entryPrice: 5.78, qty: 2, entryDate: booked.entryDate,
      stop: 60, targets: [], dteTotal: 90, createdAt: '2026-12-19T15:00:00Z',
      currentPrice: 6.25, pnlDollar: 94, pnlPct: 8.13, quoteUnavailable: false,
    }], 200));
    await act(async () => { await usePortfolioStore.getState().syncFromBackend(true); });

    const row = usePortfolioStore.getState().positions.find((p) => p.contract === booked.contract)!;
    expect(row.quoteUnavailable).toBe(false);
    expect(row.currentPrice).toBe(6.25);
    expect(hasQuote(row)).toBe(true);
  });
});
