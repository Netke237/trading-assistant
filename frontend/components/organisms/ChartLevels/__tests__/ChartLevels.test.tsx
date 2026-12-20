import { render } from '@testing-library/react';
import type { IChartApi, ISeriesApi } from 'lightweight-charts';
import type { MarkedZone } from '@/lib/chartLevels';
import type { DailyLevels } from '@/lib/useDailyLevels';
import { LevelZonePrimitive } from '@/lib/chartPrimitives/LevelZonePrimitive';
import { TargetLinePrimitive } from '@/lib/chartPrimitives/TargetLinePrimitive';
import type { TargetLineInput } from '@/lib/chartTargets';
import { ChartLevels } from '../index';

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

  it.each(['symbol mismatch', 'loading'] as const)(
    'withholds saved lines while levels are %s',
    (reason) => {
      const series = mockSeries();
      render(
        <ChartLevels
          chart={chart}
          mainSeries={series as unknown as ISeriesApi<'Candlestick'>}
          levels={{ status: 'unavailable', reason }}
          livePrice={100}
          targets={[{ id: 's1', price: 110, source: 'saved' }]}
          visible
        />,
      );
      expect(series.attachPrimitive).not.toHaveBeenCalled();
    },
  );

  it('draws nothing without a chart or series', () => {
    const series = mockSeries();
    render(<ChartLevels chart={null} mainSeries={null} levels={OK} livePrice={100} targets={targets} visible />);
    expect(series.attachPrimitive).not.toHaveBeenCalled();
  });
});
