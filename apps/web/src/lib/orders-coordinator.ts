import { OperatorError, request, Session, clearOperatorState } from './operations-api';
import { Json, OrderAction, Payload, Receipt, Rejection, OrderRejected, normalizeOrderPayload, orderActions, uuid, validReceipt } from './orders-api';
import { paymentsPendingKey } from './payments-api';

export const ordersPendingKey='mira-orders01-pending-v1';
export const ordersLock='mira-orders01-writer-v1';
export type OrderPending={version:1;actorId:string;operationId:string;action:OrderAction;payload:Payload;context:string;rejection?:Rejection};
export function canonical(value:Json):string{if(Array.isArray(value))return '['+value.map(canonical).join(',')+']';if(value!==null&&typeof value==='object')return '{'+Object.keys(value).sort().map(k=>JSON.stringify(k)+':'+canonical(value[k])).join(',')+'}';return JSON.stringify(value);}
export async function orderFingerprint(actorId:string,action:OrderAction,payload:Payload){const bytes=new TextEncoder().encode(canonical({actor_id:actorId,action,payload}));return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),n=>n.toString(16).padStart(2,'0')).join('');}
export function parseOrderPending(raw:string|null):OrderPending|null{
 if(!raw||raw.length>24000)return null;
 try{const p=JSON.parse(raw);if(p?.version!==1||typeof p.actorId!=='string'||!/^[1-9][0-9]{0,18}$/.test(p.actorId)||!uuid(p.operationId)||!orderActions.includes(p.action)||typeof p.context!=='string'||p.context.length>100)return null;
  const payload=normalizeOrderPayload(p.action,p.payload);if(canonical(payload)!==canonical(p.payload))return null;return {...p,payload};
 }catch{return null;}
}
export function readOrderPending(){try{return localStorage.getItem(ordersPendingKey);}catch{return 'STORAGE_UNAVAILABLE';}}
export function subscribeOrderPending(callback:()=>void){const changed=(event:StorageEvent)=>{if(event.key===ordersPendingKey||event.key===null)callback();};window.addEventListener('storage',changed);window.addEventListener(ordersPendingKey,callback);return()=>{window.removeEventListener('storage',changed);window.removeEventListener(ordersPendingKey,callback);};}
function store(value:OrderPending|null){if(value)localStorage.setItem(ordersPendingKey,JSON.stringify(value));else localStorage.removeItem(ordersPendingKey);window.dispatchEvent(new Event(ordersPendingKey));}
async function freshActor(id:string){const s=await request<Session>('/auth/session');if(!s.authenticated||s.actor_id!==id){clearOperatorState();window.dispatchEvent(new Event('mira-session-ended'));throw new OperatorError('authentication_required');}}
async function locked<T>(work:()=>Promise<T>){if(!navigator.locks)throw new OperatorError('orders_coordination_unavailable');return navigator.locks.request(ordersLock,{ifAvailable:true},async lock=>{if(!lock)throw new OperatorError('orders_pending');return work();});}
export async function matchesOrderReceipt(p:OrderPending,r:Receipt|Rejection){return r.operation_id===p.operationId&&r.actor_id===p.actorId&&r.action===p.action&&canonical(r.request)===canonical(p.payload)&&r.request_sha256===await orderFingerprint(p.actorId,p.action,p.payload);}
function stillCurrent(p:OrderPending){const current=parseOrderPending(readOrderPending());if(current?.operationId!==p.operationId||current.actorId!==p.actorId||current.action!==p.action||current.context!==p.context||canonical(current.payload)!==canonical(p.payload))throw new OperatorError('orders_pending_changed',undefined,true);}
export async function writeOrder(actorId:string,action:OrderAction,payload:unknown,context:string,send:(id:string,payload:Payload)=>Promise<Receipt>,accept:(receipt:Receipt)=>Promise<void>|void){
 if(!/^[1-9][0-9]{0,18}$/.test(actorId)||typeof context!=="string"||context.length>100)throw new OperatorError("orders_coordination_unavailable");
 const normalized=normalizeOrderPayload(action,payload);
 return locked(async()=>{
  await freshActor(actorId);if(readOrderPending()||localStorage.getItem(paymentsPendingKey))throw new OperatorError('orders_pending');
  const p:OrderPending={version:1,actorId,operationId:crypto.randomUUID(),action,payload:normalized,context};
  store(p); // Failure to persist prevents transmission, never a transient-only UUID.
  stillCurrent(p);
  let receipt:Receipt;
  try{receipt=await send(p.operationId,p.payload);}
  catch(error){if(error instanceof OrderRejected&&await matchesOrderReceipt(p,error.rejection)){stillCurrent(p);store({...p,rejection:error.rejection});}throw error;}
  await freshActor(actorId);stillCurrent(p);
  if(!validReceipt(receipt)||!await matchesOrderReceipt(p,receipt))throw new OperatorError('orders_receipt_mismatch',undefined,true);
  await accept(receipt);stillCurrent(p);store(null);return receipt;
 });
}
export async function recoverOrder(actorId:string,lookup:(id:string)=>Promise<Receipt>,accept:(receipt:Receipt)=>Promise<void>|void){
 return locked(async()=>{await freshActor(actorId);const p=parseOrderPending(readOrderPending());if(!p||p.actorId!==actorId)throw new OperatorError('orders_pending');const receipt=await lookup(p.operationId);await freshActor(actorId);stillCurrent(p);if(!validReceipt(receipt)||!await matchesOrderReceipt(p,receipt))throw new OperatorError('orders_receipt_mismatch',undefined,true);await accept(receipt);stillCurrent(p);store(null);return receipt;});
}
export async function acknowledgeOrderRejection(actorId:string){
 return locked(async()=>{await freshActor(actorId);const p=parseOrderPending(readOrderPending());if(!p||p.actorId!==actorId||p.rejection?.status!=='REJECTED'||!await matchesOrderReceipt(p,p.rejection))throw new OperatorError('orders_pending');stillCurrent(p);store(null);});
}
