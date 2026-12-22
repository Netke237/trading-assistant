'use client';
/**
 * Target-line inputs for the /chart Levels feature (CHART-LEVELS-ATR, ticket T4).
 * Decisions D6, D7, D8, D13, D14 of docs/superpowers/plans/2026-12-09-chart-levels-atr-targets-plan.md.
 *
 * `entryAnchorFor` picks the entry-price anchor (D14, G2): a stock position
 * (`contract` ends in "|STOCK") uses `entryPrice`; an option position uses
 * `entryStockPrice` (the underlying at entry), never `entryPrice`, which is
 * the option premium there. A legacy option row without `entryStockPrice`
 * gives no anchor. The value must be finite, above 0 and inside 0.2-5x of the
 * last daily close. When several open positions on the symbol give different
 * values (or any gives none), there is no single entry, so none is offered.
 *
 * `buildTargetInputs` turns the symbol's saved prices and multiple-based lines
 * into ChartLevels inputs: one input per saved price, two per multiple (up and
 * down, D6). A `'close'` multiple is anchored to the chart's live price `P`
 * (matching D12 labels), never yesterday's completed daily close; the D14
 * 0.2-5x window still checks against `lastDailyClose`. A multiple's price comes
 * from `priceFromMultiple` and is null (not drawn, counted as hidden) when
 * levels are unavailable, when its anchor is null (no live price or no valid
 * entry), or when the result fails D14.
 *
 * `useLevelTargets` wires both to the stores, keeps the targets array
 * identity stable (ChartLevels re-attaches when it changes), and clears the
 * multiple-based lines whenever the symbol changes (D13).
 */
import { useEffect, useMemo, useRef } from 'react';
import type { PortfolioPosition } from '@/types/domain';
import { normalizeSymbolKey, priceFromMultiple, priceInWindow, type TargetLineInput } from './chartTargets';
import { useLevelsStore, type MultipleLine } from './levelsStore';
import { usePortfolioStore } from './portfolioStore';
import type { DailyLevels } from './useDailyLevels';

export function entryAnchorFor(
  positions: PortfolioPosition[],
  symbol: string,
  lastClose: number | null,
): number | null {
  const key = normalizeSymbolKey(symbol);
  if (key === null || lastClose === null) return null;
  const mine = positions.filter(p => normalizeSymbolKey(p.symbol) === key);
  if (mine.length === 0) return null;
  const values = mine.map(p =>
    typeof p.contract === 'string' && p.contract.endsWith('|STOCK') ? p.entryPrice : p.entryStockPrice,
  );
  const first = values[0];
  if (typeof first !== 'number' || !priceInWindow(first, lastClose)) return null;
  return values.every(v => v === first) ? first : null;
}

/** The numbers a multiple needs; each is null when levels are not `ok`. */
export interface TargetBasis {
  atr: number | null;
  /** Last completed daily close: the reference of the D14 0.2-5x window. */
  lastClose: number | null;
  /** The chart's live price P (D12): the 'close' anchor of a multiple (D6). */
  livePrice: number | null;
}

export function targetBasis(levels: DailyLevels, livePrice: number | null): TargetBasis {
  if (levels.status !== 'ok') return { atr: null, lastClose: null, livePrice: null };
  const live = livePrice !== null && Number.isFinite(livePrice) && livePrice > 0 ? livePrice : null;
  return { atr: levels.atr, lastClose: levels.lastDailyClose, livePrice: live };
}

export function buildTargetInputs(
  symbol: string,
  savedTargets: Record<string, number[]>,
  lines: MultipleLine[],
  basis: TargetBasis,
  entryAnchor: number | null,
): TargetLineInput[] {
  const key = normalizeSymbolKey(symbol);
  if (key === null) return [];
  const { atr, lastClose, livePrice } = basis;
  const saved: TargetLineInput[] = (savedTargets[key] ?? []).map(p => ({
    id: `saved-${p}`, price: p, source: 'saved',
  }));
  const multiples = lines
    .filter(l => l.symbol === key)
    .flatMap((l): TargetLineInput[] => {
      const anchor = l.anchor === 'entry' ? entryAnchor : livePrice;
      const at = (dir: 'up' | 'down') =>
        anchor === null || lastClose === null ? null : priceFromMultiple(anchor, atr, l.multiple, dir, lastClose);
      return [
        { id: `${l.id}-up`, price: at('up'), source: 'multiple' },
        { id: `${l.id}-down`, price: at('down'), source: 'multiple' },
      ];
    });
  return [...saved, ...multiples];
}

export function useLevelTargets(
  symbol: string,
  levels: DailyLevels,
  livePrice: number | null,
): { targets: TargetLineInput[]; entryAnchor: number | null } {
  const savedTargets = useLevelsStore(s => s.savedTargets);
  const lines = useLevelsStore(s => s.lines);
  const positions = usePortfolioStore(s => s.positions);
  const { atr, lastClose, livePrice: live } = targetBasis(levels, livePrice);

  const normalizedSymbol = normalizeSymbolKey(symbol) ?? symbol.trim().toUpperCase();
  const prevSymbol = useRef(normalizedSymbol);
  useEffect(() => {
    if (prevSymbol.current === normalizedSymbol) return;
    prevSymbol.current = normalizedSymbol;
    useLevelsStore.getState().clearLines();
  }, [normalizedSymbol]);

  const entryAnchor = useMemo(
    () => entryAnchorFor(positions, symbol, lastClose),
    [positions, symbol, lastClose],
  );
  const targets = useMemo(
    () => buildTargetInputs(symbol, savedTargets, lines, { atr, lastClose, livePrice: live }, entryAnchor),
    [symbol, savedTargets, lines, atr, lastClose, live, entryAnchor],
  );
  return { targets, entryAnchor };
}
