import { render } from '@testing-library/react';
import type { IChartApi, ISeriesApi } from 'lightweight-charts';
import DrawingOverlays from '.';
import type { Drawing } from '@/types/overlays';

type ToX = (time: number) => number | null;
const mockMade: ToX[] = [];
const mockSelected: ToX[] = [];

jest.mock('@/lib/chartPrimitives/TrendLinePrimitive', () => ({
  TrendLinePrimitive: class { constructor(_d: unknown, toX: ToX) { mockMade.push(toX); } update() {} },
}));
jest.mock('@/lib/chartPrimitives/SelectionPrimitive', () => ({
  SelectionPrimitive: class { constructor(_d: unknown, toX: ToX) { mockSelected.push(toX); } update() {} },
}));

it('gives each primitive a toX that knows the interval its drawing was drawn on', () => {
  const drawing: Drawing = {
    id: 't', symbol: 'SPY', interval: '1D', kind: 'trendline', points: [], color: '#fff', width: 1, createdAt: '',
  };
  const toX = jest.fn(() => 5);
  const series = { attachPrimitive: jest.fn(), detachPrimitive: jest.fn() } as unknown as ISeriesApi<'Candlestick'>;

  render(
    <DrawingOverlays chart={{} as IChartApi} mainSeries={series} drawings={[drawing]} selectedDrawing={drawing} toX={toX} />,
  );

  mockMade[0](123);
  mockSelected[0](456);
  expect(toX.mock.calls).toEqual([[123, '1D'], [456, '1D']]);
});
