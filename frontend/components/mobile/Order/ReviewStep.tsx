'use client';

/*
 * Screen D: the review of one paper order (MOBILE-P3-PAPER-TRADE T7). The server re-checks every gate
 * and prices the order (`previewOrder`); this screen prints its answer as it is and works out no money
 * value. The quantity can only go down, one at a time, and every change is checked again by the server.
 *
 * "Confirm with fingerprint" runs the passkey check for this one draft and posts it ONCE. A draft is
 * spent by a confirm request whatever the answer, so it is never sent twice: a refusal means "check
 * again" (a new draft), and a lost answer means "ask the status of the order", never "send again".
 * Offline, every control is off and nothing is queued.
 */
import { useEffect, useRef, useState } from 'react';
import { Data, Text } from '@/components/primitives';
import { getOrderChoice, setPick, useOrderChoice, usablePick } from '@/lib/mobile/orderChoice';
import { getStepUpAssertion, PasskeyUnsupported } from '@/lib/mobile/passkey';
import {
  confirmOrder, previewOrder, type OrderPreview, type OrderRef,
} from '@/lib/mobile/phoneOrders';
import { orderHash, orderResultsHash, orderStatusHash } from '@/lib/mobile/router';
import { rememberConfirmed } from './confirmNote';
import { METHOD_LABEL, money, pipeLabel, rowPrice } from './orderView';
import { goTo } from './useOrderNav';
import { useOnline } from './useOnline';
import styles from './Order.module.css';

type View =
  | { kind: 'idle' }
  | { kind: 'loading' }
  | { kind: 'ready'; preview: OrderPreview }
  | { kind: 'refused'; text: string }
  | { kind: 'problem'; text: string }
  | { kind: 'tracked' };

const TRACKED_TEXT = 'Tracked in Portfolio. No order was sent.';
const REJECT_CODE = 'reject_unconfirmed';

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className={styles.line}>
      <Text size={12} tone="dim">{label}</Text>
      <Data size={13} weight={500}>{value}</Data>
    </div>
  );
}

function passkeyProblem(error: unknown): string {
  if (error instanceof PasskeyUnsupported) return 'This browser cannot check a passkey. Nothing was sent.';
  if (error instanceof DOMException && (error.name === 'NotAllowedError' || error.name === 'AbortError')) {
    return 'The fingerprint check was cancelled. Nothing was sent.';
  }
  return 'The fingerprint check failed. Nothing was sent.';
}

function earningsLine(p: OrderPreview): { text: string; tone: 'dim' | 'caution' | 'reject' } {
  const { earnings } = p;
  if (earnings.unknown) return { text: 'Earnings date unknown', tone: 'caution' };
  const text = earnings.reason ?? (earnings.days === null ? 'No earnings flag' : `Earnings in ${earnings.days}d`);
  return { text, tone: earnings.zone === 'red' ? 'reject' : earnings.zone === 'yellow' ? 'caution' : 'dim' };
}

