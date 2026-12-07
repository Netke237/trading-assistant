import { act, render, screen, within } from '@testing-library/react';
import { formatLocalTime } from '@/lib/mobile/formatTime';
import { loadSnapshot, resetMobileData } from '@/lib/mobile/mobileData';
import { WatchScreen } from '../WatchScreen';
import { installScreenHarness, section, T0 } from '../../../__mocks__/mobileScreenHarness';
import { wire } from '../../../__mocks__/mobileDataFakes';

// The phone tree must not load a desktop store, directly or through a helper.
jest.mock('@/lib/watchlistStore', () => { throw new Error('desktop store imported'); });
jest.mock('@/lib/watchedContractsStore', () => { throw new Error('desktop store imported'); });
jest.mock('@/lib/alertStore', () => { throw new Error('desktop store imported'); });
jest.mock('@/lib/chartStore', () => { throw new Error('desktop store imported'); });
jest.mock('@/lib/theme', () => { throw new Error('desktop store imported'); });

const harness = installScreenHarness();

const row = (name: string) => screen.getByRole('article', { name });
/** The value printed beside a label. */
const value = (name: string, label: string) =>
  within(row(name)).getByText(label).nextElementSibling?.textContent;

const SCAN_AT = wire.lastScan.timestamp;
const fromScan = () => `from the scan of ${formatLocalTime(Date.parse(SCAN_AT))}`;

const watch = (over: Record<string, unknown> = {}) => ({ ...wire.watchlist[0], ...over });
const unscanned = (over: Record<string, unknown> = {}) => watch({
  symbol: 'TSLA', company: 'Tesla', price: 250, score: 0, status: 'NO_DATA', ...over,
});
const scan = (over: Record<string, unknown> = {}) => ({
  ...wire.lastScan,
  candidates: [{ ...wire.lastScan.candidates[0], ...over }],
});

/** No price, score, status or scan label for this symbol. */
function showsNothing(symbol: string) {
  expect(value(symbol, 'Price')).toBe('—');
  expect(value(symbol, 'Score')).toBe('—');
  expect(value(symbol, 'Status')).toBe('—');
  expect(row(symbol).textContent).not.toMatch(/205\.5|82|PASS|\$|scan of|price at|Bull|Bear/);
}

describe('before anything was fetched', () => {
  it('says unavailable in every section, not "nothing there"', () => {
    const view = render(<WatchScreen />);
    for (const name of ['Watchlist', 'Watched contracts', 'Alerts']) {
      expect(section(name).textContent).toMatch(/unavailable/i);
    }
    expect(view.container.textContent).not.toMatch(/\$|No stocks|No starred|No active/);
  });
});

describe('a watchlist row from the last scan', () => {
  it('shows price, score and status under the scan time, not the sync time', async () => {
    render(<WatchScreen />);
    await harness.succeed('watchlist', [watch()]);
    await harness.succeed('lastScan');
    expect(value('AAPL', 'Price')).toBe('$205.50');
    expect(value('AAPL', 'Score')).toBe('82');
    expect(value('AAPL', 'Status')).toBe('PASS');
    expect(within(row('AAPL')).getByText(fromScan())).toBeInTheDocument();
    expect(within(row('AAPL')).getByText('Bull')).toBeInTheDocument();
    expect(fromScan()).not.toContain(formatLocalTime(T0));
    expect(row('AAPL').textContent).not.toContain('price at');
    expect(within(section('Watchlist')).getByText('Synced 10:00')).toBeInTheDocument();
  });

  it('still counts when the last scan comes from the snapshot', async () => {
    render(<WatchScreen />);
    await harness.succeed('watchlist', [watch()]);
    await harness.succeed('lastScan');
    await act(async () => {
      resetMobileData();
      const loading = loadSnapshot();
      await jest.advanceTimersByTimeAsync(1);
      await loading;
    });
    expect(value('AAPL', 'Price')).toBe('$205.50');
    expect(within(row('AAPL')).getByText(fromScan())).toBeInTheDocument();
    const notes = within(section('Watchlist')).getAllByRole('note').map((n) => n.textContent);
    expect(notes).toEqual(expect.arrayContaining([
      expect.stringMatching(/^Watchlist as of /), expect.stringMatching(/^Last scan as of /),
    ]));
  });
});

describe('a scored row that cannot be matched to the last scan shows no price', () => {
  it('when the last scan is missing', async () => {
    render(<WatchScreen />);
    await harness.succeed('watchlist', [watch()]);
    showsNothing('AAPL');
  });

  it('when the last scan failed (the backend answered "no last scan")', async () => {
    render(<WatchScreen />);
    await harness.succeed('watchlist', [watch()]);
    await harness.succeed('lastScan', null);
    showsNothing('AAPL');
  });

  it.each([
    ['another price', { price: 204 }],
    ['another score', { stockScore: 81 }],
    ['without the symbol', { symbol: 'MSFT' }],
  ])('when the last scan is another scan: %s', async (_name, over) => {
    render(<WatchScreen />);
    await harness.succeed('watchlist', [watch()]);
    await harness.succeed('lastScan', scan(over));
    showsNothing('AAPL');
  });
});

