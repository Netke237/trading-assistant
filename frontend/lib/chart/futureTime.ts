import type { Logical, Time } from 'lightweight-charts';
import type { Interval } from '@/lib/chartStore';
import { isUsTradingDay } from './marketHolidays';

export interface DateParts {
  year: number;
  month: number; // 1-12
  day: number; // 1-31
  hour: number; // 0-23
  minute: number; // 0-59
  second: number; // 0-59
  weekday: number; // 0 (Sun) - 6 (Sat)
  ymd: string; // YYYY-MM-DD
}

export type FutureReachCap =
  | { kind: 'tradingDays'; count: number }
  | { kind: 'calendarYears'; count: number };

export const FUTURE_REACH_CAPS: Record<Interval, FutureReachCap> = {
  '1min': { kind: 'tradingDays', count: 5 },
  '5min': { kind: 'tradingDays', count: 5 },
  '15min': { kind: 'tradingDays', count: 5 },
  '1h': { kind: 'tradingDays', count: 20 },
  '4h': { kind: 'tradingDays', count: 20 },
  '1D': { kind: 'calendarYears', count: 1 },
  '1W': { kind: 'calendarYears', count: 2 },
};

const INTRADAY_STEP_SECONDS: Partial<Record<Interval, number>> = {
  '1min': 60,
  '5min': 300,
  '15min': 900,
  '1h': 3600,
  '4h': 14400,
};

const SECONDS_PER_DAY = 86400;
const FOUR_HOURS_SECONDS = 14400;
const MAX_SLOT_CACHE_ENTRIES = 16;

const NY_FORMATTER = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hourCycle: 'h23',
});

const slotCache = new Map<string, readonly number[]>();

function pad2(n: number): string {
  return String(n).padStart(2, '0');
}

function formatYmd(year: number, month: number, day: number): string {
  return `${year}-${pad2(month)}-${pad2(day)}`;
}

function daysInUtcMonth(year: number, month: number): number {
  return new Date(Date.UTC(year, month, 0)).getUTCDate();
}

function addCalendarYearsUtc(
  year: number,
  month: number,
  day: number,
  years: number,
): { year: number; month: number; day: number } {
  const targetYear = year + years;
  const maxDay = daysInUtcMonth(targetYear, month);
  return { year: targetYear, month, day: Math.min(day, maxDay) };
}

function stepUtcDate(
  year: number,
  month: number,
  day: number,
  deltaDays: number,
): { year: number; month: number; day: number; ymd: string } {
  const dt = new Date(Date.UTC(year, month - 1, day + deltaDays));
  const nextYear = dt.getUTCFullYear();
  const nextMonth = dt.getUTCMonth() + 1;
  const nextDay = dt.getUTCDate();
  return {
    year: nextYear,
    month: nextMonth,
    day: nextDay,
    ymd: formatYmd(nextYear, nextMonth, nextDay),
  };
}

/** Converts unix epoch seconds into America/New_York wall-clock parts (DST-safe). */
export function unixToNyParts(unixSec: number): DateParts {
  const parts = NY_FORMATTER.formatToParts(new Date(unixSec * 1000));
  let year = 0;
  let month = 0;
  let day = 0;
  let hour = 0;
  let minute = 0;
  let second = 0;

  for (const part of parts) {
    if (part.type === 'year') year = Number(part.value);
    else if (part.type === 'month') month = Number(part.value);
    else if (part.type === 'day') day = Number(part.value);
    else if (part.type === 'hour') hour = Number(part.value);
    else if (part.type === 'minute') minute = Number(part.value);
    else if (part.type === 'second') second = Number(part.value);
  }
  if (hour === 24) hour = 0;

  const weekday = new Date(Date.UTC(year, month - 1, day)).getUTCDay();
  return {
    year,
    month,
    day,
    hour,
    minute,
    second,
    weekday,
    ymd: formatYmd(year, month, day),
  };
}

