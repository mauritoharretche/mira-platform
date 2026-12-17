import { OperatorError, request, Session, clearOperatorState } from './operations-api';
import { canonical, ordersLock, readOrderPending } from './orders-coordinator';
import { uuid } from './orders-api';
import { normalizePayment, PaymentAction, PaymentPayload, PaymentReceipt, PaymentRejected, PaymentRejection, paymentsPendingKey, validPaymentReceipt, validPaymentRejection } from './payments-api';

export type PaymentPending = { version: 1; actorId: string; operationId: string; action: PaymentAction; payload: PaymentPayload; context: string; rejection?: PaymentRejection };
export function readPaymentPending() { try { return localStorage.getItem(paymentsPendingKey); } catch { return 'STORAGE_UNAVAILABLE'; } }
export function subscribePaymentPending(callback: () => void) {
  const changed = (e: StorageEvent) => { if (e.key === paymentsPendingKey || e.key === null) callback(); };
  window.addEventListener('storage', changed); window.addEventListener(paymentsPendingKey, callback);
  return () => { window.removeEventListener('storage', changed); window.removeEventListener(paymentsPendingKey, callback); };
}
export function parsePaymentPending(raw: string | null): PaymentPending | null {
  if (!raw || raw.length > 8000) return null;
  try {
    const p = JSON.parse(raw);
    if (p?.version !== 1 || typeof p.actorId !== 'string' || !/^[1-9][0-9]{0,18}$/.test(p.actorId) || !uuid(p.operationId) || !uuid(p.context)) return null;
    const value = normalizePayment(p.action, p.payload);
    if (canonical(value) !== canonical(p.payload) || p.rejection !== undefined && !validPaymentRejection(p.rejection)) return null;
    return { ...p, payload: value };
  } catch { return null; }
}
function store(pending: PaymentPending | null) {
  if (pending) localStorage.setItem(paymentsPendingKey, JSON.stringify(pending)); else localStorage.removeItem(paymentsPendingKey);
  window.dispatchEvent(new Event(paymentsPendingKey));
}
async function freshActor(actorId: string) {
  const s = await request<Session>('/auth/session');
  if (!s.authenticated || s.actor_id !== actorId) { clearOperatorState(); window.dispatchEvent(new Event('mira-session-ended')); throw new OperatorError('authentication_required'); }
}
async function locked<T>(work: () => Promise<T>) {
  if (!navigator.locks) throw new OperatorError('payment_coordination_unavailable');
  return navigator.locks.request(ordersLock, { ifAvailable: true }, async lock => { if (!lock) throw new OperatorError('payment_pending'); return work(); });
}
export async function paymentFingerprint(actorId: string, action: PaymentAction, payload: PaymentPayload) {
  const data = new TextEncoder().encode(canonical({ actor_id: actorId, action, payload }));
  return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', data)), n => n.toString(16).padStart(2, '0')).join('');
}
async function matches(p: PaymentPending, r: PaymentReceipt | PaymentRejection) {
  return r.operation_id === p.operationId && r.actor_id === p.actorId && r.action === p.action && canonical(r.request) === canonical(p.payload) && r.request_sha256 === await paymentFingerprint(p.actorId, p.action, p.payload);
}
function stillCurrent(p: PaymentPending) {
  const current = parsePaymentPending(readPaymentPending());
  if (!current || current.actorId !== p.actorId || current.operationId !== p.operationId || current.action !== p.action || current.context !== p.context || canonical(current.payload) !== canonical(p.payload)) throw new OperatorError('payment_pending_changed', undefined, true);
}
export async function writePayment(actorId: string, orderId: string, action: PaymentAction, input: unknown, send: (id: string, payload: PaymentPayload) => Promise<PaymentReceipt>, accept: (receipt: PaymentReceipt) => Promise<void> | void) {
  if (!/^[1-9][0-9]{0,18}$/.test(actorId) || !uuid(orderId)) throw new OperatorError('payment_coordination_unavailable');
  const payload = normalizePayment(action, input);
  return locked(async () => {
    await freshActor(actorId);
    if (readPaymentPending() || readOrderPending()) throw new OperatorError('payment_pending');
    const pending: PaymentPending = { version: 1, actorId, operationId: crypto.randomUUID(), action, payload, context: orderId };
    store(pending); stillCurrent(pending);
    let receipt: PaymentReceipt;
    try { receipt = await send(pending.operationId, payload); }
    catch (error) { if (error instanceof PaymentRejected && await matches(pending, error.rejection)) { stillCurrent(pending); store({ ...pending, rejection: error.rejection }); } throw error; }
    await freshActor(actorId); stillCurrent(pending);
    if (!validPaymentReceipt(receipt) || !await matches(pending, receipt)) throw new OperatorError('payment_receipt_mismatch', undefined, true);
    await accept(receipt); stillCurrent(pending); store(null); return receipt;
  });
}
export async function recoverPayment(actorId: string, lookup: (id: string) => Promise<PaymentReceipt>, accept: (receipt: PaymentReceipt) => Promise<void> | void) {
  return locked(async () => {
    await freshActor(actorId);
    const pending = parsePaymentPending(readPaymentPending());
    if (!pending || pending.actorId !== actorId) throw new OperatorError('payment_pending');
    const receipt = await lookup(pending.operationId);
    await freshActor(actorId); stillCurrent(pending);
    if (!validPaymentReceipt(receipt) || !await matches(pending, receipt)) throw new OperatorError('payment_receipt_mismatch', undefined, true);
    await accept(receipt); stillCurrent(pending); store(null); return receipt;
  });
}
export async function acknowledgePaymentRejection(actorId: string) {
  return locked(async () => {
    await freshActor(actorId);
    const pending = parsePaymentPending(readPaymentPending());
    if (!pending || pending.actorId !== actorId || !validPaymentRejection(pending.rejection) || !await matches(pending, pending.rejection)) throw new OperatorError('payment_pending');
    stillCurrent(pending); store(null);
  });
}
