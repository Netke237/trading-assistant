import { act, fireEvent, render, within } from '@testing-library/react';
import { formatLocalTime } from '@/lib/mobile/formatTime';
import { lockNow } from '@/lib/mobile/lockState';
import { MoreScreen } from '../MoreScreen';
import { installScreenHarness, section } from '../../../__mocks__/mobileScreenHarness';
import { wire } from '../../../__mocks__/mobileDataFakes';

jest.mock('@/lib/mobile/lockState', () => ({
  ...jest.requireActual('@/lib/mobile/lockState'),
  lockNow: jest.fn(async () => {}),
}));
jest.mock('@/lib/mobile/pushSubscribe', () => ({
  pushState: jest.fn(async () => 'unsupported'),
  enablePush: jest.fn(),
  disablePush: jest.fn(),
}));
jest.mock('@/lib/eventThresholdsStore', () => { throw new Error('desktop store imported'); });
jest.mock('@/lib/configHealthStore', () => { throw new Error('desktop store imported'); });
jest.mock('@/lib/riskStore', () => { throw new Error('desktop store imported'); });

const harness = installScreenHarness();
const PARTS = ['risk', 'alertDelivery', 'configHealth', 'dataSources', 'passkeys'] as const;
const SECTIONS = ['Risk limits', 'Alert delivery', 'Config health', 'Data sources', 'Passkeys'];

const value = (name: string, label: string) =>
  within(section(name)).getByText(label).nextElementSibling?.textContent;
const text = (name: string) => section(name).textContent ?? '';
async function succeedAll() {
  for (const part of PARTS) await harness.succeed(part);
}

it('says "unavailable", with no default values, before anything was fetched', () => {
  const view = render(<MoreScreen />);
  for (const name of ['Risk limits', 'Alert delivery', 'Data sources', 'Passkeys']) {
    expect(text(name)).toMatch(/unavailable/i);
  }
  expect(text('Config health')).toContain('Config unknown');
  expect(view.container.textContent).not.toMatch(/\$|%|configured|Config OK|connected/);
});

it('prints when each section was requested', async () => {
  render(<MoreScreen />);
  await succeedAll();
  for (const name of SECTIONS) {
    expect(within(section(name)).getByText('Synced 10:00')).toBeInTheDocument();
  }
});

describe('the risk limits', () => {
  it('are printed in the units of the desktop Settings form', async () => {
    render(<MoreScreen />);
    // Distinct numbers, so no row can borrow another's.
    await harness.succeed('risk', {
      premiumStopPct: 0.6, portfolioValue: 50000, maxSinglePositionPct: 0.05, maxLossPerTradePct: 0.0375,
      maxTotalExposurePct: 0.25, maxSingleStockPositionPct: 0.2, maxTotalStockExposurePct: 1,
      maxConcurrentPositions: 12, maxDailyRecommendations: 7,
    });
    const rows: Array<[string, string]> = [
      ['Portfolio value', `$${(50000).toLocaleString()}`],
      ['Max single trade exposure', '5%'],
      ['Max loss per trade', '3.75%'],
      ['Max total exposure', '25%'],
      ['Max single stock position', '20%'],
      ['Max total stock exposure', '100%'],
      ['Max concurrent positions', '12'],
      ['Max daily recommendations', '7'],
      ['Premium stop loss', '0.6'],
    ];
    for (const [label, shown] of rows) expect([label, value('Risk limits', label)]).toEqual([label, shown]);
  });

  it('are unavailable once the answer is no longer current', async () => {
    render(<MoreScreen />);
    await harness.succeed('risk');
    await harness.fail('risk');
    expect(text('Risk limits')).toMatch(/unavailable/i);
    expect(text('Risk limits')).not.toMatch(/\$|%|Portfolio value/);
    expect(within(section('Risk limits')).getByRole('note')).toHaveTextContent('Risk limits as of 10:00');
  });
});

describe('alert delivery', () => {
  it('says only configured or not, and what was checked', async () => {
    const view = render(<MoreScreen />);
    await harness.succeed('alertDelivery');
    expect(value('Alert delivery', 'Gmail')).toBe('configured');
    expect(value('Alert delivery', 'Telegram')).toBe('not configured');
    expect(text('Alert delivery')).toMatch(/switched on and a recipient is saved/);
    expect(text('Alert delivery')).toMatch(/password and bot token are not checked/);
    expect(view.container.innerHTML).not.toMatch(/example\.test|123456789/);
  });

  it('is unavailable once the answer is no longer current', async () => {
    render(<MoreScreen />);
    await harness.succeed('alertDelivery');
    await harness.fail('alertDelivery');
    expect(text('Alert delivery')).toMatch(/unavailable/i);
    expect(text('Alert delivery')).not.toMatch(/Gmail|Telegram/);
  });
});

describe('config health', () => {
  const broken = {
    ...wire.configHealth,
    ok: false,
    not_checked: ['risk values'],
    errors: [{ file: 'risk_rules.yaml', path: 'portfolio', message: 'bad number', blocks: 'orders' }],
    warnings: [{ file: 'scoring_rules.yaml', path: 'extra', message: 'unknown key' }],
    stale: [{ file: 'contract_rules.yaml', path: '', message: 'changed on disk' }],
    delivery: [{ channel: 'gmail', state: 'failing', reason: 'Login refused', at: 0 }],
  };

  it('shows the findings the desktop banner shows', async () => {
    render(<MoreScreen />);
    await harness.succeed('configHealth', broken);
    const shown = text('Config health');
    expect(shown).toContain('Config error');
    expect(shown).toContain('risk_rules.yaml · portfolio: bad number');
    expect(shown).toContain('Blocks: orders');
    expect(shown).toContain('contract_rules.yaml: changed on disk');
    expect(shown).toContain('scoring_rules.yaml · extra: unknown key');
    expect(shown).toContain('gmail: Login refused');
    expect(shown).toContain('Checked: scoring_rules');
    expect(shown).toContain('Not checked: risk values');
  });

  it('shows no findings and no green from an old answer', async () => {
    render(<MoreScreen />);
    await harness.succeed('configHealth', broken);
    await harness.fail('configHealth');
    expect(text('Config health')).toContain('Config unknown');
    expect(text('Config health')).not.toMatch(/bad number|Checked:|Config OK/);
  });
});

