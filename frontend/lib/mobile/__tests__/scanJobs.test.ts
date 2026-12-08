import { setApiBase } from '@/lib/apiBase';
import { resetLockState } from '../lockState';
import {
  cancelJob, fetchEntries, fetchJob, fetchJobs, fetchScheduledRun, isLive, startJob,
} from '../scanJobs';
import {
  ENTRY_ID, JOB_ID, RUN_ID, job, scanDetail, scanEntries, scanJobs, scheduledRun,
} from '../../../__mocks__/mobileScanFakes';

const API = 'https://api.example.test';
let calls: Array<{ url: string; init?: RequestInit }>;
let reply: { status: number; body: unknown } | 'throw';

beforeEach(() => {
  setApiBase(API);
  resetLockState();
  calls = [];
  reply = { status: 200, body: {} };
  window.fetch = jest.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    if (reply === 'throw') throw new TypeError('Failed to fetch');
    return { status: reply.status, ok: reply.status >= 200 && reply.status < 300, json: async () => reply === 'throw' ? null : reply.body };
  }) as unknown as typeof window.fetch;
});
afterEach(() => { setApiBase(null); });

describe('reading', () => {
  it('GETs the entries, the jobs and one job, with the session cookie', async () => {
    reply = { status: 200, body: scanEntries };
    expect(await fetchEntries()).toEqual({ status: 'ok', data: scanEntries });
    reply = { status: 200, body: scanJobs() };
    expect((await fetchJobs()).status).toBe('ok');
    reply = { status: 200, body: scanDetail() };
    expect((await fetchJob(JOB_ID)).status).toBe('ok');
    expect(calls.map((c) => `${c.init?.method ?? 'GET'} ${c.url}`)).toEqual([
      `GET ${API}/api/scan-jobs/entries`, `GET ${API}/api/scan-jobs`, `GET ${API}/api/scan-jobs/${JOB_ID}`,
    ]);
    calls.forEach((c) => expect(c.init).toMatchObject({ credentials: 'include', cache: 'no-store' }));
  });

  it('says offline when nothing answers, unavailable on an error or a body of the wrong shape', async () => {
    reply = 'throw';
    expect(await fetchJobs()).toEqual({ status: 'offline' });
    reply = { status: 500, body: {} };
    expect(await fetchJobs()).toEqual({ status: 'unavailable' });
    reply = { status: 200, body: { jobs: 'no' } };
    expect(await fetchJobs()).toEqual({ status: 'unavailable' });
    reply = { status: 200, body: [{ id: 3 }] };
    expect(await fetchEntries()).toEqual({ status: 'unavailable' });
  });

  it('never builds a path from an id that is not 32 lowercase hex', async () => {
    for (const id of ['../x', 'A'.repeat(32), 'a'.repeat(31), `${JOB_ID}/cancel`]) {
      expect(await fetchJob(id)).toEqual({ status: 'unavailable' });
      expect(await cancelJob(id)).toEqual({ status: 'unavailable' });
    }
    expect(calls).toEqual([]);
  });
});

