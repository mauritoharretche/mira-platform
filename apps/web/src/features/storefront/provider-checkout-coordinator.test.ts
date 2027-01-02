import {describe,it,expect,vi} from 'vitest';
import {initiateProviderCheckout,recoverProviderCheckout,readProviderCheckout,type CheckoutIO} from './provider-checkout-coordinator';
import {providerProfile,providerPendingKey} from './provider-checkout-contract';
const owner='00000000-0000-4000-8000-000000000001',order='00000000-0000-4000-8000-000000000002',op='00000000-0000-4000-8000-000000000003';
function fixture(){
 const entries=new Map<string,string>();const response={receipt:{profile:providerProfile,owner_id:owner,order_id:order,operation_id:op,expected_version:'1',accepted:true,checkout_path:'/tienda/checkout-ficticio/'+op},projection:{profile:providerProfile,owner_id:owner,order_id:order,version:'2',amount_ars:'100.00',currency:'ARS',state:'PENDING',order_state:'RESERVED',can_start:false,reservation_expires_at:'2099-01-01T00:00:00Z',as_of:'2026-12-30T12:00:00Z'}};
 const ready={...response.projection,state:'READY',version:'1',can_start:true};
 const io:CheckoutIO={session:vi.fn(async()=>({owner_id:owner,expires_at:'2099-01-01T00:00:00Z',provider_checkout_enabled:true})),order:vi.fn(async()=>({id:order,version:'1',payment_profile:providerProfile})),post:vi.fn(async()=>response),get:vi.fn(async(path:string)=>path.startsWith('/checkout-operations/')?response:ready),read:k=>entries.get(k)??null,write:(k,v)=>{entries.set(k,v);},uuid:()=>op,locked:async work=>work(),cartPending:()=>null};return {io,entries,response,ready};
}
describe('guest provider recovery',()=>{
 it('persists before sending and uses GET exclusively on recovery',async()=>{const {io,entries}=fixture();await initiateProviderCheckout({id:order,version:'1'},io);expect(entries.has(providerPendingKey(order))).toBe(true);await recoverProviderCheckout({id:order,version:'2'},io);expect(io.post).toHaveBeenCalledTimes(1);expect(io.get).toHaveBeenCalledWith('/checkout-operations/'+op);});
 it('does not erase or resend an uncertain operation',async()=>{const {io,entries}=fixture();io.post=vi.fn(async()=>{throw new Error('lost');});await expect(initiateProviderCheckout({id:order,version:'1'},io)).rejects.toThrow();const saved=entries.get(providerPendingKey(order));await expect(initiateProviderCheckout({id:order,version:'1'},io)).rejects.toThrow();await recoverProviderCheckout({id:order,version:'1'},io);expect(entries.get(providerPendingKey(order))).toBe(saved);expect(io.post).toHaveBeenCalledTimes(1);});
 it('rejects wrong session, malformed receipt and stale projection without clearing identity',async()=>{const {io,entries,response}=fixture();response.receipt.owner_id=op;await expect(initiateProviderCheckout({id:order,version:'1'},io)).rejects.toThrow();expect(entries.size).toBe(1);response.receipt.owner_id=owner;response.projection.version='0';await expect(recoverProviderCheckout({id:order,version:'1'},io)).rejects.toThrow();io.session=vi.fn(async()=>({owner_id:op,expires_at:'2099-01-01T00:00:00Z'}));await expect(recoverProviderCheckout({id:order,version:'1'},io)).rejects.toThrow();expect(io.post).toHaveBeenCalledTimes(1);});
 it('never submits when storage, the shared writer lock or current profile is unsafe',async()=>{for(const scenario of ['storage','lock','profile','cart']){const {io}=fixture();if(scenario==='storage')io.write=()=>{throw new Error('unavailable');};if(scenario==='lock')io.locked=async()=>{throw new Error('locked');};if(scenario==='profile')io.order=async()=>({id:order,version:'1',payment_profile:'SIMULATOR'});if(scenario==='cart')io.cartPending=()=>'{pending}';await expect(initiateProviderCheckout({id:order,version:'1'},io)).rejects.toThrow();expect(io.post).not.toHaveBeenCalled();}});
});


describe('R01 initiation must require a fresh positive projection',()=>{
 it('does not POST or invent pending when can_start is false and pending is absent',async()=>{
  const {io,entries,ready}=fixture();ready.state='CREDITED';ready.can_start=false;
  await expect(initiateProviderCheckout({id:order,version:'1'},io)).rejects.toThrow();
  expect(io.post).not.toHaveBeenCalled();expect(entries.size).toBe(0);
 });
});


