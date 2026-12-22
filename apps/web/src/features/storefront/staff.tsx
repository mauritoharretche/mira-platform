'use client';
import { fundingLabels } from './payment-contract';
import { useRef, useState, useSyncExternalStore } from 'react';
import { useOperator } from '@/components/operations-shell';
import { PreparationCard } from '@/components/orders-workspace';
import { OperatorError, request, Session, ReadGeneration, formatPriceARS } from '@/lib/operations-api';
import { canonical } from '@/lib/orders-coordinator';
import { normalizeOrderPayload, Order, OrderAction, Payload, uuid, validOrder, stateLabel } from '@/lib/orders-api';
import { channel, isRecord } from './api';

const key='mira-web01-staff-pending-v1',lockName='mira-web01-staff-writer-v1';
type Pending={actor:string;owner:string;operationId:string;action:OrderAction;payload:Payload;channel:typeof channel};
function pendingRaw(){try{return localStorage.getItem(key);}catch{return 'UNAVAILABLE';}}
function parse(raw:string|null):Pending|null{if(!raw||raw.length>20000)return null;try{const p=JSON.parse(raw);if(!/^\d{1,19}$/.test(p.actor)||!uuid(p.owner)||!uuid(p.operationId)||p.channel!==channel||!['prepare','ready','fulfill','cancel','reconcile'].includes(p.action)||canonical(normalizeOrderPayload(p.action,p.payload))!==canonical(p.payload))return null;return p;}catch{return null;}}
function store(p:Pending|null){if(p)localStorage.setItem(key,JSON.stringify(p));else localStorage.removeItem(key);window.dispatchEvent(new Event(key));}
function subscribe(cb:()=>void){const storage=(e:StorageEvent)=>{if(e.key===key||e.key===null)cb();};window.addEventListener('storage',storage);window.addEventListener(key,cb);return()=>{window.removeEventListener('storage',storage);window.removeEventListener(key,cb);};}
async function fresh(actor:string){const session=await request<Session>('/auth/session');if(!session.authenticated||session.actor_id!==actor)throw new OperatorError('authentication_required');}
async function get(id:string):Promise<Order>{const order=await request<unknown>('/customer-orders/'+id);if(!validOrder(order,channel)||order.id!==id)throw new OperatorError('invalid_response');return order;}

