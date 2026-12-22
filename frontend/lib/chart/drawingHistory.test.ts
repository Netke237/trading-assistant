import {
  EMPTY_HISTORY,
  MAX_HISTORY,
  pushHistory,
  redoHistory,
  undoHistory,
} from './drawingHistory';
import type { Drawing } from '@/types/overlays';

function makeDrawing(id: string, price = 100, color = '#ffffff'): Drawing {
  return {
    id,
    symbol: 'SPY',
    interval: '1D',
    kind: 'trendline',
    points: [
      { time: 1000, price },
      { time: 2000, price: price + 10 },
    ],
    color,
    width: 1,
    createdAt: '2026-12-20T00:00:00Z',
  };
}

describe('drawingHistory', () => {
  it('supports push, undo, and redo for create, delete, update, and clear entries', () => {
    const d1 = makeDrawing('d1', 100);
    const d1After = makeDrawing('d1', 120, '#ff0000');
    const d2 = makeDrawing('d2', 200);

    let state = EMPTY_HISTORY;
    state = pushHistory(state, { kind: 'create', drawing: d1 });
    state = pushHistory(state, { kind: 'update', before: d1, after: d1After });
    state = pushHistory(state, { kind: 'delete', drawing: d2 });
    state = pushHistory(state, { kind: 'clear', drawings: [d1After] });
    expect(state.past).toHaveLength(4);
    expect(state.future).toHaveLength(0);

    const u1 = undoHistory(state);
    expect(u1.entry).toEqual({ kind: 'clear', drawings: [d1After] });
    const u2 = undoHistory(u1.state);
    expect(u2.entry).toEqual({ kind: 'delete', drawing: d2 });
    const u3 = undoHistory(u2.state);
    expect(u3.entry).toEqual({ kind: 'update', before: d1, after: d1After });
    const u4 = undoHistory(u3.state);
    expect(u4.entry).toEqual({ kind: 'create', drawing: d1 });
    expect(undoHistory(u4.state).entry).toBeNull();

    const r1 = redoHistory(u4.state);
    expect(r1.entry).toEqual({ kind: 'create', drawing: d1 });
    const r2 = redoHistory(r1.state);
    expect(r2.entry).toEqual({ kind: 'update', before: d1, after: d1After });
    expect(redoHistory(r2.state).entry).toEqual({ kind: 'delete', drawing: d2 });
  });

  it('clears the redo stack whenever a new entry is pushed', () => {
    const d1 = makeDrawing('d1');
    const d2 = makeDrawing('d2');
    let state = pushHistory(EMPTY_HISTORY, { kind: 'create', drawing: d1 });
    state = undoHistory(state).state;
    expect(state.future).toHaveLength(1);

    state = pushHistory(state, { kind: 'create', drawing: d2 });
    expect(state.future).toHaveLength(0);
    expect(redoHistory(state).entry).toBeNull();
  });

  it('caps past entries at MAX_HISTORY (50) and evicts the oldest entries', () => {
    expect(MAX_HISTORY).toBe(50);
    let state = EMPTY_HISTORY;
    for (let i = 0; i < 65; i += 1) {
      state = pushHistory(state, { kind: 'create', drawing: makeDrawing(`d-${i}`) });
    }
    expect(state.past).toHaveLength(50);
    expect((state.past[0] as { kind: 'create'; drawing: Drawing }).drawing.id).toBe('d-15');
    expect((state.past[49] as { kind: 'create'; drawing: Drawing }).drawing.id).toBe('d-64');
  });

  it('returns null entry safely on empty undo/redo', () => {
    expect(undoHistory(EMPTY_HISTORY)).toEqual({ state: EMPTY_HISTORY, entry: null });
    expect(redoHistory(EMPTY_HISTORY)).toEqual({ state: EMPTY_HISTORY, entry: null });
  });
});
