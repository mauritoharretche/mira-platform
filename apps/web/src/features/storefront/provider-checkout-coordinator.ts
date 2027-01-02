import { getSession, getCustomerOrder, postGuest, shopRequest, isRecord } from './api';
import { writerLock, readPending } from './pending';
import { checkoutProjection, checkoutReceipt, parseProviderPending, providerPendingKey, providerProfile, type ProviderPending, type CheckoutProjection } from './provider-checkout-contract';
export type CheckoutIO={session:()=>Promise<{owner_id:string;expires_at:string;provider_checkout_enabled?:boolean}>;order:(id:string)=>Promise<{id:string;version:string;payment_profile?:string}>;post:(path:string,body:unknown)=>Promise<unknown>;get:(path:string)=>Promise<unknown>;read:(key:string)=>string|null;write:(key:string,value:string)=>void;uuid:()=>string;locked:<T>(work:()=>Promise<T>)=>Promise<T>;cartPending:()=>string|null};
type Order={id:string;version:string};
export class CheckoutSessionChanged extends Error {}
export function browserCheckoutIO():CheckoutIO{return {session:getSession,order:getCustomerOrder,post:postGuest,get:shopRequest,read:k=>localStorage.getItem(k),write:(k,v)=>{localStorage.setItem(k,v);window.dispatchEvent(new Event('mira-provider-checkout'));},uuid:()=>crypto.randomUUID(),cartPending:readPending,locked:async work=>{if(!navigator.locks)throw new Error('Coordination unavailable');return navigator.locks.request(writerLock,{ifAvailable:true},lock=>{if(!lock)throw new Error('Guest operation active');return work();});}};}
async function session(io:CheckoutIO,owner?:string){
 let value:Awaited<ReturnType<CheckoutIO['session']>>;
 try{value=await io.session();}catch{throw new CheckoutSessionChanged('Guest authority could not be verified');}
 if((owner!==undefined&&value.owner_id!==owner)||!Number.isFinite(Date.parse(value.expires_at))||Date.parse(value.expires_at)<=Date.now())throw new CheckoutSessionChanged('Guest session changed');
 return value;
}
function current(value:CheckoutProjection,order:Order,previous?:CheckoutProjection|null){
 if(BigInt(value.version)<BigInt(order.version)||(previous&&(previous.owner_id!==value.owner_id||BigInt(value.version)<BigInt(previous.version)||Date.parse(value.as_of)<Date.parse(previous.as_of))))throw new Error('Stale checkout projection');
 if(previous?.state==='REQUIRES_REVIEW'&&value.state!=='REQUIRES_REVIEW')throw new Error('Known financial review cannot be cleared by presentation');
 return value;
}
/** A read never creates an operation identity, pending record or provider request. */
export async function readProviderCheckout(order:Order,io:CheckoutIO=browserCheckoutIO(),previous?:CheckoutProjection|null){
 const before=await session(io,previous?.owner_id);
 const value=checkoutProjection(await io.get('/orders/'+order.id+'/checkout'),before.owner_id,order.id);
 await session(io,before.owner_id);return current(value,order,previous);
}
function verifiedResult(value:unknown,p:ProviderPending,order:Order,previous?:CheckoutProjection|null){
 if(!isRecord(value)||Object.keys(value).sort().join()!=='projection,receipt')throw new Error('Unverified checkout response');
 return {receipt:checkoutReceipt(value.receipt,p),projection:current(checkoutProjection(value.projection,p.owner,p.order),order,previous)};
}
/** Explicit first initiation: fresh server permission, no pending, persist before POST. */
export async function initiateProviderCheckout(order:Order,io:CheckoutIO=browserCheckoutIO()){
 return io.locked(async()=>{
  const before=await session(io),owner=before.owner_id,key=providerPendingKey(order.id);
  if(before.provider_checkout_enabled!==true||io.read(key)!==null||io.cartPending()!==null)throw new Error('A new checkout is not authorized');
  const observed=await io.order(order.id);
  if(observed.id!==order.id||observed.version!==order.version||observed.payment_profile!==providerProfile)throw new Error('Order profile or version changed');
  const eligible=await readProviderCheckout(order,io);
  if(eligible.owner_id!==owner||eligible.version!==order.version||!eligible.can_start||eligible.state!=='READY')throw new Error('Current checkout projection does not authorize a start');
  if((await session(io,owner)).provider_checkout_enabled!==true||io.read(key)!==null||io.cartPending()!==null)throw new Error('Checkout authority or pending state changed');
  const p:ProviderPending={format:1,profile:providerProfile,owner,order:order.id,operation:io.uuid(),version:order.version};
  const raw=JSON.stringify(p);io.write(key,raw);
  function unchanged(){if(io.read(key)!==raw)throw new Error('Pending identity changed');}unchanged();
  if((await session(io,owner)).provider_checkout_enabled!==true)throw new Error('Checkout disabled before send');
  unchanged();
  const value=await io.post('/orders/'+p.order+'/checkout',{operation_id:p.operation,payload:{expected_version:p.version}});
  await session(io,owner);unchanged();return verifiedResult(value,p,order,eligible);
 });
}
/** Recovery is GET-only even when the feature is disabled or no local identity exists. */
export async function recoverProviderCheckout(order:Order,io:CheckoutIO=browserCheckoutIO(),previous?:CheckoutProjection|null){
 return io.locked(async()=>{
  const before=await session(io,previous?.owner_id),key=providerPendingKey(order.id),raw=io.read(key);
  if(raw===null)throw new Error('No local checkout identity; consult the order without resending');
  const p=parseProviderPending(raw,before.owner_id,order.id);
  const value=await io.get('/checkout-operations/'+p.operation);
  await session(io,before.owner_id);if(io.read(key)!==raw)throw new Error('Pending identity changed');
  return verifiedResult(value,p,order,previous);
 });
}
