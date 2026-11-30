/**
 * MOBILE-P0 T3b-1: riskStore is tri-state (loading / ready / unavailable) and
 * the backend wins. Any non-2xx (incl. the 422 invalid-account-value) or a
 * network failure is `unavailable`; limits are readable only when ready.
 */
import { useRiskStore, readyLimits, migrateRisk } from '@/lib/riskStore';
import * as api from '@/lib/api';

jest.mock('@/lib/api', () => ({ getRiskSettings: jest.fn() }));
const getRisk = api.getRiskSettings as jest.Mock;

const SERVER = {
  premiumStopPct: 0.5,
  portfolioValue: 250000,
  maxSinglePositionPct: 0.07,
  maxLossPerTradePct: 0.02,
  maxTotalExposurePct: 0.3,
  maxSingleStockPositionPct: 0.15,
  maxTotalStockExposurePct: 0.9,
  maxConcurrentPositions: 8,
  maxDailyRecommendations: 4,
  portfolioValueUpdatedAt: '2026-11-01T10:00:00Z',
};

function reset() {
  useRiskStore.setState({ riskStatus: 'loading', portfolioValueUpdatedAt: null });
  getRisk.mockReset();
}

describe('riskStore hydrateRisk', () => {
  beforeEach(reset);

  it('starts loading and readyLimits() is null', () => {
    expect(useRiskStore.getState().riskStatus).toBe('loading');
    expect(readyLimits()).toBeNull();
  });

  it('200: ready, the server wins, stamp comes from the server', async () => {
    getRisk.mockResolvedValue(SERVER);
    await useRiskStore.getState().hydrateRisk();
    const s = useRiskStore.getState();
    expect(s.riskStatus).toBe('ready');
    expect(readyLimits()).toEqual({
      portfolioValue: 250000, maxSingleTradeExposurePct: 0.07, maxLossPerTradePct: 0.02,
      maxTotalExposurePct: 0.3, maxSingleStockPositionPct: 0.15, maxTotalStockExposurePct: 0.9,
      maxConcurrentPositions: 8, maxDailyRecommendations: 4,
    });
    expect(s.portfolioValueUpdatedAt).toBe('2026-11-01T10:00:00Z');
  });

  it.each([
    ['422', new Error('API /settings/risk → 422: invalid portfolio value')],
    ['500', new Error('API /settings/risk → 500')],
    ['network error', new TypeError('Failed to fetch')],
  ])('%s: unavailable and limits unreadable', async (_n, err) => {
    getRisk.mockRejectedValue(err);
    await useRiskStore.getState().hydrateRisk();
    expect(useRiskStore.getState().riskStatus).toBe('unavailable');
    expect(readyLimits()).toBeNull();
  });

  it('a failed refresh after a good read flips ready back to unavailable', async () => {
    getRisk.mockResolvedValueOnce(SERVER);
    await useRiskStore.getState().hydrateRisk();
    getRisk.mockRejectedValueOnce(new Error('API /settings/risk → 500'));
    await useRiskStore.getState().hydrateRisk();
    expect(readyLimits()).toBeNull();
  });

  it('a 2xx missing a limit is unavailable, not ready with a default', async () => {
    const { maxTotalExposurePct: _drop, ...partial } = SERVER;
    void _drop;
    getRisk.mockResolvedValue(partial);
    await useRiskStore.getState().hydrateRisk();
    expect(useRiskStore.getState().riskStatus).toBe('unavailable');
  });

  it('computeMetrics produces no exposure while not ready', () => {
    useRiskStore.getState().computeMetrics([]);
    expect(useRiskStore.getState().metrics.totalExposurePct).toBe(0);
  });
});

describe('migrateRisk v5', () => {
  it('drops persisted limits but keeps counters', () => {
    const out = migrateRisk({ limits: { portfolioValue: 1 }, dailyRecommendations: 3, lastResetDate: '2026-01-01', symbols: ['A'] }, 4);
    expect('limits' in out).toBe(false);
    expect(out.dailyRecommendations).toBe(3);
    expect(out.lastResetDate).toBe('2026-01-01');
  });
});
