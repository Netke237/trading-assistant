/**
 * CHART-LEVELS-ATR T2 (D15): the Levels store uses skipHydration, so StoreHydration
 * must rehydrate it, or saved targets never load and every action stays a no-op.
 */
import { render, cleanup, waitFor } from '@testing-library/react';
import { StoreHydration } from '../index';
import { useLevelsStore } from '@/lib/levelsStore';

jest.mock('@/lib/api', () => ({
  api: new Proxy({}, { get: () => jest.fn(() => Promise.reject(new Error('off'))) }),
  getRiskSettings: jest.fn(),
}));

afterEach(cleanup);

it('rehydrates the levels store on mount: saved targets load and hydrated turns true', async () => {
  localStorage.setItem(
    'bamendjou:levels',
    JSON.stringify({ state: { levelsVisible: true, settings: {}, savedTargets: { AAPL: [190] } }, version: 1 }),
  );
  expect(useLevelsStore.getState().hydrated).toBe(false);
  render(<StoreHydration />);
  await waitFor(() => expect(useLevelsStore.getState().hydrated).toBe(true));
  expect(useLevelsStore.getState().savedTargets).toEqual({ AAPL: [190] });
  expect(useLevelsStore.getState().levelsVisible).toBe(true);
});
