import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import type { ToastItem, AlertConfig, AlertType } from '@/types/domain';
import { POSITION_ALERT_TYPES } from '@/types/domain';
import { EPISODE_GAP_HOURS, REMINDER_PERIOD_HOURS } from '@/lib/alertEpisodes';
import { legacyBackupKey } from '@/lib/legacyUpload';
import { getApiBase } from '@/lib/apiBase';

/** One alert EPISODE of a position alert condition (PORTFOLIO-ALERT-ACTION,
 *  plan §5): `startedAt` is the episode's first trigger (ISO), `lastSeenAt` the
 *  last time the condition was reported true (epoch ms, moves even while the
 *  key is acknowledged), `lastSurfacedAt` the last first-fire or daily
 *  reminder (epoch ms). Keyed by `alertKey`. */
export interface AlertEpisodeRecord {
  startedAt: string;
  lastSeenAt: number;
  lastSurfacedAt: number;
}

const EPISODE_GAP_MS = EPISODE_GAP_HOURS * 3_600_000;
const REMINDER_PERIOD_MS = REMINDER_PERIOD_HOURS * 3_600_000;
const EPISODE_TYPES = new Set<string>(POSITION_ALERT_TYPES);

export interface AlertStoreState {
  toasts: ToastItem[];
  config: AlertConfig;
  firedAlerts: Record<string, number>;
  suppressedAlerts: Record<string, true>;  // suppress after acknowledge (position types: until the next daily reminder / new episode)
  episodes: Record<string, AlertEpisodeRecord>;  // position types only, keyed by alertKey

  // MOBILE-P0 T7: server-owned delivery config. None of these is persisted (see partialize).
  /** 'loading' until the first read settles; 'unavailable' after a failed read or an unfinished legacy upload. */
  deliveryStatus: DeliveryStatus;
  /** The last object read from (or confirmed by) the backend; the source of every write. */
  serverDelivery: ServerDelivery | null;
  /** The server's master switch; never hard-coded by the client. */
  masterEnabled: boolean;
  /** Message of the last failed save; cleared by the next successful save or read. */
  deliveryError: string | null;
  /** The read worked but the one-time upload of a legacy local config did not
   *  (or could not be verified): the Alerts page offers retry / use-server. */
  deliveryLegacyBlocked: boolean;
  hydrateDelivery: () => Promise<void>;
  /** Serialized write; resolves false without any request unless the store is ready. */
  setDeliveryConfig: (patch: DeliveryPatchInput) => Promise<boolean>;
  retryLegacyUpload: () => Promise<void>;
  /** "Use server values": back up the local cache, then let the server win. */
  adoptServerDelivery: () => Promise<void>;

  addToast: (item: Omit<ToastItem, 'id' | 'dismissed' | 'acknowledged' | 'firedAt'>) => void;
  dismissToast: (id: string) => void;
  acknowledgeAlert: (id: string) => void;
  deleteAlert: (id: string) => void;
  clearOldAlerts: () => void;
  clearAll: () => void;
  setConfig: (c: AlertConfig) => void;
  testSound: () => void;

  // derived
  unacknowledgedCount: () => number;
}

export const DEFAULT_CONFIG: AlertConfig = {
  dedupWindowMinutes: 15,
  reminderIntervalHours: 4,
  checkIntervalSeconds: 60,
  keepAlertsDays: 30,
  retentionDays: 30,
  positionSustainMinutes: 0,
  positionAlertRetentionDays: 30,
  enabledTypes: [
    'TP_HIT', 'STOP_REACHED', 'STRUCTURAL_STOP_BREACHED', 'PREMIUM_STOP', 'TIME_STOP',
    'EVENT_RISK', 'REGIME_CHANGE', 'SCAN_COMPLETE', 'SCAN_FAILED',
    'TIME_STOP_APPROACHING', 'EARNINGS_APPROACHING', 'EXPIRATION_APPROACHING',
  ],
  soundEnabled: false,
};

function makeDedupKey(recId: string, alertType: AlertType | string): string {
  return `${recId}-${alertType}`;
}

/** The key of one alert CONDITION: suppression, notify throttle, in-place
 *  refresh and hydration collapse all use it.
 *
 *  STOP-SEMANTICS-2026-10-02: a short stock's PREMIUM_STOP fires on a RISE now,
 *  so it gets its OWN key (`...:short`). An acknowledgement, a throttle stamp
 *  or an open row left by the old fall-side rule lives on the legacy key and
 *  cannot silence, throttle or absorb the rise-side fire. This replaces a
 *  deploy-time reset: no version bump (which would re-run `migrateAlerts`'
 *  one-time STRUCTURAL_STOP_BREACHED backfill) and no flag to persist. The
 *  backend notifier keys the same way (`alert_notifier._dedup_key`). */
function alertKey(t: { recId: string; alertType: AlertType | string; stopSide?: ToastItem['stopSide'] }): string {
  const base = makeDedupKey(t.recId, t.alertType);
  return t.alertType === 'PREMIUM_STOP' && t.stopSide === 'short-stock' ? `${base}:short` : base;
}

