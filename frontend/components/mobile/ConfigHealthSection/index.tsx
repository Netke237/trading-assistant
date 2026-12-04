'use client';

/*
 * ConfigHealthSection — the desktop's config-health verdict on the phone
 * (MOBILE-P1b B5, #763). The tier and its label are lib/configHealth.ts's;
 * `detail` adds what the desktop banner lists.
 */

import { MobileSection } from '@/components/mobile/MobileSection';
import { Text } from '@/components/primitives';
import {
  TIER_SHORT_LABEL, TIER_TONE, hhmmss, tierOf, unknownReason,
  type ConfigHealthLine, type ConfigHealthReport,
} from '@/lib/configHealth';
import { configHealthView } from '@/lib/mobile/configHealthView';
import { useMobileData } from '@/lib/mobile/useMobileData';

const place = ({ file, path }: ConfigHealthLine) => {
  const where = [file, path].filter(Boolean).join(' · ');
  return where ? `${where}: ` : '';
};

function Line({ children }: { children: React.ReactNode }) {
  return <Text as="p" size={12}>{children}</Text>;
}

function Findings({ report }: { report: ConfigHealthReport }) {
  return (
    <>
      {report.errors.map((e, i) => (
        <div key={`e${i}`}>
          <Line>{`${place(e)}${e.message}`}</Line>
          {e.blocks && <Text as="p" size={12} tone="secondary">{`Blocks: ${e.blocks}`}</Text>}
        </div>
      ))}
      {[...report.stale, ...report.warnings].map((e, i) => (
        <Line key={`w${i}`}>{`${place(e)}${e.message}`}</Line>
      ))}
      {report.delivery.map((d, i) => (
        <Line key={`d${i}`}>
          {d.channel ? `${d.channel}: ` : ''}
          {d.state === 'unverified' ? 'not verified since the backend restarted' : d.reason}
          {d.state === 'failing' && d.at > 0 ? ` (last attempt ${hhmmss(d.at * 1000)})` : ''}
        </Line>
      ))}
      <Text as="p" size={11} tone="secondary">
        {`Checked: ${report.checked.length ? report.checked.join('; ') : 'nothing, the health check itself failed'}`}
      </Text>
      <Text as="p" size={11} tone="secondary">{`Not checked: ${report.not_checked.join('; ')}`}</Text>
    </>
  );
}

export function ConfigHealthSection({ detail = false }: { detail?: boolean }) {
  const health = useMobileData('configHealth');
  const view = configHealthView(health, Date.now());
  const tier = tierOf(view);
  // As on the desktop: an `unknown` report is not shown as current findings.
  const report = tier === 'unknown' ? null : view.report;
  return (
    <MobileSection title="Config health" part="configHealth" result={health}>
      <Text size={13} weight={500} tone={TIER_TONE[tier]}>{TIER_SHORT_LABEL[tier]}</Text>
      {detail && !report && <Text as="p" size={12} tone="secondary">{unknownReason(view)}</Text>}
      {detail && view.multiWorker && (
        <Text as="p" size={12} tone="caution">
          Backend answers from several worker processes; health is per process.
        </Text>
      )}
      {detail && report && <Findings report={report} />}
    </MobileSection>
  );
}
