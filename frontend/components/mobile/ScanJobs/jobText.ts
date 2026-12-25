import { formatLocalTime } from '@/lib/mobile/formatTime';
import type { JobStatus, RunMode, RunOrigin, ScanJob } from '@/lib/mobile/scanJobs';

const STATE_LABEL: Record<string, string> = {
  queued: 'Queued', running: 'Running', succeeded: 'Succeeded', failed: 'Failed',
  cancelled: 'Cancelled', interrupted: 'Interrupted',
};

export const stateLabel = (status: JobStatus): string => STATE_LABEL[status] ?? status;

/** The server only ever sends one of these codes; any other text is not shown. */
const ERROR_TEXT: Record<string, string> = {
  scan_failed: 'The scan failed',
  cancelled: 'The scan was cancelled',
  interrupted: 'The scan was interrupted by a restart',
  legacy_cap_units: 'This saved scan uses an old market-cap unit; save it again on the PC',
};

export const errorText = (code: string | null): string | null => (code === null ? null : ERROR_TEXT[code] ?? 'The scan did not finish');

export const finishedAt = (job: ScanJob): number | null => {
  const at = job.finished_at ? Date.parse(job.finished_at) : NaN;
  return Number.isNaN(at) ? null : at;
};

export const MODE_LABEL: Record<RunMode, string> = { options: 'Options', stocks: 'Stocks', income: 'Income' };

const ORIGIN_LABEL: Record<RunOrigin, string> = {
  phone: 'Phone run', schedule: 'Scheduled run', manual: 'Manual run on the PC',
};

/** Who started the run: "Phone run", "Scheduled run" (the PC's scan schedule) or "Manual run on the PC". */
export const originLabel = (job: ScanJob): string => ORIGIN_LABEL[job.origin];

/**
 * The run has a result whose numbers may be shown (MOBILE-SCHEDULED-RESULTS D5,
 * audit r1 F2). Every count line and the "No candidates" line need this as well
 * as `succeeded`: a null count is never printed, and never as a zero.
 */
export const hasResult = (job: ScanJob): boolean => !job.result_unavailable && job.candidate_count !== null;

/** Shown instead of the counts when a finished run's stored result cannot be trusted. */
export const RESULT_UNAVAILABLE = 'Result unavailable';
export const resultUnavailable = (job: ScanJob): boolean => job.result_unavailable
  || (job.status === 'succeeded' && !hasResult(job));

export const countsText = (job: ScanJob): string | null => {
  if (!hasResult(job)) return null;
  const c = job.status_counts;
  return c ? `PASS ${c.PASS} · CAUTION ${c.CAUTION} · REJECT ${c.REJECT}` : null;
};

/** "Stale since 2026-12-01 15:55": the result is from an earlier New York trading day (the server decides). */
export const staleText = (job: ScanJob): string | null => {
  const at = finishedAt(job);
  return job.stale && at !== null ? `Stale since ${formatLocalTime(at)}` : null;
};
