// frontend/types/overlays.ts
// Shared types for the new chart overlays and user drawings.

import type { Interval } from '@/lib/chartStore';

/** New overlay kinds added on top of the existing indicator types. */
export type OverlayType =
  | 'MASUITE'    // up to 4 configurable MAs
  | 'XSIGNAL'    // EMA/SMA crossover markers
  | 'AVWAP'      // anchored VWAP
  | 'KEYLEVELS'  // PDH/PDL/PWH/PWL
  | 'HTFLEVELS'  // higher-timeframe H/L/C
  | 'SIGNALS'    // buy/sell markers (EMA cross + RSI)
  | 'MTF'        // multi-timeframe dashboard table
  | 'VPROFILE';  // volume profile + POC

export interface MarkerPoint {
  time: string | number;
  position: 'aboveBar' | 'belowBar';
  color: string;
  shape: 'arrowUp' | 'arrowDown';
  text: string;
}

export interface KeyLevels {
  pdh: number | null; pdl: number | null;
  pwh: number | null; pwl: number | null;
}

export interface VolumeProfileBin { price: number; volume: number; }
export interface VolumeProfile {
  bins: VolumeProfileBin[];
  poc: number | null;   // point of control price
  vah: number | null;   // value-area high
  val: number | null;   // value-area low
}

export interface MtfRow {
  tf: Interval;
  trendUp: boolean;
  rsi: number;
  changePct: number;
}

export type DrawingKind =
  | 'trendline' | 'hline' | 'rect' | 'text'
  | 'arrow'      // 2-point directed line with filled arrowhead at point[1]
  | 'arrow_up'   // 1-point upward triangle marker
  | 'arrow_down' // 1-point downward triangle marker
  | 'circle'     // 2-point: point[0]=centre, point[1]=perimeter
  | 'path'       // N-point polyline (≥2 points)
  | 'measure'    // 2-point: point[0]=start, point[1]=end
  | 'fib'        // 2-point retracement: point[0]=100%, point[1]=0%
  | 'channel';   // point[0..1]=main line, point[2]={point[0].time, point[0].price + width offset}
export interface DrawingPoint { time: number; price: number; }
export interface Drawing {
  id: string;
  symbol: string;
  interval: Interval;       // the interval it was drawn on; it shows on every interval of the symbol
  kind: DrawingKind;
  points: DrawingPoint[];   // hline: 1 pt; trendline/rect: 2 pts; text: 1 pt
  color: string;
  width: number;
  text?: string;
  locked?: boolean;         // cannot be moved, resized or removed (#1035)
  createdAt: string;
}
