'use client';

import { Text } from '@/components/primitives/Text';
import { Data } from '@/components/primitives/Data';
import {
  CELL_STATE_LABEL, criterionLabel, reasonLabel, universeFrozenLabel,
} from '@/lib/cellVerdict';
import type { CellVerdict } from '@/types/stockDomain';
import styles from './CellVerdictPanel.module.css';

interface Props {
  verdict: CellVerdict | null | undefined;
  /** The backend's `profile_overridden` flag: a horizon-profile value was overridden, PASS is capped. */
  profileOverridden?: boolean;
  /** Names the region ("Cell verdict AAPL"). */
  label?: string;
}

/**
 * STOCKS-HORIZON-T2: the read-only verdict of a candidate's strategy x direction x horizon cell.
 * Renders ONLY what the backend sent (`cell_verdict`); it derives nothing and has no action.
 * Adopting lives in Settings > Strategy Tuning.
 */
export function CellVerdictPanel({ verdict, profileOverridden = false, label }: Props) {
  const aria = label ? `Cell verdict ${label}` : 'Cell verdict';
  if (!verdict) {
    return (
      <section className={styles.panel} aria-label={aria}>
        <Text size={12} tone="caution">
          Cell verdict unavailable (this result was saved before cell verdicts existed). Treated as Unvalidated: scan again.
        </Text>
      </section>
    );
  }
  const tone = verdict.state === 'ADOPTED' ? 'pass' : verdict.state === 'BLOCKED_BEARISH' ? 'reject' : 'caution';
  const frozen = universeFrozenLabel(verdict);
  const ref = verdict.evidence_ref;
  return (
    <section className={`${styles.panel} ${styles[tone]}`} aria-label={aria}>
      <div className={styles.head}>
        <Text size={11} tone="dim">CELL VERDICT</Text>
        <span data-testid="cell-verdict-state"><Text size={13} tone={tone} weight={500}>{CELL_STATE_LABEL[verdict.state] ?? verdict.state}</Text></span>
      </div>
      {verdict.reason && (
        <span data-testid="cell-verdict-reason"><Text size={12} tone="secondary">{reasonLabel(verdict.reason)}</Text></span>
      )}
      {verdict.failed_criteria.length > 0 && (
        <ul className={styles.criteria}>
          {verdict.failed_criteria.map((c) => <li key={c}><Text size={12} tone="reject">{criterionLabel(c)}</Text></li>)}
        </ul>
      )}
      {verdict.adopted_at && <Text size={12} tone="secondary">Adopted at {verdict.adopted_at}</Text>}
      {ref && (
        <div className={styles.evidence}>
          <Text size={11} tone="dim">Evidence: {ref.report_path}</Text>
          <Data size={11} tone="dim">{ref.evidence_sha256.slice(0, 12)}</Data>
          {frozen && <Text size={11} tone="dim">{frozen}</Text>}
        </div>
      )}
      {profileOverridden && (
        <Text size={12} tone="caution">
          Profile overridden: the evidence covers the adopted parameters, not your override. PASS is capped at CAUTION.
        </Text>
      )}
    </section>
  );
}
