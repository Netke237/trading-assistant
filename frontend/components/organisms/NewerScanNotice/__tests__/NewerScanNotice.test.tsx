import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useScanStore } from '@/lib/scanStore';
import { api } from '@/lib/api';
import { NewerScanNotice } from '../index';

let mockPathname = '/screener/step-6-contracts';
jest.mock('next/navigation', () => ({ usePathname: () => mockPathname }));
jest.mock('@/lib/api', () => ({ api: { getLatestScanReport: jest.fn(), getLegacyScanReports: jest.fn(), listScanJobs: jest.fn() } }));
jest.mock('@/components/organisms/SavedScanReportInspector', () => ({
  SavedScanReportInspector: (p: { category: string; isDrawer?: boolean; isOpen?: boolean }) =>
    <div data-testid="inspector" data-category={p.category} data-drawer={String(!!p.isDrawer)} data-open={String(!!p.isOpen)} />,
}));
const latest = api.getLatestScanReport as jest.Mock;
const jobsApi = api.listScanJobs as jest.Mock;

const job = (over: Record<string, unknown> = {}) => ({
  id: 'j1', mode: 'options', status: 'succeeded', created_at: '2026-12-18T15:59:00Z',
  started_at: '2026-12-18T16:00:00Z', finished_at: '2026-12-18T16:34:00Z', origin: 'phone', ...over,
});
const jobsResp = (jobs: unknown[] = [], runs: unknown[] = []) => ({ jobs, lastByEntry: {}, runsByEntry: { e1: runs } });

const rep = (run_id: string, ended_at: string | null, over: Record<string, unknown> = {}) => ({
  category: 'options', run_id, generation: 1, trigger: 'scheduled', started_at: '2026-12-18T16:00:00Z',
  ended_at, status: 'complete', persistence: 'saved', inputs: null, diagnostics_available: false,
  diagnostics: null, result: null, ...over,
});
const resp = (a: unknown, p: unknown = null) => ({ category: 'options', latest_attempt: a, previous_report: p });

function seedStocks(category: 'stocks' | 'pullback' | undefined, runId: string | null = 'A', timestamp = '2026-12-11T18:35:00Z') {
  useScanStore.setState({
    screenerMode: 'stocks',
    scanResult: null,
    stockScanRequest: (category ? { universe: [], direction: 'long', horizon: 'swing', strategy: 'pullback', category } : { universe: [], direction: 'long', horizon: 'swing', strategy: 'pullback' }) as never,
    stockScanResult: { report_run_id: runId, scan_id: 's', timestamp, candidates: [] } as never,
  });
}
function seed(mode: string, runId: string | null = 'A', timestamp = '2026-12-11T18:35:00Z') {
  useScanStore.setState({
    screenerMode: mode as 'options',
    scanResult: { report_run_id: runId, scan_id: 's', timestamp, candidates: [], rejected: [] } as never,
  });
}
beforeEach(() => {
  jest.clearAllMocks();
  mockPathname = '/screener/step-6-contracts';
  seed('options');
  jobsApi.mockResolvedValue(jobsResp());
});

test.each(['step-3-direction', 'step-4-ranking', 'step-5-vol-events', 'step-6-contracts', 'step-7-trade-card'])('1: newer run names both times and origin on %s', async slug => {
  mockPathname = `/screener/${slug}`;
  latest.mockResolvedValue(resp(rep('B', '2026-12-18T16:33:00Z')));
  jobsApi.mockResolvedValue(jobsResp([job()]));
  render(<NewerScanNotice timeZone="UTC" />);
  const note = await screen.findByRole('status');
  expect(note).toHaveTextContent('11 Dec 2026, 18:35');
  expect(note).toHaveTextContent('18 Dec 2026, 16:33');
  expect(note).toHaveTextContent('from phone');
  expect(latest).toHaveBeenCalledWith('options', expect.anything());
  expect(jobsApi).toHaveBeenCalled();
});

test('2: no matching job -> schedule; jobs read rejects -> phone or schedule, not the error alert', async () => {
  latest.mockResolvedValue(resp(rep('B', '2026-12-18T16:33:00Z')));
  const first = render(<NewerScanNotice timeZone="UTC" />);
  expect(await screen.findByRole('status')).toHaveTextContent('from schedule');
  first.unmount();
  jobsApi.mockRejectedValue(new Error('jobs down'));
  render(<NewerScanNotice timeZone="UTC" />);
  const note = await screen.findByRole('status');
  expect(note).toHaveTextContent('from phone or schedule');
  expect(screen.queryByRole('alert')).toBeNull();
});

