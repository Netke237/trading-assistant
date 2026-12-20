/**
 * ANALYSIS-REDESIGN-P1 T9 — the optional valuation overlay on the shared chart.
 * Pins: button only with the prop, toggle adds/removes three stepped lines and
 * the P/E pane, 1Y/3Y/5Y switch the series without anything new being fetched,
 * absent / null readings become a gap (whitespace item) and never a zero, the
 * legend and the footnote wording.
 */
import '@testing-library/jest-dom';
import { fireEvent, render, screen } from '@testing-library/react';
import { createChart } from 'lightweight-charts';
import { CandlestickChart } from '..';
import type { Valuation, ValuationWindow } from '@/lib/api';
import type { Candle } from '@/types/chart';

jest.mock('lightweight-charts', () => ({
  ...jest.requireActual('../../../../__mocks__/lightweight-charts.js'),
  LineStyle: { Dashed: 2 },
}));

const candles: Candle[] = ['2026-12-10', '2026-12-11', '2026-12-14', '2026-12-15'].map((time) => ({
  time, open: 10, high: 11, low: 9, close: 10, volume: 100,
}));

function win(years: number, over: Partial<ValuationWindow> = {}): ValuationWindow {
  return {
    years, available: true, reason: null, window_start: '2023-12-15', sample_start: '2023-12-15', sample_end: '2026-12-15',
    readings: 700, excluded_bars: 0, multiple_cap: 60, reference: 20, sigma: 0.2, k: 1, latest_reading_date: '2026-12-15',
    current: true, no_reading_reason: null,
    points: [
      { day: '2026-12-10', cheap: 8, fair: 10, rich: 12, pe: 18 },
      // 2026-12-11 absent: must be a gap
      { day: '2026-12-14', cheap: 9, fair: 11, rich: 13, pe: 21 },
      { day: '2026-12-15', cheap: 9.5, fair: 11.5, rich: 13.5, pe: 22 },
    ],
    ...over,
  };
}
function valuation(over: Partial<Valuation> = {}): Valuation {
  return {
    available: true, reason: null, reason_text: null, note: '', price_as_of: '2026-12-15', eps_as_of: '2026-11-05',
    stale_eps: false, latest_ttm_eps: 4.25, non_raw_bars: 0, splits: [], percentile: null,
    windows: [win(1, { reference: 15, points: [{ day: '2026-12-15', cheap: 1, fair: 2, rich: 3, pe: 15 }] }), win(3), win(5, { reference: 25 })],
    ...over,
  };
}

const chartObj = () => (createChart as jest.Mock).mock.results.at(-1)!.value;
const lineSeries = () => (chartObj().addSeries as jest.Mock).mock.calls
  .map((c, i) => ({ opts: c[1], pane: c[2] ?? 0, s: (chartObj().addSeries as jest.Mock).mock.results[i].value }))
  .filter((x) => x.opts.lineType === 1);

beforeEach(() => {
  (createChart as jest.Mock).mockClear();
  jest.spyOn(window, 'getComputedStyle').mockReturnValue({ getPropertyValue: () => '' } as unknown as CSSStyleDeclaration);
});

test('no valuation prop: no Valuation button and no extra series (default behaviour unchanged)', () => {
  render(<CandlestickChart data={candles} defaultIndicators={[]} />);
  expect(screen.queryByRole('button', { name: 'Valuation' })).toBeNull();
  expect(chartObj().addSeries).toHaveBeenCalledTimes(1);
});

test('button shows with the prop, toggles three stepped lines plus the P/E pane', () => {
  render(<CandlestickChart data={candles} defaultIndicators={[]} valuation={valuation()} />);
  expect(lineSeries()).toHaveLength(0);
  fireEvent.click(screen.getByRole('button', { name: 'Valuation' }));
  const lines = lineSeries();
  expect(lines.filter((l) => l.pane === 0)).toHaveLength(3);
  expect(chartObj().addPane).toHaveBeenCalledTimes(1);
  const pane = chartObj().addPane.mock.results[0].value;
  expect(pane.addSeries).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole('button', { name: 'Valuation' }));
  expect(chartObj().removeSeries).toHaveBeenCalledTimes(3);
  expect(chartObj().removePane).toHaveBeenCalledTimes(1);
});

