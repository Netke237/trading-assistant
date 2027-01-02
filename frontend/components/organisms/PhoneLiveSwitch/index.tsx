'use client';

/*
 * PhoneLiveSwitch — MOBILE-P4 T2b (#1181), plan 4.1. Settings -> Brokers.
 *
 * The PC-only switch for real-money orders sent from the phone. The server
 * decides (/broker/live/tradier); this shows its answer:
 *  - A proof number the server does not have shows "—", never 0.
 *  - Enable needs the proof shown here to pass and live credentials, then a
 *    browser confirm. The server checks both again.
 *  - Turn off is never blocked, and is also offered when the state cannot be
 *    read.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { Data, Text } from '@/components/primitives';
import {
  getPhoneLiveStatus, enablePhoneLive, disablePhoneLive, PhoneLiveRefusedError,
  type PhoneLiveStatus, type PhoneLiveProof,
} from '@/lib/api';
import { formatMoney } from '@/lib/portfolioFormat';
import styles from './PhoneLiveSwitch.module.css';

const DASH = '—';
const CONFIRM_TEXT = 'Real-money orders from the phone will be possible.';

function proofPasses({ clean, mismatches, needed }: PhoneLiveProof): boolean {
  return clean !== null && clean >= needed && mismatches === 0;
}

function formatTime(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}

function reason(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

export function PhoneLiveSwitch({ onOpenRisk, reloadKey = 0 }: {
  onOpenRisk: () => void;
  /** Changes when the live credentials were saved: read the state again. */
  reloadKey?: number;
}) {
  const [status, setStatus] = useState<PhoneLiveStatus | null>(null);
  const [error, setError] = useState('');
  const [unread, setUnread] = useState(false);
  const [busy, setBusy] = useState<'check' | 'enable' | null>(null);
  const [turningOff, setTurningOff] = useState(false);
  // Only the latest request's answer is shown, so a slow read cannot undo the
  // result of a later Turn off.
  const latest = useRef(0);

  const show = useCallback((next: PhoneLiveStatus) => {
    setStatus(next);
    setUnread(false);
  }, []);

  const read = useCallback(async (check: boolean) => {
    const seq = ++latest.current;
    setError('');
    try {
      const next = await getPhoneLiveStatus(check);
      if (seq === latest.current) show(next);
    } catch (e) {
      if (seq !== latest.current) return;
      setUnread(true);
      setError(reason(e));
    }
  }, [show]);

  useEffect(() => { void read(false); }, [read, reloadKey]);

  async function checkNow() {
    setBusy('check');
    await read(true);
    setBusy(null);
  }

  async function enable() {
    if (!window.confirm(CONFIRM_TEXT)) return;
    const seq = ++latest.current;
    setBusy('enable');
    setError('');
    try {
      const next = await enablePhoneLive();
      if (seq === latest.current) show(next);
    } catch (e) {
      if (seq === latest.current) {
        setError(reason(e));
        const proof = e instanceof PhoneLiveRefusedError ? e.proof : undefined;
        if (proof) setStatus((s) => s && { ...s, proof: { ...proof, checked_at: null } });
        // Anything but a refusal may have switched it on: ask again.
        else if (!(e instanceof PhoneLiveRefusedError)) setUnread(true);
      }
    } finally {
      setBusy(null);
    }
  }

  async function turnOff() {
    setTurningOff(true);
    setError('');
    try {
      const next = await disablePhoneLive();
      latest.current += 1;
      show(next);
    } catch (e) {
      setError(`Turn off failed: ${reason(e)}`);
    } finally {
      setTurningOff(false);
    }
  }

  const proof = status?.proof;
  const caps = status?.caps;
  const showTurnOff = unread || status?.enabled === true;

  return (
    <section aria-label="Live orders from the phone" className={styles.root}>
      <Text as="p" size={14} weight={500}>Live orders from the phone</Text>
      <Text as="p" size={12} tone="secondary">
        Real-money Tradier option orders from the phone. Off until you switch it on here; the phone cannot change it.
      </Text>

      {status && !unread && (
        <div className={styles.line}>
          <Text size={12} tone={status.enabled ? 'reject' : 'secondary'}>
            {status.enabled
              ? `On${status.changed_at ? ` (since ${formatTime(status.changed_at)})` : ''}`
              : 'Off'}
          </Text>
          <Text size={12} tone={status.credentials_present ? 'secondary' : 'caution'}>
            Live credentials: {status.credentials_present ? 'present' : 'missing'}
          </Text>
        </div>
      )}

      {proof && (
        <div className={styles.line}>
          <Data size={12}>
            {`Clean paper orders: ${proof.clean ?? DASH} of ${proof.needed} · Mismatches: ${proof.mismatches ?? DASH}`}
          </Data>
          <button type="button" className={styles.btn} onClick={checkNow} disabled={busy !== null}>
            {busy === 'check' ? 'Checking…' : 'Check now'}
          </button>
          {proof.checked_at && <Text size={11} tone="dim">Checked {formatTime(proof.checked_at)}</Text>}
        </div>
      )}

      <div className={styles.line}>
        {status && !status.enabled && !unread && (
          <button
            type="button"
            className={styles.btn}
            onClick={enable}
            disabled={busy !== null || !status.credentials_present || !proofPasses(status.proof)}
          >
            Enable Tradier live for the phone
          </button>
        )}
        {showTurnOff && (
          <button type="button" className={styles.btn} onClick={turnOff} disabled={turningOff}>
            Turn off
          </button>
        )}
      </div>

      {error && <span role="alert"><Text size={12} tone="reject">{error}</Text></span>}

      {status && caps && (
        <div className={styles.line}>
          {caps.max_daily_orders === null || caps.max_daily_notional === null ? (
            <Text size={12} tone="caution">caps not set — live orders are refused</Text>
          ) : (
            <>
              <Data size={12}>{`Orders today: ${status.used_today.orders} of ${caps.max_daily_orders}`}</Data>
              <Data size={12}>
                {`Premium today: ${formatMoney(status.used_today.notional, { decimals: 2 })} of ${formatMoney(caps.max_daily_notional, { decimals: 2 })}`}
              </Data>
            </>
          )}
          <button type="button" className={styles.link} onClick={onOpenRisk}>Edit in Settings &gt; Risk</button>
        </div>
      )}
    </section>
  );
}