function nyOffsetSecondsAt(unixSec: number): number {
  const p = unixToNyParts(unixSec);
  const nyAsUtc = Math.floor(Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second) / 1000);
  return nyAsUtc - unixSec;
}

/** Converts an America/New_York wall-clock timestamp into unix epoch seconds (DST-safe). */
export function nyWallToUnix(
  year: number,
  month: number,
  day: number,
  hour: number,
  minute: number,
  second = 0,
): number {
  const utcGuess = Math.floor(Date.UTC(year, month - 1, day, hour, minute, second) / 1000);
  const offset1 = nyOffsetSecondsAt(utcGuess);
  const candidate1 = utcGuess - offset1;
  const offset2 = nyOffsetSecondsAt(candidate1);
  return utcGuess - offset2;
}

/** Returns UTC date parts for unix epoch seconds. */
export function utcDateParts(unixSec: number): DateParts {
  const dt = new Date(unixSec * 1000);
  const year = dt.getUTCFullYear();
  const month = dt.getUTCMonth() + 1;
  const day = dt.getUTCDate();
  return {
    year,
    month,
    day,
    hour: dt.getUTCHours(),
    minute: dt.getUTCMinutes(),
    second: dt.getUTCSeconds(),
    weekday: dt.getUTCDay(),
    ymd: formatYmd(year, month, day),
  };
}

/** Returns the UTC calendar date key `YYYY-MM-DD` for unix epoch seconds. */
export function utcDateKey(unixSec: number): string {
  const dt = new Date(unixSec * 1000);
  return formatYmd(dt.getUTCFullYear(), dt.getUTCMonth() + 1, dt.getUTCDate());
}

/** Converts a UTC wall-clock timestamp into unix epoch seconds. */
export function utcWallToUnix(
  year: number,
  month: number,
  day: number,
  hour: number,
  minute: number,
  second = 0,
): number {
  return Math.floor(Date.UTC(year, month - 1, day, hour, minute, second) / 1000);
}

/** Returns the UTC ISO 8601 week key `YYYY-Www` (Thursday rule). */
export function utcIsoWeekKey(unixSec: number): string {
  const dt = new Date(unixSec * 1000);
  const target = new Date(Date.UTC(dt.getUTCFullYear(), dt.getUTCMonth(), dt.getUTCDate()));
  const isoDay = target.getUTCDay() || 7; // Mon=1 .. Sun=7
  target.setUTCDate(target.getUTCDate() + 4 - isoDay);
  const isoYear = target.getUTCFullYear();
  const yearStart = Date.UTC(isoYear, 0, 1);
  const weekNo = Math.ceil(((target.getTime() - yearStart) / (SECONDS_PER_DAY * 1000) + 1) / 7);
  return `${isoYear}-W${pad2(weekNo)}`;
}

function appendIntradaySessionSlots(
  out: number[],
  year: number,
  month: number,
  day: number,
  interval: Interval,
  lastBarTime: number,
): void {
  const sessionStart = nyWallToUnix(year, month, day, 9, 30, 0);
  const sessionEnd = nyWallToUnix(year, month, day, 16, 0, 0);

  if (interval === '4h') {
    // UTC epoch-aligned 240-min buckets overlapping [09:30 ET, 16:00 ET)
    // matches backend/app/data/market.py:_resample_bars ("240min", origin="epoch").
    let bucket = Math.floor(sessionStart / FOUR_HOURS_SECONDS) * FOUR_HOURS_SECONDS;
    while (bucket < sessionEnd) {
      if (bucket + FOUR_HOURS_SECONDS > sessionStart && bucket > lastBarTime) {
        out.push(bucket);
      }
      bucket += FOUR_HOURS_SECONDS;
    }
    return;
  }

  const step = INTRADAY_STEP_SECONDS[interval];
  if (!step) return;

  for (let t = sessionStart; t < sessionEnd; t += step) {
    if (t > lastBarTime) out.push(t);
  }
}

