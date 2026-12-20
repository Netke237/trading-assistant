/**
 * CHART-LEVELS-ATR T4: the Levels wiring in ChartWorkspace (D13, D15 of
 * docs/superpowers/plans/2026-12-09-chart-levels-atr-targets-plan.md).
 * The chart canvas, the WebSocket and the daily-levels fetch are mocked; the
 * test reads what ChartWorkspace hands to useDailyLevels.
 */
import { act, render, screen } from '@testing-library/react';
import type { WSMessage } from '@/lib/chartWS';
import { useChartStore } from '@/lib/chartStore';
import { useLevelsStore } from '@/lib/levelsStore';
import { useDailyLevels } from '@/lib/useDailyLevels';
import ChartWorkspace from '../index';

type Handler = (msg: WSMessage) => void;
const mockClients: { symbol: string; handlers: Handler[] }[] = [];

jest.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams('') }));
jest.mock('@/lib/api', () => ({
  api: new Proxy({}, { get: () => () => Promise.resolve([]) }),
}));
jest.mock('@/lib/chartWS', () => ({
  ChartWSClient: class {
    handlers: Handler[] = [];
    constructor(public symbol: string) { mockClients.push(this); }
    onStateChange() {}
    onMessage(h: Handler) { this.handlers.push(h); return () => {}; }
    connect() {}
    destroy() {}
  },
}));
jest.mock('@/lib/useDailyLevels', () => ({
  useDailyLevels: jest.fn(() => ({ status: 'unavailable', reason: 'loading' })),
}));
jest.mock('@/components/organisms/ChartPane', () => ({ __esModule: true, default: () => null }));
jest.mock('@/components/organisms/ChartRightPanel', () => ({ __esModule: true, default: () => null }));

const mockLevels = useDailyLevels as jest.Mock;

function lastLevelsCall(): unknown[] {
  return mockLevels.mock.calls[mockLevels.mock.calls.length - 1];
}

function emitHistory(close: number) {
  const client = mockClients[mockClients.length - 1];
  act(() => {
    for (const h of client.handlers) {
      h({ type: 'history', candles: [{ time: 1, open: close, high: close, low: close, close, volume: 1 }] } as WSMessage);
    }
  });
}

beforeEach(() => {
  mockClients.length = 0;
  mockLevels.mockClear();
  localStorage.clear();
  useChartStore.setState({ symbol: 'AAA', interval: '1D' });
  useLevelsStore.setState({ hydrated: true, lines: [], savedTargets: {} });
});

it('tags the candles with the symbol of the history message that set them', () => {
  render(<ChartWorkspace />);
  expect(lastLevelsCall()).toEqual(['AAA', null, null]);

  emitHistory(101);
  expect(lastLevelsCall()).toEqual(['AAA', 101, 'AAA']);

  act(() => { useChartStore.setState({ symbol: 'BBB' }); });
  // Old candles are still on screen, still tagged AAA: useDailyLevels reports a mismatch.
  expect(lastLevelsCall()).toEqual(['BBB', 101, 'AAA']);

  emitHistory(55);
  expect(lastLevelsCall()).toEqual(['BBB', 55, 'BBB']);
});

it('clears multiple-based lines when the symbol changes', () => {
  render(<ChartWorkspace />);
  act(() => { useLevelsStore.getState().addLine('AAA', 2, 'close'); });
  expect(useLevelsStore.getState().lines).toHaveLength(1);
  act(() => { useChartStore.setState({ symbol: 'BBB' }); });
  expect(useLevelsStore.getState().lines).toEqual([]);
});

it('disables the Levels button until the levels store is hydrated', () => {
  useLevelsStore.setState({ hydrated: false });
  render(<ChartWorkspace />);
  expect(screen.getByRole('button', { name: 'Levels' })).toBeDisabled();
  act(() => { useLevelsStore.setState({ hydrated: true }); });
  expect(screen.getByRole('button', { name: 'Levels' })).toBeEnabled();
});

it('includes hidden lines in the Levels button tooltip when ok or unavailable', () => {
  mockLevels.mockReturnValue({
    status: 'ok',
    zones: [],
    shown: [],
    hiddenCount: 2,
    atr: 2,
    lastDailyClose: 100,
  });
  useLevelsStore.setState({ hydrated: true, lines: [], savedTargets: { AAA: [600] } });
  render(<ChartWorkspace />);
  emitHistory(100);
  expect(screen.getByRole('button', { name: 'Levels' })).toHaveAttribute(
    'title',
    '2 zones hidden · 1 line hidden',
  );

  act(() => {
    mockLevels.mockReturnValue({ status: 'unavailable', reason: 'symbol mismatch' });
    useChartStore.setState({ symbol: 'AAA', interval: '1W' });
  });
  expect(screen.getByRole('button', { name: 'Levels' })).toHaveAttribute(
    'title',
    'levels unavailable (symbol mismatch) · 1 line hidden',
  );
});
