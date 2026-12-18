// EARNINGS-HOLD-TIERS — the red-zone earnings override: Kenneth's confirmation,
// per symbol, that opens Pin and Track on Step 7 (`earningsActionsFor`).
// No persist(), deliberately: it is valid only for the scan result it was made
// on, and scanStore.setScanResult clears it.

import { create } from 'zustand';

export interface EarningsOverride {
  /** The sentence that was confirmed (EarningsGate.reason). */
  reason: string;
  /** `scanResult.timestamp` of the scan it was confirmed on. */
  scanTimestamp: string;
}

interface EarningsOverrideState {
  overrides: Record<string, EarningsOverride>;
  confirm: (symbol: string, reason: string, scanTimestamp: string) => void;
  isActive: (symbol: string, scanTimestamp: string | null | undefined) => boolean;
  clear: () => void;
}

export const useEarningsOverrideStore = create<EarningsOverrideState>()((set, get) => ({
  overrides: {},
  confirm: (symbol, reason, scanTimestamp) =>
    set((s) => ({ overrides: { ...s.overrides, [symbol]: { reason, scanTimestamp } } })),
  isActive: (symbol, scanTimestamp) =>
    !!scanTimestamp && get().overrides[symbol]?.scanTimestamp === scanTimestamp,
  clear: () => set({ overrides: {} }),
}));
