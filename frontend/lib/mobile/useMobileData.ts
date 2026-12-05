/**
 * The only way a phone screen gets a value (MOBILE-P1b B4, #762). Whether it is
 * still live is judged on every render: on a change of the data, every 15 s,
 * and at once on `visibilitychange` and `online`.
 */
import { useEffect, useReducer } from 'react';
import { readPart, subscribeMobileData, type MobileData } from './mobileData';
import type { PartData, PartName } from './mobileParts';

export const LIVE_TICK_MS = 15_000;

export function useMobileData<P extends PartName>(part: P): MobileData<PartData[P]> {
  const [, rerender] = useReducer((n: number) => n + 1, 0);
  useEffect(() => {
    const unsubscribe = subscribeMobileData(rerender);
    const timer = setInterval(rerender, LIVE_TICK_MS);
    document.addEventListener('visibilitychange', rerender);
    window.addEventListener('online', rerender);
    rerender(); // whatever changed between the render and here
    return () => {
      unsubscribe();
      clearInterval(timer);
      document.removeEventListener('visibilitychange', rerender);
      window.removeEventListener('online', rerender);
    };
  }, []);
  return readPart(part, Date.now());
}