// Collapse un-acknowledged duplicates down to one row per (recId, alertType),
// keeping the most recent. Acknowledged rows are left untouched as history.
// Used on hydration to clean up any pre-existing pile-up.
function collapseToasts(toasts: ToastItem[]): ToastItem[] {
  const latestActive = new Map<string, ToastItem>();
  const acknowledged: ToastItem[] = [];
  for (const t of toasts) {
    if (t.acknowledged) {
      acknowledged.push(t);
      continue;
    }
    const key = alertKey(t);
    const existing = latestActive.get(key);
    if (!existing || new Date(t.firedAt).getTime() >= new Date(existing.firedAt).getTime()) {
      latestActive.set(key, t);
    }
  }
  return [...acknowledged, ...latestActive.values()];
}

// Portfolio alert types that should trigger an email/Telegram. Scan lifecycle
// types (SCAN_COMPLETE/SCAN_FAILED) are deliberately excluded.
const NOTIFIABLE_TYPES = new Set<string>([
  'TP_HIT', 'STOP_REACHED', 'STRUCTURAL_STOP_BREACHED', 'PREMIUM_STOP', 'TIME_STOP', 'EVENT_RISK', 'REGIME_CHANGE',
]);

// Keys whose last report the backend refused as not yet sustained. In memory
// only: it keeps an acknowledged alert being reported until it is accepted.
const awaitingSustain = new Set<string>();

// ALERT-TOAST-SUSTAIN: the types the backend holds to the sustain delay
// (alert_generator.SUSTAINED_ALERT_TYPES).
const SUSTAINED_TYPES = new Set<string>(['TP_HIT', 'STOP_REACHED', 'STRUCTURAL_STOP_BREACHED', 'PREMIUM_STOP']);
const CONFIRM_TIMEOUT_MS = 10_000;
const UNCONFIRMED_SUFFIX = ' (not confirmed by the server)';
// Keys with a held report in flight (one at a time).
const confirming = new Set<string>();

/** A refreshed row keeps the "not confirmed" label it was shown with. */
function refreshedReason(shown: string, next: string): string {
  return shown.endsWith(UNCONFIRMED_SUFFIX) ? `${next}${UNCONFIRMED_SUFFIX}` : next;
}

/** `rejected`: answered, with a reason other than not_sustained. `failed`: no usable answer. */
type NotifyOutcome = 'accepted' | 'not_sustained' | 'rejected' | 'failed';

// Fire-and-forget: tell the backend to deliver this alert. The backend enforces
// masterEnabled/enabledTypes and dedups (shared with the headless monitor), so
// the browser just reports every NEW alert it shows. It persists a
// position_alert_history row (source="frontend") for an accepted fire,
// independent of masterEnabled/enabledTypes — that's what backs "why did this
// alert fire" even when notifications for the type are muted. With a sustain
// delay set it refuses a condition the monitor has not tracked that long
// (reason "not_sustained"). onReply receives the outcome once; with timeoutMs,
// no answer in time is 'failed'.
function notifyBackend(item: {
  symbol: string;
  alertType: string;
  reason: string;
  recId: string;
  firedAt: string;
  price?: number;
  referenceValue?: number;
  direction?: string;
  contract?: string;
  note?: string;
  stopSide?: ToastItem['stopSide'];
}, onReply: (outcome: NotifyOutcome) => void, timeoutMs?: number): void {
  if (typeof window === 'undefined') return;
  if (!NOTIFIABLE_TYPES.has(item.alertType)) return;
  let settled = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const settle = (outcome: NotifyOutcome) => {
    if (settled) return;
    settled = true;
    clearTimeout(timer);
    onReply(outcome);
  };
  if (timeoutMs != null) timer = setTimeout(() => settle('failed'), timeoutMs);
  try {
    void fetch(`${getApiBase()}/api/alerts/notify`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        symbol: item.symbol,
        alertType: item.alertType,
        reason: item.reason,
        recId: item.recId,
        timestamp: item.firedAt,
        price: item.price,
        referenceValue: item.referenceValue,
        direction: item.direction,
        contract: item.contract,
        note: item.note,
        // The server derives the side from the DB row; this only tells it the
        // fire came from a post-STOP-SEMANTICS engine (routers/alerts.py).
        stopSide: item.stopSide,
      }),
    }).then(async (res) => {
      if (!res.ok) return settle('failed');
      const body = (await res.json()) as { reason?: string } | null;
      if (!body) return settle('failed');
      if (body.reason === 'not_sustained') return settle('not_sustained');
      settle(body.reason ? 'rejected' : 'accepted');
    }).catch(() => settle('failed'));
  } catch {
    settle('failed');
  }
}

// Single shared AudioContext. Creating a fresh one per beep leaks contexts
// (browsers cap them at ~6, after which new ones fail silently).
let _audioCtx: AudioContext | null = null;

