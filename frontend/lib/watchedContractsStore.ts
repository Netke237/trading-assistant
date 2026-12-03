/*
 * Watched-contracts store — the BACKEND is the single source of truth (MOBILE-P0 T5).
 *
 * `ids` / `grading` hold the last state successfully read from
 * GET /api/watched-contracts/detail. Before the first load they are empty, so
 * every synchronous reader shows "not watched". A failed read or write keeps
 * the last good state and sets `error`.
 *
 * Separate from watchlistStore on purpose: starring a stock and starring a
 * specific option contract are different intents. Per id, `grading` is what
 * Step 6 graded the contract with when it was starred
 * (WATCHLIST-SCAN-CONTRACT-RULES); an id with no grading is graded on
 * contract_rules.yaml.
 *
 * No persist(): the old key 'bamendjou-watched-contracts-v1' is only READ once
 * by `migrateLegacyIfBackendEmpty` (merge-by-key upload, verify, backup,
 * remove). The key is never renamed. The upload sends a local grading only for
 * contracts MISSING on the backend, because POST overwrites the grading of an
 * existing row.
 */

import { create } from 'zustand';
import { api } from '@/lib/api';
import type { ContractGrading } from '@/types/domain';
import { isValidGrading, stableStringify } from '@/lib/contractGrading';
import { migrateLegacyIfBackendEmpty, type LegacyParseResult } from '@/lib/legacyUpload';
import { statusOf } from '@/lib/apiError';

export const WATCHED_CONTRACTS_STORAGE_KEY = 'bamendjou-watched-contracts-v1';

/** The schema version the old persist() wrote. A payload above it is unrepresentable. */
const LEGACY_SCHEMA_VERSION = 3;

interface WatchedContractsState {
  /** Canonical contract ids, e.g. "AAPL|190|2026-05-15|C". */
  ids: string[];
  /** The grading each id was starred with. No key = none (YAML-graded). */
  grading: Record<string, ContractGrading>;
  /** True once a backend read has succeeded at least once. */
  loaded: boolean;
  /** True when the last read or write failed; cleared by the next success. */
  error: boolean;
  /** Backend first (optimistic UI, only this id reverted on failure). Adds the
   *  id and records `grading` when given, also when the id is already present.
   *  A 422 on the grading retries once without it (star stays, YAML-graded).
   *  Resolves true on success. */
  add:               (id: string, grading?: ContractGrading) => Promise<boolean>;
  remove:            (id: string) => Promise<boolean>;
  /** Local only: drops the id's grading from the view. */
  clearGrading:      (id: string) => void;
  isWatched:         (id: string) => boolean;
  syncFromBackend:   () => Promise<void>;
}

type Persisted = Pick<WatchedContractsState, 'ids' | 'grading'>;

function isId(x: unknown): x is string {
  return typeof x === 'string' && x !== '';
}

/** Repairs a stored blob: ids kept only as non-empty strings, grading only as
 *  a plain object. Shared by migrate and merge, since persist() calls migrate
 *  only when the stored version differs and a hand-edited v3 blob skips it. */
export function sanitizePersisted(persisted: unknown): Persisted {
  const p = (persisted ?? {}) as { ids?: unknown; grading?: unknown };
  const ids = Array.isArray(p.ids) ? p.ids.filter(isId) : [];
  const g = p.grading;
  const rawGrading = g && typeof g === 'object' && !Array.isArray(g) ? (g as Record<string, unknown>) : {};
  const idSet = new Set(ids);
  const grading: Record<string, ContractGrading> = {};
  for (const [k, v] of Object.entries(rawGrading)) {
    if (idSet.has(k) && isValidGrading(v)) {
      grading[k] = v;
    }
  }
  return { ids, grading };
}

export function migrateWatchedContracts(persisted: unknown, version: number): Persisted {
  const { ids, grading } = sanitizePersisted(persisted);
  // v1/v2 → v3: ids unchanged; stars made before gradings existed have none.
  return { ids, grading: version < 3 ? {} : grading };
}

function withoutKey<T>(rec: Record<string, T>, key: string): Record<string, T> {
  if (!(key in rec)) return rec;
  const next = { ...rec };
  delete next[key];
  return next;
}

function sameIds(a: string[], b: string[]): boolean {
  return a.length === b.length && a.every((x, i) => x === b[i]);
}

function sameGrading(a: Record<string, ContractGrading>, b: Record<string, ContractGrading>): boolean {
  const ka = Object.keys(a);
  if (ka.length !== Object.keys(b).length) return false;
  return ka.every((k) => k in b && stableStringify(a[k]) === stableStringify(b[k]));
}

/** One backend row as the upload helper sees it. */
export interface WatchedContractItem {
  contract_id: string;
  grading: ContractGrading | null;
}

