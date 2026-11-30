import { useSearchProfilesStore } from '../searchProfilesStore';
import { api } from '@/lib/api';
import type { SearchProfile, SearchProfileSnapshot } from '@/types/searchProfile';
import { DEFAULT_CONFIDENCE_GATE } from '@/lib/settingsStore';
import { SCAN_PARAM_DEFAULTS } from '@/lib/scanParamsStore';

const STORAGE_KEY = 'bamendjou:search-profiles';

jest.mock('@/lib/api', () => ({
  api: {
    createSearchProfile: jest.fn(),
    replaceSearchProfile: jest.fn(),
    deleteSearchProfile: jest.fn(),
    getScanSchedule: jest.fn(() => Promise.resolve([])),
  },
}));
const mockApi = api as unknown as Record<'createSearchProfile' | 'replaceSearchProfile' | 'deleteSearchProfile', jest.Mock>;

const baselineProfile: SearchProfile = {
  id: 'baseline-profile-1',
  name: 'Baseline Profile',
  mode: 'stocks',
  createdAt: '2026-10-21T10:00:00.000Z',
  updatedAt: '2026-10-21T10:30:00.000Z',
  universe: {
    pick: 'SP500',
    customRaw: '',
    minPriceRaw: '10',
    maxPriceRaw: '500',
    minCapRaw: '1000',
    maxCapRaw: '',
    capUnit: 'M',
  },
  direction: 'Bullish',
  horizonPreset: 'Swing',
  holdMin: 5,
  holdMax: 15,
  scanOverrides: {},
  strategy: 'pullback_ema',
  strategyParams: {
    ...SCAN_PARAM_DEFAULTS,
    pullbackTolerancePct: 0.08,
  },
  scanSettings: {
    confidenceGate: { ...DEFAULT_CONFIDENCE_GATE },
  },
};

const newSnapshot: SearchProfileSnapshot = {
  mode: 'stocks',
  universe: {
    pick: 'NDX100',
    customRaw: '',
    minPriceRaw: '20',
    maxPriceRaw: '200',
    minCapRaw: '',
    maxCapRaw: '',
    capUnit: 'B',
  },
  direction: 'Bearish',
  horizonPreset: 'Intraday',
  holdMin: 1,
  holdMax: 5,
  scanOverrides: {},
  strategy: 'breakout_base',
  strategyParams: {
    ...SCAN_PARAM_DEFAULTS,
    breakoutVolumeMult: 2.0,
  },
  scanSettings: {
    confidenceGate: { ...DEFAULT_CONFIDENCE_GATE },
  },
};

describe('searchProfilesStore — a refused backend write leaves memory unchanged (Issue #398, now backend-first)', () => {
  beforeEach(() => {
    localStorage.clear();
    Object.values(mockApi).forEach((m) => m.mockReset());
    useSearchProfilesStore.setState({
      profiles: [baselineProfile],
      legacyTargetPctDropped: false,
      staleScheduleEntryIds: [],
      error: false,
    });
  });

  it.each(['saveProfile', 'updateProfile', 'renameProfile', 'deleteProfile'] as const)(
    '%s rejects and restores the previous list when the backend refuses',
    async (action) => {
      mockApi.createSearchProfile.mockRejectedValue(new Error('refused'));
      mockApi.replaceSearchProfile.mockRejectedValue(new Error('refused'));
      mockApi.deleteSearchProfile.mockRejectedValue(new Error('refused'));
      const s = useSearchProfilesStore.getState();
      const run = {
        saveProfile: () => s.saveProfile('Failed New Profile', newSnapshot),
        updateProfile: () => s.updateProfile(baselineProfile.id, { ...newSnapshot, direction: 'Bearish' }),
        renameProfile: () => s.renameProfile(baselineProfile.id, 'Renamed Name'),
        deleteProfile: () => s.deleteProfile(baselineProfile.id),
      }[action];
      await expect(run()).rejects.toThrow('refused');
      expect(useSearchProfilesStore.getState().profiles).toEqual([baselineProfile]);
      expect(useSearchProfilesStore.getState().error).toBe(true);
    },
  );

  it('writes never touch a legacy localStorage payload (a future-version one stays byte for byte)', async () => {
    const futureRaw = JSON.stringify({ version: 9999, state: { profiles: [baselineProfile], _futureSentinel: 'preserve-me' } });
    localStorage.setItem(STORAGE_KEY, futureRaw);
    mockApi.createSearchProfile.mockResolvedValue({});
    mockApi.replaceSearchProfile.mockResolvedValue({});
    mockApi.deleteSearchProfile.mockResolvedValue(undefined);
    const s = useSearchProfilesStore.getState();
    const id = await s.saveProfile('New', newSnapshot);
    await s.updateProfile(id, { ...newSnapshot, direction: 'Bullish' });
    await s.renameProfile(id, 'Renamed');
    await s.deleteProfile(id);
    expect(localStorage.getItem(STORAGE_KEY)).toBe(futureRaw);
  });
});
