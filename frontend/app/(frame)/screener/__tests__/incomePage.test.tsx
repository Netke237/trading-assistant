/**
 * INCOME-SCAN-JOB (#971): the Income page runs the scan as a background job, and a result is
 * shown only under the Mode and Beginner settings it was run with (plan audit round 1, G1).
 */
import { act, fireEvent, render, screen } from '@testing-library/react';
import type { IncomeScanResult } from '@/lib/incomeScan';

const runIncomeScan = jest.fn();
jest.mock('@/lib/incomeScan', () => ({
  ...jest.requireActual('@/lib/incomeScan'),
  runIncomeScan: (...args: unknown[]) => runIncomeScan(...args),
}));

import IncomeScanPage from '../step-1-income/page';

function result(mode: string, beginner = false): IncomeScanResult {
  return {
    mode, beginner_only: beginner, label: 'Unvalidated', nothing_sent_text: 'Nothing is sent anywhere.',
    market_safety: { verdict: 'safe', reasons: [] },
    candidates: [{ symbol: 'ZZZQ', qualification: 'beginner_etf' }],
    paused: [], waiting: [], dropped: [], unverified_ripster_clouds: [], config_warnings: [],
  } as unknown as IncomeScanResult;
}

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

const run = () => fireEvent.click(screen.getByRole('button', { name: /Run Income Scan|Scanning/ }));
const modeSelect = () => screen.getByLabelText('Mode') as HTMLSelectElement;
const beginnerBox = () => screen.getByRole('checkbox') as HTMLInputElement;

beforeEach(() => runIncomeScan.mockReset());

test('while scanning: background line shown, Mode and Beginner disabled', async () => {
  const d = deferred<IncomeScanResult>();
  runIncomeScan.mockReturnValue(d.promise);
  render(<IncomeScanPage />);
  run();
  expect(screen.getByText('The scan runs in the background and can take a minute.')).toBeInTheDocument();
  expect(modeSelect().disabled).toBe(true);
  expect(beginnerBox().disabled).toBe(true);
  await act(async () => { d.resolve(result('monthly_churn')); });
  expect(modeSelect().disabled).toBe(false);
  expect(beginnerBox().disabled).toBe(false);
  expect(screen.queryByText('The scan runs in the background and can take a minute.')).toBeNull();
  expect(screen.getByText('ZZZQ')).toBeInTheDocument();
  expect(runIncomeScan.mock.calls[0][0]).toBe('monthly_churn');
  expect(runIncomeScan.mock.calls[0][1]).toBeInstanceOf(AbortSignal);
  expect(runIncomeScan.mock.calls[0][2]).toBe(false);
});

test('a result for another mode than the one selected is not shown', async () => {
  runIncomeScan.mockResolvedValue(result('low_risk_weekly'));
  render(<IncomeScanPage />);
  await act(async () => { run(); });
  expect(modeSelect().value).toBe('monthly_churn');
  expect(screen.queryByText('ZZZQ')).toBeNull();
});

test('a result for another Beginner setting than the one ticked is not shown', async () => {
  runIncomeScan.mockResolvedValue(result('monthly_churn', true));
  render(<IncomeScanPage />);
  await act(async () => { run(); });
  expect(screen.queryByText('ZZZQ')).toBeNull();
});

test('changing Mode or Beginner after a result clears it', async () => {
  runIncomeScan.mockResolvedValue(result('monthly_churn'));
  render(<IncomeScanPage />);
  await act(async () => { run(); });
  expect(screen.getByText('ZZZQ')).toBeInTheDocument();
  fireEvent.change(modeSelect(), { target: { value: 'low_risk_weekly' } });
  expect(screen.queryByText('ZZZQ')).toBeNull();
  fireEvent.change(modeSelect(), { target: { value: 'monthly_churn' } });
  expect(screen.queryByText('ZZZQ')).toBeNull();   // cleared, not merely hidden

  await act(async () => { run(); });
  expect(screen.getByText('ZZZQ')).toBeInTheDocument();
  fireEvent.click(beginnerBox());
  fireEvent.click(beginnerBox());
  expect(screen.queryByText('ZZZQ')).toBeNull();
});

test('unmounting aborts the scan and sets no error', async () => {
  let signal: AbortSignal | undefined;
  runIncomeScan.mockImplementation((_m: string, s: AbortSignal) => {
    signal = s;
    return new Promise((_res, rej) => s.addEventListener('abort', () => rej(new DOMException('Aborted', 'AbortError'))));
  });
  const errSpy = jest.spyOn(console, 'error').mockImplementation(() => {});
  const { unmount } = render(<IncomeScanPage />);
  run();
  unmount();
  await act(async () => { await Promise.resolve(); });
  expect(signal?.aborted).toBe(true);
  expect(errSpy).not.toHaveBeenCalled();
  errSpy.mockRestore();
});

test('an abort error is not shown as an error', async () => {
  runIncomeScan.mockRejectedValue(new DOMException('Aborted', 'AbortError'));
  render(<IncomeScanPage />);
  await act(async () => { run(); });
  expect(screen.queryByRole('alert')).toBeNull();
});
