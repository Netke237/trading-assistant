import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { loadSnapshot, resetMobileData } from '@/lib/mobile/mobileData';
import { PortfolioScreen } from '../PortfolioScreen';
import { installScreenHarness, section } from '../../../__mocks__/mobileScreenHarness';
import { wirePosition } from '../../../__mocks__/mobileDataFakes';

// The phone tree must not load a desktop store, directly or through a helper.
jest.mock('@/lib/portfolioStore', () => { throw new Error('desktop store imported'); });
jest.mock('@/lib/settingsStore', () => { throw new Error('desktop store imported'); });
jest.mock('@/lib/alertStore', () => { throw new Error('desktop store imported'); });
jest.mock('@/lib/theme', () => { throw new Error('desktop store imported'); });
jest.mock('@/lib/chartStore', () => { throw new Error('desktop store imported'); });

const harness = installScreenHarness();

const row = (name: string) => screen.getByRole('article', { name });
/** The value printed beside a label. */
const value = (scope: HTMLElement, label: string) =>
  within(scope).getByText(label).nextElementSibling?.textContent;

const OPTION = '200C · 15 Jan 27';
const option = (over: Record<string, unknown> = {}) => wirePosition(over);
const stock = (over: Record<string, unknown> = {}) => wirePosition({
  recId: 'rec-s', symbol: 'MSFT', contract: 'MSFT|STOCK', entryPrice: 400, qty: 20, currentPrice: 410,
  currentStockPrice: 410, entryStockPrice: null, pnlDollar: 200, pnlPct: 2.5, stop: 380,
  dteTotal: null, dteRemaining: null, delta: null, theta: null, ...over,
});

async function show(positions: unknown[]) {
  const view = render(<PortfolioScreen />);
  await harness.succeed('positions', positions);
  return view;
}

describe('before anything was fetched', () => {
  it('says unavailable, not "no positions"', () => {
    const view = render(<PortfolioScreen />);
    expect(section('Open positions').textContent).toMatch(/unavailable/i);
    expect(view.container.textContent).not.toMatch(/No open positions|\$/);
  });

  it('says "no open positions" only for a fetched empty list', async () => {
    await show([]);
    expect(section('Open positions').textContent).toContain('No open positions');
    expect(within(section('Open positions')).getByText('Synced 10:00')).toBeInTheDocument();
  });
});

describe('a position row', () => {
  it('shows an option with contract units and premium per share', async () => {
    await show([option()]);
    const card = row(`AAPL ${OPTION}`);
    expect(within(card).getByText('Bull')).toBeInTheDocument();
    expect(value(card, 'Size')).toBe('3 contracts');
    expect(value(card, 'Entry premium (per share)')).toBe('$5.00');
    expect(value(card, 'Last premium (per share)')).toBe('$6.00');
    expect(value(card, 'P&L')).toBe('+$300 · +20.0%');
    expect(value(card, 'Stop (underlying stock)')).toBe('$180.00 · exit below');
  });

  it('shows a short stock in shares, with the stop above', async () => {
    await show([stock({ direction: 'Bearish', stop: 420, qty: 1, pnlDollar: -10, pnlPct: -2.5 })]);
    const card = row('MSFT Stock');
    expect(within(card).getByText('Bear (short)')).toBeInTheDocument();
    expect(value(card, 'Size')).toBe('1 share');
    expect(value(card, 'Entry (per share)')).toBe('$400.00');
    expect(value(card, 'Last (per share)')).toBe('$410.00');
    expect(value(card, 'P&L')).toBe('−$10 · −2.5%');
    expect(value(card, 'Stop (per share)')).toBe('$420.00 · exit above');
  });

  it('does not call a bought put a short; its underlying stop is above', async () => {
    await show([option({ direction: 'Bearish', contract: 'AAPL|200|2027-01-15|P', stop: 230, qty: 1 })]);
    const card = row('AAPL 200P · 15 Jan 27');
    expect(within(card).getByText('Bear')).toBeInTheDocument();
    expect(value(card, 'Size')).toBe('1 contract');
    expect(value(card, 'Stop (underlying stock)')).toBe('$230.00 · exit above');
  });

  it('prints a dash for a missing stop, never 0', async () => {
    await show([option({ stop: null }), stock({ stop: 0 })]);
    expect(value(row(`AAPL ${OPTION}`), 'Stop (underlying stock)')).toBe('—');
    expect(value(row('MSFT Stock'), 'Stop (per share)')).toBe('—');
  });
});

