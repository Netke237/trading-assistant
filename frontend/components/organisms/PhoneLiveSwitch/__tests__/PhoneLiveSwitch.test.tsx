import '@testing-library/jest-dom';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { PhoneLiveSwitch } from '..';

/** MOBILE-P4 T2b (#1181), plan 4.1: the PC switch for live phone orders. The
 *  real lib/api runs against a mocked fetch, so what is asserted is what
 *  reaches /broker/live/tradier. */

const PASSING = { clean: 10, mismatches: 0, inspected: 12, checked_at: '2027-01-02T09:59:58Z', needed: 10 };
const UNCHECKED = { clean: null, mismatches: null, inspected: null, checked_at: null, needed: 10 };

function status(over: Record<string, unknown> = {}) {
  return {
    enabled: false,
    changed_at: null,
    credentials_present: true,
    proof: PASSING,
    caps: { max_daily_orders: 1, max_daily_notional_pct: 0.01, max_daily_notional: 1000 },
    used_today: { orders: 0, notional: 0 },
    ...over,
  };
}

type Reply = { code?: number; body: unknown };
let routes: Record<string, Reply>;
let fetchMock: jest.Mock;
const confirmMock = jest.fn();

beforeEach(() => {
  routes = { 'GET /broker/live/tradier': { body: status() } };
  fetchMock = jest.fn(async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? 'GET'} ${url.replace(/^https?:\/\/[^/]+/, '')}`;
    const reply = routes[key];
    if (!reply) throw new TypeError(`unexpected ${key}`);
    const code = reply.code ?? 200;
    return {
      ok: code < 400,
      status: code,
      json: async () => reply.body,
      text: async () => JSON.stringify(reply.body),
    };
  });
  global.fetch = fetchMock as unknown as typeof fetch;
  confirmMock.mockReset();
  window.confirm = confirmMock;
});

const calls = () => fetchMock.mock.calls.map(
  ([url, init]) => `${init?.method ?? 'GET'} ${String(url).replace(/^https?:\/\/[^/]+/, '')}`,
);
const posts = () => calls().filter((c) => c.startsWith('POST'));
const enableButton = () => screen.getByRole('button', { name: 'Enable Tradier live for the phone' });

async function show(onOpenRisk = jest.fn()) {
  render(<PhoneLiveSwitch onOpenRisk={onOpenRisk} />);
  await screen.findByText(/Clean paper orders/);
  return onOpenRisk;
}

describe('the enable switch', () => {
  it.each([
    ['no proof was ever stored', { proof: UNCHECKED }],
    ['only 9 orders are clean', { proof: { ...PASSING, clean: 9 } }],
    ['one order is a mismatch', { proof: { ...PASSING, mismatches: 1 } }],
    ['the mismatch count is missing', { proof: { ...PASSING, mismatches: null } }],
    ['live credentials are missing', { credentials_present: false }],
  ])('is disabled when %s', async (_why, over) => {
    routes['GET /broker/live/tradier'] = { body: status(over) };
    await show();
    expect(enableButton()).toBeDisabled();
    fireEvent.click(enableButton());
    expect(confirmMock).not.toHaveBeenCalled();
    expect(posts()).toEqual([]);
  });

  it('asks first, and posts nothing when the confirm is cancelled', async () => {
    confirmMock.mockReturnValue(false);
    await show();
    fireEvent.click(enableButton());
    expect(confirmMock).toHaveBeenCalledWith('Real-money orders from the phone will be possible.');
    expect(posts()).toEqual([]);
  });

  it('posts enable exactly once when confirmed, then shows On', async () => {
    confirmMock.mockReturnValue(true);
    routes['POST /broker/live/tradier/enable'] = {
      body: status({ enabled: true, changed_at: '2027-01-02T10:00:00Z' }),
    };
    await show();
    expect(screen.getByText('Off')).toBeInTheDocument();
    fireEvent.click(enableButton());
    expect(await screen.findByText(/^On \(since .+\)$/)).toBeInTheDocument();
    expect(posts()).toEqual(['POST /broker/live/tradier/enable']);
    expect(screen.queryByRole('button', { name: 'Enable Tradier live for the phone' })).toBeNull();
  });

  it('shows the detail of a 409 and the counts it carries', async () => {
    confirmMock.mockReturnValue(true);
    routes['POST /broker/live/tradier/enable'] = {
      code: 409,
      body: {
        detail: 'The paper proof is not met.',
        proof: { clean: 8, mismatches: 1, inspected: 9, unreadable: 0, needed: 10 },
      },
    };
    await show();
    fireEvent.click(enableButton());
    expect(await screen.findByRole('alert')).toHaveTextContent('The paper proof is not met.');
    expect(screen.getByText('Clean paper orders: 8 of 10 · Mismatches: 1')).toBeInTheDocument();
    expect(enableButton()).toBeDisabled();
    expect(screen.getByText('Off')).toBeInTheDocument();
  });
});

describe('Turn off', () => {
  it('posts disable and shows Off, also when the proof no longer passes', async () => {
    routes['GET /broker/live/tradier'] = {
      body: status({ enabled: true, changed_at: '2027-01-02T10:00:00Z', proof: UNCHECKED, credentials_present: false }),
    };
    routes['POST /broker/live/tradier/disable'] = { body: status() };
    await show();
    fireEvent.click(screen.getByRole('button', { name: 'Turn off' }));
    expect(await screen.findByText('Off')).toBeInTheDocument();
    expect(posts()).toEqual(['POST /broker/live/tradier/disable']);
  });

  it('is offered when the state cannot be read', async () => {
    routes['GET /broker/live/tradier'] = { code: 500, body: { detail: 'boom' } };
    routes['POST /broker/live/tradier/disable'] = { body: status() };
    render(<PhoneLiveSwitch onOpenRisk={jest.fn()} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('boom');
    expect(screen.queryByText('Off')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Turn off' }));
    expect(await screen.findByText('Off')).toBeInTheDocument();
  });
});

describe('the proof', () => {
  it('shows missing numbers as missing, never as 0', async () => {
    routes['GET /broker/live/tradier'] = { body: status({ proof: UNCHECKED }) };
    await show();
    expect(screen.getByText('Clean paper orders: — of 10 · Mismatches: —')).toBeInTheDocument();
  });

  it('Check now reads ?check=1 and shows the fresh counts', async () => {
    routes['GET /broker/live/tradier'] = { body: status({ proof: UNCHECKED }) };
    routes['GET /broker/live/tradier?check=1'] = { body: status() };
    await show();
    fireEvent.click(screen.getByRole('button', { name: 'Check now' }));
    expect(await screen.findByText('Clean paper orders: 10 of 10 · Mismatches: 0')).toBeInTheDocument();
    expect(calls()).toContain('GET /broker/live/tradier?check=1');
    expect(enableButton()).toBeEnabled();
    expect(posts()).toEqual([]);
  });
});

describe('caps today', () => {
  it('shows used against the limits, with a way to Settings > Risk', async () => {
    routes['GET /broker/live/tradier'] = { body: status({ used_today: { orders: 1, notional: 340 } }) };
    const onOpenRisk = await show();
    expect(screen.getByText('Orders today: 1 of 1')).toBeInTheDocument();
    expect(screen.getByText('Premium today: $340.00 of $1,000.00')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Edit in Settings > Risk' }));
    expect(onOpenRisk).toHaveBeenCalledTimes(1);
  });

  it('says live orders are refused when the caps are not set', async () => {
    routes['GET /broker/live/tradier'] = {
      body: status({ caps: { max_daily_orders: null, max_daily_notional_pct: null, max_daily_notional: null } }),
    };
    await show();
    expect(screen.getByText('caps not set — live orders are refused')).toBeInTheDocument();
    expect(screen.queryByText(/Orders today/)).toBeNull();
  });

  it('names missing credentials', async () => {
    routes['GET /broker/live/tradier'] = { body: status({ credentials_present: false }) };
    await show();
    await waitFor(() => expect(screen.getByText('Live credentials: missing')).toBeInTheDocument());
  });
});
