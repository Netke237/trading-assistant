'use client';

/*
 * ScanJobScreen — one scan job and its results (MOBILE-P2-SCAN-JOBS T6). Needs
 * a connection and keeps nothing. A live job is asked again every 5 s. The
 * "stale since" banner is the server's judgement: the result finished on an
 * earlier New York trading day.
 */

import { useState } from 'react';
import { ScreenFrame } from '@/components/mobile/ScreenFrame';
import { Text } from '@/components/primitives';
import { cancelJob, fetchJob, isLive } from '@/lib/mobile/scanJobs';
import { IncomeResult } from './IncomeResult';
import { ScanProblem } from './Notices';
import { Candidates, Summary } from './RunDetail';
import { useScanData } from './useScanData';
import styles from './ScanJobs.module.css';

export function ScanJobScreen({ jobId }: { jobId: string }) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const { result, reload } = useScanData(() => fetchJob(jobId), (job) => isLive(job.status));

  const cancel = async () => {
    setBusy(true);
    const outcome = await cancelJob(jobId);
    setProblem(outcome.status === 'offline' ? 'Scans need a connection'
      : outcome.status === 'unavailable' ? 'Could not cancel the scan' : null);
    reload();
    setBusy(false);
  };

  const job = result?.status === 'ok' ? result.data : null;
  return (
    <ScreenFrame title="Scan results">
      <a className={styles.link} href="#/scan">Saved scans</a>
      {result === null && <Text size={13} tone="dim">Loading…</Text>}
      {result && result.status !== 'ok' && <ScanProblem status={result.status} what="Scan not available" />}
      {problem && <ScanProblem status="unavailable" what={problem} />}
      {job && (
        <>
          <Summary job={job} />
          {isLive(job.status) && (
            <button type="button" className={styles.button} disabled={busy} onClick={() => { void cancel(); }}>Cancel</button>
          )}
          {job.mode === 'income'
            ? <IncomeResult job={job} />
            : <Candidates job={job} cardSource={(symbol) => ({ kind: 'job', jobId, symbol })} />}
        </>
      )}
    </ScreenFrame>
  );
}