describe('a position without a quote', () => {
  const unquoted = () => [
    option({ currentPrice: 0, pnlDollar: 0, pnlPct: 0, quoteUnavailable: true }),
    // A 0 price is no quote even when the row is not flagged.
    stock({ currentPrice: 0, pnlDollar: -8000, pnlPct: -100, quoteUnavailable: false }),
  ];
  const check = (card: HTMLElement, last: string) => {
    expect(value(card, last)).toBe('no quote');
    expect(value(card, 'P&L')).toBe('no quote');
    expect(card.textContent).not.toMatch(/\$0(\.00)?(?!\d)|0\.0%|8,000|100\.0%/);
  };

  it('says "no quote" for last and P&L while live, in the row and the sheet', async () => {
    await show(unquoted());
    check(row(`AAPL ${OPTION}`), 'Last premium (per share)');
    check(row('MSFT Stock'), 'Last (per share)');
    fireEvent.click(row('MSFT Stock'));
    check(screen.getByRole('dialog'), 'Last (per share)');
  });

  it('says the same from the offline snapshot, with the as-of time', async () => {
    await show(unquoted());
    await act(async () => {
      resetMobileData();
      const loading = loadSnapshot();
      await jest.advanceTimersByTimeAsync(1);
      await loading;
    });
    expect(within(section('Open positions')).getByRole('note')).toHaveTextContent('Positions as of 10:00');
    check(row(`AAPL ${OPTION}`), 'Last premium (per share)');
    check(row('MSFT Stock'), 'Last (per share)');
    fireEvent.click(row(`AAPL ${OPTION}`));
    check(screen.getByRole('dialog'), 'Last premium (per share)');
  });
});

describe('the detail sheet', () => {
  it('opens on tap, links to the chart, carries its own sync time and goes back', async () => {
    await show([option({ structuralStop: 175 }), stock()]);
    expect(screen.queryByRole('dialog')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: `Details for AAPL ${OPTION}` }));
    const sheet = screen.getByRole('dialog', { name: 'AAPL position' });
    expect(value(sheet, 'Size')).toBe('3 contracts');
    expect(value(sheet, 'P&L')).toBe('+$300 · +20.0%');
    expect(value(sheet, 'Structural level (underlying stock)')).toBe('$175.00');
    expect(value(sheet, 'Entry date')).toBe('2026-11-01');
    expect(within(sheet).getByText('Synced 10:00')).toBeInTheDocument();
    expect(within(sheet).getByRole('link', { name: 'Open chart' })).toHaveAttribute('href', '#/chart/AAPL');

    await harness.fail('positions');
    expect(within(sheet).getByRole('note')).toHaveTextContent('Positions as of 10:00');

    fireEvent.click(within(sheet).getByRole('button', { name: 'Back' }));
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('closes when the position is no longer there', async () => {
    await show([option()]);
    fireEvent.click(row(`AAPL ${OPTION}`));
    await harness.succeed('positions', []);
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('has no control that edits, closes or orders', async () => {
    const view = await show([option()]);
    fireEvent.click(row(`AAPL ${OPTION}`));
    expect(view.container.querySelectorAll('input, select, textarea, form')).toHaveLength(0);
    expect([...view.container.querySelectorAll('button')].map((b) => b.getAttribute('aria-label') ?? b.textContent))
      .toEqual([`Details for AAPL ${OPTION}`, 'Back']);
  });
});
