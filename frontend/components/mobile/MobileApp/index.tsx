'use client';

/*
 * MobileApp — the phone app's hash router (MOBILE-P1b B2, #760).
 * A new screen needs a route in lib/mobile/router.ts and a case below.
 */

import { useEffect, useSyncExternalStore } from 'react';
import { parseRoute, type MobileRoute } from '@/lib/mobile/router';
import { registerMobileServiceWorker } from '@/lib/mobile/registerServiceWorker';
import { TabBar } from '@/components/mobile/TabBar';
import { HomeScreen } from '@/components/mobile/HomeScreen';
import { PortfolioScreen } from '@/components/mobile/PortfolioScreen';
import { WatchScreen } from '@/components/mobile/WatchScreen';
import { MoreScreen } from '@/components/mobile/MoreScreen';
import { ChartScreen } from '@/components/mobile/ChartScreen';
import { EnrolScreen } from '@/components/mobile/EnrolScreen';
import styles from './MobileApp.module.css';

function subscribe(onChange: () => void) {
  window.addEventListener('hashchange', onChange);
  return () => window.removeEventListener('hashchange', onChange);
}

function renderScreen(route: MobileRoute): React.ReactElement {
  switch (route.screen) {
    case 'home': return <HomeScreen />;
    case 'portfolio': return <PortfolioScreen />;
    case 'watch': return <WatchScreen />;
    case 'more': return <MoreScreen />;
    case 'chart': return <ChartScreen key={route.symbol} symbol={route.symbol} />;
    case 'enrol': return <EnrolScreen />;
  }
}

export function MobileApp() {
  // The hash exists only in the browser. Until it is known no screen is
  // mounted, so Home never flashes (or loads) on the way to another screen.
  const hash = useSyncExternalStore(subscribe, () => window.location.hash, () => null);

  useEffect(() => { registerMobileServiceWorker(); }, []);

  if (hash === null) return null;
  const route = parseRoute(hash);

  return (
    <div className={styles.app}>
      <main className={styles.main}>{renderScreen(route)}</main>
      {route.screen !== 'enrol' && <TabBar current={route.screen} />}
    </div>
  );
}
