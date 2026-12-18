'use client';
/*
 * NewerScanNotice — warns when a newer finished Options scan exists on the backend than the
 * one the step tables show (#989). Read-only: selectors on scanStore, no writes, no storage.
 * Renders nothing while checking, for "none", and outside Options steps 3-7.
 */
import { useEffect, useState } from 'react';
import { usePathname } from 'next/navigation';
import { useScanStore } from '@/lib/scanStore';
import { api } from '@/lib/api';
import { compareTableRun, formatRunTime, runOriginLabel, type RunVerdict } from '@/lib/newerScanRun';
import { Text } from '@/components/primitives';
import { SavedScanReportInspector } from '@/components/organisms/SavedScanReportInspector';
import styles from './NewerScanNotice.module.css';

const OPTIONS_SLUGS = ['step-3-direction', 'step-4-ranking', 'step-5-vol-events', 'step-6-contracts', 'step-7-trade-card'];

type State = { kind: 'idle' } | { kind: 'error' } | { kind: 'verdict'; verdict: RunVerdict };

export function NewerScanNotice({ timeZone }: { timeZone?: string }) {
  const pathname = usePathname() ?? '';
  const mode = useScanStore(s => s.screenerMode);
  const result = useScanStore(s => s.scanResult);
  const slug = pathname.split('/').filter(Boolean).pop() ?? '';
  const applies = mode === 'options' && OPTIONS_SLUGS.includes(slug) && result != null;
  const runId = result?.report_run_id ?? null;
  const at = result?.timestamp ?? null;

  const [state, setState] = useState<State>({ kind: 'idle' });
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
    setState({ kind: 'idle' });
    if (!applies) return;
    const controller = new AbortController();
    let active = true;
    api.getLatestScanReport('options', controller.signal).then(latest => {
      if (active) setState({ kind: 'verdict', verdict: compareTableRun({ runId, at }, latest, null) });
    }).catch(() => { if (active) setState({ kind: 'error' }); });
    return () => { active = false; controller.abort(); };
  }, [applies, pathname, runId, at, nonce]);

  if (!applies) return null;

  if (state.kind === 'error') {
    return (
      <div className={styles.notice} role="alert">
        <Text as="p" size={13} tone="caution">
          Could not check for a newer Options scan. A newer scan may exist; these tables show the desktop run of {formatRunTime(at, timeZone)}.
        </Text>
        <div className={styles.actions}>
          <button type="button" className={styles.btn} onClick={() => setNonce(n => n + 1)}>Check again</button>
        </div>
      </div>
    );
  }
  if (state.kind !== 'verdict' || state.verdict.kind === 'none') return null;

  const { verdict } = state;
  const run = verdict.run;
  const ended = formatRunTime(run.ended_at, timeZone);
  const origin = runOriginLabel(run.trigger);
  return (
    <>
      <div className={styles.notice} role="status">
        {verdict.kind === 'newer' ? (
          <Text as="p" size={13} tone="caution">
            These tables show the desktop run of {formatRunTime(at, timeZone)}. A newer Options scan finished {ended} (from {origin}). Run the scan again here to load it into these steps, or view the newer run&apos;s read-only results.
          </Text>
        ) : (
          <Text as="p" size={13} tone="caution">
            A saved Options scan from {ended} ({origin}) is not the run these tables show; it may be newer.
          </Text>
        )}
        <div className={styles.actions}>
          <button type="button" className={styles.btn} onClick={() => setOpen(true)}>View newer run</button>
        </div>
      </div>
      <SavedScanReportInspector category="options" isDrawer isOpen={open} onClose={() => setOpen(false)} tableRunId={runId} />
    </>
  );
}