function Details({ preview, busy, online, onFewer }: {
  preview: OrderPreview; busy: boolean; online: boolean; onFewer: () => void;
}) {
  const order = preview.action === 'order';
  const pick = preview.pick;
  const row = pick.row === null ? undefined : pick.rows.find((r) => r.row === pick.row);
  const earnings = earningsLine(preview);
  return (
    <>
      <Text size={12} tone="pass">Re-checked just now</Text>
      <div className={styles.box}>
        {order && <Row label="Broker" value="Tradier paper" />}
        <Row label="Contract" value={pipeLabel(preview.contract)} />
        {order && <Row label="Action" value="Buy to open" />}
        {order && <Row label="Order" value={preview.order_type === 'MKT' ? 'Market' : 'Limit'} />}
        {order && preview.order_type !== 'MKT' && <Row label="Limit price" value={money(preview.limit_price)} />}
        <Row label="Quantity" value={String(preview.quantity)} />
        <div className={styles.line}>
          <Text size={12} tone="dim">{`Up to ${preview.max_quantity} contracts`}</Text>
          <button type="button" className={styles.choice} disabled={!online || busy || preview.quantity <= 1}
            aria-label="One fewer contract" onClick={onFewer}>
            − 1
          </button>
        </div>
        <Row label="Stock stop" value={money(preview.stock_stop)} />
        <Row label="Max loss" value={money(preview.max_loss)} />
        <Row label="Option price now" value={money(preview.option_price)} />
        <Row label="Stock now" value={`${money(preview.live_price)} (scan ${money(preview.scan_price)})`} />
      </div>
      <div className={styles.box}>
        <Text size={13}>
          {`Exit: ${METHOD_LABEL[pick.method]}${row ? ` · ${row.label} ${rowPrice(row)}` : ''}`}
        </Text>
        <Text size={12} tone="secondary">{`Judged on the ${pick.stop_basis === 'premium' ? 'premium' : 'stock'} stop`}</Text>
      </div>
      <Text size={12} tone={earnings.tone}>{earnings.text}</Text>
      {preview.warnings.map((w) => <Text key={w} size={12} tone="caution">{w}</Text>)}
      {order
        ? <Text size={12} tone="secondary">No stop-loss order is sent to the broker. The stop is an alert only.</Text>
        : <Text size={12} tone="secondary">No order is sent. This is tracked in Portfolio only.</Text>}
    </>
  );
}

