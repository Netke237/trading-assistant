'use client';

/*
 * ApiBaseInit — points the phone app at its API (MOBILE-P1b B2, #760).
 *
 * It does so during render, not in an effect: child effects run before parent
 * effects, so an effect here would be too late for them. Nothing below it is
 * rendered without a usable address.
 */

import { Title, Text } from '@/components/primitives';
import { setApiBase } from '@/lib/apiBase';
import { installMobileFetch } from '@/lib/mobile/mobileFetch';
import styles from './ApiBaseInit.module.css';

/** An absolute http(s) address without a trailing slash, or null. */
function usableAddress(value: string | null): string | null {
  const url = (value ?? '').trim().replace(/\/+$/, '');
  return /^https?:\/\/[^/]/i.test(url) ? url : null;
}

export function ApiBaseInit({ apiBase, children }: { apiBase: string | null; children: React.ReactNode }) {
  const url = usableAddress(apiBase);
  if (!url) {
    return (
      <main className={styles.message}>
        <Title as="h1" size={20}>Phone API address not configured</Title>
        <Text size={13} tone="secondary">Set MOBILE_API_BASE_URL for the frontend, restart it, then reload.</Text>
      </main>
    );
  }
  // Browser only: on the server this would change the address for every other
  // page that process renders, the desktop's included.
  if (typeof window !== 'undefined') {
    setApiBase(url);
    installMobileFetch();
  }
  return <>{children}</>;
}
