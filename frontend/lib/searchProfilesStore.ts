/*
 * Search-profiles store — the BACKEND is the single source of truth (MOBILE-P0 T6).
 *
 * `profiles` holds the last list successfully read from GET /api/search-profiles,
 * as client SearchProfile objects: the row's id and name plus its opaque
 * `snapshot` (everything else the client saved, including createdAt/updatedAt).
 * The server never interprets the snapshot, so a field this build does not know
 * survives a round trip. Rows this build cannot represent (a newer
 * schema_version, or a snapshot that fails isValidSearchProfile) are hidden, not
 * deleted. Before the first load the list is empty. A failed read keeps the last
 * good list and sets `error`.
 *
 * Writes go to the backend with optimistic UI; a failure reverts only the
 * affected id, sets `error` and rejects, so the caller can show the message.
 * The profile id is client-generated and stable: scan-schedule entries
 * reference it as `profile_id`.
 *
 * No persist(): the old key 'bamendjou:search-profiles' is only READ once by
 * `migrateLegacyIfBackendEmpty` (merge-by-key upload, verify, backup, remove).
 * The key is never renamed. A payload above the current version, or holding a
 * profile the app cannot represent, is reported 'unrepresentable' and left
 * untouched.
 */

import { create } from 'zustand';
import type { SearchProfile, SearchProfileSnapshot } from '@/types/searchProfile';
import { api, type SearchProfileRow } from '@/lib/api';
import { DEFAULT_SPREADS } from '@/lib/settingsStore';
import { resolveProfileToScanRequest } from '@/lib/scanScheduleResolve';
import { OVERRIDE_FIELDS } from '@/lib/scanParamsStore';
import { assertStrategyScanOverrides } from '@/lib/strategyScanValidation';
import { isValidSearchProfile } from '@/lib/searchProfileValidation';
import { migrateLegacyIfBackendEmpty, type LegacyParseResult } from '@/lib/legacyUpload';

export const SEARCH_PROFILES_STORAGE_KEY = 'bamendjou:search-profiles';

function genId(): string {
  return Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
}

/** The snapshot schema this build writes; also the highest version it reads. */
export const CURRENT_SEARCH_PROFILES_SCHEMA_VERSION = 5;

/**
 * Presence probe for scripts/state.py:
 * Pins that a failed profile write does not leave the unwritten change active in
 * memory: every write reverts its optimistic change when the backend refuses it.
 */
export const rollbackSearchProfilesOnWriteFailure = true;

interface SearchProfilesState {
  profiles: SearchProfile[];
  /** True once a backend read has succeeded at least once. */
  loaded: boolean;
  /** True when the last read or write failed; cleared by the next success. */
  error: boolean;
  /** Set when the legacy migration dropped a custom rr target; shown once in Step 3. */
  legacyTargetPctDropped: boolean;
  dismissLegacyTargetPctNotice: () => void;
  /** Schedule-entry ids whose automatic re-sync push (see resyncScheduleEntriesForProfile
   *  below) failed after retries — the Settings UI reads this to show a
   *  "may be out of date" badge per entry rather than failing silently. */
  staleScheduleEntryIds: string[];
  /** Resolve to the new profile id; reject (after reverting) when validation or the backend refuses. */
  saveProfile:   (name: string, snapshot: SearchProfileSnapshot) => Promise<string>;
  updateProfile: (id: string, snapshot: SearchProfileSnapshot) => Promise<void>;
  renameProfile: (id: string, name: string) => Promise<void>;
  deleteProfile: (id: string) => Promise<void>;
  clearStaleScheduleEntry: (entryId: string) => void;
  syncFromBackend: () => Promise<void>;
}

