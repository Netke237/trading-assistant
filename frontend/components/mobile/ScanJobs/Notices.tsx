import { Text } from '@/components/primitives';
import styles from './ScanJobs.module.css';

/** Why there is nothing to show: a scan is never kept on the phone, so offline there is no list and no result. */
export function ScanProblem({ status, what }: { status: 'offline' | 'unavailable'; what: string }) {
  return (
    <div className={styles.notice} role="status">
      <Text size={13} tone="caution">{status === 'offline' ? 'Scans need a connection' : what}</Text>
    </div>
  );
}

/** A run or card the server says is gone (a 404): a fixed text, then a way back. */
export function GoneNotice({ text }: { text: string }) {
  return (
    <div className={styles.notice} role="status">
      <Text size={13} tone="caution">{text}</Text>
    </div>
  );
}
