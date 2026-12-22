import { getCustomerOrder, getSession, postGuest, type CustomerOrder } from './api';
import { paymentReceipt, pendingPayment } from './payment-contract';
import { writerLock } from './pending';

type Order = Pick<CustomerOrder, 'id' | 'version' | 'total_ars' | 'web_payment' | 'effective_state'>;
export type PaymentIO = {
  session: () => Promise<{owner_id: string; expires_at: string}>;
  order: (id: string) => Promise<Order>;
  post: (path: string, body: unknown) => Promise<unknown>;
  read: (key: string) => string | null;
  write: (key: string, value: string | null) => void;
  locked: (work: () => Promise<string>) => Promise<string>;
  uuid: () => string;
};

function browserIO(): PaymentIO {
  return {
    session: getSession, order: getCustomerOrder, post: postGuest,
    read: key => localStorage.getItem(key), uuid: () => crypto.randomUUID(),
    write: (key, value) => {
      if (value === null) localStorage.removeItem(key);
      else localStorage.setItem(key, value);
      window.dispatchEvent(new Event('mira-payment'));
    },
    locked: async work => {
      if (!navigator.locks) throw new Error('Coordination unavailable');
      return navigator.locks.request(writerLock, {ifAvailable: true}, lock => {
        if (!lock) throw new Error('Another guest operation is active');
        return work();
      });
    },
  };
}

/** A matched command receipt plus a fresh state is required to resolve local uncertainty.
 * Recovery queries the existing economic identity; it never submits another charge.
 * No PAN, payment credentials, amount, scenario or outcome is stored or submitted.
 */
export async function runGuestPayment(order: Order, recover: boolean, io: PaymentIO = browserIO()) {
  return io.locked(async () => {
    const key = 'mira-pay02:' + order.id;
    const initial = await io.session();
    const owner = initial.owner_id;
    function validSession(value: typeof initial) {
      if (value.owner_id !== owner || !Number.isFinite(Date.parse(value.expires_at)) ||
          Date.parse(value.expires_at) <= Date.now()) throw new Error('Guest session changed');
    }
    validSession(initial);
    const saved = io.read(key);
    if (recover !== (saved !== null)) throw new Error('Pending identity must be preserved');
    const raw = saved ?? JSON.stringify({owner, order: order.id, operation: io.uuid(), version: order.version});
    const p = pendingPayment(raw, owner, order.id);
    if (!recover) {
      const current = await io.order(order.id);
      if (current.id !== order.id || current.version !== order.version ||
          current.total_ars !== order.total_ars || current.web_payment !== 'REQUIRED' ||
          current.effective_state !== order.effective_state ||
          !['RESERVED', 'PREPARING', 'READY'].includes(current.effective_state))
        return 'El pedido cambió. Revisá el estado actualizado antes de continuar.';
      validSession(await io.session());
      io.write(key, raw); // Persistence failure prevents transmission.
    }
    function unchanged() {
      if (io.read(key) !== raw) throw new Error('Pending identity changed');
    }
    unchanged();
    validSession(await io.session());
    const result = await io.post('/orders/' + p.order + '/payment', {
      operation_id: p.operation, payload: {action: recover ? 'recover' : 'pay', expected_version: p.version},
    });
    const outcome = paymentReceipt(result, p);
    const fresh = await io.order(order.id);
    validSession(await io.session());
    unchanged();
    if (fresh.id !== p.order || BigInt(fresh.version) < BigInt(p.version))
      throw new Error('Stale order response');
    if (outcome === 'REJECTED' || ['COVERED', 'BLOCKED', 'EXCEPTION'].includes(fresh.web_payment ?? ''))
      io.write(key, null);
    return outcome === 'REJECTED' ? 'Solicitud rechazada. Revisá el pedido actualizado.' : '';
  });
}
