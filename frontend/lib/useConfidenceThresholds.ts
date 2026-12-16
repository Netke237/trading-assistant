import { useScanStore } from '@/lib/scanStore';
import { useSettingsStore } from '@/lib/settingsStore';
import type { ConfidenceThresholds } from '@/lib/confidenceText';

const finite = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);

/**
 * The confidence thresholds the user's scan runs with: the Step 3 override
 * (a finite number) wins over the Settings gate, key by key. Same sources as
 * resolveOptionsScanRequest / resolveStockScanRequest. Live: a later change
 * to either store re-renders the caller.
 */
export function useConfidenceThresholds(): ConfidenceThresholds {
  const gate = useSettingsStore((s) => s.confidenceGate);
  const cautionOv = useScanStore((s) => s.scanOverrides.confidence_caution_below);
  const rejectOv = useScanStore((s) => s.scanOverrides.confidence_reject_below);
  return {
    cautionBelow: finite(cautionOv) ? cautionOv : gate.cautionBelow,
    rejectBelow: finite(rejectOv) ? rejectOv : gate.rejectBelow,
  };
}
