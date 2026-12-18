import { compareTableRun, formatRunTime, runOriginLabel } from '../newerScanRun';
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
  it('none for a failed newer attempt (replaced verdict is a later ticket)', () => {
    expect(compareTableRun(table, latest(rep('B', '2026-12-18T16:33:00Z', { status: 'failed' })), null).kind).toBe('none');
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

describe('runOriginLabel', () => {
  it('maps the trigger only', () => {
    expect(runOriginLabel('manual')).toBe('desktop');
    expect(runOriginLabel('scheduled')).toBe('phone or schedule');
    expect(runOriginLabel('weird')).toBe('weird');
  });
});
