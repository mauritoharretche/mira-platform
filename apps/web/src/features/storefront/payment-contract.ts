export const fundingLabels = {
  REQUIRED: 'Falta el pago simulado',
  PENDING: 'Pago simulado en verificación',
  COVERED: 'Pago simulado confirmado',
  BLOCKED: 'Pago simulado sin cobertura completa',
  EXCEPTION: 'Pago simulado en revisión. No habilita la entrega',
} as const;

export type WebFunding = keyof typeof fundingLabels;
export function validFunding(value: unknown): value is WebFunding {
  return typeof value === 'string' && Object.hasOwn(fundingLabels, value);
}

type OrderRead = {id: string; version: string; web_payment?: WebFunding};
export function acceptsOrderRead(current: OrderRead | null, next: OrderRead): boolean {
  // Versions are scoped to an order, never compared across different orders.
  if (!current || current.id !== next.id) return true;
  if (BigInt(current.version) > BigInt(next.version)) return false;
  if (current.web_payment && !next.web_payment) throw new Error('Payment policy disappeared');
  return true;
}

export type PendingPayment = { owner: string; order: string; operation: string; version: string };
const id = (v: unknown): v is string => typeof v === 'string' &&
  /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(v);

export function pendingPayment(raw: string, owner: string, order: string): PendingPayment {
  if (raw.length > 512) throw new Error('Invalid pending payment');
  const p = JSON.parse(raw);
  if (!p || Object.keys(p).sort().join() !== 'operation,order,owner,version' ||
      !id(p.owner) || !id(p.order) || !id(p.operation) || p.owner !== owner || p.order !== order ||
      typeof p.version !== 'string' || !/^[1-9][0-9]{0,18}$/.test(p.version) ||
      BigInt(p.version) > 9223372036854775807n) throw new Error('Unverified payment identity');
  return p;
}

export function paymentReceipt(value: unknown, p: PendingPayment): 'ACCEPTED' | 'REJECTED' {
  if (!value || typeof value !== 'object' ||
      Object.keys(value).sort().join() !== 'expected_version,operation_id,order_id,outcome,provenance')
    throw new Error('Missing payment receipt');
  const r = value as Record<string, unknown>;
  if (r.operation_id !== p.operation || r.order_id !== p.order || r.expected_version !== p.version ||
      r.provenance !== 'SIMULATOR' || (r.outcome !== 'ACCEPTED' && r.outcome !== 'REJECTED'))
    throw new Error('Unverified payment receipt');
  return r.outcome;
}
