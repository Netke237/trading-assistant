'use client';

/*
 * ThemeProvider — syncs the Zustand theme store to <html data-theme> and <html data-density>.
 *
 * Server-rendered HTML starts with data-theme="dark" and data-density="comfortable"
 * (set in app/layout.tsx). An inline no-flash script in the same file may overwrite
 * them before hydration, based on localStorage. Once React hydrates, these effects
 * keep the DOM attributes in lockstep with the store.
 */

import { useEffect } from 'react';
import { usePathname } from 'next/navigation';
import { isMobilePath } from '@/lib/mobile/isMobilePath';
import { useThemeStore, THEME_STORAGE_KEY, syncThemeFromStorage } from '@/lib/theme';

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const theme = useThemeStore((s) => s.theme);
  const density = useThemeStore((s) => s.density);
  // On the phone app (/m) MobileThemeSync owns the attributes.
  const mobile = isMobilePath(usePathname());

  useEffect(() => {
    if (!mobile) document.documentElement.dataset.theme = theme;
  }, [theme, mobile]);

  useEffect(() => {
    if (!mobile) document.documentElement.dataset.density = density.toLowerCase();
  }, [density, mobile]);

  useEffect(() => {
    if (mobile) return;
    const handleStorage = (event: StorageEvent) => {
      if (event.key === THEME_STORAGE_KEY || event.key === null) {
        syncThemeFromStorage(event.newValue);
      }
    };
    window.addEventListener('storage', handleStorage);
    return () => window.removeEventListener('storage', handleStorage);
  }, [mobile]);

  return <>{children}</>;
}
