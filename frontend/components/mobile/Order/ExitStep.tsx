'use client';

/*
 * Screen C2: the four exit methods (MOBILE-P3-PAPER-TRADE T6). Each is calculated by the
 * server when asked; nothing is preselected and nothing is calculated by itself. A pick needs
 * a calculated method (its row is optional) and says what it is judged on. Offline, nothing
 * can be calculated and nothing is queued.
 */
import { useRef, useState } from 'react';
import { Data, Text } from '@/components/primitives';
import { liveResult, saveExitResult, setPick, useOrderChoice, usablePick } from '@/lib/mobile/orderChoice';
import {
  fetchExitMethod, type ExitMethodName, type ExitResult, type OrderRef, type OrderReply, type StopBasis,
} from '@/lib/mobile/phoneOrders';
import { orderHash } from '@/lib/mobile/router';
import { METHOD_LABEL, rowDetail, rowPrice } from './orderView';
import { goTo } from './useOrderNav';
import { useOnline } from './useOnline';
import styles from './Order.module.css';

const METHODS: Array<{ name: ExitMethodName; about: string; calculate: string }> = [
  { name: 'ladder', about: 'The card’s own T1 / T2 / T3.', calculate: 'Show ladder targets' },
  { name: 'arithmetic', about: 'Targets at a multiple of the risk to the stop.', calculate: 'Compute arithmetic plan' },
  {
    name: 'monte_carlo', about: 'Simulated paths: the chance of hitting each premium target before expiry.',
    calculate: 'Run Monte Carlo estimate',
  },
  {
    name: 'barrier_race', about: 'Which comes first on each simulated path: target or stop.',
    calculate: 'Run barrier race',
  },
];

function problemText(reply: OrderReply<ExitResult>): string | null {
  switch (reply.status) {
    case 'ok': return null;
    case 'refused': return reply.detail ?? 'The server refused this.';
    case 'offline': return 'No connection. Nothing was calculated.';
    case 'unavailable': return 'The server answered in a way this app cannot read.';
  }
}

export function ExitStep({ order }: { order: OrderRef }) {
  const choice = useOrderChoice(order);
  const online = useOnline();
  const kept = usablePick(choice);
  const [view, setView] = useState<ExitMethodName | null>(kept?.exitMethod ?? null);
  const [row, setRow] = useState<number | null>(kept?.row ?? null);
  const [basis, setBasis] = useState<StopBasis>(kept?.stopBasis ?? 'stock');
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const asking = useRef(false);

  const result = view ? liveResult(choice, view) : null;
  const method = METHODS.find((m) => m.name === view);

  const calculate = async () => {
    if (asking.current || !online || view === null) return;
    asking.current = true;
    setBusy(true);
    setProblem(null);
    const contract = choice.contract;
    const reply = await fetchExitMethod(order, contract, view);
    asking.current = false;
    setBusy(false);
    if (reply.status === 'ok') {
      saveExitResult(order, contract, reply.data);
      setRow(null);
    } else {
      setProblem(problemText(reply));
    }
  };

  const use = () => {
    if (!result || view === null) return;
    setPick(order, { resultId: result.result_id, exitMethod: view, row, stopBasis: basis });
    goTo(orderHash(order));
  };

  return (
    <>
      <a className={styles.back} href={orderHash(order)}>{`‹ ${order.symbol} order`}</a>
      <Text size={14} weight={500}>Exit method</Text>
      <div className={styles.methods}>
        {METHODS.map((m) => (
          <button key={m.name} type="button" className={styles.method} aria-pressed={view === m.name}
            onClick={() => { setView(m.name); setRow(null); setProblem(null); }}>
            <Text size={13}>{METHOD_LABEL[m.name]}</Text>
            <Text size={11} tone="dim">{liveResult(choice, m.name) ? 'ready' : 'to run'}</Text>
          </button>
        ))}
      </div>
      {method === undefined && <Text size={12} tone="dim">No method chosen.</Text>}
      {method && (
        <>
          <Text size={12} tone="secondary">{method.about}</Text>
          {problem && <div role="status" className={styles.notice}><Text size={13} tone="caution">{problem}</Text></div>}
          {result === null && (
            <button type="button" className={styles.calculate} disabled={!online || busy}
              onClick={() => { void calculate(); }}>
              {busy ? 'Calculating…' : method.calculate}
            </button>
          )}
          {result && (
            <>
              {result.rows.length === 0 && <Text size={12} tone="dim">This method has no target rows.</Text>}
              {result.rows.map((r) => (
                <button key={r.row} type="button" className={styles.pick} aria-pressed={row === r.row}
                  onClick={() => setRow(row === r.row ? null : r.row)}>
                  <div className={styles.line}>
                    <Data size={13} weight={500}>{r.label}</Data>
                    <Data size={13}>{rowPrice(r)}</Data>
                  </div>
                  {rowDetail(r) !== '' && <Text size={12} tone="secondary">{rowDetail(r)}</Text>}
                </button>
              ))}
              <Text size={12} tone="dim">Judged on</Text>
              <div className={styles.bases}>
                {([['stock', 'Stock stop'], ['premium', 'Premium stop']] as const).map(([value, name]) => (
                  <button key={value} type="button" className={styles.method} aria-pressed={basis === value}
                    onClick={() => setBasis(value)}>
                    {name}
                  </button>
                ))}
              </div>
              <Text size={11} tone="dim">Recorded with the order.</Text>
            </>
          )}
        </>
      )}
      <div className={styles.actions}>
        {!online && <Text size={12} tone="caution">Offline - order controls are off</Text>}
        <button type="button" className={styles.main} disabled={!online || result === null} onClick={use}>
          {result ? 'Use this method' : 'Choose a method'}
        </button>
      </div>
    </>
  );
}
