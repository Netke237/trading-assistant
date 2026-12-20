/**
 * CHART-LEVELS-ATR T4: entry-price anchor (D14/G2), target inputs for
 * ChartLevels (D6/D7/D8), and clearing multiple-based lines on a symbol
 * change (D13). Plan: docs/superpowers/plans/2026-12-09-chart-levels-atr-targets-plan.md.
 */
import { act, renderHook } from '@testing-library/react';
import type { PortfolioPosition } from '@/types/domain';
import type { DailyLevels } from '@/lib/useDailyLevels';
import { useLevelsStore } from '@/lib/levelsStore';
import { usePortfolioStore } from '@/lib/portfolioStore';
import { buildTargetLines } from '@/lib/chartTargets';
import { buildTargetInputs, entryAnchorFor, targetBasis, useLevelTargets } from '@/lib/levelTargets';

function position(over: Partial<PortfolioPosition>): PortfolioPosition {
  return {
    symbol: 'AAA',
    contract: 'AAA|STOCK',
    direction: 'Bullish',
    entryDate: '2026-12-01',
    expiry: '2027-01-15',
    dteRemaining: 30,
    dteTotal: 45,
    entryPrice: 95,
    currentPrice: 100,
    pnlDollar: 0,
    pnlPct: 0,
    stop: null,
    targets: [],
    status: 'pass',
    recId: 'r1',
    ...over,
  } as PortfolioPosition;
}

const OK: DailyLevels = {
  status: 'ok',
  zones: [],
  shown: [],
  hiddenCount: 3,
  atr: 2,
  lastDailyClose: 100,
};

describe('entryAnchorFor (D14, G2)', () => {
  it('uses entryPrice for a stock position', () => {
    expect(entryAnchorFor([position({ entryPrice: 95 })], 'AAA', 100)).toBe(95);
  });

  it('uses entryStockPrice for an option position, never the premium', () => {
    const opt = position({ contract: 'AAA 100C 01/15', entryPrice: 3.2, entryStockPrice: 97.5 });
    expect(entryAnchorFor([opt], 'aaa', 100)).toBe(97.5);
  });

  it('offers nothing for a legacy option row without entryStockPrice', () => {
    const legacy = position({ contract: 'AAA 100C 01/15', entryPrice: 3.2, entryStockPrice: null });
    expect(entryAnchorFor([legacy], 'AAA', 100)).toBeNull();
    const missing = position({ contract: 'AAA 100C 01/15', entryPrice: 3.2 });
    expect(entryAnchorFor([missing], 'AAA', 100)).toBeNull();
  });

  it('offers nothing without a position, without a last close, or outside 0.2-5x', () => {
    expect(entryAnchorFor([], 'AAA', 100)).toBeNull();
    expect(entryAnchorFor([position({ symbol: 'BBB' })], 'AAA', 100)).toBeNull();
    expect(entryAnchorFor([position({ entryPrice: 95 })], 'AAA', null)).toBeNull();
    expect(entryAnchorFor([position({ entryPrice: 19 })], 'AAA', 100)).toBeNull();
    expect(entryAnchorFor([position({ entryPrice: 501 })], 'AAA', 100)).toBeNull();
    expect(entryAnchorFor([position({ entryPrice: NaN })], 'AAA', 100)).toBeNull();
  });

  it('offers nothing when two positions on the symbol disagree on the entry', () => {
    const a = position({ entryPrice: 95, recId: 'a' });
    const b = position({ entryPrice: 90, recId: 'b' });
    expect(entryAnchorFor([a, b], 'AAA', 100)).toBeNull();
    expect(entryAnchorFor([a, { ...a, recId: 'c' }], 'AAA', 100)).toBe(95);
  });
});

