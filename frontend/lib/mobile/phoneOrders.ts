/**
 * Paper orders from the phone (MOBILE-P3-PAPER-TRADE T6). The fourth module that
 * may send a request method, after passkey.ts, scanJobs.ts and pushSubscribe.ts.
 * The order check (MOBILE-ORDER-BLOCK-REASONS) is one more GET here.
 * Everything goes through the one `fetch` in `request`, to /api/phone-orders only
 * (__tests__/mobileReadOnly.static.test.ts pins the target, the method, the paths
 * and the bodies).
 *
 * The phone sends references and choices, never a number that reaches a broker or
 * the database: which stored run and symbol (`OrderRef`), which contract of that
 * card, a quantity at or below the server's maximum, LMT or MKT, which computed
 * exit-method row, and a passkey assertion. Every price, stop, target and contract
 * name is read or computed by the server, and its answer is passed on as it is.
 *
 * Nothing is queued or retried here: a call that gets no answer says `offline`
 * and the caller decides. In particular `confirmOrder` is never repeated: a lost
 * answer means "ask the status of the rec id", not "send again".
 */
import { getApiBase } from '@/lib/apiBase';
import { reportUnauthorized } from './lockState';
import { FETCH_TIMEOUT_MS } from './mobileData';

export type OrderOrigin = 'manual' | 'phone' | 'schedule';

/** Which stored run, and which symbol of it. */
export interface OrderRef { origin: OrderOrigin; id: string; symbol: string }

/** "auto" is the card's own contract; a number is the index in the card's alternatives. */
export type ContractChoice = 'auto' | number;
export type ExitMethodName = 'ladder' | 'arithmetic' | 'monte_carlo' | 'barrier_race';
export type OrderType = 'LMT' | 'MKT';
export type OrderAction = 'order' | 'track';
export type StopBasis = 'stock' | 'premium';

type N = number | null;

export interface ExitRow {
  row: number;
  label: string;
  /** The number to show. */
  price: N;
  stock_price: N;
  option_price: N;
  estimated_option_price: N;
  days: N;
}

/** POST /exit-methods. A result expires after 15 minutes and is bound to the card and contract. */
export interface ExitResult {
  result_id: string;
  method: ExitMethodName;
  contract: string;
  expires_at: string;
  rows: ExitRow[];
}

/** What the user picked: a calculated method, optionally one of its rows, and what it is judged on. */
export interface OrderPick { resultId: string; exitMethod: ExitMethodName; row: number | null; stopBasis: StopBasis }

export interface PreviewRequest {
  ref: OrderRef;
  contract: ContractChoice;
  orderType: OrderType;
  /** null = the server's maximum. */
  quantity: number | null;
  pick: OrderPick;
  confirmReject: boolean;
  action: OrderAction;
}

export interface OrderPreview {
  draft_id: string;
  rec_id: string;
  expires_at: string;
  action: OrderAction;
  broker: string | null;
  symbol: string;
  contract: string;
  order_type: OrderType | null;
  limit_price: N;
  quantity: number;
  max_quantity: number;
  stock_stop: N;
  max_loss: N;
  scan_price: N;
  live_price: N;
  option_price: N;
  earnings: { days: N; zone: 'none' | 'yellow' | 'red'; reason: string | null; unknown: boolean };
  warnings: string[];
  pick: { method: ExitMethodName; row: number | null; stop_basis: StopBasis; rows: ExitRow[] };
  /** WebAuthn request options for the passkey assertion. */
  passkey: Record<string, unknown>;
}

/** sent | tracked | not_sent | unknown. Only `unknown` leaves a doubt: never offer a resend. */
export type ConfirmResult = 'sent' | 'tracked' | 'not_sent' | 'unknown';

export interface OrderConfirmed {
  result: ConfirmResult;
  rec_id: string;
  action: OrderAction;
  contract: string;
  quantity: number;
  order_type: OrderType | null;
  limit_price: N;
  order_id: string | null;
  reason: string | null;
}

/** working | partially_filled | filled | canceled | rejected | expired | sending | tracked | not_sent | unknown | unreadable | cancel_requested */
export type OrderStatusName = string;

export interface OrderStatus {
  rec_id: string;
  status: OrderStatusName;
  contract: string | null;
  quantity: N;
  order_type: string | null;
  limit_price: N;
  filled_quantity: N;
  avg_fill_price: N;
  /** Only after a cancel or a reconcile. */
  books?: string;
  message?: string | null;
}

export interface OrderListRow {
  rec_id: string;
  label: string;
  quantity: number;
  order_type: string;
  limit_price: N;
  created_at: string;
}

/** The order check's verdict: orderable now, needs the REJECT OK, only another contract, or not at all. */
export type CheckState = 'ready' | 'confirm' | 'contract' | 'blocked';

/** One reason in the server's words: what was refused and what the user can do. */
export interface CheckReason { code: string; message: string; fix: string }

