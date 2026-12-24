import type { Drawing, DrawingPoint } from '@/types/overlays';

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

export function samePoints(a: readonly DrawingPoint[], b: readonly DrawingPoint[]): boolean {
  return a.length === b.length && a.every((p, i) => p.time === b[i].time && p.price === b[i].price);
}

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

type Direction = 'undo' | 'redo';

/**
 * The part of `entry` that may be replayed while some drawings are locked: a locked
 * drawing is never moved, resized or removed. `null`: the whole entry is skipped.
 * An update that is not itself a lock change keeps the drawing's current lock.
 */
export function applicableEntry(
  entry: HistoryEntry, direction: Direction, drawings: readonly Drawing[],
): HistoryEntry | null {
  const find = (id: string) => drawings.find((d) => d.id === id);
  if (entry.kind === 'create' || entry.kind === 'delete') {
    return find(entry.drawing.id)?.locked ? null : entry;
  }
  if (entry.kind === 'clear') {
    const unlocked = entry.drawings.filter((d) => !find(d.id)?.locked);
    return unlocked.length > 0 ? { kind: 'clear', drawings: unlocked } : null;
  }
  const { before, after } = entry;
  const target = direction === 'undo' ? before : after;
  const current = find(target.id);
  if (current?.locked && !samePoints(current.points, target.points)) return null;
  const changesLock = !!before.locked !== !!after.locked;
  const locked = changesLock ? !!target.locked : !!current?.locked;
  return direction === 'undo'
    ? { kind: 'update', before: { ...before, locked }, after }
    : { kind: 'update', before, after: { ...after, locked } };
}

/**
 * Undoes or redoes the next entry that locks allow. Skipped entries are dropped
 * from the history: replaying one from the other side could move the drawing, or
 * add it a second time.
 */
export function stepHistory(
  state: HistoryState, direction: Direction, drawings: readonly Drawing[],
): { state: HistoryState; entry: HistoryEntry | null } {
  let current = state;
  for (;;) {
    const step = direction === 'undo' ? undoHistory(current) : redoHistory(current);
    if (!step.entry) return { state: current, entry: null };
    const entry = applicableEntry(step.entry, direction, drawings);
    if (entry) return { state: step.state, entry };
    current = direction === 'undo'
      ? { past: step.state.past, future: current.future }
      : { past: current.past, future: step.state.future };
  }
}
