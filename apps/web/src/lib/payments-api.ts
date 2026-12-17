import { OperatorError, request, validMeasurementTimestamp, validNonnegativeInteger, validPositiveInteger } from './operations-api';
import { uuid } from './orders-api';

export const paymentActions = ['intent', 'attempt', 'refund', 'dispatch', 'recover', 'notify', 'advance', 'reconcile'] as const;
export type PaymentAction = typeof paymentActions[number];
export type PaymentPayload = Record<string, string>;
export const paymentScenarios = ['APPROVE', 'REJECT', 'PENDING', 'LOST', 'INTERRUPTED'] as const;
export const paymentsPendingKey = 'mira-pay01-pending-v1';
const states = ['QUEUED', 'DISPATCHING', 'UNKNOWN', 'PENDING', 'CAPTURED', 'REFUNDED', 'REJECTED'];
const record = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);
const id = (v: unknown): v is string => uuid(v) && v === v.toLowerCase();
const actor = (v: unknown): v is string => typeof v === 'string' && validPositiveInteger(v);
const amount = (v: unknown): v is string => typeof v === 'string' && /^(0|[1-9][0-9]{0,11})\.[0-9]{2}$/.test(v);
const cents = (v: string) => BigInt(v.replace('.', ''));
const hash = (v: unknown): v is string => typeof v === 'string' && /^[a-f0-9]{64}$/.test(v);
const shapes: Record<PaymentAction, string[]> = {
  intent: ['order_id', 'expected_version'], attempt: ['intent_id', 'scenario'],
  refund: ['intent_id', 'amount_ars', 'reason', 'scenario'], dispatch: ['command_id'], recover: ['command_id'],
  notify: ['command_id', 'event_id', 'revision'], advance: ['command_id', 'state'], reconcile: ['intent_id'],
};

export function normalizePayment(action: PaymentAction, value: unknown): PaymentPayload {
  if (!paymentActions.includes(action) || !record(value) || Object.keys(value).length !== shapes[action].length || shapes[action].some(k => typeof value[k] !== 'string')) throw new OperatorError('payment_invalid_input');
  const result = value as PaymentPayload;
  for (const [key, v] of Object.entries(result)) {
    if (key.endsWith('_id') && !id(v) || ['expected_version', 'revision'].includes(key) && !validPositiveInteger(v)
      || key === 'scenario' && !paymentScenarios.includes(v as typeof paymentScenarios[number])
      || key === 'amount_ars' && (!amount(v) || cents(v) <= 0n)
      || key === 'reason' && (!v || v !== v.trim() || v.length > 255 || /\p{C}/u.test(v))
      || key === 'state' && !['CAPTURED', 'REJECTED'].includes(v)) throw new OperatorError('payment_invalid_input');
  }
  return { ...result };
}

export type PaymentCommand = { id: string; kind: 'CHARGE' | 'REFUND'; amount_ars: string; state: string; revision: string; scenario: string };
export type Payment = {
  id: string; order_id: string; actor_id: string; amount_ars: string; currency: 'ARS'; provenance: 'SIMULATOR';
  captured_ars: string; refunded_ars: string; refund_held_ars: string; order_eligible: boolean; order_version: string;
  funding: null | { intent_id: string; state: 'PENDING' | 'COVERED' | 'BLOCKED' | 'EXCEPTION'; secured_ars: string };
  commands: PaymentCommand[]; history: { id: string; actor_id: string; action: string; occurred_at: string; details: Record<string, unknown> }[];
  reconciliations: { id: string; sha256: string; snapshot: { matched: boolean; provenance: 'SIMULATOR'; settlement: 'NOT_OBSERVED'; fees: 'NOT_OBSERVED' } }[];
  notice: string;
};
export type PaymentReceipt = { operation_id: string; actor_id: string; action: PaymentAction; request_sha256: string; request: PaymentPayload; command_outcome: 'ACCEPTED'; result: { intent_id: string; command_id: string | null; provenance: 'SIMULATOR'; financial_result: 'NOT_ESTABLISHED_BY_ACCEPTANCE' } };
export type PaymentRejection = Omit<PaymentReceipt, 'command_outcome' | 'result'> & { status: 'REJECTED' };

