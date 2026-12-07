import { setApiBase } from '@/lib/apiBase';
import { resetLockState } from '../lockState';
import {
  cancelJob, fetchEntries, fetchJob, fetchJobs, isLive, startJob,
} from '../scanJobs';
import { ENTRY_ID, JOB_ID, job, scanDetail, scanEntries, scanJobs } from '../../../__mocks__/mobileScanFakes';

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
