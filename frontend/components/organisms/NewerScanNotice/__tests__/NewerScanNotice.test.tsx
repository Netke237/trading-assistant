import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useScanStore } from '@/lib/scanStore';
import { api } from '@/lib/api';
import { NewerScanNotice } from '../index';

let mockPathname = '/screener/step-6-contracts';
jest.mock('next/navigation', () => ({ usePathname: () => mockPathname }));
jest.mock('@/lib/api', () => ({ api: { getLatestScanReport: jest.fn(), getLegacyScanReports: jest.fn() } }));
jest.mock('@/components/organisms/SavedScanReportInspector', () => ({
  SavedScanReportInspector: (p: { category: string; isDrawer?: boolean }) =>
    <div data-testid="inspector" data-category={p.category} data-drawer={String(!!p.isDrawer)} />,
}));
const latest = api.getLatestScanReport as jest.Mock;

const rep = (run_id: string, ended_at: string | null, over: Record<string, unknown> = {}) => ({
  category: 'options', run_id, generation: 1, trigger: 'scheduled', started_at: '2026-12-18T16:00:00Z',
  ended_at, status: 'complete', persistence: 'saved', inputs: null, diagnostics_available: false,
  diagnostics: null, result: null, ...over,
});
const resp = (a: unknown, p: unknown = null) => ({ category: 'options', latest_attempt: a, previous_report: p });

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
});

test.each(['step-3-direction', 'step-4-ranking', 'step-6-contracts'])('1: newer run names both times and origin on %s', async slug => {
  mockPathname = `/screener/${slug}`;
  latest.mockResolvedValue(resp(rep('B', '2026-12-18T16:33:00Z')));
  render(<NewerScanNotice timeZone="UTC" />);
  const note = await screen.findByRole('status');
  expect(note).toHaveTextContent('11 Dec 2026, 18:35');
  expect(note).toHaveTextContent('18 Dec 2026, 16:33');
  expect(note).toHaveTextContent('phone or schedule');
  expect(latest).toHaveBeenCalledWith('options', expect.anything());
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
  ['step-1-regime', 'options'], ['step-2-universe', 'options'], ['step-3-direction', 'stocks'],
  ['step-4-prebreakout', 'prebreakout'], ['step-1-income', 'income'],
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
