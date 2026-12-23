'use client';

import { useEffect } from 'react';
import { usePathname } from 'next/navigation';
import { isMobilePath } from '@/lib/mobile/isMobilePath';
import { useChartStore } from '@/lib/chartStore';
import { useChartAlertStore } from '@/lib/chartAlertStore';
import { useScanStore, toLocalWallClock } from '@/lib/scanStore';
import { useSettingsStore } from '@/lib/settingsStore';
import { useStructureStore } from '@/lib/structureStore';
import { useLevelsStore } from '@/lib/levelsStore';
import { useThemeStore } from '@/lib/theme';
import { useAutoTradeStore } from '@/lib/autoTradeStore';
import { useDrawingStore } from '@/lib/drawingStore';
import { useDrawingPrefsStore } from '@/lib/drawingPrefsStore';
import { useRiskStore } from '@/lib/riskStore';
import { usePortfolioStore } from '@/lib/portfolioStore';
import { useAlertStore } from '@/lib/alertStore';
import { useScanParamsStore } from '@/lib/scanParamsStore';
import { contextFromScanRequest, resultMatchesContext, universeCaptionFromRequest } from '@/lib/scanContextFromResult';
import { api } from '@/lib/api';
import { useUniverseStore } from '@/lib/universeStore';
import { isValidUniverse, recordedUniverseMatchesPick } from '@/lib/universeResolution';

// Backend timestamps are real UTC-offset ISO strings (e.g. "...T18:32:10+00:00",
// from Python's `datetime.now(timezone.utc).isoformat()`). Every scanAt/stockScanAt
// consumer in this app (ScanIndicator, TopBar, the dashboard rail) parses the stored
// string via `new Date(iso)` and expects an *offset-free local wall-clock* string —
// toLocalWallClock() (imported from scanStore.ts, shared with its own live-scan
// auto-stamp) converts a backend timestamp into that same convention. Naively
// slicing the backend's UTC string to 19 chars would keep UTC clock digits
// mislabeled as local, shifting the displayed time by the viewer's UTC offset.

