'use client';

/*
 * MobileThemeSync — the phone follows the system theme (MOBILE-P1b B2, #760).
 * It sets the <html> attributes only and never touches the desktop theme store.
 */

import { useEffect } from 'react';

export function MobileThemeSync() {
  useEffect(() => {
    const light = window.matchMedia('(prefers-color-scheme: light)');
    const apply = () => {
      document.documentElement.dataset.theme = light.matches ? 'light' : 'dark';
      document.documentElement.dataset.density = 'comfortable';
    };
    apply();
    light.addEventListener('change', apply);
    return () => light.removeEventListener('change', apply);
  }, []);

  return null;
}
