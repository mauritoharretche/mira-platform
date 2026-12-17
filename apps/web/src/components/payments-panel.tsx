"use client";

import { FormEvent, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { useOperator } from './operations-shell';
import { formatPriceARS, normalizePriceInput, OperatorError, ReadGeneration } from '@/lib/operations-api';
import { Order } from '@/lib/orders-api';
import { getPayment, lookupPayment, Payment, PaymentAction, PaymentPayload, PaymentReceipt, paymentMessage, paymentScenarios, sendPayment } from '@/lib/payments-api';
import { acknowledgePaymentRejection, parsePaymentPending, readPaymentPending, recoverPayment, subscribePaymentPending, writePayment } from '@/lib/payments-coordinator';

export function PaymentsPanel({ order, disabled, onBusy, onChanged }: { order: Order; disabled: boolean; onBusy: (value: boolean) => void; onChanged: () => Promise<void> }) {
  const session = useOperator();
  const actor = session.actor_id ?? '';
  const can = (name: string) => session.capabilities.includes(`payments.${name}_payment`);
  const raw = useSyncExternalStore(subscribePaymentPending, readPaymentPending, () => null);
  const parsed = parsePaymentPending(raw);
  const own = parsed?.actorId === actor ? parsed : null;
  const [payment, setPayment] = useState<Payment | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const working = useRef(false);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');
  const [receipt, setReceipt] = useState<PaymentReceipt | null>(null);
  const [showHistory, setShowHistory] = useState(false);
  const [reviewVersion, setReviewVersion] = useState<string | null>(null);
  const [scenario, setScenario] = useState('APPROVE');
  const [refund, setRefund] = useState(() => own?.context === order.id ? own.payload.amount_ars ?? '' : '');
  const [reason, setReason] = useState(() => own?.context === order.id ? own.payload.reason ?? '' : '');
  const reads = useRef(new ReadGeneration());
  useEffect(() => { const guard = reads.current; return () => guard.invalidate(); }, []);

  async function refresh() {
    const token = reads.current.begin();
    try {
      const result = await getPayment(order.id);
      if (result && result.actor_id !== actor) throw new OperatorError('invalid_response');
      if (reads.current.accepts(token)) { setPayment(result); setLoaded(true); }
    } catch (failure) { if (reads.current.accepts(token)) throw failure; }
  }
  async function run(work: () => Promise<void>, mutating = false) {
    if (working.current || disabled || mutating && raw !== null) return;
    working.current = true; setBusy(true); onBusy(true); setError(''); setStatus('');
    if (mutating) reads.current.invalidate();
    try { await work(); } catch (failure) { setError(paymentMessage(failure)); }
    finally { working.current = false; setBusy(false); onBusy(false); }
  }
  async function accepted(value: PaymentReceipt) {
    setReceipt(value);
    if (can('read')) await refresh();
    await onChanged();
    setReviewVersion(null);
    setStatus('Comando aceptado por su identidad. Esto no confirma un cobro; consultá el estado financiero simulado registrado.');
  }
  async function write(action: PaymentAction, value: PaymentPayload) {
    await run(async () => { await writePayment(actor, order.id, action, value, (id, normalized) => sendPayment(action, id, normalized), accepted); }, true);
  }
  function requestRefund(event: FormEvent) {
    event.preventDefault();
    const amount = normalizePriceInput(refund);
    if (payment && amount && reason.trim()) void write('refund', { intent_id: payment.id, amount_ars: amount, reason: reason.trim(), scenario });
  }
  const writable = !disabled && !busy && raw === null;
  const liveCharge = payment?.commands.some(c => c.kind === 'CHARGE' && c.state !== 'REJECTED');
  const unresolved = payment?.commands.some(c => ['QUEUED', 'DISPATCHING', 'UNKNOWN', 'PENDING'].includes(c.state));
  return <section className="orders-line" aria-label="Pagos simulados del pedido" aria-busy={busy}>
    <h3>Pagos · Simulador aislado</h3>
    <p>No se mueve dinero ni caja POS. Aceptar un comando, observar una captura y comprobar una liquidación son hechos distintos. No hay proveedor real.</p>
    {error && <p role="alert">{error}</p>}{status && <p role="status">{status}</p>}
    {raw !== null && (own === null || own.context === order.id) && <section className="orders-pending" aria-label="Operación de pago pendiente">
      <h4>{own?.rejection ? 'Conflicto pendiente · borrador conservado' : 'Resultado incierto · no reenviar'}</h4>
      {own ? <><p>Pedido de la operación: <code>{own.context}</code>. Una consulta común de precio, pedido o pago no resuelve ni atribuye este comando.</p><code>{own.operationId}</code>
        {can('recover') && <button disabled={busy || disabled} onClick={() => void run(async () => { await recoverPayment(actor, lookupPayment, async value => { if (own.context === order.id) await accepted(value); else setStatus('Recibo aceptado de otro pedido verificado; consultá ese pedido para su estado financiero.'); }); })}>Consultar recibo de pago pendiente</button>}
        {own.rejection && <button disabled={busy || disabled || !can('read')} onClick={() => void run(async () => { await refresh(); await acknowledgePaymentRejection(actor); setReviewVersion(null); setStatus('Estado consultado y rechazo revisado explícitamente. Borrador conservado; decidí si corresponde otra escritura.'); })}>Revisar rechazo de pago y conservar borrador</button>}
      </> : <p>El pendiente pertenece a otra cuenta o no puede interpretarse. No se borra ni se reenvía. Volvé a la cuenta responsable y solicitá revisión autorizada si no puede recuperarse.</p>}
      <p>Si el recibo no aparece, conservá la identidad y solicitá revisión autorizada. No crear otra identidad para repetir un resultado incierto.</p>
    </section>}
    {can('read') ? <button className="button-quiet" disabled={busy || disabled} onClick={() => void run(refresh)}>Consultar pago simulado vigente</button> : <p>Sin permiso independiente de lectura de pagos. El servidor reautoriza cada operación.</p>}
    {loaded && payment === null && <div><p>No se observó una intención de pago para este pedido.</p>
      {order.total_ars === '0.00' && <p>Un total cero no admite cargos. No se envía una intención de pago.</p>}
      <label className="checkbox-label"><input type="checkbox" checked={reviewVersion === order.version} disabled={!writable} onChange={e => setReviewVersion(e.target.checked ? order.version : null)} />Revisé el pedido, su versión y el importe original para esta simulación</label>
      <button disabled={!writable || !can('manage') || reviewVersion !== order.version || order.total_ars === '0.00'} onClick={() => void write('intent', { order_id: order.id, expected_version: order.version })}>Crear intención de pago simulado</button>
    </div>}
    {payment && <>
      <p className="orders-identifier">Intención registrada: {payment.id}</p>
      <dl className="orders-facts"><div><dt>Importe original ARS</dt><dd>{formatPriceARS(payment.amount_ars)}</dd></div><div><dt>Captura simulada observada</dt><dd>{formatPriceARS(payment.captured_ars)}</dd></div><div><dt>Reembolso simulado observado</dt><dd>{formatPriceARS(payment.refunded_ars)}</dd></div><div><dt>Cupo retenido por reembolsos pendientes</dt><dd>{formatPriceARS(payment.refund_held_ars)}</dd></div><div><dt>Cobertura comercial registrada</dt><dd>{payment.funding?.state ?? 'SIN PROYECCIÓN'}</dd></div></dl>
      {!payment.order_eligible && (order.state === 'FULFILLED' ? <p>Pedido entregado ficticiamente. Los reembolsos no devuelven stock ni autorizan otra entrega.</p> : <p role="alert">El pedido no es elegible actualmente. Una captura tardía no reactiva la reserva ni autoriza entrega; requiere revisión explícita.</p>)}
      <label>Resultado ficticio del próximo comando<select value={scenario} disabled={!writable} onChange={e => setScenario(e.target.value)}>{paymentScenarios.map(s => <option key={s}>{s}</option>)}</select></label>
      <button disabled={!writable || !can('manage') || !payment.order_eligible || liveCharge} onClick={() => void write('attempt', { intent_id: payment.id, scenario })}>Crear intento simulado</button>
      <ul className="orders-list" aria-label="Comandos de pago registrados">{payment.commands.map(c => <li key={c.id}>
        <strong>{c.kind === 'CHARGE' ? 'Captura simulada' : 'Reembolso simulado'} · {c.state}</strong><code>{c.id}</code><p>{formatPriceARS(c.amount_ars)} · Revisión {c.revision} · {c.scenario}</p>
        {c.state === 'QUEUED' && <button disabled={!writable || !can('simulate')} onClick={() => void write('dispatch', { command_id: c.id })}>Ejecutar una vez {c.id}</button>}
        {['DISPATCHING', 'UNKNOWN', 'PENDING'].includes(c.state) && <><p>Sin resultado final confirmado. No se vuelve a enviar la operación económica.</p><button disabled={!writable || !can('simulate')} onClick={() => void write('recover', { command_id: c.id })}>Consultar evidencia sin reenviar {c.id}</button></>}
        {c.state === 'PENDING' && <><button disabled={!writable || !can('simulate')} onClick={() => void write('advance', { command_id: c.id, state: 'CAPTURED' })}>Aprobar resultado ficticio {c.id}</button><button className="button-quiet" disabled={!writable || !can('simulate')} onClick={() => void write('advance', { command_id: c.id, state: 'REJECTED' })}>Rechazar resultado ficticio {c.id}</button></>}
        {c.state !== 'QUEUED' && <button className="button-quiet" disabled={!writable || !can('simulate')} onClick={() => void write('notify', { command_id: c.id, event_id: crypto.randomUUID(), revision: c.revision === '0' ? '1' : c.revision })}>Recibir notificación simulada {c.id}</button>}
      </li>)}</ul>
      <form aria-label="Reembolso ficticio" onSubmit={requestRefund}><fieldset disabled={!writable || !can('refund') || unresolved}><legend>Reembolso · En edición</legend>
        <p>Sin devolución física automática. Un reembolso incierto conserva su cupo; consultar no autoriza repetirlo.</p>
        <label>Importe del reembolso ARS<input inputMode="decimal" value={refund} onChange={e => setRefund(e.target.value)} maxLength={16} required /></label>
        <label>Motivo ficticio del reembolso<input value={reason} onChange={e => setReason(e.target.value)} maxLength={255} required /></label>
        <button disabled={!normalizePriceInput(refund) || !reason.trim()}>Solicitar reembolso simulado</button>
      </fieldset></form>
      <button disabled={!writable || !can('reconcile')} onClick={() => void write('reconcile', { intent_id: payment.id })}>Registrar conciliación simulada</button>
      <ul aria-label="Conciliaciones de pago">{payment.reconciliations.map(r => <li key={r.id}>{r.snapshot.matched ? 'Evidencia comparada coincidente' : 'Diferencias o evidencia no observada'} · Liquidación y comisiones: no observadas. <code>{r.id}</code></li>)}</ul>
      <button className="button-quiet" aria-expanded={showHistory} onClick={() => setShowHistory(v => !v)}>Historial financiero simulado</button>
      {showHistory && <ul aria-label="Historial financiero simulado">{payment.history.map(e => <li key={e.id}>{e.action} · {new Date(e.occurred_at).toLocaleString()} · Actor {e.actor_id} · <code>{e.id}</code></li>)}</ul>}
    </>}
    {receipt && <p>Recibo del comando {receipt.action}: <code>{receipt.operation_id}</code>. Aceptado no equivale a cobrado.</p>}
  </section>;
}
