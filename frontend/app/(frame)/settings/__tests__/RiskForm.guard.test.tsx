import '@testing-library/jest-dom';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import SettingsPage from '../page';
import { useRiskStore } from '@/lib/riskStore';
import { getRiskSettings, saveRiskSettings } from '@/lib/api';

/** MOBILE-P0 T3b-2 (plan audit r2 F1): the Settings RiskForm is read-only with
 *  Save disabled unless the limits came from the backend, and a save is built
 *  from the server's LAST-READ object plus the user's edits, never defaults. */
jest.mock('@/lib/api', () => ({
  api: { postCredentials: jest.fn().mockResolvedValue(undefined) },
  getRiskSettings: jest.fn(),
  saveRiskSettings: jest.fn().mockResolvedValue(undefined),
}));
const get = getRiskSettings as jest.Mock;
const save = saveRiskSettings as jest.Mock;

const SERVER = {
  premiumStopPct: 0.55, portfolioValue: 250000, maxSinglePositionPct: 0.02, maxLossPerTradePct: 0.015,
  maxTotalExposurePct: 0.4, maxSingleStockPositionPct: 0.15, maxTotalStockExposurePct: 0.8,
  maxConcurrentPositions: 15, maxDailyRecommendations: 8,
  targetT1Pct: 0.21, targetT2Pct: 0.36, targetT3Pct: 0.51,
  portfolioValueUpdatedAt: '2026-11-02T00:00:00Z',
};

// The server's own stamp is never sent back.
const { portfolioValueUpdatedAt: _stamp, ...SERVERFIELDS } = SERVER;

beforeEach(() => {
  jest.clearAllMocks();
  useRiskStore.setState({ riskStatus: 'loading', portfolioValueUpdatedAt: null });
});

function openRisk() {
  render(<SettingsPage />);
  fireEvent.click(screen.getByText('Risk'));
}

describe('Settings RiskForm — backend unavailable', () => {
  it('GET fails: "Risk limits unavailable", every input read-only, Save disabled, no POST', async () => {
    get.mockRejectedValue(new Error('API /settings/risk → 500'));
    openRisk();
    await waitFor(() => expect(useRiskStore.getState().riskStatus).toBe('unavailable'));
    expect(screen.getByText('Risk limits unavailable')).toBeInTheDocument();
    const save1 = screen.getByRole('button', { name: /save risk limits/i });
    expect(save1).toBeDisabled();
    const pv = screen.getAllByRole('spinbutton')[0] as HTMLInputElement;
    expect(pv).toBeDisabled();
    fireEvent.change(pv, { target: { value: '999999' } });
    fireEvent.blur(pv);
    fireEvent.click(save1);
    expect(save).not.toHaveBeenCalled();
    // The store never took the typed value either.
    expect(useRiskStore.getState().limits.portfolioValue).not.toBe(999999);
  });

  it('GET answers without the limit fields: unavailable, nothing can be saved', async () => {
    get.mockResolvedValue({ premiumStopPct: 0.6 });
    openRisk();
    await waitFor(() => expect(useRiskStore.getState().riskStatus).toBe('unavailable'));
    expect(screen.getByRole('button', { name: /save risk limits/i })).toBeDisabled();
    expect(save).not.toHaveBeenCalled();
  });

  it('a store that was ready (hydrated elsewhere) goes read-only when the form\'s own GET fails', async () => {
    useRiskStore.setState({ riskStatus: 'ready' });
    get.mockRejectedValue(new TypeError('Failed to fetch'));
    openRisk();
    await waitFor(() => expect(useRiskStore.getState().riskStatus).toBe('unavailable'));
    expect(screen.getByRole('button', { name: /save risk limits/i })).toBeDisabled();
  });
});

describe('Settings RiskForm — ready', () => {
  it('an edit saves the server\'s last-read object plus that edit, not defaults', async () => {
    get.mockResolvedValue(SERVER);
    openRisk();
    await waitFor(() => expect(useRiskStore.getState().riskStatus).toBe('ready'));
    await waitFor(() => expect(screen.getByRole('button', { name: /save risk limits/i })).toBeEnabled());
    expect(screen.queryByText('Risk limits unavailable')).toBeNull();
    const input = screen.getByLabelText('Max single stock position %') as HTMLInputElement;
    expect(input.value).toBe('15');
    fireEvent.change(input, { target: { value: '25' } });
    fireEvent.blur(input);
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    expect(save.mock.calls[0][0]).toEqual({ ...SERVERFIELDS, maxSingleStockPositionPct: 0.25 });
  });

  it('the Save button posts the same payload', async () => {
    get.mockResolvedValue(SERVER);
    openRisk();
    await waitFor(() => expect(screen.getByRole('button', { name: /save risk limits/i })).toBeEnabled());
    fireEvent.click(screen.getByRole('button', { name: /save risk limits/i }));
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    expect(save.mock.calls[0][0]).toEqual(SERVERFIELDS);
  });

  it('takes the staleness stamp from the server', async () => {
    get.mockResolvedValue(SERVER);
    openRisk();
    await waitFor(() => expect(useRiskStore.getState().portfolioValueUpdatedAt).toBe('2026-11-02T00:00:00Z'));
  });
});
