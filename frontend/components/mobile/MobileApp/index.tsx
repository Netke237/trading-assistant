'use client';

/*
 * MobileApp — the phone app's hash router (MOBILE-P1b B2, #760).
 * A new screen needs a route in lib/mobile/router.ts and a case below.
 * Everything inside UnlockGate is mounted only while unlocked (B3, #761),
 * the data included (MobileHydration, B4, #762).
 */

import { useEffect, useSyncExternalStore } from 'react';
import { cardHash, orderHash, parseRoute, type OrderStep, type TabScreen } from '@/lib/mobile/router';
import type { OrderRef } from '@/lib/mobile/phoneOrders';
import type { CardSource, ScanMode } from '@/lib/mobile/scanJobs';
import { registerMobileServiceWorker } from '@/lib/mobile/registerServiceWorker';
import { TabBar } from '@/components/mobile/TabBar';
import { HomeScreen } from '@/components/mobile/HomeScreen';
import { PortfolioScreen } from '@/components/mobile/PortfolioScreen';
import { WatchScreen } from '@/components/mobile/WatchScreen';
import { MoreScreen } from '@/components/mobile/MoreScreen';
import { ManualRunScreen, ScanJobScreen, ScanRunScreen, ScanScreen, TradeCardScreen } from '@/components/mobile/ScanJobs';
import { OrderListScreen, OrderScreen, StatusScreen } from '@/components/mobile/Order';
import { ChartScreen } from '@/components/mobile/ChartScreen';
import { EnrolScreen } from '@/components/mobile/EnrolScreen';
import { MobileHydration } from '@/components/mobile/MobileHydration';
import { UnlockGate } from '@/components/mobile/UnlockGate';
import styles from './MobileApp.module.css';

function subscribe(onChange: () => void) {
  window.addEventListener('hashchange', onChange);
  return () => window.removeEventListener('hashchange', onChange);
}

/** `enrol` is not here: it exists only on the lock screen (UnlockGate). */
type UnlockedRoute =
  | { screen: TabScreen }
  | { screen: 'chart'; symbol: string }
  | { screen: 'scan-job'; jobId: string }
  | { screen: 'scan-run'; runId: string }
  | { screen: 'scan-manual'; mode: ScanMode }
  | { screen: 'scan-card'; source: CardSource }
  | { screen: 'order'; order: OrderRef; step: OrderStep }
  | { screen: 'order-status'; recId: string }
  | { screen: 'order-list' };

function renderScreen(route: UnlockedRoute): React.ReactElement {
  switch (route.screen) {
    case 'home': return <HomeScreen />;
    case 'portfolio': return <PortfolioScreen />;
    case 'watch': return <WatchScreen />;
    case 'scan': return <ScanScreen />;
    case 'scan-job': return <ScanJobScreen key={route.jobId} jobId={route.jobId} />;
    case 'scan-run': return <ScanRunScreen key={route.runId} runId={route.runId} />;
    case 'scan-manual': return <ManualRunScreen key={route.mode} mode={route.mode} />;
    case 'scan-card': return <TradeCardScreen key={cardHash(route.source)} source={route.source} />;
    case 'order': return <OrderScreen key={`${orderHash(route.order)}${route.step}`} order={route.order} step={route.step} />;
    case 'order-status': return <StatusScreen key={route.recId} recId={route.recId} />;
    case 'order-list': return <OrderListScreen />;
    case 'more': return <MoreScreen />;
    case 'chart': return <ChartScreen key={route.symbol} symbol={route.symbol} />;
  }
}

export function MobileApp() {
  // The hash exists only in the browser. Until it is known no screen is
  // mounted, so Home never flashes (or loads) on the way to another screen.
  const hash = useSyncExternalStore(subscribe, () => window.location.hash, () => null);

  useEffect(() => { registerMobileServiceWorker(); }, []);

  if (hash === null) return null;
  const route = parseRoute(hash);
  const enrolling = route.screen === 'enrol';
  const shown = (enrolling ? { screen: 'home' } : route) as UnlockedRoute;

  return (
    <UnlockGate enrol={enrolling ? <EnrolScreen /> : null}>
      <MobileHydration />
      <div className={styles.app}>
        <main className={styles.main}>{renderScreen(shown)}</main>
        <TabBar current={shown.screen.startsWith('scan-') || shown.screen.startsWith('order') ? 'scan' : shown.screen} />
      </div>
    </UnlockGate>
  );
}
