/*
 * Layout of the phone app (MOBILE-P1b B2, #760). A server component, rendered
 * per request: MOBILE_API_BASE_URL is read when the page is asked for, so one
 * build serves any address and the desktop's address is untouched.
 */
import type { Metadata, Viewport } from 'next';
import { ApiBaseInit } from '@/components/mobile/ApiBaseInit';
import { MobileThemeSync } from '@/components/mobile/MobileThemeSync';

export const dynamic = 'force-dynamic';

export const metadata: Metadata = {
  title: 'Bamendjou',
  description: 'Read-only phone view of the Bamendjou screener.',
  manifest: '/m/manifest.webmanifest',
  icons: { icon: '/m/icons/icon-192.png', apple: '/m/icons/icon-192.png' },
  // `capable` also emits the Android `mobile-web-app-capable` tag.
  appleWebApp: { capable: true, title: 'Bamendjou' },
};

export const viewport: Viewport = {
  width: 'device-width',
  initialScale: 1,
  viewportFit: 'cover',
  themeColor: [
    { media: '(prefers-color-scheme: dark)', color: '#131722' },
    { media: '(prefers-color-scheme: light)', color: '#F0F3FA' },
  ],
};

export default function MobileLayout({ children }: { children: React.ReactNode }) {
  return (
    <>
      <MobileThemeSync />
      <ApiBaseInit apiBase={process.env.MOBILE_API_BASE_URL ?? null}>{children}</ApiBaseInit>
    </>
  );
}