function getAudioContext(): AudioContext | null {
  if (typeof window === 'undefined') return null;
  const Ctor =
    window.AudioContext ||
    (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!Ctor) return null;
  if (!_audioCtx) _audioCtx = new Ctor();
  return _audioCtx;
}

// 880 Hz (A5) sine beep, 0.1s. Resumes the context first because browsers
// auto-suspend an idle AudioContext, which otherwise makes the beep silent.
function playBeep(): void {
  const ctx = getAudioContext();
  if (!ctx) return;
  const start = () => {
    const osc = ctx.createOscillator();
    osc.connect(ctx.destination);
    osc.frequency.value = 880;
    osc.start();
    osc.stop(ctx.currentTime + 0.1);
  };
  if (ctx.state === 'suspended') {
    ctx.resume().then(start).catch(() => { /* autoplay blocked */ });
  } else {
    start();
  }
}

// Bump alongside `version` below. migrate() is called by zustand with the true
// stored version, so it's the sole owner of the one-time backfill inside
// migrateAlerts below; merge() (called on EVERY hydration, not just version
// upgrades — see the ALERT_STORE_VERSION usage in `merge`) must pass this same
// current value, never a hardcoded old one, or every hydration would re-run
// the "was this version bump ever applied" check and always answer yes.
// v4 (PORTFOLIO-ALERT-ACTION): adds the persisted `episodes` record.
const ALERT_STORE_VERSION = 4;

function isEpisodeRecord(value: unknown): value is AlertEpisodeRecord {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return false;
  const v = value as Record<string, unknown>;
  return typeof v.startedAt === 'string'
    && Number.isFinite(Date.parse(v.startedAt))
    && typeof v.lastSeenAt === 'number' && Number.isFinite(v.lastSeenAt)
    && typeof v.lastSurfacedAt === 'number' && Number.isFinite(v.lastSurfacedAt);
}

export function migrateAlerts(persistedState: unknown, _version: number): Partial<AlertStoreState> {
  const prev = (persistedState as Partial<AlertStoreState> | null) ?? {};
  const isRecord = (value: unknown): value is Record<string, unknown> =>
    typeof value === 'object' && value !== null && !Array.isArray(value);
  let config = isRecord(prev.config) ? { ...DEFAULT_CONFIG, ...prev.config } : { ...DEFAULT_CONFIG };
  // v2 -> v3: a persisted config predating STRUCTURAL_STOP_BREACHED has its own
  // explicit enabledTypes array, so the DEFAULT_CONFIG spread above never adds
  // it back in (arrays replace, not merge). Backfill it ONCE here, on the
  // version bump, rather than on every load/fetch — the Alerts page's own
  // GET /settings/alert-delivery sync (which backfills the same way server-side)
  // would otherwise keep re-adding it after every explicit uncheck, since
  // there's no way to tell "predates this feature" from "user turned it off"
  // from the list alone. A one-time migration avoids that fight: after this
  // runs, the type is present, and if the user unchecks it, it stays off.
  // Pinned to `< 3` (the version that introduced it), NOT the current
  // version, so later bumps (v4: episodes) never re-run it.
  if (_version < 3 && Array.isArray(config.enabledTypes) && !config.enabledTypes.includes('STRUCTURAL_STOP_BREACHED')) {
    config = { ...config, enabledTypes: [...config.enabledTypes, 'STRUCTURAL_STOP_BREACHED'] };
  }
  return {
    ...prev,
    toasts: Array.isArray(prev.toasts)
      ? prev.toasts.filter((toast): toast is ToastItem =>
          typeof toast === 'object'
          && toast !== null
          && typeof toast.firedAt === 'string'
          && typeof toast.recId === 'string'
          && typeof toast.alertType === 'string',
        )
      : [],
    config,
    suppressedAlerts: isRecord(prev.suppressedAlerts)
      ? prev.suppressedAlerts as Record<string, true>
      : {},
    firedAlerts: isRecord(prev.firedAlerts)
      ? prev.firedAlerts as Record<string, number>
      : {},
    // v4: tolerant per-entry check — a malformed entry is dropped (that key
    // simply starts a fresh episode on its next fire), never the whole store.
    episodes: isRecord(prev.episodes)
      ? Object.fromEntries(Object.entries(prev.episodes).filter(([, v]) => isEpisodeRecord(v))) as Record<string, AlertEpisodeRecord>
      : {},
  };
}

