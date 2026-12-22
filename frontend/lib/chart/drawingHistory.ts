import type { Drawing } from '@/types/overlays';

export const MAX_HISTORY = 50;

export type HistoryEntry =
  | { kind: 'create'; drawing: Drawing }
  | { kind: 'delete'; drawing: Drawing }
  | { kind: 'update'; before: Drawing; after: Drawing }
  | { kind: 'clear'; drawings: Drawing[] };

export interface HistoryState {
  past: HistoryEntry[];
  future: HistoryEntry[];
}

export const EMPTY_HISTORY: HistoryState = { past: [], future: [] };

export function pushHistory(state: HistoryState, entry: HistoryEntry): HistoryState {
  const nextPast = [...state.past, entry];
  const trimmedPast = nextPast.length > MAX_HISTORY
    ? nextPast.slice(nextPast.length - MAX_HISTORY)
    : nextPast;
  return { past: trimmedPast, future: [] };
}

export function undoHistory(state: HistoryState): { state: HistoryState; entry: HistoryEntry | null } {
  if (state.past.length === 0) return { state, entry: null };
  const entry = state.past[state.past.length - 1];
  return {
    state: {
      past: state.past.slice(0, -1),
      future: [entry, ...state.future],
    },
    entry,
  };
}

export function redoHistory(state: HistoryState): { state: HistoryState; entry: HistoryEntry | null } {
  if (state.future.length === 0) return { state, entry: null };
  const [entry, ...restFuture] = state.future;
  return {
    state: {
      past: [...state.past, entry],
      future: restFuture,
    },
    entry,
  };
}
