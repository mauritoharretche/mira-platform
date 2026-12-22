import {describe, expect, it} from 'vitest';
import {acceptsOrderRead, pendingPayment, paymentReceipt, validFunding} from './payment-contract';

const owner = '11111111-1111-4111-8111-111111111111';
const order = '22222222-2222-4222-8222-222222222222';
const operation = '33333333-3333-4333-8333-333333333333';
const p = {owner, order, operation, version:'1'};
const receipt = {order_id:order, operation_id:operation, expected_version:'1',
  provenance:'SIMULATOR', outcome:'ACCEPTED'};

describe('guest simulated payment', () => {
  it('orders reads by identity and rejects stale or downgraded policy', () => {
    const current = {id: order, version: '10', web_payment: 'COVERED' as const};
    expect(acceptsOrderRead(current, {...current, version: '9'})).toBe(false);
    expect(acceptsOrderRead(current, {id: operation, version: '1', web_payment: 'REQUIRED'})).toBe(true);
    expect(() => acceptsOrderRead(current, {id: order, version: '11'})).toThrow('policy');
  });
  it('binds local operations to owner and order', () => {
    const raw = JSON.stringify(p);
    expect(pendingPayment(raw, owner, order)).toEqual(p);
    expect(() => pendingPayment(raw, order, owner)).toThrow();
    expect(() => pendingPayment('null', owner, order)).toThrow();
  });
  it('requires the same operation, version and order', () => {
    expect(paymentReceipt(receipt, p)).toBe('ACCEPTED');
    for (const change of [{operation_id:owner},{expected_version:'2'},{order_id:owner},
        {outcome:'CAPTURED'},{provenance:'LIVE'},{extra:'unexpected'}])
      expect(() => paymentReceipt({...receipt, ...change}, p)).toThrow();
  });
  it('separates acceptance and coverage', () => {
    expect(validFunding('ACCEPTED')).toBe(false);
    expect(validFunding('COVERED')).toBe(true);
    expect(validFunding('constructor')).toBe(false);
  });
});