/** Parse the raw legacy payload (zustand persist envelope) via migrateWatchedContracts. */
export function parseLegacyWatchedContracts(raw: string): LegacyParseResult<WatchedContractItem> {
  const env = JSON.parse(raw) as { state?: unknown; version?: unknown } | null;
  if (env === null || typeof env !== 'object' || typeof env.version !== 'number' || env.state === null || typeof env.state !== 'object') {
    throw new Error('malformed legacy watched contracts');
  }
  if (env.version > LEGACY_SCHEMA_VERSION) return { items: [], unrepresentable: true };
  if (!Array.isArray((env.state as { ids?: unknown }).ids)) throw new Error('malformed legacy watched contracts');
  const { ids, grading } = migrateWatchedContracts(env.state, env.version);
  return { items: [...new Set(ids)].map((id) => ({ contract_id: id, grading: grading[id] ?? null })) };
}

async function fetchBackendItems(): Promise<WatchedContractItem[]> {
  const rows = await api.getWatchedContractsDetail();
  if (!Array.isArray(rows)) throw new Error('bad /detail');
  const out: WatchedContractItem[] = [];
  const seen = new Set<string>();
  for (const r of rows) {
    if (!isId(r?.contract_id) || seen.has(r.contract_id)) continue;
    seen.add(r.contract_id);
    out.push({ contract_id: r.contract_id, grading: r.grading != null ? r.grading : null });
  }
  return out;
}

// Writes in flight; a read that raced with one is not applied (the next sync is).
let pendingWrites = 0;

export const useWatchedContractsStore = create<WatchedContractsState>()((set, get) => {
  // Revert only this id, leaving any other concurrent change intact.
  const restore = (id: string, had: boolean, idx: number, prevGrading: ContractGrading | undefined) => {
    const ids = get().ids.filter((x) => x !== id);
    if (had) ids.splice(Math.min(idx, ids.length), 0, id);
    const grading = withoutKey(get().grading, id);
    set({ ids, grading: had && prevGrading !== undefined ? { ...grading, [id]: prevGrading } : grading, error: true });
  };

  return {
    ids: [],
    grading: {},
    loaded: false,
    error: false,
    add: async (id, grading) => {
      if (!id) return false;
      const idx = get().ids.indexOf(id);
      const had = idx >= 0;
      const prevGrading = get().grading[id];
      set({
        ids: had ? get().ids : [...get().ids, id],
        grading: grading !== undefined ? { ...get().grading, [id]: grading } : get().grading,
      });
      pendingWrites++;
      try {
        try {
          await api.addWatchedContract(id, grading);
        } catch (err) {
          if (grading === undefined || statusOf(err) !== 422) throw err;
          // The server refused the grading: keep the star, honestly YAML-graded.
          // Explicit null also clears any stale server grading.
          console.warn('watchedContractsStore: grading refused, starring without it', err);
          // Unstarred while the POST was in flight: a retry could resurrect the row.
          if (!get().ids.includes(id)) return false;
          await api.addWatchedContract(id, null);
          set({ grading: withoutKey(get().grading, id) });
        }
        set({ error: false });
        return true;
      } catch {
        restore(id, had, idx, prevGrading);
        return false;
      } finally {
        pendingWrites--;
      }
    },
    remove: async (id) => {
      const idx = get().ids.indexOf(id);
      if (idx < 0) return true;
      const prevGrading = get().grading[id];
      set({ ids: get().ids.filter((x) => x !== id), grading: withoutKey(get().grading, id) });
      pendingWrites++;
      try {
        await api.removeWatchedContract(id);
        set({ error: false });
        return true;
      } catch {
        restore(id, true, idx, prevGrading);
        return false;
      } finally {
        pendingWrites--;
      }
    },
    clearGrading: (id) => {
      const map = get().grading;
      const next = withoutKey(map, id);
      if (next !== map) set({ grading: next });
    },
    isWatched: (id) => get().ids.includes(id),
    syncFromBackend: async () => {
      try {
        await migrateLegacyIfBackendEmpty<WatchedContractItem>({
          key: WATCHED_CONTRACTS_STORAGE_KEY,
          parse: parseLegacyWatchedContracts,
          fetchBackend: fetchBackendItems,
          keyOf: (i) => i.contract_id,
          upload: async (items) => {
            // Only contracts missing on the backend reach here, so a grading
            // sent now can never overwrite a newer backend grading.
            for (const i of items) {
              if (i.grading !== null) await api.addWatchedContract(i.contract_id, i.grading);
              else await api.addWatchedContract(i.contract_id);
            }
          },
        });
      } catch {
        // migration never blocks the read; the local copy stays for the next load
      }
      try {
        const items = await fetchBackendItems();
        if (pendingWrites > 0) return;
        const ids = items.map((i) => i.contract_id);
        const grading: Record<string, ContractGrading> = {};
        for (const i of items) if (i.grading !== null) grading[i.contract_id] = i.grading;
        const cur = get();
        // A no-op sync keeps the references: the Watchlist refetches on a new one.
        set({
          ids: sameIds(cur.ids, ids) ? cur.ids : ids,
          grading: sameGrading(cur.grading, grading) ? cur.grading : grading,
          loaded: true,
          error: false,
        });
      } catch {
        set({ error: true }); // keep the last successfully loaded state
      }
    },
  };
});
