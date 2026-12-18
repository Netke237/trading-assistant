/**
 * Levels store for the /chart page (CHART-LEVELS-ATR, ticket T2).
 * Decisions D7, D8, D14, D15 of docs/superpowers/plans/2026-12-09-chart-levels-atr-targets-plan.md.
 *
 * Persisted (key 'bamendjou:levels', version 1, `partialize`): `levelsVisible`,
 * `settings` (zone settings, D3/D4) and `savedTargets` (typed prices per
 * upper-cased ticker). NOT persisted: `lines` (multiple-based ATR lines, D8;
 * the caller clears them on a symbol change with `clearLines`) and `hydrated`.
 *
 * Hydration guard (D15). The store uses `skipHydration`; `StoreHydration`
 * calls `persist.rehydrate()`. Every action is a no-op until `hydrated` is
 * true, because any `set()` rewrites the whole persisted slice and would
 * overwrite stored targets with the defaults. `hydrated` turns true when
 * rehydration ends, even if the read threw (storage blocked, invalid JSON);
 * after such a failure the storage wrapper refuses every `setItem` for the
 * rest of the session, so the stored targets are left as they are.
 *
 * Validation (D14). Zustand calls `migrate` only when the stored version
 * differs from `version`, so the same cleaning runs in `merge` too: a stored
 * price that is not a finite number above 0, or a key that is not a plain
 * ticker, is dropped at every version. Caps: 4 entries per symbol (saved
 * prices and multiple-based lines counted together, D7), 40 symbols (the
 * oldest, i.e. the first key in insertion order, is dropped).
 */
import { create } from 'zustand';
import { persist, createJSONStorage, type StateStorage } from 'zustand/middleware';
import {
  CLUSTER_ATR,
  DISPLAY_WINDOW_ATR,
  HALF_LIFE_BARS,
  MIN_PIVOTS_PER_ZONE,
  PIVOT_SIDE,
  SHOWN_PER_SIDE,
} from './chartLevels';
import { normalizeSymbolKey, validateMultiple } from './chartTargets';

export const LEVELS_STORAGE_KEY = 'bamendjou:levels';
export const MAX_ENTRIES_PER_SYMBOL = 4;
export const MAX_SAVED_SYMBOLS = 40;

/** Zone settings (D3/D4). ATR period is fixed at 14 (D5) and is not a setting. */
export interface LevelSettings {
  /** D3/D10: bars on each side of a pivot. */
  pivotSide: number;
  /** D3/D10: cluster reach in ATR from the cluster's first pivot. */
  clusterAtr: number;
  /** D3/D10: member pivots a zone needs. */
  minPivots: number;
  /** D10: strength half-life in daily bars. */
  halfLifeBars: number;
  /** D4: zones farther than this many ATR from price are not drawn. */
  windowAtr: number;
  /** D4: zones drawn per side. */
  shownPerSide: number;
}

export const DEFAULT_LEVEL_SETTINGS: LevelSettings = {
  pivotSide: PIVOT_SIDE,
  clusterAtr: CLUSTER_ATR,
  minPivots: MIN_PIVOTS_PER_ZONE,
  halfLifeBars: HALF_LIFE_BARS,
  windowAtr: DISPLAY_WINDOW_ATR,
  shownPerSide: SHOWN_PER_SIDE,
};

/** Accepted range per setting; `int` settings must be whole numbers. */
const SETTING_BOUNDS: Record<keyof LevelSettings, { min: number; max: number; int: boolean }> = {
  pivotSide: { min: 2, max: 20, int: true },
  clusterAtr: { min: 0.05, max: 5, int: false },
  minPivots: { min: 2, max: 10, int: true },
  halfLifeBars: { min: 5, max: 1000, int: true },
  windowAtr: { min: 0.5, max: 50, int: false },
  shownPerSide: { min: 1, max: 10, int: true },
};

export type LineAnchor = 'close' | 'entry';

export interface MultipleLine {
  id: string;
  /** Upper-cased ticker. */
  symbol: string;
  /** ATR multiple, finite, above 0, at most 20 (D14). Draws one line up and one down. */
  multiple: number;
  anchor: LineAnchor;
}

