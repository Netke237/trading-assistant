import { Data } from '@/components/primitives';
import { confidenceTier, confidenceTone } from '@/lib/confidenceText';
import { useConfidenceThresholds } from '@/lib/useConfidenceThresholds';
import { Tooltip } from '@/components/atoms/Tooltip';
import type { ConfidenceTier, ConfidenceThresholds } from '@/lib/confidenceText';
import styles from './ConfidenceBadge.module.css';

const NO_VALUE_TOOLTIP =
  'Not enough past setups (fewer than 20). The card is still capped at CAUTION.';

// The tier boundaries are the user's own thresholds (Settings, or the Step 3
// override), so the text names them instead of quoting fixed numbers.
function tierTooltip(tier: ConfidenceTier, t: ConfidenceThresholds): string {
  switch (tier) {
    case 'high':
      return `High signal confidence — at or above your ${t.cautionBelow}% threshold. In backtests this pattern held up. Trade at normal size.`;
    case 'moderate':
      return `Moderate signal confidence — below your ${t.cautionBelow}% threshold but at or above ${t.rejectBelow}%. Normal caution applies.`;
    default:
      return `Low signal confidence — below your ${t.rejectBelow}% threshold. The signal may still be valid, but there is less statistical backing. Consider smaller size or skipping.`;
  }
}

export function ConfidenceBadge({
  confidence,
  title,
}: {
  confidence: number | null | undefined;
  title?: string;
}) {
  const thresholds = useConfidenceThresholds();
  if (confidence === null || confidence === undefined) {
    return (
      <Tooltip text={NO_VALUE_TOOLTIP}>
        <span className={styles.badge} data-tier="unknown">
          <Data size={12} weight={500} tone="dim">–</Data>
        </span>
      </Tooltip>
    );
  }
  const tier = confidenceTier(confidence, thresholds);
  const tone = confidenceTone(tier);
  return (
    <Tooltip text={title ?? tierTooltip(tier, thresholds)}>
      <span className={styles.badge} data-tier={tier}>
        <Data size={12} weight={500} tone={tone}>
          {`${confidence}%`}
        </Data>
      </span>
    </Tooltip>
  );
}
