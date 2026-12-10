/**
 * UNIVERSE-PICK-STATE: the universe picked on Step 2 is the universe that is
 * scanned. Reproduces the defect where a stale scanStore.context.universe
 * ('SP500') beat the highlighted Technology card, where a pick made with no
 * context left old results on screen, and where the startup restore from the
 * backend overwrote the pick.
 */
import { runStockScan } from '@/lib/stockScan';
import { useScanStore } from '@/lib/scanStore';
import { useUniverseStore } from '@/lib/universeStore';
import { selectUniversePick } from '@/lib/universeSelection';
import { contextFromScanRequest } from '@/lib/scanContextFromResult';
import { scanCoverageLine, recordedUniverseMatchesPick, UNIVERSE_CHANGED_MESSAGE } from '@/lib/universeResolution';
import { useRiskStore } from '@/lib/riskStore';
import { api } from '@/lib/api';

jest.mock('@/lib/api', () => ({
  api: { postStockScan: jest.fn(), getLastStockScanStatus: jest.fn() },
  API_BASE_URL: 'http://localhost:8000',
}));

const CTX = {
  universe: 'SP500', direction: 'Bullish', horizon: 'Swing (5–15d)',
  horizonPreset: 'Swing', holdMin: 5, holdMax: 15,
};
const OLD_RESULT = { scan_id: 'OLD', timestamp: 't', rejected: [], candidates: [] };

beforeEach(() => {
  useRiskStore.setState({ riskStatus: 'ready' });
  (api.postStockScan as jest.Mock).mockReset().mockResolvedValue({ scan_id: 'NEW', timestamp: 't', rejected: [], candidates: [] });
  (api.getLastStockScanStatus as jest.Mock).mockReset().mockResolvedValue({ status: 'idle', updated_at: null, strategy: null });
  useUniverseStore.setState({ pick: 'SP500', pickChosen: false } as never);
  useScanStore.setState({
    context: null, scanOverrides: {}, stockScanResult: null, scanResult: null,
    rejectedLog: [{ symbol: 'X', reason: 'r' }], scanState: 'IDLE', stockScanError: null,
  } as never);
});

describe('the scan reads the Step 2 pick, not a stale context', () => {
  it('a stale SP500 context does not beat a Technology pick (Stocks scan)', async () => {
    useScanStore.setState({ context: CTX } as never);
    useUniverseStore.setState({ pick: 'SECTOR:XLK' });
    await runStockScan('pullback_ema');
    expect((api.postStockScan as jest.Mock).mock.calls[0][0].universe).toEqual(['SECTOR:XLK']);
  });

  it('a null context and a Technology pick scans Technology', async () => {
    useUniverseStore.setState({ pick: 'SECTOR:XLK' });
    await runStockScan('pullback_ema');
    expect((api.postStockScan as jest.Mock).mock.calls[0][0].universe).toEqual(['SECTOR:XLK']);
  });
});

describe('selectUniversePick', () => {
  it('with a null context it still clears the old results', () => {
    useScanStore.setState({ stockScanResult: OLD_RESULT, scanResult: OLD_RESULT } as never);
    selectUniversePick('SECTOR:XLK');
    expect(useUniverseStore.getState().pick).toBe('SECTOR:XLK');
    expect(useScanStore.getState().stockScanResult).toBeNull();
    expect(useScanStore.getState().scanResult).toBeNull();
    expect(useScanStore.getState().rejectedLog).toEqual([]);
  });

  it('keeps an existing context label in step and clears results', () => {
    useScanStore.setState({ context: CTX, stockScanResult: OLD_RESULT } as never);
    selectUniversePick('SECTOR:XLK');
    expect(useScanStore.getState().context?.universe).toBe('SECTOR:XLK');
    expect(useScanStore.getState().stockScanResult).toBeNull();
  });

  it('re-clicking the already picked universe keeps the results', () => {
    useUniverseStore.setState({ pick: 'SECTOR:XLK' });
    useScanStore.setState({ stockScanResult: OLD_RESULT } as never);
    selectUniversePick('SECTOR:XLK');
    expect(useScanStore.getState().stockScanResult).toEqual(OLD_RESULT);
  });
});

describe('restoring the pick at startup never overrides a user pick', () => {
  it('restorePick is ignored once the user has picked', () => {
    selectUniversePick('SECTOR:XLK');
    useUniverseStore.getState().restorePick('SP500');
    expect(useUniverseStore.getState().pick).toBe('SECTOR:XLK');
  });
  it('restorePick applies while the user has not picked', () => {
    useUniverseStore.getState().restorePick('NDX100');
    expect(useUniverseStore.getState().pick).toBe('NDX100');
  });
});