test('4: latest failed after the table, previous_report null -> may have been replaced', async () => {
  latest.mockResolvedValue(resp(rep('B', '2026-12-18T16:33:00Z', { status: 'failed' })));
  render(<NewerScanNotice timeZone="UTC" />);
  const note = await screen.findByRole('status');
  expect(note).toHaveTextContent(/may have been replaced/);
  expect(note).toHaveTextContent('A Options scan finished 18 Dec 2026, 16:33 (schedule, failed) after the run these tables show (11 Dec 2026, 18:35)');
  expect(screen.getByRole('button', { name: 'View saved report' })).toBeInTheDocument();
});

test('4: succeeded phone job after the table with no visible report -> may have been replaced', async () => {
  latest.mockResolvedValue(resp(null));
  jobsApi.mockResolvedValue(jobsResp([job()]));
  render(<NewerScanNotice timeZone="UTC" />);
  const note = await screen.findByRole('status');
  expect(note).toHaveTextContent(/may have been replaced/);
  expect(note).toHaveTextContent('18 Dec 2026, 16:34 (phone, succeeded)');
});

test('4b: previous_report is the table run, latest failed later -> replaced', async () => {
  latest.mockResolvedValue(resp(rep('B', '2026-12-18T16:33:00Z', { status: 'failed' }), rep('A', '2026-12-11T18:40:00Z')));
  render(<NewerScanNotice timeZone="UTC" />);
  expect(await screen.findByRole('status')).toHaveTextContent(/may have been replaced/);
});

test('4c: running manual latest, older previous, succeeded schedule run after the table -> replaced naming schedule', async () => {
  latest.mockResolvedValue(resp(rep('B', null, { status: 'running', trigger: 'manual' }), rep('C', '2026-12-01T00:00:00Z')));
  jobsApi.mockResolvedValue(jobsResp([], [job({ id: 's1', origin: 'schedule', finished_at: '2026-12-18T17:00:00Z' })]));
  render(<NewerScanNotice timeZone="UTC" />);
  const note = await screen.findByRole('status');
  expect(note).toHaveTextContent(/may have been replaced/);
  expect(note).toHaveTextContent('(schedule, succeeded)');
});

test.each(['failed', 'cancelled'])('4d: latest %s with trigger scheduled and a matching %s phone job -> phone', async status => {
  latest.mockResolvedValue(resp(rep('B', '2026-12-18T16:33:00Z', { status })));
  jobsApi.mockResolvedValue(jobsResp([job({ status })]));
  render(<NewerScanNotice timeZone="UTC" />);
  expect(await screen.findByRole('status')).toHaveTextContent(`(phone, ${status})`);
});

test('re-check does not close an open drawer; changed table run resets the verdict', async () => {
  latest.mockResolvedValue(resp(rep('B', '2026-12-18T16:33:00Z')));
  render(<NewerScanNotice timeZone="UTC" />);
  fireEvent.click(await screen.findByRole('button', { name: 'View newer run' }));
  let release!: (v: unknown) => void;
  latest.mockImplementationOnce(() => new Promise(r => { release = r; }));
  act(() => { window.dispatchEvent(new Event('focus')); });
  await waitFor(() => expect(latest).toHaveBeenCalledTimes(2));
  expect(screen.getByRole('status')).toBeInTheDocument();
  expect(screen.getByTestId('inspector')).toHaveAttribute('data-open', 'true');
  await act(async () => { release(resp(rep('B', '2026-12-18T16:33:00Z'))); });
  expect(screen.getByRole('status')).toBeInTheDocument();
  expect(screen.getByTestId('inspector')).toHaveAttribute('data-open', 'true');
  latest.mockImplementationOnce(() => new Promise(() => {}));
  act(() => { seed('options', 'Z', '2026-12-18T16:40:00Z'); });
  await waitFor(() => expect(latest).toHaveBeenCalledTimes(3));
  expect(screen.queryByRole('status')).toBeNull();
});

test('unknown verdict (unparseable table time) -> "may be newer" message and a "View saved report" button, not "View newer run"', async () => {
  seed('options', 'A', 'garbage');
  latest.mockResolvedValue(resp(rep('B', '2026-12-18T16:33:00Z')));
  render(<NewerScanNotice timeZone="UTC" />);
  expect(await screen.findByRole('status')).toHaveTextContent(/it may be newer/);
  expect(screen.queryByRole('button', { name: 'View newer run' })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'View saved report' }));
  expect(screen.getByTestId('inspector')).toHaveAttribute('data-open', 'true');
});