export function migrateSearchProfiles(persistedState: unknown, version: number): { profiles: unknown[]; legacyTargetPctDropped: boolean } {
    const st = { ...((persistedState ?? {}) as Record<string, unknown>) };
    // ROUND 5 finding 3. `seedOverrides` was appended to the `version < 2`
    // branch AFTER v2 had already shipped (v2 landed with only the spreads
    // knob at 038aa2d1; the overrides half arrived at d1ea97c9), and zustand
    // calls migrate only when the stored version DIFFERS from the configured
    // one — so a store already stamped 2 never re-entered it, and the
    // user's `iv_rank_pass_max: 20` stayed inert on every chain without a
    // rank source. Same defect shape as scanStore's (finding 2). Bumped to
    // 3 so the seeding actually reaches those stores.
    //
    // Idempotent by construction: seedOverrides returns the input untouched
    // unless `iv_rank_pass_max` is a number AND `iv_abs_pass_max` is absent,
    // so running it at v2 and again at v3 cannot double-apply or overwrite a
    // value the user has since set.
    if (version < 3) {
      // PHASE-A-SPREAD-BASIS-2026-09-06 split the spread picker's single
      // sell-premium cut-off into a percentile knob and an absolute one.
      // settingsStore got a v23->v24 migration for the LIVE value; a profile
      // carries its OWN frozen copy of the same block
      // (searchProfileSnapshot.ts bakes in `spreads: { ...settings.spreads }`),
      // and that copy was left at the pre-split shape.
      //
      // Applying it matters because the profile's copy is what
      // resolveProfileToScanRequest re-resolves for a scheduled scan: with
      // `ivAbsThreshold` undefined the key is omitted from the request body
      // entirely, and on a Tradier-only chain that flips choose_primary from
      // bear_put (debit, long premium) to bear_call (credit, short premium,
      // assignment exposure). Round 1's finding (d), surviving in a store
      // that was not migrated with the other two.
      //
      // Seeded from THAT PROFILE's own ivRankThreshold, not the constant and
      // not the live setting, for the same reason settingsStore seeds from
      // the user's own: whoever moved the old single knob meant it for the
      // chains they actually see, which are the absolute ones. Reading the
      // live setting here would let a later, unrelated change to Settings
      // rewrite what a saved profile means.
      //
      // PHASE A MOVED TWO KNOBS, and a profile freezes BOTH. The second is
      // the Step-3 execution parameter `iv_rank_pass_max`, captured into
      // `scanOverrides` by searchProfileSnapshot.ts:23. Post-split the
      // scorer reads `iv_abs_pass_max` whenever the basis is not 'rank'
      // (stock_scorer._rule_vol), and the two keys deliberately do not leak
      // across bases — so a stored `iv_rank_pass_max` is simply INERT on
      // every chain without a rank source, i.e. most of them. That is round
      // 1's finding (c) surviving in stored form: the user's own ceiling of
      // 20 against a 30% absolute IV yields PASS 90 where they asked for
      // CAUTION 55, a 35-point swing on a weighted component.
      //
      // Same seeding rule as the spread knob below, for the same reason.
      const seedOverrides = (raw: unknown): unknown => {
        if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) return raw;
        const ov = raw as Record<string, unknown>;
        if (typeof ov.iv_rank_pass_max !== 'number') return raw;
        if (ov.iv_abs_pass_max !== undefined) return raw;
        return { ...ov, iv_abs_pass_max: ov.iv_rank_pass_max };
      };

      const profiles = Array.isArray(st.profiles) ? st.profiles : [];
      st.profiles = profiles.map((profile) => {
        if (typeof profile !== 'object' || profile === null) return profile;
        const p = profile as Record<string, unknown>;

        // Applies to STOCKS profiles too — the Step-3 panel is shared, so
        // `scanOverrides` is frozen whatever the mode. Done before the
        // spreads block, which returns early on a profile without one.
        const overrides = seedOverrides(p.scanOverrides);
        const withOverrides = overrides === p.scanOverrides
          ? p
          : { ...p, scanOverrides: overrides };

        const scanSettings = withOverrides.scanSettings;
        if (typeof scanSettings !== 'object' || scanSettings === null) return withOverrides;
        const ss = scanSettings as Record<string, unknown>;
        const spreads = ss.spreads;
        // Stocks profiles carry no `spreads` block at all — leave them be
        // rather than inventing one.
        if (typeof spreads !== 'object' || spreads === null) return withOverrides;
        const sp = spreads as Record<string, unknown>;
        if (sp.ivAbsThreshold !== undefined) return withOverrides;
        return {
          ...withOverrides,
          scanSettings: {
            ...ss,
            spreads: {
              ...sp,
              ivAbsThreshold: typeof sp.ivRankThreshold === 'number'
                ? sp.ivRankThreshold
                : DEFAULT_SPREADS.ivAbsThreshold,
            },
          },
        };
      });
    }
    if (version < 4) {
      let dropped = st.legacyTargetPctDropped === true;
      st.profiles = (Array.isArray(st.profiles) ? st.profiles : []).map((raw) => {
        if (!raw || typeof raw !== 'object') return raw;
        const profile = raw as Record<string, unknown>;
        const original = profile.scanOverrides;
        if (!original || typeof original !== 'object' || Array.isArray(original)) return raw;
        const overrides = { ...(original as Record<string, unknown>) };
        for (const key of ['rr_bullish_target_pct', 'rr_bearish_target_pct']) {
          if (key in overrides) {
            if (overrides[key] !== 0.08) dropped = true;
            delete overrides[key];
          }
        }
        return { ...profile, scanOverrides: overrides };
      });
      st.legacyTargetPctDropped = dropped;
    }
    if (version < 5) {
      // STOCKS-HORIZON-T1 H5: a saved stocks profile's strategy fields
      // became overrides of the backend horizon profile. The stored values
      // were full copies of the old hardcoded defaults, so every override
      // resets to "follow the profile". Removed rather than written as
      // null: captureCurrentSnapshot stores only the overrides that are
      // set, so a migrated profile has the shape a fresh save would have
      // and does not read as modified. Other saved fields are kept.
      st.profiles = (Array.isArray(st.profiles) ? st.profiles : []).map((raw) => {
        if (!raw || typeof raw !== 'object') return raw;
        const profile = raw as Record<string, unknown>;
        const sp = profile.strategyParams;
        if (!sp || typeof sp !== 'object' || Array.isArray(sp)) return raw;
        const kept = { ...(sp as Record<string, unknown>) };
        for (const f of OVERRIDE_FIELDS) delete kept[f];
        return { ...profile, strategyParams: kept };
      });
    }
    return { ...st, profiles: Array.isArray(st.profiles) ? st.profiles : [], legacyTargetPctDropped: st.legacyTargetPctDropped === true };
}

