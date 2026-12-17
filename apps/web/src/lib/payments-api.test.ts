import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { OperatorError } from './operations-api';
import { normalizePayment, Payment, PaymentPayload, PaymentReceipt, PaymentRejected, paymentsPendingKey, sendPayment, getPayment, validPayment } from './payments-api';
import { acknowledgePaymentRejection, parsePaymentPending, paymentFingerprint, readPaymentPending, recoverPayment, writePayment } from './payments-coordinator';
import { ordersPendingKey, writeOrder } from './orders-coordinator';

const id = '10000000-0000-4000-8000-000000000001';
const second = '20000000-0000-4000-8000-000000000002';
const value: PaymentPayload = { intent_id: id, scenario: 'APPROVE' };
const payment: Payment = { id, order_id: id, actor_id: '1', amount_ars: '100.00', currency: 'ARS', provenance: 'SIMULATOR', captured_ars: '100.00', refunded_ars: '0.00', refund_held_ars: '0.00', order_eligible: true, order_version: '2', funding: { intent_id: id, state: 'COVERED', secured_ars: '100.00' }, commands: [{ id: second, kind: 'CHARGE', amount_ars: '100.00', state: 'CAPTURED', revision: '1', scenario: 'APPROVE' }], history: [], reconciliations: [], notice: 'Fictional simulation only' };

describe('Payments exact untrusted contracts', () => {
  it('rejects noncanonical amounts, invalid identities and extra payload keys', () => {
    for (const amount of ['0.00', '1', '1.001', '01.00', 'NaN', '1000000000000.00']) expect(() => normalizePayment('refund', { intent_id: id, amount_ars: amount, reason: 'Fictional', scenario: 'APPROVE' })).toThrow();
    expect(() => normalizePayment('attempt', { ...value, amount_ars: '1.00' })).toThrow();
    expect(() => normalizePayment('intent', { order_id: id, expected_version: '0' })).toThrow();
    expect(() => normalizePayment('refund', { intent_id: id, amount_ars: '1.00', reason: 'Fictional\n', scenario: 'APPROVE' })).toThrow();
    expect(normalizePayment('attempt', value)).toEqual(value);
  });
  it('checks exact conservation, command identity and actual simulator provenance', () => {
    expect(validPayment(payment)).toBe(true);
    expect(validPayment({ ...payment, captured_ars: '100.01' })).toBe(false);
    expect(validPayment({ ...payment, refund_held_ars: '101.00' })).toBe(false);
    expect(validPayment({ ...payment, provenance: 'PROVIDER_VERIFIED' })).toBe(false);
    expect(validPayment({ ...payment, funding: null })).toBe(false);
    expect(validPayment({ ...payment, funding: { ...payment.funding, secured_ars: '99.00' } })).toBe(false);
    expect(validPayment({ ...payment, commands: [...payment.commands, ...payment.commands] })).toBe(false);
    expect(validPayment({ ...payment, commands: [{ ...payment.commands[0], state: 'REFUNDED' }] })).toBe(false);
    expect(validPayment({ ...payment, history: [{ id, actor_id: '1', action: 'evidence.applied', occurred_at: '2026-02-30T12:00:00Z', details: {} }] })).toBe(false);
  });
  it('marks malformed accepted writes uncertain and malformed reads recoverable', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string) => new Response(JSON.stringify(url.endsWith('/auth/csrf') ? { csrf_token: 'fictional-only' } : { intent: { ...payment, captured_ars: 'invalid' } }))));
    await expect(sendPayment('attempt', id, value)).rejects.toMatchObject({ uncertain: true });
    await expect(getPayment(id)).rejects.toMatchObject({ uncertain: false });
  });
});