test('3: table run equals latest complete run -> no notice', async () => {
  latest.mockResolvedValue(resp(rep('A', '2026-12-18T16:33:00Z')));
  const { container } = render(<NewerScanNotice timeZone="UTC" />);
  await waitFor(() => expect(latest).toHaveBeenCalled());
  await act(async () => {});
  expect(container).toBeEmptyDOMElement();
});

test('4: running attempt only -> no notice', async () => {
  latest.mockResolvedValue(resp(rep('B', null, { status: 'running' }), rep('C', '2026-12-01T00:00:00Z')));
  const { container } = render(<NewerScanNotice timeZone="UTC" />);
  await waitFor(() => expect(latest).toHaveBeenCalled());
  await act(async () => {});
  expect(container).toBeEmptyDOMElement();
});

test('5: no backend report -> no notice', async () => {
  latest.mockResolvedValue(resp(null));
  const { container } = render(<NewerScanNotice timeZone="UTC" />);
  await waitFor(() => expect(latest).toHaveBeenCalled());
  await act(async () => {});
  expect(container).toBeEmptyDOMElement();
});

test('6: read failure -> could-not-check alert, never up to date; Check again re-requests', async () => {
  latest.mockRejectedValueOnce(new Error('down'));
  render(<NewerScanNotice timeZone="UTC" />);
  const alert = await screen.findByRole('alert');
  expect(alert).toHaveTextContent(/could not check/i);
  expect(alert).toHaveTextContent('11 Dec 2026, 18:35');
  expect(alert.textContent).not.toMatch(/up to date/i);
  latest.mockResolvedValueOnce(resp(rep('B', '2026-12-18T16:33:00Z')));
  fireEvent.click(screen.getByRole('button', { name: 'Check again' }));
  await screen.findByRole('status');
  expect(latest).toHaveBeenCalledTimes(2);
});

test.each([
  ['step-1-regime', 'options'], ['step-2-universe', 'options'], ['step-1-regime', 'stocks'], ['step-2-universe', 'stocks'],
  ['step-4-ranking', 'stocks'], ['step-6-contracts', 'stocks'], ['step-3-direction', 'prebreakout'],
  ['step-4-prebreakout', 'prebreakout'], ['step-1-income', 'income'], ['step-3-direction', 'income'],
])('8: %s in %s mode -> no request, no notice', async (slug, mode) => {
  mockPathname = `/screener/${slug}`;
  seed(mode);
  const { container } = render(<NewerScanNotice timeZone="UTC" />);
  await act(async () => {});
  expect(latest).not.toHaveBeenCalled();
  expect(container).toBeEmptyDOMElement();
});

test('no table result -> no request, no notice', async () => {
  useScanStore.setState({ scanResult: null });
  const { container } = render(<NewerScanNotice timeZone="UTC" />);
  await act(async () => {});
  expect(latest).not.toHaveBeenCalled();
  expect(container).toBeEmptyDOMElement();
});

test('9: View newer run opens the drawer for options', async () => {
  latest.mockResolvedValue(resp(rep('B', '2026-12-18T16:33:00Z')));
  render(<NewerScanNotice timeZone="UTC" />);
  fireEvent.click(await screen.findByRole('button', { name: 'View newer run' }));
  const ins = screen.getByTestId('inspector');
  expect(ins).toHaveAttribute('data-category', 'options');
  expect(ins).toHaveAttribute('data-drawer', 'true');
});

test('10: re-checks on pathname change and shows the notice', async () => {
  latest.mockResolvedValueOnce(resp(rep('A', '2026-12-11T18:35:00Z')));
  mockPathname = '/screener/step-3-direction';
  const { rerender, container } = render(<NewerScanNotice timeZone="UTC" />);
  await waitFor(() => expect(latest).toHaveBeenCalledTimes(1));
  await act(async () => {});
  expect(container).toBeEmptyDOMElement();
  latest.mockResolvedValueOnce(resp(rep('B', '2026-12-18T16:33:00Z')));
  mockPathname = '/screener/step-6-contracts';
  rerender(<NewerScanNotice timeZone="UTC" />);
  await screen.findByRole('status');
  expect(latest).toHaveBeenCalledTimes(2);
});