export function StoreHydration() {
  // The phone app (/m) loads no desktop store: nothing is read, fetched or written there.
  const mobile = isMobilePath(usePathname());

  useEffect(() => {
    if (mobile) return;
    useChartStore.persist.rehydrate();
    useChartAlertStore.persist.rehydrate();
    useSettingsStore.persist.rehydrate();
    useStructureStore.persist.rehydrate();
    useLevelsStore.persist.rehydrate();
    useThemeStore.persist.rehydrate();
    useAutoTradeStore.persist.rehydrate();
    useDrawingStore.persist.rehydrate();
    useDrawingPrefsStore.persist.rehydrate();
    useRiskStore.persist.rehydrate();
    // MOBILE-P0 T3b: the backend owns the risk limits. Read them now and again
    // whenever the window regains focus; until a 2xx lands the store is 'loading'.
    void useRiskStore.getState().hydrateRisk();
    // MOBILE-P0 T7: same for the alert delivery config (the server owns it).
    // Rehydrate first so the cache is in memory when it is compared with the server.
    useAlertStore.persist.rehydrate();
    void useAlertStore.getState().hydrateDelivery();
    const onFocus = () => {
      void useRiskStore.getState().hydrateRisk();
      void useAlertStore.getState().hydrateDelivery();
    };
    window.addEventListener('focus', onFocus);
    usePortfolioStore.persist.rehydrate();
    useScanParamsStore.persist.rehydrate();

    (async () => {
      // Before the scan store: a saved pick wins over the context caption.
      await useUniverseStore.persist.rehydrate();
      await useScanStore.persist.rehydrate();
      const hadContext = useScanStore.getState().context !== null;
      // A saved scan may only come back if it covered what is picked now.
      // With no pick ever made and no saved context there is nothing to
      // contradict, and the pick follows the first restored scan -- after
      // which the other restore must match it too.
      let followed = false;
      let watchlist: string[] = [];
      const pickIsSet = () => useUniverseStore.getState().pickChosen || hadContext || followed;
      const coversPick = (recorded: readonly string[] | null | undefined) => {
        const u = useUniverseStore.getState();
        return !pickIsSet() || recordedUniverseMatchesPick(recorded, u.pick, u.customRaw, watchlist);
      };
      const followScan = (recorded: string[]) => {
        const u = useUniverseStore.getState();
        const key = universeCaptionFromRequest(recorded);
        if (!isValidUniverse(key)) return;
        if (key === 'Custom') u.setCustomRaw(recorded.join(', '));
        u.restorePick(key);
        followed = true;
      };
      const ctxUniverse = useScanStore.getState().context?.universe;
      if (ctxUniverse && isValidUniverse(ctxUniverse)) {
        useUniverseStore.getState().restorePick(ctxUniverse);
      }
      const { scanResult, stockScanResult, setScanResult, setStockScanResult, setScanState } = useScanStore.getState();

      // Both recoveries are fetched FIRST and applied together below: whether
      // the options result's context may be rebuilt depends on whether a
      // stock result is held (STEP3-PARAM-REACH), and the context must be in
      // place before the result appears, or Step 6 -- which fetches as soon
      // as the candidates change -- would grade the restored result under the
      // null context's Bullish / no-hold-days defaults. A failed fetch is
      // null: nothing to recover, state left as it is.
      const [last, lastStock] = await Promise.all([
        scanResult ? null : api.getLastScan().catch(() => null),
        stockScanResult ? null : api.getLastStockScan().catch(() => null),
      ]);

      // Needed to check a saved scan against a Watchlist pick; unreadable
      // means nothing matches it.
      if (last || lastStock) {
        watchlist = await Promise.resolve()
          .then(() => api.getWatchlist())
          .then((rows) => rows.map((r) => String(r.symbol)))
          .catch(() => []);
      }

      // The stock result carries no universe itself; its request record does.
      // No record for THIS result (a scan still running, a restarted backend,
      // a failed read) means it cannot be checked, so it is not restored.
      const lastStockRecord = lastStock
        ? await Promise.resolve().then(() => api.getLastStockScanRequest()).catch(() => null)
        : null;
      const stockUniverse = lastStockRecord && lastStockRecord.scan_id === lastStock?.scan_id
        ? lastStockRecord.request?.universe
        : null;

      if (lastStock && stockUniverse?.length && coversPick(stockUniverse)) {
        if (!pickIsSet()) followScan(stockUniverse);
        setStockScanResult(lastStock);
        // setStockScanResult()'s own auto-stamp (frontend/lib/scanStore.ts:186-190)
        // uses local wall-clock time too — correct for "now", wrong here specifically,
        // since a recovered scan could be hours old. Overwrite with the real timestamp.
        useScanStore.setState({ stockScanAt: toLocalWallClock(lastStock.timestamp) });
      }

      // STEP3-PARAM-REACH: not under a persisted context it was not produced
      // for (direction, preset or hold days changed since -- setContext
      // cleared the result then, for exactly this reason).
      if (last && coversPick(last.request_context?.universe)
          && resultMatchesContext(last.request_context, useScanStore.getState().context)) {
        // An options result restored into an empty browser gets the context
        // it was produced from, so Steps 5-7 read its direction and hold days
        // instead of the Bullish / Swing defaults. Written BEFORE the result,
        // so no subscriber ever sees the result under the null context; set
        // directly, NOT via setContext, whose context-changed branch clears
        // results. ScanContext is SHARED with Stocks mode (strategy list,
        // first-passage and exit-plan horizon, portfolio snapshot), so it is
        // only rebuilt in Options mode with no stock result held: a stock
        // result has its own request and would otherwise be read under the
        // options scan's direction and horizon.
        const now = useScanStore.getState();
        if (now.context === null && now.screenerMode === 'options' && !now.stockScanResult) {
          const restored = contextFromScanRequest(last.request_context);
          // Caption and pick must agree. A pick already set wins (the
          // record was checked against it above); otherwise the pick follows
          // the restored scan, its symbol list included.
          if (restored) {
            if (!pickIsSet() && last.request_context?.universe.length) followScan(last.request_context.universe);
            const uni = useUniverseStore.getState();
            useScanStore.setState({ context: pickIsSet() ? { ...restored, universe: uni.pick } : restored });
          }
        }
        // A recorded result must not appear under null/default context when
        // reconstruction was unsafe or its record was unusable. Leave the
        // options result empty (the user can run a scan); keep the stock result.
        // Legacy results without a record retain their previous fallback.
        if (!last.request_context || useScanStore.getState().context !== null) {
          setScanResult(last);
          setScanState('COMPLETED', toLocalWallClock(last.timestamp));
        }
      }

      // A5: a stock result with no request on record (recovered just above,
      // or persisted before v17) gets the backend's record of the request
      // behind ITS result -- attached only when the scan_ids match at write
      // time, re-read then so a scan finishing meanwhile is never paired with
      // this older request. No match: stays null and Analysis says it is on
      // current settings instead of claiming to mirror the scan.
      {
        const { stockScanResult: held, stockScanRequest } = useScanStore.getState();
        if (held && !stockScanRequest) {
          try {
            const rec = await api.getLastStockScanRequest();
            const now = useScanStore.getState();
            if (rec && now.stockScanResult && !now.stockScanRequest
                && rec.scan_id === now.stockScanResult.scan_id) {
              useScanStore.setState({ stockScanRequest: rec.request });
            }
          } catch {
            // Backend unreachable or no record -- leave null (current-settings basis).
          }
        }
      }

      // Last-run status/strategy metadata — unlike the two blocks above, fetch
      // unconditionally on every load (not just when the store is empty): this
      // can go stale independent of whether a cached result already exists.
      try {
        const optStatus = await api.getLastScanStatus();
        useScanStore.getState().setLastOptionsScanMeta(
          optStatus.status,
          optStatus.updated_at ? toLocalWallClock(optStatus.updated_at) : null,
        );
      } catch {
        // No backend reachable yet, or nothing to recover — leave state as-is.
      }

      try {
        const stkStatus = await api.getLastStockScanStatus();
        useScanStore.getState().setLastStockScanMeta(
          stkStatus.status,
          stkStatus.updated_at ? toLocalWallClock(stkStatus.updated_at) : null,
          stkStatus.strategy ?? null,
        );
      } catch {
        // Same fallback behavior as above.
      }
    })();
    return () => window.removeEventListener('focus', onFocus);
  }, [mobile]);

  return null;
}
