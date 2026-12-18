import { compareTableRun, formatRunTime, runOrigin, type ScanJobSummary, type ScanJobsRead } from '../newerScanRun';
import type { LatestScanReport, ScanReport } from '../scanReports';

const rep = (run_id: string, ended_at: string | null, over: Partial<ScanReport> = {}): ScanReport => ({
  category: 'options', run_id, generation: 1, trigger: 'scheduled', started_at: '2026-12-18T16:00:00Z',
  ended_at, status: 'complete', persistence: 'saved', inputs: null, diagnostics_available: false,
  diagnostics: null, result: null, ...over,
});
const latest = (latest_attempt: ScanReport | null, previous_report: ScanReport | null = null): LatestScanReport =>
  ({ category: 'options', latest_attempt, previous_report });
const table = { runId: 'A', at: '2026-12-11T18:35:00Z' };

describe('compareTableRun', () => {
  it('none when there is no backend report', () => {
    expect(compareTableRun(table, latest(null), null)).toEqual({ kind: 'none' });
  });
  it('none when the newest complete run is the table run', () => {
    expect(compareTableRun(table, latest(rep('A', '2026-12-18T16:33:00Z')), null).kind).toBe('none');
  });
  it('none when the newest complete run is older than the table', () => {
    expect(compareTableRun(table, latest(rep('B', '2026-12-10T10:00:00Z')), null).kind).toBe('none');
  });
  it('none when ended exactly at the table time (not strictly after)', () => {
    expect(compareTableRun(table, latest(rep('B', '2026-12-11T18:35:00Z')), null).kind).toBe('none');
  });
  it('none for a running attempt newer than the table', () => {
    const r = rep('B', null, { status: 'running' });
    expect(compareTableRun(table, latest(r, rep('C', '2026-12-01T00:00:00Z')), null).kind).toBe('none');
  });
  it('newer when a different complete run ended after the table', () => {
    const b = rep('B', '2026-12-18T16:33:00Z');
    expect(compareTableRun(table, latest(b), null)).toEqual({ kind: 'newer', run: b });
  });
  it('newer picks the newest complete of the two candidates', () => {
    const a = rep('B', '2026-12-17T10:00:00Z'), b = rep('C', '2026-12-18T10:00:00Z');
    expect(compareTableRun(table, latest(a, b), null)).toEqual({ kind: 'newer', run: b });
    expect(compareTableRun(table, latest(b, a), null)).toEqual({ kind: 'newer', run: b });
  });
  it('unknown when the table time is unparseable and the run id differs', () => {
    const b = rep('B', '2026-12-18T16:33:00Z');
    expect(compareTableRun({ runId: 'A', at: 'garbage' }, latest(b), null)).toEqual({ kind: 'unknown', run: b });
    expect(compareTableRun({ runId: null, at: '' }, latest(b), null)).toEqual({ kind: 'unknown', run: b });
  });
  it('none when the table time is unparseable but the run id matches', () => {
    expect(compareTableRun({ runId: 'B', at: 'garbage' }, latest(rep('B', '2026-12-18T16:33:00Z')), null).kind).toBe('none');
  });
  it('ignores complete runs with an unparseable ended_at', () => {
    expect(compareTableRun(table, latest(rep('B', 'garbage')), null).kind).toBe('none');
  });
});

describe('formatRunTime', () => {
  it('formats in the given time zone', () => {
    expect(formatRunTime('2026-12-18T17:14:00Z', 'UTC')).toBe('18 Dec 2026, 17:14');
  });
  it('says unknown time for unparseable or missing input', () => {
    expect(formatRunTime('nope', 'UTC')).toBe('unknown time');
    expect(formatRunTime(null, 'UTC')).toBe('unknown time');
  });
});

const job = (over: Partial<ScanJobSummary> = {}): ScanJobSummary => ({
  id: 'j1', mode: 'options', status: 'succeeded', created_at: '2026-12-18T15:59:00Z',
  started_at: '2026-12-18T16:00:00Z', finished_at: '2026-12-18T16:34:00Z', origin: 'phone', ...over,
});
const jobs = (list: ScanJobSummary[] = [], runs: ScanJobSummary[] = []): ScanJobsRead =>
  ({ jobs: list, runsByEntry: { e1: runs } });