test('stale response from a superseded check is dropped', async () => {
  let resolveFirst!: (v: unknown) => void;
  latest.mockImplementationOnce(() => new Promise(r => { resolveFirst = r; }));
  mockPathname = '/screener/step-3-direction';
  const { rerender, container } = render(<NewerScanNotice timeZone="UTC" />);
  latest.mockResolvedValueOnce(resp(rep('A', '2026-12-11T18:35:00Z')));
  mockPathname = '/screener/step-6-contracts';
  rerender(<NewerScanNotice timeZone="UTC" />);
  await waitFor(() => expect(latest).toHaveBeenCalledTimes(2));
  await act(async () => { resolveFirst(resp(rep('B', '2026-12-18T16:33:00Z'))); });
  expect(container).toBeEmptyDOMElement();
});

describe('Stocks mode (#991)', () => {
  test.each(['step-3-direction', 'step-4-stocks', 'step-6-backtest', 'step-7-position-card'])('7: pullback category on %s reads pullback and names Pullback', async slug => {
    mockPathname = `/screener/${slug}`;
    seedStocks('pullback');
    latest.mockResolvedValue(resp(rep('B', '2026-12-18T16:33:00Z', { category: 'pullback' })));
    render(<NewerScanNotice timeZone="UTC" />);
    const note = await screen.findByRole('status');
    expect(latest).toHaveBeenCalledWith('pullback', expect.anything());
    expect(note).toHaveTextContent('A newer Pullback scan finished 18 Dec 2026, 16:33');
    expect(note).toHaveTextContent('11 Dec 2026, 18:35');
    fireEvent.click(screen.getByRole('button', { name: 'View newer run' }));
    expect(screen.getByTestId('inspector')).toHaveAttribute('data-category', 'pullback');
  });

  test.each(['step-4-stocks', 'step-7-position-card'])('stocks newer then none on %s; missing category defaults to stocks', async slug => {
    mockPathname = `/screener/${slug}`;
    seedStocks(undefined);
    latest.mockResolvedValueOnce(resp(rep('B', '2026-12-18T16:33:00Z', { category: 'stocks' })));
    const first = render(<NewerScanNotice timeZone="UTC" />);
    expect(await screen.findByRole('status')).toHaveTextContent('A newer Stocks scan finished');
    expect(latest).toHaveBeenCalledWith('stocks', expect.anything());
    first.unmount();
    latest.mockResolvedValueOnce(resp(rep('A', '2026-12-18T16:33:00Z', { category: 'stocks' })));
    const { container } = render(<NewerScanNotice timeZone="UTC" />);
    await waitFor(() => expect(latest).toHaveBeenCalledTimes(2));
    await act(async () => {});
    expect(container).toBeEmptyDOMElement();
  });

  test('stocks replaced via succeeded stocks phone job after the table; options job ignored', async () => {
    mockPathname = '/screener/step-4-stocks';
    seedStocks('stocks');
    latest.mockResolvedValue({ category: 'stocks', latest_attempt: null, previous_report: null });
    jobsApi.mockResolvedValue(jobsResp([job({ mode: 'options', finished_at: '2026-12-18T18:00:00Z' }), job({ id: 'j2', mode: 'stocks' })]));
    render(<NewerScanNotice timeZone="UTC" />);
    const note = await screen.findByRole('status');
    expect(note).toHaveTextContent('A Stocks/Pullback scan finished 18 Dec 2026, 16:34 (phone, succeeded)');
    expect(note).toHaveTextContent(/may have been replaced/);
  });

  test('category change resets the verdict', async () => {
    mockPathname = '/screener/step-4-stocks';
    seedStocks('stocks');
    latest.mockResolvedValueOnce(resp(rep('B', '2026-12-18T16:33:00Z', { category: 'stocks' })));
    render(<NewerScanNotice timeZone="UTC" />);
    await screen.findByRole('status');
    latest.mockImplementationOnce(() => new Promise(() => {}));
    act(() => { seedStocks('pullback'); });
    await waitFor(() => expect(latest).toHaveBeenLastCalledWith('pullback', expect.anything()));
    expect(screen.queryByRole('status')).toBeNull();
  });

  test('stocks mode on an options slug (step-4-ranking) makes no request', async () => {
    mockPathname = '/screener/step-4-ranking';
    seedStocks('stocks');
    useScanStore.setState({ scanResult: { report_run_id: 'A', scan_id: 's', timestamp: '2026-12-11T18:35:00Z', candidates: [], rejected: [] } as never });
    const { container } = render(<NewerScanNotice timeZone="UTC" />);
    await act(async () => {});
    expect(latest).not.toHaveBeenCalled();
    expect(container).toBeEmptyDOMElement();
  });
});
