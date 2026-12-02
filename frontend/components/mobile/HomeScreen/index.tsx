'use client';

/*
 * HomeScreen — regime, open P&L, active alerts and backend health, read-only
 * (MOBILE-P1b B5, #763). Labels and formats are the desktop Dashboard's.
 */

import { StatusBadge } from '@/components/atoms/StatusBadge';
import { AlertList } from '@/components/mobile/AlertList';
import { ConfigHealthSection } from '@/components/mobile/ConfigHealthSection';
import { Field, MobileSection, Unavailable } from '@/components/mobile/MobileSection';
import { ScreenFrame } from '@/components/mobile/ScreenFrame';
import { Text, type DataTone } from '@/components/primitives';
import { flagUnquoted } from '@/lib/mobile/positionQuote';
import { useMobileData } from '@/lib/mobile/useMobileData';
import { openTotals, unquotedNote } from '@/lib/portfolioTotals';
import { toneForStatus } from '@/lib/status';

const signTone = (n: number): DataTone | undefined => (n > 0 ? 'pass' : n < 0 ? 'reject' : undefined);

function RegimeSection() {
  const regime = useMobileData('regime');
  const { data } = regime;
  return (
    <MobileSection title="Regime" part="regime" result={regime}>
      {!data ? <Unavailable /> : (
        <>
          <div><StatusBadge status={data.overall} label={`REGIME ${data.overall}`} /></div>
          <Text size={13} weight={500}>{data.headline}</Text>
          {data.metrics.map((m) => (
            <Field key={m.label} label={m.label} value={m.value} tone={toneForStatus(m.status)} />
          ))}
        </>
      )}
    </MobileSection>
  );
}

function PortfolioTotals() {
  const positions = useMobileData('positions');
  const { data } = positions;
  let body = <Unavailable />;
  if (data) {
    const { deployed, openPnL, openPnLPct, quoted, unquoted } = openTotals(flagUnquoted(data));
    // With positions but no quote at all there is no total to state, not a $0.
    const none = quoted === 0 && unquoted > 0;
    const note = unquotedNote(unquoted);
    body = (
      <>
        <Field label="Deployed" value={none ? '—' : `$${Math.round(deployed).toLocaleString()}`} />
        <Field
          label="Open P&L"
          value={none ? '—' : `${openPnL > 0 ? '+' : ''}$${Math.round(openPnL).toLocaleString()}`}
          tone={signTone(openPnL)}
        />
        <Field
          label="Return"
          value={none ? '—' : `${openPnLPct > 0 ? '+' : ''}${openPnLPct.toFixed(2)}%`}
          tone={signTone(openPnLPct)}
        />
        <Field label="Positions" value={`${data.length}`} />
        {note && <Text size={11} tone="caution">{note}</Text>}
      </>
    );
  }
  return <MobileSection title="Portfolio" part="positions" result={positions}>{body}</MobileSection>;
}

function ActiveAlerts() {
  const alerts = useMobileData('alerts');
  const { data } = alerts;
  return (
    <MobileSection title="Active alerts" part="alerts" result={alerts}>
      {!data ? <Unavailable /> : <AlertList alerts={data} />}
    </MobileSection>
  );
}

function BackendHealth() {
  const health = useMobileData('health');
  return (
    <MobileSection title="Backend" part="health" result={health}>
      {health.source === 'live' ? <Text size={13} weight={500} tone="pass">OK</Text>
        : health.source === 'snapshot' ? <Text size={13} weight={500} tone="caution">No current answer</Text>
          : <Unavailable />}
    </MobileSection>
  );
}

export function HomeScreen() {
  return (
    <ScreenFrame title="Home">
      <RegimeSection />
      <PortfolioTotals />
      <ActiveAlerts />
      <BackendHealth />
      <ConfigHealthSection />
    </ScreenFrame>
  );
}
