import React from 'react';
import { render, screen } from '@testing-library/react';
import { SearchProfileBar } from '../index';
import { useSearchProfilesStore } from '@/lib/searchProfilesStore';
import { useScanStore } from '@/lib/scanStore';
import { useScanParamsStore, SCAN_PARAM_DEFAULTS } from '@/lib/scanParamsStore';
import { useUniverseStore } from '@/lib/universeStore';
import { useSettingsStore, DEFAULT_CONFIDENCE_GATE } from '@/lib/settingsStore';
import { captureCurrentSnapshot } from '@/lib/searchProfileSnapshot';
import type { SearchProfile } from '@/types/searchProfile';

// The backend list the store reads; rows are { id, name, snapshot, schema_version }.
let backendRows: Array<Record<string, unknown>> = [];
jest.mock('@/lib/api', () => ({
  api: {
    getSearchProfiles: jest.fn(() => Promise.resolve(JSON.parse(JSON.stringify(backendRows)))),
    createSearchProfile: jest.fn(() => Promise.resolve({})),
    replaceSearchProfile: jest.fn(() => Promise.resolve({})),
    deleteSearchProfile: jest.fn(() => Promise.resolve()),
    getScanSchedule: jest.fn(() => Promise.resolve([])),
  },
}));

function rowOf(p: Record<string, unknown>, schema_version = 5) {
  const { id, name, ...snapshot } = p;
  return { id, name, snapshot, schema_version, created_at: '2026-11-01T00:00:00+00:00', updated_at: '2026-11-01T00:00:00+00:00' };
}

const validProfile: SearchProfile = {
  id: 'valid-profile-1',
  name: 'Valid Profile',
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

const STORAGE_KEY = 'bamendjou:search-profiles';

describe('SearchProfileBar — Malformed profile handling & future-version write barrier (#381)', () => {
  beforeEach(() => {
    backendRows = [];
    localStorage.clear();
    useScanStore.setState({
      screenerMode: 'stocks',
      scanState: 'IDLE',
      context: {
        universe: 'SP500',
        direction: 'Bullish',
        horizon: 'Swing',
        horizonPreset: 'Swing',
        holdMin: 5,
        holdMax: 15,
      },
      scanOverrides: {},
      activeStrategy: 'pullback_ema',
    });
    useScanParamsStore.setState({
      ...SCAN_PARAM_DEFAULTS,
    });
    useUniverseStore.setState({
      pick: 'SP500',
      customRaw: '',
      minPriceRaw: '10',
      maxPriceRaw: '500',
      minCapRaw: '1000',
      maxCapRaw: '',
      capUnit: 'M',
    });
    useSettingsStore.setState({
      confidenceGate: { ...DEFAULT_CONFIDENCE_GATE },
    });
    useSearchProfilesStore.setState({
      profiles: [],
      legacyTargetPctDropped: false,
    });
  });

  describe('Defect C3 — Malformed current-version profile', () => {
    it('hides a backend row whose snapshot is malformed and keeps the valid profile', async () => {
      const malformed = { ...validProfile, id: 'bad-profile', name: 'Bad Profile', updatedAt: null };
      backendRows = [rowOf(malformed as never), rowOf(validProfile as never)];
      await useSearchProfilesStore.getState().syncFromBackend();

      const profiles = useSearchProfilesStore.getState().profiles;
      expect(profiles).toHaveLength(1);
      expect(profiles[0].id).toBe('valid-profile-1');
      expect(profiles[0].name).toBe('Valid Profile');
    });

    it('leaves a legacy payload holding a malformed profile untouched and uploads nothing', async () => {
      const malformed = { ...validProfile, id: 'bad-profile-only', updatedAt: null };
      const raw = JSON.stringify({ version: 5, state: { profiles: [malformed, validProfile] } });
      localStorage.setItem(STORAGE_KEY, raw);

      await useSearchProfilesStore.getState().syncFromBackend();

      expect(localStorage.getItem(STORAGE_KEY)).toBe(raw);
      expect(useSearchProfilesStore.getState().profiles).toHaveLength(0);
    });

    it('renders SearchProfileBar safely without crash even if an invalid profile exists in memory', () => {
      // Force an invalid profile with null updatedAt into state
      useSearchProfilesStore.setState({
        profiles: [
          { ...validProfile, id: 'bad-null-timestamp', updatedAt: null as unknown as string },
          validProfile,
        ],
      });

      render(<SearchProfileBar />);

      // The bar renders without throwing a TypeError
      expect(screen.getByRole('combobox')).toBeInTheDocument();
      // Dropdown option includes Valid Profile
      expect(screen.getByRole('option', { name: /Valid Profile/i })).toBeInTheDocument();
      // Malformed profile is omitted from options
      expect(screen.queryByRole('option', { name: /bad-null-timestamp/i })).not.toBeInTheDocument();
    });
  });

  describe('Finding S3 — Unknown future-version payload', () => {
    const futureRaw = JSON.stringify({
      version: 9999,
      state: { profiles: [validProfile], futureAuditSentinel: 'must-survive-older-client' },
    });

    it('preserves exact future envelope disk bytes across a load (beforeRaw === afterRaw)', async () => {
      localStorage.setItem(STORAGE_KEY, futureRaw);
      await useSearchProfilesStore.getState().syncFromBackend();
      expect(localStorage.getItem(STORAGE_KEY)).toBe(futureRaw);
      expect(useSearchProfilesStore.getState().profiles).toHaveLength(0);
    });

    it('later writes go to the backend and never touch a future-version envelope on disk', async () => {
      localStorage.setItem(STORAGE_KEY, futureRaw);
      await useSearchProfilesStore.getState().syncFromBackend();

      const id = await useSearchProfilesStore.getState().saveProfile('Brand New Profile', captureCurrentSnapshot('stocks'));

      expect(useSearchProfilesStore.getState().profiles.map((p) => p.id)).toEqual([id]);
      const parsedDisk = JSON.parse(localStorage.getItem(STORAGE_KEY)!);
      expect(localStorage.getItem(STORAGE_KEY)).toBe(futureRaw);
      expect(parsedDisk.version).toBe(9999);
      expect(parsedDisk.state.futureAuditSentinel).toBe('must-survive-older-client');
    });
  });
});
