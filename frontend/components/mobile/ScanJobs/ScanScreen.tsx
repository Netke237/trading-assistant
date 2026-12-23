'use client';

/*
 * ScanScreen — the saved scans, each with its runs, and Start / Cancel
 * (MOBILE-P2-SCAN-JOBS T6). A saved scan is a scan-schedule entry made on the
 * PC. Nothing here is kept on the phone: offline there is no list. While a job
 * is live the list is asked again every 5 s, otherwise never.
 *
 * The runs of a saved scan are its last phone job and its latest scheduled run
 * (MOBILE-SCHEDULED-RESULTS), in the server's order: the first is the latest
 * and is never re-decided here. Start, Cancel and the poll follow the phone
 * job only (`lastByEntry`); a scheduled run is never live.
 */

import { useRef, useState } from 'react';
import { AsOfBanner } from '@/components/mobile/AsOfBanner';
import { ScanAgeBanner } from '@/components/mobile/ScanAgeBanner';
import { ScreenFrame } from '@/components/mobile/ScreenFrame';
import { Text } from '@/components/primitives';
import { formatLocalTime } from '@/lib/mobile/formatTime';
import { useMobileData } from '@/lib/mobile/useMobileData';
import { orderListHash, scanJobHash, scanManualHash, scanRunHash } from '@/lib/mobile/router';
import {
  cancelJob, fetchEntries, fetchJobs, fetchManualRuns, isLive, startJob,
  type ManualRuns, type RunMode, type ScanEntry, type ScanMode, type ScanJob, type ScanResult, type WriteResult,
} from '@/lib/mobile/scanJobs';
import { ScanProblem } from './Notices';
import {
  RESULT_UNAVAILABLE, countsText, errorText, finishedAt, hasResult, originLabel, resultUnavailable, staleText, stateLabel,
} from './jobText';
import { useScanData } from './useScanData';
import styles from './ScanJobs.module.css';

interface Loaded { entries: ScanEntry[]; last: Record<string, ScanJob>; runs: Record<string, ScanJob[]> }

const writeProblem = (result: WriteResult, did: string): string | null => {
  if (result.status === 'offline') return 'Scans need a connection';
  return result.status === 'unavailable' ? `Could not ${did}` : null;
};

const runHash = (run: ScanJob): string => {
  // A manual run is options or stocks only: `fetchManualRuns` accepts no other.
  if (run.origin === 'manual') return scanManualHash(run.mode as ScanMode);
  return run.origin === 'schedule' ? scanRunHash(run.id) : scanJobHash(run.id);
};

const MODE_LABEL: Record<RunMode, string> = { options: 'Options', stocks: 'Stocks', income: 'Income' };

function RunLine({ job, latest }: { job: ScanJob; latest: boolean }) {
  const origin = originLabel(job);
  const result = hasResult(job);
  const at = finishedAt(job);
  const counts = countsText(job);
  const error = errorText(job.error);
  const stale = staleText(job);
  const manual = job.origin === 'manual';
  return (
    <div role="group" aria-label={manual ? `${origin} ${job.mode}` : origin} className={styles.run}>
      <div className={styles.runHead}>
        <Text size={12} weight={500}>{origin}</Text>
        {manual && <Text size={12} tone="secondary">{MODE_LABEL[job.mode]}</Text>}
        {latest && <Text size={12} tone="accent">Latest</Text>}
      </div>
      <Text size={13}>{stateLabel(job.status)}</Text>
      {at !== null && <Text size={12} tone="secondary">{`Finished ${formatLocalTime(at)}`}</Text>}
      {stale && <Text size={12} tone="caution">{stale}</Text>}
      {job.status === 'succeeded' && result && <Text size={12} tone="secondary">{`${job.candidate_count} candidates`}</Text>}
      {resultUnavailable(job) && <Text size={12} tone="caution">{RESULT_UNAVAILABLE}</Text>}
      {counts && <Text size={12} tone="secondary">{counts}</Text>}
      {result && job.regime && <Text size={12} tone="secondary">{`Regime ${job.regime}`}</Text>}
      {error && job.status !== 'succeeded' && <Text size={12} tone="caution">{error}</Text>}
      <a className={styles.link} href={runHash(job)} {...(manual ? { 'aria-label': `Open manual ${job.mode} results` } : {})}>
        Open results
      </a>
    </div>
  );
}

const neverLive = () => false;

