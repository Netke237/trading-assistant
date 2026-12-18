import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { setApiBase } from '@/lib/apiBase';
import { resetLockState } from '@/lib/mobile/lockState';
import { formatLocalTime } from '@/lib/mobile/formatTime';
import { ScanScreen } from '../ScanJobs/ScanScreen';
import { ScanJobScreen } from '../ScanJobs/ScanJobScreen';
import {
  ENTRY_ID, JOB_ID, RUN_ID, candidate, job, scanDetail, scanEntries, scanJobs, scheduledRun,
} from '../../../__mocks__/mobileScanFakes';

// The phone tree must not load a desktop store, directly or through a helper.
jest.mock('@/lib/scanStore', () => { throw new Error('desktop store imported'); });
jest.mock('@/lib/searchProfilesStore', () => { throw new Error('desktop store imported'); });

const API = 'https://api.example.test';
let log: string[];
let answers: Record<string, { status: number; body: unknown } | 'throw'>;

beforeEach(() => {
  jest.useFakeTimers();
  jest.setSystemTime(new Date(2026, 11, 2, 10, 0, 0));
  setApiBase(API);
  resetLockState();
  log = [];
  answers = {
    'GET /api/scan-jobs/entries': { status: 200, body: scanEntries },
    'GET /api/scan-jobs': { status: 200, body: scanJobs() },
    [`GET /api/scan-jobs/${JOB_ID}`]: { status: 200, body: scanDetail() },
    'POST /api/scan-jobs': { status: 202, body: job({ status: 'queued' }) },
    [`POST /api/scan-jobs/${JOB_ID}/cancel`]: { status: 200, body: job({ status: 'cancelled' }) },
  };
  window.fetch = jest.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? 'GET'} ${url.replace(API, '')}`;
    log.push(key);
    const answer = answers[key] ?? { status: 404, body: {} };
    if (answer === 'throw') throw new TypeError('Failed to fetch');
    return { status: answer.status, ok: answer.status < 300, json: async () => answer.body };
  }) as unknown as typeof window.fetch;
});
afterEach(() => { cleanup(); setApiBase(null); jest.useRealTimers(); });

const settle = () => act(async () => { for (let i = 0; i < 5; i += 1) await jest.advanceTimersByTimeAsync(10); });
/** A job list where the first saved scan's only run is `last` (runsByEntry: MOBILE-SCHEDULED-RESULTS T3). */
const listOf = (jobs: unknown[], last: unknown) => ({ jobs, lastByEntry: { [ENTRY_ID]: last }, runsByEntry: { [ENTRY_ID]: [last] } });
const live = (status: 'queued' | 'running') => ({
  status: 200, body: listOf([job({ status, finished_at: null })], job({ status, finished_at: null })),
});
const gets = (path: string) => log.filter((k) => k === `GET ${path}`).length;

describe('the saved-scan list', () => {
  it('shows each saved scan with the last run: state, time, counts, regime, and a way to open it', async () => {
    render(<ScanScreen />);
    await settle();
    const first = screen.getByRole('article', { name: 'Swing options' });
    const [phone] = within(first).getAllByRole('group');
    expect(within(phone).getByText('Succeeded')).toBeInTheDocument();
    expect(within(phone).getByText(`Finished ${formatLocalTime(Date.parse('2026-12-02T14:55:00+00:00'))}`)).toBeInTheDocument();
    expect(phone.textContent).toMatch(/3 candidates/);
    expect(phone.textContent).toMatch(/PASS 1/);
    expect(phone.textContent).toMatch(/CAUTION 1/);
    expect(phone.textContent).toMatch(/REJECT 1/);
    expect(phone.textContent).toMatch(/Bullish/);
    expect(within(phone).getByRole('link', { name: 'Open results' })).toHaveAttribute('href', `#/scan/${JOB_ID}`);
    // A saved scan that never ran has nothing to open.
    const second = screen.getByRole('article', { name: 'Stock pullbacks' });
    expect(second.textContent).toMatch(/Never run/);
    expect(within(second).queryByRole('link')).toBeNull();
  });

  it('shows every run of a saved scan in the server order, each with its origin, "Latest" on the first', async () => {
    render(<ScanScreen />);
    await settle();
    const runs = within(screen.getByRole('article', { name: 'Swing options' })).getAllByRole('group');
    expect(runs).toHaveLength(2);
    expect(runs[0].textContent).toMatch(/^Phone run/);
    expect(runs[0].textContent).toMatch(/Latest/);
    expect(within(runs[0]).getByRole('link', { name: 'Open results' })).toHaveAttribute('href', `#/scan/${JOB_ID}`);
    expect(runs[1].textContent).toMatch(/^Scheduled run/);
    expect(runs[1].textContent).not.toMatch(/Latest/);
    expect(within(runs[1]).getByRole('link', { name: 'Open results' })).toHaveAttribute('href', `#/scan/scheduled/${RUN_ID}`);
  });

  it('never re-sorts: a scheduled run the server puts first is the latest', async () => {
    const earlier = job({ finished_at: '2026-12-02T18:00:00+00:00' });
    answers['GET /api/scan-jobs'] = {
      status: 200, body: { jobs: [earlier], lastByEntry: { [ENTRY_ID]: earlier }, runsByEntry: { [ENTRY_ID]: [scheduledRun(), earlier] } },
    };
    render(<ScanScreen />);
    await settle();
    const runs = within(screen.getByRole('article', { name: 'Swing options' })).getAllByRole('group');
    expect(runs.map((r) => r.textContent?.match(/^(Phone run|Scheduled run)(Latest)?/)?.[0])).toEqual(['Scheduled runLatest', 'Phone run']);
  });

  it.each([
    ['unavailable with no count', { result_unavailable: true, candidate_count: null }],
    ['unavailable with a zero count', { result_unavailable: true, candidate_count: 0 }],
    ['available but with no count', { result_unavailable: false, candidate_count: null }],
  ])('prints no count for a succeeded run whose result is %s, only "Result unavailable"', async (_n, over) => {
    const run = scheduledRun({ status_counts: null, regime: null, ...over });
    answers['GET /api/scan-jobs'] = { status: 200, body: { jobs: [], lastByEntry: {}, runsByEntry: { [ENTRY_ID]: [run] } } };
    render(<ScanScreen />);
    await settle();
    const text = screen.getByRole('article', { name: 'Swing options' }).textContent ?? '';
    expect(text).toMatch(/Succeeded/);
    expect(text).toMatch(/Result unavailable/);
    expect(text).not.toMatch(/candidates/i);
    expect(text).not.toMatch(/null/);
  });

  it('offers Start when only a scheduled run exists, and polls for nothing', async () => {
    answers['GET /api/scan-jobs'] = { status: 200, body: { jobs: [], lastByEntry: {}, runsByEntry: { [ENTRY_ID]: [scheduledRun()] } } };
    render(<ScanScreen />);
    await settle();
    const card = screen.getByRole('article', { name: 'Swing options' });
    expect(within(card).getByRole('button', { name: 'Start Swing options' })).toBeInTheDocument();
    expect(within(card).queryByRole('button', { name: 'Cancel Swing options' })).toBeNull();
    expect(card.textContent).not.toMatch(/Never run/);
    const before = log.length;
    await act(async () => { await jest.advanceTimersByTimeAsync(60_000); });
    expect(log.length).toBe(before);
  });

  it('Start, Cancel and the poll follow the phone job, not the run listed first', async () => {
    const running = job({ status: 'running', finished_at: null });
    answers['GET /api/scan-jobs'] = {
      status: 200, body: { jobs: [running], lastByEntry: { [ENTRY_ID]: running }, runsByEntry: { [ENTRY_ID]: [running, scheduledRun()] } },
    };
    render(<ScanScreen />);
    await settle();
    // A scheduled run listed first never takes Cancel away from the live phone job.
    answers['GET /api/scan-jobs'] = {
      status: 200, body: { jobs: [running], lastByEntry: { [ENTRY_ID]: running }, runsByEntry: { [ENTRY_ID]: [scheduledRun(), running] } },
    };
    const before = gets('/api/scan-jobs');
    await act(async () => { await jest.advanceTimersByTimeAsync(5_000); });
    expect(gets('/api/scan-jobs')).toBe(before + 1);
    const card = screen.getByRole('article', { name: 'Swing options' });
    expect(within(card).queryByRole('button', { name: 'Start Swing options' })).toBeNull();
    fireEvent.click(within(card).getByRole('button', { name: 'Cancel Swing options' }));
    await settle();
    expect(log.filter((k) => k.startsWith('POST '))).toEqual([`POST /api/scan-jobs/${JOB_ID}/cancel`]);
  });

  it('says a result from an earlier day is stale', async () => {
    answers['GET /api/scan-jobs'] = { status: 200, body: listOf([], job({ stale: true })) };
    render(<ScanScreen />);
    await settle();
    expect(screen.getByRole('article', { name: 'Swing options' }).textContent)
      .toMatch(/Stale since /);
  });

  it('shows the fixed error text of a failed run, never anything else', async () => {
    answers['GET /api/scan-jobs'] = {
      status: 200, body: listOf([], job({ status: 'failed', error: 'scan_failed', status_counts: null })),
    };
    render(<ScanScreen />);
    await settle();
    const card = screen.getByRole('article', { name: 'Swing options' });
    expect(card.textContent).toMatch(/Failed/);
    expect(card.textContent).toMatch(/The scan failed/);
  });

  it('starts a scan with one POST and shows it queued', async () => {
    render(<ScanScreen />);
    await settle();
    answers['GET /api/scan-jobs'] = live('queued');
    fireEvent.click(screen.getByRole('button', { name: 'Start Swing options' }));
    await settle();
    expect(log.filter((k) => k.startsWith('POST '))).toEqual(['POST /api/scan-jobs']);
    const card = screen.getByRole('article', { name: 'Swing options' });
    expect(within(card).getByText('Queued')).toBeInTheDocument();
    expect(within(card).queryByRole('button', { name: 'Start Swing options' })).toBeNull();
    expect(within(card).getByRole('button', { name: 'Cancel Swing options' })).toBeInTheDocument();
  });

  it('cancels a live job with one POST', async () => {
    answers['GET /api/scan-jobs'] = live('running');
    render(<ScanScreen />);
    await settle();
    answers['GET /api/scan-jobs'] = { status: 200, body: scanJobs() };
    fireEvent.click(screen.getByRole('button', { name: 'Cancel Swing options' }));
    await settle();
    expect(log.filter((k) => k.startsWith('POST '))).toEqual([`POST /api/scan-jobs/${JOB_ID}/cancel`]);
  });

  it('polls every 5 s only while a job is live', async () => {
    answers['GET /api/scan-jobs'] = live('running');
    render(<ScanScreen />);
    await settle();
    const before = gets('/api/scan-jobs');
    await act(async () => { await jest.advanceTimersByTimeAsync(5_000); });
    await act(async () => { await jest.advanceTimersByTimeAsync(5_000); });
    expect(gets('/api/scan-jobs')).toBe(before + 2);
    // It ends: the next poll sees a finished job and polling stops.
    answers['GET /api/scan-jobs'] = { status: 200, body: scanJobs() };
    await act(async () => { await jest.advanceTimersByTimeAsync(5_000); });
    const done = gets('/api/scan-jobs');
    await act(async () => { await jest.advanceTimersByTimeAsync(60_000); });
    expect(gets('/api/scan-jobs')).toBe(done);
  });

  it('does not poll at all when nothing is live', async () => {
    render(<ScanScreen />);
    await settle();
    const before = log.length;
    await act(async () => { await jest.advanceTimersByTimeAsync(60_000); });
    expect(log.length).toBe(before);
  });

  it('stops polling when it unmounts', async () => {
    answers['GET /api/scan-jobs'] = live('running');
    const view = render(<ScanScreen />);
    await settle();
    view.unmount();
    const before = log.length;
    await act(async () => { await jest.advanceTimersByTimeAsync(30_000); });
    expect(log.length).toBe(before);
  });

  it('says it needs a connection when offline, and shows no saved result', async () => {
    answers['GET /api/scan-jobs/entries'] = 'throw';
    answers['GET /api/scan-jobs'] = 'throw';
    render(<ScanScreen />);
    await settle();
    expect(screen.getByText('Scans need a connection')).toBeInTheDocument();
    expect(screen.queryByRole('article')).toBeNull();
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('says unavailable on a server error, not offline', async () => {
    answers['GET /api/scan-jobs'] = { status: 500, body: {} };
    render(<ScanScreen />);
    await settle();
    expect(screen.getByText('Scans unavailable')).toBeInTheDocument();
  });
});