describe('scheduled runs (MOBILE-SCHEDULED-RESULTS)', () => {
  it('passes runsByEntry on as the server ordered it, with each run origin', async () => {
    reply = { status: 200, body: scanJobs() };
    const result = await fetchJobs();
    expect(result).toEqual({ status: 'ok', data: scanJobs() });
    if (result.status !== 'ok') throw new Error('not ok');
    expect(result.data.runsByEntry[ENTRY_ID].map((r) => r.origin)).toEqual(['phone', 'schedule']);
  });

  it('keeps a null candidate count and the unavailable flag as the server sent them', async () => {
    const unavailable = scheduledRun({ candidate_count: null, status_counts: null, regime: null, result_unavailable: true });
    reply = { status: 200, body: { jobs: [], lastByEntry: {}, runsByEntry: { [ENTRY_ID]: [unavailable] } } };
    const result = await fetchJobs();
    expect(result).toEqual({ status: 'ok', data: { jobs: [], lastByEntry: {}, runsByEntry: { [ENTRY_ID]: [unavailable] } } });
  });

  it.each([
    ['a job without an origin', { ...scanJobs(), jobs: [job({ origin: undefined })] }],
    ['a job of an unknown origin', { ...scanJobs(), jobs: [job({ origin: 'desktop' })] }],
    ['a last job without an origin', { ...scanJobs(), lastByEntry: { [ENTRY_ID]: job({ origin: null }) } }],
    ['no runsByEntry', { jobs: [job()], lastByEntry: { [ENTRY_ID]: job() } }],
    ['a runsByEntry that is a list', { ...scanJobs(), runsByEntry: [[job()]] }],
    ['a runsByEntry that is null', { ...scanJobs(), runsByEntry: null }],
    ['runs that are not a list', { ...scanJobs(), runsByEntry: { [ENTRY_ID]: job() } }],
    ['a run that is not a job', { ...scanJobs(), runsByEntry: { [ENTRY_ID]: [job(), { id: RUN_ID }] } }],
    ['a run of an unknown origin', { ...scanJobs(), runsByEntry: { [ENTRY_ID]: [scheduledRun({ origin: 'cron' })] } }],
    ['a job without result_unavailable', { ...scanJobs(), jobs: [job({ result_unavailable: undefined })] }],
    ['a last job whose result_unavailable is null', { ...scanJobs(), lastByEntry: { [ENTRY_ID]: job({ result_unavailable: null }) } }],
    ['a run whose result_unavailable is not a boolean', { ...scanJobs(), runsByEntry: { [ENTRY_ID]: [scheduledRun({ result_unavailable: 'false' })] } }],
  ])('refuses a list with %s', async (_n, body) => {
    reply = { status: 200, body };
    expect(await fetchJobs()).toEqual({ status: 'unavailable' });
  });

  it('refuses one job whose origin is missing', async () => {
    reply = { status: 200, body: scanDetail({ origin: undefined }) };
    expect(await fetchJob(JOB_ID)).toEqual({ status: 'unavailable' });
  });

  it('refuses one job or run whose result_unavailable is missing or not a boolean', async () => {
    reply = { status: 200, body: scanDetail({ result_unavailable: undefined }) };
    expect(await fetchJob(JOB_ID)).toEqual({ status: 'unavailable' });
    reply = { status: 200, body: scanDetail({ ...scheduledRun(), result_unavailable: 0 }) };
    expect(await fetchScheduledRun(RUN_ID)).toEqual({ status: 'unavailable' });
  });

  it('GETs one scheduled run under /scheduled/<uuid>, with the session cookie', async () => {
    const detail = scanDetail({ ...scheduledRun() });
    reply = { status: 200, body: detail };
    expect(await fetchScheduledRun(RUN_ID)).toEqual({ status: 'ok', data: detail });
    expect(calls.map((c) => `${c.init?.method ?? 'GET'} ${c.url}`)).toEqual([`GET ${API}/api/scan-jobs/scheduled/${RUN_ID}`]);
    expect(calls[0].init).toMatchObject({ credentials: 'include', cache: 'no-store' });
  });

  it('says unavailable for a scheduled run without candidates or origin, or on an error, and offline with no answer', async () => {
    reply = { status: 200, body: scheduledRun() };
    expect(await fetchScheduledRun(RUN_ID)).toEqual({ status: 'unavailable' });
    reply = { status: 200, body: scanDetail({ ...scheduledRun(), origin: undefined }) };
    expect(await fetchScheduledRun(RUN_ID)).toEqual({ status: 'unavailable' });
    reply = { status: 404, body: { detail: 'Not Found' } };
    expect(await fetchScheduledRun(RUN_ID)).toEqual({ status: 'unavailable' });
    reply = 'throw';
    expect(await fetchScheduledRun(RUN_ID)).toEqual({ status: 'offline' });
  });

  it('never builds a path from a run id that is not a canonical lowercase uuid', async () => {
    for (const id of [
      RUN_ID.toUpperCase(), RUN_ID.slice(1), `${RUN_ID}0`, RUN_ID.replace(/-/g, ''), JOB_ID,
      `${RUN_ID}/x`, `../${RUN_ID}`, ` ${RUN_ID}`, `${RUN_ID}\n`, '',
    ]) {
      expect(await fetchScheduledRun(id)).toEqual({ status: 'unavailable' });
    }
    expect(calls).toEqual([]);
  });
});

describe('writing', () => {
  it('starts a saved scan with one POST of its entry id', async () => {
    reply = { status: 202, body: job({ status: 'queued' }) };
    expect(await startJob(ENTRY_ID)).toEqual({ status: 'ok' });
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe(`${API}/api/scan-jobs`);
    expect(calls[0].init).toMatchObject({ method: 'POST', credentials: 'include' });
    expect(JSON.parse(calls[0].init?.body as string)).toEqual({ entry_id: ENTRY_ID });
  });

  it('reports a job already live as a conflict that names it', async () => {
    reply = { status: 409, body: { detail: { message: 'x', existing_id: JOB_ID } } };
    expect(await startJob(ENTRY_ID)).toEqual({ status: 'conflict', existingId: JOB_ID });
  });

  it('cancels with one bodyless POST to that job', async () => {
    reply = { status: 200, body: job({ status: 'cancelled' }) };
    expect((await cancelJob(JOB_ID)).status).toBe('ok');
    expect(calls.map((c) => `${c.init?.method} ${c.url}`)).toEqual([`POST ${API}/api/scan-jobs/${JOB_ID}/cancel`]);
    expect(calls[0].init?.body).toBeUndefined();
  });

  it('maps a refusal to unavailable and a missing answer to offline', async () => {
    reply = { status: 404, body: {} };
    expect(await startJob(ENTRY_ID)).toEqual({ status: 'unavailable' });
    reply = 'throw';
    expect(await cancelJob(JOB_ID)).toEqual({ status: 'offline' });
  });
});

it('knows which statuses are live', () => {
  expect(['queued', 'running'].every((s) => isLive(s))).toBe(true);
  expect(['succeeded', 'failed', 'cancelled', 'interrupted', 'x'].some((s) => isLive(s))).toBe(false);
});
