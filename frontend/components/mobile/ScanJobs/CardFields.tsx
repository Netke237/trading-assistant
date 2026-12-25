import { Data, Text, type DataTone } from '@/components/primitives';
import styles from './ScanJobs.module.css';

export const DASH = '—';

/** A stored value, as it is stored. A missing one is a dash, never a zero. */
export const show = (value: number | string | null | undefined): string => (
  value === null || value === undefined ? DASH : `${value}`);

/** A stored flag: Yes or No, a dash when the scan did not store it. */
export const yesNo = (value: boolean | null | undefined): string => {
  if (value === null || value === undefined) return DASH;
  return value ? 'Yes' : 'No';
};

export const STATUS_TONE: Record<string, DataTone> = { PASS: 'pass', CAUTION: 'caution', REJECT: 'reject', BLOCKED: 'reject' };

export function Field({ label, value, tone }: { label: string; value: string; tone?: DataTone }) {
  return (
    <div className={styles.field}>
      <Text size={13} tone="secondary" className={styles.fieldLabel}>{label}</Text>
      <Data size={13} weight={500} tone={tone} className={styles.value}>{value}</Data>
    </div>
  );
}