/** GET /checks/<origin>/<id>/<SYM>: the gates the order runs, run without drafting or writing anything. */
export interface OrderCheck {
  state: CheckState;
  /** The card's own contract first; empty when ready. */
  reasons: CheckReason[];
  /** The alternatives tried and refused, in the card's order. */
  alternatives_tried: Array<{ index: number; code: string; message: string }>;
  /** State "contract" only: the place in the card's alternatives of the one that passed. */
  orderable_alternative: number | null;
  /** The passing contract needs the REJECT OK. */
  needs_ok: boolean;
  warnings: string[];
  contract: string | null;
  checked_at: string;
  /** What the review still checks. */
  later: string;
}

export type OrderReply<T> =
  | { status: 'ok'; data: T }
  /** The server answered no: its stable code (null for a session or format refusal) and plain message. */
  | { status: 'refused'; code: string | null; detail: string | null; httpStatus: number }
  /** No answer within the timeout, or none at all. */
  | { status: 'offline' }
  /** An answer that is an error without a message, or not the expected shape. */
  | { status: 'unavailable' };

/** What the server mints for a recommendation: REC-<13 digits>-<4 of A-Z0-9>. */
const REC_ID = /^REC-[0-9]{13}-[A-Z0-9]{4}$/;
/** A calculation or the broker can take a while; an order is never sent twice, so wait for it. */
const WRITE_TIMEOUT_MS = 60_000;

interface Reply { status: number; ok: boolean; body: unknown }

/** One request, bounded in time even if `fetch` never settles. Never rejects; null = no answer. */
async function request(suffix: string, write?: { body?: unknown }): Promise<Reply | null> {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timedOut = new Promise<null>((resolve) => {
    timer = setTimeout(() => {
      controller.abort();
      resolve(null);
    }, write ? WRITE_TIMEOUT_MS : FETCH_TIMEOUT_MS);
  });
  const exchange = async (): Promise<Reply | null> => {
    try {
      const response = await fetch(`${getApiBase()}/api/phone-orders${suffix}`, {
        credentials: 'include',
        cache: 'no-store',
        signal: controller.signal,
        ...(write ? {
          method: 'POST',
          ...(write.body === undefined ? {} : {
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(write.body),
          }),
        } : {}),
      });
      if (response.status === 401) reportUnauthorized();
      const body: unknown = await response.json().catch(() => null);
      return { status: response.status, ok: response.ok, body };
    } catch {
      return null;
    }
  };
  try {
    return await Promise.race([exchange(), timedOut]);
  } finally {
    clearTimeout(timer);
  }
}

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);
const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);
const isNumOrNull = (v: unknown): boolean => v === null || v === undefined || isNum(v);
const isInt = (v: unknown): v is number => isNum(v) && Number.isInteger(v);
const isText = (v: unknown): v is string => typeof v === 'string';

function answered<T>(reply: Reply | null, parse: (body: unknown) => T | null): OrderReply<T> {
  if (!reply) return { status: 'offline' };
  if (!reply.ok) {
    if (!isRecord(reply.body) || !isText(reply.body.detail)) return { status: 'unavailable' };
    return {
      status: 'refused', code: isText(reply.body.code) ? reply.body.code : null, detail: reply.body.detail,
      httpStatus: reply.status,
    };
  }
  const data = parse(reply.body);
  return data === null ? { status: 'unavailable' } : { status: 'ok', data };
}

/** Only the three keys the server takes: a stray key on the object never goes out. */
const wireRef = (ref: OrderRef) => ({ origin: ref.origin, id: ref.id, symbol: ref.symbol });

const isRow = (r: unknown): r is ExitRow => isRecord(r) && isInt(r.row) && r.row >= 0 && isText(r.label)
  && ['price', 'stock_price', 'option_price', 'estimated_option_price', 'days'].every((k) => isNumOrNull(r[k]));

const rowsOf = (v: unknown): ExitRow[] | null => (Array.isArray(v) && v.every(isRow) ? v : null);

/** Calculates one exit method for the card's contract (a POST: the server keeps the result 15 minutes). */
export async function fetchExitMethod(
  ref: OrderRef, contract: ContractChoice, exitMethod: ExitMethodName,
): Promise<OrderReply<ExitResult>> {
  const reply = await request('/exit-methods', { body: { ref: wireRef(ref), contract, method: exitMethod } });
  return answered(reply, (b) => {
    if (!isRecord(b) || !isText(b.result_id) || b.method !== exitMethod || !isText(b.contract) || !isText(b.expires_at)) {
      return null;
    }
    return rowsOf(b.rows) === null ? null : (b as unknown as ExitResult);
  });
}

