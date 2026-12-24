'use client';

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type Dispatch,
  type SetStateAction,
} from 'react';
import type { IChartApi, ISeriesApi, MouseEventParams, Time } from 'lightweight-charts';
import type { DrawingTool } from '@/components/organisms/DrawingToolbar';
import { PreviewPrimitive } from '@/lib/chartPrimitives/PreviewPrimitive';
import { useDrawingStore } from '@/lib/drawingStore';
import { useDrawingPrefsStore } from '@/lib/drawingPrefsStore';
import { hitTestDrawing } from '@/lib/chart/hitTest';
import { buildChartTimeMapper, storedTimeFor, timeToLogical } from '@/lib/chart/futureTime';
import { channelFromClicks, channelWidthPoints } from '@/lib/chart/channel';
import {
  buildDuplicateDrawing,
  isSavableDrawing,
  shiftDrawingPointsByLogicalDelta,
  updateDrawingHandlePoint,
  type DrawingHandle,
} from '@/lib/chart/drawingGeometry';
import {
  EMPTY_HISTORY,
  pushHistory,
  samePoints,
  stepHistory,
  type HistoryEntry,
  type HistoryState,
} from '@/lib/chart/drawingHistory';
import { measureLabel as buildMeasureLabel, type MeasureLabel } from '@/lib/chart/measure';
import type { Interval } from '@/lib/chartStore';
import type { Drawing, DrawingPoint } from '@/types/overlays';

export interface ToolPopoverRequest {
  kind: 'alert' | 'buy';
  price: number;
  time: number;
}

export interface TextDraft {
  time: number;
  price: number;
  editId?: string;
}

export interface UseChartDrawingsArgs {
  chartApi: IChartApi | null;
  mainSeries: ISeriesApi<'Candlestick'> | null;
  symbol: string;
  interval: Interval;
  candleTimes: readonly number[];
  onToolPopover: (popover: ToolPopoverRequest) => void;
}

export interface UseChartDrawingsResult {
  drawingTool: DrawingTool;
  setDrawingTool: Dispatch<SetStateAction<DrawingTool>>;
  drawingColor: string;
  setDrawingColor: Dispatch<SetStateAction<string>>;
  textDraft: TextDraft | null;
  textDraftInitial: string | undefined;
  saveTextDraft: (text: string) => void;
  cancelTextDraft: () => void;
  /** Asks for confirmation; nothing is removed until `confirmClearDrawings`. */
  clearDrawings: () => void;
  /** Set while the Clear all confirmation is open. */
  clearConfirm: { count: number; kept: number; symbol: string; title: string } | null;
  confirmClearDrawings: () => void;
  cancelClearDrawings: () => void;
  /** Hides every drawing of the current stock; not saved, and reset on a stock switch. */
  drawingsHidden: boolean;
  toggleDrawingsHidden: () => void;
  filteredDrawings: Drawing[];
  selectedId: string | null;
  selectedDrawing: Drawing | null;
  updateSelectedDrawing: (patch: Partial<Drawing>) => void;
  editSelectedText: () => void;
  duplicateSelectedDrawing: () => void;
  deleteSelectedDrawing: () => void;
  toX: (time: number, drawnOn?: Interval) => number | null;
  /** The two label lines of a measure drawing on the viewed interval. */
  measureLabel: (drawing: Drawing) => MeasureLabel | null;
}

interface EmptyClickState {
  pointerId: number;
  startX: number;
  startY: number;
  wasDrag: boolean;
  /** A locked drawing under the pointer: a click selects it, a drag pans. */
  lockedId: string | null;
}

interface DragState {
  id: string;
  pointerId: number;
  handle: DrawingHandle;
  startDrawing: Drawing;
  startX: number;
  startY: number;
  lastValidPoints: DrawingPoint[] | null;
}

const DRAWING_PLACEMENT_TOOLS = new Set<DrawingTool>([
  'trendline',
  'hline',
  'rect',
  'arrow',
  'arrow_up',
  'arrow_down',
  'circle',
  'path',
  'text',
  'measure',
  'fib',
  'channel',
]);

const DRAWING_RIGHT_OFFSET = 20;

// Every other tool places or erases drawings, so picking it shows hidden drawings first.
const TOOLS_KEEPING_HIDDEN = new Set<DrawingTool>(['cursor', 'alert', 'buy', 'zoom']);

// Volume, RSI and other sub-panes have their own y axis: only a point in the price
// pane (always pane 0, at the top) can be read as a price.
const PRICE_PANE = 0;
const isInSubPane = (param: MouseEventParams<Time>): boolean =>
  param.paneIndex != null && param.paneIndex !== PRICE_PANE;

const rid = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 6);

function cloneDrawing(d: Drawing): Drawing {
  return { ...d, points: d.points.map((p) => ({ ...p })) };
}

function clearTitle(count: number, kept: number, symbol: string): string {
  const noun = (n: number) => (n === 1 ? 'drawing' : 'drawings');
  if (kept === 0) return `Remove all ${count} ${noun(count)} on ${symbol}, on every interval?`;
  return `Remove ${count} ${noun(count)} on ${symbol}, on every interval? ` +
    `${kept} locked ${noun(kept)} ${kept === 1 ? 'is' : 'are'} kept.`;
}