describe('buildTargetInputs (D6, D8)', () => {
  it('lists saved prices and two lines per multiple, from the last close or the entry', () => {
    const out = buildTargetInputs(
      'aaa',
      { AAA: [110], BBB: [50] },
      [
        { id: 'l1', symbol: 'AAA', multiple: 2, anchor: 'close' },
        { id: 'l2', symbol: 'AAA', multiple: 1, anchor: 'entry' },
        { id: 'l3', symbol: 'BBB', multiple: 1, anchor: 'close' },
      ],
      targetBasis(OK, 100),
      95,
    );
    expect(out).toEqual([
      { id: 'saved-110', price: 110, source: 'saved' },
      { id: 'l1-up', price: 104, source: 'multiple' },
      { id: 'l1-down', price: 96, source: 'multiple' },
      { id: 'l2-up', price: 97, source: 'multiple' },
      { id: 'l2-down', price: 93, source: 'multiple' },
    ]);
  });

  it('anchors close multiples to livePrice P, not yesterday lastDailyClose, so labels match the multiple', () => {
    // Reproduces the AAPL review defect: yesterday close 100, live price 102.6, ATR 2.
    // A 2x multiple from P must land at 106.60 (+2.0 ATR) and 98.60 (-2.0 ATR), not 104 / 96 (-3.3 / +0.7 ATR).
    const lines = [{ id: 'l1', symbol: 'AAA', multiple: 2, anchor: 'close' as const }];
    const inputs = buildTargetInputs('AAA', {}, lines, targetBasis(OK, 102.6), null);
    expect(inputs).toEqual([
      { id: 'l1-up', price: 106.6, source: 'multiple' },
      { id: 'l1-down', price: 98.6, source: 'multiple' },
    ]);
    const built = buildTargetLines(OK, 102.6, inputs);
    expect(built.lines.map(l => l.label)).toEqual([
      '106.60 · +2.0 ATR · clear',
      '98.60 · -2.0 ATR · clear',
    ]);
  });

  it('gives a null price to multiples when levels are unavailable, live price is null (for close), or entry is gone', () => {
    const lines = [
      { id: 'l1', symbol: 'AAA', multiple: 2, anchor: 'close' as const },
      { id: 'l2', symbol: 'AAA', multiple: 1, anchor: 'entry' as const },
    ];
    const down: DailyLevels = { status: 'unavailable', reason: 'loading' };
    expect(buildTargetInputs('AAA', {}, lines, targetBasis(down, 100), 95).map(t => t.price)).toEqual([null, null, null, null]);
    expect(buildTargetInputs('AAA', {}, lines, targetBasis(OK, 100), null).map(t => t.price)).toEqual([104, 96, null, null]);
    expect(buildTargetInputs('AAA', {}, lines, targetBasis(OK, null), 95).map(t => t.price)).toEqual([null, null, 97, 93]);
  });
});

describe('useLevelTargets (D13)', () => {
  beforeEach(() => {
    localStorage.clear();
    usePortfolioStore.setState({ positions: [] });
    useLevelsStore.setState({ hydrated: true, lines: [], savedTargets: {} });
  });

  it('does not clear multiples on a casing/whitespace-only symbol change', () => {
    const { rerender } = renderHook(({ sym }) => useLevelTargets(sym, OK, 100), {
      initialProps: { sym: 'aaa' },
    });
    act(() => {
      useLevelsStore.getState().addLine('AAA', 2, 'close');
    });
    rerender({ sym: ' AAA ' });
    expect(useLevelsStore.getState().lines).toHaveLength(1);
  });

  it('clears multiple-based lines on every symbol change, keeps saved prices', () => {
    const { result, rerender } = renderHook(({ sym }) => useLevelTargets(sym, OK, 100), {
      initialProps: { sym: 'AAA' },
    });
    act(() => {
      useLevelsStore.getState().addLine('AAA', 2, 'close');
      useLevelsStore.getState().addSavedTarget('AAA', 110);
    });
    expect(result.current.targets.map(t => t.id)).toEqual(['saved-110', expect.stringMatching(/-up$/), expect.stringMatching(/-down$/)]);

    rerender({ sym: 'BBB' });
    expect(useLevelsStore.getState().lines).toEqual([]);
    expect(useLevelsStore.getState().savedTargets).toEqual({ AAA: [110] });

    rerender({ sym: 'AAA' });
    expect(result.current.targets).toEqual([{ id: 'saved-110', price: 110, source: 'saved' }]);
  });

  it('returns the entry anchor from an open position', () => {
    usePortfolioStore.setState({ positions: [position({ contract: 'AAA 100C 01/15', entryPrice: 3, entryStockPrice: 98 })] });
    const { result } = renderHook(() => useLevelTargets('AAA', OK, 100));
    expect(result.current.entryAnchor).toBe(98);
  });

  it('keeps the targets array identity while nothing it depends on changes', () => {
    const { result, rerender } = renderHook(({ lv }) => useLevelTargets('AAA', lv, 100), { initialProps: { lv: OK } });
    const first = result.current.targets;
    rerender({ lv: { ...OK } });
    expect(result.current.targets).toBe(first);
  });
});
