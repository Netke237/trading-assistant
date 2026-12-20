import {
  chooseContract, getOrderChoice, resetOrderChoices, saveExitResult, setAction, setOrderType, setPick, usablePick,
} from '../orderChoice';
import type { OrderRef } from '../phoneOrders';
import { JOB_ID, RUN_ID, exitMethodsWire } from '../../../__mocks__/mobileScanFakes';
import type { ExitResult } from '../phoneOrders';

const REF: OrderRef = { origin: 'phone', id: JOB_ID, symbol: 'AAPL' };
const OTHER: OrderRef = { origin: 'schedule', id: RUN_ID, symbol: 'AAPL' };
const result = (over: Record<string, unknown> = {}) => exitMethodsWire(over) as unknown as ExitResult;
const PICK = { resultId: 'result-1', exitMethod: 'ladder', row: 0, stopBasis: 'stock' } as const;

beforeEach(() => { resetOrderChoices(); });

it('starts with the card contract, a limit order and no pick', () => {
  expect(getOrderChoice(REF)).toEqual({ contract: 'auto', orderType: 'LMT', action: 'order', results: {}, pick: null, confirmReject: false });
  expect(usablePick(getOrderChoice(REF))).toBeNull();
});

it('keeps one choice per card', () => {
  setOrderType(REF, 'MKT');
  setAction(REF, 'track');
  expect(getOrderChoice(REF)).toMatchObject({ orderType: 'MKT', action: 'track' });
  expect(getOrderChoice(OTHER)).toMatchObject({ orderType: 'LMT', action: 'order' });
});

it('keeps a pick that belongs to a stored result', () => {
  saveExitResult(REF, 'auto', result());
  setPick(REF, PICK);
  expect(usablePick(getOrderChoice(REF))).toEqual(PICK);
});

it('clears the results and the pick when another contract is chosen, not when the same one is', () => {
  saveExitResult(REF, 'auto', result());
  setPick(REF, PICK);
  chooseContract(REF, 'auto');
  expect(getOrderChoice(REF).pick).toEqual(PICK);
  chooseContract(REF, 2);
  expect(getOrderChoice(REF)).toMatchObject({ contract: 2, results: {}, pick: null });
});

it('drops an answer for a contract that is no longer chosen', () => {
  chooseContract(REF, 2);
  saveExitResult(REF, 'auto', result());
  expect(getOrderChoice(REF).results).toEqual({});
});

it('does not use a pick whose result has expired or was calculated again', () => {
  saveExitResult(REF, 'auto', result({ expires_at: '2026-12-02T15:00:00+00:00' }));
  setPick(REF, PICK);
  expect(usablePick(getOrderChoice(REF), Date.parse('2026-12-02T14:59:00+00:00'))).toEqual(PICK);
  expect(usablePick(getOrderChoice(REF), Date.parse('2026-12-02T15:00:01+00:00'))).toBeNull();
  saveExitResult(REF, 'auto', result({ result_id: 'result-2' }));
  expect(usablePick(getOrderChoice(REF))).toBeNull();
});
