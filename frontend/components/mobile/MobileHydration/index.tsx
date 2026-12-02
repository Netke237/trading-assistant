'use client';

/*
 * MobileHydration — starts the phone app's data (MOBILE-P1b B4, #762): the
 * snapshot is read and the parts are polled while this is mounted, which is
 * while the app is unlocked.
 */

import { useEffect } from 'react';
import { startPolling } from '@/lib/mobile/mobileData';

export function MobileHydration() {
  useEffect(() => startPolling(), []);
  return null;
}
