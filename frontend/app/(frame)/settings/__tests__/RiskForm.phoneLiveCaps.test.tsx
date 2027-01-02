import '@testing-library/jest-dom';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import SettingsPage from '../page';
import { useRiskStore } from '@/lib/riskStore';
import { getRiskSettings, saveRiskSettings, getPhoneLiveStatus } from '@/lib/api';

/** MOBILE-P4 T2b (#1181): the two live phone caps in Settings > Risk. The form
 *  shows the premium cap as a percent; the server holds a fraction. */
jest.mock('@/lib/api', () => ({
  api: { postCredentials: jest.fn().mockResolvedValue(undefined) },
  getRiskSettings: jest.fn(),
  saveRiskSettings: jest.fn().mockResolvedValue(undefined),
  getPhoneLiveStatus: jest.fn(),
}));
const get = getRiskSettings as jest.Mock;
const save = saveRiskSettings as jest.Mock;
const live = getPhoneLiveStatus as jest.Mock;

const SERVER = {
  premiumStopPct: 0.55, portfolioValue: 250000, maxSinglePositionPct: 0.02, maxLossPerTradePct: 0.015,
  maxTotalExposurePct: 0.4, maxSingleStockPositionPct: 0.15, maxTotalStockExposurePct: 0.8,
  maxConcurrentPositions: 15, maxDailyRecommendations: 8,
  targetT1Pct: 0.21, targetT2Pct: 0.36, targetT3Pct: 0.51,
  phoneLiveMaxDailyOrders: 1, phoneLiveMaxDailyNotionalPct: 0.01,
};

beforeEach(() => {
  jest.clearAllMocks();
  useRiskStore.setState({ riskStatus: 'loading', portfolioValueUpdatedAt: null });
  live.mockResolvedValue({
    enabled: false, changed_at: null, credentials_present: false,
    proof: { clean: null, mismatches: null, inspected: null, checked_at: null, needed: 10 },
    caps: { max_daily_orders: 1, max_daily_notional_pct: 0.01, max_daily_notional: 1000 },
    used_today: { orders: 0, notional: 0 },
  });
});

const orders = () => screen.getByLabelText('Live phone orders per day') as HTMLInputElement;
const premium = () => screen.getByLabelText('Live phone premium per day (% of portfolio)') as HTMLInputElement;

async function openRisk(server: Record<string, unknown> = SERVER) {
  get.mockResolvedValue(server);
  render(<SettingsPage />);
  fireEvent.click(screen.getByText('Risk'));
  await waitFor(() => expect(screen.getByRole('button', { name: /save risk limits/i })).toBeEnabled());
}

async function edit(input: HTMLInputElement, value: string) {
  fireEvent.change(input, { target: { value } });
  fireEvent.blur(input);
  await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
  return save.mock.calls[0][0];
}

describe('Settings RiskForm — live phone caps', () => {
  it('loads 0.01 as 1 percent and saves it back unchanged', async () => {
    await openRisk();
    expect(orders().value).toBe('1');
    expect(premium().value).toBe('1');
    const sent = await edit(orders(), '2');
    expect(sent.phoneLiveMaxDailyOrders).toBe(2);
    expect(sent.phoneLiveMaxDailyNotionalPct).toBe(0.01);
  });

  it.each([['0.5', 0.005], ['2.5', 0.025], ['0.57', 0.0057], ['100', 1], ['250', 1], ['0', 0]])(
    'saves %s percent as the fraction %s', async (typed, fraction) => {
      await openRisk();
      expect((await edit(premium(), typed)).phoneLiveMaxDailyNotionalPct).toBe(fraction);
    });

  it('keeps the order count a whole number of at least 0', async () => {
    await openRisk();
    expect((await edit(orders(), '2.7')).phoneLiveMaxDailyOrders).toBe(2);
  });

  it('shows caps that are not set as empty, and never saves them as 0', async () => {
    await openRisk({ ...SERVER, phoneLiveMaxDailyOrders: null, phoneLiveMaxDailyNotionalPct: null });
    expect(orders().value).toBe('');
    expect(premium().value).toBe('');
    fireEvent.click(screen.getByRole('button', { name: /save risk limits/i }));
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    expect(save.mock.calls[0][0].phoneLiveMaxDailyOrders).toBeNull();
    expect(save.mock.calls[0][0].phoneLiveMaxDailyNotionalPct).toBeNull();
  });

  it('a cleared field leaves the stored cap as it was', async () => {
    await openRisk();
    expect((await edit(orders(), '')).phoneLiveMaxDailyOrders).toBe(1);
  });
});

describe('Settings — the live phone orders section', () => {
  it('sits with the Tradier Live credentials and links to Risk', async () => {
    get.mockResolvedValue(SERVER);
    render(<SettingsPage />);
    expect(screen.getByText('Live orders from the phone')).toBeInTheDocument();
    fireEvent.click(await screen.findByRole('button', { name: 'Edit in Settings > Risk' }));
    expect(await screen.findByLabelText('Live phone orders per day')).toBeInTheDocument();
  });
});