describe('a job and its results', () => {
  const open = async () => { render(<ScanJobScreen jobId={JOB_ID} />); await settle(); };
  const card = (symbol: string) => screen.getByRole('article', { name: symbol });

  it('shows every field on the card, with REJECT and CAUTION visible', async () => {
    await open();
    const aapl = card('AAPL').textContent ?? '';
    for (const part of ['PASS', '82', 'ALIGNED', '41', 'Earnings', '30', '2.4', '205.5']) expect(aapl).toContain(part);
    expect(card('MSFT').textContent).toContain('CAUTION');
    const tsla = card('TSLA').textContent ?? '';
    expect(tsla).toContain('REJECT');
    expect(tsla).toMatch(/Event veto/);
    // A field the scan did not store is a dash.
    expect(within(card('TSLA')).getByText('IV rank').nextElementSibling?.textContent).toBe('—');
    expect(within(card('TSLA')).getByText('Reward/risk').nextElementSibling?.textContent).toBe('—');
  });

  it('prints the stored numbers as they are and computes none', async () => {
    answers[`GET /api/scan-jobs/${JOB_ID}`] = {
      status: 200, body: scanDetail({ candidates: [candidate({ score: 77.123456, reward_risk: 1.987654, iv_rank: 12.5 })] }),
    };
    await open();
    const text = card('AAPL').textContent ?? '';
    expect(text).toContain('77.123456');
    expect(text).toContain('1.987654');
    expect(text).toContain('12.5');
  });

  it('shows "stale since" for a result from an earlier day, and not otherwise', async () => {
    await open();
    expect(screen.queryByRole('note')).toBeNull();
    cleanup();
    answers[`GET /api/scan-jobs/${JOB_ID}`] = { status: 200, body: scanDetail({ stale: true }) };
    await open();
    expect(screen.getByRole('note').textContent)
      .toBe(`Stale since ${formatLocalTime(Date.parse('2026-12-02T14:55:00+00:00'))}`);
  });

  it('polls a live job every 5 s and offers Cancel, a finished one neither', async () => {
    answers[`GET /api/scan-jobs/${JOB_ID}`] = { status: 200, body: scanDetail({ status: 'running', finished_at: null, candidates: [] }) };
    await open();
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeInTheDocument();
    const before = gets(`/api/scan-jobs/${JOB_ID}`);
    await act(async () => { await jest.advanceTimersByTimeAsync(10_000); });
    expect(gets(`/api/scan-jobs/${JOB_ID}`)).toBe(before + 2);
    answers[`GET /api/scan-jobs/${JOB_ID}`] = { status: 200, body: scanDetail() };
    await act(async () => { await jest.advanceTimersByTimeAsync(5_000); });
    expect(screen.queryByRole('button', { name: 'Cancel' })).toBeNull();
    const done = gets(`/api/scan-jobs/${JOB_ID}`);
    await act(async () => { await jest.advanceTimersByTimeAsync(60_000); });
    expect(gets(`/api/scan-jobs/${JOB_ID}`)).toBe(done);
  });

  it('cancels with one POST', async () => {
    answers[`GET /api/scan-jobs/${JOB_ID}`] = { status: 200, body: scanDetail({ status: 'running', candidates: [] }) };
    await open();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    await settle();
    expect(log.filter((k) => k.startsWith('POST '))).toEqual([`POST /api/scan-jobs/${JOB_ID}/cancel`]);
  });

  it('says so when the job no longer exists, and when offline', async () => {
    answers[`GET /api/scan-jobs/${JOB_ID}`] = { status: 404, body: {} };
    await open();
    expect(screen.getByText('Scan not available')).toBeInTheDocument();
    cleanup();
    answers[`GET /api/scan-jobs/${JOB_ID}`] = 'throw';
    await open();
    expect(screen.getByText('Scans need a connection')).toBeInTheDocument();
    expect(screen.queryByRole('article')).toBeNull();
  });

  it('links back to the list', async () => {
    await open();
    expect(screen.getByRole('link', { name: 'Saved scans' })).toHaveAttribute('href', '#/scan');
  });
});
