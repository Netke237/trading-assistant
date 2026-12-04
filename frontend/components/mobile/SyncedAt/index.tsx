'use client';

/*
 * SyncedAt — "Synced hh:mm" beside every section's numbers, live or not
 * (MOBILE-P1b B4, #762). `asOf` is when the section's request started.
 */

import { Text } from '@/components/primitives';
import { formatLocalTime } from '@/lib/mobile/formatTime';

export function SyncedAt({ asOf }: { asOf: number | null }) {
  if (asOf === null) return null;
  return <Text size={11} tone="dim">{`Synced ${formatLocalTime(asOf)}`}</Text>;
}
