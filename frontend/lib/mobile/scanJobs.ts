/**
 * Saved scans and their jobs (MOBILE-P2-SCAN-JOBS T6). The second module that
 * may send a request method, after passkey.ts: Start and Cancel, both POST.
 * Everything goes through the one `fetch` in `request`, to /api/scan-jobs only
 * (__tests__/mobileReadOnly.static.test.ts pins the target, the method and the
 * five suffixes). Nothing is stored: a list or a result needs a connection.
 *
 * The server's answer is passed on as it is: no value is computed here. That
 * includes which run of a saved scan is the latest (MOBILE-SCHEDULED-RESULTS
 * D3): `runsByEntry` arrives already ordered, newest first.
 */
import { getApiBase } from '@/lib/apiBase';
import { reportUnauthorized } from './lockState';
import { FETCH_TIMEOUT_MS } from './mobileData';

export type ScanMode = 'options' | 'stocks';
/** queued | running | succeeded | failed | cancelled | interrupted */
export type JobStatus = string;

export interface ScanEntry {
  id: string;
  label: string | null;
  mode: ScanMode;
  profile_name: string | null;
  direction: string | null;
  horizon: string | null;
  summary: string | null;
}

export interface StatusCounts { PASS: number; CAUTION: number; REJECT: number }

/** Who started the run: a job from the phone, or the PC's scan schedule. */
export type RunOrigin = 'phone' | 'schedule';

/** A phone job or a scheduled run (MOBILE-SCHEDULED-RESULTS); both have this shape. */
export interface ScanJob {
  /** 32 lowercase hex for a phone job, a canonical lowercase uuid for a scheduled run. */
  id: string;
  origin: RunOrigin;
  entry_id: string;
  profile_name: string | null;
  mode: ScanMode;
  status: JobStatus;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  /** One of the server's fixed codes, never free text. */
  error: string | null;
  /** null when the stored result cannot be trusted (`result_unavailable`): never a zero. */
  candidate_count: number | null;
  status_counts: StatusCounts | null;
  regime: string | null;
  summary: string | null;
  /** The server's judgement: the result finished on an earlier New York trading day. */
  stale: boolean;
  /**
   * The server's judgement: a stored scheduled result whose values no longer mean
   * what the phone says they mean (plan D5), so no count, regime or card is shown.
   * Always false for a phone job.
   */
  result_unavailable: boolean;
}

/** The compact candidate the server projects from the stored result. Every field may be null. */
export interface ScanCandidate {
  symbol: string;
  price: number | null;
  score: number | null;
  status: string | null;
  regime_alignment: string | null;
  iv_rank: number | null;
  event_days: number | null;
  event_label: string | null;
  event_veto: boolean | null;
  reward_risk: number | null;
}

export interface ScanJobDetail extends ScanJob { candidates: ScanCandidate[] }
export interface ScanJobList {
  jobs: ScanJob[];
  lastByEntry: Record<string, ScanJob>;
  /** Per saved scan: its last phone job and its latest scheduled run, newest first (server-ordered). */
  runsByEntry: Record<string, ScanJob[]>;
}

export type ScanResult<T> =
  | { status: 'ok'; data: T }
  /** No answer within the timeout, or none at all. */
  | { status: 'offline' }
  /** An answer that is an error, or not the expected shape. */
  | { status: 'unavailable' };

export type WriteResult =
  | { status: 'ok' }
  | { status: 'offline' }
  | { status: 'unavailable' }
  /** The saved scan already has a queued or running job. */
  | { status: 'conflict'; existingId: string | null };

const JOB_ID = /^[0-9a-f]{32}$/;
/** A scheduled run's id, exactly as the server makes it: str(uuid4()). */
const RUN_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

export const isLive = (status: JobStatus): boolean => status === 'queued' || status === 'running';

interface Reply { status: number; ok: boolean; body: unknown }

