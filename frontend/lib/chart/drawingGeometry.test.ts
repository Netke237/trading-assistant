import {
  shiftDrawingPointsByLogicalDelta,
  updateDrawingHandlePoint,
} from './drawingGeometry';
import { buildFutureSlots, utcWallToUnix } from './futureTime';
import type { Drawing } from '@/types/overlays';

describe('drawingGeometry', () => {
  // 10 trading days ending Fri 2026-12-18 (00:00 UTC)
  const candles = [
    utcWallToUnix(2026, 12, 7, 0, 0),
    utcWallToUnix(2026, 12, 8, 0, 0),
    utcWallToUnix(2026, 12, 9, 0, 0),
    utcWallToUnix(2026, 12, 10, 0, 0),
    utcWallToUnix(2026, 12, 11, 0, 0),
    utcWallToUnix(2026, 12, 14, 0, 0),
    utcWallToUnix(2026, 12, 15, 0, 0),
    utcWallToUnix(2026, 12, 16, 0, 0),
    utcWallToUnix(2026, 12, 17, 0, 0),
    utcWallToUnix(2026, 12, 18, 0, 0),
  ];
  const lastCandle = candles[candles.length - 1];
  const futureSlots = buildFutureSlots(lastCandle, '1D');

  const baseRect: Drawing = {
    id: 'r1',
    symbol: 'SPY',
    interval: '1D',
    kind: 'rect',
    points: [
      { time: candles[5], price: 100 },
      { time: candles[9], price: 120 },
    ],
    color: '#ffffff',
    width: 1,
    createdAt: '2026-12-18T00:00:00Z',
  };

  describe('shiftDrawingPointsByLogicalDelta', () => {
    it('drags a 5-bar rect across the last candle onto valid future session timestamps preserving prices and bar width', () => {
      // Shift by +3 bars: index 5 -> index 8 (candles[8]), index 9 -> index 12 (futureSlots[2])
      const shifted = shiftDrawingPointsByLogicalDelta(baseRect.points, 3, candles, '1D');
      expect(shifted).not.toBeNull();
      expect(shifted).toEqual([
        { time: candles[8], price: 100 },
        { time: futureSlots[2], price: 120 },
      ]);
    });

    it('clamps deltaLogical at the right reach cap without collapsing width', () => {
      // Rect spans logical indices 5..9 (width 4 bars). Huge +9999 delta must clamp so max lands on last future slot
      // and min lands 4 bars before it.
      const shifted = shiftDrawingPointsByLogicalDelta(baseRect.points, 9999, candles, '1D');
      expect(shifted).not.toBeNull();
      const maxFutureIdx = futureSlots.length - 1;
      expect(shifted).toEqual([
        { time: futureSlots[maxFutureIdx - 4], price: 100 },
        { time: futureSlots[maxFutureIdx], price: 120 },
      ]);
    });

    it('clamps deltaLogical at the left edge (logical 0) without collapsing width', () => {
      const shifted = shiftDrawingPointsByLogicalDelta(baseRect.points, -100, candles, '1D');
      expect(shifted).not.toBeNull();
      expect(shifted).toEqual([
        { time: candles[0], price: 100 },
        { time: candles[4], price: 120 },
      ]);
    });

    it('fails closed (returns null) when any point cannot be resolved or inputs are invalid', () => {
      const unresolvable = [
        { time: utcWallToUnix(2020, 1, 2, 0, 0), price: 100 },
        { time: candles[9], price: 120 },
      ];
      expect(shiftDrawingPointsByLogicalDelta(unresolvable, 2, candles, '1D')).toBeNull();
      expect(shiftDrawingPointsByLogicalDelta([], 2, candles, '1D')).toBeNull();
      expect(shiftDrawingPointsByLogicalDelta(baseRect.points, 2, [], '1D')).toBeNull();
      expect(shiftDrawingPointsByLogicalDelta(baseRect.points, Number.NaN, candles, '1D')).toBeNull();
    });
  });

  describe('updateDrawingHandlePoint', () => {
    it('shifts price only for hline whole drag', () => {
      const hline: Drawing = {
        id: 'h1',
        symbol: 'SPY',
        interval: '1D',
        kind: 'hline',
        points: [{ time: candles[3], price: 105 }],
        color: '#ffffff',
        width: 1,
        createdAt: '2026-12-18T00:00:00Z',
      };
      expect(updateDrawingHandlePoint(hline, 'whole', 0, 120, 7.5)).toEqual([
        { time: candles[3], price: 112.5 },
      ]);
    });

    it('returns null for non-hline whole drag', () => {
      expect(updateDrawingHandlePoint(baseRect, 'whole', candles[8], 130, 5)).toBeNull();
    });

    it('updates p0 and p1 handles preserving the opposite endpoint and any tail', () => {
      expect(updateDrawingHandlePoint(baseRect, 'p0', candles[4], 95, -5)).toEqual([
        { time: candles[4], price: 95 },
        { time: candles[9], price: 120 },
      ]);
      expect(updateDrawingHandlePoint(baseRect, 'p1', futureSlots[1], 135, 15)).toEqual([
        { time: candles[5], price: 100 },
        { time: futureSlots[1], price: 135 },
      ]);
    });

    it('updates opposite rect corners c01 and c10 independently', () => {
      // c01: (p0.time, p1.price)
      expect(updateDrawingHandlePoint(baseRect, 'c01', candles[2], 140, 20)).toEqual([
        { time: candles[2], price: 100 },
        { time: candles[9], price: 140 },
      ]);
      // c10: (p1.time, p0.price)
      expect(updateDrawingHandlePoint(baseRect, 'c10', futureSlots[2], 90, -10)).toEqual([
        { time: candles[5], price: 90 },
        { time: futureSlots[2], price: 120 },
      ]);
    });

    it('updates only the targeted path vertex for vertex:<i>', () => {
      const path: Drawing = {
        id: 'p1',
        symbol: 'SPY',
        interval: '1D',
        kind: 'path',
        points: [
          { time: candles[1], price: 100 },
          { time: candles[3], price: 110 },
          { time: candles[5], price: 105 },
        ],
        color: '#ffffff',
        width: 1,
        createdAt: '2026-12-18T00:00:00Z',
      };
      expect(updateDrawingHandlePoint(path, 'vertex:1', futureSlots[0], 125, 15)).toEqual([
        { time: candles[1], price: 100 },
        { time: futureSlots[0], price: 125 },
        { time: candles[5], price: 105 },
      ]);
      expect(updateDrawingHandlePoint(path, 'vertex:9', futureSlots[0], 125, 15)).toBeNull();
    });

    it('returns null for null handle or non-finite inputs', () => {
      expect(updateDrawingHandlePoint(baseRect, null, candles[2], 100, 0)).toBeNull();
      expect(updateDrawingHandlePoint(baseRect, 'p0', Number.NaN, 100, 0)).toBeNull();
      expect(updateDrawingHandlePoint(baseRect, 'p1', candles[2], Number.POSITIVE_INFINITY, 0)).toBeNull();
    });
  });
});