describe('R01 independent start and read-only recovery',()=>{
 it('every consultation with no local pending is GET-only without generating an identity',async()=>{
  for(const state of ['READY','PENDING','UNCERTAIN','CREDITED','CLOSED_UNPAID','EXPIRED','REQUIRES_REVIEW']){
   const {io,entries,ready}=fixture();ready.state=state;ready.can_start=state==='READY';io.uuid=vi.fn(()=>op);
   await readProviderCheckout({id:order,version:'1'},io);
   await expect(recoverProviderCheckout({id:order,version:'1'},io)).rejects.toThrow();
   expect(io.uuid).not.toHaveBeenCalled();expect(io.post).not.toHaveBeenCalled();expect(entries.size).toBe(0);
  }
 });
 it('rejects every non-eligible fresh projection on explicit initiation',async()=>{
  for(const state of ['PENDING','UNCERTAIN','CREDITED','CLOSED_UNPAID','EXPIRED','REQUIRES_REVIEW']){
   const {io,entries,ready}=fixture();ready.state=state;ready.can_start=false;io.uuid=vi.fn(()=>op);
   await expect(initiateProviderCheckout({id:order,version:'1'},io)).rejects.toThrow();
   expect(io.post).not.toHaveBeenCalled();expect(io.uuid).not.toHaveBeenCalled();expect(entries.size).toBe(0);
  }
 });
 it('can_start=true never replaces an existing pending identity',async()=>{
  const {io,entries}=fixture();await initiateProviderCheckout({id:order,version:'1'},io);const saved=entries.get(providerPendingKey(order));
  await expect(initiateProviderCheckout({id:order,version:'1'},io)).rejects.toThrow();
  await recoverProviderCheckout({id:order,version:'1'},io);expect(io.post).toHaveBeenCalledTimes(1);expect(entries.get(providerPendingKey(order))).toBe(saved);
 });
 it('a deleted pending identity cannot cause recovery to POST',async()=>{
  const {io,entries}=fixture();await initiateProviderCheckout({id:order,version:'1'},io);entries.clear();
  await expect(recoverProviderCheckout({id:order,version:'1'},io)).rejects.toThrow();expect(io.post).toHaveBeenCalledTimes(1);expect(entries.size).toBe(0);
 });
 it('disabled checkout denies starts but preserves consultations and existing recovery',async()=>{
  const {io}=fixture();await initiateProviderCheckout({id:order,version:'1'},io);
  io.session=async()=>({owner_id:owner,expires_at:'2099-01-01T00:00:00Z',provider_checkout_enabled:false});
  await recoverProviderCheckout({id:order,version:'1'},io);await readProviderCheckout({id:order,version:'1'},io);
  expect(io.post).toHaveBeenCalledTimes(1);
  const fresh=fixture();fresh.io.session=io.session;await expect(initiateProviderCheckout({id:order,version:'1'},fresh.io)).rejects.toThrow();expect(fresh.io.post).not.toHaveBeenCalled();expect(fresh.entries.size).toBe(0);
 });
 it('session change or expiration cannot create or recover a new charge',async()=>{
  for(const expired of [false,true]){
   const {io,entries}=fixture();let count=0;
   io.session=async()=>({owner_id:++count>1&&!expired?op:owner,expires_at:expired?'2000-01-01T00:00:00Z':'2099-01-01T00:00:00Z',provider_checkout_enabled:true});
   await expect(initiateProviderCheckout({id:order,version:'1'},io)).rejects.toThrow();expect(io.post).not.toHaveBeenCalled();expect(entries.size).toBe(0);
  }
 });
 it('rejects stale reads and preserves known review instead of clearing it via order presentation',async()=>{
  const {io,ready}=fixture();const first=await readProviderCheckout({id:order,version:'1'},io);
  ready.as_of='2000-01-01T00:00:00Z';await expect(readProviderCheckout({id:order,version:'1'},io,first)).rejects.toThrow();
  ready.as_of=first.as_of;const review={...first,state:'REQUIRES_REVIEW' as const,can_start:false};ready.state='EXPIRED';ready.can_start=false;
  await expect(readProviderCheckout({id:order,version:'1'},io,review)).rejects.toThrow();expect(io.post).not.toHaveBeenCalled();
 });
 it('unknown receipt remains uncertain and never erases pending',async()=>{
  const {io,entries}=fixture();await initiateProviderCheckout({id:order,version:'1'},io);const raw=entries.get(providerPendingKey(order));io.get=vi.fn(async()=>{throw new Error('not observed');});
  await expect(recoverProviderCheckout({id:order,version:'1'},io)).rejects.toThrow();expect(entries.get(providerPendingKey(order))).toBe(raw);expect(io.post).toHaveBeenCalledTimes(1);
 });
 it('simultaneous interactions respect the shared exclusive writer',async()=>{
  const {io}=fixture();let busy=false;
  io.locked=async work=>{if(busy)throw new Error('active');busy=true;try{return await work();}finally{busy=false;}};
  const results=await Promise.allSettled([initiateProviderCheckout({id:order,version:'1'},io),initiateProviderCheckout({id:order,version:'1'},io)]);
  expect(results.filter(r=>r.status==='fulfilled')).toHaveLength(1);expect(io.post).toHaveBeenCalledTimes(1);
 });
});
