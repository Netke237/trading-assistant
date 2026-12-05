/**
 * The phone's config-health answer in the shape the desktop's `tierOf` judges
 * (MOBILE-P1b B5, #763). A report that is not live is no report, so it can
 * never read as green or as current findings.
 */
import {
  PID_WINDOW, sawPidReturn, type ConfigHealthReport, type HealthView,
} from '@/lib/configHealth';
import { readPart, subscribeMobileData, type MobileData } from './mobileData';

/** pid of each answer, newest last: the desktop's multi-worker rule. */
let pids: number[] = [];
let counted: number | null = null;

// Counted here, not by a screen, so that no answer is missed while it is closed.
subscribeMobileData(() => {
  const { data, asOf } = readPart('configHealth', Date.now());
  if (data === null) pids = [];
  else if (asOf !== counted) pids = [...pids, data.pid].slice(-PID_WINDOW);
  counted = asOf;
});

export function configHealthView(
  { data, asOf, source }: MobileData<ConfigHealthReport>, now: number,
): HealthView {
  const report = source === 'live' ? data : null;
  return {
    status: report ? 'ready' : 'failed',
    report,
    error: report ? null : 'no current answer',
    fetchedAt: report ? asOf : null,
    multiWorker: sawPidReturn(pids),
    now,
  };
}
