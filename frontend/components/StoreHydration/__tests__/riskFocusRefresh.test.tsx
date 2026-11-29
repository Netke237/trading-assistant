import { render, cleanup, act } from '@testing-library/react';
import { StoreHydration } from '../index';
import { useRiskStore } from '@/lib/riskStore';

jest.mock('@/lib/api', () => ({
  api: new Proxy({}, { get: () => jest.fn(() => Promise.reject(new Error('off'))) }),
  getRiskSettings: jest.fn(),
}));

describe('StoreHydration risk refresh', () => {
  afterEach(cleanup);

  it('hydrates risk on mount and again on window focus, and stops after unmount', async () => {
    const hydrate = jest.fn(() => Promise.resolve());
    useRiskStore.setState({ hydrateRisk: hydrate });
    const { unmount } = render(<StoreHydration />);
    expect(hydrate).toHaveBeenCalledTimes(1);
    await act(async () => { window.dispatchEvent(new Event('focus')); });
    expect(hydrate).toHaveBeenCalledTimes(2);
    unmount();
    window.dispatchEvent(new Event('focus'));
    expect(hydrate).toHaveBeenCalledTimes(2);
  });
});
