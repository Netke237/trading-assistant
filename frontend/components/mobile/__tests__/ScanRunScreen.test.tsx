import { act, cleanup, render, screen } from '@testing-library/react';
import { setApiBase } from '@/lib/apiBase';
import { resetLockState } from '@/lib/mobile/lockState';
import { formatLocalTime } from '@/lib/mobile/formatTime';
import { ScanRunScreen } from '../ScanJobs/ScanRunScreen';
import { RUN_ID, scanDetail, scheduledRun } from '../../../__mocks__/mobileScanFakes';

// The phone tree must not load a desktop store, directly or through a helper.
jest.mock('@/lib/scanStore', () => { throw new Error('desktop store imported'); });
jest.mock('@/lib/searchProfilesStore', () => { throw new Error('desktop store imported'); });

const API = 'https://api.example.test';
const PATH = `GET /api/scan-jobs/scheduled/${RUN_ID}`;
let log: string[];
let answer: { status: number; body: unknown } | 'throw';

beforeEach(() => {
  jest.useFakeTimers();
  jest.setSystemTime(new Date(2026, 11, 2, 10, 0, 0));
  setApiBase(API);
  resetLockState();
  log = [];
  answer = { status: 200, body: scanDetail({ ...scheduledRun() }) };
  window.fetch = jest.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? 'GET'} ${url.replace(API, '')}`;
    log.push(key);
    const reply = key === PATH ? answer : { status: 404, body: {} };
    if (reply === 'throw') throw new TypeError('Failed to fetch');
    return { status: reply.status, ok: reply.status < 300, json: async () => reply.body };
  }) as unknown as typeof window.fetch;
});
afterEach(() => { cleanup(); setApiBase(null); jest.useRealTimers(); });

const settle = () => act(async () => { for (let i = 0; i < 5; i += 1) await jest.advanceTimersByTimeAsync(10); });
const open = async () => { render(<ScanRunScreen runId={RUN_ID} />); await settle(); };
const unavailable = { result_unavailable: true, candidate_count: null, status_counts: null, regime: null, candidates: [] };

it('shows a scheduled run: origin, state, counts, regime and its cards, with no Cancel', async () => {
  await open();
  expect(log).toEqual([PATH]);
  const text = document.body.textContent ?? '';
  expect(text).toMatch(/Scheduled/);
  expect(text).toMatch(/Succeeded/);
  expect(text).toMatch(/3 candidates/);
  expect(text).toMatch(/PASS 1 · CAUTION 1 · REJECT 1/);
  expect(text).toMatch(/Regime Bullish/);
  for (const symbol of ['AAPL', 'MSFT', 'TSLA']) expect(screen.getByRole('article', { name: symbol })).toBeInTheDocument();
  expect(screen.queryByRole('button')).toBeNull();
});

it('asks once and never polls', async () => {
  await open();
  await act(async () => { await jest.advanceTimersByTimeAsync(60_000); });
  expect(log).toEqual([PATH]);
});

it.each([
  ['unavailable with no count', {}],
  ['unavailable with a zero count', { candidate_count: 0 }],
])('a succeeded run whose result is %s shows "Result unavailable" and no count, no cards, no "No candidates"', async (_n, over) => {
  answer = { status: 200, body: scanDetail({ ...scheduledRun(), ...unavailable, ...over }) };
  await open();
  const text = document.body.textContent ?? '';
  expect(text).toMatch(/Result unavailable/);
  expect(text).not.toMatch(/candidates/i);
  expect(text).not.toMatch(/null/);
  expect(text).not.toMatch(/Regime/);
  expect(screen.queryByRole('article')).toBeNull();
});

it('says "No candidates" only for a trusted empty result', async () => {
  answer = { status: 200, body: scanDetail({ ...scheduledRun(), candidate_count: 0, status_counts: { PASS: 0, CAUTION: 0, REJECT: 0 }, candidates: [] }) };
  await open();
  expect(screen.getByText('No candidates')).toBeInTheDocument();
  expect(document.body.textContent).not.toMatch(/Result unavailable/);
});

it('shows the fixed error text of a failed run', async () => {
  answer = {
    status: 200,
    body: scanDetail({ ...scheduledRun(), status: 'failed', error: 'scan_failed', candidate_count: null, status_counts: null, regime: null, candidates: [] }),
  };
  await open();
  const text = document.body.textContent ?? '';
  expect(text).toMatch(/Failed/);
  expect(text).toMatch(/The scan failed/);
  expect(text).not.toMatch(/candidates/i);
  expect(text).not.toMatch(/Result unavailable/);
});

it('shows "stale since" for a result from an earlier day', async () => {
  answer = { status: 200, body: scanDetail({ ...scheduledRun(), stale: true }) };
  await open();
  expect(screen.getByRole('note').textContent).toBe(`Stale since ${formatLocalTime(Date.parse('2026-12-02T14:55:00+00:00'))}`);
});

it('says so when the run no longer exists, and when offline', async () => {
  answer = { status: 404, body: {} };
  await open();
  expect(screen.getByText('Scan not available')).toBeInTheDocument();
  cleanup();
  answer = 'throw';
  await open();
  expect(screen.getByText('Scans need a connection')).toBeInTheDocument();
  expect(screen.queryByRole('article')).toBeNull();
});

it('links back to the list', async () => {
  await open();
  expect(screen.getByRole('link', { name: 'Saved scans' })).toHaveAttribute('href', '#/scan');
});