export function CustomerOrdersWorkspace(){
 const session=useOperator(),actor=session.actor_id??'';const can=(a:string)=>session.capabilities.includes('orders.customer_'+a);
 const raw=useSyncExternalStore(subscribe,pendingRaw,()=>null),pending=parse(raw);const [order,setOrder]=useState<Order|null>(null);
 const [page,setPage]=useState<{id:string;state:string}[]>([]),[id,setId]=useState(''),[reason,setReason]=useState('');
 const [busy,setBusy]=useState(false),[message,setMessage]=useState(''),[error,setError]=useState('');const executing=useRef(false),reads=useRef(new ReadGeneration()),current=useRef<Order|null>(null),selected=useRef('');
 function adopt(value:Order){if(selected.current&&selected.current!==value.id)return;if(current.current?.id===value.id&&BigInt(current.current.version)>BigInt(value.version))return;selected.current=value.id;current.current=value;setOrder(value);}
 async function act(work:()=>Promise<void>){if(executing.current)return false;executing.current=true;setBusy(true);setError('');setMessage('');try{await work();return true;}catch{setError('No se pudo verificar el resultado. Conservá el borrador y la identidad pendiente; no reenvíes una escritura incierta. Una consulta ausente no prueba que falló.');return false;}finally{executing.current=false;setBusy(false);}}
 async function readOrder(value:string){if(!uuid(value))throw new OperatorError('invalid_input');selected.current=value;current.current=null;setOrder(null);const generation=reads.current.begin();const result=await get(value);if(reads.current.accepts(generation)&&selected.current===value)adopt(result);}
 async function operate(action:OrderAction,extra:Payload={}){
  if(!order||raw!==null)return false;
  const captured=order;
  return act(async()=>{
   if(!navigator.locks)throw new OperatorError('coordination_unavailable');
   await navigator.locks.request(lockName,{ifAvailable:true},async lock=>{
    if(!lock||pendingRaw()!==null)throw new OperatorError('pending');await fresh(actor);
    const p:Pending={actor,owner:captured.actor_id.slice(6),operationId:crypto.randomUUID(),action,
     payload:normalizeOrderPayload(action,{order_id:captured.id,expected_version:captured.version,...extra}),channel};
    if(!uuid(p.owner))throw new OperatorError('invalid_response');store(p);reads.current.invalidate();
    const csrf=await request<{csrf_token:string}>('/auth/csrf');
    const receipt=await request<unknown>(`/customer-orders/${captured.id}/${action}`,{method:'POST',headers:{'Content-Type':'application/json','X-CSRFToken':csrf.csrf_token},body:JSON.stringify({operation_id:p.operationId,payload:p.payload})});
    await accept(p,receipt);
   });
  });
 }
 async function accept(p:Pending,value:unknown){
  await fresh(actor);if(pendingRaw()!==JSON.stringify(p)||!isRecord(value)||value.operation_id!==p.operationId||value.channel!==channel||value.owner_id!==p.owner||value.actor_id!==p.actor||value.action!==p.action||!isRecord(value.request)||canonical(value.request as Payload)!==canonical(p.payload))throw new OperatorError('receipt_mismatch');
  if(value.outcome==='COMMITTED'&&validOrder(value.result,channel)&&value.result.id===p.payload.order_id){adopt(value.result);setMessage('Operación de cliente confirmada. Quedó registrada a nombre del operador. No se movió dinero real.');}
  else if(value.outcome==='REJECTED'&&isRecord(value.result)&&['limited','conflict','rejected'].includes(String(value.result.code))){setMessage('Rechazo definitivo registrado. Conservamos el borrador; consultá el estado y decidí explícitamente la siguiente operación.');}
  else throw new OperatorError('invalid_response');
  if(pendingRaw()!==JSON.stringify(p))throw new OperatorError('pending_changed');store(null);
 }
 const active=order?.reservation.effective_state==='ACTIVE'&&!['FULFILLED','CANCELLED','EXPIRED','INVALIDATED'].includes(order.state);
 return <article className="orders-workspace"><header className="workspace-heading"><p className="eyebrow">Libro operativo · Tienda aislada</p><h1>Pedidos de clientes ficticios</h1><p>Propietario invitado separado del operador real. Los pedidos nuevos requieren pago simulado completo para su entrega.</p></header>{error&&<p role="alert">{error}</p>}<p role="status">{message}</p>
 {raw!==null&&<section className="orders-pending" aria-label="Operación de cliente pendiente"><h2>Resultado pendiente · no reenviar</h2><p>Se conserva la identidad antes del POST. No se elimina por cerrar o cambiar de pedido.</p>{pending?.actor===actor&&can('recover')?<button disabled={busy} onClick={()=>void act(async()=>{if(!navigator.locks)throw new OperatorError('coordination_unavailable');await navigator.locks.request(lockName,{ifAvailable:true},async lock=>{if(!lock)throw new OperatorError('pending');await fresh(actor);const result=await request<unknown>('/customer-orders/operations/'+pending.operationId);await accept(pending,result);});})}>Consultar operación de cliente pendiente</button>:<p>Retomá la cuenta responsable o solicitá revisión autorizada. No se borra esta identidad.</p>}</section>}
 {can('read')?<section className="panel"><h2>Registro del canal ficticio</h2><button disabled={busy} onClick={()=>void act(async()=>{const result=await request<unknown>('/customer-orders');if(!isRecord(result)||!Array.isArray(result.items)||result.items.length>50||!result.items.every(r=>isRecord(r)&&uuid(r.id)&&Object.hasOwn(stateLabel,String(r.state))))throw new OperatorError('invalid_response');setPage(result.items as {id:string;state:string}[]);})}>Consultar pedidos de clientes</button><ul className="orders-list">{page.map(o=><li key={o.id}><button disabled={busy} className="button-quiet" onClick={()=>void act(()=>readOrder(o.id))}>{o.id} · {stateLabel[o.state as keyof typeof stateLabel]}</button></li>)}</ul><form onSubmit={e=>{e.preventDefault();void act(()=>readOrder(id));}}><label>Identidad del pedido de cliente<input value={id} onChange={e=>setId(e.target.value)} maxLength={36} required/></label><button disabled={busy}>Abrir pedido de cliente</button></form></section>:<p>Sin permiso para consultar pedidos de clientes.</p>}
 {order&&<section className="panel" aria-label="Detalle de pedido de cliente"><h2>{stateLabel[order.state]}</h2><p className="identifier">{order.id}</p><dl className="orders-facts"><div><dt>Versión</dt><dd>{order.version}</dd></div><div><dt>Total original</dt><dd>{formatPriceARS(order.total_ars)}</dd></div><div><dt>Reserva efectiva</dt><dd>{order.reservation.effective_state}</dd></div></dl><p>{order.notice}</p>{order.web_payment&&<p role="status">{fundingLabels[order.web_payment]}</p>}{order.effective_state!==order.state&&<p role="alert">La reserva no permite entrega: conciliá explícitamente.</p>}
 <button className="button-quiet" disabled={busy} onClick={()=>void act(async()=>{const result=await get(order.id);adopt(result);})}>Actualizar pedido de cliente</button>
 {order.lines.map(line=><section key={line.id}><h3>{line.commercial.product_name} · {line.commercial.variant_label}</h3><p>Solicitado {line.quantity} {line.unit} · Importe {formatPriceARS(line.amount_ars)}</p>{order.reservation.allocations.filter(a=>a.variant_id===line.variant_id).map(a=>can('prepare')&&active?<PreparationCard key={a.id} line={line} allocation={a} disabled={busy||raw!==null} onPrepare={extra=>operate('prepare',extra)}/>:<p key={a.id}>Asignación registrada de {a.base_quantity} unidades base. Sin permiso o sin vigencia para preparar.</p>)}</section>)}
 <div className="orders-actions">{can('ready')&&<button disabled={busy||raw!==null||!active||order.state!=='PREPARING'} onClick={()=>void operate('ready')}>Marcar pedido de cliente listo</button>}{can('fulfill')&&<button disabled={busy||raw!==null||!active||order.state!=='READY'||(order.web_payment!==undefined&&order.web_payment!=='COVERED')} onClick={()=>void operate('fulfill')}>{order.web_payment?'Registrar entrega con pago simulado':'Registrar entrega ficticia de cliente sin cobro'}</button>}{can('reconcile')&&<button disabled={busy||raw!==null||['FULFILLED','CANCELLED','EXPIRED','INVALIDATED'].includes(order.state)} onClick={()=>void operate('reconcile')}>Conciliar pedido de cliente</button>}</div>
 {can('cancel')&&active&&<form onSubmit={e=>{e.preventDefault();void operate('cancel',{reason});}}><label>Motivo de cancelación del cliente<input value={reason} onChange={e=>setReason(e.target.value)} required maxLength={255}/></label><button disabled={busy||raw!==null}>Cancelar pedido de cliente</button></form>}
 <section><h3>Historia atribuida</h3><ol>{[...order.history].reverse().map(e=><li key={e.id}>{e.action} · actor {e.actor_id} · versión {e.version}</li>)}</ol></section></section>}
 </article>;
}
