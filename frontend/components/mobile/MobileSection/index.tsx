/*
 * MobileSection — one card of a phone screen, fed by one part (MOBILE-P1b B5,
 * #763). It prints when its numbers were requested, live or not.
 */

import { AsOfBanner } from '@/components/mobile/AsOfBanner';
import { SyncedAt } from '@/components/mobile/SyncedAt';
import { Data, Text, type DataTone } from '@/components/primitives';
import type { MobileData } from '@/lib/mobile/mobileData';
import type { PartName } from '@/lib/mobile/mobileParts';
import styles from './MobileSection.module.css';

interface Props {
  title: string;
  part: PartName;
  /** The `useMobileData(part)` result the section's numbers come from. */
  result: MobileData<unknown>;
  children: React.ReactNode;
}

export function MobileSection({ title, part, result, children }: Props) {
  return (
    <section className={styles.card} aria-label={title}>
      <div className={styles.head}>
        <h2 className={styles.title}><Text size={14} weight={600}>{title}</Text></h2>
        <SyncedAt asOf={result.asOf} />
      </div>
      <AsOfBanner part={part} source={result.source} asOf={result.asOf} />
      {children}
    </section>
  );
}

/** A label and its value on one line. */
export function Field({ label, value, tone }: { label: string; value: string; tone?: DataTone }) {
  return (
    <div className={styles.field}>
      <Text size={13} tone="secondary">{label}</Text>
      <Data size={13} weight={500} tone={tone} className={styles.value}>{value}</Data>
    </div>
  );
}

export function Unavailable() {
  return <Text size={13} tone="dim">Unavailable</Text>;
}