// ─────────────────────────────────────────────────────────────────────────────
// MOBILE-P0 T7 (#745): server-owned alert delivery config.
//
// The backend (`/settings/alert-delivery`, settings.yaml `alert_delivery`) owns
// 8 fields: masterEnabled, enabledTypes (only the types the server lists in
// `supportedTypes`), dedupWindowMinutes, reminderIntervalHours, retentionDays,
// positionAlertRetentionDays, checkIntervalSeconds, positionSustainMinutes.
// The persisted `config` keeps the same fields as a last-known CACHE (local
// toast dedup, display) and is never the source of a write: every write is
// built from `serverDelivery`, the last object the backend confirmed.
// `soundEnabled`, `keepAlertsDays`, the device-local alert types, toasts,
// firedAlerts, suppressedAlerts and episodes stay on this device.
//
// No new persisted field: `config`'s shape is unchanged, so the persist
// version and key stay as they are.
// ─────────────────────────────────────────────────────────────────────────────

export type DeliveryStatus = 'loading' | 'ready' | 'unavailable';

/** The server-owned fields except masterEnabled (which the client only ever echoes). */
export interface DeliveryFields {
  enabledTypes: string[];
  dedupWindowMinutes: number;
  reminderIntervalHours: number;
  retentionDays: number;
  positionAlertRetentionDays: number;
  checkIntervalSeconds: number;
  positionSustainMinutes: number;
}

export interface ServerDelivery extends DeliveryFields {
  masterEnabled: boolean;
  /** Types the server owns; everything else in `config.enabledTypes` is device-local. */
  supportedTypes: string[];
  /** False while settings.yaml has no `alert_delivery` block. */
  configured: boolean;
}

export type DeliveryPatch = Partial<DeliveryFields>;
/** A function patch runs when the write RUNS, against the latest confirmed value. */
export type DeliveryPatchInput = DeliveryPatch | ((current: DeliveryFields) => DeliveryPatch);

export const ALERT_STORAGE_KEY = 'bamendjou-alerts-v2';
/** `bamendjou:legacy-backup:alert-delivery` — written once, never overwritten. */
export const ALERT_DELIVERY_BACKUP_KEY = legacyBackupKey('alert-delivery');

const DELIVERY_NUMBER_KEYS = [
  'dedupWindowMinutes', 'reminderIntervalHours', 'retentionDays',
  'positionAlertRetentionDays', 'checkIntervalSeconds', 'positionSustainMinutes',
] as const;

const isPlainRecord = (v: unknown): v is Record<string, unknown> =>
  typeof v === 'object' && v !== null && !Array.isArray(v);

function pickFields(src: DeliveryFields | AlertConfig): DeliveryFields {
  return {
    enabledTypes: [...src.enabledTypes] as string[],
    dedupWindowMinutes: src.dedupWindowMinutes,
    reminderIntervalHours: src.reminderIntervalHours,
    retentionDays: src.retentionDays,
    positionAlertRetentionDays: src.positionAlertRetentionDays,
    checkIntervalSeconds: src.checkIntervalSeconds,
    positionSustainMinutes: src.positionSustainMinutes,
  };
}

/** The backend's own clamps (notification_settings.save_alert_delivery). */
function clampFields(f: DeliveryFields): DeliveryFields {
  return {
    ...f,
    positionAlertRetentionDays: Math.max(1, f.positionAlertRetentionDays),
    checkIntervalSeconds: Math.max(15, f.checkIntervalSeconds),
    positionSustainMinutes: Math.max(0, f.positionSustainMinutes),
  };
}

function restrictTo(types: readonly string[], supported: readonly string[]): string[] {
  const allowed = new Set(supported);
  return [...new Set(types.filter((t) => allowed.has(t)))];
}

/** Numbers by value, enabledTypes as a set restricted to the supported types. */
function sameDelivery(a: DeliveryFields, b: DeliveryFields, supported: readonly string[]): boolean {
  if (!DELIVERY_NUMBER_KEYS.every((k) => a[k] === b[k])) return false;
  const sa = restrictTo(a.enabledTypes, supported);
  const sb = new Set(restrictTo(b.enabledTypes, supported));
  return sa.length === sb.size && sa.every((t) => sb.has(t));
}

function parseDeliveryFields(raw: unknown): DeliveryFields & { masterEnabled: boolean } {
  if (!isPlainRecord(raw)) throw new Error('bad /settings/alert-delivery');
  if (typeof raw.masterEnabled !== 'boolean') throw new Error('bad /settings/alert-delivery');
  if (!Array.isArray(raw.enabledTypes) || !raw.enabledTypes.every((t) => typeof t === 'string')) {
    throw new Error('bad /settings/alert-delivery');
  }
  const out = { masterEnabled: raw.masterEnabled, enabledTypes: raw.enabledTypes as string[] } as DeliveryFields & { masterEnabled: boolean };
  for (const k of DELIVERY_NUMBER_KEYS) {
    const v = raw[k];
    if (typeof v !== 'number' || !Number.isFinite(v)) throw new Error('bad /settings/alert-delivery');
    out[k] = v;
  }
  return out;
}

