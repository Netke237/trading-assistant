'use client';

/*
 * ManualRunScreen — the PC's last manual run of one mode and its candidates
 * (MOBILE-SCAN-RESULTS-812). Asked once, never polled (a manual run is never
 * live on the phone); needs a connection and keeps nothing. A 404 means no
 * manual run has been made yet.
 */

import { ScreenFrame } from '@/components/mobile/ScreenFrame';
import { Text } from '@/components/primitives';
import { fetchManualRun, type ScanJobDetail, type RunMode, type ScanResult } from '@/lib/mobile/scanJobs';
import { IncomeResult } from './IncomeResult';
import { GoneNotice, ScanProblem } from './Notices';
import { Candidates, Summary } from './RunDetail';
import { useScanData } from './useScanData';
import styles from './ScanJobs.module.css';

type Loaded = { gone: true } | { gone: false; run: ScanJobDetail };

const neverLive = () => false;

async function load(mode: RunMode): Promise<ScanResult<Loaded>> {
  const got = await fetchManualRun(mode);
  if (got.status === 'gone') return { status: 'ok', data: { gone: true } };
  return got.status === 'ok' ? { status: 'ok', data: { gone: false, run: got.data } } : got;
}

export function ManualRunScreen({ mode }: { mode: RunMode }) {
  const { result } = useScanData(() => load(mode), neverLive);
  const loaded = result?.status === 'ok' ? result.data : null;
  return (
    <ScreenFrame title="Manual scan results">
      <a className={styles.link} href="#/scan">Saved scans</a>
      {result === null && <Text size={13} tone="dim">Loading…</Text>}
      {result && result.status !== 'ok' && <ScanProblem status={result.status} what="Scan not available" />}
      {loaded?.gone && <GoneNotice text="No manual run yet" />}
      {loaded && !loaded.gone && (
        <>
          <Summary job={loaded.run} />
          {mode === 'income'
            ? <IncomeResult job={loaded.run} />
            : <Candidates job={loaded.run} cardSource={(symbol) => ({ kind: 'manual', mode, scanId: loaded.run.id, symbol })} />}
        </>
      )}
    </ScreenFrame>
  );
}
