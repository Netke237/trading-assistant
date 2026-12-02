'use client';

/*
 * EnrolScreen — registers this phone's passkey with a one-time code from the
 * mini PC (MOBILE-P1b B3, #761). UnlockGate shows it only while locked.
 */

import { useState } from 'react';
import { Text } from '@/components/primitives';
import { ScreenFrame } from '@/components/mobile/ScreenFrame';
import { ServerRefused, describeFailure, registerPasskey } from '@/lib/mobile/passkey';
import styles from './EnrolScreen.module.css';

export function EnrolScreen() {
  const [code, setCode] = useState('');
  const [label, setLabel] = useState('');
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (busy) return;
    if (!/^\d{6}$/.test(code.trim()) || !label.trim()) {
      setError('Enter the 6-digit code and a name for this passkey');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await registerPasskey(code.trim(), label.trim());
      setDone(true);
    } catch (failure) {
      setError(failure instanceof ServerRefused && failure.status === 400
        ? 'That code did not work'
        : describeFailure(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <ScreenFrame title="Register passkey">
      {done ? (
        <>
          <Text size={14} tone="pass">Passkey registered.</Text>
          <Text size={13} tone="secondary">
            To add the spare: on the mini PC run python -m app.cli.mobile_auth enrol again, then open this screen on
            the other device and enter the new code.
          </Text>
        </>
      ) : (
        <form className={styles.form} onSubmit={submit} noValidate>
          <label className={styles.field}>
            <Text size={12} tone="secondary">6-digit code</Text>
            <input
              className={styles.input} name="code" value={code} maxLength={8}
              inputMode="numeric" autoComplete="one-time-code"
              onChange={(e) => setCode(e.target.value)}
            />
          </label>
          <label className={styles.field}>
            <Text size={12} tone="secondary">Name for this passkey</Text>
            <input
              className={styles.input} name="label" value={label} maxLength={100}
              placeholder="Xiaomi 13T Pro" autoComplete="off"
              onChange={(e) => setLabel(e.target.value)}
            />
          </label>
          <button type="submit" className={styles.button} disabled={busy}>Register</button>
        </form>
      )}

      {error && (
        <div role="alert">
          <Text size={13} tone="reject">{error}</Text>
        </div>
      )}

      <a href="#/home" className={styles.link}>
        <Text size={13} tone="accent">Back to unlock</Text>
      </a>
    </ScreenFrame>
  );
}
