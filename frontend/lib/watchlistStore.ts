/*
 * Watchlist store — the BACKEND is the single source of truth (MOBILE-P0 T4).
 *
 * `added` holds the last list successfully read from GET /api/watchlist
 * (uppercase symbols). Before the first load completes it is empty, so every
 * synchronous reader (isWatched, WatchStar, rails) shows "not watched" without
 * crashing. A failed read or write leaves the last good list and sets `error`.
 *
 * No persist(): the old key 'bamendjou-watchlist-v1' is only READ once by
 * `migrateLegacyIfBackendEmpty` (merge-by-key upload, verify, backup, remove).
 * Precedent: journalStore, notesStore. The key is never renamed.
 */

import { create } from 'zustand';
import { api } from '@/lib/api';
import { migrateLegacyIfBackendEmpty, type LegacyParseResult } from '@/lib/legacyUpload';

export const WATCHLIST_STORAGE_KEY = 'bamendjou-watchlist-v1';

/** The schema version the old persist() wrote. A payload above it is unrepresentable. */
const LEGACY_SCHEMA_VERSION = 1;

/** Pristine default list. Empty today; kept so the "seed is not user data" rule is explicit. */
export const SEED_SYMBOLS: string[] = [];

interface WatchlistState {
  /** Watched symbols as last read from the backend, uppercased. */
  added: string[];
  /** True once a backend read has succeeded at least once. */
  loaded: boolean;
  /** True when the last read or write failed; cleared by the next success. */
  error: boolean;
  /** Backend first (optimistic UI, reverted on failure). Resolves true on success. */
  addSymbol:    (sym: string) => Promise<boolean>;
  removeSymbol: (sym: string) => Promise<boolean>;
  isWatched:    (sym: string) => boolean;
  syncFromBackend: () => Promise<void>;
}

export function migrateWatchlist(persistedState: unknown, version: number): { added: string[] } {
  const prev = (persistedState as { added?: unknown } | null) ?? {};
  if (version < 1) {
    const prevAdded = Array.isArray(prev.added)
      ? prev.added.map((s) => String(s).toUpperCase())
      : [];
    return { ...prev, added: prevAdded };
  }
  return prev as { added: string[] };
}

const norm = (s: string): string => s.trim().toUpperCase();

/**
 * Parse the raw legacy payload (zustand persist envelope) via migrateWatchlist.
 * Seed rule: a local list that is exactly the pristine seed is not user data and
 * yields nothing to upload; any other list is the user's own and is uploaded whole.
 */
export function parseLegacyWatchlist(raw: string, seed: string[] = SEED_SYMBOLS): LegacyParseResult<string> {
  const env = JSON.parse(raw) as { state?: unknown; version?: unknown } | null;
  if (env === null || typeof env !== 'object' || typeof env.version !== 'number' || env.state === null || typeof env.state !== 'object') {
    throw new Error('malformed legacy watchlist');
  }
  if (env.version > LEGACY_SCHEMA_VERSION) return { items: [], unrepresentable: true };
  const migrated = migrateWatchlist(env.state, env.version);
  if (!Array.isArray(migrated.added)) throw new Error('malformed legacy watchlist');
  const items = [...new Set(migrated.added.map((s) => norm(String(s))).filter(Boolean))];
  const seedSet = new Set(seed.map(norm));
  const pristine = items.length === seedSet.size && items.every((s) => seedSet.has(s));
  return { items: pristine ? [] : items };
}

async function fetchBackendSymbols(): Promise<string[]> {
  const rows = await api.getWatchlist();
  return [...new Set(rows.map((r) => norm(String(r.symbol ?? ''))).filter(Boolean))];
}

// Writes in flight; a read that raced with one is not applied (the next sync is).
let pendingWrites = 0;

export const useWatchlistStore = create<WatchlistState>()((set, get) => {
  const mutate = async (sym: string, want: boolean): Promise<boolean> => {
    const s = norm(sym);
    if (!s) return false;
    const idx = get().added.indexOf(s);
    const had = idx >= 0;
    if (had === want) return true;
    set({ added: want ? [...get().added, s] : get().added.filter((x) => x !== s) });
    pendingWrites++;
    try {
      if (want) await api.addWatchlist(s); else await api.removeWatchlist(s);
      set({ error: false });
      return true;
    } catch {
      // Revert only this symbol, leaving any other concurrent change intact.
      const cur = get().added.filter((x) => x !== s);
      if (had) cur.splice(Math.min(idx, cur.length), 0, s);
      set({ added: cur, error: true });
      return false;
    } finally {
      pendingWrites--;
    }
  };

  return {
    added: [...SEED_SYMBOLS],
    loaded: false,
    error: false,
    addSymbol: (sym) => mutate(sym, true),
    removeSymbol: (sym) => mutate(sym, false),
    isWatched: (sym) => get().added.includes(norm(sym)),
    syncFromBackend: async () => {
      try {
        await migrateLegacyIfBackendEmpty<string>({
          key: WATCHLIST_STORAGE_KEY,
          parse: (raw) => parseLegacyWatchlist(raw),
          fetchBackend: fetchBackendSymbols,
          keyOf: (s) => s,
          upload: async (symbols) => {
            for (const s of symbols) await api.addWatchlist(s);
          },
        });
      } catch {
        // migration never blocks the read; the local copy stays for the next load
      }
      try {
        const symbols = await fetchBackendSymbols();
        if (pendingWrites > 0) return;
        set({ added: symbols, loaded: true, error: false });
      } catch {
        set({ error: true }); // keep the last successfully loaded list
      }
    },
  };
});
