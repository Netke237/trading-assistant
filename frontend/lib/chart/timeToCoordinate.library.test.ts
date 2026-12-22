import type { UTCTimestamp } from 'lightweight-charts';
import { nyWallToUnix } from './futureTime';

// The real library, not the manual mock in __mocks__: `buildChartTimeMapper` relies on
// this answer for times that are not on the chart.
it('lightweight-charts returns no coordinate for a time that is not exactly a candle time', () => {
  window.matchMedia = () => ({ matches: false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} }) as unknown as MediaQueryList;
  // The package ships ES modules only, which this Jest setup cannot load; the standalone
  // build of the same version puts the library on `window`.
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  require('../../node_modules/lightweight-charts/dist/lightweight-charts.standalone.development.js');
  const lib = (window as unknown as { LightweightCharts: typeof import('lightweight-charts') }).LightweightCharts;
  // jsdom has no canvas; the time scale does not need one.
  HTMLCanvasElement.prototype.getContext = () => null;
  const el = document.createElement('div');
  document.body.appendChild(el);
  const chart = lib.createChart(el, { width: 600, height: 300 });
  const times = [10, 11, 12].map((h) => nyWallToUnix(2026, 12, 18, h, 30) as UTCTimestamp);
  chart.addSeries(lib.CandlestickSeries).setData(times.map((time) => ({ time, open: 1, high: 2, low: 1, close: 2 })));

  expect(chart.timeScale().timeToCoordinate(times[1])).not.toBeNull();
  expect(chart.timeScale().timeToCoordinate((times[1] + 900) as UTCTimestamp)).toBeNull();

  chart.remove();
  el.remove();
});
