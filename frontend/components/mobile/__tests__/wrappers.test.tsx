import { act, cleanup, render, screen } from '@testing-library/react';
import { MinWidthGate } from '@/components/MinWidthGate';
import { StoreHydration } from '@/components/StoreHydration';
import { ThemeProvider } from '@/components/ThemeProvider';
import { useRiskStore } from '@/lib/riskStore';
import { useAlertStore } from '@/lib/alertStore';
import { useThemeStore, THEME_STORAGE_KEY } from '@/lib/theme';

let mockPathname = '/m';
jest.mock('next/navigation', () => ({ usePathname: () => mockPathname }));
jest.mock('@/lib/api', () => ({
  api: new Proxy({}, { get: () => jest.fn(() => Promise.reject(new Error('off'))) }),
  getRiskSettings: jest.fn(),
}));

const hydrateRisk = jest.fn(() => Promise.resolve());
const hydrateDelivery = jest.fn(() => Promise.resolve());

beforeEach(() => {
  localStorage.clear();
  useThemeStore.setState({ theme: 'dark', density: 'Comfortable' });
  useRiskStore.setState({ hydrateRisk });
  useAlertStore.setState({ hydrateDelivery });
  hydrateRisk.mockClear();
  hydrateDelivery.mockClear();
  document.documentElement.dataset.theme = 'light';
  document.documentElement.dataset.density = 'comfortable';
  window.matchMedia = jest.fn(() => ({
    matches: true,
    addEventListener: jest.fn(),
    removeEventListener: jest.fn(),
  }) as unknown as MediaQueryList);
});

afterEach(() => {
  cleanup();
  jest.restoreAllMocks();
});

describe.each(['/m', '/m/'])('the desktop wrappers on %s', (path) => {
  beforeEach(() => { mockPathname = path; });

  it('MinWidthGate renders the children only, on a narrow screen', () => {
    render(<MinWidthGate><div>Phone app</div></MinWidthGate>);
    expect(screen.getByText('Phone app')).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(window.matchMedia).not.toHaveBeenCalled();
  });

  it('StoreHydration loads, reads and writes nothing', async () => {
    const get = jest.spyOn(Storage.prototype, 'getItem');
    const set = jest.spyOn(Storage.prototype, 'setItem');
    const remove = jest.spyOn(Storage.prototype, 'removeItem');
    const listen = jest.spyOn(window, 'addEventListener');
    await act(async () => { render(<StoreHydration />); });
    await act(async () => { window.dispatchEvent(new Event('focus')); });
    expect(hydrateRisk).not.toHaveBeenCalled();
    expect(hydrateDelivery).not.toHaveBeenCalled();
    expect(get).not.toHaveBeenCalled();
    expect(set).not.toHaveBeenCalled();
    expect(remove).not.toHaveBeenCalled();
    expect(listen.mock.calls.map((c) => c[0])).not.toContain('focus');
  });

  it('ThemeProvider neither sets the theme nor follows or writes the stored one', () => {
    render(<ThemeProvider><div>Phone app</div></ThemeProvider>);
    expect(screen.getByText('Phone app')).toBeInTheDocument();
    expect(document.documentElement.dataset.theme).toBe('light');
    const set = jest.spyOn(Storage.prototype, 'setItem');
    act(() => {
      window.dispatchEvent(new StorageEvent('storage', {
        key: THEME_STORAGE_KEY,
        newValue: JSON.stringify({ state: { theme: 'light' }, version: 1 }),
      }));
    });
    expect(useThemeStore.getState().theme).toBe('dark');
    expect(set).not.toHaveBeenCalled();
  });
});

describe.each(['/dashboard', '/more', '/mx'])('the desktop wrappers on %s are unchanged', (path) => {
  beforeEach(() => { mockPathname = path; });

  it('MinWidthGate still blocks a narrow window', () => {
    render(<MinWidthGate><div>Desktop</div></MinWidthGate>);
    expect(screen.getByRole('dialog', { name: 'Desktop required' })).toBeInTheDocument();
  });

  it('StoreHydration still hydrates', async () => {
    await act(async () => { render(<StoreHydration />); });
    expect(hydrateRisk).toHaveBeenCalledTimes(1);
    expect(hydrateDelivery).toHaveBeenCalledTimes(1);
  });

  it('ThemeProvider still applies the stored theme', () => {
    render(<ThemeProvider><div>Desktop</div></ThemeProvider>);
    expect(document.documentElement.dataset.theme).toBe('dark');
  });
});
