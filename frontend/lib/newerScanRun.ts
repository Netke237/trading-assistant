/*
 * Newer-scan comparison for the screener step tables (#988 / #989).
 *
 * The step tables show the browser's own saved scan; scans started from the phone or a
 * schedule exist only as backend scan reports. `compareTableRun` decides whether a newer
 * finished backend run exists for the table's category. Display only: it changes no number.
 *
 * Table time is `ScanResult.timestamp` (UTC ISO), never `optionsScanAt` (local, no zone).
 * The backend keeps two reports per category (`latest_attempt`, `previous_report`).
 */
import type { LatestScanReport, ScanReport } from './scanReports';

export interface TableRun { runId: string | null; at: string | null | undefined }

/** Placeholder for the phone/schedule jobs read (`GET /api/scan-jobs`). Not read yet: always null. */
export type ScanJobsRead = { jobs: unknown[] } | null;

export type RunVerdict =
  | { kind: 'none' }
  | { kind: 'newer'; run: ScanReport }
  | { kind: 'unknown'; run: ScanReport };

function ms(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const t = Date.parse(iso);
  return Number.isNaN(t) ? null : t;
}

/** Newest complete report with a parseable `ended_at` among the two the backend keeps. */
function newestComplete(latest: LatestScanReport): { run: ScanReport; endedMs: number } | null {
  let best: { run: ScanReport; endedMs: number } | null = null;
  for (const run of [latest.latest_attempt, latest.previous_report]) {
    if (!run || run.status !== 'complete') continue;
    const endedMs = ms(run.ended_at);
    if (endedMs === null) continue;
    if (!best || endedMs > best.endedMs) best = { run, endedMs };
  }
  return best;
}

export function compareTableRun(table: TableRun, latest: LatestScanReport, _jobs: ScanJobsRead): RunVerdict {
  const newest = newestComplete(latest);
  if (!newest || newest.run.run_id === table.runId) return { kind: 'none' };
  const tableMs = ms(table.at);
  if (tableMs === null) return { kind: 'unknown', run: newest.run };
  return newest.endedMs > tableMs ? { kind: 'newer', run: newest.run } : { kind: 'none' };
}

/** Origin from the report trigger alone: scheduled covers both phone jobs and schedules. */
export function runOriginLabel(trigger: string): string {
  if (trigger === 'manual') return 'desktop';
  if (trigger === 'scheduled') return 'phone or schedule';
  return trigger;
}

/** `18 Dec 2026, 17:14` in the browser's local time (or `timeZone`); never a made-up time. */
export function formatRunTime(iso: string | null | undefined, timeZone?: string): string {
  const t = ms(iso);
  if (t === null) return 'unknown time';
  const parts = new Intl.DateTimeFormat('en-GB', {
    day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false, timeZone,
  }).formatToParts(new Date(t));
  const p = (type: string) => parts.find(x => x.type === type)?.value ?? '';
  return `${p('day')} ${p('month')} ${p('year')}, ${p('hour')}:${p('minute')}`;
}
