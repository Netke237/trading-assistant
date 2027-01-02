import { Text, Data } from '@/components/primitives';
import { StatusBadge } from '@/components/atoms/StatusBadge';
import { statusForScore } from '@/lib/status';
import { resolveIv, formatIv } from '@/lib/ivBasis';
import { contractBreakdownTooltip } from '@/lib/statusTooltips';
import type { AlternativeContract } from '@/types/domain';
import type { IdentitySlot } from '@/lib/contractIdentityGate';
import styles from './AlternativeContractRow.module.css';

interface AlternativeContractRowProps {
  alt: AlternativeContract;
  rank: number;
  /** #936 — a conflicting alternative keeps its name, DTE and Mid only. */
  identity?: IdentitySlot;
}

export function AlternativeContractRow({ alt, rank, identity }: AlternativeContractRowProps) {
  const blocked = identity?.status === 'conflicting';
  const rrStatus = statusForScore(alt.score);
  const rrTone =
    rrStatus === 'PASS' ? 'pass' : rrStatus === 'CAUTION' ? 'caution' : rrStatus === 'REJECT' ? 'reject' : undefined;

  return (
    <div className={styles.card} data-alternative="">
      <div className={styles.topRow}>
        <div className={styles.leftGroup}>
          <Text size={11} tone="dim">Alt {rank}</Text>
          <Text size={12} tone="primary">
            {alt.symbol} {alt.strike}{alt.right} {alt.expiry}
          </Text>
          <Text size={11} tone="secondary">DTE {alt.dte}</Text>
        </div>
        <div className={styles.rightGroup}>
          {blocked ? <StatusBadge status="REJECT" label="BLOCKED" /> : (
            <>
              <StatusBadge status={alt.contractConfidence} tooltip={contractBreakdownTooltip(alt.contractBreakdown)} tooltipAlign="right" />
              <Data size={12} weight={500}>{alt.score}</Data>
            </>
          )}
        </div>
      </div>

      <div className={styles.metricsRow}>
        <Metric label="Mid" value={`$${alt.mid.toFixed(2)}`} />
        <Metric label="Δ" value={blocked ? '—' : alt.delta.toFixed(2)} />
        <Metric label="θ" value={blocked ? '—' : `$${alt.theta.toFixed(2)}`} />
        {/* Label follows the figure — see lib/ivBasis.ts
            (PHASE-A-NULL-IVRANK-2026-09-06). */}
        <Metric
          label={resolveIv(alt).basis === 'rank' ? 'IV rank' : 'IV'}
          value={blocked ? '—' : formatIv(resolveIv(alt), alt.symbol).text}
        />
        <Metric label="R/R" value={blocked ? '—' : `${alt.rrRatio.toFixed(1)}×`} tone={blocked ? undefined : rrTone} />
      </div>

      <Text size={11} tone={blocked ? 'reject' : 'secondary'} className={styles.reason}>
        {blocked ? identity.reason : alt.reason}
      </Text>
    </div>
  );
}

function Metric({
  label,
  value,
  tone,
}: {
  label: string;
  value: string;
  tone?: 'pass' | 'caution' | 'reject';
}) {
  return (
    <div className={styles.metric}>
      <Text size={11} tone="secondary">{label}</Text>
      <Data size={12} weight={500} tone={tone}>{value}</Data>
    </div>
  );
}
