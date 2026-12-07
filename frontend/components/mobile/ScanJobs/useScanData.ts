'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import type { ScanResult } from '@/lib/mobile/scanJobs';

/** How often a screen asks again while a job is live; a finished job is never asked about again. */
export const SCAN_POLL_MS = 5_000;

/**
 * Loads on mount and on `reload()`, then every 5 s while the last good answer
 * says a job is live. Holds the answer in memory only: nothing is stored, and
 * a failed request replaces what was shown with its own message.
 */
export function useScanData<T>(load: () => Promise<ScanResult<T>>, isLive: (data: T) => boolean) {
  const [result, setResult] = useState<ScanResult<T> | null>(null);
  const [tick, setTick] = useState(0);
  const loadRef = useRef(load);
  const liveRef = useRef(isLive);
  loadRef.current = load;
  liveRef.current = isLive;

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let wasLive = false;
    const run = async () => {
      const next = await loadRef.current();
      if (cancelled) return;
      setResult(next);
      if (next.status === 'ok') wasLive = liveRef.current(next.data);
      if (wasLive) timer = setTimeout(() => { void run(); }, SCAN_POLL_MS);
    };
    void run();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [tick]);

  const reload = useCallback(() => setTick((n) => n + 1), []);
  return { result, reload };
}