test('an absent bar is a gap (whitespace item), never a zero; a null reading is a gap too', () => {
  const v = valuation();
  (v.windows[1].points[1] as unknown as { cheap: number | null }).cheap = null;
  render(<CandlestickChart data={candles} defaultIndicators={[]} valuation={v} />);
  fireEvent.click(screen.getByRole('button', { name: 'Valuation' }));
  const [cheap, fair, rich] = lineSeries().filter((l) => l.pane === 0).map((l) => l.s);
  for (const s of [cheap, fair, rich]) {
    const data = s.setData.mock.calls.at(-1)[0] as { time: string; value?: number }[];
    expect(data.map((d) => d.time)).toEqual(['2026-12-10', '2026-12-11', '2026-12-14', '2026-12-15']);
    expect(data.find((d) => d.time === '2026-12-11')).toEqual({ time: '2026-12-11' });
    expect(data.some((d) => d.value === 0)).toBe(false);
  }
  const cheapData = cheap.setData.mock.calls.at(-1)[0];
  expect(cheapData[2]).toEqual({ time: '2026-12-14' });
  expect(fair.setData.mock.calls.at(-1)[0][2]).toEqual({ time: '2026-12-14', value: 11 });
});

test('1Y/3Y/5Y switch the series from the data already given, with the P/E median following', () => {
  render(<CandlestickChart data={candles} defaultIndicators={[]} valuation={valuation()} />);
  fireEvent.click(screen.getByRole('button', { name: 'Valuation' }));
  const fair = lineSeries().filter((l) => l.pane === 0)[1].s;
  expect(fair.setData.mock.calls.at(-1)[0].find((d: { value?: number }) => d.value === 11)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: '1Y' }));
  const after = fair.setData.mock.calls.at(-1)[0] as { time: string; value?: number }[];
  expect(after.filter((d) => d.value !== undefined)).toEqual([{ time: '2026-12-15', value: 2 }]);
  const pe = chartObj().addPane.mock.results[0].value.addSeries.mock.results[0].value;
  expect(pe.createPriceLine).toHaveBeenLastCalledWith(expect.objectContaining({ price: 15, lineStyle: 2 }));
  expect(createChart).toHaveBeenCalledTimes(1);
});

test('legend and footnote', () => {
  render(<CandlestickChart data={candles} defaultIndicators={[]} valuation={valuation()} />);
  expect(screen.queryByTestId('valuation-legend')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Valuation' }));
  const legend = screen.getByTestId('valuation-legend');
  expect(legend).toHaveTextContent('2023-12-15 to 2026-12-15');
  expect(legend).toHaveTextContent('700 readings');
  expect(legend).toHaveTextContent('Cheap 9.50');
  expect(legend).toHaveTextContent('Fair 11.50');
  expect(legend).toHaveTextContent('Rich 13.50');
  expect(legend).toHaveTextContent('Trailing P/E 22.0');
  expect(legend).toHaveTextContent('Trailing EPS 4.25');
  expect(legend).not.toHaveTextContent('no reading since');
  const foot = screen.getByTestId('valuation-footnote');
  expect(foot).toHaveTextContent(/display convention/i);
  expect(foot).toHaveTextContent(/not a price target/i);
  expect(foot).toHaveTextContent(/not intrinsic value/i);
  expect(foot).toHaveTextContent(/not a backtest/i);
});

test('"no reading since" when the newest bar has no reading', () => {
  const v = valuation();
  v.windows[1] = win(3, { current: false, latest_reading_date: '2026-12-14', no_reading_reason: 'near_zero' });
  render(<CandlestickChart data={candles} defaultIndicators={[]} valuation={v} />);
  fireEvent.click(screen.getByRole('button', { name: 'Valuation' }));
  expect(screen.getByTestId('valuation-legend')).toHaveTextContent('no reading since 2026-12-14');
});

test('an unavailable window shows its reason and draws nothing for it', () => {
  const v = valuation();
  v.windows[2] = win(5, { available: false, reason: 'too_short', points: [], reference: null });
  render(<CandlestickChart data={candles} defaultIndicators={[]} valuation={v} />);
  fireEvent.click(screen.getByRole('button', { name: 'Valuation' }));
  fireEvent.click(screen.getByRole('button', { name: '5Y' }));
  expect(screen.getByTestId('valuation-legend')).toHaveTextContent('Not available');
  const fair = lineSeries().filter((l) => l.pane === 0)[1].s;
  expect((fair.setData.mock.calls.at(-1)[0] as { value?: number }[]).every((d) => d.value === undefined)).toBe(true);
});
