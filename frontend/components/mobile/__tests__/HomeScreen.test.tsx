import { render, within } from '@testing-library/react';
import { formatLocalTime } from '@/lib/mobile/formatTime';
import { HomeScreen } from '../HomeScreen';
import { installScreenHarness, section } from '../../../__mocks__/mobileScreenHarness';
import { wire, wirePosition } from '../../../__mocks__/mobileDataFakes';

// The phone tree must not load a desktop store, directly or through a helper.
jest.mock('@/lib/eventThresholdsStore', () => { throw new Error('desktop store imported'); });
jest.mock('@/lib/configHealthStore', () => { throw new Error('desktop store imported'); });
jest.mock('@/lib/portfolioStore', () => { throw new Error('desktop store imported'); });
jest.mock('@/lib/alertStore', () => { throw new Error('desktop store imported'); });
jest.mock('@/lib/riskStore', () => { throw new Error('desktop store imported'); });

const harness = installScreenHarness();
const SECTIONS = ['Regime', 'Portfolio', 'Active alerts', 'Backend', 'Config health'];

/** The value printed beside a label. */
const value = (name: string, label: string) =>
  within(section(name)).getByText(label).nextElementSibling?.textContent;
const text = (name: string) => section(name).textContent ?? '';

describe('before anything was fetched', () => {
  it('shows no number, no green and no "no alerts"', () => {
    const view = render(<HomeScreen />);
    for (const name of ['Regime', 'Portfolio', 'Active alerts', 'Backend']) {
      expect(text(name)).toMatch(/unavailable/i);
    }
    expect(text('Config health')).toContain('Config unknown');
    expect(view.container.textContent).not.toMatch(/\$|Config OK|No active alerts|REGIME/);
  });
});

describe('the sections', () => {
  it('each print when their own numbers were requested', async () => {
    render(<HomeScreen />);
    for (const part of ['regime', 'positions', 'alerts', 'health', 'configHealth'] as const) {
      await harness.succeed(part);
    }
    for (const name of SECTIONS) {
      expect(within(section(name)).getByText('Synced 10:00')).toBeInTheDocument();
      expect(within(section(name)).queryByRole('note')).toBeNull();
    }
  });

  it('each say "as of" once their part is no longer live', async () => {
    render(<HomeScreen />);
    for (const part of ['regime', 'positions', 'alerts'] as const) {
      await harness.succeed(part);
      await harness.fail(part);
    }
    expect(within(section('Regime')).getByRole('note')).toHaveTextContent('Regime as of 10:00');
    expect(within(section('Portfolio')).getByRole('note')).toHaveTextContent('Positions as of 10:00');
    expect(within(section('Active alerts')).getByRole('note')).toHaveTextContent('Alerts as of 10:00');
    expect(value('Portfolio', 'Open P&L')).toBe('+$300');
  });
});

describe('the regime', () => {
  it('shows the verdict, the headline and the metrics', async () => {
    render(<HomeScreen />);
    await harness.succeed('regime');
    const regime = within(section('Regime'));
    expect(regime.getByText('REGIME PASS')).toBeInTheDocument();
    expect(regime.getByText('VIX 15.0')).toBeInTheDocument();
    expect(value('Regime', 'VIX')).toBe('15.0');
  });
});

