/** Registers the phone app's service worker (MOBILE-P1b B2, #760). */
export function registerMobileServiceWorker(): void {
  // Development chunk names are not content-hashed, so the worker's
  // cache-first rule would keep serving old code there.
  if (process.env.NODE_ENV !== 'production') return;
  if (typeof navigator === 'undefined' || !('serviceWorker' in navigator)) return;
  navigator.serviceWorker
    .register('/m-sw.js', { scope: '/m' })
    .catch((error) => console.warn('Offline support is unavailable:', error));
}
