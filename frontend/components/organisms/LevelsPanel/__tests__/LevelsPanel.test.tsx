/**
 * CHART-LEVELS-ATR T4: the Levels panel on /chart (D4, D6, D7, D8, D13, D14,
 * D15 of docs/superpowers/plans/2026-12-09-chart-levels-atr-targets-plan.md).
 */
import { fireEvent, render, screen, within } from '@testing-library/react';
import type { PortfolioPosition } from '@/types/domain';
import type { DailyLevels } from '@/lib/useDailyLevels';
import { useLevelsStore } from '@/lib/levelsStore';
import { usePortfolioStore } from '@/lib/portfolioStore';
import { useLevelTargets } from '@/lib/levelTargets';
import LevelsPanel from '../index';

const OK: DailyLevels = {
  status: 'ok',
  zones: [],
  shown: [],
  hiddenCount: 3,
  atr: 2,
  lastDailyClose: 100,
};

function Harness({ symbol = 'AAA', levels = OK }: { symbol?: string; levels?: DailyLevels }) {
  const { targets, entryAnchor } = useLevelTargets(symbol, levels, 100);
  return (
    <LevelsPanel
      symbol={symbol}
      levels={levels}
      livePrice={100}
      targets={targets}
      entryAnchor={entryAnchor}
      onClose={() => {}}
    />
  );
}

function position(over: Partial<PortfolioPosition>): PortfolioPosition {
  return {
    symbol: 'AAA', contract: 'AAA|STOCK', direction: 'Bullish', entryDate: '2026-12-01',
    expiry: '2027-01-15', dteRemaining: 30, dteTotal: 45, entryPrice: 95, currentPrice: 100,
    pnlDollar: 0, pnlPct: 0, stop: null, targets: [], status: 'pass', recId: 'r1', ...over,
  } as PortfolioPosition;
}

function anchorOptions(): string[] {
  return within(screen.getByLabelText('Anchor')).getAllByRole('option').map(o => o.textContent ?? '');
}

function typePrice(text: string) {
  fireEvent.change(screen.getByLabelText('Target price'), { target: { value: text } });
  fireEvent.click(screen.getByRole('button', { name: 'Add price' }));
}

beforeEach(() => {
  localStorage.clear();
  usePortfolioStore.setState({ positions: [] });
  useLevelsStore.setState({ hydrated: true, lines: [], savedTargets: {}, levelsVisible: false });
});

describe('LevelsPanel: typed price (D14)', () => {
  it.each([
    ['', 'enter a price'],
    ['0', 'enter a price above 0'],
    ['-5', 'enter a price above 0'],
    ['abc', 'enter a price above 0'],
    ['19.99', 'price must be between 0.2 and 5 times the last close'],
    ['500.01', 'price must be between 0.2 and 5 times the last close'],
  ])('rejects %p with "%s" and saves nothing', (text, message) => {
    render(<Harness />);
    typePrice(text);
    expect(screen.getByRole('alert')).toHaveTextContent(message);
    expect(useLevelsStore.getState().savedTargets).toEqual({});
  });

  it('saves a valid price rounded to 0.01 and lists it with a saved mark', () => {
    render(<Harness />);
    typePrice('110.456');
    expect(useLevelsStore.getState().savedTargets).toEqual({ AAA: [110.46] });
    const item = screen.getByRole('listitem');
    expect(item).toHaveTextContent('110.46');
    expect(item).toHaveTextContent('saved');
    fireEvent.click(within(item).getByRole('button', { name: /Remove/ }));
    expect(useLevelsStore.getState().savedTargets).toEqual({});
  });
});

