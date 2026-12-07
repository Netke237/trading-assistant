'use client';

/*
 * ScanAgeBanner — warns that the last scan itself is old, however recently it
 * was fetched (MOBILE-P1b B4, #762). `timestamp` is `lastScan.data.timestamp`.
 * Re-judged when the parent renders, which `useMobileData` does every 15 s.
 */

import { Text } from '@/components/primitives';
import { formatLocalTime } from '@/lib/mobile/formatTime';
import styles from './ScanAgeBanner.module.css';

const OLD_SCAN_MS = 24 * 60 * 60 * 1000;

export function ScanAgeBanner({ timestamp }: { timestamp: string | null | undefined }) {
  const at = timestamp ? Date.parse(timestamp) : NaN;
  if (!(Date.now() - at > OLD_SCAN_MS)) return null;
  return (
    <div role="note" className={styles.banner}>
      <Text size={12} tone="caution">{`Last scan is more than 24 h old (${formatLocalTime(at)})`}</Text>
    </div>
  );
}