export function validPayment(value: unknown): value is Payment {
  if (!record(value) || !id(value.id) || !id(value.order_id) || !actor(value.actor_id) || value.currency !== 'ARS' || value.provenance !== 'SIMULATOR'
    || !amount(value.amount_ars) || cents(value.amount_ars) <= 0n || !amount(value.captured_ars) || !amount(value.refunded_ars) || !amount(value.refund_held_ars)
    || cents(value.refunded_ars) + cents(value.refund_held_ars) > cents(value.captured_ars) || cents(value.captured_ars) > cents(value.amount_ars)
    || typeof value.order_eligible !== 'boolean' || !actor(value.order_version) || typeof value.notice !== 'string' || value.notice.length > 1000) return false;
  const commands = value.commands;
  if (!Array.isArray(commands) || commands.length > 100 || !commands.every(c => record(c) && id(c.id) && ['CHARGE', 'REFUND'].includes(String(c.kind)) && amount(c.amount_ars) && cents(c.amount_ars) > 0n && states.includes(String(c.state)) && typeof c.revision === 'string' && validNonnegativeInteger(c.revision) && paymentScenarios.includes(c.scenario as typeof paymentScenarios[number]) && !(c.kind === 'CHARGE' && c.state === 'REFUNDED') && !(c.kind === 'REFUND' && c.state === 'CAPTURED')) || new Set(commands.map(c => c.id)).size !== commands.length) return false;
  const sum = (kind: string, selected: (state: string) => boolean) => commands.filter(c => c.kind === kind && selected(c.state)).reduce((n, c) => n + cents(c.amount_ars), 0n);
  if (sum('CHARGE', s => s === 'CAPTURED') !== cents(value.captured_ars) || sum('REFUND', s => s === 'REFUNDED') !== cents(value.refunded_ars) || sum('REFUND', s => !['REJECTED', 'REFUNDED'].includes(s)) !== cents(value.refund_held_ars)) return false;
  const funding = value.funding;
  if (!record(funding) || funding.intent_id !== value.id || !['PENDING', 'COVERED', 'BLOCKED', 'EXCEPTION'].includes(String(funding.state)) || !amount(funding.secured_ars)
    || cents(funding.secured_ars) !== cents(value.captured_ars) - cents(value.refunded_ars) - cents(value.refund_held_ars)
    || funding.state === 'COVERED' && funding.secured_ars !== value.amount_ars) return false;
  return Array.isArray(value.history) && value.history.length <= 50 && value.history.every(e => record(e) && id(e.id) && e.actor_id === value.actor_id && typeof e.action === 'string' && validMeasurementTimestamp(e.occurred_at) && record(e.details))
    && Array.isArray(value.reconciliations) && value.reconciliations.length <= 10 && value.reconciliations.every(r => record(r) && id(r.id) && hash(r.sha256) && record(r.snapshot) && typeof r.snapshot.matched === 'boolean' && r.snapshot.provenance === 'SIMULATOR' && r.snapshot.settlement === 'NOT_OBSERVED' && r.snapshot.fees === 'NOT_OBSERVED');
}

function validBound(value: unknown): value is PaymentRejection | PaymentReceipt {
  if (!record(value) || !id(value.operation_id) || !actor(value.actor_id) || !paymentActions.includes(value.action as PaymentAction) || !hash(value.request_sha256)) return false;
  try { normalizePayment(value.action as PaymentAction, value.request); return true; } catch { return false; }
}
export function validPaymentRejection(value: unknown): value is PaymentRejection { return validBound(value) && Object.keys(value).length === 6 && 'status' in value && value.status === 'REJECTED'; }
export function validPaymentReceipt(value: unknown): value is PaymentReceipt {
  if (!validBound(value) || Object.keys(value).length !== 7 || !('command_outcome' in value) || value.command_outcome !== 'ACCEPTED') return false;
  const result = value.result;
  const noCommand = value.action === 'intent' || value.action === 'reconcile';
  return record(result) && id(result.intent_id) && (noCommand ? result.command_id === null : id(result.command_id))
    && (!value.request.intent_id || result.intent_id === value.request.intent_id) && (!value.request.command_id || result.command_id === value.request.command_id)
    && result.provenance === 'SIMULATOR' && result.financial_result === 'NOT_ESTABLISHED_BY_ACCEPTANCE';
}
export class PaymentRejected extends OperatorError { constructor(public rejection: PaymentRejection) { super('payment_conflict'); } }
export async function sendPayment(action: PaymentAction, operationId: string, value: PaymentPayload) {
  const normalized = normalizePayment(action, value);
  const { csrf_token } = await request<{ csrf_token: string }>('/auth/csrf');
  let rejection: unknown;
  const fetcher: typeof fetch = async (...args) => { const response = await fetch(...args); if (response.status === 409) { try { rejection = (await response.clone().json()).rejection; } catch { /* request still validates and classifies the response. */ } } return response; };
  let result: unknown;
  try { result = await request('/payments/commands', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf_token }, body: JSON.stringify({ action, operation_id: operationId, payload: normalized }) }, fetcher); }
  catch (error) { if (error instanceof OperatorError && !error.uncertain && validPaymentRejection(rejection)) throw new PaymentRejected(rejection); throw error; }
  if (!validPaymentReceipt(result)) throw new OperatorError('invalid_response', undefined, true);
  return result;
}
export async function getPayment(orderId: string): Promise<Payment | null> {
  const response = await request<unknown>(`/payments/orders/${orderId}`);
  if (!record(response) || !(response.intent === null || validPayment(response.intent) && response.intent.order_id === orderId)) throw new OperatorError('invalid_response');
  return response.intent;
}
export async function lookupPayment(id: string) { const value = await request<unknown>(`/payments/operations/${id}`); if (!validPaymentReceipt(value)) throw new OperatorError('invalid_response'); return value; }
export function paymentMessage(error: unknown) {
  if (error instanceof PaymentRejected) return 'Conflicto rechazado por el servidor. Conservamos el borrador; revisá explícitamente antes de editar.';
  if (error instanceof OperatorError && error.code === 'payment_not_found') return 'Operación no observada o no autorizada. Su ausencia no demuestra que falló: no reenviar.';
  return 'No pudimos verificar la operación de pago simulado. Conservamos cualquier identidad pendiente: consultá su recibo sin reenviar. Revisá sesión y permisos.';
}