function parseServerDelivery(raw: unknown): ServerDelivery {
  const f = parseDeliveryFields(raw);
  const r = raw as Record<string, unknown>;
  if (!Array.isArray(r.supportedTypes) || !r.supportedTypes.every((t) => typeof t === 'string')) {
    throw new Error('bad /settings/alert-delivery');
  }
  if (typeof r.configured !== 'boolean') throw new Error('bad /settings/alert-delivery');
  const supportedTypes = r.supportedTypes as string[];
  // Every non-supported entry in a server reply is ignored (an old save from
  // the Alerts page may have left device-local types there).
  return { ...f, enabledTypes: restrictTo(f.enabledTypes, supportedTypes), supportedTypes, configured: r.configured };
}

/** The cache's 8 fields replaced by the server's; device-local types kept exactly as cached. */
function mergeServerIntoConfig(config: AlertConfig, server: ServerDelivery): AlertConfig {
  const local = (config.enabledTypes as string[]).filter((t) => !server.supportedTypes.includes(t));
  return {
    ...config,
    ...pickFields({ ...server, enabledTypes: [] }),
    enabledTypes: [...server.enabledTypes, ...local] as AlertType[],
  };
}

function toDeliveryBody(masterEnabled: boolean, f: DeliveryFields, supported: readonly string[]) {
  return {
    masterEnabled,
    enabledTypes: restrictTo(f.enabledTypes, supported),
    dedupWindowMinutes: f.dedupWindowMinutes,
    reminderIntervalHours: f.reminderIntervalHours,
    retentionDays: f.retentionDays,
    positionAlertRetentionDays: f.positionAlertRetentionDays,
    checkIntervalSeconds: f.checkIntervalSeconds,
    positionSustainMinutes: f.positionSustainMinutes,
  };
}

async function deliveryRequest(method: 'GET' | 'POST', body?: unknown): Promise<unknown> {
  const url = `${getApiBase()}/settings/alert-delivery`;
  const res = method === 'GET'
    ? await fetch(url)
    : await fetch(url, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!res.ok) throw new Error(`API /settings/alert-delivery → ${res.status}`);
  return res.json();
}

/** Write the backup once; an existing backup is never overwritten. */
function backupOnce(text: string): void {
  try {
    if (localStorage.getItem(ALERT_DELIVERY_BACKUP_KEY) === null) localStorage.setItem(ALERT_DELIVERY_BACKUP_KEY, text);
  } catch {
    /* storage unavailable: there is no cache to lose */
  }
}

/** The raw stored cache text when it cannot be understood, else null. */
function malformedCacheRaw(): string | null {
  let raw: string | null;
  try {
    raw = localStorage.getItem(ALERT_STORAGE_KEY);
  } catch {
    return null;
  }
  if (raw === null) return null;
  try {
    const env: unknown = JSON.parse(raw);
    if (!isPlainRecord(env)) return raw;
    const state = env.state;
    if (state !== undefined && !isPlainRecord(state)) return raw;
    if (state !== undefined && (state as Record<string, unknown>).config !== undefined
        && !isPlainRecord((state as Record<string, unknown>).config)) return raw;
    return null;
  } catch {
    return raw;
  }
}

// Writes are serialized on one chain. `pendingWrites` counts queued + running
// writes; `writeEpoch` ticks when a write is requested, so a GET that began
// before it is recognised as stale when it returns.
let writeChain: Promise<unknown> = Promise.resolve();
let pendingWrites = 0;
let writeEpoch = 0;
let hydrating: Promise<void> | null = null;

