import { ScreenFrame } from '@/components/mobile/ScreenFrame';

/** Empty until ticket B6 (MOBILE-P1b, #719). */
export function ChartScreen({ symbol }: { symbol: string }) {
  return <ScreenFrame title={symbol} />;
}
