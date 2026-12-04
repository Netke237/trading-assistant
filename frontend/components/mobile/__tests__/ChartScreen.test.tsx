import { act, fireEvent, render, screen } from '@testing-library/react';
import { createChart } from 'lightweight-charts';
import { formatLocalTime } from '@/lib/mobile/formatTime';
import { getLockState, startSessionCheck } from '@/lib/mobile/lockState';
import { ChartScreen } from '../ChartScreen';
import { readSnapshot } from '@/lib/mobile/snapshot';
import { installScreenHarness, T0 } from '../../../__mocks__/mobileScreenHarness';

// The phone tree must not load a desktop store, directly or through a helper.
jest.mock('@/lib/chartStore', () => { throw new Error('desktop store imported'); });
jest.mock('@/lib/drawingStore', () => { throw new Error('desktop store imported'); });
jest.mock('@/lib/chartAlertStore', () => { throw new Error('desktop store imported'); });
jest.mock('@/lib/theme', () => { throw new Error('desktop store imported'); });

const harness = installScreenHarness();
const charts = createChart as unknown as jest.Mock;

beforeEach(() => charts.mockClear());

const DAILY = '/api/candles/AAPL';
const HOURLY = '/chart/history?symbol=AAPL&interval=1h&days=60';

const bar = (time: number | string, close: number) => ({ time, open: 1, high: 3, low: 0.5, close, volume: 10 });
const daily = [bar('2026-11-30', 2), bar('2026-12-01', 2.5)];
/** 2026-12-01 14:30 and 15:30 UTC. */
const hourly = [bar(1796135400, 2.1), bar(1796139000, 2.2)];

const settle = () => act(async () => {
  for (let i = 0; i < 20; i += 1) await Promise.resolve();
});
async function answer(path: string, body: unknown, status = 200) {
  await act(async () => { harness.server().take(path).answer(body, status); });
  await settle();
}
const tap = (name: '1D' | '1H') => fireEvent.click(screen.getByRole('button', { name }));
/** The bars of every series that was drawn, in order. */
const drawn = () => charts.mock.results.flatMap((r) =>
  r.value.addSeries.mock.results.flatMap((s: { value: { setData: jest.Mock } }) =>
    s.value.setData.mock.calls.map((call) => call[0])));
const closes = () => drawn().map((bars) => bars.map((b: { close: number }) => b.close));
const text = () => document.body.textContent ?? '';

it('draws daily bars from /api/candles, with no interval, and prints both times', async () => {
  render(<ChartScreen symbol="AAPL" />);
  expect(harness.server().paths()).toEqual([DAILY]);
  expect(harness.server().requests[0].init?.credentials).toBe('include');
  expect(harness.server().requests[0].init?.method).toBeUndefined();
  expect(text()).toContain('Loading chart');
  await harness.advance(5_000); // the time printed is the request's, not the answer's
  await answer(DAILY, daily);
  expect(drawn()).toEqual([daily.map(({ volume, ...rest }) => rest)]);
  expect(screen.getByText('Last candle 2026-12-01')).toBeInTheDocument();
  expect(screen.getByText(`Requested ${formatLocalTime(T0, 0)}`)).toBeInTheDocument();
  expect(text()).not.toMatch(/live/i);
});

it('asks 1H of /chart/history with interval=1h and draws that series', async () => {
  render(<ChartScreen symbol="AAPL" />);
  await answer(DAILY, daily);
  tap('1H');
  expect(harness.server().paths()).toEqual([DAILY, HOURLY]);
  expect(text()).not.toContain('Last candle');
  await answer(HOURLY, hourly);
  const [first, second] = drawn();
  expect(second).not.toBe(first);
  expect(closes()).toEqual([[2, 2.5], [2.1, 2.2]]);
  // Unix seconds pass through, as on the desktop: the axis is UTC.
  expect(second.map((b: { time: number }) => b.time)).toEqual([1796135400, 1796139000]);
  expect(screen.getByText('Last candle 2026-12-01 15:30 UTC')).toBeInTheDocument();
  expect(charts.mock.calls[1][1].timeScale.timeVisible).toBe(true);
  expect(screen.getByRole('button', { name: '1H' })).toHaveAttribute('aria-pressed', 'true');
  // The first chart was removed.
  expect(charts.mock.results[0].value.remove).toHaveBeenCalled();
});