export function ReviewStep({ order }: { order: OrderRef }) {
  const choice = useOrderChoice(order);
  const online = useOnline();
  const hasPick = usablePick(choice) !== null;
  const [view, setView] = useState<View>({ kind: 'idle' });
  const [note, setNote] = useState<string | null>(null);
  const [needsReject, setNeedsReject] = useState(false);
  // The REJECT OK given on this card's Paper order box, read once: the first preview sends it.
  const [carriedReject] = useState(() => getOrderChoice(order).confirmReject);
  const [confirmReject, setConfirmReject] = useState(carriedReject);
  const [expired, setExpired] = useState(false);
  const [busy, setBusy] = useState(false);
  const inputs = useRef<{ quantity: number | null; reject: boolean }>({ quantity: null, reject: false });
  const latest = useRef(0);
  const mounted = useRef(true);
  const sent = useRef(false);
  const spent = useRef(new Set<string>());

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; latest.current += 1; };
  }, []);

  const check = async (quantity: number | null, reject: boolean) => {
    const current = getOrderChoice(order);
    const pick = usablePick(current);
    if (pick === null) return;
    inputs.current = { quantity, reject };
    const mine = ++latest.current;
    setView({ kind: 'loading' });
    setExpired(false);
    const reply = await previewOrder({
      ref: order, contract: current.contract, orderType: current.orderType, quantity, pick, confirmReject: reject,
      action: current.action,
    });
    if (mine !== latest.current || !mounted.current) return;
    sent.current = false;
    setBusy(false);
    switch (reply.status) {
      case 'ok': setView({ kind: 'ready', preview: reply.data }); break;
      case 'refused':
        if (reply.code === REJECT_CODE) setNeedsReject(true);
        setView({ kind: 'refused', text: reply.detail ?? 'The server refused this order.' });
        break;
      case 'offline': setView({ kind: 'problem', text: 'No connection. Nothing was checked.' }); break;
      case 'unavailable': setView({ kind: 'problem', text: 'The server answered in a way this app cannot read.' }); break;
    }
  };

  // The first check, as soon as there is a connection.
  useEffect(() => {
    if (online && hasPick && view.kind === 'idle') void check(null, carriedReject);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [online, hasPick, view.kind]);

  // A check is good until the server says it expires.
  const expiresAt = view.kind === 'ready' ? Date.parse(view.preview.expires_at) : null;
  useEffect(() => {
    if (expiresAt === null || Number.isNaN(expiresAt)) return undefined;
    const wait = expiresAt - Date.now();
    if (wait <= 0) { setExpired(true); return undefined; }
    // A timer longer than 2^31 ms fires at once, so a far expiry is re-read when the timer fires.
    const timer = setTimeout(() => setExpired(Date.now() >= expiresAt), Math.min(wait, 2 ** 31 - 1));
    return () => clearTimeout(timer);
  }, [expiresAt]);

  const recheck = (quantity: number | null, reject: boolean) => {
    setNote(null);
    void check(quantity, reject);
  };

  const confirm = async () => {
    if (view.kind !== 'ready' || expired || !online || sent.current) return;
    const { preview } = view;
    if (spent.current.has(preview.draft_id)) return;
    sent.current = true;
    setBusy(true);
    setNote(null);
    let assertion: unknown;
    try {
      assertion = await getStepUpAssertion(preview.passkey);
    } catch (error) {
      sent.current = false;
      setBusy(false);
      setNote(passkeyProblem(error));
      return;
    }
    // From here the draft is spent, whatever happens: it is never sent again.
    spent.current.add(preview.draft_id);
    const reply = await confirmOrder(preview.draft_id, assertion);
    if (reply.status === 'refused' && reply.httpStatus < 500) {
      if (!mounted.current) return;
      setNote(`${reply.detail ?? 'The order was refused.'} Nothing was sent.`);
      void check(inputs.current.quantity, inputs.current.reject);
      return;
    }
    if (reply.status === 'ok') rememberConfirmed(reply.data);
    // An order that may be out (sent, unknown, or an answer that never came) is not offered again.
    setPick(order, null);
    if (reply.status === 'ok' && reply.data.result === 'tracked') {
      if (mounted.current) { setBusy(false); setView({ kind: 'tracked' }); }
      return;
    }
    const recId = reply.status === 'ok' ? reply.data.rec_id : preview.rec_id;
    if (mounted.current) goTo(orderStatusHash(recId));
  };

  const back = <a className={styles.back} href={orderHash(order)}>‹ Back</a>;
  if (!hasPick && view.kind !== 'tracked') {
    return (
      <>
        {back}
        <div role="status" className={styles.notice}>
          <Text size={13} tone="caution">Choose an exit method first</Text>
        </div>
      </>
    );
  }
  if (view.kind === 'tracked') {
    return (
      <>
        <div role="status" className={styles.notice}><Text size={13} tone="pass">{TRACKED_TEXT}</Text></div>
        <div className={styles.actions}>
          <button type="button" className={styles.main} onClick={() => goTo(orderResultsHash(order))}>Done</button>
        </div>
      </>
    );
  }

  const ready = view.kind === 'ready' ? view.preview : null;
  const canAgain = view.kind === 'problem' || expired;
  return (
    <>
      {back}
      {!online && <Text size={12} tone="caution">Offline - order controls are off</Text>}
      {view.kind === 'loading' && <Text size={13} tone="dim">Checking…</Text>}
      {note && <div role="alert" className={styles.notice}><Text size={13} tone="caution">{note}</Text></div>}
      {(view.kind === 'refused' || view.kind === 'problem') && (
        <div role="alert" className={styles.notice}><Text size={13} tone="caution">{view.text}</Text></div>
      )}
      {needsReject && (
        <label className={styles.toggle}>
          <input type="checkbox" checked={confirmReject} disabled={!online || busy}
            onChange={(e) => { setConfirmReject(e.target.checked); recheck(inputs.current.quantity, e.target.checked); }} />
          <Text size={13}>The scan rated this REJECT. I want to order it anyway.</Text>
        </label>
      )}
      {ready && (
        <Details preview={ready} busy={busy} online={online}
          onFewer={() => recheck(ready.quantity - 1, inputs.current.reject)} />
      )}
      {expired && <Text size={12} tone="caution">This check has expired. Check again before you confirm.</Text>}
      <div className={styles.actions}>
        {canAgain && (
          <button type="button" className={styles.secondary} disabled={!online || busy}
            onClick={() => recheck(inputs.current.quantity, inputs.current.reject)}>
            Check again
          </button>
        )}
        {ready && (
          <button type="button" className={styles.main} disabled={!online || busy || expired} onClick={() => { void confirm(); }}>
            Confirm with fingerprint
          </button>
        )}
      </div>
    </>
  );
}
