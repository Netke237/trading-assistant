/*
 * Universe store — Zustand. `pick`, `pickChosen` and `customRaw` are persisted
 * ('bamendjou:universe', rehydrated by StoreHydration) so a reload cannot fall
 * back to SP500; the price/cap filters stay session-only.
 *
 * The ONE source of truth for what the next scan covers is `pick` (plus
 * customRaw for 'Custom'). scanStore.context.universe is only a caption of the
 * last Step-3 context; no scan reader may use it to choose symbols.
 *
 * Holds Step 2 universe selection and filter state so it survives
 * navigation between screener steps.
 */

import { create } from 'zustand';
import { persist, createJSONStorage } from 'zustand/middleware';

export type Universe =
  | 'SP500'
  | 'NDX100'
  | 'DOW30'
  | 'SPY'
  | 'Watchlist'
  | 'Custom'
  | 'SECTOR:XLK'
  | 'SECTOR:XLC'
  | 'SECTOR:XLY'
  | 'SECTOR:XLI'
  | 'SECTOR:XLF'
  | 'SECTOR:XLP'
  | 'SECTOR:XLV'
  | 'SECTOR:XLB'
  | 'SECTOR:XLRE'
  | 'SECTOR:XLU'
  | 'SECTOR:XLE';

export type CapUnit = 'M' | 'B';

interface UniverseState {
  pick:        Universe;
  /** True once the user (or a loaded search profile) has set the pick. A startup restore (restorePick) must never override it. */
  pickChosen:  boolean;
  customRaw:   string;
  minPriceRaw: string;
  maxPriceRaw: string;
  minCapRaw:   string;
  maxCapRaw:   string;
  capUnit:     CapUnit;
  setPick:        (v: Universe) => void;
  /** Startup restore of the pick from a saved context: applied only while the
   *  user has not picked anything. */
  restorePick:    (v: Universe) => void;
  setCustomRaw:   (v: string)   => void;
  setMinPriceRaw: (v: string)   => void;
  setMaxPriceRaw: (v: string)   => void;
  setMinCapRaw:   (v: string)   => void;
  setMaxCapRaw:   (v: string)   => void;
  setCapUnit:     (v: CapUnit)  => void;
  clearFilters:   ()            => void;
}

export const useUniverseStore = create<UniverseState>()(persist((set) => ({
  pick:        'SP500',
  pickChosen:  false,
  customRaw:   '',
  minPriceRaw: '',
  maxPriceRaw: '',
  minCapRaw:   '',
  maxCapRaw:   '',
  capUnit:     'B',
  setPick:        (v) => set({ pick: v, pickChosen: true }),
  restorePick:    (v) => set((s) => (s.pickChosen ? {} : { pick: v })),
  setCustomRaw:   (v) => set({ customRaw: v }),
  setMinPriceRaw: (v) => set({ minPriceRaw: v }),
  setMaxPriceRaw: (v) => set({ maxPriceRaw: v }),
  setMinCapRaw:   (v) => set({ minCapRaw: v }),
  setMaxCapRaw:   (v) => set({ maxCapRaw: v }),
  setCapUnit:     (v) => set({ capUnit: v }),
  clearFilters:   ()  => set({ minPriceRaw: '', maxPriceRaw: '', minCapRaw: '', maxCapRaw: '' }),
}), {
  name: 'bamendjou:universe',
  version: 1,
  storage: createJSONStorage(() => localStorage),
  skipHydration: true,
  partialize: (s) => ({ pick: s.pick, pickChosen: s.pickChosen, customRaw: s.customRaw }),
}));
