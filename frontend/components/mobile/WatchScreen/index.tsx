'use client';

/*
 * WatchScreen — watchlist, watched contracts and active alerts, read-only
 * (MOBILE-P1b B6, #764). A watchlist number is shown only under the time it can
 * be dated by (lib/mobile/watchRow.ts). Watched contracts show what was stored
 * when they were starred: no quote is requested for them.
 */

import { AlertList } from '@/components/mobile/AlertList';
import { AsOfBanner } from '@/components/mobile/AsOfBanner';
import { Field, MobileSection, Unavailable } from '@/components/mobile/MobileSection';
import { ScanAgeBanner } from '@/components/mobile/ScanAgeBanner';
import { ScreenFrame } from '@/components/mobile/ScreenFrame';
import { Data, Text } from '@/components/primitives';
import { YAML_MARKER, parseContractId } from '@/lib/contractGrading';
import { formatLocalTime } from '@/lib/mobile/formatTime';
import type { MobileLastScan, MobileWatchRow, MobileWatchedContract } from '@/lib/mobile/mobileParts';
import { useMobileData } from '@/lib/mobile/useMobileData';
import { watchNumbers } from '@/lib/mobile/watchRow';
import { STATUS_LABEL, toneForStatus } from '@/lib/status';
import { contractLabel, type ContractGrading } from '@/types/domain';
import styles from './WatchScreen.module.css';

const DASH = '—';

/** Step 3's names for the contract rules; a rule without one keeps its key. */
const RULE_LABEL: Record<string, string> = {
  min_stock_score: 'Min underlying score (contract floor)',
  max_delta: 'Max delta',
  min_delta: 'Min delta (far OTM)',
  max_bid_ask_spread_pct: 'Bid-ask spread ceiling',
  min_volume: 'Min option volume (0 = off)',
  min_open_interest: 'Min open interest',
  min_dte: 'Min DTE',
  max_dte: 'Max DTE',
  preferred_volume_min: 'Preferred min volume',
  preferred_oi_min: 'Preferred min open interest',
  preferred_spread_pct_max: 'Preferred spread ceiling',
};

interface WatchRowProps {
  row: MobileWatchRow;
  lastScan: MobileLastScan | null;
  /** When the watchlist request started. */
  asOf: number;
}

function WatchRow({ row, lastScan, asOf }: WatchRowProps) {
  const numbers = watchNumbers(row, lastScan);
  const scanned = numbers === 'scan';
  return (
    <article className={styles.row} aria-label={row.symbol}>
      <div className={styles.rowHead}>
        <Data size={14} weight={500}>{row.symbol}</Data>
        <Text size={12} tone="secondary">{row.company}</Text>
        {/* The direction of an unscanned symbol is a server default. */}
        {scanned && <Text size={12} tone="secondary">{row.direction === 'Bullish' ? 'Bull' : 'Bear'}</Text>}
      </div>
      <Field label="Price" value={numbers === 'none' ? DASH : `$${row.price.toFixed(2)}`} />
      <Field label="Score" value={scanned ? `${row.score}` : DASH} />
      <Field
        label="Status"
        value={scanned ? STATUS_LABEL[row.status] : DASH}
        tone={scanned ? toneForStatus(row.status) : undefined}
      />
      {scanned && lastScan && (
        <Text size={11} tone="dim">{`from the scan of ${formatLocalTime(Date.parse(lastScan.timestamp))}`}</Text>
      )}
      {numbers === 'fetched' && <Text size={11} tone="dim">{`price at ${formatLocalTime(asOf)}`}</Text>}
    </article>
  );
}

function Watchlist() {
  const watchlist = useMobileData('watchlist');
  const lastScan = useMobileData('lastScan');
  const { data, asOf } = watchlist;
  return (
    <MobileSection title="Watchlist" part="watchlist" result={watchlist}>
      <AsOfBanner part="lastScan" source={lastScan.source} asOf={lastScan.asOf} />
      <ScanAgeBanner timestamp={lastScan.data?.timestamp} />
      {!data || asOf === null ? <Unavailable /> : data.length === 0 ? (
        <Text size={13} tone="dim">No stocks in watchlist</Text>
      ) : data.map((row) => <WatchRow key={row.symbol} row={row} lastScan={lastScan.data} asOf={asOf} />)}
    </MobileSection>
  );
}

function Grading({ grading }: { grading: ContractGrading | null }) {
  if (!grading) return <Text size={12} tone="dim">No grading stored</Text>;
  const { stock_score: score, hold_min_days: min, hold_max_days: max, contract_rules: rules } = grading;
  return (
    <>
      <Field label="Stock score" value={score === null ? DASH : `${score}`} />
      <Field label="Hold" value={min === null || max === null ? DASH : `${min}–${max} days`} />
      {rules === null ? <Text size={11} tone="caution">{YAML_MARKER}</Text>
        : Object.keys(rules).length === 0 ? <Text size={11} tone="dim">Scan overrode no contract rules</Text>
          : Object.entries(rules).map(([key, value]) => (
            <Field key={key} label={RULE_LABEL[key] ?? key} value={`${value}`} />
          ))}
    </>
  );
}

function WatchedContract({ contract }: { contract: MobileWatchedContract }) {
  const parsed = parseContractId(contract.contract_id);
  const label = parsed ? contractLabel(parsed) : contract.contract_id;
  return (
    <article className={styles.row} aria-label={label}>
      <div className={styles.rowHead}>
        <Data size={13} weight={500}>{label}</Data>
        <Text size={11} tone="dim">graded when starred</Text>
      </div>
      <Grading grading={contract.grading} />
    </article>
  );
}

function WatchedContracts() {
  const contracts = useMobileData('watchedContracts');
  const { data } = contracts;
  return (
    <MobileSection title="Watched contracts" part="watchedContracts" result={contracts}>
      {!data ? <Unavailable /> : data.length === 0 ? (
        <Text size={13} tone="dim">No starred contracts</Text>
      ) : data.map((c) => <WatchedContract key={c.contract_id} contract={c} />)}
    </MobileSection>
  );
}

function Alerts() {
  const alerts = useMobileData('alerts');
  return (
    <MobileSection title="Alerts" part="alerts" result={alerts}>
      {!alerts.data ? <Unavailable /> : <AlertList alerts={alerts.data} />}
    </MobileSection>
  );
}

export function WatchScreen() {
  return (
    <ScreenFrame title="Watch">
      <Watchlist />
      <WatchedContracts />
      <Alerts />
    </ScreenFrame>
  );
}
