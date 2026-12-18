import { render } from '@testing-library/react';
import type { IChartApi, ISeriesApi } from 'lightweight-charts';
import type { MarkedZone } from '@/lib/chartLevels';
import type { DailyLevels } from '@/lib/useDailyLevels';
import { LevelZonePrimitive } from '@/lib/chartPrimitives/LevelZonePrimitive';
import { TargetLinePrimitive } from '@/lib/chartPrimitives/TargetLinePrimitive';
import { ChartLevels, buildTargetLines, type TargetLineInput } from '../index';

function zone(low: number, high: number, name: string, drawn: boolean, strength = 1): MarkedZone {
  const side = name[0] as 'R' | 'S';
  return { low, high, name, side, distance: side === 'R' ? low - 100 : 100 - high, pivotCount: 2, strength, drawn };
}

const R1 = zone(104, 105, 'R1', true, 2);
const R2 = zone(130, 131, 'R2', false, 0.5);
const S1 = zone(95, 96, 'S1', true, 1);

const OK: DailyLevels = {
  status: 'ok',
  zones: [S1, R1, R2],
  shown: [S1, R1],
  hiddenCount: 1,
  atr: 2,
  lastDailyClose: 100,
};

const UNAVAILABLE: DailyLevels = { status: 'unavailable', reason: 'symbol mismatch' };

function mockSeries() {
  return { attachPrimitive: jest.fn(), detachPrimitive: jest.fn() };
}

const chart = {} as IChartApi;

describe('buildTargetLines', () => {
  it('labels a target with its ATR distance and the D12 verdict over all zones', () => {
    const out = buildTargetLines(OK, 100, [
      { id: 'a', price: 106, source: 'multiple' },
      { id: 'b', price: 140, source: 'saved' },
      { id: 'c', price: 102, source: 'multiple' },
    ]);
    expect(out.hiddenCount).toBe(0);
    expect(out.lines.map(l => l.label)).toEqual([
      '106.00 · +3.0 ATR · blocked by R1 104-105',
      '140.00 · +20.0 ATR · blocked by R1 104-105 · saved',
      '102.00 · +1.0 ATR · clear, 1.0 ATR to R1 104-105',
    ]);
  });

  it('names a zone that is not drawn', () => {
    const levels: DailyLevels = { ...OK, zones: [S1, { ...R1, drawn: false }, R2], shown: [S1] };
    const out = buildTargetLines(levels, 100, [{ id: 'a', price: 106, source: 'multiple' }]);
    expect(out.lines[0].label).toBe('106.00 · +3.0 ATR · blocked by R1 104-105 (not drawn)');
  });

  it('hides a null price and a price outside 0.2-5x the last daily close', () => {
    const out = buildTargetLines(OK, 100, [
      { id: 'a', price: null, source: 'multiple' },
      { id: 'b', price: 501, source: 'saved' },
      { id: 'c', price: 19.99, source: 'saved' },
      { id: 'd', price: Number.NaN, source: 'saved' },
      { id: 'e', price: 120, source: 'saved' },
    ]);
    expect(out.lines.map(l => l.id)).toEqual(['e']);
    expect(out.hiddenCount).toBe(4);
  });

  it('when levels are unavailable: saved prices show n/a, multiple-based lines are not drawn', () => {
    const out = buildTargetLines(UNAVAILABLE, 100, [
      { id: 'a', price: 106, source: 'multiple' },
      { id: 'b', price: 112.5, source: 'saved' },
    ]);
    expect(out.lines).toEqual([{ id: 'b', price: 112.5, source: 'saved', label: '112.50 · n/a · saved' }]);
    expect(out.hiddenCount).toBe(1);
  });
});

describe('ChartLevels', () => {
  const targets: TargetLineInput[] = [{ id: 'a', price: 106, source: 'multiple' }];

  it('attaches one band per shown zone and one line per drawable target on mount', () => {
    const series = mockSeries();
    render(
      <ChartLevels chart={chart} mainSeries={series as unknown as ISeriesApi<'Candlestick'>}
        levels={OK} livePrice={100} targets={targets} visible />,
    );
    const attached = series.attachPrimitive.mock.calls.map(c => c[0]);
    expect(attached.filter(p => p instanceof LevelZonePrimitive)).toHaveLength(2);
    expect(attached.filter(p => p instanceof TargetLinePrimitive)).toHaveLength(1);
  });

  it('detaches everything it attached on unmount', () => {
    const series = mockSeries();
    const { unmount } = render(
      <ChartLevels chart={chart} mainSeries={series as unknown as ISeriesApi<'Candlestick'>}
        levels={OK} livePrice={100} targets={targets} visible />,
    );
    const attached = series.attachPrimitive.mock.calls.map(c => c[0]);
    unmount();
    const detached = series.detachPrimitive.mock.calls.map(c => c[0]);
    expect(detached).toHaveLength(attached.length);
    for (const p of attached) expect(detached).toContain(p);
  });

  it('on a symbol change (levels become unavailable) the old zones and lines are detached and none redrawn', () => {
    const series = mockSeries();
    const s = series as unknown as ISeriesApi<'Candlestick'>;
    const { rerender } = render(
      <ChartLevels chart={chart} mainSeries={s} levels={OK} livePrice={100} targets={targets} visible />,
    );
    const first = series.attachPrimitive.mock.calls.map(c => c[0]);
    series.attachPrimitive.mockClear();
    rerender(<ChartLevels chart={chart} mainSeries={s} levels={UNAVAILABLE} livePrice={400} targets={[]} visible />);
    const detached = series.detachPrimitive.mock.calls.map(c => c[0]);
    for (const p of first) expect(detached).toContain(p);
    expect(series.attachPrimitive).not.toHaveBeenCalled();
  });

  it('draws nothing when not visible', () => {
    const series = mockSeries();
    render(
      <ChartLevels chart={chart} mainSeries={series as unknown as ISeriesApi<'Candlestick'>}
        levels={OK} livePrice={100} targets={targets} visible={false} />,
    );
    expect(series.attachPrimitive).not.toHaveBeenCalled();
  });

  it('draws nothing without a chart or series', () => {
    const series = mockSeries();
    render(<ChartLevels chart={null} mainSeries={null} levels={OK} livePrice={100} targets={targets} visible />);
    expect(series.attachPrimitive).not.toHaveBeenCalled();
  });
});
