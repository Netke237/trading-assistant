'use client';

/*
 * ScanRunScreen — one scheduled run and its results (MOBILE-SCHEDULED-RESULTS).
 * A run of the PC's scan schedule: it is never live, so it is asked once and
 * never polled, and there is nothing to cancel. Needs a connection and keeps
 * nothing. A stored result the server cannot trust says "Result unavailable".
 */

import { ScreenFrame } from '@/components/mobile/ScreenFrame';
import { Text } from '@/components/primitives';
import { fetchScheduledRun } from '@/lib/mobile/scanJobs';
import { IncomeResult } from './IncomeResult';
import { ScanProblem } from './Notices';
import { Candidates, Summary } from './RunDetail';
import { useScanData } from './useScanData';
import styles from './ScanJobs.module.css';

const neverLive = () => false;

export function ScanRunScreen({ runId }: { runId: string }) {
  const { result } = useScanData(() => fetchScheduledRun(runId), neverLive);
  const run = result?.status === 'ok' ? result.data : null;
  return (
    <ScreenFrame title="Scheduled scan results">
      <a className={styles.link} href="#/scan">Saved scans</a>
      {result === null && <Text size={13} tone="dim">Loading…</Text>}
      {result && result.status !== 'ok' && <ScanProblem status={result.status} what="Scan not available" />}
      {run && (
        <>
          <Summary job={run} />
          {run.mode === 'income'
            ? <IncomeResult job={run} />
            : <Candidates job={run} cardSource={(symbol) => ({ kind: 'scheduled', runId, symbol })} />}
        </>
      )}
    </ScreenFrame>
  );
}
