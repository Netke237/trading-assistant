'use client';

/*
 * ScanScreen — the saved scans, each with its last run, and Start / Cancel
 * (MOBILE-P2-SCAN-JOBS T6). A saved scan is a scan-schedule entry made on the
 * PC. Nothing here is kept on the phone: offline there is no list. While a job
 * is live the list is asked again every 5 s, otherwise never.
 */

import { useRef, useState } from 'react';
import { ScreenFrame } from '@/components/mobile/ScreenFrame';
import { Text } from '@/components/primitives';
import { formatLocalTime } from '@/lib/mobile/formatTime';
import { scanJobHash } from '@/lib/mobile/router';
import {
  cancelJob, fetchEntries, fetchJobs, isLive, startJob,
  type ScanEntry, type ScanJob, type ScanResult, type WriteResult,
} from '@/lib/mobile/scanJobs';
import { ScanProblem } from './Notices';
import { countsText, errorText, finishedAt, staleText, stateLabel } from './jobText';
import { useScanData } from './useScanData';
import styles from './ScanJobs.module.css';

interface Loaded { entries: ScanEntry[]; last: Record<string, ScanJob> }

const writeProblem = (result: WriteResult, did: string): string | null => {
  if (result.status === 'offline') return 'Scans need a connection';
  return result.status === 'unavailable' ? `Could not ${did}` : null;
};

function LastRun({ job }: { job: ScanJob | undefined }) {
  if (!job) return <Text size={12} tone="dim">Never run</Text>;
  const at = finishedAt(job);
  const counts = countsText(job);
  const error = errorText(job.error);
  const stale = staleText(job);
  return (
    <>
      <Text size={13}>{stateLabel(job.status)}</Text>
      {at !== null && <Text size={12} tone="secondary">{`Finished ${formatLocalTime(at)}`}</Text>}
      {stale && <Text size={12} tone="caution">{stale}</Text>}
      {job.status === 'succeeded' && <Text size={12} tone="secondary">{`${job.candidate_count} candidates`}</Text>}
      {counts && <Text size={12} tone="secondary">{counts}</Text>}
      {job.regime && <Text size={12} tone="secondary">{`Regime ${job.regime}`}</Text>}
      {error && job.status !== 'succeeded' && <Text size={12} tone="caution">{error}</Text>}
    </>
  );
}

interface CardProps {
  entry: ScanEntry;
  job: ScanJob | undefined;
  busy: boolean;
  onStart: () => void;
  onCancel: (id: string) => void;
}

function EntryCard({ entry, job, busy, onStart, onCancel }: CardProps) {
  const name = entry.label ?? entry.profile_name ?? entry.id;
  const live = job !== undefined && isLive(job.status);
  return (
    <article className={styles.card} aria-label={name}>
      <div className={styles.head}>
        <Text size={14} weight={500}>{name}</Text>
        <Text size={12} tone="secondary">{entry.mode === 'stocks' ? 'Stocks' : 'Options'}</Text>
      </div>
      {entry.summary && <Text size={12} tone="secondary">{entry.summary}</Text>}
      <LastRun job={job} />
      <div className={styles.actions}>
        {live ? (
          <button type="button" className={styles.button} disabled={busy} aria-label={`Cancel ${name}`}
            onClick={() => onCancel(job.id)}>Cancel</button>
        ) : (
          <button type="button" className={`${styles.button} ${styles.start}`} disabled={busy}
            aria-label={`Start ${name}`} onClick={onStart}>Start</button>
        )}
        {job && <a className={styles.link} href={scanJobHash(job.id)}>Open results</a>}
      </div>
    </article>
  );
}

export function ScanScreen() {
  const entries = useRef<ScanEntry[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const load = async (): Promise<ScanResult<Loaded>> => {
    if (entries.current === null) {
      const got = await fetchEntries();
      if (got.status !== 'ok') return got;
      entries.current = got.data;
    }
    const jobs = await fetchJobs();
    return jobs.status === 'ok' ? { status: 'ok', data: { entries: entries.current, last: jobs.data.lastByEntry } } : jobs;
  };
  const { result, reload } = useScanData(load, (d) => Object.values(d.last).some((j) => isLive(j.status)));

  const act = async (run: () => Promise<WriteResult>, did: string) => {
    setBusy(true);
    setProblem(null);
    const outcome = await run();
    setProblem(writeProblem(outcome, did));
    reload();
    setBusy(false);
  };

  return (
    <ScreenFrame title="Scan">
      {result === null && <Text size={13} tone="dim">Loading…</Text>}
      {result && result.status !== 'ok' && <ScanProblem status={result.status} what="Scans unavailable" />}
      {result?.status === 'ok' && (
        <>
          {problem && <ScanProblem status="unavailable" what={problem} />}
          {result.data.entries.length === 0 && (
            <Text size={13} tone="dim">No saved scans. Save a scan schedule on the PC first.</Text>
          )}
          {result.data.entries.map((entry) => (
            <EntryCard
              key={entry.id}
              entry={entry}
              job={result.data.last[entry.id]}
              busy={busy}
              onStart={() => { void act(() => startJob(entry.id), 'start the scan'); }}
              onCancel={(id) => { void act(() => cancelJob(id), 'cancel the scan'); }}
            />
          ))}
        </>
      )}
    </ScreenFrame>
  );
}