function computeFutureSlots(lastBarTime: number, interval: Interval): number[] {
  if (!Number.isFinite(lastBarTime)) return [];
  const cap = FUTURE_REACH_CAPS[interval];
  const slots: number[] = [];

  if (cap.kind === 'tradingDays') {
    const start = unixToNyParts(lastBarTime);
    let cursor = { year: start.year, month: start.month, day: start.day, ymd: start.ymd };

    // Emit any remaining RTH slots on the last bar's trading day without consuming the future-day cap.
    if (isUsTradingDay(cursor.ymd)) {
      appendIntradaySessionSlots(slots, cursor.year, cursor.month, cursor.day, interval, lastBarTime);
    }

    let tradingDaysAdded = 0;
    while (tradingDaysAdded < cap.count) {
      cursor = stepUtcDate(cursor.year, cursor.month, cursor.day, 1);
      if (!isUsTradingDay(cursor.ymd)) continue;
      appendIntradaySessionSlots(slots, cursor.year, cursor.month, cursor.day, interval, lastBarTime);
      tradingDaysAdded += 1;
    }
    return slots;
  }

  // Daily ('1D') and Weekly ('1W') operate in UTC to align with yfinance 00:00 UTC bars (Plan R1-F1).
  const start = utcDateParts(lastBarTime);
  const capDate = addCalendarYearsUtc(start.year, start.month, start.day, cap.count);
  const capYmd = formatYmd(capDate.year, capDate.month, capDate.day);

  if (interval === '1D') {
    let cursor = stepUtcDate(start.year, start.month, start.day, 1);
    while (cursor.ymd <= capYmd) {
      if (isUsTradingDay(cursor.ymd)) {
        slots.push(utcWallToUnix(cursor.year, cursor.month, cursor.day, start.hour, start.minute, start.second));
      }
      cursor = stepUtcDate(cursor.year, cursor.month, cursor.day, 1);
    }
    return slots;
  }

  // '1W'
  const seenWeeks = new Set<string>([utcIsoWeekKey(lastBarTime)]);
  for (let weekOffset = 1; ; weekOffset += 1) {
    const slot = lastBarTime + weekOffset * 7 * SECONDS_PER_DAY;
    if (utcDateKey(slot) > capYmd) break;
    const weekKey = utcIsoWeekKey(slot);
    if (seenWeeks.has(weekKey)) continue;
    seenWeeks.add(weekKey);
    slots.push(slot);
  }
  return slots;
}

/**
 * Generates (and LRU-caches) strictly future bar slot timestamps for an interval
 * starting after `lastBarTime`, bounded by `FUTURE_REACH_CAPS[interval]`.
 */
export function buildFutureSlots(lastBarTime: number, interval: Interval): readonly number[] {
  if (!Number.isFinite(lastBarTime)) return [];
  const key = `${interval}:${lastBarTime}`;
  const cached = slotCache.get(key);
  if (cached !== undefined) {
    slotCache.delete(key);
    slotCache.set(key, cached);
    return cached;
  }

  const slots = computeFutureSlots(lastBarTime, interval);
  if (slotCache.size >= MAX_SLOT_CACHE_ENTRIES) {
    const oldestKey = slotCache.keys().next().value;
    if (oldestKey !== undefined) slotCache.delete(oldestKey);
  }
  slotCache.set(key, slots);
  return slots;
}

function binarySearchExact(arr: readonly number[], target: number): number {
  let lo = 0;
  let hi = arr.length - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    const val = arr[mid];
    if (val === target) return mid;
    if (val < target) lo = mid + 1;
    else hi = mid - 1;
  }
  return -1;
}

function binarySearchByKey(
  arr: readonly number[],
  targetKey: string,
  keyFn: (unixSec: number) => string,
): number {
  let lo = 0;
  let hi = arr.length - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    const midKey = keyFn(arr[mid]);
    if (midKey === targetKey) return mid;
    if (midKey < targetKey) lo = mid + 1;
    else hi = mid - 1;
  }
  return -1;
}

/**
 * Maps a chart logical bar index to a unix timestamp.
 * Indices past the last candle map onto `buildFutureSlots(...)` and snap to the reach cap.
 */