describe('runOrigin', () => {
  const r = rep('B', '2026-12-18T16:33:00Z'); // started 16:00, ended 16:33
  it('manual is desktop; other triggers as-is', () => {
    expect(runOrigin(rep('B', '2026-12-18T16:33:00Z', { trigger: 'manual' }), null)).toBe('desktop');
    expect(runOrigin(rep('B', '2026-12-18T16:33:00Z', { trigger: 'weird' }), jobs())).toBe('weird');
  });
  it('scheduled with jobs unreadable is phone or schedule', () => {
    expect(runOrigin(r, null)).toBe('phone or schedule');
  });
  it('scheduled with a containing job is phone', () => {
    expect(runOrigin(r, jobs([job()]))).toBe('phone');
  });
  it('scheduled with no job is schedule', () => {
    expect(runOrigin(r, jobs())).toBe('schedule');
  });
  it.each(['succeeded', 'failed', 'cancelled', 'interrupted'])('any terminal status counts: %s', status => {
    expect(runOrigin(r, jobs([job({ status: status as ScanJobSummary['status'] })]))).toBe('phone');
  });
  it('queued or running jobs do not count', () => {
    expect(runOrigin(r, jobs([job({ status: 'running' })]))).toBe('schedule');
  });
  it('containment edges are inclusive', () => {
    expect(runOrigin(r, jobs([job({ started_at: '2026-12-18T16:00:00Z', finished_at: '2026-12-18T16:33:00Z' })]))).toBe('phone');
  });
  it('job starting after the report or finishing before its end does not contain', () => {
    expect(runOrigin(r, jobs([job({ started_at: '2026-12-18T16:00:01Z' })]))).toBe('schedule');
    expect(runOrigin(r, jobs([job({ finished_at: '2026-12-18T16:32:59Z' })]))).toBe('schedule');
  });
  it('falls back to created_at when started_at is null', () => {
    expect(runOrigin(r, jobs([job({ started_at: null, created_at: '2026-12-18T15:59:00Z' })]))).toBe('phone');
    expect(runOrigin(r, jobs([job({ started_at: null, created_at: '2026-12-18T16:01:00Z' })]))).toBe('schedule');
  });
  it('job without finished_at or report without ended_at gives no containment', () => {
    expect(runOrigin(r, jobs([job({ finished_at: null })]))).toBe('schedule');
    expect(runOrigin(rep('B', null, { status: 'failed' }), jobs([job()]))).toBe('schedule');
  });
  it('mode mismatch does not match; stocks and pullback match stocks jobs', () => {
    expect(runOrigin(r, jobs([job({ mode: 'stocks' })]))).toBe('schedule');
    expect(runOrigin(rep('B', '2026-12-18T16:33:00Z', { category: 'stocks' }), jobs([job({ mode: 'stocks' })]))).toBe('phone');
    expect(runOrigin(rep('B', '2026-12-18T16:33:00Z', { category: 'pullback' }), jobs([job({ mode: 'stocks' })]))).toBe('phone');
    expect(runOrigin(rep('B', '2026-12-18T16:33:00Z', { category: 'pullback' }), jobs([job({ mode: 'options' })]))).toBe('schedule');
  });
});

