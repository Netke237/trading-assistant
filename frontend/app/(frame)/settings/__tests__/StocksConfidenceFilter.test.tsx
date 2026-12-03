import '@testing-library/jest-dom';
import { render, screen, fireEvent, within } from '@testing-library/react';
import SettingsPage from '../page';
import { useSettingsStore, DEFAULT_CONFIDENCE_GATE } from '@/lib/settingsStore';

/* STOCKS-HORIZON-T2 (Q5): Settings > Scan offers the per-symbol confidence thresholds as an optional
 * Stocks filter, default off. */
jest.mock('next/navigation', () => ({
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
  useSearchParams: () => new URLSearchParams(),
  usePathname: () => '/settings',
}));

beforeEach(() => { useSettingsStore.setState({ confidenceGate: { ...DEFAULT_CONFIDENCE_GATE } }); });

it('shows the Stocks filter switch off by default and turns it on and off in the store', () => {
  render(<SettingsPage />);
  fireEvent.click(screen.getByRole('button', { name: /^Scan/ }));
  const row = screen.getByText('Also filter Stocks scans').closest('div')!.parentElement as HTMLElement;
  const sw = within(row).getByRole('switch');
  expect(sw).toHaveAttribute('aria-checked', 'false');
  fireEvent.click(sw);
  expect(useSettingsStore.getState().confidenceGate.stocksFilterEnabled).toBe(true);
  fireEvent.click(sw);
  expect(useSettingsStore.getState().confidenceGate.stocksFilterEnabled).toBe(false);
});
