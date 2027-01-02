'use client';
import { ProviderCheckoutPanel } from './provider-checkout';
import { GuestPayment } from './guest-payment';
import { acceptsOrderRead } from './payment-contract';
import Link from 'next/link';
import { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { DraftLine, parseCart, readCart, saveCart, subscribeCart } from './cart';
import { channel, CustomerOrder, Estimate, getCustomerOrder, getEstimate, getSession, lookup, Quote, Receipt, send, Session, shopMessage, startSession, states, validCustomerOrder, validQuote } from './api';
import { parsePending, readPending, recover, subscribePending, write } from './pending';
import { AvailabilityIndicator, ConflictNotice, EmptyState, ErrorState, OrderTimeline, PriceDisplay, QuantityTicket, QuoteSummary, RecoveryNotice } from './components';
import { canonical } from '@/lib/orders-coordinator';

type Checked={draft:DraftLine;estimate:Estimate|null;error:boolean};
export function CartLine({row,onRemove,onAccept}:{row:Checked;onRemove:()=>void;onAccept:()=>void}){
 const value=row.estimate;const changed=value&&(value.variant.price_revision_id!==row.draft.price_revision_id||value.publication_version!==row.draft.policy_version);
 return <li className="shop-cart-line">{value?<><Link href={'/tienda/productos/'+value.slug}><h2>{value.title}</h2></Link><p>{value.variant.title}</p><QuantityTicket estimate={value}/><AvailabilityIndicator available={value.variant.requestable===true}/>{changed&&<ConflictNotice><p>El precio o la configuración comercial cambió desde que elegiste este producto. Conservamos tu cantidad.</p><button type="button" onClick={onAccept}>Revisé este precio y esta cantidad</button></ConflictNotice>}</>:<ErrorState>No se pudo validar esta línea. Sigue en el borrador con cantidad {row.draft.quantity} {row.draft.unit}; no se sustituye ni se confirma.</ErrorState>}<button type="button" className="shop-button-secondary" onClick={onRemove}>Quitar esta línea del carrito</button></li>;
}
export function FulfillmentSelector({value,onChange,disabled}:{value:string;onChange:(v:string)=>void;disabled:boolean}){return <fieldset disabled={disabled}><legend>¿Cómo sería la entrega de esta prueba?</legend><label><input type="radio" name="fulfillment" value="PICKUP" checked={value==='PICKUP'} onChange={()=>onChange('PICKUP')}/>Retiro ficticio</label><label><input type="radio" name="fulfillment" value="DELIVERY" checked={value==='DELIVERY'} onChange={()=>onChange('DELIVERY')}/>Entrega ficticia</label><p>Sin dirección, franjas horarias, tarifas ni cobro. No se prepara una entrega comercial real.</p></fieldset>;}
export function StorefrontCart({checkout=false,providerCheckout=false}:{checkout?:boolean;providerCheckout?:boolean}){
 const raw=useSyncExternalStore(subscribeCart,readCart,()=>null);const lines=parseCart(raw);
 const pendingRaw=useSyncExternalStore(subscribePending,readPending,()=>null);const pending=parsePending(pendingRaw);
 const [validation,setValidation]=useState<{key:string|null;rows:Checked[]}|null>(null);const [refresh,setRefresh]=useState(0);
 const [session,setSession]=useState<Session|null>(null),[sessionRead,setSessionRead]=useState(false),[sessionUncertain,setSessionUncertain]=useState(false);
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[status,setStatus]=useState('');const executing=useRef(false);
 const [quote,setQuote]=useState<Quote|null>(null),[method,setMethod]=useState('PICKUP'),[review,setReview]=useState(false);
 const [confirmed,setConfirmed]=useState<CustomerOrder|null>(null),[recent,setRecent]=useState<{id:string;state:string}[]>([]);
 useEffect(()=>{
  let current=true;const controller=new AbortController();const draft=parseCart(raw);
  if(draft!==null)Promise.all(draft.map(async line=>{try{const estimate=await getEstimate(line.variant_id,line.quantity,line.unit,controller.signal);if(estimate.product_id!==line.product_id)throw new Error();return {draft:line,estimate,error:false};}catch{return {draft:line,estimate:null,error:true};}})).then(rows=>{if(current)setValidation({key:raw,rows});});
  return()=>{current=false;controller.abort();};
 },[raw,refresh]);
 useEffect(()=>{if(!checkout)return;let current=true;getSession().then(value=>{if(current)setSession(value);}).catch(()=>{}).finally(()=>{if(current)setSessionRead(true);});return()=>{current=false;};},[checkout]);
 const rows=validation?.key===raw?validation.rows:null;
 const valid=!!lines?.length&&rows!==null&&rows.every(row=>!row.error&&row.estimate?.variant.requestable&&row.estimate.variant.price_revision_id===row.draft.price_revision_id&&row.estimate.publication_version===row.draft.policy_version);
 const blocked=pendingRaw!==null;
 async function act(fn:()=>Promise<void>){if(executing.current)return;executing.current=true;setBusy(true);setError('');setStatus('');try{await fn();}catch(e){setError(shopMessage(e));}finally{executing.current=false;setBusy(false);}}
 function editCart(next:DraftLine[]){try{saveCart(next);setQuote(null);setReview(false);}catch(e){setError(shopMessage(e));}}
 async function accept(receipt:Receipt){
  if(receipt.outcome==='REJECTED'){setQuote(null);setReview(false);setStatus('El servidor registró el rechazo de esta operación concreta. El borrador se conserva. Revisá los cambios y solicitá otra cotización sólo por decisión explícita.');return;}
  if(receipt.action==='quote'&&validQuote(receipt.result)){setQuote(receipt.result);setReview(false);setStatus('Cotización confirmada por la identidad de operación. Todavía no reserva stock.');}
  else if(receipt.action==='create'&&validCustomerOrder(receipt.result)){
   setConfirmed(receipt.result);setQuote(null);setReview(false);
   const current=parseCart(readCart());const requestLines=receipt.result.lines.map(l=>({variant_id:l.variant_id,quantity:l.quantity,unit:l.unit}));
   if(current&&canonical({lines:current.map(l=>({variant_id:l.variant_id,quantity:l.quantity,unit:l.unit})).sort((a,b)=>a.variant_id.localeCompare(b.variant_id))})===canonical({lines:requestLines.sort((a,b)=>a.variant_id.localeCompare(b.variant_id))}))saveCart([]);
   setStatus('Pedido ficticio reservado una sola vez. Consultá su estado; no se realizó ningún cobro.');
  }
 }
 async function recoverPending(){if(!session)return;await recover(session.owner_id,lookup,accept);}
 return <div className="shop-cart" aria-busy={busy}><header className="shop-page-heading"><p className="shop-eyebrow">{checkout?'Un último repaso':'Tu despensa, en edición'}</p><h1>{checkout?'Revisá antes de confirmar':'Mi carrito'}</h1><p>El carrito no reserva stock. El precio, la publicación y la disponibilidad vuelven a validarse en el servidor.</p></header>
  {error&&<ErrorState>{error}</ErrorState>}<p role="status" className="shop-feedback">{status}</p>
  {blocked&&<RecoveryNotice>{pending?<><p>Acción pendiente: {pending.action==='quote'?'cotización':'confirmación de pedido'} · <code>{pending.operationId}</code></p>{session?.owner_id===pending.ownerId?<button disabled={busy} onClick={()=>void act(recoverPending)}>Consultar operación pendiente</button>:<p>La sesión responsable no está disponible. No se elimina esta identidad ni se permite otro envío. Retomá la sesión original o solicitá revisión autorizada.</p>}</>:<p>El registro no se puede interpretar. No lo borres para reenviar: requiere revisión autorizada.</p>}</RecoveryNotice>}
  {confirmed&&<section className="shop-summary" aria-label="Pedido confirmado"><h2>Pedido ficticio confirmado</h2>{confirmed.web_payment&&<p>{confirmed.payment_profile?'Abrí tu pedido para iniciar el checkout del proveedor ficticio. No autoriza una entrega.':'Abrí tu pedido para simular el pago completo antes de la entrega.'}</p>}<p>{states[confirmed.state]} · <PriceDisplay amount={confirmed.total_ars}/></p><Link className="shop-button" href={'/tienda/pedidos/'+confirmed.id}>Ver mi pedido registrado</Link></section>}
  {lines===null?<section><ErrorState>El carrito guardado no es válido o el almacenamiento está bloqueado. No se enviarán sus datos. La operación pendiente se conserva aparte.</ErrorState><button type="button" className="shop-button-secondary" onClick={()=>editCart([])}>Eliminar sólo el borrador inválido</button></section>:!lines.length?confirmed?null:<EmptyState title="Tu carrito tiene lugar para algo bueno"><p>Explorá los productos publicados y elegí una cantidad.</p><Link href="/tienda/buscar" className="shop-button">Explorar la despensa</Link></EmptyState>:<>
   {!rows?<p role="status">Verificando cada línea del carrito…</p>:<ul className="shop-cart-lines">{rows.map((row,index)=><CartLine key={row.draft.variant_id} row={row} onRemove={()=>editCart(lines.filter((_,i)=>i!==index))} onAccept={()=>{if(row.estimate)editCart(lines.map((l,i)=>i===index?{...l,price_revision_id:row.estimate!.variant.price_revision_id,policy_version:row.estimate!.publication_version}:l));}}/>)}</ul>}
   <div className="shop-actions"><button type="button" className="shop-button-secondary" disabled={busy} onClick={()=>{setQuote(null);setReview(false);setRefresh(n=>n+1);}}>Volver a consultar el carrito</button><button type="button" className="shop-button-secondary" onClick={()=>editCart([])}>Vaciar borrador del carrito</button></div>
   {!checkout&&valid&&<Link className="shop-button" href="/tienda/checkout">Revisar y cotizar</Link>}
  </>}
  {checkout&&<section className="shop-checkout" aria-label="Confirmación ficticia">
   {!session?<><h2>Una sesión ficticia, sin datos personales</h2><p>No te pedimos nombre, dirección ni información de pago. La identidad se establece en el servidor y queda separada de las cuentas del operador.</p><button className="shop-button-secondary" disabled={busy} onClick={()=>void act(async()=>{setSession(await getSession());setSessionUncertain(false);})}>Consultar sesión ficticia existente</button><button disabled={busy||!sessionRead||blocked||sessionUncertain} onClick={()=>void act(async()=>{try{setSession(await startSession());setStatus('Sesión ficticia iniciada. Revisá el carrito antes de cotizar.');}catch(e){setSessionUncertain(true);throw e;}})}>Empezar sesión ficticia</button>{sessionUncertain&&<p>La creación de sesión no se verificó. Consultá la sesión existente; no se inicia otra automáticamente.</p>}</>:<>
    <p className="shop-muted">Sesión ficticia vigente hasta {new Date(session.expires_at).toLocaleTimeString('es-AR')}. Sin pago ni entrega comercial real.</p>
    <button className="shop-button-secondary" disabled={busy} onClick={()=>void act(async()=>{setSession(await getSession());const {shopRequest,isRecord}=await import('./api');const page=await shopRequest('/orders');if(isRecord(page)&&Array.isArray(page.items))setRecent(page.items.filter(v=>isRecord(v)&&typeof v.id==='string'&&typeof v.state==='string') as {id:string;state:string}[]);})}>Consultar mis pedidos registrados</button>
    {recent.length>0&&<ul>{recent.map(o=><li key={o.id}><Link href={'/tienda/pedidos/'+o.id}>Pedido {o.id.slice(0,8)} · {states[o.state]??'Registrado'}</Link></li>)}</ul>}
    <button disabled={busy||blocked||!valid||confirmed!==null} onClick={()=>void act(async()=>{setQuote(null);setReview(false);await write(session.owner_id,'quote',{lines:lines!.map(({variant_id,quantity,unit})=>({variant_id,quantity,unit}))},(id,payload)=>send('quote',id,payload),accept);})}>Solicitar cotización del servidor</button>
   </>}
   {providerCheckout&&<p className="shop-feedback">Proveedor ficticio local. Sin contactos ni cobros reales.{session&&session.provider_checkout_enabled!==true?' Este contexto no permite iniciar el checkout.':''}</p>}
   {!providerCheckout&&session?.provider_checkout_enabled===true&&<Link className="shop-button-secondary" href="/tienda/checkout/proveedor-ficticio">Elegir el recorrido del proveedor ficticio</Link>}
   {quote&&<><QuoteSummary quote={quote}/><p>{providerCheckout?'Después de reservar, abrí tu pedido e iniciá el checkout ficticio. La conciliación no habilita entrega externa.':'Después de reservar, simulá el pago del total en tu pedido. Es necesario para registrar la entrega.'}</p><FulfillmentSelector value={method} onChange={value=>{setMethod(value);setReview(false);}} disabled={busy||blocked}/><label className="shop-check"><input type="checkbox" checked={review} disabled={busy||blocked} onChange={e=>setReview(e.target.checked)}/>Revisé esta cotización, sus cantidades y el carácter ficticio de la entrega</label>
    <button disabled={busy||blocked||!review||!session||quote.state!=='QUOTED'||(providerCheckout&&session.provider_checkout_enabled!==true)} onClick={()=>void act(async()=>{if(Date.now()>=Date.parse(quote.expires_at)){setReview(false);setError('La cotización venció. Revisá el carrito y solicitá una nueva por decisión explícita.');return;}await write(session!.owner_id,'create',{quote_id:quote.id,channel,method},(id,payload)=>send('create',id,payload,providerCheckout),accept,providerCheckout?'FICTIONAL_PROVIDER_CHECKOUT_V1':undefined);})}>Confirmar pedido ficticio y reservar</button></>}
  </section>}
 </div>;
}

export function CustomerOrderDetail({id}:{id:string}){
 const [order,setOrder]=useState<CustomerOrder|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const generation=useRef(0);const current=useRef<CustomerOrder|null>(null);
 const owner=useRef<string|null>(null);
 useEffect(()=>()=>{generation.current++;},[id]);
 async function load(before:string|null=null){
  const token=++generation.current;setBusy(true);setError('');
  try{
   const session=await getSession();
   if(token!==generation.current)return;
   if(owner.current!==session.owner_id){current.current=null;setOrder(null);owner.current=session.owner_id;}
   const result=await getCustomerOrder(id,before);
   const after=await getSession();
   if(after.owner_id!==session.owner_id)throw new Error('Guest session changed');
   if(token===generation.current){
    if(!acceptsOrderRead(current.current,result))return;
    if(before&&current.current?.version!==result.version){setError('El pedido cambió. Consultá su estado actual antes de cargar historia previa.');return;}
    const value=before&&current.current?.version===result.version?{...result,history:[...current.current.history,...result.history.filter(e=>!current.current!.history.some(prior=>prior.version===e.version))]}:result;
    current.current=value;setOrder(value);
   }
  }catch(e){if(token===generation.current){current.current=null;setOrder(null);setError(shopMessage(e));}}
  finally{if(token===generation.current)setBusy(false);}
 }

 return <article><header className="shop-page-heading"><p className="shop-eyebrow">Tu pedido, con claridad</p><h1>Pedido ficticio</h1><p className="shop-identifier">{id}</p></header><button disabled={busy} onClick={()=>void load()}>Consultar estado de mi pedido</button>{error&&<ErrorState>{error}</ErrorState>}{order?.id===id&&<><section className="shop-summary"><h2>{states[order.state]}</h2><p>{order.method==='PICKUP'?'Retiro ficticio':'Entrega ficticia'} · Sin dinero real</p><PriceDisplay amount={order.total_ars}/><p>{order.notice}</p><p>Reserva hasta {new Date(order.reservation_expires_at).toLocaleString('es-AR')}. Consultar no extiende el plazo.</p>{order.effective_state!==order.state&&<ConflictNotice><p>Estado efectivo: {states[order.effective_state]}. La reserva ya no permite la entrega. El operador debe conciliarla explícitamente.</p></ConflictNotice>}<ul>{order.lines.map(l=><li key={l.id}><strong>{l.storefront.title} · {l.storefront.variant.title}</strong><p>{l.quantity} {l.unit} · <PriceDisplay amount={l.amount_ars}/></p></li>)}</ul></section>{order.payment_profile==='FICTIONAL_PROVIDER_CHECKOUT_V1'?<ProviderCheckoutPanel key={order.id} order={order}/>:<GuestPayment key={order.id} order={order} refresh={()=>load()}/>}<OrderTimeline order={order}/>{order.history_before_version&&<button disabled={busy} onClick={()=>void load(order.history_before_version)}>Ver historia anterior</button>}</>}</article>;
}
