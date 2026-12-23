'use client';
/*
 * UnverifiedScanNotice — #936 (ADR 0007): the Options scan on screen was saved
 * before contracts were checked, so steps 4-7 refuse every action on it. Says
 * so at the top of those steps. Read-only.
 */
import { usePathname } from 'next/navigation';
import { useScanStore } from '@/lib/scanStore';
import { Text } from '@/components/primitives';
import styles from '../NewerScanNotice/NewerScanNotice.module.css';

const SLUGS = ['step-4-ranking', 'step-5-vol-events', 'step-6-contracts', 'step-7-trade-card'];

export function UnverifiedScanNotice() {
  const slug = (usePathname() ?? '').split('/').filter(Boolean).pop() ?? '';
  const mode = useScanStore((s) => s.screenerMode);
  const unverified = useScanStore((s) => !!s.scanResult && s.scanResult.identity_checked !== true);
  if (mode !== 'options' || !unverified || !SLUGS.includes(slug)) return null;
  return (
    <div className={styles.notice} role="status">
      <Text as="p" size={13} weight={600} tone="caution">
        Unverified scan — saved before contracts were checked
      </Text>
      <Text as="p" size={13} tone="caution">
        Its contracts are shown for reference only and cannot be quoted, tracked, pinned, sent or armed. Run a new scan to trade.
      </Text>
    </div>
  );
}
