"use client";

import { FormEvent, useRef, useState, useSyncExternalStore } from 'react';
import { useOperator } from './operations-shell';
import { formatPriceARS, ReadGeneration } from '@/lib/operations-api';
import { acknowledgeOrderRejection, parseOrderPending, readOrderPending, recoverOrder, subscribeOrderPending, writeOrder } from '@/lib/orders-coordinator';
import { Allocation, Discovery, Evidence, getOrder, getOrderQuote, lookupOrderOperation, newerOrder, normalizeOrderPayload, Order, OrderAction, OrderHistory, orderDiscovery, OrderPage, orderPage, OrderQuote, orderStates, orderMessage, Payload, Receipt, sendOrder, stateLabel, validOrder, validOrderQuote } from '@/lib/orders-api';
import { canonicalQuantity } from '@/lib/quantities';
import { PaymentsPanel } from './payments-panel';
import { parsePaymentPending, readPaymentPending, subscribePaymentPending } from '@/lib/payments-coordinator';

type DraftLine={variant_id:string;quantity:string;unit:'EACH'|'G'|'KG';label:string;sku:string};
const emptyPage:OrderPage={items:[],next_cursor:null};
const terminal=(state:string)=>['FULFILLED','CANCELLED','EXPIRED','INVALIDATED'].includes(state);
function base(value:string,unit:'EACH'|'G'){const n=BigInt(value);return unit==='EACH'?value:`${n/1000n}.${String(n%1000n).padStart(3,'0')}`;}
function when(value:string){return new Date(value).toLocaleString();}

export function PreparationCard({allocation,line,disabled,onPrepare}:{allocation:Allocation;line:Order['lines'][number];disabled:boolean;onPrepare:(payload:Payload)=>Promise<boolean>}){
 const [amount,setAmount]=useState(base(allocation.base_quantity,line.accounting_unit));
 const [net,setNet]=useState('');const [resolution,setResolution]=useState('0.001');
 const [review,setReview]=useState(false);const [capture,setCapture]=useState<Evidence|null>(null);
 const recorded=line.preparation.find(p=>p.allocation_id===allocation.id);
 const name=`${line.commercial.sku} · ${allocation.lot_code} · ${allocation.location_code}`;
 function invalidate(){setCapture(null);setReview(false);}
 function captureReading(){
  const q=canonicalQuantity(net,'G'),r=canonicalQuantity(resolution,'G');
  if(!q||!r||!review)return;
  setCapture({id:crypto.randomUUID(),net:q,unit:'G',resolution:r,observed_at:new Date().toISOString(),provenance:'FICTIONAL_MANUAL',verified:true,stable:true});
 }
 async function submit(event:FormEvent){event.preventDefault();const ok=await onPrepare({line_id:line.id,allocation_id:allocation.id,quantity:amount,unit:line.accounting_unit,measurement:line.accounting_unit==='G'?capture as unknown as Payload:null});if(ok)invalidate();}
 return <form className="orders-preparation" aria-label={`Preparar ${name}`} aria-busy={disabled} onSubmit={event=>void submit(event)}>
  <h4>{line.commercial.variant_label}</h4><p className="orders-identifier">{name}</p>
  <dl className="orders-facts"><div><dt>Reservado</dt><dd>{base(allocation.base_quantity,line.accounting_unit)} {line.accounting_unit}</dd></div><div><dt>Preparado registrado</dt><dd>{base(recorded?.base_quantity??'0',line.accounting_unit)} {line.accounting_unit}</dd></div></dl>
  <label>Cantidad preparada {name}<input inputMode="decimal" value={amount} disabled={disabled} onChange={e=>{setAmount(e.target.value);invalidate();}} required maxLength={30}/></label>
  {line.accounting_unit==='G'&&<fieldset disabled={disabled}><legend>Verificación ficticia de masa</legend>
   <p>La cantidad solicitada no es una medición. Declaración manual ficticia, sin dispositivo ni certificación metrológica.</p>
   <label>Masa ficticia verificada G {name}<input inputMode="decimal" value={net} onChange={e=>{setNet(e.target.value);invalidate();}} maxLength={30}/></label>
   <label>Resolución declarada G {name}<input inputMode="decimal" value={resolution} onChange={e=>{setResolution(e.target.value);invalidate();}} maxLength={30}/></label>
   <label className="checkbox-label"><input type="checkbox" checked={review} onChange={e=>{setReview(e.target.checked);setCapture(null);}}/>Verifiqué esta lectura ficticia y su estabilidad {name}</label>
   <button type="button" className="button-quiet" disabled={!review||!canonicalQuantity(net,'G')||!canonicalQuantity(resolution,'G')} onClick={captureReading}>Capturar lectura ficticia {name}</button>
   {capture&&<p>Lectura para esta edición: {capture.net} G · {when(capture.observed_at)}. El servidor valida vigencia y coincidencia exacta.</p>}
   {recorded?.measurement&&<p>Medición registrada: {recorded.measurement.net} G · {when(recorded.measurement.observed_at)}. Recapturá explícitamente si venció.</p>}
  </fieldset>}
  <button disabled={disabled||!canonicalQuantity(amount,line.accounting_unit)||line.accounting_unit==='G'&&!capture}>Registrar preparación {name}</button>
 </form>;
}