/** The wire form of a profile: id and name are columns, the rest is the opaque snapshot. */
function toBody(p: SearchProfile): { name: string; snapshot: Record<string, unknown>; schema_version: number } {
  const { id: _id, name, ...snapshot } = p;
  void _id;
  return { name, snapshot: snapshot as Record<string, unknown>, schema_version: CURRENT_SEARCH_PROFILES_SCHEMA_VERSION };
}

/** A backend row as a client profile, or null when this build cannot represent it. */
function fromRow(row: SearchProfileRow): SearchProfile | null {
  if (typeof row?.id !== 'string' || typeof row.name !== 'string') return null;
  if (typeof row.schema_version !== 'number' || row.schema_version > CURRENT_SEARCH_PROFILES_SCHEMA_VERSION) return null;
  if (row.snapshot === null || typeof row.snapshot !== 'object' || Array.isArray(row.snapshot)) return null;
  const p: Record<string, unknown> = { ...row.snapshot, id: row.id, name: row.name };
  if (p.createdAt === undefined) p.createdAt = row.created_at;
  if (p.updatedAt === undefined) p.updatedAt = row.updated_at;
  return isValidSearchProfile(p) ? p : null;
}

async function fetchBackendProfiles(): Promise<SearchProfile[]> {
  const rows = await api.getSearchProfiles();
  if (!Array.isArray(rows)) throw new Error('bad /api/search-profiles');
  const out: SearchProfile[] = [];
  for (const r of rows) {
    const p = fromRow(r);
    if (p) out.push(p);
  }
  return out;
}

/**
 * Parse the raw legacy payload (zustand persist envelope) through the store's
 * own migrateSearchProfiles. Unrepresentable (left untouched, nothing uploaded):
 * a version above the current one, a profile isValidSearchProfile rejects, or a
 * duplicate id. A migration that intentionally resets or drops a field (the
 * versioned branches) is not a loss: the raw payload is also copied to the backup key.
 */
export function parseLegacySearchProfiles(raw: string): LegacyParseResult<SearchProfile> {
  const env = JSON.parse(raw) as { state?: unknown; version?: unknown } | null;
  if (env === null || typeof env !== 'object' || env.state === null || typeof env.state !== 'object') {
    throw new Error('malformed legacy search profiles');
  }
  const version = typeof env.version === 'number' ? env.version : 0;
  if (version > CURRENT_SEARCH_PROFILES_SCHEMA_VERSION) return { items: [], unrepresentable: true };
  if (!Array.isArray((env.state as { profiles?: unknown }).profiles)) throw new Error('malformed legacy search profiles');
  const migrated = migrateSearchProfiles(env.state, version).profiles;
  const items = migrated.filter(isValidSearchProfile);
  if (items.length !== migrated.length) return { items: [], unrepresentable: true };
  if (new Set(items.map((p) => p.id)).size !== items.length) return { items: [], unrepresentable: true };
  return { items };
}

