'use client';

/*
 * AsOfBanner — "<part> as of <local time>", shown whenever a section's data is
 * not live (MOBILE-P1b B4, #762). Pass the same `useMobileData` result the
 * section's numbers come from.
 */

import { Text } from '@/components/primitives';
import { formatLocalTime } from '@/lib/mobile/formatTime';
import type { MobileData } from '@/lib/mobile/mobileData';
import { PART_LABEL, type PartName } from '@/lib/mobile/mobileParts';
import styles from './AsOfBanner.module.css';

interface Props {
  part: PartName;
  source: MobileData<unknown>['source'];
  asOf: number | null;
}

export function AsOfBanner({ part, source, asOf }: Props) {
  if (source !== 'snapshot' || asOf === null) return null;
  return (
    <div role="note" className={styles.banner}>
      <Text size={12} tone="caution">{`${PART_LABEL[part]} as of ${formatLocalTime(asOf)}`}</Text>
    </div>
  );
}