export function logicalToTime(
  logical: number,
  candleTimes: readonly number[],
  interval: Interval,
): number | null {
  if (candleTimes.length === 0 || !Number.isFinite(logical)) return null;
  const idx = Math.round(logical);
  if (idx < 0) return null;
  if (idx < candleTimes.length) return candleTimes[idx];

  const futureSlots = buildFutureSlots(candleTimes[candleTimes.length - 1], interval);
  if (futureSlots.length === 0) return null;
  const futureIdx = Math.min(idx - candleTimes.length, futureSlots.length - 1);
  return futureSlots[futureIdx];
}

/**
 * The moment a point stands for on the viewed interval. In a drawing drawn on 1D/1W,
 * a time that is exactly 00:00 UTC is a date point: in New York that is the evening
 * before, so on an intraday view it is taken as New York midnight of that date.
 * Every other time is returned as is. An edit that writes an intraday moment falling
 * on 00:00 UTC (the 19:00 EST candle) into a 1D/1W drawing stores it one second
 * later, so it is not read as a date (see `storedTimeFor`).
 */
export function anchorTime(time: number, interval: Interval, drawnOn?: Interval): number {
  const datePoint = (drawnOn === '1D' || drawnOn === '1W') && time % SECONDS_PER_DAY === 0;
  if (!datePoint || !INTRADAY_STEP_SECONDS[interval]) return time;
  const { year, month, day } = utcDateParts(time);
  return nyWallToUnix(year, month, day, 0, 0);
}

/**
 * The time an edit must store so that it reads back as the candle it was written
 * for, in a drawing whose "drawn on" interval will be `drawnOn`. Only a time that is
 * exactly 00:00 UTC can change. `kind` says what such a time means where it came from:
 * - `'moment'` (an intraday instant, 19:00 EST): a 1D/1W drawing would read it as a
 *   date point, so it is stored 1 second later.
 * - `'date'` (a 1D/1W candle time): an intraday drawing would read it as the evening
 *   before, so New York midnight of that date is stored.
 */
export function storedTimeFor(
  time: number,
  drawnOn: Interval | undefined,
  kind: 'moment' | 'date',
): number {
  if (!drawnOn || time % SECONDS_PER_DAY !== 0) return time;
  const dateDrawing = !INTRADAY_STEP_SECONDS[drawnOn];
  if (kind === 'moment') return dateDrawing ? time + 1 : time;
  if (dateDrawing) return time;
  const { year, month, day } = utcDateParts(time);
  return nyWallToUnix(year, month, day, 0, 0);
}

/**
 * Maps a unix timestamp to its chart logical bar index (historical or future).
 *
 * 1D matches by UTC date key, 1W by UTC ISO week key. Intraday intervals apply one
 * rule over the historical candles followed by the future slots: an exact time is
 * that candle; otherwise the containing candle (latest `c <= time` with
 * `time - c < step`); otherwise (overnight, weekend, holiday) the next candle.
 *
 * `drawnOn` is the interval the point's drawing was placed on (see `anchorTime`).
 *
 * Returns `null` for empty data, times before the first candle, times beyond the
 * reach cap, and 1D/1W keys with no candle or slot.
 */
