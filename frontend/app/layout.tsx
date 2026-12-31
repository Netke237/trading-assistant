import type { Metadata, Viewport } from 'next';
import localFont from 'next/font/local';
import { ThemeProvider } from '@/components/ThemeProvider';
import { StoreHydration } from '@/components/StoreHydration';
import { MinWidthGate } from '@/components/MinWidthGate';
import './globals.css';

/*
 * Three-font rule — design spec §2 and drift log G1.
 * Consumed by:
 *   - components/primitives/Title.tsx  (Sora)
 *   - components/primitives/Text.tsx   (DM Sans)
 *   - components/primitives/Data.tsx   (JetBrains Mono)
 */
const sora = localFont({
  src: './fonts/Sora-700-latin.woff2',
  weight: '700',
  variable: '--font-sora',
  display: 'swap',
});

const dmSans = localFont({
  src: './fonts/DMSans-400-600-latin.woff2',
  weight: '400 600',
  variable: '--font-dm',
  display: 'swap',
});

const jetBrainsMono = localFont({
  src: './fonts/JetBrainsMono-400-500-latin.woff2',
  weight: '400 500',
  variable: '--font-mono',
  display: 'swap',
});

export const metadata: Metadata = {
  title: 'Bamendjou — Options Screener',
  description: 'Options screener and trade planning assistant.',
};

export const viewport: Viewport = {
  themeColor: '#131722',
};

/*
 * No-flash theme script — reads the persisted theme BEFORE React hydrates
 * and sets data-theme accordingly. Keep the storage key in sync with
 * lib/theme.ts THEME_STORAGE_KEY. Wrapped in try/catch because
 * localStorage can throw in privacy modes.
 */
const noFlashScript = `
(function(){try{
  var raw = localStorage.getItem('bamendjou:theme');
  if (!raw) return;
  var parsed = JSON.parse(raw);
  var t = parsed && parsed.state && parsed.state.theme;
  if (t === 'light' || t === 'dark') {
    document.documentElement.dataset.theme = t;
  }
  var d = parsed && parsed.state && parsed.state.density;
  if (d === 'Compact' || d === 'Comfortable') {
    document.documentElement.dataset.density = d.toLowerCase();
  }
}catch(e){}})();
`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html
      lang="en"
      translate="no"
      data-theme="dark"
      data-density="comfortable"
      className={`${sora.variable} ${dmSans.variable} ${jetBrainsMono.variable}`}
      suppressHydrationWarning
    >
      <head>
        <meta name="google" content="notranslate" />
        <script dangerouslySetInnerHTML={{ __html: noFlashScript }} />
      </head>
      <body>
        <StoreHydration />
        <ThemeProvider>
          <MinWidthGate>{children}</MinWidthGate>
        </ThemeProvider>
      </body>
    </html>
  );
}