describe('the portfolio totals', () => {
  it('are the desktop ones, without the rows that have no quote', async () => {
    render(<HomeScreen />);
    await harness.succeed('positions', [
      wirePosition(),
      wirePosition({ recId: 'rec-2', currentPrice: 0, pnlDollar: 0, pnlPct: 0, quoteUnavailable: true }),
      // A 0 price is no quote even when the row is not flagged.
      wirePosition({ recId: 'rec-3', currentPrice: 0, pnlDollar: -1500, pnlPct: -100 }),
    ]);
    expect(value('Portfolio', 'Deployed')).toBe(`$${(1800).toLocaleString()}`);
    expect(value('Portfolio', 'Open P&L')).toBe('+$300');
    expect(value('Portfolio', 'Return')).toBe('+20.00%');
    expect(value('Portfolio', 'Positions')).toBe('3');
    expect(text('Portfolio')).toContain('Excludes 2 positions without a quote');
  });

  it('print a loss as the desktop does', async () => {
    render(<HomeScreen />);
    await harness.succeed('positions', [wirePosition({ currentPrice: 4, pnlDollar: -300, pnlPct: -20 })]);
    expect(value('Portfolio', 'Open P&L')).toBe('$-300');
    expect(value('Portfolio', 'Return')).toBe('-20.00%');
  });

  it('print no zero when no position has a quote', async () => {
    render(<HomeScreen />);
    await harness.succeed('positions', [
      wirePosition({ currentPrice: 0, pnlDollar: 0, pnlPct: 0, quoteUnavailable: true }),
    ]);
    for (const label of ['Deployed', 'Open P&L', 'Return']) expect(value('Portfolio', label)).toBe('—');
    expect(value('Portfolio', 'Positions')).toBe('1');
    expect(text('Portfolio')).toContain('Excludes 1 position without a quote');
  });

  it('are zero for a portfolio that is empty', async () => {
    render(<HomeScreen />);
    await harness.succeed('positions', []);
    expect(value('Portfolio', 'Open P&L')).toBe('$0');
    expect(value('Portfolio', 'Positions')).toBe('0');
  });
});

describe('the active alerts', () => {
  const alert = (id: string, symbol: string, timestamp: string) => ({ ...wire.alerts[0], id, symbol, timestamp });

  it('are listed newest first with their local time', async () => {
    render(<HomeScreen />);
    const older = '2026-12-02T08:00:00.123456+00:00';
    const newer = '2026-12-02T09:00:00.123456+00:00';
    await harness.succeed('alerts', [alert('a1', 'AAPL', older), alert('a2', 'MSFT', newer)]);
    const shown = text('Active alerts');
    expect(shown.indexOf('MSFT')).toBeLessThan(shown.indexOf('AAPL'));
    expect(shown).toContain(formatLocalTime(Date.parse(newer)));
    expect(shown).not.toContain(newer);
    expect(within(section('Active alerts')).getAllByText('target')).toHaveLength(2);
  });

  it('say so when there are none', async () => {
    render(<HomeScreen />);
    await harness.succeed('alerts', []);
    expect(text('Active alerts')).toContain('No active alerts');
  });
});

describe('the backend health', () => {
  it('is green only while the health answer is live', async () => {
    render(<HomeScreen />);
    await harness.succeed('health');
    expect(within(section('Backend')).getByText('OK')).toBeInTheDocument();
    await harness.fail('health');
    expect(within(section('Backend')).queryByText('OK')).toBeNull();
    expect(text('Backend')).toContain('No current answer');
    expect(within(section('Backend')).getByRole('note')).toHaveTextContent('Backend as of 10:00');
  });

  it('shows "Config OK" only while the report is live', async () => {
    render(<HomeScreen />);
    await harness.succeed('configHealth');
    expect(text('Config health')).toContain('Config OK');
    await harness.fail('configHealth');
    expect(text('Config health')).not.toContain('Config OK');
    expect(text('Config health')).toContain('Config unknown');
  });

  it('drops "Config OK" at the desktop\'s report age', async () => {
    render(<HomeScreen />);
    await harness.succeed('configHealth');
    await harness.advance(75_000); // past 70 s, before the 90 s live limit
    expect(text('Config health')).not.toContain('Config OK');
    expect(text('Config health')).toContain('Config unknown');
  });

  it('uses the desktop tier for findings', async () => {
    render(<HomeScreen />);
    await harness.succeed('configHealth', {
      ...wire.configHealth, ok: false,
      errors: [{ file: 'risk_rules.yaml', path: 'portfolio', message: 'bad', blocks: 'orders' }],
    });
    expect(text('Config health')).toContain('Config error');
  });

  it('warns of several workers when a pid comes back', async () => {
    render(<HomeScreen />);
    for (const pid of [1, 2, 1]) await harness.succeed('configHealth', { ...wire.configHealth, pid });
    expect(text('Config health')).toContain('Several workers');
    expect(text('Config health')).not.toContain('Config OK');
  });
});

it('has no control', async () => {
  const view = render(<HomeScreen />);
  for (const part of ['regime', 'positions', 'alerts', 'health', 'configHealth'] as const) {
    await harness.succeed(part);
  }
  expect(view.container.querySelectorAll('button, input, select, textarea, form')).toHaveLength(0);
});