describe('LevelsPanel: ATR multiples (D6, D14)', () => {
  it('adds a 2x multiple from the last close and removes it', () => {
    render(<Harness />);
    fireEvent.change(screen.getByLabelText('Multiple'), { target: { value: '2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add multiple' }));
    const lines = useLevelsStore.getState().lines;
    expect(lines).toEqual([expect.objectContaining({ symbol: 'AAA', multiple: 2, anchor: 'close' })]);
    const item = screen.getByRole('listitem');
    expect(item).toHaveTextContent('2× ATR from last close');
    expect(item).not.toHaveTextContent('saved');
    fireEvent.click(within(item).getByRole('button', { name: /Remove/ }));
    expect(useLevelsStore.getState().lines).toEqual([]);
  });

  it.each(['0', '-1', '20.5', 'x', ''])('rejects custom multiple %p', (text) => {
    render(<Harness />);
    fireEvent.change(screen.getByLabelText('Multiple'), { target: { value: 'custom' } });
    fireEvent.change(screen.getByLabelText('Custom multiple'), { target: { value: text } });
    fireEvent.click(screen.getByRole('button', { name: 'Add multiple' }));
    expect(screen.getByRole('alert')).toHaveTextContent('multiple must be above 0 and at most 20');
    expect(useLevelsStore.getState().lines).toEqual([]);
  });

  it('accepts a custom multiple of 20', () => {
    render(<Harness />);
    fireEvent.change(screen.getByLabelText('Multiple'), { target: { value: 'custom' } });
    fireEvent.change(screen.getByLabelText('Custom multiple'), { target: { value: '20' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add multiple' }));
    expect(useLevelsStore.getState().lines).toEqual([expect.objectContaining({ multiple: 20 })]);
  });
});

describe('LevelsPanel: entry-price anchor (D14, G2)', () => {
  it('offers the entry price for a stock position with a valid entryPrice', () => {
    usePortfolioStore.setState({ positions: [position({ entryPrice: 95 })] });
    render(<Harness />);
    expect(anchorOptions()).toEqual(['last close', 'entry price 95.00']);
    fireEvent.change(screen.getByLabelText('Anchor'), { target: { value: 'entry' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add multiple' }));
    expect(useLevelsStore.getState().lines).toEqual([expect.objectContaining({ anchor: 'entry' })]);
    expect(screen.getByRole('listitem')).toHaveTextContent('from entry');
  });

  it('uses entryStockPrice for an option position, never the premium', () => {
    usePortfolioStore.setState({
      positions: [position({ contract: 'AAA 100C 01/15', entryPrice: 3.2, entryStockPrice: 97.5 })],
    });
    render(<Harness />);
    expect(anchorOptions()).toEqual(['last close', 'entry price 97.50']);
    expect(screen.queryByText(/3\.20/)).not.toBeInTheDocument();
  });

  it('offers no entry for a legacy option row without entryStockPrice', () => {
    usePortfolioStore.setState({
      positions: [position({ contract: 'AAA 100C 01/15', entryPrice: 3.2, entryStockPrice: null })],
    });
    render(<Harness />);
    expect(anchorOptions()).toEqual(['last close']);
  });

  it('offers no entry without an open position on the symbol', () => {
    usePortfolioStore.setState({ positions: [position({ symbol: 'BBB', contract: 'BBB|STOCK' })] });
    render(<Harness />);
    expect(anchorOptions()).toEqual(['last close']);
  });
});

describe('LevelsPanel: cap of 4 entries (D7)', () => {
  it('counts saved prices and multiples together and disables the form when full', () => {
    useLevelsStore.setState({ savedTargets: { AAA: [110, 120] } });
    useLevelsStore.getState().addLine('AAA', 1, 'close');
    render(<Harness />);
    expect(screen.queryByText(/4 entries max/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Add multiple' }));
    expect(screen.getAllByRole('listitem')).toHaveLength(4);
    expect(screen.getByText(/4 entries max/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Add multiple' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Add price' })).toBeDisabled();
    expect(useLevelsStore.getState().lines).toHaveLength(2);
  });

  it('only counts entries of the current symbol', () => {
    useLevelsStore.setState({ savedTargets: { BBB: [1, 2, 3, 4] } });
    render(<Harness />);
    expect(screen.getByRole('button', { name: 'Add price' })).toBeEnabled();
  });
});

describe('LevelsPanel: hydration and status (D15, D13, D4)', () => {
  it('disables the toggle and the form before the store is hydrated', () => {
    useLevelsStore.setState({ hydrated: false });
    render(<Harness />);
    expect(screen.getByRole('button', { name: 'Show / hide levels' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Add multiple' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Add price' })).toBeDisabled();
    expect(screen.getByLabelText('Target price')).toBeDisabled();
  });

  it('toggles levels once hydrated', () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'Show / hide levels' }));
    expect(useLevelsStore.getState().levelsVisible).toBe(true);
  });

  it('shows the unavailable reason and disables adding', () => {
    render(<Harness levels={{ status: 'unavailable', reason: 'symbol mismatch' }} />);
    expect(screen.getByText('levels unavailable (symbol mismatch)')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Add price' })).toBeDisabled();
  });

  it('notes hidden zones and hidden lines', () => {
    // 2x from close 100 with ATR 2 -> 104 / 96 both drawable; a saved 600 is outside 0.2-5x.
    useLevelsStore.setState({ savedTargets: { AAA: [600] } });
    render(<Harness />);
    expect(screen.getByText('3 zones hidden · 1 line hidden')).toBeInTheDocument();
  });
});

describe('LevelsPanel: settings popover', () => {
  it('applies a valid setting and ignores an out-of-range one', () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole('button', { name: 'Level settings' }));
    const perSide = screen.getByLabelText('Zones per side');
    fireEvent.change(perSide, { target: { value: '3' } });
    fireEvent.blur(perSide);
    expect(useLevelsStore.getState().settings.shownPerSide).toBe(3);
    fireEvent.change(perSide, { target: { value: '99' } });
    fireEvent.blur(perSide);
    expect(useLevelsStore.getState().settings.shownPerSide).toBe(3);
    expect(perSide).toHaveValue(3);
  });
});
