import { create } from 'zustand';
import { persist, createJSONStorage } from 'zustand/middleware';
import type { Drawing } from '@/types/overlays';
import { getApiBase } from '@/lib/apiBase';

async function pushDrawingToAPI(drawing: Drawing): Promise<void> {
  try {
    await fetch(`${getApiBase()}/chart/drawings`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      // Always sent: the backend keeps its stored lock when it is missing.
      body: JSON.stringify({ ...drawing, locked: drawing.locked === true }),
    });
  } catch { /* fire-and-forget */ }
}

async function deleteDrawingFromAPI(id: string): Promise<void> {
  try {
    await fetch(`${getApiBase()}/chart/drawings/${encodeURIComponent(id)}`, { method: 'DELETE' });
  } catch { /* fire-and-forget */ }
}

type ServerDrawing = Omit<Drawing, 'createdAt'> & {
  createdAt?: string;
  created_at?: string;
};

function normalizeServerDrawing(raw: ServerDrawing): Drawing {
  const { created_at, createdAt, ...rest } = raw;
  return {
    ...rest,
    createdAt: createdAt ?? created_at ?? '',
  };
}

// Per-drawing mutation serialization and sequence tracking (R1-F3, R2-F2, R3-F2).
// Ensures a DELETE followed by a POST for the same id never reorders on the wire,
// and lets syncFromBackend avoid overwriting/resurrecting locally mutated ids.
const pendingById = new Map<string, Promise<void>>();
const mutationSeqById = new Map<string, number>();

function enqueueMutation(id: string, fn: () => Promise<void>): void {
  mutationSeqById.set(id, (mutationSeqById.get(id) ?? 0) + 1);
  const prev = pendingById.get(id);
  let tail: Promise<void>;
  if (!prev) {
    // Start immediately when idle for this id so the request fires synchronously
    // (preserving single-await callers like apiBase.test.ts) while still
    // tracking it in pendingById for subsequent mutations and syncFromBackend.
    try {
      tail = Promise.resolve(fn()).catch(() => {});
    } catch {
      tail = Promise.resolve();
    }
  } else {
    tail = prev.catch(() => {}).then(fn).catch(() => {});
  }
  pendingById.set(id, tail);
  void tail.finally(() => {
    if (pendingById.get(id) === tail) pendingById.delete(id);
  });
}

export interface UpdateDrawingOptions {
  persist?: boolean;
}

interface DrawingStoreState {
  drawings: Drawing[];
  addDrawing: (d: Drawing) => void;
  removeDrawing: (id: string) => void;
  clearForSymbol: (symbol: string) => void;
  updateDrawing: (id: string, patch: Partial<Drawing>, opts?: UpdateDrawingOptions) => void;
  syncFromBackend: (symbol: string) => Promise<void>;
}

export function migrateDrawings(persistedState: unknown, version: number): DrawingStoreState {
  const prev = (persistedState as Partial<DrawingStoreState> | null) ?? {};
  // v2 added `locked`; every drawing saved before it is unlocked.
  if (version < 2 && Array.isArray(prev.drawings)) {
    return { ...prev, drawings: prev.drawings.map((d) => ({ ...d, locked: false })) } as DrawingStoreState;
  }
  return prev as DrawingStoreState;
}

export const useDrawingStore = create<DrawingStoreState>()(
  persist(
    (set, get) => ({
      drawings: [],

      addDrawing: (d) => {
        set((s) => ({ drawings: [...s.drawings, d] }));
        enqueueMutation(d.id, () => pushDrawingToAPI(d));
      },

      removeDrawing: (id) => {
        set((s) => ({ drawings: s.drawings.filter((d) => d.id !== id) }));
        enqueueMutation(id, () => deleteDrawingFromAPI(id));
      },

      clearForSymbol: (symbol) => {
        // Locked drawings are kept.
        const toDelete = get().drawings.filter((d) => d.symbol === symbol && !d.locked);
        const ids = new Set(toDelete.map((d) => d.id));
        set((s) => ({ drawings: s.drawings.filter((d) => !ids.has(d.id)) }));
        toDelete.forEach((d) => enqueueMutation(d.id, () => deleteDrawingFromAPI(d.id)));
      },

      updateDrawing: (id, patch, opts) => {
        set((s) => ({
          drawings: s.drawings.map((d) => (d.id === id ? { ...d, ...patch } : d)),
        }));
        if (opts?.persist === false) return;
        const d = get().drawings.find((x) => x.id === id);
        if (d) enqueueMutation(id, () => pushDrawingToAPI(d));
      },

      syncFromBackend: async (symbol) => {
        try {
          await Promise.allSettled([...pendingById.values()]);
          const inFlightBeforeGet = new Set(pendingById.keys());
          const seqBeforeGet = new Map(mutationSeqById);

          const res = await fetch(
            `${getApiBase()}/chart/drawings?symbol=${encodeURIComponent(symbol)}`,
          );
          if (!res.ok) return;
          const rawDrawings: ServerDrawing[] = await res.json();
          const serverDrawings = rawDrawings.map(normalizeServerDrawing);
          const localDrawings = get().drawings;

          const isLocallyMutated = (id: string) =>
            inFlightBeforeGet.has(id) ||
            (mutationSeqById.get(id) ?? 0) !== (seqBeforeGet.get(id) ?? 0);

          // Replace all drawings for this symbol (every interval) with the server set,
          // preserving drawings for other symbols and any locally mutated ids.
          const otherDrawings = localDrawings.filter((d) => d.symbol !== symbol);
          const localForScope = localDrawings.filter((d) => d.symbol === symbol);
          const localById = new Map(localForScope.map((d) => [d.id, d]));

          const mergedServer: Drawing[] = [];
          const serverIds = new Set<string>();
          for (const sd of serverDrawings) {
            serverIds.add(sd.id);
            if (isLocallyMutated(sd.id)) {
              const local = localById.get(sd.id);
              if (local) mergedServer.push(local);
            } else {
              mergedServer.push(sd);
            }
          }

          const localOnly = localForScope.filter((d) => !serverIds.has(d.id));

          set({ drawings: [...otherDrawings, ...mergedServer, ...localOnly] });
        } catch { /* fire-and-forget */ }
      },
    }),
    {
      name: 'bamendjou:drawings',
      storage: createJSONStorage(() => {
        if (typeof window === 'undefined') return undefined as unknown as Storage;
        return localStorage;
      }),
      skipHydration: true,
      partialize: (state) => ({ drawings: state.drawings }),
      version: 2,
      migrate: migrateDrawings,
    },
  ),
);
