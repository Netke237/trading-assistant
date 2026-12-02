'use client';

/*
 * UnlockGate — nothing of the phone app shows until it is unlocked
 * (MOBILE-P1b B3, #761). The states and their rules are in
 * lib/mobile/lockState.ts.
 */

import { useEffect, useState } from 'react';
import { Title, Text } from '@/components/primitives';
import { hasOfflinePasskey } from '@/lib/mobile/passkey';
import {
  recheckWhileOffline, startSessionCheck, unlock, unlockOffline, useLockState,
} from '@/lib/mobile/lockState';
import styles from './UnlockGate.module.css';

const RECHECK_MS = 30_000;

/** While unlocked offline, look for the server again. */
function useRecheck(offline: boolean) {
  useEffect(() => {
    if (!offline) return;
    const recheck = () => {
      if (document.visibilityState !== 'hidden') void recheckWhileOffline();
    };
    const timer = setInterval(recheck, RECHECK_MS);
    window.addEventListener('online', recheck);
    document.addEventListener('visibilitychange', recheck);
    return () => {
      clearInterval(timer);
      window.removeEventListener('online', recheck);
      document.removeEventListener('visibilitychange', recheck);
    };
  }, [offline]);
}

interface Props {
  /** The registration screen, when the address asks for it; shown only while locked. */
  enrol: React.ReactNode;
  children: React.ReactNode;
}

export function UnlockGate({ enrol, children }: Props) {
  const state = useLockState();
  const [busy, setBusy] = useState(false);
  const offline = state.status === 'unlocked' && state.mode === 'offline';

  useEffect(() => { void startSessionCheck(); }, []);
  useRecheck(offline);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    try {
      await action();
    } finally {
      setBusy(false);
    }
  }

  if (state.status === 'unlocked') {
    return (
      <>
        {offline && (
          <div role="status" className={styles.banner}>
            <Text size={12} tone="caution">Offline — unlocked on this phone only</Text>
          </div>
        )}
        {children}
      </>
    );
  }

  if (state.status === 'checking') {
    return (
      <main className={styles.screen}>
        <Text size={13} tone="secondary">Checking access…</Text>
      </main>
    );
  }

  if (enrol) return <main className={styles.screen}>{enrol}</main>;

  const canUnlockOffline = !state.reachable && hasOfflinePasskey();

  return (
    <main className={styles.screen}>
      <Title as="h1" size={20}>Locked</Title>

      {state.reachable ? (
        <>
          <button type="button" className={styles.button} disabled={busy} onClick={() => run(unlock)}>
            Unlock
          </button>
          <a href="#/enrol" className={styles.link}>
            <Text size={13} tone="accent">Register this phone</Text>
          </a>
        </>
      ) : (
        <>
          <Text size={13} tone="secondary">Cannot reach the server.</Text>
          {canUnlockOffline ? (
            <button type="button" className={styles.button} disabled={busy} onClick={() => run(unlockOffline)}>
              Unlock offline
            </button>
          ) : (
            <Text size={13} tone="secondary">
              Offline unlock needs a passkey that has already been used on this phone. Connect the VPN and try again.
            </Text>
          )}
          <button type="button" className={styles.secondary} disabled={busy} onClick={() => run(startSessionCheck)}>
            Try again
          </button>
        </>
      )}

      {state.notice && (
        <div role="alert">
          <Text size={13} tone="reject">{state.notice}</Text>
        </div>
      )}
    </main>
  );
}