/** One request, bounded in time even if `fetch` never settles. Never rejects; null = no answer. */
async function request(suffix: string, write?: { body?: unknown }): Promise<Reply | null> {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timedOut = new Promise<null>((resolve) => {
    timer = setTimeout(() => {
      controller.abort();
      resolve(null);
    }, FETCH_TIMEOUT_MS);
  });
  const exchange = async (): Promise<Reply | null> => {
    try {
      const response = await fetch(`${getApiBase()}/api/scan-jobs${suffix}`, {
        credentials: 'include',
        cache: 'no-store',
        signal: controller.signal,
        ...(write ? {
          method: 'POST',
          ...(write.body === undefined ? {} : {
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(write.body),
          }),
        } : {}),
      });
      if (response.status === 401) reportUnauthorized();
      const body: unknown = await response.json().catch(() => null);
      return { status: response.status, ok: response.ok, body };
    } catch {
      return null;
    }
  };
  try {
    return await Promise.race([exchange(), timedOut]);
  } finally {
    clearTimeout(timer);
  }
}

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);

const isEntry = (v: unknown): v is ScanEntry => isRecord(v) && typeof v.id === 'string'
  && (v.mode === 'options' || v.mode === 'stocks');

const isJob = (v: unknown): v is ScanJob => isRecord(v) && typeof v.id === 'string'
  && typeof v.entry_id === 'string' && typeof v.status === 'string'
  && (v.mode === 'options' || v.mode === 'stocks')
  && (v.origin === 'phone' || v.origin === 'schedule')
  // A missing flag must never be read as a trusted result (plan D5).
  && typeof v.result_unavailable === 'boolean';

const isJobDetail = (v: unknown): v is ScanJobDetail => isJob(v)
  && Array.isArray((v as { candidates?: unknown }).candidates);

function read<T>(reply: Reply | null, parse: (body: unknown) => T | null): ScanResult<T> {
  if (!reply) return { status: 'offline' };
  if (!reply.ok) return { status: 'unavailable' };
  const data = parse(reply.body);
  return data === null ? { status: 'unavailable' } : { status: 'ok', data };
}

export async function fetchEntries(): Promise<ScanResult<ScanEntry[]>> {
  return read(await request('/entries'), (b) => (Array.isArray(b) && b.every(isEntry) ? b : null));
}

export async function fetchJobs(): Promise<ScanResult<ScanJobList>> {
  return read(await request(''), (b) => {
    if (!isRecord(b) || !Array.isArray(b.jobs) || !b.jobs.every(isJob)) return null;
    const last = b.lastByEntry;
    if (!isRecord(last) || !Object.values(last).every(isJob)) return null;
    const runs = b.runsByEntry;
    if (!isRecord(runs) || !Object.values(runs).every((r) => Array.isArray(r) && r.every(isJob))) return null;
    return {
      jobs: b.jobs as ScanJob[],
      lastByEntry: last as Record<string, ScanJob>,
      runsByEntry: runs as Record<string, ScanJob[]>,
    };
  });
}

export async function fetchJob(id: string): Promise<ScanResult<ScanJobDetail>> {
  if (!JOB_ID.test(id)) return { status: 'unavailable' };
  return read(await request(`/${id}`), (b) => (isJobDetail(b) ? b : null));
}

/** One scheduled run and its results (MOBILE-SCHEDULED-RESULTS): a GET, never a write. */
export async function fetchScheduledRun(id: string): Promise<ScanResult<ScanJobDetail>> {
  if (!RUN_ID.test(id)) return { status: 'unavailable' };
  return read(await request(`/scheduled/${id}`), (b) => (isJobDetail(b) ? b : null));
}

function written(reply: Reply | null): WriteResult {
  if (!reply) return { status: 'offline' };
  return reply.ok ? { status: 'ok' } : { status: 'unavailable' };
}

/** Starts the saved scan: one POST with its entry id. */
export async function startJob(entryId: string): Promise<WriteResult> {
  const reply = await request('', { body: { entry_id: entryId } });
  if (reply?.status === 409) {
    const detail = isRecord(reply.body) && isRecord(reply.body.detail) ? reply.body.detail : null;
    return { status: 'conflict', existingId: typeof detail?.existing_id === 'string' ? detail.existing_id : null };
  }
  return written(reply);
}

/** Cancels a queued or running job: one POST, no body. */
export async function cancelJob(id: string): Promise<WriteResult> {
  if (!JOB_ID.test(id)) return { status: 'unavailable' };
  return written(await request(`/${id}/cancel`, {}));
}
