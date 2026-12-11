import { useSyncExternalStore } from 'react';
import { useLockState } from '@/lib/mobile/lockState';

function subscribe(onChange: () => void): () => void {
  window.addEventListener('online', onChange);
  window.addEventListener('offline', onChange);
  return () => {
    window.removeEventListener('online', onChange);
    window.removeEventListener('offline', onChange);
  };
}

/**
 * Whether an order control may be used. Offline (the browser says so, or the app was unlocked
 * without the server) every order control is disabled: nothing is queued or retried.
 */
export function useOnline(): boolean {
  const browser = useSyncExternalStore(subscribe, () => navigator.onLine, () => true);
  const lock = useLockState();
  return browser && !(lock.status === 'unlocked' && lock.mode === 'offline');
}