/** True when the raw legacy payload carries (or its migration raises) the dropped-target notice. */
function legacyNoticeIn(raw: string | null): boolean {
  if (raw === null) return false;
  try {
    const env = JSON.parse(raw) as { state?: { legacyTargetPctDropped?: unknown }; version?: unknown };
    const version = typeof env.version === 'number' ? env.version : 0;
    if (version > CURRENT_SEARCH_PROFILES_SCHEMA_VERSION || !env.state || typeof env.state !== 'object') return false;
    return migrateSearchProfiles(env.state, version).legacyTargetPctDropped === true;
  } catch {
    return false;
  }
}

function readLegacyRaw(): string | null {
  try {
    return typeof window !== 'undefined' ? window.localStorage.getItem(SEARCH_PROFILES_STORAGE_KEY) : null;
  } catch {
    return null;
  }
}

function sameProfiles(a: SearchProfile[], b: SearchProfile[]): boolean {
  return a.length === b.length && a.every((p, i) => p === b[i] || JSON.stringify(p) === JSON.stringify(b[i]));
}

function assertOverrides(snapshot: SearchProfileSnapshot): void {
  if (snapshot.strategyParams) {
    assertStrategyScanOverrides({
      pullbackTolerancePct: snapshot.strategyParams.pullbackTolerancePct,
      maCrossoverLookback: snapshot.strategyParams.maCrossoverLookback,
      breakoutVolumeMult: snapshot.strategyParams.breakoutVolumeMult,
    });
  }
}

// Writes in flight; a read that raced with one is not applied (the next sync is).
let pendingWrites = 0;

export const useSearchProfilesStore = create<SearchProfilesState>()((set, get) => {
  // Revert only this id, leaving any other concurrent change intact.
  const restore = (id: string, prev: SearchProfile | null, idx: number) => {
    const rest = get().profiles.filter((p) => p.id !== id);
    if (prev) rest.splice(Math.min(idx, rest.length), 0, prev);
    set({ profiles: rest, error: true });
  };

  // Optimistic change of one profile (or its removal when `next` is null); backend first.
  const write = async (id: string, next: SearchProfile | null, send: () => Promise<unknown>): Promise<void> => {
    const idx = get().profiles.findIndex((p) => p.id === id);
    const prev = idx >= 0 ? get().profiles[idx] : null;
    const profiles = get().profiles;
    if (next === null) set({ profiles: profiles.filter((p) => p.id !== id) });
    else if (idx >= 0) set({ profiles: profiles.map((p) => (p.id === id ? next : p)) });
    else set({ profiles: [...profiles, next] });
    pendingWrites++;
    try {
      await send();
      set({ error: false });
    } catch (err) {
      restore(id, prev, idx);
      throw err instanceof Error ? err : new Error(String(err));
    } finally {
      pendingWrites--;
    }
  };

  return {
    profiles: [],
    loaded: false,
    error: false,
    legacyTargetPctDropped: false,
    dismissLegacyTargetPctNotice: () => set({ legacyTargetPctDropped: false }),
    staleScheduleEntryIds: [],
    saveProfile: async (name, snapshot) => {
      assertOverrides(snapshot);
      const now = new Date().toISOString();
      const id = genId();
      const next: SearchProfile = { ...snapshot, id, name, createdAt: now, updatedAt: now };
      await write(id, next, () => api.createSearchProfile({ id, ...toBody(next) }));
      void resyncScheduleEntriesForProfile(id);
      return id;
    },
    updateProfile: async (id, snapshot) => {
      assertOverrides(snapshot);
      const cur = get().profiles.find((p) => p.id === id);
      if (!cur) return;
      const next: SearchProfile = { ...cur, ...snapshot, updatedAt: new Date().toISOString() };
      await write(id, next, () => api.replaceSearchProfile(id, toBody(next)));
      void resyncScheduleEntriesForProfile(id);
    },
    // Bumps updatedAt too, so a rename reorders the dropdown's
    // most-recently-touched-first sort the same way an edit would.
    renameProfile: async (id, name) => {
      const cur = get().profiles.find((p) => p.id === id);
      if (!cur) return;
      const next: SearchProfile = { ...cur, name, updatedAt: new Date().toISOString() };
      await write(id, next, () => api.replaceSearchProfile(id, toBody(next)));
    },
    deleteProfile: async (id) => {
      if (!get().profiles.some((p) => p.id === id)) return;
      await write(id, null, () => api.deleteSearchProfile(id));
    },
    clearStaleScheduleEntry: (entryId) => set((s) => ({
      staleScheduleEntryIds: s.staleScheduleEntryIds.filter((id) => id !== entryId),
    })),
    syncFromBackend: async () => {
      const rawBefore = readLegacyRaw();
      try {
        const result = await migrateLegacyIfBackendEmpty<SearchProfile>({
          key: SEARCH_PROFILES_STORAGE_KEY,
          parse: parseLegacySearchProfiles,
          fetchBackend: fetchBackendProfiles,
          keyOf: (p) => p.id,
          upload: async (items) => {
            // Only profiles missing on the backend reach here; create is a no-op
            // for an existing id, so a backend profile is never overwritten.
            for (const p of items) await api.createSearchProfile({ id: p.id, ...toBody(p) });
          },
        });
        if (result === 'migrated' && legacyNoticeIn(rawBefore)) set({ legacyTargetPctDropped: true });
      } catch {
        // migration never blocks the read; the local copy stays for the next load
      }
      try {
        const profiles = await fetchBackendProfiles();
        if (pendingWrites > 0) return;
        // A no-op sync keeps the reference: subscribers do not re-render for nothing.
        set({
          profiles: sameProfiles(get().profiles, profiles) ? get().profiles : profiles,
          loaded: true,
          error: false,
        });
      } catch {
        set({ error: true }); // keep the last successfully loaded list
      }
    },
  };
});