export interface LevelsState {
  levelsVisible: boolean;
  settings: LevelSettings;
  /** Typed prices per upper-cased ticker, insertion order = age (first key is oldest). */
  savedTargets: Record<string, number[]>;
  /** Multiple-based lines: never persisted. */
  lines: MultipleLine[];
  /** True once rehydration has ended (success or failure). Not persisted. */
  hydrated: boolean;

  toggleLevels: () => void;
  setSettings: (patch: Partial<LevelSettings>) => void;
  /** Returns false when ignored (not hydrated, bad symbol/price, cap reached). */
  addSavedTarget: (symbol: string, price: number) => boolean;
  removeSavedTarget: (symbol: string, price: number) => void;
  /** Returns false when ignored (not hydrated, bad symbol/multiple, cap reached). */
  addLine: (symbol: string, multiple: number, anchor: LineAnchor) => boolean;
  removeLine: (id: string) => void;
  /** Drops every multiple-based line; called on every symbol change (D13). */
  clearLines: () => void;
}

type PersistedLevels = Pick<LevelsState, 'levelsVisible' | 'settings' | 'savedTargets'>;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function round2(x: number): number {
  return Math.round(x * 100) / 100;
}

/** A stored or typed price: finite, above 0, rounded to 0.01; else null. */
function cleanPrice(value: unknown): number | null {
  if (typeof value !== 'number' || !Number.isFinite(value) || value <= 0) return null;
  const p = round2(value);
  return p > 0 ? p : null;
}

function cleanSetting(key: keyof LevelSettings, value: unknown): number | null {
  const b = SETTING_BOUNDS[key];
  if (typeof value !== 'number' || !Number.isFinite(value)) return null;
  if (b.int && !Number.isInteger(value)) return null;
  return value >= b.min && value <= b.max ? value : null;
}

function cleanSettings(raw: unknown, base: LevelSettings = DEFAULT_LEVEL_SETTINGS): LevelSettings {
  const src = isRecord(raw) ? raw : {};
  const out = { ...base };
  for (const key of Object.keys(SETTING_BOUNDS) as (keyof LevelSettings)[]) {
    if (!(key in src)) continue;
    const v = cleanSetting(key, src[key]);
    if (v !== null) out[key] = v;
  }
  return out;
}

/** D14: plain-ticker keys, valid prices, 4 per symbol, 40 newest symbols. */
function cleanSavedTargets(raw: unknown): Record<string, number[]> {
  if (!isRecord(raw)) return {};
  const merged = new Map<string, number[]>();
  for (const [rawKey, rawList] of Object.entries(raw)) {
    const key = normalizeSymbolKey(rawKey);
    if (key === null || !Array.isArray(rawList)) continue;
    const list = merged.get(key) ?? [];
    for (const item of rawList) {
      const p = cleanPrice(item);
      if (p !== null && !list.includes(p) && list.length < MAX_ENTRIES_PER_SYMBOL) list.push(p);
    }
    if (list.length > 0) {
      merged.delete(key);
      merged.set(key, list);
    }
  }
  const entries = [...merged.entries()];
  return Object.fromEntries(entries.slice(Math.max(0, entries.length - MAX_SAVED_SYMBOLS)));
}

function cleanPersisted(raw: unknown): PersistedLevels {
  const src = isRecord(raw) ? raw : {};
  return {
    levelsVisible: typeof src.levelsVisible === 'boolean' ? src.levelsVisible : false,
    settings: cleanSettings(src.settings),
    savedTargets: cleanSavedTargets(src.savedTargets),
  };
}

/** Runs when the stored version differs from the code's version. */
export function migrateLevels(persistedState: unknown, _version: number): PersistedLevels {
  return cleanPersisted(persistedState);
}

/** Runs on every rehydration, including at the current version (D14). */
export function mergeLevels(persistedState: unknown, currentState: LevelsState): LevelsState {
  return { ...currentState, ...cleanPersisted(persistedState), lines: [] };
}

// D15: set once a read fails; from then on nothing is written this session.
let writesBlocked = false;

