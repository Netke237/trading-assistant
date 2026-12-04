/*
 * AlertList — the active alerts on Home and Watch (MOBILE-P1b B6, #764),
 * ordered as the desktop Dashboard rail orders them: newest first.
 */

import { AlertRow } from '@/components/molecules/AlertRow';
import { Text } from '@/components/primitives';
import { formatLocalTime } from '@/lib/mobile/formatTime';
import type { MobileAlert } from '@/lib/mobile/mobileParts';

function alertTime(timestamp: string): string {
  const at = Date.parse(timestamp);
  return Number.isFinite(at) ? formatLocalTime(at) : timestamp;
}

export function AlertList({ alerts }: { alerts: MobileAlert[] }) {
  if (alerts.length === 0) return <Text size={13} tone="dim">No active alerts</Text>;
  return (
    <div>
      {[...alerts].sort((a, b) => (b.timestamp > a.timestamp ? 1 : -1)).map((a) => (
        <AlertRow
          key={a.id}
          kind={a.kind}
          symbol={a.symbol}
          reason={a.reason}
          timestamp={alertTime(a.timestamp)}
        />
      ))}
    </div>
  );
}