describe('a symbol the scan did not contain', () => {
  it('shows only its price, under the watchlist time', async () => {
    render(<WatchScreen />);
    await harness.succeed('watchlist', [unscanned()]);
    await harness.succeed('lastScan');
    expect(value('TSLA', 'Price')).toBe('$250.00');
    expect(value('TSLA', 'Score')).toBe('—');
    expect(value('TSLA', 'Status')).toBe('—');
    expect(within(row('TSLA')).getByText('price at 10:00')).toBeInTheDocument();
    expect(row('TSLA').textContent).not.toMatch(/scan|Bull|Bear|NO DATA/);
  });

  it('prints no price when the fetch gave 0', async () => {
    render(<WatchScreen />);
    await harness.succeed('watchlist', [unscanned({ price: 0 })]);
    expect(value('TSLA', 'Price')).toBe('—');
    expect(row('TSLA').textContent).not.toMatch(/\$|price at/);
  });

  it.each([
    ['NO_DATA with a score', { status: 'NO_DATA', score: 40 }],
    ['score 0 with another status', { status: 'REJECT', score: 0 }],
  ])('is not assumed for %s', async (_name, over) => {
    render(<WatchScreen />);
    await harness.succeed('watchlist', [unscanned(over)]);
    expect(value('TSLA', 'Price')).toBe('—');
    expect(row('TSLA').textContent).not.toMatch(/\$|price at/);
  });
});

describe('the scan age', () => {
  it('is warned about after 24 h, however recently it was fetched', async () => {
    render(<WatchScreen />);
    await harness.succeed('watchlist', [watch()]);
    await harness.succeed('lastScan', { ...wire.lastScan, timestamp: '2026-11-29T08:00:00+00:00' });
    expect(section('Watchlist').textContent).toContain('Last scan is more than 24 h old');
  });
});

describe('the watched contracts', () => {
  it('show the label and the grading stored when starred, and no quote', async () => {
    render(<WatchScreen />);
    await harness.succeed('watchedContracts');
    const name = 'AAPL 200C 01/15/27';
    expect(within(row(name)).getByText('graded when starred')).toBeInTheDocument();
    expect(value(name, 'Stock score')).toBe('82');
    expect(value(name, 'Hold')).toBe('5–20 days');
    expect(value(name, 'Min open interest')).toBe('100');
    expect(row(name).textContent).not.toMatch(/\$|price|premium/i);
  });

  it('say what was not stored, and keep an unreadable id as it is', async () => {
    render(<WatchScreen />);
    await harness.succeed('watchedContracts', [
      { contract_id: 'AAPL|200|2027-01-15|C', grading: null },
      {
        contract_id: 'nonsense',
        grading: { contract_rules: null, hold_min_days: null, hold_max_days: null, stock_score: null },
      },
      {
        contract_id: 'MSFT|400|2027-03-19|P',
        grading: { contract_rules: {}, hold_min_days: null, hold_max_days: null, stock_score: 61 },
      },
    ]);
    expect(row('AAPL 200C 01/15/27').textContent).toContain('No grading stored');
    expect(value('nonsense', 'Stock score')).toBe('—');
    expect(value('nonsense', 'Hold')).toBe('—');
    expect(row('nonsense').textContent).toContain('rules were not recorded');
    expect(row('MSFT 400P 03/19/27').textContent).toContain('Scan overrode no contract rules');
  });
});

describe('the alerts', () => {
  const alert = (id: string, symbol: string, timestamp: string) => ({ ...wire.alerts[0], id, symbol, timestamp });

  it('are listed newest first', async () => {
    render(<WatchScreen />);
    await harness.succeed('alerts', [
      alert('a1', 'OLD', '2026-12-02T07:00:00+00:00'),
      alert('a2', 'NEW', '2026-12-02T09:00:00+00:00'),
      alert('a3', 'MID', '2026-12-02T08:00:00+00:00'),
    ]);
    const symbols = within(section('Alerts')).getAllByText(/^(OLD|MID|NEW)$/).map((e) => e.textContent);
    expect(symbols).toEqual(['NEW', 'MID', 'OLD']);
  });

  it('say there are none only for a fetched empty list', async () => {
    render(<WatchScreen />);
    await harness.succeed('alerts', []);
    expect(section('Alerts').textContent).toContain('No active alerts');
  });
});

it('has no control at all', async () => {
  const view = render(<WatchScreen />);
  await harness.succeed('watchlist', [watch(), unscanned()]);
  await harness.succeed('lastScan');
  await harness.succeed('watchedContracts');
  await harness.succeed('alerts');
  expect(view.container.querySelectorAll('button, input, select, textarea, form')).toHaveLength(0);
});
