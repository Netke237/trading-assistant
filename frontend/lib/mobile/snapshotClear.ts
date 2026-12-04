/**
 * Who has to forget what on "Lock now" and on a rejected passkey
 * (MOBILE-P1b B3, #761).
 *
 * Register at module top level, not in an effect: a rejected passkey is found
 * on the lock screen, where no data component is mounted.
 */
type Handler = () => void | Promise<void>;

const handlers = new Set<Handler>();

/** Returns the unregister function. */
export function onSnapshotClear(handler: Handler): () => void {
  handlers.add(handler);
  return () => { handlers.delete(handler); };
}

/** Runs every handler; one failing does not stop the others or the caller. */
export async function clearSnapshot(): Promise<void> {
  const results = await Promise.allSettled([...handlers].map(async (handler) => handler()));
  for (const result of results) {
    if (result.status === 'rejected') console.warn('Could not clear the offline data:', result.reason);
  }
}
