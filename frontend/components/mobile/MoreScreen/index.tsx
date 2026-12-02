'use client';

/*
 * MoreScreen — risk limits, alert delivery, health, data sources, passkeys and
 * "Lock now" (MOBILE-P1b B5, #763). Read-only. Risk limits, alert delivery and
 * data sources are shown only while live.
 */

import { ConfigHealthSection } from '@/components/mobile/ConfigHealthSection';
import { Field, MobileSection, Unavailable } from '@/components/mobile/MobileSection';
import { ScreenFrame } from '@/components/mobile/ScreenFrame';
import { Text, type DataTone } from '@/components/primitives';
import type { DataSourceInfo } from '@/lib/api';
import { formatLocalTime } from '@/lib/mobile/formatTime';
import { lockNow } from '@/lib/mobile/lockState';
import { useMobileData } from '@/lib/mobile/useMobileData';
import styles from './MoreScreen.module.css';

// The desktop Settings > Risk form's rounding (app/(frame)/settings/page.tsx).
const wholePct = (fraction: number) => `${Math.round(fraction * 100)}%`;
const finePct = (fraction: number) => `${Math.round(fraction * 10000) / 100}%`;

const SOURCE_TONE: Record<DataSourceInfo['status'], DataTone> = {
  connected: 'pass', degraded: 'caution', down: 'reject', unconfigured: 'caution',
};

function RiskLimits() {
  const risk = useMobileData('risk');
  const limits = risk.source === 'live' ? risk.data : null;
  return (
    <MobileSection title="Risk limits" part="risk" result={risk}>
      {!limits ? <Unavailable /> : (
        <>
          <Field label="Portfolio value" value={`$${limits.portfolioValue.toLocaleString()}`} />
          <Field label="Max single trade exposure" value={wholePct(limits.maxSinglePositionPct)} />
          <Field label="Max loss per trade" value={finePct(limits.maxLossPerTradePct)} />
          <Field label="Max total exposure" value={wholePct(limits.maxTotalExposurePct)} />
          <Field label="Max single stock position" value={wholePct(limits.maxSingleStockPositionPct)} />
          <Field label="Max total stock exposure" value={wholePct(limits.maxTotalStockExposurePct)} />
          <Field label="Max concurrent positions" value={`${limits.maxConcurrentPositions}`} />
          <Field label="Max daily recommendations" value={`${limits.maxDailyRecommendations}`} />
          <Field label="Premium stop loss" value={`${limits.premiumStopPct}`} />
          <Text size={11} tone="dim">Premium stop loss is the fraction of premium lost before the stop fires.</Text>
        </>
      )}
    </MobileSection>
  );
}

function AlertDelivery() {
  const delivery = useMobileData('alertDelivery');
  const channels = delivery.source === 'live' ? delivery.data : null;
  const say = (configured: boolean) => (configured ? 'configured' : 'not configured');
  return (
    <MobileSection title="Alert delivery" part="alertDelivery" result={delivery}>
      {!channels ? <Unavailable /> : (
        <>
          <Field label="Gmail" value={say(channels.gmail)} />
          <Field label="Telegram" value={say(channels.telegram)} />
          <Text size={11} tone="dim">
            Configured means the channel is switched on and a recipient is saved. The password and bot
            token are not checked.
          </Text>
        </>
      )}
    </MobileSection>
  );
}

/** Label and status only: the probe's detail can carry raw error text. */
function DataSources() {
  const sources = useMobileData('dataSources');
  const list = sources.source === 'live' ? sources.data : null;
  return (
    <MobileSection title="Data sources" part="dataSources" result={sources}>
      {!list ? <Unavailable /> : list.map((s) => (
        <Field key={s.id} label={s.label} value={s.status} tone={SOURCE_TONE[s.status]} />
      ))}
    </MobileSection>
  );
}

function when(iso: string): string {
  const at = Date.parse(iso);
  return Number.isFinite(at) ? formatLocalTime(at) : iso;
}

function Passkeys() {
  const passkeys = useMobileData('passkeys');
  const { data } = passkeys;
  return (
    <MobileSection title="Passkeys" part="passkeys" result={passkeys}>
      {!data ? <Unavailable /> : data.length === 0 ? (
        <Text size={13} tone="dim">No passkeys</Text>
      ) : data.map((k) => (
        <div key={k.id}>
          <Text as="div" size={13} weight={500}>{k.label}</Text>
          <Text as="div" size={11} tone="secondary">
            {`Added ${when(k.createdAt)} · ${k.lastUsedAt ? `last used ${when(k.lastUsedAt)}` : 'never used'}`}
          </Text>
        </div>
      ))}
    </MobileSection>
  );
}

export function MoreScreen() {
  return (
    <ScreenFrame title="More">
      <RiskLimits />
      <AlertDelivery />
      <ConfigHealthSection detail />
      <DataSources />
      <Passkeys />
      <button type="button" className={styles.lock} onClick={() => { void lockNow(); }}>
        <Text size={14} weight={500}>Lock now</Text>
      </button>
    </ScreenFrame>
  );
}