function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target.isContentEditable;
}

export function useChartDrawings({
  chartApi,
  mainSeries,
  symbol,
  interval,
  candleTimes,
  onToolPopover,
}: UseChartDrawingsArgs): UseChartDrawingsResult {
  const [drawingTool, setToolState] = useState<DrawingTool>('cursor');
  const [drawingColor, setDrawingColor] = useState('#dddddd');
  const drawingColorRef = useRef('#dddddd');
  useEffect(() => { drawingColorRef.current = drawingColor; }, [drawingColor]);

  const [textDraft, setTextDraft] = useState<TextDraft | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [clearSymbol, setClearSymbol] = useState<string | null>(null);
  const [hiddenSymbol, setHiddenSymbol] = useState<string | null>(null);
  const drawingsHidden = hiddenSymbol === symbol;
  const drawingsHiddenRef = useRef(drawingsHidden);
  drawingsHiddenRef.current = drawingsHidden;

  const previewRef = useRef<PreviewPrimitive | null>(null);
  const pendingPtsRef = useRef<DrawingPoint[]>([]);
  const dragRef = useRef<DragState | null>(null);
  const emptyClickRef = useRef<EmptyClickState | null>(null);
  const historyRef = useRef<HistoryState>(EMPTY_HISTORY);
  const textDraftRef = useRef<TextDraft | null>(null);
  textDraftRef.current = textDraft;
  const selectedIdRef = useRef<string | null>(null);
  selectedIdRef.current = selectedId;
  const drawingToolRef = useRef<DrawingTool>(drawingTool);
  drawingToolRef.current = drawingTool;
  const showDrawings = useCallback(() => setHiddenSymbol(null), []);

  const setDrawingTool = useCallback((next: SetStateAction<DrawingTool>) => {
    const tool = typeof next === 'function' ? next(drawingToolRef.current) : next;
    if (!TOOLS_KEEPING_HIDDEN.has(tool)) showDrawings();
    setToolState(tool);
  }, [showDrawings]);

  const toggleDrawingsHidden = useCallback(() => {
    const hide = !drawingsHiddenRef.current;
    setHiddenSymbol(hide ? symbol : null);
    if (!hide) return;
    // Nothing may be edited or created blind: drop the selection, the text draft and
    // any points waiting to become a drawing.
    setSelectedId(null);
    setTextDraft(null);
    pendingPtsRef.current = [];
    previewRef.current?.setState({ kind: null, origin: null, cursor: null });
  }, [symbol]);

  // What pointer handlers may hit: nothing while drawings are hidden.
  const hittableDrawings = useCallback(
    (): Drawing[] => drawingsHiddenRef.current
      ? []
      : useDrawingStore.getState().drawings.filter((d) => d.symbol === symbol),
    [symbol],
  );
  // Tracks whether the last pointer-down resulted in a drag (pointer moved > 4px).
  // Used to distinguish drag moves from single-click selection.
  const wasDragRef = useRef(false);

  // Updated synchronously during render so path cleanup can compare activeKeyRef.current
  // against capturedKey and skip pushing undo history on symbol/interval switches (R1-F4).
  const activeKeyRef = useRef(`${symbol}:${interval}`);
  activeKeyRef.current = `${symbol}:${interval}`;

  const candleTimesRef = useRef<readonly number[]>(candleTimes);
  candleTimesRef.current = candleTimes;
  const intervalRef = useRef<Interval>(interval);
  intervalRef.current = interval;
  const chartApiRef = useRef<IChartApi | null>(chartApi);
  chartApiRef.current = chartApi;

  const savedRightOffsetRef = useRef<number | null>(null);

  const getMapper = useCallback(() => {
    const chart = chartApiRef.current;
    if (!chart) return null;
    return buildChartTimeMapper(chart.timeScale(), candleTimesRef.current, intervalRef.current);
  }, []);

  // Referentially stable so DrawingOverlays does not detach/re-attach primitives on every live tick.
  const drawingToX = useCallback(
    (time: number, drawnOn?: Interval): number | null => getMapper()?.toX(time, drawnOn) ?? null,
    [getMapper],
  );
  const measureLabel = useCallback(
    (d: Drawing): MeasureLabel | null =>
      buildMeasureLabel(d.points, candleTimesRef.current, intervalRef.current, d.interval),
    [],
  );
  // Whether two stored times of one drawing sit on the same candle of this view.
  const sameCandle = useCallback((a: number, b: number, drawnOn: Interval): boolean => {
    const logical = (t: number) => timeToLogical(t, candleTimesRef.current, intervalRef.current, drawnOn);
    return logical(a) === logical(b);
  }, []);
  const hitTest = useCallback(
    (d: Drawing, x: number, y: number, toY: (price: number) => number | null, tol: number) =>
      hitTestDrawing(d, x, y, (t) => drawingToX(t, d.interval), toY, tol, useDrawingPrefsStore.getState()),
    [drawingToX],
  );

  const drawings = useDrawingStore((s) => s.drawings);
  const removeDrawing = useDrawingStore((s) => s.removeDrawing);
  // Every write of a drawing goes through these two: what the backend would reject
  // is refused. Only putting back a drag's start points skips the check.
  const addDrawing = useCallback((d: Drawing): boolean => {
    if (!isSavableDrawing(d)) return false;
    useDrawingStore.getState().addDrawing(d);
    return true;
  }, []);
  const updateDrawing = useCallback(
    (id: string, patch: Partial<Drawing>, opts?: { persist?: boolean }): boolean => {
      const store = useDrawingStore.getState();
      const current = store.drawings.find((d) => d.id === id);
      if (!current || !isSavableDrawing({ ...current, ...patch })) return false;
      store.updateDrawing(id, patch, opts);
      return true;
    },
    [],
  );
  const restorePoints = useCallback((start: Drawing) => {
    useDrawingStore.getState().updateDrawing(start.id, { points: start.points }, { persist: false });
  }, []);
  const clearForSymbol = useDrawingStore((s) => s.clearForSymbol);

  const updateDrawingRef = useRef(updateDrawing);
  useEffect(() => { updateDrawingRef.current = updateDrawing; }, [updateDrawing]);
  const addDrawingRef = useRef(addDrawing);
  useEffect(() => { addDrawingRef.current = addDrawing; }, [addDrawing]);
  const removeDrawingRef = useRef(removeDrawing);
  useEffect(() => { removeDrawingRef.current = removeDrawing; }, [removeDrawing]);

  const recordHistory = useCallback((entry: HistoryEntry) => {
    historyRef.current = pushHistory(historyRef.current, entry);
  }, []);

  const replayUndo = useCallback(() => {
    showDrawings();
    const { state, entry } = stepHistory(historyRef.current, 'undo', useDrawingStore.getState().drawings);
    historyRef.current = state;
    if (!entry) return;
    if (entry.kind === 'create') {
      removeDrawingRef.current(entry.drawing.id);
      setSelectedId((prev) => (prev === entry.drawing.id ? null : prev));
    } else if (entry.kind === 'delete') {
      addDrawingRef.current(cloneDrawing(entry.drawing));
    } else if (entry.kind === 'clear') {
      for (const d of entry.drawings) {
        addDrawingRef.current(cloneDrawing(d));
      }
    } else if (entry.kind === 'update') {
      // A drawing without `text` must clear the text the edit added.
      updateDrawingRef.current(entry.before.id, { text: undefined, ...cloneDrawing(entry.before) });
    }
  }, [showDrawings]);

  const replayRedo = useCallback(() => {
    showDrawings();
    const { state, entry } = stepHistory(historyRef.current, 'redo', useDrawingStore.getState().drawings);
    historyRef.current = state;
    if (!entry) return;
    if (entry.kind === 'create') {
      addDrawingRef.current(cloneDrawing(entry.drawing));
    } else if (entry.kind === 'delete') {
      removeDrawingRef.current(entry.drawing.id);
      setSelectedId((prev) => (prev === entry.drawing.id ? null : prev));
    } else if (entry.kind === 'clear') {
      const ids = new Set(entry.drawings.map((d) => d.id));
      for (const d of entry.drawings) {
        removeDrawingRef.current(d.id);
      }
      setSelectedId((prev) => (prev != null && ids.has(prev) ? null : prev));
    } else if (entry.kind === 'update') {
      updateDrawingRef.current(entry.after.id, cloneDrawing(entry.after));
    }
  }, [showDrawings]);

  const onToolPopoverRef = useRef(onToolPopover);
  useEffect(() => { onToolPopoverRef.current = onToolPopover; }, [onToolPopover]);

  // Keyed on mainSeries identity — re-attaches correctly when chart type switches
  // (Candlestick → Line/Bar creates a new series object and fires onSeriesReady again).
  useEffect(() => {
    if (!mainSeries) return;
    const prim = new PreviewPrimitive();
    mainSeries.attachPrimitive(prim);
    previewRef.current = prim;
    return () => {
      try { mainSeries.detachPrimitive(prim); } catch { /* ignore */ }
      previewRef.current = null;
    };
  }, [mainSeries]);

  // Sync drawings from backend when the symbol changes (they are shared across intervals).
  useEffect(() => {
    useDrawingStore.getState().syncFromBackend(symbol);
    setClearSymbol(null);
    setHiddenSymbol(null);
  }, [symbol]);

  // Clear selection when leaving cursor mode or switching symbol/interval.
  useEffect(() => {
    if (drawingTool !== 'cursor') {
      setSelectedId(null);
    }
  }, [drawingTool]);

  useEffect(() => {
    setSelectedId(null);
    historyRef.current = EMPTY_HISTORY;
  }, [symbol, interval]);

  // Global keyboard shortcuts for Delete/Backspace, Undo/Redo, and Escape (D7).
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (textDraftRef.current != null || isEditableTarget(e.target)) return;

      const key = e.key.toLowerCase();
      const mod = e.ctrlKey || e.metaKey;

      if (key === 'escape') {
        if (drawingToolRef.current === 'path' && pendingPtsRef.current.length > 0) {
          pendingPtsRef.current = [];
          previewRef.current?.setState({ kind: null, origin: null, cursor: null });
          return;
        }
        setSelectedId(null);
        return;
      }

      if ((e.key === 'Delete' || e.key === 'Backspace') && selectedIdRef.current != null) {
        const id = selectedIdRef.current;
        const target = useDrawingStore.getState().drawings.find((d) => d.id === id);
        if (target) {
          e.preventDefault();
          if (target.locked) return;
          removeDrawingRef.current(id);
          recordHistory({ kind: 'delete', drawing: cloneDrawing(target) });
          setSelectedId(null);
        }
        return;
      }

      if (mod && !e.shiftKey && key === 'z') {
        e.preventDefault();
        replayUndo();
        return;
      }

      if ((mod && e.shiftKey && key === 'z') || (e.ctrlKey && key === 'y')) {
        e.preventDefault();
        replayRedo();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [recordHistory, replayUndo, replayRedo]);

  // Add right-edge breathing room while a drawing placement tool or selected shape needs it (#892 item 6).
  // Never touches fixRightEdge.
  const needsRightSpace = DRAWING_PLACEMENT_TOOLS.has(drawingTool) || selectedId != null;
  useEffect(() => {
    const chart = chartApi;
    if (!chart) return;

    if (needsRightSpace) {
      if (savedRightOffsetRef.current == null) {
        try {
          const ts = chart.timeScale();
          savedRightOffsetRef.current = ts.options().rightOffset ?? 0;
          ts.applyOptions({ rightOffset: DRAWING_RIGHT_OFFSET });
        } catch {
          savedRightOffsetRef.current = null;
        }
      }
      return () => {
        if (savedRightOffsetRef.current != null) {
          const restore = savedRightOffsetRef.current;
          savedRightOffsetRef.current = null;
          try {
            chart.timeScale().applyOptions({ rightOffset: restore });
          } catch { /* chart may be disposed */ }
        }
      };
    }

    if (savedRightOffsetRef.current != null) {
      const restore = savedRightOffsetRef.current;
      savedRightOffsetRef.current = null;
      try {
        chart.timeScale().applyOptions({ rightOffset: restore });
      } catch { /* chart may be disposed */ }
    }
  }, [chartApi, needsRightSpace]);

  // Drag-to-move drawings (cursor tool only)
  useEffect(() => {
    if (drawingTool !== 'cursor') return;
    const chart = chartApi;
    const series = mainSeries;
    if (!chart || !series) return;
    const el = chart.chartElement();

    const calcUpdatedPoints = (drag: DragState, x: number, y: number): DrawingPoint[] | null => {
      const mapper = getMapper();
      if (!mapper) return null;
      const newPrice = series.coordinateToPrice(y);
      const startPrice0 = series.coordinateToPrice(drag.startY);
      if (
        newPrice == null ||
        startPrice0 == null ||
        !Number.isFinite(newPrice) ||
        !Number.isFinite(startPrice0)
      ) {
        return null;
      }
      const dp = newPrice - startPrice0;
      const { handle, startDrawing } = drag;

      if (handle === 'whole' && startDrawing.kind === 'hline') {
        return updateDrawingHandlePoint(startDrawing, handle, 0, newPrice, dp);
      }

      if (handle === 'whole') {
        const startLogical = chart.timeScale().coordinateToLogical(drag.startX);
        const curLogical = chart.timeScale().coordinateToLogical(x);
        if (
          startLogical == null ||
          curLogical == null ||
          !Number.isFinite(startLogical) ||
          !Number.isFinite(curLogical)
        ) {
          return null;
        }
        const deltaLogical = Math.round(curLogical) - Math.round(startLogical);
        const shifted = shiftDrawingPointsByLogicalDelta(
          startDrawing.points,
          deltaLogical,
          candleTimesRef.current,
          intervalRef.current,
          startDrawing.interval,
        );
        if (!shifted) return null;
        return shifted.map((p) => ({ time: p.time, price: p.price + dp }));
      }

      if (handle === 'width') {
        const logical = chart.timeScale().coordinateToLogical(x);
        if (logical == null) return null;
        return channelWidthPoints(startDrawing, Math.round(logical), newPrice, candleTimesRef.current, intervalRef.current);
      }

      const newTime = mapper.toTime(x);
      if (newTime == null || !Number.isFinite(newTime)) return null;
      const viewByDate = intervalRef.current === '1D' || intervalRef.current === '1W';
      const storedTime = storedTimeFor(newTime, startDrawing.interval, viewByDate ? 'date' : 'moment');
      return updateDrawingHandlePoint(startDrawing, handle, storedTime, newPrice, dp);
    };

    const toY = (p: number): number | null => {
      const coord = series.priceToCoordinate(p);
      return coord ?? null;
    };

    // Decided by the pressed element, not by `y`: `y` counts from the top of the whole
    // chart, and the separator's grab strip overlaps the last pixels of the price pane.
    const isInPricePane = (e: MouseEvent): boolean =>
      chart.panes()[PRICE_PANE]?.getHTMLElement()?.contains(e.target as Node) ?? false;

    // A move that is not saved: the backend would reject it, or it would put both
    // ends of a channel's main line on one candle of this view.
    const isRefused = ({ startDrawing, handle }: DragState, points: DrawingPoint[]): boolean => {
      if (!isSavableDrawing({ ...startDrawing, points })) return true;
      if (startDrawing.kind !== 'channel' || (handle !== 'p0' && handle !== 'p1')) return false;
      return sameCandle(points[0].time, points[1].time, startDrawing.interval);
    };

    let listenersAttached = false;

    const onPointerMove = (e: PointerEvent) => {
      const emptyClick = emptyClickRef.current;
      if (emptyClick != null && e.pointerId === emptyClick.pointerId) {
        const rect = el.getBoundingClientRect();
        const x = e.clientX - rect.left;
        const y = e.clientY - rect.top;
        if (Math.hypot(x - emptyClick.startX, y - emptyClick.startY) > 4) {
          emptyClick.wasDrag = true;
        }
        return;
      }
      const drag = dragRef.current;
      if (drag == null || e.pointerId !== drag.pointerId) return;
      const rect = el.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;
      if (Math.hypot(x - drag.startX, y - drag.startY) > 4) {
        wasDragRef.current = true;
      }
      if (!wasDragRef.current) return;
      const updatedPoints = calcUpdatedPoints(drag, x, y);
      if (!updatedPoints || isRefused(drag, updatedPoints)) return;
      drag.lastValidPoints = updatedPoints;
      updateDrawingRef.current(drag.id, { points: updatedPoints }, { persist: false });
    };

    const detachWindowListeners = () => {
      if (!listenersAttached) return;
      window.removeEventListener('pointermove', onPointerMove);
      window.removeEventListener('pointerup', onPointerUp);
      window.removeEventListener('pointercancel', onPointerCancel);
      listenersAttached = false;
    };

    const attachWindowListeners = () => {
      if (listenersAttached) return;
      window.addEventListener('pointermove', onPointerMove);
      window.addEventListener('pointerup', onPointerUp);
      window.addEventListener('pointercancel', onPointerCancel);
      listenersAttached = true;
    };

    const onPointerUp = (e: PointerEvent) => {
      const emptyClick = emptyClickRef.current;
      if (emptyClick != null && e.pointerId === emptyClick.pointerId) {
        detachWindowListeners();
        emptyClickRef.current = null;
        if (!emptyClick.wasDrag) {
          setSelectedId(emptyClick.lockedId);
        }
        return;
      }
      const drag = dragRef.current;
      if (drag == null || e.pointerId !== drag.pointerId) return;
      detachWindowListeners();
      dragRef.current = null;
      try { chart.applyOptions({ handleScroll: true, handleScale: true }); } catch { /* chart may be destroyed */ }
      if (!wasDragRef.current) {
        setSelectedId(drag.id);
        return;
      }
      const rect = el.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;
      const dropped = calcUpdatedPoints(drag, x, y);
      // A refused drop goes back to the start points.
      const finalPoints = dropped && isRefused(drag, dropped) ? null : dropped ?? drag.lastValidPoints;
      if (finalPoints != null) {
        updateDrawingRef.current(drag.id, { points: finalPoints }, { persist: true });
        if (!samePoints(drag.startDrawing.points, finalPoints)) {
          const before = cloneDrawing(drag.startDrawing);
          const after: Drawing = { ...before, points: finalPoints.map((p) => ({ ...p })) };
          recordHistory({ kind: 'update', before, after });
        }
      } else {
        restorePoints(drag.startDrawing);
      }
    };

    const onPointerCancel = (e: PointerEvent) => {
      const emptyClick = emptyClickRef.current;
      if (emptyClick != null && e.pointerId === emptyClick.pointerId) {
        detachWindowListeners();
        emptyClickRef.current = null;
        return;
      }
      const drag = dragRef.current;
      if (drag == null || e.pointerId !== drag.pointerId) return;
      detachWindowListeners();
      if (wasDragRef.current) {
        restorePoints(drag.startDrawing);
      }
      dragRef.current = null;
      try { chart.applyOptions({ handleScroll: true, handleScale: true }); } catch { /* chart may be destroyed */ }
    };

    const onPointerDown = (e: PointerEvent) => {
      if (e.button !== 0 || dragRef.current != null || emptyClickRef.current != null) return;
      wasDragRef.current = false;
      const rect = el.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;
      const candidates = isInPricePane(e) ? hittableDrawings() : [];
      let hit: Drawing | null = null;
      let hitHandle: DrawingHandle = null;
      for (const d of candidates) {
        const res = hitTest(d, x, y, toY, 8);
        if (res.hit) {
          hit = d;
          hitHandle = res.handle;
          break;
        }
      }
      // A locked drawing never starts a drag: the chart gets the press and pans.
      if (!hit || hit.locked) {
        emptyClickRef.current = {
          lockedId: hit?.id ?? null,
          pointerId: e.pointerId,
          startX: x,
          startY: y,
          wasDrag: false,
        };
        attachWindowListeners();
        return;
      }
      dragRef.current = {
        id: hit.id,
        pointerId: e.pointerId,
        handle: hitHandle,
        startDrawing: { ...hit, points: hit.points.map((p) => ({ ...p })) },
        startX: x,
        startY: y,
        lastValidPoints: null,
      };
      chart.applyOptions({ handleScroll: false, handleScale: false });
      attachWindowListeners();
      e.stopPropagation();
    };

    const onDoubleClick = (e: MouseEvent) => {
      const rect = el.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;
      if (!isInPricePane(e)) return;
      const textDrawings = hittableDrawings().filter((d) => d.kind === 'text');
      const hitText = textDrawings.find((d) => hitTest(d, x, y, toY, 8).hit);
      if (hitText) {
        setSelectedId(hitText.id);
        setTextDraft({ time: hitText.points[0].time, price: hitText.points[0].price, editId: hitText.id });
      }
    };

    el.addEventListener('pointerdown', onPointerDown);
    el.addEventListener('dblclick', onDoubleClick);

    return () => {
      el.removeEventListener('pointerdown', onPointerDown);
      el.removeEventListener('dblclick', onDoubleClick);
      detachWindowListeners();
      emptyClickRef.current = null;
      const activeDrag = dragRef.current;
      if (activeDrag != null && wasDragRef.current) {
        restorePoints(activeDrag.startDrawing);
      }
      dragRef.current = null;
      try { chart.applyOptions({ handleScroll: true, handleScale: true }); } catch { /* chart may be destroyed on unmount */ }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [drawingTool, symbol, interval, chartApi, mainSeries]);

  // Click-to-draw for trendline / hline / rect tools
  useEffect(() => {
    const chart = chartApi;
    const series = mainSeries;
    if (!chart || !series) return;
    if (drawingTool !== 'cursor' && drawingTool !== 'trendline' && drawingTool !== 'hline' && drawingTool !== 'rect' && drawingTool !== 'alert' && drawingTool !== 'buy' && drawingTool !== 'text' && drawingTool !== 'eraser' && drawingTool !== 'arrow' && drawingTool !== 'arrow_up' && drawingTool !== 'arrow_down' && drawingTool !== 'circle' && drawingTool !== 'path' && drawingTool !== 'measure' && drawingTool !== 'fib' && drawingTool !== 'channel') {
      pendingPtsRef.current = [];
      // Clear any leftover preview when switching away from a drawing tool
      previewRef.current?.setState({ kind: null, origin: null, cursor: null });
      return;
    }

    // Clear preview whenever the tool changes (covers switching between trendline/rect/hline)
    previewRef.current?.setState({ kind: null, origin: null, cursor: null });
    pendingPtsRef.current = [];

    const capturedKey = `${symbol}:${interval}`;

    const onClick = (param: MouseEventParams<Time>) => {
      if (!param.point || isInSubPane(param)) return;
      const price = series.coordinateToPrice(param.point.y);
      if (price == null) return;
      if (drawingTool === 'cursor') {
        // Single-click selection and double-click text edit are handled in the pointer/dblclick listeners above.
        return;
      }
      if (drawingTool === 'text') {
        // Clicking an existing text drawing while using the text tool opens the edit popover immediately.
        const toY = (p: number): number | null => mainSeries?.priceToCoordinate(p) ?? null;
        const textDrawings = hittableDrawings().filter(d => d.kind === 'text');
        const hitText = textDrawings.find(d => hitTest(d, param.point!.x, param.point!.y, toY, 8).hit);
        if (hitText) {
          setTextDraft({ time: hitText.points[0].time, price: hitText.points[0].price, editId: hitText.id });
          return;
        }
        // Otherwise fall through to create a new annotation.
      }
      if (drawingTool === 'eraser') {
        const toY = (p: number): number | null => mainSeries?.priceToCoordinate(p) ?? null;
        const hit = hittableDrawings().find(d => hitTest(d, param.point!.x, param.point!.y, toY, 6).hit);
        if (hit && !hit.locked) {
          recordHistory({ kind: 'delete', drawing: cloneDrawing(hit) });
          removeDrawing(hit.id);
          setSelectedId((prev) => (prev === hit.id ? null : prev));
        }
        return;
      }
      if (drawingTool === 'alert') { onToolPopoverRef.current({ kind: 'alert', price, time: Number(param.time ?? 0) }); return; }
      if (drawingTool === 'buy') { onToolPopoverRef.current({ kind: 'buy', price, time: Number(param.time ?? 0) }); return; }
      // The tool may already have been active when drawings were hidden: never draw blind.
      showDrawings();
      const mapper = getMapper();
      const time = mapper?.toTime(param.point.x) ?? null;
      if (time == null || !mapper) return;
      if (drawingTool === 'text') { setTextDraft({ time, price }); return; }
      if (drawingTool === 'arrow_up') {
        const created: Drawing = { id: rid(), symbol, interval, kind: 'arrow_up', points: [{ time, price }], color: drawingColorRef.current, width: 1, createdAt: new Date().toISOString() };
        if (addDrawing(created)) recordHistory({ kind: 'create', drawing: cloneDrawing(created) });
        return;
      }
      if (drawingTool === 'arrow_down') {
        const created: Drawing = { id: rid(), symbol, interval, kind: 'arrow_down', points: [{ time, price }], color: drawingColorRef.current, width: 1, createdAt: new Date().toISOString() };
        if (addDrawing(created)) recordHistory({ kind: 'create', drawing: cloneDrawing(created) });
        return;
      }
      if (drawingTool === 'hline') {
        const created: Drawing = { id: rid(), symbol, interval, kind: 'hline', points: [{ time, price }], color: drawingColorRef.current, width: 1, createdAt: new Date().toISOString() };
        if (addDrawing(created)) recordHistory({ kind: 'create', drawing: cloneDrawing(created) });
        return;
      }
      const snappedOriginX = mapper.toX(time) ?? param.point.x;
      if (drawingTool === 'channel') {
        const pending = pendingPtsRef.current;
        if (pending.length === 0) {
          pending.push({ time, price });
          previewRef.current?.setState({ kind: 'trendline', origin: { x: snappedOriginX, y: param.point.y }, cursor: null });
        } else if (pending.length === 1) {
          // The main line needs two different candles.
          if (sameCandle(pending[0].time, time, interval)) return;
          pending.push({ time, price });
          // Keep the main line on screen until the third click sets the width.
          const origin = previewRef.current?.state.origin ?? null;
          previewRef.current?.setState({ kind: 'trendline', origin, cursor: { x: snappedOriginX, y: param.point.y } });
        } else {
          const points = channelFromClicks(pending[0], pending[1], { time, price }, candleTimesRef.current, interval);
          if (!points) return;
          previewRef.current?.setState({ kind: null, origin: null, cursor: null });
          const created: Drawing = { id: rid(), symbol, interval, kind: 'channel', points, color: drawingColorRef.current, width: 1, createdAt: new Date().toISOString() };
          if (addDrawing(created)) recordHistory({ kind: 'create', drawing: cloneDrawing(created) });
          pendingPtsRef.current = [];
        }
        return;
      }
      pendingPtsRef.current.push({ time, price });
      if (pendingPtsRef.current.length === 1) {
        // First point recorded — show origin marker
        previewRef.current?.setState({
          kind: (drawingTool === 'arrow' || drawingTool === 'trendline' || drawingTool === 'circle')
            ? drawingTool as 'trendline' | 'arrow' | 'circle'
            : drawingTool === 'path'
            ? 'trendline'
            : 'rect',
          origin: { x: snappedOriginX, y: param.point.y },
          cursor: null,
        });
      } else if (pendingPtsRef.current.length === 2) {
        if (drawingTool === 'path') {
          previewRef.current?.setState({
            kind: 'trendline',
            origin: { x: snappedOriginX, y: param.point.y },
            cursor: null,
          });
        } else {
          previewRef.current?.setState({ kind: null, origin: null, cursor: null });
          const kind = drawingTool as 'trendline' | 'rect' | 'arrow' | 'circle' | 'measure' | 'fib';
          const created: Drawing = { id: rid(), symbol, interval, kind, points: [...pendingPtsRef.current], color: drawingColorRef.current, width: 1, createdAt: new Date().toISOString() };
          if (addDrawing(created)) recordHistory({ kind: 'create', drawing: cloneDrawing(created) });
          pendingPtsRef.current = [];
        }
      } else if (pendingPtsRef.current.length > 2 && drawingTool === 'path') {
        previewRef.current?.setState({
          kind: 'trendline',
          origin: { x: snappedOriginX, y: param.point.y },
          cursor: null,
        });
      }
    };
    chart.subscribeClick(onClick);

    // Crosshair subscription — active only while a first point is pending
    const onCrosshair = (param: MouseEventParams<Time>) => {
      if (pendingPtsRef.current.length !== 1) return;
      if (!param.point || isInSubPane(param)) {
        previewRef.current?.setState({
          ...previewRef.current.state,
          cursor: null,
        });
        return;
      }
      const mapper = getMapper();
      const snappedTime = mapper?.toTime(param.point.x) ?? null;
      const snappedX = snappedTime != null && mapper
        ? (mapper.toX(snappedTime) ?? param.point.x)
        : param.point.x;
      previewRef.current?.setState({
        ...previewRef.current.state,
        cursor: { x: snappedX, y: param.point.y },
      });
    };
    chart.subscribeCrosshairMove(onCrosshair);

    return () => {
      chart.unsubscribeClick(onClick);
      chart.unsubscribeCrosshairMove(onCrosshair);
      if (drawingTool === 'path' && pendingPtsRef.current.length >= 2) {
        const created: Drawing = {
          id: rid(), symbol, interval, kind: 'path',
          points: pendingPtsRef.current.map((p) => ({ ...p })),
          color: drawingColorRef.current,
          width: 1,
          createdAt: new Date().toISOString(),
        };
        if (addDrawing(created) && activeKeyRef.current === capturedKey) {
          recordHistory({ kind: 'create', drawing: cloneDrawing(created) });
        }
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [drawingTool, symbol, interval, chartApi, mainSeries]);

  const filteredDrawings = useMemo(
    () => (drawingsHidden ? [] : drawings.filter((d) => d.symbol === symbol)),
    [drawings, symbol, drawingsHidden],
  );

  const selectedDrawing = useMemo(
    () => (selectedId == null ? null : filteredDrawings.find((d) => d.id === selectedId) ?? null),
    [filteredDrawings, selectedId],
  );

  const updateSelectedDrawing = useCallback(
    (patch: Partial<Drawing>) => {
      if (!selectedId) return;
      const existing = useDrawingStore.getState().drawings.find((d) => d.id === selectedId);
      if (!existing) return;
      const changed = (Object.keys(patch) as Array<keyof Drawing>).some((key) => {
        if (key === 'points' && patch.points) {
          return !samePoints(existing.points, patch.points);
        }
        return patch[key] !== existing[key];
      });
      if (!changed) return;
      const before = cloneDrawing(existing);
      const after = cloneDrawing({ ...existing, ...patch });
      if (updateDrawing(selectedId, patch)) recordHistory({ kind: 'update', before, after });
    },
    [selectedId, updateDrawing, recordHistory],
  );

  const editSelectedText = useCallback(() => {
    if (!selectedDrawing || selectedDrawing.kind !== 'text') return;
    setTextDraft({
      time: selectedDrawing.points[0].time,
      price: selectedDrawing.points[0].price,
      editId: selectedDrawing.id,
    });
  }, [selectedDrawing]);

  const duplicateSelectedDrawing = useCallback(() => {
    if (!selectedDrawing) return;
    const dup = buildDuplicateDrawing(
      selectedDrawing,
      candleTimesRef.current,
      intervalRef.current,
      rid(),
    );
    if (!addDrawing(dup)) return;
    recordHistory({ kind: 'create', drawing: cloneDrawing(dup) });
    setSelectedId(dup.id);
  }, [selectedDrawing, addDrawing, recordHistory]);

  const deleteSelectedDrawing = useCallback(() => {
    if (!selectedId) return;
    const existing = useDrawingStore.getState().drawings.find((d) => d.id === selectedId);
    if (existing?.locked) return;
    if (existing) {
      recordHistory({ kind: 'delete', drawing: cloneDrawing(existing) });
    }
    removeDrawing(selectedId);
    setSelectedId(null);
  }, [selectedId, removeDrawing, recordHistory]);

  const textDraftInitial = textDraft?.editId
    ? drawings.find((d) => d.id === textDraft.editId)?.text
    : undefined;

  const saveTextDraft = useCallback(
    (text: string) => {
      if (!textDraft) return;
      if (textDraft.editId) {
        const existing = useDrawingStore.getState().drawings.find((d) => d.id === textDraft.editId);
        if (existing) {
          const before = cloneDrawing(existing);
          const after = cloneDrawing({ ...existing, text });
          if (updateDrawing(textDraft.editId, { text })) recordHistory({ kind: 'update', before, after });
        }
      } else {
        const created: Drawing = {
          id: rid(),
          symbol,
          interval,
          kind: 'text',
          points: [{ time: textDraft.time, price: textDraft.price }],
          color: drawingColorRef.current,
          width: 1,
          text,
          createdAt: new Date().toISOString(),
        };
        if (addDrawing(created)) recordHistory({ kind: 'create', drawing: cloneDrawing(created) });
      }
      setTextDraft(null);
    },
    [textDraft, updateDrawing, addDrawing, symbol, interval, recordHistory],
  );

  const cancelTextDraft = useCallback(() => {
    setTextDraft(null);
  }, []);

  // Counted at render so the dialog stays right if a sync or a key changes the set.
  const clearConfirm = useMemo(() => {
    if (clearSymbol == null) return null;
    const all = drawings.filter((d) => d.symbol === clearSymbol);
    const count = all.filter((d) => !d.locked).length;
    const kept = all.length - count;
    return count > 0
      ? { count, kept, symbol: clearSymbol, title: clearTitle(count, kept, clearSymbol) }
      : null;
  }, [drawings, clearSymbol]);

  // Forget a confirmation whose drawings are gone, or it would reappear with the next one.
  useEffect(() => {
    if (clearSymbol != null && clearConfirm == null) setClearSymbol(null);
  }, [clearSymbol, clearConfirm]);

  const clearDrawings = useCallback(() => {
    if (!useDrawingStore.getState().drawings.some((d) => d.symbol === symbol && !d.locked)) return;
    showDrawings();
    setClearSymbol(symbol);
  }, [symbol, showDrawings]);

  const confirmClearDrawings = useCallback(() => {
    if (clearSymbol == null) return;
    const scopeDrawings = useDrawingStore
      .getState()
      .drawings.filter((d) => d.symbol === clearSymbol && !d.locked)
      .map(cloneDrawing);
    if (scopeDrawings.length > 0) {
      recordHistory({ kind: 'clear', drawings: scopeDrawings });
    }
    clearForSymbol(clearSymbol);
    setSelectedId(null);
    setClearSymbol(null);
  }, [clearForSymbol, clearSymbol, recordHistory]);

  const cancelClearDrawings = useCallback(() => {
    setClearSymbol(null);
  }, []);

  return {
    drawingTool,
    setDrawingTool,
    drawingColor,
    setDrawingColor,
    textDraft,
    textDraftInitial,
    saveTextDraft,
    cancelTextDraft,
    clearDrawings,
    clearConfirm,
    confirmClearDrawings,
    cancelClearDrawings,
    drawingsHidden,
    toggleDrawingsHidden,
    filteredDrawings,
    selectedId,
    selectedDrawing,
    updateSelectedDrawing,
    editSelectedText,
    duplicateSelectedDrawing,
    deleteSelectedDrawing,
    toX: drawingToX,
    measureLabel,
  };
}