const guardedStorage: StateStorage = {
  getItem: (name) => {
    if (typeof window === 'undefined') return null;
    try {
      return window.localStorage.getItem(name);
    } catch (e) {
      writesBlocked = true;
      throw e;
    }
  },
  setItem: (name, value) => {
    if (writesBlocked || typeof window === 'undefined') return;
    try {
      window.localStorage.setItem(name, value);
    } catch {
      // Quota or blocked storage: keep the in-memory state, do not crash the action.
    }
  },
  removeItem: (name) => {
    if (writesBlocked || typeof window === 'undefined') return;
    try {
      window.localStorage.removeItem(name);
    } catch {
      // Same as setItem.
    }
  },
};

let lineSeq = 0;

function entriesFor(state: LevelsState, symbol: string): number {
  return (state.savedTargets[symbol]?.length ?? 0) + state.lines.filter(l => l.symbol === symbol).length;
}

export const useLevelsStore = create<LevelsState>()(
  persist(
    (set, get) => ({
      levelsVisible: false,
      settings: { ...DEFAULT_LEVEL_SETTINGS },
      savedTargets: {},
      lines: [],
      hydrated: false,

      toggleLevels: () => {
        if (!get().hydrated) return;
        set(s => ({ levelsVisible: !s.levelsVisible }));
      },

      setSettings: (patch) => {
        if (!get().hydrated) return;
        set(s => ({ settings: cleanSettings(patch, s.settings) }));
      },

      addSavedTarget: (symbol, price) => {
        const state = get();
        if (!state.hydrated) return false;
        const key = normalizeSymbolKey(symbol);
        const p = cleanPrice(price);
        if (key === null || p === null) return false;
        const current = state.savedTargets[key] ?? [];
        if (current.includes(p)) return false;
        if (entriesFor(state, key) >= MAX_ENTRIES_PER_SYMBOL) return false;
        const rest = Object.entries(state.savedTargets).filter(([k]) => k !== key);
        const kept = rest.slice(Math.max(0, rest.length - (MAX_SAVED_SYMBOLS - 1)));
        set({ savedTargets: Object.fromEntries([...kept, [key, [...current, p]]]) });
        return true;
      },

      removeSavedTarget: (symbol, price) => {
        const state = get();
        if (!state.hydrated) return;
        const key = normalizeSymbolKey(symbol);
        if (key === null || !state.savedTargets[key]) return;
        const left = state.savedTargets[key].filter(p => p !== price);
        const next = { ...state.savedTargets };
        if (left.length === 0) delete next[key];
        else next[key] = left;
        set({ savedTargets: next });
      },

      addLine: (symbol, multiple, anchor) => {
        const state = get();
        if (!state.hydrated) return false;
        const key = normalizeSymbolKey(symbol);
        if (key === null || !validateMultiple(multiple)) return false;
        if (anchor !== 'close' && anchor !== 'entry') return false;
        if (entriesFor(state, key) >= MAX_ENTRIES_PER_SYMBOL) return false;
        lineSeq += 1;
        set({ lines: [...state.lines, { id: `line-${lineSeq}`, symbol: key, multiple, anchor }] });
        return true;
      },

      removeLine: (id) => {
        if (!get().hydrated) return;
        set(s => ({ lines: s.lines.filter(l => l.id !== id) }));
      },

      clearLines: () => {
        if (!get().hydrated) return;
        set({ lines: [] });
      },
    }),
    {
      name: LEVELS_STORAGE_KEY,
      storage: createJSONStorage(() => guardedStorage),
      skipHydration: true,
      version: 1,
      migrate: migrateLevels,
      merge: (persistedState, currentState) => mergeLevels(persistedState, currentState),
      partialize: (state): PersistedLevels => ({
        levelsVisible: state.levelsVisible,
        settings: state.settings,
        savedTargets: state.savedTargets,
      }),
      onRehydrateStorage: () => (_state, error) => {
        // An invalid stored JSON throws after getItem returned, so block here too,
        // BEFORE the set below (which would otherwise write the defaults).
        if (error !== undefined) writesBlocked = true;
        useLevelsStore.setState({ hydrated: true });
      },
    },
  ),
);
