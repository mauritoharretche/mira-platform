'use client';
import Link from 'next/link';
import {useEffect,useRef,useState,useSyncExternalStore} from 'react';
import {getSession,shopRequest,isRecord,shopMessage} from './api';
import {PriceDisplay,ErrorState} from './components';
import {checkoutProjection,checkoutReceipt,checkoutLabels,providerProfile,providerPendingKey,type CheckoutProjection} from './provider-checkout-contract';
import {initiateProviderCheckout,recoverProviderCheckout,readProviderCheckout,CheckoutSessionChanged} from './provider-checkout-coordinator';

export function ProviderCheckoutPanel({order}:{order:{id:string;version:string}}){
 const [value,setValue]=useState<CheckoutProjection|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[path,setPath]=useState<string|null>(null);
 const executing=useRef(false),generation=useRef(0),latest=useRef<CheckoutProjection|null>(null);
 const pendingRaw=useSyncExternalStore(callback=>{const changed=()=>callback();window.addEventListener('storage',changed);window.addEventListener('mira-provider-checkout',changed);return()=>{window.removeEventListener('storage',changed);window.removeEventListener('mira-provider-checkout',changed);};},()=>{try{return localStorage.getItem(providerPendingKey(order.id));}catch{return 'UNAVAILABLE';}},()=>null);
 useEffect(()=>()=>{generation.current++;},[order.id]);
 async function act(work:()=>Promise<CheckoutProjection>){
  if(executing.current)return;executing.current=true;const token=++generation.current;setBusy(true);setError('');
  try{const next=await work();if(token!==generation.current)return;if(latest.current?.owner_id===next.owner_id&&BigInt(next.version)<BigInt(latest.current.version))throw new Error('Stale checkout response');latest.current=next;setValue(next);}
  catch(e){if(token===generation.current){if(e instanceof CheckoutSessionChanged||latest.current?.state!=='REQUIRES_REVIEW'){latest.current=null;setValue(null);}setPath(null);setError(shopMessage(e));}}
  finally{executing.current=false;if(token===generation.current)setBusy(false);}
 }
 async function read(){return act(()=>readProviderCheckout(order,undefined,latest.current));}
 async function initiate(){return act(async()=>{if(!value?.can_start||pendingRaw!==null)throw new Error('A new checkout is not authorized');const result=await initiateProviderCheckout({id:order.id,version:value.version});setPath(result.receipt.checkout_path);window.location.assign(result.receipt.checkout_path);return result.projection;});}
 async function recover(){return act(async()=>{const result=await recoverProviderCheckout(order,undefined,latest.current);setPath(result.receipt.checkout_path);return result.projection;});}
 return <section className="shop-provider-checkout" aria-labelledby="provider-title" aria-busy={busy}>
  <p className="shop-eyebrow">Proveedor ficticio · Sin cobros reales</p><h2 id="provider-title">Checkout y verificación de pago</h2>
  <p>El retorno del navegador no acredita dinero. La conciliación interna verifica el resultado; una captura no autoriza una entrega.</p>
  {error&&<ErrorState>{error}</ErrorState>}
  <p role="status" className="shop-feedback">{value?(value.state==='READY'&&!value.can_start?'El inicio no está habilitado en el estado vigente. Podés consultar.':checkoutLabels[value.state]):'Consultá el estado antes de iniciar una operación.'}</p>
  {value&&<><PriceDisplay amount={value.amount_ars}/><p>Reserva original hasta {new Date(value.reservation_expires_at).toLocaleString('es-AR')}. El plazo mostrado no sustituye el estado efectivo verificado.</p></>}
  <div className="shop-actions"><button disabled={busy} onClick={()=>void read()}>Consultar estado de checkout</button>
  {value?.can_start&&<button disabled={busy||pendingRaw!==null} onClick={()=>void initiate()}>Iniciar checkout ficticio</button>}
  {pendingRaw!==null&&<button disabled={busy} onClick={()=>void recover()}>Consultar operación de checkout</button>}</div>
  {path&&<Link className="shop-button-secondary" href={path}>Ver la experiencia ficticia de esta operación</Link>}
 </section>;
}

export function FictionalCheckout({operationId}:{operationId:string}){
 const [value,setValue]=useState<CheckoutProjection|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const executing=useRef(false),generation=useRef(0);
 useEffect(()=>()=>{generation.current++;},[operationId]);
 async function load(){
  if(executing.current)return;executing.current=true;const token=++generation.current;setBusy(true);setError('');
  try{const session=await getSession(),data=await shopRequest('/checkout-operations/'+operationId);
   if(!isRecord(data)||!isRecord(data.receipt)||typeof data.receipt.order_id!=='string'||typeof data.receipt.expected_version!=='string')throw new Error('Invalid receipt');
   const pending={format:1 as const,profile:providerProfile,owner:session.owner_id,order:data.receipt.order_id,operation:operationId,version:data.receipt.expected_version};
   checkoutReceipt(data.receipt,pending);const projection=checkoutProjection(data.projection,session.owner_id,pending.order);
   const after=await getSession();if(after.owner_id!==session.owner_id)throw new Error('Session changed');if(token===generation.current)setValue(projection);
  }catch(e){if(token===generation.current){setValue(null);setError(shopMessage(e));}}finally{executing.current=false;if(token===generation.current)setBusy(false);}
 }
 return <article className="shop-provider-checkout"><header className="shop-page-heading"><p className="shop-eyebrow">Experiencia local aislada</p><h1>Checkout ficticio</h1><p>No es Mercado Pago. No hay cobros reales ni datos de tarjetas. Esta página no decide ni acredita un pago.</p></header>
  <button disabled={busy} onClick={()=>void load()}>Consultar esta operación ficticia</button>{error&&<ErrorState>{error}</ErrorState>}
  <p role="status">{value?checkoutLabels[value.state]:'La sesión original debe verificar esta operación.'}</p>
  {value&&<><PriceDisplay amount={value.amount_ars}/><p>El resultado se obtiene de la conciliación interna, incluso si cerrás esta página.</p><Link className="shop-button" href={'/tienda/pedidos/'+value.order_id}>Volver a mi pedido</Link></>}
 </article>;
}
