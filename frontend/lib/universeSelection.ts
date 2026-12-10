/*
 * Step 2's pick action. Kept outside the page so it can be tested and so the
 * same rule holds however the pick is made: a CHANGED pick always reaches the
 * next scan (it lives in universeStore, which every scan reads) and always
 * discards the previous universe's results, whether or not a scan context
 * exists yet (setContext alone cleared them only when a context existed).
 */
import { useScanStore } from './scanStore';
import { useUniverseStore, type Universe } from './universeStore';

export function selectUniversePick(key: Universe): void {
  const changed = useUniverseStore.getState().pick !== key;
  useUniverseStore.getState().setPick(key);
  const scan = useScanStore.getState();
  const ctx = scan.context;
  if (ctx && ctx.universe !== key) {
    // Keeps the caption in step; setContext also clears results (universe changed).
    scan.setContext({ ...ctx, universe: key });
  } else if (changed) {
    scan.clearScanResults();
  }
}