describe('a context rebuilt from a saved scan reports what the scan covered', () => {
  const rc = (universe: string[]) => ({
    universe, direction: 'Bullish', horizon: 'Swing', horizon_preset: 'Swing',
    hold_min_days: 5, hold_max_days: 15,
  });
  it('single known preset is reported as is', () => {
    expect(contextFromScanRequest(rc(['SECTOR:XLK']))?.universe).toBe('SECTOR:XLK');
  });
  it('an explicit symbol list is not reported as SP500', () => {
    expect(contextFromScanRequest(rc(['AAPL', 'MSFT']))?.universe).toBe('Custom');
  });
  it('an unusable record still gives no context', () => {
    expect(contextFromScanRequest(null)).toBeNull();
  });
});

describe('scanCoverageLine', () => {
  it('names the sector from the same resolved universe the request carries', () => {
    expect(scanCoverageLine('SECTOR:XLK', '', [])).toBe('Will scan: Technology sector (S&P 500 members)');
  });
  it('names a full preset', () => {
    expect(scanCoverageLine('SP500', '', [])).toBe('Will scan: S&P 500');
  });
  it('counts custom symbols', () => {
    expect(scanCoverageLine('Custom', 'AAPL, MSFT', [])).toBe('Will scan: 2 custom symbols');
  });
  it('counts watchlist symbols', () => {
    expect(scanCoverageLine('Watchlist', '', ['AAPL'])).toBe('Will scan: 1 watchlist symbol');
  });
});

describe('audit round 1', () => {
  it('G1: a pick with no context survives a reload', async () => {
    selectUniversePick('SECTOR:XLK');
    const saved = localStorage.getItem('bamendjou:universe')!;
    useUniverseStore.setState({ pick: 'SP500', pickChosen: false });
    localStorage.setItem('bamendjou:universe', saved);
    await useUniverseStore.persist.rehydrate();
    expect(useUniverseStore.getState().pick).toBe('SECTOR:XLK');
  });

  it('G3: a scan that returns after the pick changed is discarded', async () => {
    let answer: (v: unknown) => void = () => {};
    (api.postStockScan as jest.Mock).mockReturnValue(new Promise((r) => { answer = r; }));
    const run = runStockScan('pullback_ema');
    selectUniversePick('SECTOR:XLK');
    answer(OLD_RESULT);
    await run;
    expect(useScanStore.getState().stockScanResult).toBeNull();
    expect(useScanStore.getState().stockScanError).toBe(UNIVERSE_CHANGED_MESSAGE);
    expect(useScanStore.getState().scanState).toBe('FAILED');
  });

  it('G4: changing the pick clears Pre-Breakout and Fib results, with or without a context', () => {
    for (const context of [null, CTX]) {
      useUniverseStore.setState({ pick: 'SP500' });
      useScanStore.setState({ context, preBreakoutResults: [{ symbol: 'JPM' }], fibPullbackResults: [{ symbol: 'JPM' }] } as never);
      selectUniversePick('SECTOR:XLK');
      expect(useScanStore.getState().preBreakoutResults).toEqual([]);
      expect(useScanStore.getState().fibPullbackResults).toEqual([]);
    }
  });

  it.each([
    [['SP500'], 'SECTOR:XLK', '', false],
    [['SECTOR:XLK'], 'SECTOR:XLK', '', true],
    [['MSFT', 'AAPL'], 'Custom', 'AAPL MSFT', true],
    [['AAPL'], 'Custom', 'AAPL MSFT', false],
    [['SP500'], 'Watchlist', '', false],
    [['TSLA', 'NVDA'], 'Watchlist', '', false],
    [undefined, 'SECTOR:XLK', '', true],
  ])('G2: record %j against pick %s', (recorded, pick, raw, covered) => {
    expect(recordedUniverseMatchesPick(recorded, pick, raw)).toBe(covered);
  });

  it('R2-3: a Watchlist pick accepts only a scan of exactly the watchlist', () => {
    expect(recordedUniverseMatchesPick(['PEP', 'KO'], 'Watchlist', '', ['KO', 'PEP'])).toBe(true);
    expect(recordedUniverseMatchesPick(['TSLA', 'NVDA'], 'Watchlist', '', ['KO', 'PEP'])).toBe(false);
  });
});