describe('compareTableRun replaced', () => {
  const failed = (id: string, end: string, over: Partial<ScanReport> = {}) => rep(id, end, { status: 'failed', ...over });
  it('(a) latest attempt terminal, different run, ended after the table', () => {
    const f = failed('B', '2026-12-18T16:33:00Z');
    expect(compareTableRun(table, latest(f), jobs())).toEqual({
      kind: 'replaced',
      evidence: { source: 'report', at: '2026-12-18T16:33:00Z', origin: 'schedule', status: 'failed', modeName: 'Options' },
    });
  });
  it('(a) works with jobs null (origin phone or schedule)', () => {
    const v = compareTableRun(table, latest(failed('B', '2026-12-18T16:33:00Z')), null);
    expect(v).toMatchObject({ kind: 'replaced', evidence: { origin: 'phone or schedule' } });
  });
  it('(a) names a phone origin from a matching job', () => {
    const v = compareTableRun(table, latest(failed('B', '2026-12-18T16:33:00Z')), jobs([job({ status: 'failed' })]));
    expect(v).toMatchObject({ kind: 'replaced', evidence: { origin: 'phone', status: 'failed' } });
  });
  it('(a) not for a running attempt, the table own run, or an older end', () => {
    expect(compareTableRun(table, latest(rep('B', null, { status: 'running' })), jobs()).kind).toBe('none');
    expect(compareTableRun(table, latest(failed('A', '2026-12-18T16:33:00Z')), jobs()).kind).toBe('none');
    expect(compareTableRun(table, latest(failed('B', '2026-12-11T18:35:00Z')), jobs()).kind).toBe('none');
    expect(compareTableRun(table, latest(failed('B', null as never)), jobs()).kind).toBe('none');
  });
  it('(a) names the category for stocks reports', () => {
    const v = compareTableRun(table, { category: 'pullback', latest_attempt: failed('B', '2026-12-18T16:33:00Z', { category: 'pullback' }), previous_report: null }, jobs());
    expect(v).toMatchObject({ kind: 'replaced', evidence: { modeName: 'Pullback' } });
  });
  it('rules out newer only: previous_report is the table run, a later run failed', () => {
    const v = compareTableRun(table, latest(failed('B', '2026-12-18T16:33:00Z'), rep('A', '2026-12-11T18:40:00Z')), jobs());
    expect(v.kind).toBe('replaced');
  });
  it('(b) succeeded matching job finished after the table', () => {
    expect(compareTableRun(table, latest(null), jobs([job()]))).toEqual({
      kind: 'replaced',
      evidence: { source: 'job', at: '2026-12-18T16:34:00Z', origin: 'phone', status: 'succeeded', modeName: 'Options' },
    });
  });
  it('(b) not for failed jobs, other modes, earlier finishes or equal time', () => {
    expect(compareTableRun(table, latest(null), jobs([job({ status: 'failed' })])).kind).toBe('none');
    expect(compareTableRun(table, latest(null), jobs([job({ mode: 'stocks' })])).kind).toBe('none');
    expect(compareTableRun(table, latest(null), jobs([job({ finished_at: '2026-12-11T18:35:00Z' })])).kind).toBe('none');
  });
  it('(b) stocks job names Stocks/Pullback for stocks and pullback tables', () => {
    const sj = jobs([job({ mode: 'stocks' })]);
    for (const category of ['stocks', 'pullback'] as const) {
      expect(compareTableRun(table, { category, latest_attempt: null, previous_report: null }, sj))
        .toMatchObject({ kind: 'replaced', evidence: { source: 'job', modeName: 'Stocks/Pullback' } });
    }
    expect(compareTableRun(table, latest(null), sj).kind).toBe('none');
  });
  it('(c) succeeded schedule run in runsByEntry after the table', () => {
    const run = job({ id: 's1', origin: 'schedule', finished_at: '2026-12-18T17:00:00Z' });
    expect(compareTableRun(table, latest(null), jobs([], [run]))).toEqual({
      kind: 'replaced',
      evidence: { source: 'schedule', at: '2026-12-18T17:00:00Z', origin: 'schedule', status: 'succeeded', modeName: 'Options' },
    });
  });
  it('(c) ignores failed schedule runs, phone-origin entries and other modes', () => {
    expect(compareTableRun(table, latest(null), jobs([], [job({ origin: 'schedule', status: 'failed' })])).kind).toBe('none');
    expect(compareTableRun(table, latest(null), jobs([], [job({ origin: 'phone' })])).kind).toBe('none');
    expect(compareTableRun(table, latest(null), jobs([], [job({ origin: 'schedule', mode: 'stocks' })])).kind).toBe('none');
  });
  it('(b) and (c) are skipped when jobs are null', () => {
    expect(compareTableRun(table, latest(null), null).kind).toBe('none');
  });
  it('evidence is the latest of all sources', () => {
    const f = failed('B', '2026-12-18T16:33:00Z');
    const run = job({ id: 's1', origin: 'schedule', finished_at: '2026-12-18T17:00:00Z' });
    const v = compareTableRun(table, latest(f), jobs([job()], [run]));
    expect(v).toMatchObject({ kind: 'replaced', evidence: { source: 'schedule', at: '2026-12-18T17:00:00Z' } });
  });
  it('requires a parseable table time', () => {
    expect(compareTableRun({ runId: 'A', at: null }, latest(failed('B', '2026-12-18T16:33:00Z')), jobs([job()])).kind).toBe('none');
  });
  it('precedence: newer beats unknown beats replaced', () => {
    const f = failed('F', '2026-12-18T18:00:00Z');
    const c = rep('C', '2026-12-18T16:33:00Z');
    expect(compareTableRun(table, latest(f, c), jobs([job()])).kind).toBe('newer');
    expect(compareTableRun({ runId: 'A', at: 'junk' }, latest(f, c), jobs([job()])).kind).toBe('unknown');
  });
  it('tolerates malformed jobs payloads', () => {
    expect(compareTableRun(table, latest(null), { jobs: undefined, runsByEntry: null } as never).kind).toBe('none');
  });
});
