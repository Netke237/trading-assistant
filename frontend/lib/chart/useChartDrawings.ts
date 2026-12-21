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
import { hitTestDrawing } from '@/lib/chart/hitTest';
import { buildChartTimeMapper } from '@/lib/chart/futureTime';
import {
  buildDuplicateDrawing,
  shiftDrawingPointsByLogicalDelta,
  updateDrawingHandlePoint,
  type DrawingHandle,
} from '@/lib/chart/drawingGeometry';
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
  clearDrawings: () => void;
  filteredDrawings: Drawing[];
  selectedId: string | null;
  selectedDrawing: Drawing | null;
  updateSelectedDrawing: (patch: Partial<Drawing>) => void;
  editSelectedText: () => void;
  duplicateSelectedDrawing: () => void;
  deleteSelectedDrawing: () => void;
  toX: (time: number) => number | null;
}

interface EmptyClickState {
  pointerId: number;
  startX: number;
  startY: number;
  wasDrag: boolean;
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
]);

const DRAWING_RIGHT_OFFSET = 20;

const rid = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 6);

export function useChartDrawings({
  chartApi,
  mainSeries,
  symbol,
  interval,
  candleTimes,
  onToolPopover,
}: UseChartDrawingsArgs): UseChartDrawingsResult {
  const [drawingTool, setDrawingTool] = useState<DrawingTool>('cursor');
  const [drawingColor, setDrawingColor] = useState('#dddddd');
  const drawingColorRef = useRef('#dddddd');
  useEffect(() => { drawingColorRef.current = drawingColor; }, [drawingColor]);

  const [textDraft, setTextDraft] = useState<TextDraft | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const previewRef = useRef<PreviewPrimitive | null>(null);
  const pendingPtsRef = useRef<DrawingPoint[]>([]);
  const dragRef = useRef<DragState | null>(null);
  const emptyClickRef = useRef<EmptyClickState | null>(null);
  // Tracks whether the last pointer-down resulted in a drag (pointer moved > 4px).
  // Used to distinguish drag moves from single-click selection.
  const wasDragRef = useRef(false);

  // Updated synchronously during render in preparation for Phase B Ticket D7 (undo),
  // which will compare activeKeyRef.current against capturedKey in path cleanup.
  // Phase A does not branch on this ref yet; cleanups run unconditionally today.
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
  const drawingToX = useCallback((time: number): number | null => {
    const chart = chartApiRef.current;
    if (!chart) return null;
    return buildChartTimeMapper(chart.timeScale(), candleTimesRef.current, intervalRef.current).toX(time);
  }, []);

  const drawings = useDrawingStore((s) => s.drawings);
  const addDrawing = useDrawingStore((s) => s.addDrawing);
  const removeDrawing = useDrawingStore((s) => s.removeDrawing);
  const updateDrawing = useDrawingStore((s) => s.updateDrawing);
  const clearForSymbol = useDrawingStore((s) => s.clearForSymbol);

  const updateDrawingRef = useRef(updateDrawing);
  useEffect(() => { updateDrawingRef.current = updateDrawing; }, [updateDrawing]);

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

  // Sync drawings from backend when symbol/interval change
  useEffect(() => {
    useDrawingStore.getState().syncFromBackend(symbol, interval);
  }, [symbol, interval]);

  // Clear selection when leaving cursor mode or switching symbol/interval.
  useEffect(() => {
    if (drawingTool !== 'cursor') {
      setSelectedId(null);
    }
  }, [drawingTool]);

  useEffect(() => {
    setSelectedId(null);
  }, [symbol, interval]);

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
        );
        if (!shifted) return null;
        return shifted.map((p) => ({ time: p.time, price: p.price + dp }));
      }

      const newTime = mapper.toTime(x);
      if (newTime == null || !Number.isFinite(newTime)) return null;
      return updateDrawingHandlePoint(startDrawing, handle, newTime, newPrice, dp);
    };

    const toX = (t: number): number | null => getMapper()?.toX(t) ?? null;
    const toY = (p: number): number | null => {
      const coord = series.priceToCoordinate(p);
      return coord ?? null;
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
      if (!updatedPoints) return;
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
          setSelectedId(null);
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
      const finalPoints = calcUpdatedPoints(drag, x, y) ?? drag.lastValidPoints;
      if (finalPoints != null) {
        updateDrawingRef.current(drag.id, { points: finalPoints }, { persist: true });
      } else {
        updateDrawingRef.current(drag.id, { points: drag.startDrawing.points }, { persist: false });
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
        updateDrawingRef.current(drag.id, { points: drag.startDrawing.points }, { persist: false });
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
      const candidates = useDrawingStore.getState().drawings.filter(
        (d) => d.symbol === symbol && d.interval === interval,
      );
      let hit: Drawing | null = null;
      let hitHandle: DrawingHandle = null;
      for (const d of candidates) {
        const res = hitTestDrawing(d, x, y, toX, toY, 8);
        if (res.hit) {
          hit = d;
          hitHandle = res.handle;
          break;
        }
      }
      if (!hit) {
        emptyClickRef.current = {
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
      const textDrawings = useDrawingStore.getState().drawings.filter(
        (d) => d.symbol === symbol && d.interval === interval && d.kind === 'text',
      );
      const hitText = textDrawings.find((d) => hitTestDrawing(d, x, y, toX, toY, 8).hit);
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
        updateDrawingRef.current(
          activeDrag.id,
          { points: activeDrag.startDrawing.points },
          { persist: false },
        );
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
    if (drawingTool !== 'cursor' && drawingTool !== 'trendline' && drawingTool !== 'hline' && drawingTool !== 'rect' && drawingTool !== 'alert' && drawingTool !== 'buy' && drawingTool !== 'text' && drawingTool !== 'eraser' && drawingTool !== 'arrow' && drawingTool !== 'arrow_up' && drawingTool !== 'arrow_down' && drawingTool !== 'circle' && drawingTool !== 'path') {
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
      if (!param.point) return;
      const price = series.coordinateToPrice(param.point.y);
      if (price == null) return;
      if (drawingTool === 'cursor') {
        // Single-click selection and double-click text edit are handled in the pointer/dblclick listeners above.
        return;
      }
      if (drawingTool === 'text') {
        // Clicking an existing text drawing while using the text tool opens the edit popover immediately.
        const toX = (t: number): number | null => getMapper()?.toX(t) ?? null;
        const toY = (p: number): number | null => mainSeries?.priceToCoordinate(p) ?? null;
        const textDrawings = useDrawingStore.getState().drawings.filter(
          d => d.symbol === symbol && d.interval === interval && d.kind === 'text',
        );
        const hitText = textDrawings.find(d => hitTestDrawing(d, param.point!.x, param.point!.y, toX, toY, 8).hit);
        if (hitText) {
          setTextDraft({ time: hitText.points[0].time, price: hitText.points[0].price, editId: hitText.id });
          return;
        }
        // Otherwise fall through to create a new annotation.
      }
      if (drawingTool === 'eraser') {
        const toX = (t: number): number | null => getMapper()?.toX(t) ?? null;
        const toY = (p: number): number | null => mainSeries?.priceToCoordinate(p) ?? null;
        const eraserDrawings = useDrawingStore.getState().drawings.filter(d => d.symbol === symbol && d.interval === interval);
        const hit = eraserDrawings.find(d => hitTestDrawing(d, param.point!.x, param.point!.y, toX, toY, 6).hit);
        if (hit) {
          removeDrawing(hit.id);
          setSelectedId((prev) => (prev === hit.id ? null : prev));
        }
        return;
      }
      if (drawingTool === 'alert') { onToolPopoverRef.current({ kind: 'alert', price, time: Number(param.time ?? 0) }); return; }
      if (drawingTool === 'buy') { onToolPopoverRef.current({ kind: 'buy', price, time: Number(param.time ?? 0) }); return; }
      const mapper = getMapper();
      const time = mapper?.toTime(param.point.x) ?? null;
      if (time == null || !mapper) return;
      if (drawingTool === 'text') { setTextDraft({ time, price }); return; }
      if (drawingTool === 'arrow_up') {
        addDrawing({ id: rid(), symbol, interval, kind: 'arrow_up', points: [{ time, price }], color: drawingColorRef.current, width: 1, createdAt: new Date().toISOString() });
        return;
      }
      if (drawingTool === 'arrow_down') {
        addDrawing({ id: rid(), symbol, interval, kind: 'arrow_down', points: [{ time, price }], color: drawingColorRef.current, width: 1, createdAt: new Date().toISOString() });
        return;
      }
      if (drawingTool === 'hline') {
        addDrawing({ id: rid(), symbol, interval, kind: 'hline', points: [{ time, price }], color: drawingColorRef.current, width: 1, createdAt: new Date().toISOString() });
        return;
      }
      const snappedOriginX = mapper.toX(time) ?? param.point.x;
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
          const kind = drawingTool as 'trendline' | 'rect' | 'arrow' | 'circle';
          addDrawing({ id: rid(), symbol, interval, kind, points: [...pendingPtsRef.current], color: drawingColorRef.current, width: 1, createdAt: new Date().toISOString() });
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

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && drawingTool === 'path') {
        pendingPtsRef.current = [];
        previewRef.current?.setState({ kind: null, origin: null, cursor: null });
      }
    };
    window.addEventListener('keydown', onKeyDown);

    // Crosshair subscription — active only while a first point is pending
    const onCrosshair = (param: MouseEventParams<Time>) => {
      if (pendingPtsRef.current.length !== 1) return;
      if (!param.point) {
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
      window.removeEventListener('keydown', onKeyDown);
      if (drawingTool === 'path' && pendingPtsRef.current.length >= 2) {
        addDrawing({
          id: rid(), symbol, interval, kind: 'path',
          points: [...pendingPtsRef.current],
          color: drawingColorRef.current,
          width: 1,
          createdAt: new Date().toISOString(),
        });
      }
      void capturedKey;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [drawingTool, symbol, interval, chartApi, mainSeries]);

  const filteredDrawings = useMemo(
    () => drawings.filter((d) => d.symbol === symbol && d.interval === interval),
    [drawings, symbol, interval],
  );

  const selectedDrawing = useMemo(
    () => (selectedId == null ? null : filteredDrawings.find((d) => d.id === selectedId) ?? null),
    [filteredDrawings, selectedId],
  );

  const updateSelectedDrawing = useCallback(
    (patch: Partial<Drawing>) => {
      if (!selectedId) return;
      updateDrawing(selectedId, patch);
    },
    [selectedId, updateDrawing],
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
    addDrawing(dup);
    setSelectedId(dup.id);
  }, [selectedDrawing, addDrawing]);

  const deleteSelectedDrawing = useCallback(() => {
    if (!selectedId) return;
    removeDrawing(selectedId);
    setSelectedId(null);
  }, [selectedId, removeDrawing]);

  const textDraftInitial = textDraft?.editId
    ? drawings.find((d) => d.id === textDraft.editId)?.text
    : undefined;

  const saveTextDraft = useCallback(
    (text: string) => {
      if (!textDraft) return;
      if (textDraft.editId) {
        updateDrawing(textDraft.editId, { text });
      } else {
        addDrawing({
          id: rid(),
          symbol,
          interval,
          kind: 'text',
          points: [{ time: textDraft.time, price: textDraft.price }],
          color: drawingColorRef.current,
          width: 1,
          text,
          createdAt: new Date().toISOString(),
        });
      }
      setTextDraft(null);
    },
    [textDraft, updateDrawing, addDrawing, symbol, interval],
  );

  const cancelTextDraft = useCallback(() => {
    setTextDraft(null);
  }, []);

  const clearDrawings = useCallback(() => {
    clearForSymbol(symbol, interval);
    setSelectedId(null);
  }, [clearForSymbol, symbol, interval]);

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
    filteredDrawings,
    selectedId,
    selectedDrawing,
    updateSelectedDrawing,
    editSelectedText,
    duplicateSelectedDrawing,
    deleteSelectedDrawing,
    toX: drawingToX,
  };
}
