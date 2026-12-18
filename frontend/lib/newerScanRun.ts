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

/** One phone job or schedule run as `GET /api/scan-jobs` lists it (`scan_job_store.to_summary`, `scheduled_run_view`). */
export interface ScanJobSummary {
  id: string;
  mode: 'options' | 'stocks';
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled' | 'interrupted';
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  origin: 'phone' | 'schedule' | string;
}
/** `GET /api/scan-jobs`: `jobs` are phone jobs, `runsByEntry` holds the ordered latest runs per saved entry. */
export interface ScanJobsRead { jobs: ScanJobSummary[]; runsByEntry: Record<string, ScanJobSummary[]> }

export interface ReplacedEvidence {
  source: 'report' | 'job' | 'schedule';
  at: string;
  origin: string;
  status: string;
  modeName: string;
}

export type RunVerdict =
  | { kind: 'none' }
  | { kind: 'newer'; run: ScanReport }
  | { kind: 'unknown'; run: ScanReport }
  | { kind: 'replaced'; evidence: ReplacedEvidence };

const TERMINAL = ['succeeded', 'failed', 'cancelled', 'interrupted'];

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

const jobMode = (category: string): 'options' | 'stocks' => (category === 'options' ? 'options' : 'stocks');
const list = <T,>(v: unknown): T[] => (Array.isArray(v) ? (v as T[]) : []);

/** Origin of a report: manual = desktop; scheduled = phone when a terminal job of its mode contains the run, else schedule. */
export function runOrigin(report: ScanReport, jobs: ScanJobsRead | null): string {
  if (report.trigger === 'manual') return 'desktop';
  if (report.trigger !== 'scheduled') return report.trigger;
  if (!jobs) return 'phone or schedule';
  const startMs = ms(report.started_at);
  const endMs = ms(report.ended_at);
  if (startMs === null || endMs === null) return 'schedule';
  const mode = jobMode(report.category);
  const hit = list<ScanJobSummary>(jobs.jobs).some(j => {
    if (!j || j.mode !== mode || !TERMINAL.includes(j.status)) return false;
    const js = ms(j.started_at ?? j.created_at);
    const jf = ms(j.finished_at);
    return js !== null && jf !== null && js <= startMs && jf >= endMs;
  });
  return hit ? 'phone' : 'schedule';
}

function reportModeName(category: string): string {
  return category === 'options' ? 'Options' : category === 'pullback' ? 'Pullback' : 'Stocks';
}

function replacedEvidence(tableMs: number, tableRunId: string | null, latest: LatestScanReport, jobs: ScanJobsRead | null): ReplacedEvidence | null {
  const found: { ms: number; ev: ReplacedEvidence }[] = [];
  const att = latest.latest_attempt;
  if (att && att.status !== 'running' && att.run_id !== tableRunId) {
    const e = ms(att.ended_at);
    if (e !== null && e > tableMs) {
      found.push({ ms: e, ev: { source: 'report', at: att.ended_at as string, origin: runOrigin(att, jobs), status: att.status, modeName: reportModeName(latest.category) } });
    }
  }
  if (jobs) {
    const mode = jobMode(latest.category);
    const modeName = latest.category === 'options' ? 'Options' : 'Stocks/Pullback';
    const add = (j: ScanJobSummary, source: 'job' | 'schedule') => {
      const f = ms(j.finished_at);
      if (f !== null && f > tableMs) found.push({ ms: f, ev: { source, at: j.finished_at as string, origin: source === 'job' ? 'phone' : 'schedule', status: j.status, modeName } });
    };
    for (const j of list<ScanJobSummary>(jobs.jobs)) if (j && j.status === 'succeeded' && j.mode === mode) add(j, 'job');
    const byEntry = jobs.runsByEntry && typeof jobs.runsByEntry === 'object' ? Object.values(jobs.runsByEntry) : [];
    for (const runs of byEntry) {
      for (const j of list<ScanJobSummary>(runs)) if (j && j.origin === 'schedule' && j.status === 'succeeded' && j.mode === mode) add(j, 'schedule');
    }
  }
  if (!found.length) return null;
  return found.reduce((a, b) => (b.ms > a.ms ? b : a)).ev;
}

export function compareTableRun(table: TableRun, latest: LatestScanReport, jobs: ScanJobsRead | null): RunVerdict {
  const newest = newestComplete(latest);
  const tableMs = ms(table.at);
  if (newest && newest.run.run_id !== table.runId) {
    if (tableMs === null) return { kind: 'unknown', run: newest.run };
    if (newest.endedMs > tableMs) return { kind: 'newer', run: newest.run };
  }
  if (tableMs === null) return { kind: 'none' };
  const evidence = replacedEvidence(tableMs, table.runId, latest, jobs);
  return evidence ? { kind: 'replaced', evidence } : { kind: 'none' };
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
