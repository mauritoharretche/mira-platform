'use client';

import { useRef, useState, useSyncExternalStore } from 'react';
import { type CustomerOrder } from './api';
import { fundingLabels } from './payment-contract';
import { runGuestPayment } from './payment-coordinator';

function subscribe(notify: () => void) {
  window.addEventListener('storage', notify);
  window.addEventListener('mira-payment', notify);
  return () => {
    window.removeEventListener('storage', notify);
    window.removeEventListener('mira-payment', notify);
  };
}

function read(key: string) {
  try { return localStorage.getItem(key); } catch { return 'blocked'; }
}

export function GuestPayment({order, refresh}: {order: CustomerOrder; refresh: () => Promise<void>}) {
  const key = 'mira-pay02:' + order.id;
  const pending = useSyncExternalStore(subscribe, () => read(key), () => 'blocked');
  const executing = useRef(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  if (!order.web_payment) return null;
  const payable = order.web_payment === 'REQUIRED' &&
    ['RESERVED', 'PREPARING', 'READY'].includes(order.effective_state);

  async function perform(recover: boolean) {
    // A synchronous guard closes the interval before React renders disabled.
    if (executing.current) return;
    executing.current = true;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      setNotice(await runGuestPayment(order, recover));
    } catch {
      setError('No se pudo verificar el pago. No vuelvas a enviarlo. Consultá el resultado o solicitá revisión.');
    } finally {
      try {
        await refresh();
      } catch {
        setError('No se pudo actualizar el pedido. Conservá la operación pendiente y consultá su estado sin reenviar el pago.');
      } finally {
        executing.current = false;
        setBusy(false);
      }
    }
  }

  return <section aria-label="Pago de prueba" className="shop-summary">
    <h2>Pago de prueba</h2>
    <p>Simulación por el total del pedido. No se mueve dinero real.</p>
    <div role="status" aria-live="polite">
      <p>{fundingLabels[order.web_payment]}</p>
      {notice && <p>{notice}</p>}
      {pending !== null && <p>Hay una operación pendiente de verificar. Consultarla no genera otro cobro.</p>}
    </div>
    {error && <p role="alert">{error}</p>}
    {pending !== null
      ? <button disabled={busy || pending === 'blocked'} onClick={() => void perform(true)}>Consultar pago pendiente</button>
      : payable && <button disabled={busy} onClick={() => void perform(false)}>Simular pago del total</button>}
    {(pending === 'blocked' || (pending === null && order.web_payment === 'PENDING')) &&
      <p role="alert">No se pudo acceder al registro local de la operación. Solicitá revisión sin repetir el pago.</p>}
  </section>;
}
