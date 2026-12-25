'use client';

import { useEffect, useRef } from 'react';
import type { IChartApi, ISeriesApi } from 'lightweight-charts';
import type { Drawing } from '@/types/overlays';
import type { Interval } from '@/lib/chartStore';
import type { UpdatablePrimitive } from '@/lib/chartPrimitives/types';
import type { AttachedEntry } from '@/lib/chart/drawingOverlaysDiff';
import { diffDrawings } from '@/lib/chart/drawingOverlaysDiff';
import { HorizontalLinePrimitive } from '@/lib/chartPrimitives/HorizontalLinePrimitive';
import { TrendLinePrimitive } from '@/lib/chartPrimitives/TrendLinePrimitive';
import { RectanglePrimitive } from '@/lib/chartPrimitives/RectanglePrimitive';
import { TextPrimitive } from '@/lib/chartPrimitives/TextPrimitive';
import { ArrowPrimitive } from '@/lib/chartPrimitives/ArrowPrimitive';
import { ArrowUpPrimitive } from '@/lib/chartPrimitives/ArrowUpPrimitive';
import { ArrowDownPrimitive } from '@/lib/chartPrimitives/ArrowDownPrimitive';
import { CirclePrimitive } from '@/lib/chartPrimitives/CirclePrimitive';
import { PathPrimitive } from '@/lib/chartPrimitives/PathPrimitive';
import { MeasurePrimitive } from '@/lib/chartPrimitives/MeasurePrimitive';
import type { MeasureLabel } from '@/lib/chart/measure';
import { FibRetracementPrimitive } from '@/lib/chartPrimitives/FibRetracementPrimitive';
import { ChannelPrimitive } from '@/lib/chartPrimitives/ChannelPrimitive';
import { SelectionPrimitive } from '@/lib/chartPrimitives/SelectionPrimitive';

interface Props {
  chart: IChartApi | null;
  mainSeries: ISeriesApi<'Candlestick'> | null;
  drawings: Drawing[];
  selectedDrawing?: Drawing | null;
  toX?: (time: number, drawnOn?: Interval) => number | null;
  measureLabel?: (drawing: Drawing) => MeasureLabel | null;
}

// Primitives take only a time, so bind the interval the drawing was drawn on.
function toXFor(drawing: Drawing, toX: Props['toX']) {
  return toX && ((time: number) => toX(time, drawing.interval));
}

function makePrimitive(
  drawing: Drawing,
  toX?: (time: number) => number | null,
  measureLabel?: Props['measureLabel'],
): UpdatablePrimitive | null {
  switch (drawing.kind) {
    case 'hline':      return new HorizontalLinePrimitive(drawing);
    case 'trendline':  return new TrendLinePrimitive(drawing, toX);
    case 'rect':       return new RectanglePrimitive(drawing, toX);
    case 'text':       return new TextPrimitive(drawing, toX);
    case 'arrow':      return new ArrowPrimitive(drawing, toX);
    case 'arrow_up':   return new ArrowUpPrimitive(drawing, toX);
    case 'arrow_down': return new ArrowDownPrimitive(drawing, toX);
    case 'circle':     return new CirclePrimitive(drawing, toX);
    case 'path':       return new PathPrimitive(drawing, toX);
    case 'measure':    return new MeasurePrimitive(drawing, toX, measureLabel);
    case 'fib':        return new FibRetracementPrimitive(drawing, toX);
    case 'channel':    return new ChannelPrimitive(drawing, toX);
    default: {
      const _exhaustive: never = drawing.kind;
      void _exhaustive;
      return null;
    }
  }
}

export default function DrawingOverlays({ chart, mainSeries, drawings, selectedDrawing = null, toX, measureLabel }: Props) {
  const attachedRef = useRef<Map<string, AttachedEntry>>(new Map());
  const selectionRef = useRef<SelectionPrimitive | null>(null);

  useEffect(() => {
    if (!chart || !mainSeries) return;
    const attached = attachedRef.current;
    const { toAdd, toRemove, toUpdate } = diffDrawings(attached, drawings);

    for (const entry of toRemove) {
      try {
        mainSeries.detachPrimitive(entry.primitive);
      } catch (e) {
        if (process.env.NODE_ENV !== 'production') throw e;
      }
      attached.delete(entry.drawing.id);
    }

    for (const { entry, drawing } of toUpdate) {
      entry.primitive.update(drawing);
      attached.set(drawing.id, { primitive: entry.primitive, drawing });
    }

    for (const drawing of toAdd) {
      const primitive = makePrimitive(drawing, toXFor(drawing, toX), measureLabel);
      if (!primitive) continue;
      mainSeries.attachPrimitive(primitive);
      attached.set(drawing.id, { primitive, drawing });
    }
  }, [chart, mainSeries, drawings, toX, measureLabel]);

  useEffect(() => {
    if (!chart || !mainSeries) return;
    if (!selectedDrawing) {
      if (selectionRef.current) {
        try {
          mainSeries.detachPrimitive(selectionRef.current);
        } catch (e) {
          if (process.env.NODE_ENV !== 'production') throw e;
        }
        selectionRef.current = null;
      }
      return;
    }
    if (!selectionRef.current) {
      const prim = new SelectionPrimitive(selectedDrawing, toXFor(selectedDrawing, toX));
      mainSeries.attachPrimitive(prim);
      selectionRef.current = prim;
    } else {
      selectionRef.current.update(selectedDrawing, toXFor(selectedDrawing, toX));
    }
  }, [chart, mainSeries, selectedDrawing, toX]);

  useEffect(() => {
    return () => {
      const attached = attachedRef.current;
      for (const entry of attached.values()) {
        try {
          mainSeries?.detachPrimitive(entry.primitive);
        } catch (e) {
          if (process.env.NODE_ENV !== 'production') throw e;
        }
      }
      attached.clear();
      if (selectionRef.current) {
        try {
          mainSeries?.detachPrimitive(selectionRef.current);
        } catch (e) {
          if (process.env.NODE_ENV !== 'production') throw e;
        }
        selectionRef.current = null;
      }
    };
  }, [chart, mainSeries]);

  return null;
}
