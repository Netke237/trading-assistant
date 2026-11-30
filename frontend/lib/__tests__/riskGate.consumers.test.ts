/**
 * MOBILE-P0 T3b-1: no sizing, scan request or position write is produced unless
 * riskStatus === 'ready'; when ready the backend's number is used.
 */
import { useRiskStore, RISK_UNAVAILABLE_MESSAGE } from '@/lib/riskStore';
import { scanSizingFromRisk, ScanSizingError } from '@/lib/stockScan';
import { usePortfolioStore, previewPosition, persistPosition } from '@/lib/portfolioStore';
import { resolveProfileToScanRequest } from '@/lib/scanScheduleResolve';
import type { PortfolioPosition } from '@/types/domain';
import type { SearchProfile } from '@/types/searchProfile';
import { SCAN_PARAM_DEFAULTS } from '@/lib/scanParamsStore';
import { DEFAULT_CONFIDENCE_GATE } from '@/lib/settingsStore';

const LIMITS = {
  portfolioValue: 321000, maxLossPerTradePct: 0.02, maxSingleStockPositionPct: 0.2, maxTotalStockExposurePct: 1,
  maxSingleTradeExposurePct: 0.05, maxTotalExposurePct: 0.25, maxConcurrentPositions: 10, maxDailyRecommendations: 5,
};

function setRisk(riskStatus: 'loading' | 'ready' | 'unavailable') {
  useRiskStore.setState({ riskStatus, limits: { ...LIMITS } });
}

const POS = {
  recId: 'r1', symbol: 'AAPL', contract: 'AAPL|185|2026-12-18|C', direction: 'Bullish', entryPrice: 2, contracts: 1,
} as unknown as PortfolioPosition;

const PROFILE = {
  id: 'p1', name: 'P', mode: 'stocks', createdAt: 'x', updatedAt: 'x',
  universe: { pick: 'SP500', customRaw: '', minPriceRaw: '', maxPriceRaw: '', minCapRaw: '', maxCapRaw: '', capUnit: 'B' },
  direction: 'Bullish', horizonPreset: 'Swing', holdMin: 5, holdMax: 15, scanOverrides: {},
  strategy: 'pullback_ema', strategyParams: { ...SCAN_PARAM_DEFAULTS },
  scanSettings: { confidenceGate: { ...DEFAULT_CONFIDENCE_GATE } },
} as unknown as SearchProfile;

describe.each(['loading', 'unavailable'] as const)('risk %s produces nothing', (status) => {
  beforeEach(() => { setRisk(status); (global as { fetch?: unknown }).fetch = jest.fn(); });

  it('scanSizingFromRisk throws', () => {
    expect(() => scanSizingFromRisk()).toThrow(ScanSizingError);
    expect(() => scanSizingFromRisk()).toThrow(RISK_UNAVAILABLE_MESSAGE);
  });

  it('resolveProfileToScanRequest (stocks) throws', () => {
    expect(() => resolveProfileToScanRequest(PROFILE)).toThrow(RISK_UNAVAILABLE_MESSAGE);
  });

  it('previewPosition / persistPosition send nothing', async () => {
    expect(await previewPosition(POS)).toEqual({ kind: 'rejected', detail: RISK_UNAVAILABLE_MESSAGE });
    expect(await persistPosition(POS)).toEqual({ ok: false, detail: RISK_UNAVAILABLE_MESSAGE });
    expect(global.fetch).not.toHaveBeenCalled();
  });

  it('addPosition is rejected without a request or a local row', async () => {
    usePortfolioStore.setState({ positions: [] });
    const r = await usePortfolioStore.getState().addPosition(POS);
    expect(r).toMatchObject({ ok: false, status: 'rejected', detail: RISK_UNAVAILABLE_MESSAGE });
    expect(usePortfolioStore.getState().positions).toHaveLength(0);
    expect(global.fetch).not.toHaveBeenCalled();
  });

  it('confirmAddedFill refuses', async () => {
    usePortfolioStore.setState({ positions: [{ ...POS, syncStatus: 'synced' } as PortfolioPosition] });
    const r = await usePortfolioStore.getState().confirmAddedFill(POS.contract, 2, 2.1);
    expect(r).toEqual({ ok: false, detail: RISK_UNAVAILABLE_MESSAGE });
    expect(global.fetch).not.toHaveBeenCalled();
  });
});

describe('risk ready uses the backend number', () => {
  beforeEach(() => setRisk('ready'));

  it('scanSizingFromRisk', () => {
    expect(scanSizingFromRisk()).toEqual({ accountSize: 321000, riskPct: 0.02 });
  });

  it('resolveProfileToScanRequest carries the account size', () => {
    const req = resolveProfileToScanRequest(PROFILE) as unknown as Record<string, unknown>;
    expect(req.account_size).toBe(321000);
    expect(req.risk_pct).toBe(0.02);
  });

  it('previewPosition posts portfolioValue from the store', async () => {
    const fetchMock = jest.fn().mockResolvedValue({ ok: false, status: 500, json: async () => ({}) });
    (global as { fetch?: unknown }).fetch = fetchMock;
    await previewPosition(POS);
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).portfolioValue).toBe(321000);
  });
});
