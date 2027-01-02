import { Payload, uuid } from '../../lib/orders-api';
import { canonical } from '../../lib/orders-coordinator';
import { channel, getSession, normalize, Receipt, ShopError, validReceipt } from './api';

export const pendingKey='mira-web01-pending-v1';
export const writerLock='mira-web01-writer-v1';
export type Pending={version:1|2;paymentProfile?:'FICTIONAL_PROVIDER_CHECKOUT_V1';ownerId:string;channel:typeof channel;action:'quote'|'create';operationId:string;payload:Payload};
export function parsePending(raw:string|null):Pending|null{
 if(!raw||raw.length>16000)return null;
 try{const p=JSON.parse(raw);if(![1,2].includes(p?.version)||!uuid(p.ownerId)||p.channel!==channel||!uuid(p.operationId)||!['quote','create'].includes(p.action)||Object.keys(p).sort().join()!==(p.version===1?'action,channel,operationId,ownerId,payload,version':'action,channel,operationId,ownerId,payload,paymentProfile,version')||(p.version===2&&(p.action!=='create'||p.paymentProfile!=='FICTIONAL_PROVIDER_CHECKOUT_V1')))return null;
  const normalized=normalize(p.action,p.payload);if(canonical(normalized)!==canonical(p.payload))return null;return p as Pending;
 }catch{return null;}
}
export function readPending(){try{return localStorage.getItem(pendingKey);}catch{return 'UNAVAILABLE';}}
export function subscribePending(callback:()=>void){const storage=(event:StorageEvent)=>{if(event.key===pendingKey||event.key===null)callback();};window.addEventListener('storage',storage);window.addEventListener(pendingKey,callback);return()=>{window.removeEventListener('storage',storage);window.removeEventListener(pendingKey,callback);};}
function store(p:Pending|null){if(p)localStorage.setItem(pendingKey,JSON.stringify(p));else localStorage.removeItem(pendingKey);window.dispatchEvent(new Event(pendingKey));}
async function fresh(owner:string){const session=await getSession();if(session.owner_id!==owner||Date.parse(session.expires_at)<=Date.now())throw new ShopError('session_required');}
async function locked<T>(work:()=>Promise<T>){if(!navigator.locks)throw new ShopError('coordination_unavailable');return navigator.locks.request(writerLock,{ifAvailable:true},async lock=>{if(!lock)throw new ShopError('pending');return work();});}
function unchanged(p:Pending){if(readPending()!==JSON.stringify(p))throw new ShopError('pending_changed',true);}
export function matches(p:Pending,r:Receipt){
 if(!validReceipt(r)||p.operationId!==r.operation_id||p.ownerId!==r.owner_id||r.channel!==p.channel||r.action!==p.action||canonical(p.payload)!==canonical(r.request))return false;
 if(r.outcome==='COMMITTED'){
  if(r.action==='create')return (p.version===2?('payment_profile' in r.result&&r.result.payment_profile===p.paymentProfile):!('payment_profile' in r.result))&& 'quote_id' in r.result&&r.result.quote_id===p.payload.quote_id&&'method' in r.result&&r.result.method===p.payload.method;
  if(!('lines' in r.result))return false;
  return canonical(normalize('quote',{lines:r.result.lines.map(l=>({variant_id:l.variant_id,quantity:l.quantity,unit:l.unit}))}))===canonical(p.payload);
 }
 return true;
}
export async function write(ownerId:string,action:Pending['action'],payload:unknown,send:(id:string,payload:Payload)=>Promise<Receipt>,accept:(value:Receipt)=>void|Promise<void>,paymentProfile?:'FICTIONAL_PROVIDER_CHECKOUT_V1'){
 if(paymentProfile&&action!=='create')throw new ShopError('invalid_input');
 if(!uuid(ownerId))throw new ShopError('session_required');const normalized=normalize(action,payload);
 return locked(async()=>{
  await fresh(ownerId);if(readPending()!==null)throw new ShopError('pending');
  const p:Pending={version:paymentProfile?2:1,...(paymentProfile?{paymentProfile}:{}),ownerId,channel,action,operationId:crypto.randomUUID(),payload:normalized};
  store(p);unchanged(p); // Durable identity precedes transmission; persistence failure prevents POST.
  const receipt=await send(p.operationId,p.payload);await fresh(ownerId);unchanged(p);
  if(!matches(p,receipt))throw new ShopError('receipt_mismatch',true);
  await accept(receipt);unchanged(p);store(null);return receipt;
 });
}
export async function recover(ownerId:string,lookup:(id:string)=>Promise<Receipt>,accept:(value:Receipt)=>void|Promise<void>){
 return locked(async()=>{
  await fresh(ownerId);const p=parsePending(readPending());if(!p||p.ownerId!==ownerId)throw new ShopError('pending');
  const receipt=await lookup(p.operationId);await fresh(ownerId);unchanged(p);if(!matches(p,receipt))throw new ShopError('receipt_mismatch',true);
  await accept(receipt);unchanged(p);store(null);return receipt;
 });
}