describe('Payments durable cross-tab and actor-bound recovery', () => {
  let entries: Map<string, string>;
  beforeEach(() => {
    entries = new Map();
    vi.stubGlobal('localStorage', { getItem: (key: string) => entries.get(key) ?? null, setItem: (key: string, v: string) => entries.set(key, v), removeItem: (key: string) => entries.delete(key) });
    vi.stubGlobal('window', new EventTarget());
    vi.stubGlobal('navigator', { locks: { request: async (_name: string, _options: unknown, fn: (lock: object | null) => unknown) => fn({}) } });
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ authenticated: true, actor_id: '1', capabilities: [] }))));
  });
  afterEach(() => vi.unstubAllGlobals());
  async function receipt(operation_id: string, request: PaymentPayload): Promise<PaymentReceipt> {
    return { operation_id, actor_id: '1', action: 'attempt', request, request_sha256: await paymentFingerprint('1', 'attempt', request), command_outcome: 'ACCEPTED', result: { intent_id: id, command_id: second, provenance: 'SIMULATOR', financial_result: 'NOT_ESTABLISHED_BY_ACCEPTANCE' } };
  }
  it('persists before transmission and accepted does not mean captured', async () => {
    const send = vi.fn(async (op: string, payload: PaymentPayload) => { expect(parsePaymentPending(readPaymentPending())?.operationId).toBe(op); return receipt(op, payload); });
    const accept = vi.fn();
    await writePayment('1', id, 'attempt', value, send, accept);
    expect(send).toHaveBeenCalledTimes(1); expect(accept).toHaveBeenCalledOnce(); expect(readPaymentPending()).toBeNull();
    expect(accept.mock.calls[0][0].result.financial_result).toBe('NOT_ESTABLISHED_BY_ACCEPTANCE');
  });
  it('retains a lost operation across reload; absent lookup cannot authorize resending', async () => {
    const send = vi.fn(async () => { throw new OperatorError('network_error', undefined, true); });
    await expect(writePayment('1', id, 'attempt', value, send, () => {})).rejects.toThrow();
    const raw = readPaymentPending(); const pending = parsePaymentPending(raw)!;
    await expect(writePayment('1', id, 'attempt', value, send, () => {})).rejects.toThrow('payment_pending');
    await expect(recoverPayment('1', async () => { throw new OperatorError('payment_not_found'); }, () => {})).rejects.toThrow();
    expect(readPaymentPending()).toBe(raw); expect(send).toHaveBeenCalledTimes(1);
    await recoverPayment('1', async () => receipt(pending.operationId, value), () => {});
    expect(readPaymentPending()).toBeNull(); expect(send).toHaveBeenCalledTimes(1);
  });
  it('refuses sending without persistence, Web Locks or an available shared lock', async () => {
    const send = vi.fn();
    vi.stubGlobal('localStorage', { getItem: () => null, setItem: () => { throw new Error('Full'); } });
    await expect(writePayment('1', id, 'attempt', value, send, () => {})).rejects.toThrow(); expect(send).not.toHaveBeenCalled();
    vi.stubGlobal('navigator', {});
    await expect(writePayment('1', id, 'attempt', value, send, () => {})).rejects.toThrow(); expect(send).not.toHaveBeenCalled();
    vi.stubGlobal('navigator', { locks: { request: async (_name: string, _options: unknown, fn: (lock: null) => unknown) => fn(null) } });
    await expect(writePayment('1', id, 'attempt', value, send, () => {})).rejects.toThrow('payment_pending'); expect(send).not.toHaveBeenCalled();
  });
  it('prevents overlapping Orders/Payments writes without changing their namespaces', async () => {
    const send = vi.fn(); entries.set(ordersPendingKey, 'unresolved');
    await expect(writePayment('1', id, 'attempt', value, send, () => {})).rejects.toThrow('payment_pending');
    entries.delete(ordersPendingKey); entries.set(paymentsPendingKey, 'unresolved');
    await expect(writeOrder('1', 'quote', { lines: [{ variant_id: id, quantity: '1', unit: 'EACH' }] }, 'new-quote', send, () => {})).rejects.toThrow('orders_pending');
    expect(send).not.toHaveBeenCalled(); expect(entries.get(paymentsPendingKey)).toBe('unresolved');
  });
  it('keeps rejection and draft until explicit bound acknowledgement', async () => {
    const send = vi.fn(async (op: string, payload: PaymentPayload) => { const r = await receipt(op, payload); throw new PaymentRejected({ operation_id: op, actor_id: r.actor_id, action: r.action, request: r.request, request_sha256: r.request_sha256, status: 'REJECTED' }); });
    await expect(writePayment('1', id, 'attempt', value, send, () => {})).rejects.toThrow('payment_conflict');
    expect(parsePaymentPending(readPaymentPending())?.payload).toEqual(value);
    expect(parsePaymentPending(readPaymentPending())?.rejection?.status).toBe('REJECTED');
    await acknowledgePaymentRejection('1'); expect(readPaymentPending()).toBeNull(); expect(send).toHaveBeenCalledTimes(1);
  });
  it('rejects wrong actor, fingerprint or cross-tab record and never discards its pending', async () => {
    await expect(writePayment('2', id, 'attempt', value, vi.fn(), () => {})).rejects.toThrow('authentication_required');
    await expect(writePayment('1', id, 'attempt', value, async (op, payload) => ({ ...await receipt(op, payload), actor_id: '2' }), () => {})).rejects.toThrow('payment_receipt_mismatch');
    const raw = readPaymentPending(); const pending = parsePaymentPending(raw)!;
    await expect(recoverPayment('1', async () => ({ ...await receipt(pending.operationId, value), request_sha256: '0'.repeat(64) }), () => {})).rejects.toThrow();
    expect(readPaymentPending()).toBe(raw);
    entries.set(paymentsPendingKey, 'uninterpretable');
    await expect(recoverPayment('1', vi.fn(), () => {})).rejects.toThrow(); expect(readPaymentPending()).toBe('uninterpretable');
  });
  it('retains pending when session expires after acceptance', async () => {
    let calls = 0; vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(++calls === 1 ? { authenticated: true, actor_id: '1' } : { authenticated: false }))));
    const accept = vi.fn();
    await expect(writePayment('1', id, 'attempt', value, receipt, accept)).rejects.toThrow('authentication_required');
    expect(accept).not.toHaveBeenCalled(); expect(parsePaymentPending(readPaymentPending())?.action).toBe('attempt');
  });
});

afterEach(() => vi.unstubAllGlobals());