export function OrdersWorkspace(){
 const session=useOperator();const actor=session.actor_id??'';const can=(name:string)=>session.capabilities.includes(`orders.${name}`);
 const raw=useSyncExternalStore(subscribeOrderPending,readOrderPending,()=>null);
 const pending=parseOrderPending(raw);const own=pending?.actorId===actor?pending:null;const blocked=raw!==null;
 const financialPending=useSyncExternalStore(subscribePaymentPending,readPaymentPending,()=>null);
 const paymentRecovery=parsePaymentPending(financialPending);
 const [busy,setBusy]=useState(false);const busyRef=useRef(false);const [error,setError]=useState('');const [status,setStatus]=useState('');
 const [search,setSearch]=useState('');const [state,setState]=useState('');const [page,setPage]=useState<OrderPage>(emptyPage);
 const [productSearch,setProductSearch]=useState('');const [products,setProducts]=useState<Discovery[]>([]);const [productAfter,setProductAfter]=useState<string|null>(null);
 const [selected,setSelected]=useState<Discovery|null>(null);const [amount,setAmount]=useState('1');const [unit,setUnit]=useState<'EACH'|'G'|'KG'>('EACH');
 const [cart,setCart]=useState<DraftLine[]>([]);const [quote,setQuote]=useState<OrderQuote|null>(null);const [reviewQuote,setReviewQuote]=useState(false);const [method,setMethod]=useState('PICKUP');
 const [order,setOrder]=useState<Order|null>(null);const currentOrder=useRef<Order|null>(null);const selectedId=useRef<string|null>(null);
 const [history,setHistory]=useState<OrderHistory[]>([]);const [historyBefore,setHistoryBefore]=useState<string|null>(null);
 const [reasons,setReasons]=useState<Record<string,string>>({});const [receipt,setReceipt]=useState<Receipt|null>(null);
 const orderReads=useRef(new ReadGeneration());const discoveryReads=useRef(new ReadGeneration());const listReads=useRef(new ReadGeneration());
 function adopt(value:Order){
  if(selectedId.current!==null&&selectedId.current!==value.id)return;
  const next=newerOrder(currentOrder.current,value);selectedId.current=next.id;currentOrder.current=next;setOrder(next);
  setHistory(next.history);setHistoryBefore(next.history_before_version);
 }
 async function act(work:()=>Promise<void>,mutating=false){
  if(busyRef.current||mutating&&(blocked||financialPending!==null))return false;
  busyRef.current=true;setBusy(true);setError('');setStatus('');if(mutating)orderReads.current.invalidate();
  try{await work();return true;}catch(failure){setError(orderMessage(failure));return false;}finally{busyRef.current=false;setBusy(false);}
 }
 async function accept(value:Receipt,recovering=false){
  setReceipt(value);
  if(value.action==='quote'&&validOrderQuote(value.result)){
   const current=await getOrderQuote(value.result.id);setQuote(current);setReviewQuote(false);
   if(recovering)setCart(current.lines.map(l=>({variant_id:l.variant_id,quantity:l.quantity,unit:l.unit,label:l.commercial.variant_label,sku:l.commercial.sku})));
  }else if(validOrder(value.result)){
   const result=value.result;
   if(value.action==='create'){setCart([]);setQuote(q=>q&&q.id===result.quote_id?{...q,state:'CONSUMED'}:q);setReviewQuote(false);}
   const current=can('read')?await getOrder(result.id):result;
   adopt(current);
  }
  setStatus(recovering?'Operación confirmada por su identidad. La lectura común no resolvió ni atribuyó esta escritura.':'Operación confirmada por el servidor.');
 }
 async function write(action:OrderAction,payload:Payload){
  return act(async()=>{await writeOrder(actor,action,payload,String(payload.order_id??payload.quote_id??'new-quote'),(id,normalized)=>sendOrder(action,id,normalized),value=>accept(value));},true);
 }
 async function transition(action:OrderAction,extra:Payload={}){if(!order)return false;return write(action,{order_id:order.id,expected_version:order.version,...extra});}
 async function refreshList(after:string|null=null){const token=listReads.current.begin();try{const result=await orderPage(search,state,after);if(listReads.current.accepts(token))setPage(p=>after?{...result,items:[...p.items,...result.items]}:result);}catch(e){if(listReads.current.accepts(token))setError(orderMessage(e));}}
 async function discover(after:string|null=null){const token=discoveryReads.current.begin();try{const result=await orderDiscovery(productSearch,after);if(discoveryReads.current.accepts(token)){setProducts(p=>after?[...p,...result.items]:result.items);setProductAfter(result.next_cursor);}}catch(e){if(discoveryReads.current.accepts(token))setError(orderMessage(e));}}
 async function selectOrder(id:string){
  selectedId.current=id;currentOrder.current=null;setOrder(null);setHistory([]);setHistoryBefore(null);
  const token=orderReads.current.begin();setError('');
  try{const result=await getOrder(id);if(orderReads.current.accepts(token)&&selectedId.current===id)adopt(result);}catch(e){if(orderReads.current.accepts(token))setError(orderMessage(e));}
 }
 async function refreshOrder(){if(!selectedId.current)return;const id=selectedId.current;const token=orderReads.current.begin();try{const result=await getOrder(id);if(orderReads.current.accepts(token)&&selectedId.current===id)adopt(result);}catch(e){if(orderReads.current.accepts(token))setError(orderMessage(e));}}
 function editCart(){setQuote(null);setReviewQuote(false);}
 function addLine(event:FormEvent){
  event.preventDefault();if(!selected||busy||blocked)return;
  try{const payload=normalizeOrderPayload('quote',{lines:[{variant_id:selected.variant_id,quantity:amount,unit}]});const row=(payload.lines as Payload[])[0];
   if(cart.length>=30&&!cart.some(l=>l.variant_id===selected.variant_id))return;
   setCart(lines=>[...lines.filter(l=>l.variant_id!==selected.variant_id),{variant_id:selected.variant_id,quantity:row.quantity as string,unit:row.unit as DraftLine['unit'],label:selected.variant_label,sku:selected.sku}]);editCart();setSelected(null);
  }catch(e){setError(orderMessage(e));}
 }
 const writable=!busy&&!blocked&&financialPending===null;const active=order?.reservation.effective_state==='ACTIVE'&&!terminal(order.state);
 return <article className="orders-workspace">
  <header className="workspace-heading"><p className="eyebrow">Libro operativo · Pedidos</p><h1>Pedidos de demostración</h1><p>Cotizar → reservar → preparar → entrega ficticia. Sin pago, factura ni entrega comercial real.</p></header>
  {error&&<p role="alert">{error}</p>}{status&&<p role="status">{status}</p>}{busy&&<p role="status">Procesando solicitud; no se reenvían escrituras automáticamente.</p>}
  {financialPending!==null&&(!order||paymentRecovery?.context!==order.id)&&<section className="orders-pending" aria-label="Recuperación de pago de otro pedido"><h2>Pago pendiente · no reenviar</h2>
   {paymentRecovery?.actorId===actor?<><p>Conservamos la operación <code>{paymentRecovery.operationId}</code> del pedido <code>{paymentRecovery.context}</code>. Consultar no confirma su resultado.</p>{can('read')&&<button disabled={busy} onClick={()=>void selectOrder(paymentRecovery.context)}>Consultar pedido del pago pendiente</button>}</>:<p>Existe una operación financiera pendiente de otra cuenta o no interpretable. Volvé a la cuenta responsable o solicitá revisión autorizada; no se elimina ni se reenvía.</p>}
  </section>}
  {blocked&&<section className="orders-pending" aria-label="Operación de pedido pendiente"><h2>{own?.rejection?'Rechazo registrado · requiere revisión':'Resultado pendiente · no reenviar'}</h2>
   {own?<><p>{own.rejection?'El servidor rechazó esta solicitud concreta. Revisá explícitamente el rechazo antes de editar.':'La operación pudo confirmarse. Una consulta ausente no demuestra que falló.'}</p><code>{own.operationId}</code>
    {can('recover')&&<button disabled={busy} onClick={()=>void act(async()=>{await recoverOrder(actor,lookupOrderOperation,value=>accept(value,true));})}>Consultar operación pendiente</button>}
    {own.rejection&&<button disabled={busy} className="button-quiet" onClick={()=>void act(async()=>{await acknowledgeOrderRejection(actor);editCart();if(can('read'))await refreshOrder();setStatus('Rechazo revisado. El borrador se conserva; decidí explícitamente la próxima operación.');})}>Revisar rechazo y conservar borrador</button>}
   </>:<p>Existe un registro pendiente no atribuible a esta sesión o no interpretable. No se borra ni se reenvía. Volvé a la cuenta responsable y solicitá una revisión autorizada si no puede reconciliarse.</p>}
  </section>}
  <div className="orders-layout">
   <section className="panel" aria-label="Registro de pedidos"><h2>Registro de pedidos</h2><p>Estados registrados; consultá el detalle para comprobar la vigencia efectiva de la reserva.</p>
    {can('read')?<><form onSubmit={e=>{e.preventDefault();void refreshList();}} aria-label="Buscar pedidos">
     <label>Código o comienzo del producto del pedido<input value={search} onChange={e=>setSearch(e.target.value)} maxLength={64}/></label>
     <label>Estado registrado<select value={state} onChange={e=>setState(e.target.value)}><option value="">Todos</option>{orderStates.map(s=><option value={s} key={s}>{stateLabel[s]}</option>)}</select></label>
     <button disabled={busy}>Consultar pedidos</button>
    </form><ul className="orders-list">{page.items.map(item=><li key={item.id}><button className="button-quiet" disabled={busy} onClick={()=>void selectOrder(item.id)}><span className="orders-identifier">{item.id}</span><strong>{stateLabel[item.state]}</strong><span>{item.method==='PICKUP'?'Retiro':'Entrega ficticia'} · {formatPriceARS(item.total_ars)}</span></button></li>)}</ul>
     {page.items.length===0&&<p>No hay pedidos en la página consultada.</p>}{page.next_cursor&&<button className="button-quiet" disabled={busy} onClick={()=>void refreshList(page.next_cursor)}>Ver más pedidos</button>}
    </>:<p>Tu cuenta no tiene permiso para listar o consultar pedidos.</p>}
   </section>
   <section className="panel" aria-label="Nuevo pedido"><h2>Nuevo pedido · En edición</h2><p>El borrador y la cotización no reservan stock.</p>
    {can('discover')?<><form onSubmit={e=>{e.preventDefault();void discover();}} aria-label="Buscar productos para pedido"><label>SKU o comienzo del producto para pedido<input value={productSearch} onChange={e=>setProductSearch(e.target.value)} maxLength={120}/></label><button disabled={busy}>Buscar productos para pedido</button></form>
     <ul className="orders-list" aria-label="Resultados para pedido">{products.map(v=><li key={v.variant_id}><strong>{v.product_name} · {v.variant_label}</strong><p className="orders-identifier">{v.sku}</p><p>{v.eligible?'Configuración compatible':'No cotizable con la configuración actual'} · Inventario reservable observado: {v.accounting_unit?base(v.available_base_quantity,v.accounting_unit):'sin inicializar'} {v.accounting_unit}</p><button disabled={!writable||!v.eligible} onClick={()=>{setSelected(v);setAmount('1');setUnit(v.measurement?.sale_unit??'EACH');}}>Elegir para pedido {v.sku}</button></li>)}</ul>
     {productAfter&&<button className="button-quiet" disabled={busy} onClick={()=>void discover(productAfter)}>Ver más productos para pedido</button>}
    </>:<p>Sin permiso de descubrimiento comercial.</p>}
    {selected&&<form aria-label="Línea del pedido" onSubmit={addLine}><h3>{selected.variant_label}</h3><p className="orders-identifier">{selected.sku}</p><label>Unidad solicitada<select value={unit} disabled={!writable} onChange={e=>setUnit(e.target.value as DraftLine['unit'])}>{(selected.accounting_unit==='EACH'?['EACH']:['G','KG']).map(u=><option key={u}>{u}</option>)}</select></label><label>Cantidad solicitada<input inputMode="decimal" value={amount} disabled={!writable} maxLength={30} onChange={e=>setAmount(e.target.value)} required/></label><button disabled={!writable}>Agregar línea al pedido</button></form>}
    <ul className="orders-list" aria-label="Borrador de pedido">{cart.map(l=><li key={l.variant_id}><strong>{l.label}</strong><span className="orders-identifier">{l.sku}</span><p>Solicitado: {l.quantity} {l.unit}</p><button type="button" className="button-quiet" disabled={!writable} onClick={()=>{setCart(rows=>rows.filter(r=>r.variant_id!==l.variant_id));editCart();}}>Quitar {l.sku}</button></li>)}</ul>
    <button disabled={!writable||!can('quote')||cart.length===0} onClick={()=>void write('quote',{lines:cart.map(({variant_id,quantity,unit})=>({variant_id,quantity,unit}))})}>Cotizar pedido</button>
    {quote&&<section className="orders-recorded" aria-label="Cotización de pedido del servidor"><h3>Cotización registrada</h3><code>{quote.id}</code><p>{quote.state} · Vence {when(quote.expires_at)}</p><ul>{quote.lines.map(l=><li key={l.variant_id}>{l.commercial.sku} · {l.quantity} {l.unit} · {formatPriceARS(l.amount_ars)}</li>)}</ul><strong className="orders-total">{formatPriceARS(quote.total_ars)}</strong>
     <label>Método de entrega ficticia<select value={method} disabled={!writable} onChange={e=>{setMethod(e.target.value);setReviewQuote(false);}}><option value="PICKUP">Retiro ficticio</option><option value="DELIVERY">Entrega ficticia</option></select></label>
     <label className="checkbox-label"><input type="checkbox" checked={reviewQuote} disabled={!writable} onChange={e=>setReviewQuote(e.target.checked)}/>Revisé esta cotización y sus cantidades</label>
     <button disabled={!writable||!can('create')||quote.state!=='QUOTED'||!reviewQuote} onClick={()=>{if(Date.now()>=Date.parse(quote.expires_at)){setError('Cotización vencida. Conservamos el borrador; solicitá una nueva cotización.');setReviewQuote(false);return;}selectedId.current=null;currentOrder.current=null;void write('create',{quote_id:quote.id,channel:'INTERNAL_OPERATOR',method});}}>Confirmar pedido y reservar</button>
    </section>}
   </section>
  </div>
  {receipt&&<section className="orders-receipt" aria-label="Operación de pedido confirmada"><h2>Operación confirmada</h2><p>Recibo de la operación {receipt.action}; no es una confirmación de pago ni un reemplazo del estado vigente.</p><code>{receipt.operation_id}</code><p>Identidad resultante: <code>{receipt.result.id}</code></p>{receipt.action!=='quote'&&can('read')&&<button className="button-quiet" disabled={busy} onClick={()=>void selectOrder(receipt.result.id)}>Consultar pedido de esta operación</button>}</section>}
  {order&&<section className="panel orders-detail" aria-label="Detalle de pedido"><header className="workspace-heading"><p className="eyebrow">Registrado · {stateLabel[order.state]}</p><h2>Pedido · {order.method==='PICKUP'?'Retiro ficticio':'Entrega ficticia'}</h2><code>{order.id}</code><p>{order.notice}</p></header>
   <dl className="orders-facts"><div><dt>Total original</dt><dd>{formatPriceARS(order.total_ars)}</dd></div><div><dt>Versión registrada</dt><dd>{order.version}</dd></div><div><dt>Reserva efectiva al consultar</dt><dd>{order.reservation.effective_state}</dd></div><div><dt>Vence la reserva</dt><dd>{when(order.reservation.expires_at)}</dd></div></dl>
   <p>Consultar o preparar no extiende la reserva. El servidor vuelve a validar antes de cada escritura.</p>
   {order.effective_state!==order.state&&<p role="alert">El estado efectivo es {stateLabel[order.effective_state]}. No se puede entregar. Conciliá explícitamente la vigencia.</p>}
   {can('read')&&<button className="button-quiet" disabled={busy} onClick={()=>void refreshOrder()}>Actualizar pedido</button>}
   {session.capabilities.some(c=>c.startsWith('payments.'))&&<PaymentsPanel key={`${actor}:${order.id}`} order={order} disabled={busy||blocked} onBusy={value=>{busyRef.current=value;setBusy(value);if(value)orderReads.current.invalidate();}} onChanged={refreshOrder}/>}
   <section aria-label="Preparación del pedido"><h3>Preparación por asignación reservada</h3>{order.lines.map(line=><section key={line.id} className="orders-line"><h4>{line.commercial.product_name} · {line.commercial.variant_label}</h4><p className="orders-identifier">{line.commercial.sku}</p><p>Solicitado {line.quantity} {line.unit} · Preparado {base(line.prepared_base_quantity,line.accounting_unit)} {line.accounting_unit} · Importe original {formatPriceARS(line.amount_ars)}</p>
    {order.reservation.allocations.filter(a=>a.variant_id===line.variant_id).map(a=>can('prepare')&&!terminal(order.state)?<PreparationCard key={a.id} allocation={a} line={line} disabled={!writable||!active} onPrepare={payload=>transition('prepare',payload)}/>:<p key={a.id}>Lote {a.lot_code} · ubicación {a.location_code} · {base(a.base_quantity,line.accounting_unit)} {line.accounting_unit}</p>)}
   </section>)}</section>
   <div className="orders-actions">{can('ready')&&<button disabled={!writable||!active||order.state!=='PREPARING'} onClick={()=>void transition('ready')}>Marcar pedido listo</button>}
    {can('fulfill')&&<button disabled={!writable||!active||order.state!=='READY'} onClick={()=>void transition('fulfill')}>{order.method==='PICKUP'?'Registrar retiro ficticio sin cobro':'Registrar entrega ficticia sin cobro'}</button>}
    {can('reconcile')&&<button className="button-quiet" disabled={!writable||terminal(order.state)} onClick={()=>void transition('reconcile')}>Conciliar vigencia del pedido</button>}
   </div>
   {can('cancel')&&!terminal(order.state)&&<form aria-label="Cancelar pedido" onSubmit={e=>{e.preventDefault();void transition('cancel',{reason:reasons[order.id]??''});}}><label>Motivo de cancelación<input value={reasons[order.id]??''} maxLength={255} required disabled={!writable} onChange={e=>setReasons(r=>({...r,[order.id]:e.target.value}))}/></label><button className="button-quiet" disabled={!writable||!active}>Cancelar pedido y liberar reserva</button></form>}
   <section aria-label="Historial del pedido"><h3>Historia atribuida</h3><ol>{[...history].reverse().map(e=><li key={e.id}><strong>{e.action}</strong> · versión {e.version} · {when(e.created_at)}<p>Actor {e.actor_id} · <code>{e.operation_id}</code></p></li>)}</ol>
    {historyBefore&&can('read')&&<button className="button-quiet" disabled={busy} onClick={()=>void act(async()=>{const id=order.id;const version=order.version;const token=orderReads.current.begin();const result=await getOrder(id,historyBefore);if(orderReads.current.accepts(token)&&currentOrder.current?.id===id&&currentOrder.current.version===version&&result.version===version){setHistory(rows=>[...rows,...result.history.filter(e=>!rows.some(r=>r.id===e.id))]);setHistoryBefore(result.history_before_version);}})}>Ver historia anterior</button>}
   </section>
  </section>}
 </article>;
}
