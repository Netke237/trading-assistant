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

jest.mock('@/lib/api', () => ({
  api: new Proxy({}, {
    get: (_t, name) => name === 'getLastScan'
      ? () => new Promise((r) => { answerLastScan = r; })
      : () => Promise.reject(new Error('off')),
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
  useUniverseStore.setState({ pick: 'SP500', pickChosen: false });
  useScanStore.setState({ context: null, scanResult: null, stockScanResult: null, screenerMode: 'options' } as never);
});
afterEach(cleanup);

it('a pick made while the last scan is loading survives the restore', async () => {
  render(<StoreHydration />);
  await waitFor(() => expect(answerLastScan).toBeDefined());
  act(() => { selectUniversePick('SECTOR:XLK'); });
  await act(async () => { answerLastScan(last(['SP500'])); });
  await waitFor(() => expect(useScanStore.getState().context).not.toBeNull());
  expect(useUniverseStore.getState().pick).toBe('SECTOR:XLK');
  expect(useScanStore.getState().context?.universe).toBe('SECTOR:XLK');
});

it('with no pick made, the restored caption and the pick agree', async () => {
  render(<StoreHydration />);
  await waitFor(() => expect(answerLastScan).toBeDefined());
  await act(async () => { answerLastScan(last(['NDX100'])); });
  await waitFor(() => expect(useScanStore.getState().context?.universe).toBe('NDX100'));
  expect(useUniverseStore.getState().pick).toBe('NDX100');
});