it('never draws a late answer under another interval', async () => {
  render(<ChartScreen symbol="AAPL" />);
  tap('1H');
  const late = harness.server().take(DAILY);
  expect(late.init?.signal?.aborted).toBe(true);
  await act(async () => { late.answer(daily); });
  await settle();
  expect(drawn()).toEqual([]);
  expect(text()).toContain('Loading chart');
  await answer(HOURLY, hourly);
  expect(closes()).toEqual([[2.1, 2.2]]);
});

it('never draws the previous symbol', async () => {
  const view = render(<ChartScreen symbol="AAPL" />);
  view.rerender(<ChartScreen symbol="MSFT" />);
  await answer(DAILY, daily);
  expect(drawn()).toEqual([]);
  await answer('/api/candles/MSFT', [bar('2026-12-01', 400)]);
  expect(closes()).toEqual([[400]]);
});

it('encodes the symbol', () => {
  render(<ChartScreen symbol="^GSPC" />);
  tap('1H');
  expect(harness.server().paths()).toEqual([
    '/api/candles/%5EGSPC', '/chart/history?symbol=%5EGSPC&interval=1h&days=60',
  ]);
});

it('says it needs a connection when there is no network', async () => {
  render(<ChartScreen symbol="AAPL" />);
  await act(async () => { harness.server().take(DAILY).fail(); });
  await settle();
  expect(text()).toContain('The chart needs a connection');
  expect(charts).not.toHaveBeenCalled();
});

it('gives up after 20 s, and a later answer is not drawn', async () => {
  render(<ChartScreen symbol="AAPL" />);
  await harness.advance(19_999);
  expect(text()).toContain('Loading chart');
  await harness.advance(1);
  expect(text()).toContain('The chart needs a connection');
  expect(harness.server().requests[0].init?.signal?.aborted).toBe(true);
  await answer(DAILY, daily);
  expect(charts).not.toHaveBeenCalled();
});

it.each([
  ['a server error', { detail: 'boom' }, 500],
  ['another shape', { detail: 'boom' }, 200],
  ['daily bars with numeric times', [bar(1796135400, 2)], 200],
  ['bars out of order', [bar('2026-12-01', 2), bar('2026-11-30', 2)], 200],
])('draws nothing for %s', async (_name, body, status) => {
  render(<ChartScreen symbol="AAPL" />);
  await answer(DAILY, body, status);
  expect(text()).toContain('Chart unavailable');
  expect(charts).not.toHaveBeenCalled();
});

it('says there is no data for an empty answer, and skips a bar without a price', async () => {
  const view = render(<ChartScreen symbol="AAPL" />);
  await answer(DAILY, []);
  expect(text()).toContain('No chart data for AAPL');
  view.unmount();
  render(<ChartScreen symbol="AAPL" />);
  await answer(DAILY, [bar('2026-11-30', 2), { ...bar('2026-12-01', 2), close: null }]);
  expect(closes()).toEqual([[2]]);
  expect(screen.getByText('Last candle 2026-11-30')).toBeInTheDocument();
});

it('locks the app on a 401', async () => {
  render(<ChartScreen symbol="AAPL" />);
  const server = harness.server();
  // Unlock first: the session check is the next request on the same fake.
  await act(async () => {
    const check = startSessionCheck();
    server.requests[server.requests.length - 1].answer({ ok: true, credentialCount: 1 });
    await check;
  });
  expect(getLockState().status).toBe('unlocked');
  await answer(DAILY, { detail: 'no session' }, 401);
  expect(getLockState().status).toBe('locked');
});

it('is not kept in the offline snapshot', async () => {
  render(<ChartScreen symbol="AAPL" />);
  await answer(DAILY, daily);
  await harness.advance(1);
  let record: unknown = 'unread';
  await act(async () => {
    const reading = readSnapshot();
    await jest.advanceTimersByTimeAsync(1);
    record = await reading;
  });
  expect(record).toBeNull();
});

it('has only the two interval buttons', () => {
  const view = render(<ChartScreen symbol="AAPL" />);
  expect([...view.container.querySelectorAll('button, input, select, textarea, form')].map((e) => e.textContent))
    .toEqual(['1D', '1H']);
});
