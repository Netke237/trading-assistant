/**
 * UNIVERSE-PICK-STATE: the startup restore of the last scan must not override
 * a universe picked while it was still in flight, and when nothing was picked
 * the caption and the pick must agree.
 */
import { render, cleanup, act, waitFor } from '@testing-library/react';
import { StoreHydration } from '../index';
import { useScanStore } from '@/lib/scanStore';
import { useUniverseStore } from '@/lib/universeStore';
import { selectUniversePick } from '@/lib/universeSelection';

let answerLastScan: (v: unknown) => void;
let lastStock: unknown = null;
let lastStockRequest: unknown = null;

jest.mock('@/lib/api', () => ({
  api: new Proxy({}, {
    get: (_t, name) => {
      if (name === 'getLastScan') return () => new Promise((r) => { answerLastScan = r; });
      if (name === 'getLastStockScan' && lastStock) return () => Promise.resolve(lastStock);
      if (name === 'getLastStockScanRequest' && lastStockRequest) return () => Promise.resolve(lastStockRequest);
      return () => Promise.reject(new Error('off'));
    },
  }),
  getRiskSettings: jest.fn(),
}));

const last = (universe: string[]) => ({
  scan_id: 'S', timestamp: '2026-12-09T10:00:00+00:00', candidates: [], rejected: [],
  request_context: {
    universe, direction: 'Bullish', horizon: 'Swing', horizon_preset: 'Swing',
    hold_min_days: 5, hold_max_days: 15,
  },
});

beforeEach(() => {
  localStorage.clear();
  answerLastScan = undefined as never;
  lastStock = null;
  lastStockRequest = null;
  useUniverseStore.setState({ pick: 'SP500', pickChosen: false });
  useScanStore.setState({ context: null, scanResult: null, stockScanResult: null, screenerMode: 'options' } as never);
});
afterEach(cleanup);

it('a pick made while the last scan is loading survives, and the other universe is not restored under it', async () => {
  render(<StoreHydration />);
  await waitFor(() => expect(answerLastScan).toBeDefined());
  act(() => { selectUniversePick('SECTOR:XLK'); });
  await act(async () => { answerLastScan(last(['SP500'])); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(useUniverseStore.getState().pick).toBe('SECTOR:XLK');
  expect(useScanStore.getState().scanResult).toBeNull();
  expect(useScanStore.getState().context).toBeNull();
});

it('a saved pick brings back a result that covered it, not one that did not', async () => {
  localStorage.setItem('bamendjou:universe', JSON.stringify({ state: { pick: 'SECTOR:XLK', pickChosen: true, customRaw: '' }, version: 1 }));
  lastStock = { scan_id: 'ST', timestamp: '2026-12-09T10:00:00+00:00', candidates: [], rejected: [] };
  lastStockRequest = { scan_id: 'ST', request: { universe: ['SP500'] } };
  render(<StoreHydration />);
  await waitFor(() => expect(answerLastScan).toBeDefined());
  await act(async () => { answerLastScan(last(['SECTOR:XLK'])); });
  await waitFor(() => expect(useScanStore.getState().scanResult).not.toBeNull());
  expect(useUniverseStore.getState().pick).toBe('SECTOR:XLK');
  expect(useScanStore.getState().stockScanResult).toBeNull();
});

it('with no pick made, the restored caption and the pick agree', async () => {
  render(<StoreHydration />);
  await waitFor(() => expect(answerLastScan).toBeDefined());
  await act(async () => { answerLastScan(last(['NDX100'])); });
  await waitFor(() => expect(useScanStore.getState().context?.universe).toBe('NDX100'));
  expect(useUniverseStore.getState().pick).toBe('NDX100');
});

it('a restored symbol-list scan restores the symbols too', async () => {
  render(<StoreHydration />);
  await waitFor(() => expect(answerLastScan).toBeDefined());
  await act(async () => { answerLastScan(last(['AAPL', 'MSFT'])); });
  await waitFor(() => expect(useUniverseStore.getState().pick).toBe('Custom'));
  expect(useUniverseStore.getState().customRaw).toBe('AAPL, MSFT');
});

const STOCK = { scan_id: 'ST', timestamp: '2026-12-09T10:00:00+00:00', candidates: [], rejected: [] };

async function hydrateStock() {
  lastStock = STOCK;
  render(<StoreHydration />);
  await waitFor(() => expect(answerLastScan).toBeDefined());
  await act(async () => { answerLastScan(null); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
}

it('R2-1: a stock result with no request record is not restored', async () => {
  selectUniversePick('DOW30');
  await hydrateStock();
  expect(useScanStore.getState().stockScanResult).toBeNull();
});

it('R2-2: in a fresh browser the pick follows a restored stock scan', async () => {
  lastStockRequest = { scan_id: 'ST', request: { universe: ['NDX100'] } };
  await hydrateStock();
  await waitFor(() => expect(useScanStore.getState().stockScanResult?.scan_id).toBe('ST'));
  expect(useUniverseStore.getState().pick).toBe('NDX100');
});
