/**
 * Browser-wide drawing settings (CHART-DRAWINGS-D8D9 §6.1, Q1 = A): the two
 * Fibonacci switches apply to every Fibonacci drawing, not to one.
 *
 * Persisted under 'bamendjou:drawing-prefs', version 1, `skipHydration`
 * (rehydrated in `StoreHydration`). Zustand calls `migrate` only when the stored
 * version differs, so the same cleaning runs in `merge`: a missing or
 * non-boolean value falls back to that field's default. Unreadable JSON is
 * never merged, so the defaults stay.
 */
import { create } from 'zustand';
import { persist, createJSONStorage } from 'zustand/middleware';

export interface DrawingPrefs {
  /** 127.2% and 161.8% lines. */
  fibExtraLevels: boolean;
  /** The light band between 50% and 61.8%. */
  fibZoneHighlight: boolean;
}

interface DrawingPrefsState extends DrawingPrefs {
  setFibExtraLevels: (on: boolean) => void;
  setFibZoneHighlight: (on: boolean) => void;
}

const DEFAULT_DRAWING_PREFS: DrawingPrefs = { fibExtraLevels: false, fibZoneHighlight: true };

function cleanPrefs(raw: unknown): DrawingPrefs {
  const src = (typeof raw === 'object' && raw !== null ? raw : {}) as Record<string, unknown>;
  const flag = (key: keyof DrawingPrefs): boolean => {
    const value = src[key];
    return typeof value === 'boolean' ? value : DEFAULT_DRAWING_PREFS[key];
  };
  return { fibExtraLevels: flag('fibExtraLevels'), fibZoneHighlight: flag('fibZoneHighlight') };
}

export const useDrawingPrefsStore = create<DrawingPrefsState>()(
  persist(
    (set) => ({
      ...DEFAULT_DRAWING_PREFS,
      setFibExtraLevels: (fibExtraLevels) => set({ fibExtraLevels }),
      setFibZoneHighlight: (fibZoneHighlight) => set({ fibZoneHighlight }),
    }),
    {
      name: 'bamendjou:drawing-prefs',
      storage: createJSONStorage(() => {
        if (typeof window === 'undefined') return undefined as unknown as Storage;
        return localStorage;
      }),
      skipHydration: true,
      partialize: ({ fibExtraLevels, fibZoneHighlight }) => ({ fibExtraLevels, fibZoneHighlight }),
      version: 1,
      migrate: (persisted) => cleanPrefs(persisted),
      merge: (persisted, current) => ({ ...current, ...cleanPrefs(persisted) }),
    },
  ),
);