export const useAlertStore = create<AlertStoreState>()(
  persist(
    (set, get) => {
      const payload = (item: Parameters<AlertStoreState['addToast']>[0], firedAt: string) => ({
        symbol: item.symbol,
        alertType: item.alertType,
        reason: item.reason,
        recId: item.recId,
        firedAt,
        price: item.price,
        referenceValue: item.referenceValue,
        direction: item.direction,
        contract: item.contract,
        note: item.note,
        stopSide: item.stopSide,
      });

      // Show `item` now. `held` is set when the backend was already asked
      // (ALERT-TOAST-SUSTAIN), so it is not reported again here.
      const surface = (item: Parameters<AlertStoreState['addToast']>[0], held?: { unconfirmed: boolean }) => {
        const { toasts, config, firedAlerts, episodes } = get();
        let { suppressedAlerts } = get();
        const now = Date.now();
        const nowIso = new Date(now).toISOString();

        const compositeKey = alertKey(item);

        // ── Episodes (PORTFOLIO-ALERT-ACTION plan §5), position types only.
        //    A condition is a NEW episode when it has no record or was last
        //    seen more than EPISODE_GAP_HOURS ago; within an episode it
        //    re-surfaces once per REMINDER_PERIOD_HOURS (daily reminder), even
        //    after an acknowledgement. Scan lifecycle / regime types keep the
        //    plain acknowledge-suppresses behaviour.
        let episodeKind: 'new' | 'reminder' | 'same' | null = null;
        let reminderFiredAt = nowIso;
        if (EPISODE_TYPES.has(item.alertType)) {
          const ep = episodes[compositeKey];
          let nextEp: AlertEpisodeRecord;
          if (!ep || now - ep.lastSeenAt > EPISODE_GAP_MS) {
            episodeKind = 'new';
            nextEp = { startedAt: nowIso, lastSeenAt: now, lastSurfacedAt: now };
          } else if (now - ep.lastSurfacedAt >= REMINDER_PERIOD_MS) {
            episodeKind = 'reminder';
            reminderFiredAt = ep.startedAt;
            nextEp = { ...ep, lastSeenAt: now, lastSurfacedAt: now };
          } else {
            episodeKind = 'same';
            nextEp = { ...ep, lastSeenAt: now };
          }
          // lastSeenAt is written BEFORE the suppression check, so an
          // acknowledged condition still keeps its episode alive.
          set({ episodes: { ...episodes, [compositeKey]: nextEp } });
          if ((episodeKind === 'new' || episodeKind === 'reminder') && suppressedAlerts[compositeKey]) {
            suppressedAlerts = { ...suppressedAlerts };
            delete suppressedAlerts[compositeKey];
            set({ suppressedAlerts });
          }
        }

        // ── Notification: throttle re-POSTs to once per dedupWindowMinutes so we
        //    don't hit the backend every 30s tick. Each accepted POST is logged
        //    to the backend's alert history (re-logged at most every
        //    reminderIntervalHours); email/Telegram for position types follow
        //    the backend's episode cadence (first fire + one reminder per
        //    REMINDER_PERIOD_HOURS, alert_notifier / alert_episodes), so a short
        //    throttle here is enough. This throttle is deliberately NOT tied to
        //    the in-app episode logic above. A "not_sustained" refusal gives the
        //    stamp back, so the next scan asks again.
        const report = () => {
          const throttleMs = Math.max(config.dedupWindowMinutes, 1) * 60_000;
          const lastSent = firedAlerts[compositeKey];
          if (lastSent != null && now - lastSent < throttleMs) return;
          set((s) => ({ firedAlerts: { ...s.firedAlerts, [compositeKey]: now } }));
          notifyBackend(payload(item, nowIso), (outcome) => {
            if (outcome === 'failed') return;
            if (outcome !== 'not_sustained') {
              awaitingSustain.delete(compositeKey);
              return;
            }
            awaitingSustain.add(compositeKey);
            set((s) => {
              if (s.firedAlerts[compositeKey] !== now) return {};  // a newer report owns it
              const next = { ...s.firedAlerts };
              delete next[compositeKey];
              return { firedAlerts: next };
            });
          });
        };

        // suppressed after acknowledge (position types: until the next
        // daily reminder or a new episode clears it above)
        if (suppressedAlerts[compositeKey]) {
          if (!held && awaitingSustain.has(compositeKey)) report();
          return;
        }

        // ── In-app: one row per active condition. A still-true condition that
        //    keeps re-checking updates its existing (un-acknowledged) row in
        //    place instead of spawning a new one — no pile-up.
        const shownReason = held?.unconfirmed ? `${item.reason}${UNCONFIRMED_SUFFIX}` : item.reason;
        const existingIdx = toasts.findIndex(
          (t) => alertKey(t) === compositeKey && !t.acknowledged,
        );
        const isNewRow = existingIdx < 0;
        const surfaces = episodeKind === 'new' || episodeKind === 'reminder';

        let nextToasts: ToastItem[];
        if (isNewRow) {
          const id = now.toString(36) + Math.random().toString(36).slice(2, 6);
          nextToasts = [...toasts, {
            ...item,
            reason: shownReason,
            id,
            dismissed: false,
            acknowledged: false,
            // A daily reminder's new row carries the episode's original
            // trigger time (the existing in-place-refresh convention).
            firedAt: episodeKind === 'reminder' ? reminderFiredAt : nowIso,
          }];
        } else if (surfaces) {
          // New episode: the row restarts at now. Daily reminder: the row
          // keeps its firedAt and is brought back if it was dismissed.
          nextToasts = [...toasts];
          nextToasts[existingIdx] = {
            ...nextToasts[existingIdx]!,
            kind: item.kind,
            reason: shownReason,
            dismissed: false,
            ...(episodeKind === 'new' ? { firedAt: nowIso } : {}),
          };
        } else {
          // Still-true condition refreshing in place: keep the ORIGINAL firedAt
          // so the row (and the reminder notifications) reflect the first trigger.
          nextToasts = [...toasts];
          nextToasts[existingIdx] = {
            ...nextToasts[existingIdx]!,
            kind: item.kind,
            reason: refreshedReason(nextToasts[existingIdx]!.reason, item.reason),
          };
        }

        set({ toasts: nextToasts });
        if (held) {
          awaitingSustain.delete(compositeKey);
          set((s) => ({ firedAlerts: { ...s.firedAlerts, [compositeKey]: now } }));
        } else {
          report();
        }

        // Only chime on a genuinely new alert (or a new episode / daily
        // reminder), not on silent in-place refreshes.
        if ((isNewRow || surfaces) && config.soundEnabled) {
          playBeep();
        }
      };

      // ALERT-TOAST-SUSTAIN: with a delay set, nothing new is shown or sounded
      // until the backend accepts it. No answer shows it, labelled.
      const addToast: AlertStoreState['addToast'] = (item) => {
        const { toasts, config, episodes, suppressedAlerts } = get();
        if (!(config.positionSustainMinutes > 0) || !SUSTAINED_TYPES.has(item.alertType)
            || typeof window === 'undefined') {
          surface(item);
          return;
        }
        const key = alertKey(item);
        const now = Date.now();
        const ep = episodes[key];
        const inEpisode = ep != null && now - ep.lastSeenAt <= EPISODE_GAP_MS;
        const due = !inEpisode || now - ep.lastSurfacedAt >= REMINDER_PERIOD_MS;
        const rowIdx = toasts.findIndex((t) => alertKey(t) === key && !t.acknowledged);
        if (!due && (suppressedAlerts[key] || rowIdx >= 0)) {
          surface(item);
          return;
        }

        // Held: keep the open row's price and the episode alive meanwhile.
        if (rowIdx >= 0) {
          const next = [...toasts];
          next[rowIdx] = {
            ...next[rowIdx]!,
            kind: item.kind,
            reason: refreshedReason(next[rowIdx]!.reason, item.reason),
          };
          set({ toasts: next });
        }
        if (inEpisode) set({ episodes: { ...episodes, [key]: { ...ep, lastSeenAt: now } } });
        if (confirming.has(key)) return;
        confirming.add(key);
        notifyBackend(payload(item, new Date(now).toISOString()), (outcome) => {
          confirming.delete(key);
          if (outcome !== 'not_sustained') surface(item, { unconfirmed: outcome !== 'accepted' });
        }, CONFIRM_TIMEOUT_MS);
      };

      return {
      toasts: [],
      config: DEFAULT_CONFIG,
      firedAlerts: {},
      suppressedAlerts: {},
      episodes: {},

      deliveryStatus: 'loading',
      serverDelivery: null,
      masterEnabled: true,
      deliveryError: null,
      deliveryLegacyBlocked: false,

      hydrateDelivery: () => {
        // A write is queued or running: its reply is newer than any read now.
        if (pendingWrites > 0) return Promise.resolve();
        if (hydrating) return hydrating;
        const run = async (): Promise<void> => {
          const epoch = writeEpoch;
          const stale = () => pendingWrites > 0 || epoch !== writeEpoch;

          // Read the cache BEFORE any set(): persist rewrites the stored text on every set.
          const malformed = malformedCacheRaw();
          if (malformed !== null) backupOnce(malformed);
          const cache = malformed !== null ? pickFields(DEFAULT_CONFIG) : pickFields(get().config);

          const apply = (server: ServerDelivery) => set((s) => ({
            serverDelivery: server,
            masterEnabled: server.masterEnabled,
            deliveryStatus: 'ready',
            deliveryLegacyBlocked: false,
            deliveryError: null,
            config: mergeServerIntoConfig(s.config, server),
          }));

          let server: ServerDelivery;
          try {
            server = parseServerDelivery(await deliveryRequest('GET'));
          } catch {
            if (!stale()) set({ deliveryStatus: 'unavailable', deliveryLegacyBlocked: false });
            return;
          }
          if (stale()) return;

          const supported = server.supportedTypes;
          const clamped = clampFields(cache);

          if (server.configured) {
            // Backend wins; a differing cache is backed up first, once.
            if (!sameDelivery(clamped, server, supported)) backupOnce(JSON.stringify(cache));
            apply(server);
            return;
          }
          if (sameDelivery(clamped, clampFields(pickFields(DEFAULT_CONFIG)), supported)) {
            apply(server); // nothing to migrate
            return;
          }

          // Legacy local config on an unconfigured server: upload once, re-read, verify.
          let verified: ServerDelivery | null = null;
          try {
            await deliveryRequest('POST', toDeliveryBody(server.masterEnabled, clamped, supported));
            const after = parseServerDelivery(await deliveryRequest('GET'));
            if (after.configured && sameDelivery(clamped, after, after.supportedTypes)) verified = after;
          } catch {
            verified = null;
          }
          if (stale()) return;
          if (verified) {
            apply(verified);
          } else {
            // The cache stays untouched and nothing legacy is shown as live.
            set({ serverDelivery: server, masterEnabled: server.masterEnabled, deliveryStatus: 'unavailable', deliveryLegacyBlocked: true });
          }
        };
        hydrating = run().finally(() => { hydrating = null; });
        return hydrating;
      },

      setDeliveryConfig: (patch) => {
        if (get().deliveryStatus !== 'ready' || !get().serverDelivery) return Promise.resolve(false);
        pendingWrites++;
        writeEpoch++;
        const run = async (): Promise<boolean> => {
          try {
            // Built from the latest confirmed value at the moment this write RUNS.
            const base = get().serverDelivery;
            if (!base) throw new Error('delivery settings not loaded');
            const current = pickFields(base);
            const next: DeliveryFields = { ...current, ...(typeof patch === 'function' ? patch(current) : patch) };
            const reply = parseDeliveryFields(
              await deliveryRequest('POST', toDeliveryBody(base.masterEnabled, next, base.supportedTypes)),
            );
            const confirmed: ServerDelivery = {
              ...base,
              ...reply,
              enabledTypes: restrictTo(reply.enabledTypes, base.supportedTypes),
              configured: true,
            };
            set((s) => ({
              serverDelivery: confirmed,
              masterEnabled: confirmed.masterEnabled,
              deliveryError: null,
              config: mergeServerIntoConfig(s.config, confirmed),
            }));
            return true;
          } catch (e) {
            // The server value is kept; a later queued write still runs from it.
            set({ deliveryError: e instanceof Error ? e.message : 'Could not save delivery settings' });
            return false;
          } finally {
            pendingWrites--;
          }
        };
        const result = writeChain.then(run);
        writeChain = result;
        return result;
      },

      retryLegacyUpload: () => get().hydrateDelivery(),

      adoptServerDelivery: async () => {
        const { deliveryLegacyBlocked, serverDelivery } = get();
        if (!deliveryLegacyBlocked || !serverDelivery) return;
        backupOnce(JSON.stringify(pickFields(get().config)));
        set((s) => ({
          masterEnabled: serverDelivery.masterEnabled,
          deliveryStatus: 'ready',
          deliveryLegacyBlocked: false,
          deliveryError: null,
          config: mergeServerIntoConfig(s.config, serverDelivery),
        }));
      },

      addToast,

      dismissToast: (id) => {
        set((s) => ({
          toasts: s.toasts.map((t) => (t.id === id ? { ...t, dismissed: true } : t)),
        }));
      },

      acknowledgeAlert: (id) => {
        const toast = get().toasts.find((t) => t.id === id);
        if (!toast) return;
        const key = alertKey(toast);
        set((s) => ({
          toasts: s.toasts.map((t) => (t.id === id ? { ...t, acknowledged: true } : t)),
          suppressedAlerts: { ...s.suppressedAlerts, [key]: true },
        }));
      },

      deleteAlert: (id) => {
        const toast = get().toasts.find((t) => t.id === id);
        if (!toast) return;
        const key = alertKey(toast);
        set((s) => {
          const next = { ...s.suppressedAlerts };
          delete next[key];
          return {
            toasts: s.toasts.filter((t) => t.id !== id),
            suppressedAlerts: next,
          };
        });
      },

      clearOldAlerts: () => {
        const { toasts, config } = get();
        const cutoff = Date.now() - config.keepAlertsDays * 86_400_000;
        set({ toasts: toasts.filter((t) => new Date(t.firedAt).getTime() > cutoff) });
      },

      clearAll: () => {
        set({ toasts: [], suppressedAlerts: {}, firedAlerts: {}, episodes: {} });
      },

      setConfig: (c) => {
        set({ config: c });
      },

      // Explicit user action (Settings "Test sound"), so it plays regardless of
      // the soundEnabled toggle — the click itself satisfies autoplay rules.
      testSound: () => playBeep(),

      unacknowledgedCount: () => get().toasts.filter((t) => !t.acknowledged).length,
      };
    },
    {
      name: 'bamendjou-alerts-v2',
      skipHydration: true,
      version: ALERT_STORE_VERSION,
      migrate: migrateAlerts,
      partialize: (state) => ({
        toasts: state.toasts,
        config: state.config,
        suppressedAlerts: state.suppressedAlerts,
        firedAlerts: state.firedAlerts,
        episodes: state.episodes,
      }),
      merge: (persistedState, currentState) => {
        // merge() runs on every hydration, not just on a version bump — pass
        // the CURRENT version (never a hardcoded old one) so migrateAlerts's
        // one-time enabledTypes backfill only ever fires via the real
        // migrate() callback above, not on every single app load (which would
        // silently undo a user's later opt-out — see the comment above
        // ALERT_STORE_VERSION and inside migrateAlerts).
        const ps = migrateAlerts(persistedState, ALERT_STORE_VERSION);
        const merged = {
          ...currentState,
          toasts: ps.toasts ?? [],
          config: { ...DEFAULT_CONFIG, ...(ps.config ?? {}) },
          suppressedAlerts: ps.suppressedAlerts ?? {},
          firedAlerts: ps.firedAlerts ?? {},
          episodes: ps.episodes ?? {},
        };
        // purge old alerts, then collapse any pre-existing duplicate pile-up
        const cutoff = Date.now() - merged.config.keepAlertsDays * 86_400_000;
        merged.toasts = collapseToasts(
          merged.toasts.filter((t) => new Date(t.firedAt).getTime() > cutoff),
        );
        return merged;
      },
    }
  )
);
