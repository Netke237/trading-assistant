'use client';
/**
 * Daily support/resistance data for the /chart page (CHART-LEVELS-ATR, ticket T3).
 * Decisions D2, D4, D9, D12, D13, D14, D16 and O4 of
 * docs/superpowers/plans/2026-12-09-chart-levels-atr-targets-plan.md.
 *
 * Source (D9): `api.getCandlesWithMeta(symbol)` on every interval, never the
 * chart's WebSocket candles. One request per upper-cased symbol per US Eastern
 * day, kept in a module-level cache; concurrent mounts share the in-flight
 * request. A failed request is not cached, so the next mount retries. The key
 * carries the ET date because the bar dated today is always excluded (D9): a
 * new ET day needs yesterday's bar, which an older fetch may lack.
 *
 * The result is either every number (`ok`) or a reason (`unavailable`), never
 * a mix (gate: no partial numbers). Checks, in order:
 *   symbol mismatch  the chart's candles are not tagged with `symbol` (D13)
 *   loading          no data for the current symbol yet (a response for an
 *                    older symbol is keyed by that symbol and never read here)
 *   fetch error      the request failed
 *   adjusted data    X-Candles-Adjusted: true (O4)
 *   adjustment unknown  header absent: the bars may be adjusted, so not used
 *   too few bars     under MIN_DAILY_BARS completed daily bars (D10)
 *   no ATR           dailyAtr is null (D14)
 *   no live price    the chart has no finite live close
 *   scale break / price scale mismatch   checkScale (D16)
 *
 * `zones` is every zone, named against the live price and flagged `drawn`
 * (D12 verdicts run over all of them); `shown` is the D4 display subset.
 * Zone settings come from `levelsStore.settings`.
 */
import { useEffect, useMemo, useState } from 'react';
import { api } from '@/lib/api';
import {
  MIN_DAILY_BARS,
  buildZones,
  checkScale,
  completedDailyBars,
  dailyAtr,
  findPivots,
  markDrawn,
  nameZones,
  selectVisible,
  todayEtString,
  type MarkedZone,
  type NamedZone,
  type Zone,
} from './chartLevels';
import type { Candle } from './indicators';
import { useLevelsStore } from './levelsStore';

export type DailyLevelsReason =
  | 'symbol mismatch'
  | 'loading'
  | 'fetch error'
  | 'adjusted data'
  | 'adjustment unknown'
  | 'too few bars'
  | 'no ATR'
  | 'no live price'
  | 'scale break'
  | 'price scale mismatch';

export type DailyLevels =
  | {
      status: 'ok';
      /** Every zone, named against the live price, with its `drawn` flag. */
      zones: MarkedZone[];
      /** The D4 display subset. */
      shown: NamedZone[];
      hiddenCount: number;
      atr: number;
      lastDailyClose: number;
    }
  | { status: 'unavailable'; reason: DailyLevelsReason };

interface Fetched {
  candles: Candle[];
  adjusted: boolean | null;
}

type CacheEntry = { state: 'pending'; promise: Promise<Fetched> } | { state: 'done'; data: Fetched };

const cache = new Map<string, CacheEntry>();

/** Test seam: empties the in-memory cache. */
export function __resetDailyLevelsCache(): void {
  cache.clear();
}

function load(key: string, symbol: string): Promise<Fetched> {
  const hit = cache.get(key);
  if (hit?.state === 'done') return Promise.resolve(hit.data);
  if (hit?.state === 'pending') return hit.promise;
  const promise = api.getCandlesWithMeta(symbol).then(
    res => {
      if (!res || !Array.isArray(res.candles)) throw new Error('candles: not a list');
      const data: Fetched = { candles: res.candles, adjusted: res.adjusted ?? null };
      cache.set(key, { state: 'done', data });
      return data;
    },
    err => {
      cache.delete(key);
      throw err;
    },
  );
  // A rejection after a later success is impossible; this only stops an
  // unhandled-rejection report when no mount is waiting.
  promise.catch(() => {});
  cache.set(key, { state: 'pending', promise });
  return promise;
}

type Reply = { key: string; data: Fetched | null };

type Base =
  | { ok: false; reason: DailyLevelsReason }
  | { ok: true; bars: Candle[]; atr: number; zones: Zone[] };

const unavailable = (reason: DailyLevelsReason): DailyLevels => ({ status: 'unavailable', reason });

export function useDailyLevels(
  symbol: string,
  livePrice: number | null,
  candlesSymbol: string | null,
): DailyLevels {
  const settings = useLevelsStore(s => s.settings);
  const sym = symbol.trim().toUpperCase();
  const todayEt = todayEtString(new Date());
  const key = `${sym}|${todayEt}`;
  const [reply, setReply] = useState<Reply | null>(null);

  useEffect(() => {
    if (!sym || cache.get(key)?.state === 'done') return;
    let active = true;
    load(key, sym).then(
      data => { if (active) setReply({ key, data }); },
      () => { if (active) setReply({ key, data: null }); },
    );
    return () => { active = false; };
  }, [key, sym]);

  const hit = cache.get(key);
  // `undefined` = still loading; `null` = the request failed.
  const data: Fetched | null | undefined =
    hit?.state === 'done' ? hit.data : reply?.key === key ? reply.data : undefined;

  const base = useMemo<Base | null>(() => {
    if (data === undefined) return null;
    if (data === null) return { ok: false, reason: 'fetch error' };
    if (data.adjusted === true) return { ok: false, reason: 'adjusted data' };
    if (data.adjusted !== false) return { ok: false, reason: 'adjustment unknown' };
    const bars = completedDailyBars(data.candles, todayEt);
    if (bars.length < MIN_DAILY_BARS) return { ok: false, reason: 'too few bars' };
    const atr = dailyAtr(bars);
    if (atr === null) return { ok: false, reason: 'no ATR' };
    const pivots = findPivots(bars, settings.pivotSide);
    const zones = buildZones(pivots, atr, {
      clusterAtr: settings.clusterAtr,
      minPivots: settings.minPivots,
      halfLifeBars: settings.halfLifeBars,
    });
    return { ok: true, bars, atr, zones };
  }, [data, todayEt, settings]);

  return useMemo<DailyLevels>(() => {
    if (!sym || candlesSymbol === null || candlesSymbol.trim().toUpperCase() !== sym) return unavailable('symbol mismatch');
    if (base === null) return unavailable('loading');
    if (!base.ok) return unavailable(base.reason);
    if (livePrice === null || !Number.isFinite(livePrice) || livePrice <= 0) return unavailable('no live price');
    const scale = checkScale(base.bars, livePrice);
    if (!scale.ok) return unavailable(scale.reason);
    const named = nameZones(base.zones, livePrice);
    const { shown, hiddenCount } = selectVisible(named, livePrice, base.atr, {
      windowAtr: settings.windowAtr,
      shownPerSide: settings.shownPerSide,
    });
    return {
      status: 'ok',
      zones: markDrawn(named, shown),
      shown,
      hiddenCount,
      atr: base.atr,
      lastDailyClose: base.bars[base.bars.length - 1].close,
    };
  }, [sym, candlesSymbol, base, livePrice, settings]);
}