describe('data sources', () => {
  it('show label and status, never the probe detail', async () => {
    const view = render(<MoreScreen />);
    await harness.succeed('dataSources', [
      { id: 'tiingo', label: 'Tiingo', status: 'connected', provides: [], detail: null },
      { id: 'ibkr', label: 'IBKR (live)', status: 'down', provides: [], detail: 'GET https://host/?token=abc failed' },
    ]);
    expect(value('Data sources', 'Tiingo')).toBe('connected');
    expect(value('Data sources', 'IBKR (live)')).toBe('down');
    expect(view.container.innerHTML).not.toContain('token=abc');
  });

  it('are not shown as current once the answer is old', async () => {
    render(<MoreScreen />);
    await harness.succeed('dataSources');
    await harness.fail('dataSources');
    expect(text('Data sources')).toMatch(/unavailable/i);
    expect(text('Data sources')).not.toMatch(/Tiingo|connected/);
  });
});

it('lists the passkeys with when they were added and last used', async () => {
  render(<MoreScreen />);
  const created = '2026-12-01T08:00:00+00:00';
  const used = '2026-12-02T07:30:00+00:00';
  await harness.succeed('passkeys', [
    { id: 'k1', label: 'Phone', createdAt: created, lastUsedAt: used },
    { id: 'k2', label: 'Spare', createdAt: created, lastUsedAt: null },
  ]);
  const shown = text('Passkeys');
  expect(shown).toContain(`Added ${formatLocalTime(Date.parse(created))} · last used ${formatLocalTime(Date.parse(used))}`);
  expect(shown).toContain('Spare');
  expect(shown).toContain('never used');
});

it('has one control, "Lock now", which locks', async () => {
  const view = render(<MoreScreen />);
  await succeedAll();
  const controls = view.container.querySelectorAll('button, input, select, textarea, form');
  expect([...controls].map((c) => c.textContent)).toEqual(['Lock now']);
  expect(lockNow).not.toHaveBeenCalled();
  fireEvent.click(controls[0]);
  expect(lockNow).toHaveBeenCalledTimes(1);
});

describe('notifications', () => {
  const push = jest.requireMock('@/lib/mobile/pushSubscribe') as {
    pushState: jest.Mock; enablePush: jest.Mock; disablePush: jest.Mock;
  };
  const notes = () => section('Notifications');
  const settle = () => act(async () => { for (let i = 0; i < 20; i += 1) await Promise.resolve(); });

  beforeEach(() => {
    push.pushState.mockReset();
    push.enablePush.mockReset();
    push.disablePush.mockReset();
  });

  it.each([
    ['unsupported', /not supported/i],
    ['blocked', /blocked/i],
  ])('says %s and offers no control', async (state, words) => {
    push.pushState.mockResolvedValue(state);
    render(<MoreScreen />);
    await settle();
    expect(notes().textContent).toMatch(words);
    expect(within(notes()).queryByRole('button')).toBeNull();
  });

  it('turns on with one press: one enable call, then shows "on" with a way to turn off', async () => {
    push.pushState.mockResolvedValueOnce('off').mockResolvedValue('on');
    push.enablePush.mockResolvedValue({ status: 'ok' });
    render(<MoreScreen />);
    await settle();
    expect(notes().textContent).toContain('Notifications are off');
    fireEvent.click(within(notes()).getByRole('button', { name: 'Turn on notifications' }));
    await settle();
    expect(push.enablePush).toHaveBeenCalledTimes(1);
    expect(notes().textContent).toContain('Notifications are on');
    push.pushState.mockResolvedValue('off');
    push.disablePush.mockResolvedValue({ status: 'ok' });
    fireEvent.click(within(notes()).getByRole('button', { name: 'Turn off notifications' }));
    await settle();
    expect(push.disablePush).toHaveBeenCalledTimes(1);
    expect(notes().textContent).toContain('Notifications are off');
  });

  it.each([
    [{ status: 'offline' }, /needs a connection/i, 'off'],
    [{ status: 'unavailable' }, /unavailable/i, 'off'],
    [{ status: 'blocked' }, /blocked/i, 'blocked'],
  ])('keeps the state and says why when turning on gives %p', async (result, words, shown) => {
    push.pushState.mockResolvedValueOnce('off').mockResolvedValue(shown);
    push.enablePush.mockResolvedValue(result);
    render(<MoreScreen />);
    await settle();
    fireEvent.click(within(notes()).getByRole('button', { name: 'Turn on notifications' }));
    await settle();
    expect(notes().textContent).toMatch(words);
  });

  it('stays on, and says it needs a connection, when turning off cannot reach the server', async () => {
    push.pushState.mockResolvedValue('on');
    push.disablePush.mockResolvedValue({ status: 'offline' });
    render(<MoreScreen />);
    await settle();
    fireEvent.click(within(notes()).getByRole('button', { name: 'Turn off notifications' }));
    await settle();
    expect(notes().textContent).toContain('Notifications are on');
    expect(notes().textContent).toMatch(/needs a connection/i);
  });
});
