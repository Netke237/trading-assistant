'use client';
/*
 * NewerScanNotice — warns when a newer finished scan exists on the backend than the
 * one the step tables show (#989, #990, #991). Options steps 3-7 compare against `scanResult`;
 * Stocks steps 3, 4, 6, 7 against `stockScanResult` with category `stockScanRequest.category`
 * (stocks | pullback, default stocks). Read-only: selectors on scanStore, no writes, no storage.
 * Renders nothing while checking, for "none", and on every other step or mode.
 */
import { useEffect, useState } from 'react';
import { usePathname } from 'next/navigation';
import { useScanStore } from '@/lib/scanStore';
import { api } from '@/lib/api';
import { compareTableRun, formatRunTime, runOrigin, type RunVerdict, type ScanJobsRead } from '@/lib/newerScanRun';
import { Text } from '@/components/primitives';
import { SavedScanReportInspector } from '@/components/organisms/SavedScanReportInspector';
import styles from './NewerScanNotice.module.css';

const OPTIONS_SLUGS = ['step-3-direction', 'step-4-ranking', 'step-5-vol-events', 'step-6-contracts', 'step-7-trade-card'];
const STOCKS_SLUGS = ['step-3-direction', 'step-4-stocks', 'step-6-backtest', 'step-7-position-card'];
const LABELS = { options: 'Options', stocks: 'Stocks', pullback: 'Pullback' } as const;

/* `key` ties a result to the table run + category it was computed for; a re-check that only
 * changes the trigger (pathname, focus, Check again) keeps the last result shown meanwhile. */
type State =
  | { kind: 'idle' }
  | { kind: 'error'; key: string }
  | { kind: 'verdict'; key: string; verdict: RunVerdict; jobs: ScanJobsRead | null };

export function NewerScanNotice({ timeZone }: { timeZone?: string }) {
  const pathname = usePathname() ?? '';
  const mode = useScanStore(s => s.screenerMode);
  const optionsResult = useScanStore(s => s.scanResult);
  const stockResult = useScanStore(s => s.stockScanResult);
  // `category` is sent in the request body but may be absent from its TS type; read it without widening the store type.
  const requestCategory = useScanStore(s => (s.stockScanRequest as { category?: unknown } | null)?.category);
  const slug = pathname.split('/').filter(Boolean).pop() ?? '';
  const isStocks = mode === 'stocks';
  const result = isStocks ? stockResult : optionsResult;
  const category: keyof typeof LABELS = isStocks ? (requestCategory === 'pullback' ? 'pullback' : 'stocks') : 'options';
  const label = LABELS[category];
  const applies = result != null && (mode === 'options' ? OPTIONS_SLUGS : isStocks ? STOCKS_SLUGS : []).includes(slug);
  const runId = result?.report_run_id ?? null;
  const at = result?.timestamp ?? null;

  const key = `${category}|${runId ?? ''}|${at ?? ''}`;
  const [rawState, setState] = useState<State>({ kind: 'idle' });
  const state: State = rawState.kind !== 'idle' && rawState.key !== key ? { kind: 'idle' } : rawState;
  const [nonce, setNonce] = useState(0);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!applies) return;
    const bump = () => setNonce(n => n + 1);
    const onVisible = () => { if (document.visibilityState === 'visible') bump(); };
    window.addEventListener('focus', bump);
    document.addEventListener('visibilitychange', onVisible);
    return () => { window.removeEventListener('focus', bump); document.removeEventListener('visibilitychange', onVisible); };
  }, [applies]);

  useEffect(() => {
    if (!applies) return;
    const controller = new AbortController();
    let active = true;
    const jobsRead = Promise.resolve().then(() => api.listScanJobs(controller.signal)).then(
      (j): ScanJobsRead | null => (j && typeof j === 'object' ? j : null), () => null);
    Promise.all([api.getLatestScanReport(category, controller.signal), jobsRead]).then(([latest, jobs]) => {
      if (active) setState({ kind: 'verdict', key, jobs, verdict: compareTableRun({ runId, at }, latest, jobs) });
    }).catch(() => { if (active) setState({ kind: 'error', key }); });
    return () => { active = false; controller.abort(); };
  }, [applies, pathname, runId, at, key, nonce, category]);

  if (!applies) return null;

  if (state.kind === 'error') {
    return (
      <div className={styles.notice} role="alert">
        <Text as="p" size={13} tone="caution">
          Could not check for a newer {label} scan. A newer scan may exist; these tables show the desktop run of {formatRunTime(at, timeZone)}.
        </Text>
        <div className={styles.actions}>
          <button type="button" className={styles.btn} onClick={() => setNonce(n => n + 1)}>Check again</button>
        </div>
      </div>
    );
  }
  if (state.kind !== 'verdict' || state.verdict.kind === 'none') return null;

  const { verdict, jobs } = state;
  const replaced = verdict.kind === 'replaced';
  const run = verdict.kind === 'replaced' ? null : verdict.run;
  const ended = formatRunTime(run?.ended_at, timeZone);
  const origin = run ? runOrigin(run, jobs) : '';
  return (
    <>
      <div className={styles.notice} role="status">
        {verdict.kind === 'newer' ? (
          <Text as="p" size={13} tone="caution">
            These tables show the desktop run of {formatRunTime(at, timeZone)}. A newer {label} scan finished {ended} (from {origin}). Run the scan again here to load it into these steps, or view the newer run&apos;s read-only results.
          </Text>
        ) : verdict.kind === 'unknown' ? (
          <Text as="p" size={13} tone="caution">
            A saved {label} scan from {ended} ({origin}) is not the run these tables show; it may be newer.
          </Text>
        ) : (
          <Text as="p" size={13} tone="caution">
            A {verdict.evidence.modeName} scan finished {formatRunTime(verdict.evidence.at, timeZone)} ({verdict.evidence.origin}, {verdict.evidence.status}) after the run these tables show ({formatRunTime(at, timeZone)}). A newer result may exist or may have been replaced on the backend; view the saved report or run the scan again.
          </Text>
        )}
        <div className={styles.actions}>
          <button type="button" className={styles.btn} onClick={() => setOpen(true)}>{replaced ? 'View saved report' : 'View newer run'}</button>
        </div>
      </div>
      <SavedScanReportInspector category={category} isDrawer isOpen={open} onClose={() => setOpen(false)} tableRunId={runId} />
    </>
  );
}