const isPreview = (b: unknown): b is OrderPreview => isRecord(b) && isText(b.draft_id) && isText(b.rec_id)
  && REC_ID.test(b.rec_id) && isText(b.expires_at) && isText(b.contract) && isInt(b.quantity) && isInt(b.max_quantity)
  && isRecord(b.earnings) && Array.isArray(b.warnings) && b.warnings.every(isText) && isRecord(b.passkey)
  && isRecord(b.pick) && rowsOf(b.pick.rows) !== null
  && ['limit_price', 'stock_stop', 'max_loss', 'scan_price', 'live_price', 'option_price'].every((k) => isNumOrNull(b[k]));

/** The review: every gate, the final numbers and the passkey challenge. Nothing is saved or sent. */
export async function previewOrder(
  { ref, contract, orderType, quantity, pick, confirmReject, action }: PreviewRequest,
): Promise<OrderReply<OrderPreview>> {
  const reply = await request('/preview', {
    body: {
      ref: wireRef(ref),
      contract,
      order_type: orderType,
      quantity,
      pick: { result_id: pick.resultId, method: pick.exitMethod, row: pick.row, stop_basis: pick.stopBasis },
      confirm_reject: confirmReject,
      action,
    },
  });
  return answered(reply, (b) => (isPreview(b) ? b : null));
}

const CHECK_STATES: string[] = ['ready', 'confirm', 'contract', 'blocked'];

const isReason = (r: unknown): r is CheckReason => isRecord(r) && isText(r.code) && isText(r.message) && isText(r.fix);

const isCheck = (b: unknown): b is OrderCheck => isRecord(b) && isText(b.state) && CHECK_STATES.includes(b.state)
  && Array.isArray(b.reasons) && b.reasons.every(isReason)
  && Array.isArray(b.alternatives_tried)
  && b.alternatives_tried.every((a) => isRecord(a) && isInt(a.index) && isText(a.code) && isText(a.message))
  && (b.orderable_alternative === null || isInt(b.orderable_alternative)) && typeof b.needs_ok === 'boolean'
  && Array.isArray(b.warnings) && b.warnings.every(isText) && (b.contract === null || isText(b.contract))
  && isText(b.checked_at) && isText(b.later)
  && (b.state === 'ready' || b.reasons.length > 0)
  && (b.state === 'contract') === isInt(b.orderable_alternative);

/** Whether the card can be ordered now, and why not. A GET: nothing is drafted, saved or sent. */
export async function fetchOrderCheck(ref: OrderRef): Promise<OrderReply<OrderCheck>> {
  const reply = await request(
    `/checks/${ref.origin}/${encodeURIComponent(ref.id)}/${encodeURIComponent(ref.symbol)}`);
  return answered(reply, (b) => (isCheck(b) ? b : null));
}

const CONFIRM_RESULTS = ['sent', 'tracked', 'not_sent', 'unknown'];

/**
 * Spends the draft: the passkey assertion is checked, the row is saved and, for an order, sent.
 * Never repeat it. `offline` or `unavailable` after the request left means the outcome is not
 * known: read the status of the draft's rec id instead.
 */
export async function confirmOrder(draftId: string, assertion: unknown): Promise<OrderReply<OrderConfirmed>> {
  const reply = await request('/confirm', { body: { draft_id: draftId, assertion } });
  return answered(reply, (b) => (
    isRecord(b) && isText(b.result) && CONFIRM_RESULTS.includes(b.result) && isText(b.rec_id) && isInt(b.quantity)
      ? (b as unknown as OrderConfirmed) : null));
}

const isStatus = (b: unknown): b is OrderStatus => isRecord(b) && isText(b.rec_id) && isText(b.status);

export async function fetchOrderStatus(recId: string): Promise<OrderReply<OrderStatus>> {
  if (!REC_ID.test(recId)) return { status: 'unavailable' };
  return answered(await request(`/${recId}`), (b) => (isStatus(b) ? b : null));
}

const isListRow = (r: unknown): r is OrderListRow => isRecord(r) && isText(r.rec_id) && isText(r.label)
  && isInt(r.quantity) && isText(r.order_type) && isNumOrNull(r.limit_price) && isText(r.created_at);

/** The phone's orders of the last 7 days, newest first. */
export async function fetchOrders(): Promise<OrderReply<OrderListRow[]>> {
  return answered(await request(''), (b) => (
    isRecord(b) && Array.isArray(b.orders) && b.orders.every(isListRow) ? b.orders : null));
}

/** Asks the broker to cancel an unfilled order (no passkey: it only removes risk). */
export async function cancelOrder(recId: string): Promise<OrderReply<OrderStatus>> {
  if (!REC_ID.test(recId)) return { status: 'unavailable' };
  return answered(await request(`/${recId}/cancel`, {}), (b) => (isStatus(b) ? b : null));
}

/** Re-reads the order and applies the books (the Portfolio row), for an order that ended unfilled. */
export async function reconcileOrder(recId: string): Promise<OrderReply<OrderStatus>> {
  if (!REC_ID.test(recId)) return { status: 'unavailable' };
  return answered(await request(`/${recId}/reconcile`, {}), (b) => (isStatus(b) ? b : null));
}
