import type { DataTone } from '@/components/primitives';

// Mirrors backend/config/scoring_rules.yaml's confidence_gate
// (cautionBelow: 50, rejectBelow: 35), consumed by status_cap() in
// backend/app/scoring/signal_confidence.py.
export type ConfidenceTier = 'unknown' | 'low' | 'moderate' | 'high';

export interface ConfidenceThresholds {
  cautionBelow: number;
  rejectBelow: number;
}

export const DEFAULT_CONFIDENCE_THRESHOLDS: ConfidenceThresholds = { cautionBelow: 50, rejectBelow: 35 };

export function confidenceTier(
  confidence: number | null | undefined,
  thresholds: ConfidenceThresholds = DEFAULT_CONFIDENCE_THRESHOLDS,
): ConfidenceTier {
  if (confidence === null || confidence === undefined) return 'unknown';
  if (confidence >= thresholds.cautionBelow) return 'high';
  if (confidence >= thresholds.rejectBelow) return 'moderate';
  return 'low';
}

export function confidenceTone(tier: ConfidenceTier): DataTone {
  switch (tier) {
    case 'high':     return 'pass';
    case 'moderate': return 'caution';
    case 'low':      return 'reject';
    // 'unknown' = Unvalidated: fewer than 20 non-overlapping setups. The
    // backend caps such a card at CAUTION, so it reads in the caution tone.
    default:         return 'caution';
  }
}
