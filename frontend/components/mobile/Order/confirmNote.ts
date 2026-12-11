/**
 * What the last confirm answered for each recommendation, in memory only (MOBILE-P3-PAPER-TRADE T7),
 * so the status screen can say why an order was not sent. The status route is the truth about an
 * order; this is only the broker's reason text from the answer the phone did get.
 */
import type { OrderConfirmed } from '@/lib/mobile/phoneOrders';

const confirmed = new Map<string, OrderConfirmed>();

export function rememberConfirmed(answer: OrderConfirmed): void {
  confirmed.set(answer.rec_id, answer);
}

export function recalledConfirmed(recId: string): OrderConfirmed | null {
  return confirmed.get(recId) ?? null;
}
