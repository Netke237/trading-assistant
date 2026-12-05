import { act, cleanup, render } from '@testing-library/react';
import { MobileThemeSync } from '../MobileThemeSync';
import { useThemeStore } from '@/lib/theme';

let light = false;
const listeners = new Set<() => void>();

beforeEach(() => {
  light = false;
  listeners.clear();
  localStorage.clear();
  window.matchMedia = jest.fn((query: string) => ({
    media: query,
    get matches() { return query === '(prefers-color-scheme: light)' && light; },
    addEventListener: (_: string, fn: () => void) => listeners.add(fn),
    removeEventListener: (_: string, fn: () => void) => listeners.delete(fn),
  }) as unknown as MediaQueryList);
  // What the root no-flash script would have left from a stored desktop theme.
  document.documentElement.dataset.theme = 'light';
  document.documentElement.dataset.density = 'compact';
});

afterEach(() => { cleanup(); jest.restoreAllMocks(); });

it('follows the system theme and its changes, and never writes the theme store', () => {
  const set = jest.spyOn(Storage.prototype, 'setItem');
  const before = useThemeStore.getState();
  const view = render(<MobileThemeSync />);
  expect(document.documentElement.dataset.theme).toBe('dark');
  expect(document.documentElement.dataset.density).toBe('comfortable');
  act(() => { light = true; listeners.forEach((fn) => fn()); });
  expect(document.documentElement.dataset.theme).toBe('light');
  act(() => { light = false; listeners.forEach((fn) => fn()); });
  expect(document.documentElement.dataset.theme).toBe('dark');
  expect(useThemeStore.getState()).toBe(before);
  expect(set).not.toHaveBeenCalled();
  view.unmount();
  expect(listeners.size).toBe(0);
});
