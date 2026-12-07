import { cleanup, render, screen } from '@testing-library/react';
import { AsOfBanner } from '../AsOfBanner';
import { ScanAgeBanner } from '../ScanAgeBanner';
import { SyncedAt } from '../SyncedAt';

const NOW = new Date(2026, 11, 2, 10, 0, 0).getTime();
const HOUR = 3_600_000;

beforeEach(() => { jest.useFakeTimers(); jest.setSystemTime(NOW); });
afterEach(() => { cleanup(); jest.useRealTimers(); });

it('shows the as-of banner only for snapshot data', () => {
  const view = render(<AsOfBanner part="watchlist" source="live" asOf={NOW} />);
  expect(view.container).toBeEmptyDOMElement();
  view.rerender(<AsOfBanner part="watchlist" source="none" asOf={null} />);
  expect(view.container).toBeEmptyDOMElement();
  view.rerender(<AsOfBanner part="watchlist" source="snapshot" asOf={NOW - HOUR} />);
  expect(screen.getByRole('note')).toHaveTextContent('Watchlist as of 09:00');
});

it('shows "Synced" with the time, and the date for another day', () => {
  const view = render(<SyncedAt asOf={NOW - 60_000} />);
  expect(screen.getByText('Synced 09:59')).toBeInTheDocument();
  view.rerender(<SyncedAt asOf={NOW - 19 * HOUR} />);
  expect(screen.getByText('Synced 2026-12-01 15:00')).toBeInTheDocument();
  view.rerender(<SyncedAt asOf={null} />);
  expect(view.container).toBeEmptyDOMElement();
});

it('warns about a scan older than 24 h', () => {
  const iso = (ms: number) => new Date(ms).toISOString();
  const view = render(<ScanAgeBanner timestamp={iso(NOW - 24 * HOUR)} />);
  expect(view.container).toBeEmptyDOMElement();
  view.rerender(<ScanAgeBanner timestamp={iso(NOW - 25 * HOUR)} />);
  expect(screen.getByRole('note')).toHaveTextContent('Last scan is more than 24 h old (2026-12-01 09:00)');
  view.rerender(<ScanAgeBanner timestamp={null} />);
  expect(view.container).toBeEmptyDOMElement();
});
