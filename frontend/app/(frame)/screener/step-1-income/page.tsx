'use client';

/*
 * Income / Wheel scanner screen (INCOME-SCANNER-T1, #915). Scan and display only.
 * No send dialog, no broker, no auto-trade: this screen cannot place an order.
 * Shows the scan's candidates (with the put card), paused, waiting and the dropped list
 * (each drop names the gate that dropped the stock).
 * INCOME-SCAN-JOB (#971): the scan runs as a background job that runIncomeScan starts and
 * polls; Mode and Beginner are locked while it runs, changing either clears the result, and a
 * result is shown only under the settings it was run with.
 */

import { useState, useCallback, useEffect, useRef } from 'react';
import { Title, Text, Data } from '@/components/primitives';
import {
  INCOME_MODES, INCOME_NOTHING_SENT_TEXT, INCOME_UNVALIDATED_LABEL, runIncomeScan,
  type IncomeCandidate, type IncomeIvThresholds, type IncomeMode, type IncomeRsiTier,
  type IncomeScanResult,
} from '@/lib/incomeScan';
import PutCard from './PutCard';
import styles from './page.module.css';

export default function IncomeScanPage() {
  const [mode, setMode] = useState<IncomeMode>('monthly_churn');
  const [beginnerOnly, setBeginnerOnly] = useState(false);
  const [scanning, setScanning] = useState(false);
  const [scanResult, setScanResult] = useState<IncomeScanResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  // INCOME-SCAN-JOB (#971): the scan is a background job polled by runIncomeScan; leaving the
  // page aborts the polling (the job itself finishes on the server).
  useEffect(() => () => abortRef.current?.abort(), []);

  const onRun = useCallback(async () => {
    const ctl = new AbortController();
    abortRef.current = ctl;
    setScanning(true);
    setError(null);
    try {
      const r = await runIncomeScan(mode, ctl.signal, beginnerOnly);
      if (!ctl.signal.aborted) setScanResult(r);
    } catch (e) {
      if (ctl.signal.aborted || (e instanceof DOMException && e.name === 'AbortError')) return;
      setScanResult(null);
      setError(e instanceof Error ? e.message : 'Income scan failed');
    } finally {
      if (!ctl.signal.aborted) setScanning(false);
    }
  }, [mode, beginnerOnly]);

  // A result is shown only under the Mode and Beginner settings it was run with: changing
  // either clears it, and a result for other settings is never rendered (plan audit G1).
  const onModeChange = (m: IncomeMode) => { setMode(m); setScanResult(null); setError(null); };
  const onBeginnerChange = (b: boolean) => { setBeginnerOnly(b); setScanResult(null); setError(null); };
  const result = scanResult && scanResult.mode === mode && scanResult.beginner_only === beginnerOnly
    ? scanResult : null;

  const label = result?.label ?? INCOME_UNVALIDATED_LABEL;
  const nothingSent = result?.nothing_sent_text ?? INCOME_NOTHING_SENT_TEXT;
  const empty = result && result.candidates.length === 0 && result.paused.length === 0
    && result.waiting.length === 0 && result.dropped.length === 0;

  return (
    <div className={styles.main}>
      <div className={styles.header}>
        <div className={styles.badges}>
          <Title as="h1" size={20}>Income scanner</Title>
          <span className={styles.unvalidated}><Text size={11} weight={500} tone="caution">{label}</Text></span>
        </div>
        <Text size={12} tone="secondary">Look for puts to sell (cash-secured puts). Research only.</Text>
      </div>

      <div className={styles.notice}><Text size={12} tone="secondary">{nothingSent}</Text></div>

      <div className={styles.controls}>
        <label className={styles.field}>
          <Text size={11} tone="dim">Mode</Text>
          <select
            aria-label="Mode"
            className={styles.select}
            value={mode}
            disabled={scanning}
            onChange={(e) => onModeChange(e.target.value as IncomeMode)}
          >
            {INCOME_MODES.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
          </select>
        </label>
        <label className={styles.checkboxField}>
          <input
            type="checkbox"
            checked={beginnerOnly}
            disabled={scanning}
            onChange={(e) => onBeginnerChange(e.target.checked)}
          />
          <Text size={12} weight={400}>Beginner list (ETFs only)</Text>
        </label>
        <button type="button" className={styles.runBtn} onClick={onRun} disabled={scanning}>
          {scanning ? 'Scanning…' : 'Run Income Scan'}
        </button>
      </div>

      {scanning && (
        <Text size={12} tone="secondary">The scan runs in the background and can take a minute.</Text>
      )}

      {error && (
        <div role="alert" className={`${styles.notice} ${styles.error}`}>
          <Text size={12} tone="reject">{error}</Text>
        </div>
      )}

      {result && result.unverified_ripster_clouds.length > 0 && (
        <div className={`${styles.notice} ${styles.warn}`}>
          <Text size={12} tone="caution">
            Ripster periods for {result.unverified_ripster_clouds.join(', ')} are unverified defaults.
            Confirm them in your TradingView indicator settings.
          </Text>
        </div>
      )}

      {result && result.config_warnings.map((w) => (
        <div key={w} className={`${styles.notice} ${styles.warn}`}><Text size={12} tone="caution">{w}</Text></div>
      ))}

      {result && result.market_safety.verdict === 'safe' && (
        <div className={`${styles.notice} ${styles.safe}`}>
          <Text size={12} weight={500} tone="pass">Market safe</Text>
          <MarketSafetyDetails ms={result.market_safety} />
        </div>
      )}

      {result && result.market_safety.verdict === 'unsafe' && (
        <div className={`${styles.notice} ${styles.error}`}>
          <Text size={12} weight={500} tone="reject">Market unsafe: scan stopped</Text>
          {result.market_safety.reasons.map((r) => <div key={r}><Text size={12} tone="reject">{r}</Text></div>)}
          <MarketSafetyDetails ms={result.market_safety} />
        </div>
      )}

      {result && empty && result.market_safety.verdict !== 'unsafe' && (
        <Text size={12} tone="secondary">No candidates: the scan returned no stocks.</Text>
      )}

      {result && result.candidates.length > 0 && (
        <Section title="Candidates">
          {result.candidates.map((c) => {
            const capText = typeof c.market_cap_billion === 'number'
              ? `$${c.market_cap_billion.toFixed(2)}B`
              : '—';
            const fundParts = [
              typeof c.fundamentals_score === 'number' && Number.isFinite(c.fundamentals_score)
                ? `${c.fundamentals_score}/100`
                : '—',
              ...(c.fundamentals_quality ? [c.fundamentals_quality] : []),
              ...(c.fundamentals_risk ? [`Risk: ${c.fundamentals_risk}`] : []),
            ];
            const fundText = fundParts.join(' · ');
            const ivText = formatCandidateIv(c, result.iv_thresholds);
            const entryText = formatEntry(c);
            const rsiText = formatRsi(c);
            const parts = [
              `Cap: ${capText}`,
              `Fundamentals: ${fundText}`,
              `IV: ${ivText}`,
              ...(entryText ? [`Entry: ${entryText}`] : []),
              ...(rsiText ? [`RSI: ${rsiText}`] : []),
              ...(c.mapped_from ? [`mapped from ${c.mapped_from}`] : []),
              ...(!c.put && c.put_note ? [c.put_note] : []),
            ];
            return (
              <Row
                key={c.symbol}
                symbol={c.symbol}
                tag={c.qualification ?? 'candidate'}
                text={parts.join(' · ')}
                flags={c.fundamentals_flags}
              >
                {c.put && (
                  <PutCard
                    symbol={c.symbol}
                    put={c.put}
                    rank={c.put_rank ?? null}
                    atmIv={c.atm_iv_display ?? null}
                    earningsStatus={c.earnings_status ?? null}
                    earningsText={c.earnings_text ?? null}
                    nothingSent={nothingSent}
                  />
                )}
              </Row>
            );
          })}
        </Section>
      )}
      {result && result.waiting.length > 0 && (
        <Section title="Waiting">
          {result.waiting.map((s) => <Row key={s.symbol} symbol={s.symbol} tag="waiting" text={s.reason} />)}
        </Section>
      )}
      {result && result.paused.length > 0 && (
        <Section title="Paused">
          {result.paused.map((s) => <Row key={s.symbol} symbol={s.symbol} tag="paused" text={s.reason} />)}
        </Section>
      )}
      {result && result.dropped.length > 0 && (
        <Section title="Dropped">
          {result.dropped.map((s) => <Row key={`${s.symbol}-${s.gate}`} symbol={s.symbol} tag={s.gate} text={s.reason} />)}
        </Section>
      )}
    </div>
  );
}

const RSI_TIER_LABEL: Record<IncomeRsiTier, string> = {
  wait: 'wait',
  otm_put: 'OTM put',
  atm_put: 'ATM put',
  buy_shares: 'buy shares',
  long_call: 'long-dated call',
  below_tiers: 'below every tier',
};

function finite(v: number | null | undefined): v is number {
  return typeof v === 'number' && Number.isFinite(v);
}

/** Gate 4 (T8): which entry rule hit, with its number; null when the gate did not run. */
function formatEntry(c: IncomeCandidate): string | null {
  const parts: string[] = [];
  for (const t of c.entry_triggers ?? []) {
    if (t === 'day_drop' && finite(c.day_change_pct)) parts.push(`last session ${c.day_change_pct.toFixed(2)}%`);
    if (t === 'pullback' && finite(c.pullback_pct)) parts.push(`${c.pullback_pct.toFixed(2)}% below the recent high`);
  }
  return parts.length > 0 ? parts.join(' and ') : null;
}

/** Gate 5 (T8): weekly RSI with its tier, daily RSI shown too; a missing value is a dash, never 0. */
function formatRsi(c: IncomeCandidate): string | null {
  if (!c.rsi_tier && !finite(c.weekly_rsi)) return null;
  const weekly = finite(c.weekly_rsi) ? c.weekly_rsi.toFixed(2) : '—';
  const tier = c.rsi_tier ? ` (${RSI_TIER_LABEL[c.rsi_tier]})` : '';
  const daily = finite(c.daily_rsi) ? c.daily_rsi.toFixed(2) : '—';
  return `weekly ${weekly}${tier} · daily ${daily}`;
}

function formatCandidateIv(c: IncomeCandidate, thresholds?: IncomeIvThresholds | null): string {
  const status = c.iv_status ?? 'not_checked';
  if (status === 'no_iv') return 'no IV';
  if (status === 'no_chain') return 'no chain';
  if (status === 'no_expiry_in_window') return 'no expiry in window';
  if (status === 'not_checked') return '—';

  const display = c.atm_iv_display
    ?? (typeof c.atm_iv_pct === 'number' && Number.isFinite(c.atm_iv_pct) ? `${c.atm_iv_pct}%` : null);
  if (!display) return '—';

  const notes: string[] = [];
  if (status === 'below_min') {
    notes.push(thresholds?.min_iv_pct != null ? `below ${String(thresholds.min_iv_pct)}%` : 'below minimum');
  }
  if (c.iv_in_sweet_spot === true) notes.push('sweet spot');
  if (c.iv_flags?.some((f) => f.startsWith('iv_above_'))) {
    notes.push(
      thresholds?.iv_flag_above_pct != null
        ? `quality check >${String(thresholds.iv_flag_above_pct)}%`
        : 'quality check',
    );
  }
  if (c.quote_live === false || c.iv_flags?.includes('not live')) notes.push('not live');
  return notes.length > 0 ? `${display} (${notes.join(', ')})` : display;
}

function MarketSafetyDetails({ ms }: { ms: IncomeScanResult['market_safety'] }) {
  const clouds = ms.qqq_weekly_clouds
    ? Object.entries(ms.qqq_weekly_clouds).map(([id, c]) => `${id} ${c.state}`).join(', ')
    : null;
  const vixPct = typeof ms.vix_change_pct === 'number'
    ? `${ms.vix_change_pct >= 0 ? '+' : ''}${ms.vix_change_pct.toFixed(2)}% 1d`
    : null;
  return (
    <div className={styles.safetyMeta}>
      {typeof ms.qqq_weekly_green_clouds === 'number' && (
        <div>
          <Text size={12} tone="secondary">
            QQQ weekly: {ms.qqq_weekly_green_clouds}/3 green{clouds ? ` (${clouds})` : ''}
          </Text>
        </div>
      )}
      {typeof ms.vix_latest === 'number' && (
        <div>
          <Text size={12} tone="secondary">
            VIX: {ms.vix_latest.toFixed(2)}{vixPct ? ` (${vixPct})` : ''}
          </Text>
        </div>
      )}
      {ms.cash_reserve_text && (
        <div>
          <Text size={12} tone="secondary">{ms.cash_reserve_text}</Text>
        </div>
      )}
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className={styles.section}>
      <Text size={12} weight={500}>{title}</Text>
      <div className={styles.tableWrap}>{children}</div>
    </div>
  );
}

function Row({ symbol, tag, text, flags, children }: {
  symbol: string; tag: string; text: string; flags?: string[]; children?: React.ReactNode;
}) {
  return (
    <div className={styles.row}>
      <Data size={12}>{symbol}</Data>
      <Text size={11} tone="dim">{tag}</Text>
      <div className={styles.rowContent}>
        <Text size={12} tone="secondary">{text}</Text>
        {flags && flags.length > 0 && (
          <div className={styles.flagList}>
            {flags.map((flag) => (
              <span key={flag} className={styles.flagPill}>
                <Text size={11} tone="caution">{flag.replace(/_/g, ' ')}</Text>
              </span>
            ))}
          </div>
        )}
        {children}
      </div>
    </div>
  );
}