export function timeToLogical(
  time: number,
  candleTimes: readonly number[],
  interval: Interval,
  drawnOn?: Interval,
): number | null {
  if (candleTimes.length === 0 || !Number.isFinite(time)) return null;
  time = anchorTime(time, interval, drawnOn);

  const exactHist = binarySearchExact(candleTimes, time);
  if (exactHist >= 0) return exactHist;

  // Check UTC day / ISO week key against history BEFORE checking time > lastBarTime so
  // e.g. 09:30 EST on the final 1D bar resolves to the final candle rather than missing.
  if (interval === '1D') {
    const key = utcDateKey(time);
    const histIdx = binarySearchByKey(candleTimes, key, utcDateKey);
    if (histIdx >= 0) return histIdx;

    const lastBarTime = candleTimes[candleTimes.length - 1];
    if (time <= lastBarTime) return null;
    const futureSlots = buildFutureSlots(lastBarTime, interval);
    const futureIdx = binarySearchByKey(futureSlots, key, utcDateKey);
    return futureIdx >= 0 ? candleTimes.length + futureIdx : null;
  }

  if (interval === '1W') {
    const key = utcIsoWeekKey(time);
    const histIdx = binarySearchByKey(candleTimes, key, utcIsoWeekKey);
    if (histIdx >= 0) return histIdx;

    const lastBarTime = candleTimes[candleTimes.length - 1];
    if (time <= lastBarTime) return null;
    const futureSlots = buildFutureSlots(lastBarTime, interval);
    const futureIdx = binarySearchByKey(futureSlots, key, utcIsoWeekKey);
    return futureIdx >= 0 ? candleTimes.length + futureIdx : null;
  }

  const step = INTRADAY_STEP_SECONDS[interval];
  if (!step) return null;

  const futureSlots = buildFutureSlots(candleTimes[candleTimes.length - 1], interval);
  const total = candleTimes.length + futureSlots.length;
  const gridTime = (i: number): number =>
    i < candleTimes.length ? candleTimes[i] : futureSlots[i - candleTimes.length];

  // First grid index with a time >= `time`.
  let next = 0;
  let hi = total;
  while (next < hi) {
    const mid = (next + hi) >> 1;
    if (gridTime(mid) < time) next = mid + 1;
    else hi = mid;
  }

  if (next < total && gridTime(next) === time) return next;
  if (next === 0) return null; // before the first candle
  if (time - gridTime(next - 1) < step) return next - 1; // containing candle
  return next < total ? next : null; // next candle, or beyond the reach cap
}

export interface ChartTimeScaleLike {
  timeToCoordinate(time: Time): number | null;
  coordinateToTime(x: number): Time | null;
  logicalToCoordinate(logical: Logical): number | null;
  coordinateToLogical(x: number): Logical | null;
}

export interface ChartTimeMapper {
  toX(time: number, drawnOn?: Interval): number | null;
  toTime(x: number): number | null;
  toLogical(time: number, drawnOn?: Interval): number | null;
  logicalToTime(logical: number): number | null;
}

/**
 * Builds coordinate/time conversion helpers that use lightweight-charts native
 * lookups for exact candle times and logical-index mapping for everything else.
 */
export function buildChartTimeMapper(
  timeScale: ChartTimeScaleLike,
  candleTimes: readonly number[],
  interval: Interval,
): ChartTimeMapper {
  return {
    toX(time: number, drawnOn?: Interval): number | null {
      if (!Number.isFinite(time)) return null;
      const anchored = anchorTime(time, interval, drawnOn);
      // Off-grid times must follow `timeToLogical`: the library may also know time
      // points from other series.
      if (binarySearchExact(candleTimes, anchored) >= 0) {
        const direct = timeScale.timeToCoordinate(anchored as Time);
        if (direct != null && Number.isFinite(direct)) return direct;
      }
      const logical = timeToLogical(anchored, candleTimes, interval);
      if (logical == null) return null;
      const coord = timeScale.logicalToCoordinate(logical as Logical);
      return coord != null && Number.isFinite(coord) ? coord : null;
    },
    toTime(x: number): number | null {
      if (!Number.isFinite(x)) return null;
      const direct = timeScale.coordinateToTime(x);
      if (typeof direct === 'number' && Number.isFinite(direct)) return direct;
      const logical = timeScale.coordinateToLogical(x);
      if (logical == null || !Number.isFinite(logical)) return null;
      return logicalToTime(Math.round(logical), candleTimes, interval);
    },
    toLogical(time: number, drawnOn?: Interval): number | null {
      return timeToLogical(time, candleTimes, interval, drawnOn);
    },
    logicalToTime(logical: number): number | null {
      return logicalToTime(logical, candleTimes, interval);
    },
  };
}