/**
 * Part 3, §3.4 — after a successful profile save, look up whether any
 * schedule entry references it, and if so, re-resolve that profile into a
 * fresh request body (the same client-side resolution manual Run Scan uses)
 * and PUT each such entry's `resolved_request` with it. This is the entire
 * mechanism behind "a schedule always reflects the profile's last explicit
 * save" — the backend never reads localStorage, it just receives pushes,
 * including this automatic one triggered by the save action itself.
 *
 * Retries a failed push a bounded number of times before surfacing a
 * visible "may be stale" indicator (staleScheduleEntryIds) rather than
 * failing silently — a network blip or backend restart mid-save must not
 * leave an entry silently running a stale resolved_request indefinitely.
 */
async function resyncScheduleEntriesForProfile(profileId: string): Promise<void> {
  let entries;
  try {
    entries = await api.getScanSchedule();
  } catch {
    return; // backend unreachable — nothing to re-sync; the local save already succeeded
  }
  if (!Array.isArray(entries)) return;
  // An Income entry has no search profile: nothing is ever re-synced into it.
  const referencing = entries.filter((e) => e.mode !== 'income' && e.profile_id === profileId);
  if (referencing.length === 0) return;

  const profile = useSearchProfilesStore.getState().profiles.find((p) => p.id === profileId);
  if (!profile) return;

  for (const entry of referencing) {
    let resolvedRequest;
    try {
      resolvedRequest = resolveProfileToScanRequest(profile);
    } catch {
      // Profile can't be resolved or has invalid parameters.
      // Mark the referencing entry stale instead of silently succeeding.
      useSearchProfilesStore.setState((s) => ({
        staleScheduleEntryIds: Array.from(new Set([...s.staleScheduleEntryIds, entry.id])),
      }));
      continue;
    }

    const ok = await pushResolvedRequestWithRetry(entry.id, entry, profile.name, resolvedRequest);
    if (ok) {
      useSearchProfilesStore.getState().clearStaleScheduleEntry(entry.id);
    } else {
      useSearchProfilesStore.setState((s) => ({
        staleScheduleEntryIds: Array.from(new Set([...s.staleScheduleEntryIds, entry.id])),
      }));
    }
  }
}

async function pushResolvedRequestWithRetry(
  entryId: string,
  entry: import('@/lib/api').ScanScheduleEntry,
  profileName: string,
  resolvedRequest: import('@/lib/resolveOptionsScanRequest').OptionsScanRequestBody
    | import('@/lib/resolveStockScanRequest').StockScanRequestBody,
  attempts = 3,
): Promise<boolean> {
  for (let i = 0; i < attempts; i++) {
    try {
      await api.updateScanScheduleEntry(entryId, {
        label: entry.label,
        mode: entry.mode,
        profile_id: entry.profile_id,
        profile_name: profileName,
        profile_synced_at: new Date().toISOString(),
        resolved_request: resolvedRequest,
        pattern: entry.pattern,
        enabled: entry.enabled,
        days_of_week: entry.days_of_week,
        fire_time: entry.fire_time,
        cadence_minutes: entry.cadence_minutes,
        window_start_hour: entry.window_start_hour,
        window_end_hour: entry.window_end_hour,
      });
      return true;
    } catch {
      if (i < attempts - 1) {
        await new Promise((resolve) => setTimeout(resolve, 300 * (i + 1)));
      }
    }
  }
  return false;
}