/** One mode of the PC's manual runs: its last run, or "Never run". */
function ManualRow({ mode, run }: { mode: ScanMode; run: ScanJob | null }) {
  if (run === null) {
    return (
      <div role="group" aria-label={`Manual run on the PC ${mode}`} className={styles.run}>
        <div className={styles.runHead}>
          <Text size={12} weight={500}>Manual run on the PC</Text>
          <Text size={12} tone="secondary">{MODE_LABEL[mode]}</Text>
        </div>
        <Text size={12} tone="dim">Never run</Text>
      </div>
    );
  }
  return <RunLine job={run} latest={false} />;
}

/**
 * Offline or unreachable: the last scan the phone stored (options only). It keeps the card's
 * PRE-gate status, which is not the final status the online counts use (plan audit F4), so it is
 * labelled so, carries no status counts and no link (a card needs a connection).
 */
function StoredScan() {
  const stored = useMobileData('lastScan');
  if (stored.data === null) return null;
  const at = Date.parse(stored.data.timestamp);
  return (
    <div role="group" aria-label="Manual run on the PC options (stored on this phone)" className={styles.run}>
      <div className={styles.runHead}>
        <Text size={12} weight={500}>Manual run on the PC</Text>
        <Text size={12} tone="secondary">Options</Text>
      </div>
      <AsOfBanner part="lastScan" source={stored.source} asOf={stored.asOf} />
      <ScanAgeBanner timestamp={stored.data.timestamp} />
      <Text size={12} tone="secondary">{`Finished ${formatLocalTime(at)}`}</Text>
      <Text size={12} tone="secondary">{`${stored.data.candidates.length} candidates`}</Text>
      <Text size={12} tone="dim">Candidates by pre-gate status</Text>
      {stored.data.candidates.map((c) => (
        <Text key={c.symbol} size={12}>{`${c.symbol} ${c.status} (pre-gate status)`}</Text>
      ))}
    </div>
  );
}

/** "Last runs on the PC": the manual runs, above the saved scans. */
function ManualSection() {
  const { result } = useScanData<ManualRuns>(fetchManualRuns, neverLive);
  const runs = result?.status === 'ok' ? result.data : null;
  return (
    <section aria-label="Last runs on the PC" className={styles.card}>
      <Text size={14} weight={500}>Last runs on the PC</Text>
      {result === null && <Text size={13} tone="dim">Loading…</Text>}
      {runs && (['options', 'stocks'] as const).map((mode) => <ManualRow key={mode} mode={mode} run={runs[mode]} />)}
      {result && result.status !== 'ok' && (
        <>
          <Text size={13} tone="caution">
            {result.status === 'offline' ? 'Manual runs need a connection' : 'Manual runs unavailable'}
          </Text>
          <StoredScan />
        </>
      )}
    </section>
  );
}

interface CardProps {
  entry: ScanEntry;
  /** The phone job: Start and Cancel follow it alone. */
  job: ScanJob | undefined;
  /** Every run to show, newest first as the server ordered them. */
  runs: ScanJob[];
  busy: boolean;
  onStart: () => void;
  onCancel: (id: string) => void;
}

function EntryCard({ entry, job, runs, busy, onStart, onCancel }: CardProps) {
  const name = entry.label ?? entry.profile_name ?? entry.id;
  const live = job !== undefined && isLive(job.status);
  return (
    <article className={styles.card} aria-label={name}>
      <div className={styles.head}>
        <Text size={14} weight={500}>{name}</Text>
        <Text size={12} tone="secondary">{MODE_LABEL[entry.mode]}</Text>
      </div>
      {entry.summary && <Text size={12} tone="secondary">{entry.summary}</Text>}
      {runs.length === 0
        ? <Text size={12} tone="dim">Never run</Text>
        : runs.map((run, i) => <RunLine key={`${run.origin}-${run.id}`} job={run} latest={i === 0} />)}
      <div className={styles.actions}>
        {live ? (
          <button type="button" className={styles.button} disabled={busy} aria-label={`Cancel ${name}`}
            onClick={() => onCancel(job.id)}>Cancel</button>
        ) : (
          <button type="button" className={`${styles.button} ${styles.start}`} disabled={busy}
            aria-label={`Start ${name}`} onClick={onStart}>Start</button>
        )}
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
    if (jobs.status !== 'ok') return jobs;
    return { status: 'ok', data: { entries: entries.current, last: jobs.data.lastByEntry, runs: jobs.data.runsByEntry } };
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
      <a className={styles.link} href={orderListHash()}>My phone orders</a>
      <ManualSection />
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
              runs={result.data.runs[entry.id] ?? []}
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
