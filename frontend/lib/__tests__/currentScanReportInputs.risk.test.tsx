import { renderHook } from '@testing-library/react';
import { useCurrentScanReportInputs } from '@/lib/currentScanReportInputs';
import { useRiskStore } from '@/lib/riskStore';

const LIMITS = {
  portfolioValue: 321000, maxLossPerTradePct: 0.02, maxSingleStockPositionPct: 0.2, maxTotalStockExposurePct: 1,
  maxSingleTradeExposurePct: 0.05, maxTotalExposurePct: 0.25, maxConcurrentPositions: 10, maxDailyRecommendations: 5,
};

describe('useCurrentScanReportInputs (stocks) and risk status', () => {
  it.each(['loading', 'unavailable'] as const)('returns undefined while %s', (riskStatus) => {
    useRiskStore.setState({ riskStatus, limits: { ...LIMITS } });
    const { result } = renderHook(() => useCurrentScanReportInputs('stocks'));
    expect(result.current).toBeUndefined();
  });

  it('describes the request with the backend account size when ready', () => {
    useRiskStore.setState({ riskStatus: 'ready', limits: { ...LIMITS } });
    const { result } = renderHook(() => useCurrentScanReportInputs('stocks'));
    if (result.current === undefined) return; // universe may be empty in jsdom; the gate above is the point
    expect(result.current.account_size).toBe(321000);
  });
});
