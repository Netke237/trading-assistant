/**
 * INCOME-SCAN-JOB (#971): runIncomeScan starts a background job and polls it.
 */
import { runIncomeScan, type IncomeScanResult } from '@/lib/incomeScan';

jest.mock('@/lib/apiBase', () => ({ getApiBase: () => 'http://api' }));

const ID = 'a'.repeat(32);
const RESULT = { mode: 'monthly_churn', beginner_only: false, candidates: [] } as unknown as IncomeScanResult;

function job(status: string, extra: Record<string, unknown> = {}) {
  return { id: ID, status, mode: 'monthly_churn', beginner_only: false, created_at: 'x',
    finished_at: null, elapsed_s: null, error: null, message: null, result: null, ...extra };
}

function res(status: number, body: unknown) {
  return { ok: status >= 200 && status < 300, status, json: async () => body } as Response;
}

let fetchMock: jest.Mock;

beforeEach(() => {
  jest.useFakeTimers();
  fetchMock = jest.fn();
  global.fetch = fetchMock as unknown as typeof fetch;
});
afterEach(() => jest.useRealTimers());

async function settle<T>(p: Promise<T>): Promise<T> {
  for (let i = 0; i < 20; i += 1) {
    await jest.advanceTimersByTimeAsync(1500);
  }
  return p;
}

test('202 → running → succeeded resolves to the result', async () => {
  fetchMock
    .mockResolvedValueOnce(res(202, job('running')))
    .mockResolvedValueOnce(res(200, job('running')))
    .mockResolvedValueOnce(res(200, job('succeeded', { result: RESULT })));
  const p = runIncomeScan('monthly_churn', undefined, false);
  await expect(settle(p)).resolves.toEqual(RESULT);
  expect(fetchMock.mock.calls[0][0]).toBe('http://api/api/income/scan-jobs');
  expect(fetchMock.mock.calls[0][1].method).toBe('POST');
  expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ mode: 'monthly_churn', beginner_only: false });
  expect(fetchMock.mock.calls[1][0]).toBe(`http://api/api/income/scan-jobs/${ID}`);
  expect(fetchMock).toHaveBeenCalledTimes(3);
});

test('a failed job rejects with its fixed message', async () => {
  fetchMock
    .mockResolvedValueOnce(res(202, job('running')))
    .mockResolvedValueOnce(res(200, job('failed', { error: 'scan_failed', message: 'Income scan failed.' })));
  const p = runIncomeScan('monthly_churn');
  const assertion = expect(p).rejects.toThrow('Income scan failed.');
  await settle(p.catch(() => undefined));
  await assertion;
});

test('a lost job (404) rejects with the lost message', async () => {
  fetchMock
    .mockResolvedValueOnce(res(202, job('running')))
    .mockResolvedValueOnce(res(404, { detail: 'Income scan job not found' }));
  const p = runIncomeScan('monthly_churn');
  const assertion = expect(p).rejects.toThrow('The Income scan was lost (the server may have restarted). Run it again.');
  await settle(p.catch(() => undefined));
  await assertion;
});

test('409 with the same settings joins the running job', async () => {
  fetchMock
    .mockResolvedValueOnce(res(409, { detail: { message: 'An Income scan is already running', existing: job('running') } }))
    .mockResolvedValueOnce(res(200, job('succeeded', { result: RESULT })));
  await expect(settle(runIncomeScan('monthly_churn', undefined, false))).resolves.toEqual(RESULT);
  expect(fetchMock.mock.calls[1][0]).toBe(`http://api/api/income/scan-jobs/${ID}`);
});

test('409 with other settings rejects and never polls', async () => {
  fetchMock.mockResolvedValueOnce(
    res(409, { detail: { message: 'An Income scan is already running', existing: job('running') } }));
  const p = runIncomeScan('monthly_churn', undefined, true);
  const assertion = expect(p).rejects.toThrow(
    'An Income scan with other settings is already running. Wait for it to finish, then run again.');
  await settle(p.catch(() => undefined));
  await assertion;
  expect(fetchMock).toHaveBeenCalledTimes(1);
});

test('a non-OK start keeps the existing error format', async () => {
  fetchMock.mockResolvedValueOnce(res(503, { detail: 'Income rules file is unusable' }));
  await expect(runIncomeScan('monthly_churn')).rejects.toThrow(
    'API /api/income/scan-jobs → 503: Income rules file is unusable');
});

test('abort during the wait rejects with an AbortError and stops polling', async () => {
  fetchMock.mockResolvedValueOnce(res(202, job('running')));
  const ctl = new AbortController();
  const p = runIncomeScan('monthly_churn', ctl.signal, false);
  const assertion = expect(p).rejects.toMatchObject({ name: 'AbortError' });
  await jest.advanceTimersByTimeAsync(100);
  ctl.abort();
  await settle(p.catch(() => undefined));
  await assertion;
  expect(fetchMock).toHaveBeenCalledTimes(1);
});

test('a poll answered with another job id is rejected, never taken as this result', async () => {
  fetchMock
    .mockResolvedValueOnce(res(202, job('running')))
    .mockResolvedValueOnce(res(200, job('succeeded', { id: 'b'.repeat(32), result: RESULT })));
  const p = runIncomeScan('monthly_churn');
  const assertion = expect(p).rejects.toThrow('Income scan failed');
  await settle(p.catch(() => undefined));
  await assertion;
});
