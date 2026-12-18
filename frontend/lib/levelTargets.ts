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
 * down, D6). A multiple's price comes from `priceFromMultiple` and is null
 * (not drawn, counted as hidden) when levels are unavailable, when its anchor
 * is the entry and there is no valid entry, or when the result fails D14.
 *
 * `useLevelTargets` wires both to the stores, keeps the targets array
 * identity stable (ChartLevels re-attaches when it changes), and clears the
 * multiple-based lines whenever the symbol changes (D13).
 */
import { useEffect, useMemo, useRef } from 'react';
import type { PortfolioPosition } from '@/types/domain';
import { normalizeSymbolKey, priceFromMultiple, priceInWindow } from './chartTargets';
import { useLevelsStore, type MultipleLine } from './levelsStore';
import { usePortfolioStore } from './portfolioStore';
import type { DailyLevels } from './useDailyLevels';

/** Same shape as ChartLevels' `TargetLineInput`. */
export interface LevelTargetInput {
  id: string;
  price: number | null;
  source: 'saved' | 'multiple';
}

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

export function buildTargetInputs(
  symbol: string,
  savedTargets: Record<string, number[]>,
  lines: MultipleLine[],
  levels: DailyLevels,
  entryAnchor: number | null,
): LevelTargetInput[] {
  const key = normalizeSymbolKey(symbol);
  if (key === null) return [];
  const atr = levels.status === 'ok' ? levels.atr : null;
  const lastClose = levels.status === 'ok' ? levels.lastDailyClose : null;
  return buildInputs(key, savedTargets, lines, atr, lastClose, entryAnchor);
}

function buildInputs(
  key: string,
  savedTargets: Record<string, number[]>,
  lines: MultipleLine[],
  atr: number | null,
  lastClose: number | null,
  entryAnchor: number | null,
): LevelTargetInput[] {
  const saved: LevelTargetInput[] = (savedTargets[key] ?? []).map(p => ({
    id: `saved-${p}`, price: p, source: 'saved',
  }));
  const multiples = lines
    .filter(l => l.symbol === key)
    .flatMap((l): LevelTargetInput[] => {
      const anchor = l.anchor === 'entry' ? entryAnchor : lastClose;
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
): { targets: LevelTargetInput[]; entryAnchor: number | null } {
  const savedTargets = useLevelsStore(s => s.savedTargets);
  const lines = useLevelsStore(s => s.lines);
  const positions = usePortfolioStore(s => s.positions);
  const key = normalizeSymbolKey(symbol);
  const atr = levels.status === 'ok' ? levels.atr : null;
  const lastClose = levels.status === 'ok' ? levels.lastDailyClose : null;

  const prevSymbol = useRef(symbol);
  useEffect(() => {
    if (prevSymbol.current === symbol) return;
    prevSymbol.current = symbol;
    useLevelsStore.getState().clearLines();
  }, [symbol]);

  const entryAnchor = useMemo(
    () => entryAnchorFor(positions, symbol, lastClose),
    [positions, symbol, lastClose],
  );
  const targets = useMemo(
    () => (key === null ? [] : buildInputs(key, savedTargets, lines, atr, lastClose, entryAnchor)),
    [key, savedTargets, lines, atr, lastClose, entryAnchor],
  );
  return { targets, entryAnchor };
}
