import { formatLocalTime } from '@/lib/mobile/formatTime';
import type { JobStatus, ScanJob } from '@/lib/mobile/scanJobs';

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

export const countsText = (job: ScanJob): string | null => {
  const c = job.status_counts;
  return c ? `PASS ${c.PASS} · CAUTION ${c.CAUTION} · REJECT ${c.REJECT}` : null;
};

/** "Stale since 2026-12-01 15:55": the result is from an earlier New York trading day (the server decides). */
export const staleText = (job: ScanJob): string | null => {
  const at = finishedAt(job);
  return job.stale && at !== null ? `Stale since ${formatLocalTime(at)}` : null;
};
