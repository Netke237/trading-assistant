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
import { cancelJob, fetchJob, isLive, type ScanJobDetail } from '@/lib/mobile/scanJobs';
import { CandidateCard } from './CandidateCard';
import { ScanProblem } from './Notices';
import { countsText, errorText, staleText, stateLabel } from './jobText';
import { useScanData } from './useScanData';
import styles from './ScanJobs.module.css';

function Summary({ job }: { job: ScanJobDetail }) {
  const counts = countsText(job);
  const error = errorText(job.error);
  const stale = staleText(job);
  return (
    <div className={styles.card}>
      <Text size={14} weight={500}>{job.summary ?? job.profile_name ?? 'Scan'}</Text>
      <Text size={13}>{stateLabel(job.status)}</Text>
      {job.status === 'succeeded' && <Text size={12} tone="secondary">{`${job.candidate_count} candidates`}</Text>}
      {counts && <Text size={12} tone="secondary">{counts}</Text>}
      {job.regime && <Text size={12} tone="secondary">{`Regime ${job.regime}`}</Text>}
      {error && job.status !== 'succeeded' && <Text size={12} tone="caution">{error}</Text>}
      {stale && <div role="note" className={styles.banner}><Text size={12} tone="caution">{stale}</Text></div>}
    </div>
  );
}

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
          {job.status === 'succeeded' && job.candidates.length === 0 && (
            <Text size={13} tone="dim">No candidates</Text>
          )}
          <div className={styles.cards}>
            {job.candidates.map((card, i) => <CandidateCard key={`${card.symbol}-${i}`} card={card} />)}
          </div>
        </>
      )}
    </ScreenFrame>
  );
}
