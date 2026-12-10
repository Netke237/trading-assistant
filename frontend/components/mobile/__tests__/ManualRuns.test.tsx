import { act, cleanup, render, screen, within } from '@testing-library/react';
import { setApiBase } from '@/lib/apiBase';
import { resetLockState } from '@/lib/mobile/lockState';
import { formatLocalTime } from '@/lib/mobile/formatTime';
import { fetchPart, resetMobileData } from '@/lib/mobile/mobileData';
import { ScanScreen } from '../ScanJobs/ScanScreen';
import { ManualRunScreen } from '../ScanJobs/ManualRunScreen';
import {
  MANUAL_ID, job, manualDetail, manualRun, manualRuns, scanEntries, scanJobs,
} from '../../../__mocks__/mobileScanFakes';
import { wire } from '../../../__mocks__/mobileDataFakes';

// The phone tree must not load a desktop store, directly or through a helper.
jest.mock('@/lib/scanStore', () => { throw new Error('desktop store imported'); });
jest.mock('@/lib/searchProfilesStore', () => { throw new Error('desktop store imported'); });

const API = 'https://api.example.test';
let answers: Record<string, { status: number; body: unknown } | 'throw'>;
let log: string[];

beforeEach(() => {
  jest.useFakeTimers();
  jest.setSystemTime(new Date(2026, 11, 2, 10, 0, 0));
  setApiBase(API);
  resetLockState();
  resetMobileData();
  log = [];
  answers = {
    'GET /api/scan-jobs/entries': { status: 200, body: scanEntries },
    'GET /api/scan-jobs': { status: 200, body: scanJobs() },
    'GET /api/scan-jobs/manual': { status: 200, body: manualRuns() },
    'GET /api/scan-jobs/manual/options': { status: 200, body: manualDetail() },
    'GET /api/scan/last': { status: 200, body: wire.lastScan },
  };
  window.fetch = jest.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? 'GET'} ${url.replace(API, '')}`;
    log.push(key);
    const answer = answers[key] ?? { status: 404, body: {} };
    if (answer === 'throw') throw new TypeError('Failed to fetch');
    return { status: answer.status, ok: answer.status < 300, json: async () => answer.body };
  }) as unknown as typeof window.fetch;
});
afterEach(() => { cleanup(); resetMobileData(); setApiBase(null); jest.useRealTimers(); });

const settle = () => act(async () => { for (let i = 0; i < 5; i += 1) await jest.advanceTimersByTimeAsync(10); });
const section = () => screen.getByRole('region', { name: 'Last runs on the PC' });
const row = (mode: 'options' | 'stocks') => within(section()).getByRole('group', { name: `Manual run on the PC ${mode}` });
// Read at use time: the clock is faked per test.
const finished = () => formatLocalTime(Date.parse('2026-12-02T14:55:00+00:00'));

describe('the manual section of the Scan tab', () => {
  it('shows an options row and a stocks row above the saved scans', async () => {
    render(<ScanScreen />);
    await settle();
    expect(section().textContent).toMatch(/Last runs on the PC/);
    const text = row('options').textContent ?? '';
    expect(text).toMatch(/^Manual run on the PC/);
    expect(text).toMatch(/Options/);
    expect(text).toContain(`Finished ${finished()}`);
    expect(text).toMatch(/3 candidates/);
    expect(text).toMatch(/PASS 1 · CAUTION 1 · REJECT 1/);
    expect(text).toMatch(/Regime Bullish/);
    expect(within(row('options')).getByRole('link', { name: 'Open manual options results' }))
      .toHaveAttribute('href', '#/scan/manual/options');
    // Above the saved scans.
    const first = screen.getAllByRole('article')[0];
    expect(section().compareDocumentPosition(first) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('says "Never run" for a mode with no manual run, with no link', async () => {
    render(<ScanScreen />);
    await settle();
    expect(row('stocks').textContent).toMatch(/Stocks/);
    expect(row('stocks').textContent).toMatch(/Never run/);
    expect(within(row('stocks')).queryByRole('link')).toBeNull();
  });

  it('shows the stale warning the server decided', async () => {
    answers['GET /api/scan-jobs/manual'] = { status: 200, body: manualRuns({ options: manualRun({ stale: true }) }) };
    render(<ScanScreen />);
    await settle();
    expect(row('options').textContent).toContain(`Stale since ${finished()}`);
  });

  it('says "Result unavailable" with no count for an untrusted result (e.g. stocks after a restart)', async () => {
    answers['GET /api/scan-jobs/manual'] = {
      status: 200,
      body: manualRuns({ stocks: manualRun({ mode: 'stocks', result_unavailable: true, candidate_count: null, status_counts: null, regime: null }) }),
    };
    render(<ScanScreen />);
    await settle();
    const text = row('stocks').textContent ?? '';
    expect(text).toMatch(/Result unavailable/);
    expect(text).not.toMatch(/candidates|PASS|Regime|null/);
  });

  it('keeps background runs under their saved scan, labelled by origin', async () => {
    render(<ScanScreen />);
    await settle();
    const card = screen.getByRole('article', { name: 'Swing options' });
    expect(within(card).getAllByRole('group').map((g) => g.textContent?.match(/^(Phone run|Scheduled run)/)?.[0]))
      .toEqual(['Phone run', 'Scheduled run']);
    expect(within(card).queryByText('Manual run on the PC')).toBeNull();
  });
});

describe('the manual section without a connection', () => {
  const lastScanFromPhone = async () => {
    await act(async () => { await fetchPart('lastScan'); });
    answers['GET /api/scan-jobs/manual'] = 'throw';
  };

  it('falls back to the stored last scan: its time, pre-gate status, no counts, no links', async () => {
    render(<ScanScreen />);
    await lastScanFromPhone();
    cleanup();
    render(<ScanScreen />);
    await settle();
    const fallback = section();
    const text = fallback.textContent ?? '';
    expect(text).toContain(formatLocalTime(Date.parse(wire.lastScan.timestamp)));
    expect(text).toMatch(/pre-gate status/);
    expect(text).toContain('AAPL');
    expect(text).toContain('PASS');
    expect(text).not.toMatch(/CAUTION \d|REJECT \d|PASS \d/);
    expect(within(fallback).queryByRole('link')).toBeNull();
    expect(text).not.toMatch(/Open results/);
  });

  it('says it needs a connection, and nothing else, when there is no stored scan', async () => {
    answers['GET /api/scan-jobs/manual'] = 'throw';
    render(<ScanScreen />);
    await settle();
    const text = section().textContent ?? '';
    expect(text).toMatch(/Manual runs need a connection/);
    expect(text).not.toMatch(/Never run|pre-gate/);
  });

  it('says unavailable on a server error', async () => {
    answers['GET /api/scan-jobs/manual'] = { status: 500, body: {} };
    render(<ScanScreen />);
    await settle();
    expect(section().textContent).toMatch(/Manual runs unavailable/);
  });
});

describe('the manual run screen', () => {
  const open = async (mode: 'options' | 'stocks' = 'options') => { render(<ManualRunScreen mode={mode} />); await settle(); };

  it('shows the summary and the candidates of the manual run, asked once', async () => {
    await open();
    expect(log).toEqual(['GET /api/scan-jobs/manual/options']);
    const text = document.body.textContent ?? '';
    expect(text).toMatch(/Manual run on the PC/);
    expect(text).toMatch(/3 candidates/);
    expect(text).toMatch(/PASS 1 · CAUTION 1 · REJECT 1/);
    for (const symbol of ['AAPL', 'MSFT', 'TSLA']) expect(screen.getByRole('article', { name: symbol })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Saved scans' })).toHaveAttribute('href', '#/scan');
    await act(async () => { await jest.advanceTimersByTimeAsync(60_000); });
    expect(log).toHaveLength(1);
  });

  it('says "No manual run yet" for a 404', async () => {
    answers['GET /api/scan-jobs/manual/options'] = { status: 404, body: { detail: 'whatever' } };
    await open();
    expect(screen.getByText('No manual run yet')).toBeInTheDocument();
    expect(screen.queryByRole('article')).toBeNull();
  });

  it('shows "Result unavailable" and no cards for an untrusted run', async () => {
    answers['GET /api/scan-jobs/manual/options'] = {
      status: 200, body: manualDetail({ result_unavailable: true, candidate_count: null, status_counts: null, regime: null, candidates: [] }),
    };
    await open();
    expect(document.body.textContent).toMatch(/Result unavailable/);
    expect(document.body.textContent).not.toMatch(/No candidates|candidates$/);
  });

  it('says it needs a connection offline', async () => {
    answers['GET /api/scan-jobs/manual/options'] = 'throw';
    await open();
    expect(screen.getByText('Scans need a connection')).toBeInTheDocument();
  });

  it('uses the run id as nothing but data (the job of a manual run is its scan id)', () => {
    expect(manualRun().id).toBe(MANUAL_ID);
    expect(job().origin).toBe('phone');
  });
});
