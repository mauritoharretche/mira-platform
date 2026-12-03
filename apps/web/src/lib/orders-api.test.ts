import {afterEach,beforeEach,describe,it,expect,vi} from 'vitest';
import {newerOrder, normalizeOrderPayload, Order, OrderQuote, validOrder, validOrderQuote, validReceipt, Receipt, Payload, OrderRejected, Rejection, sendOrder, getOrder} from './orders-api';
import {acknowledgeOrderRejection, canonical, orderFingerprint, ordersPendingKey, parseOrderPending, readOrderPending, recoverOrder, writeOrder} from './orders-coordinator';
import {OperatorError} from './operations-api';

export const id='10000000-0000-4000-8000-000000000001';
export const second='20000000-0000-4000-8000-000000000002';
const time='2026-12-02T12:00:00.000Z';
const commercial={variant_id:id,product_id:id,product_name:'Fictional order',variant_label:'Fictional pack',sku:'FIC-ORDERS',category_id:id,product_active:true,variant_active:true,measurement:{version:'1',sale_unit:'EACH',net_content_amount:null,net_content_unit:null},price:{id,amount_ars:'100.00',basis:'PER_VARIANT',currency:'ARS'}};
const line={variant_id:id,quantity:'1',unit:'EACH',commercial,base_quantity:'1',accounting_unit:'EACH',amount_ars:'100.00',rounding:'HALF_EVEN_CENTS_PER_LINE',requested_mass_is_measurement:false};
export const quote={id,state:'QUOTED',expires_at:time,created_at:time,currency:'ARS',total_ars:'100.00',lines:[line]} as OrderQuote;
export const order={id,quote_id:id,actor_id:'1',channel:'INTERNAL_OPERATOR',method:'PICKUP',state:'RESERVED',effective_state:'RESERVED',version:'1',currency:'ARS',total_ars:'100.00',designation:'FICTIONAL_UNSETTLED',created_at:time,updated_at:time,reservation:{id,state:'ACTIVE',effective_state:'ACTIVE',expires_at:time,allocations:[{id,variant_id:id,base_quantity:'1',lot_id:id,lot_code:'FIC-L',location_id:id,location_code:'FIC-S',movement_id:null}]},lines:[{...line,id,prepared_base_quantity:'0',preparation:[]}],history:[],history_before_version:null,notice:'Fictional only'} as Order;

describe('Orders exact server contracts',()=>{
 it('validates quotes, allocation trace and explicitly unsettled orders',()=>{expect(validOrderQuote(quote)).toBe(true);expect(validOrder(order)).toBe(true);});
 it('rejects dates, false settlement, manipulated totals and missing trace before rendering',()=>{
  expect(validOrderQuote({...quote,expires_at:'2026-02-30T12:00:00Z'})).toBe(false);
  expect(validOrder({...order,designation:'PAID'})).toBe(false);
  expect(validOrder({...order,total_ars:'0.01'})).toBe(false);
  expect(validOrder({...order,reservation:{...order.reservation,allocations:[]}})).toBe(false);
 });
 it('rejects duplicate lines, malformed preparation and unsupported quantities',()=>{
  expect(validOrderQuote({...quote,total_ars:'200.00',lines:[...quote.lines,...quote.lines]})).toBe(false);
  expect(validOrder({...order,lines:[{...order.lines[0],preparation:[null]}]})).toBe(false);
  expect(()=>normalizeOrderPayload('quote',{lines:[{variant_id:id,quantity:'1.1',unit:'EACH'}]})).toThrow();
  expect(()=>normalizeOrderPayload('quote',{lines:[{variant_id:id,quantity:'0',unit:'EACH'}]})).toThrow();
  expect(()=>normalizeOrderPayload('quote',{lines:[{variant_id:id,quantity:'0.0000001',unit:'KG'}]})).toThrow();
 });
 it('canonicalizes exact milligrams and deterministic line order without floats',()=>{
  const p=normalizeOrderPayload('quote',{lines:[{variant_id:second,quantity:'1',unit:'EACH'},{variant_id:id,quantity:'0.245001',unit:'KG'}]});
  expect(p.lines).toEqual([{variant_id:id,quantity:'0.245001',unit:'KG'},{variant_id:second,quantity:'1',unit:'EACH'}]);
  expect(()=>normalizeOrderPayload('quote',{lines:[{variant_id:id,quantity:'9223372036854775808',unit:'EACH'}]})).toThrow();
 });
 it('never lets an older read replace a later same-order revision',()=>{const current={...order,version:'3'};expect(newerOrder(current,order)).toBe(current);expect(newerOrder(current,{...order,id:second})).toEqual({...order,id:second});});
 it('rejects malformed committed receipt rather than confirming a write',()=>{expect(validReceipt({operation_id:id,actor_id:'1',action:'create',request_sha256:'a'.repeat(64),request:{},result:{...order,created_at:'invalid'}})).toBe(false);});
});

describe('Orders durable actor-bound coordination',()=>{
 let entries:Map<string,string>;
 beforeEach(()=>{
  entries=new Map();
  vi.stubGlobal('localStorage',{getItem:(k:string)=>entries.get(k)??null,setItem:(k:string,v:string)=>entries.set(k,v),removeItem:(k:string)=>entries.delete(k)});
  vi.stubGlobal('window',new EventTarget());
  vi.stubGlobal('navigator',{locks:{request:async(_name:string,_options:unknown,fn:(lock:object|null)=>unknown)=>fn({})}});
  vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify({authenticated:true,actor_id:'1',capabilities:[]} ),{headers:{'Content-Type':'application/json'}})));
 });
 afterEach(()=>vi.unstubAllGlobals());
 const payload:Payload={lines:[{variant_id:id,quantity:'1',unit:'EACH'}]};
 async function receipt(operation_id:string,request:Payload):Promise<Receipt>{return {operation_id,actor_id:'1',action:'quote',request,request_sha256:await orderFingerprint('1','quote',request),result:quote};}
 it('persists before sending and clears only a matching committed receipt',async()=>{
  const send=vi.fn(async(op:string,p:Payload)=>{expect(parseOrderPending(readOrderPending())?.operationId).toBe(op);return receipt(op,p);});
  const accept=vi.fn();await writeOrder('1','quote',payload,'new-quote',send,accept);
  expect(send).toHaveBeenCalledTimes(1);expect(accept).toHaveBeenCalledOnce();expect(readOrderPending()).toBeNull();
 });
 it('keeps lost results across reload and blocks another tab without retrying POST',async()=>{
  const send=vi.fn(async()=>{throw new OperatorError('network_error',undefined,true);});
  await expect(writeOrder('1','quote',payload,'new-quote',send,()=>{})).rejects.toThrow();
  const raw=readOrderPending();expect(parseOrderPending(raw)?.payload).toEqual(payload);
  await expect(writeOrder('1','quote',payload,'new-quote',send,()=>{})).rejects.toThrow('orders_pending');
  const absent=vi.fn(async()=>{throw new OperatorError('orders_not_found');});
  await expect(recoverOrder('1',absent,()=>{})).rejects.toThrow();expect(readOrderPending()).toBe(raw);expect(send).toHaveBeenCalledTimes(1);
  const pending=parseOrderPending(raw)!;
  await recoverOrder('1',async()=>receipt(pending.operationId,payload),()=>{});expect(readOrderPending()).toBeNull();expect(send).toHaveBeenCalledTimes(1);
 });
 it('cannot discard pending because of missing locks or unavailable persistence',async()=>{
  const send=vi.fn();vi.stubGlobal('navigator',{});
  await expect(writeOrder('1','quote',payload,'new-quote',send,()=>{})).rejects.toThrow();expect(send).not.toHaveBeenCalled();
 });
 it('refuses any transmission when local storage fails',async()=>{
  vi.stubGlobal('localStorage',{getItem:()=>null,setItem:()=>{throw new Error('Storage unavailable');}});
  const send=vi.fn();await expect(writeOrder('1','quote',payload,'new-quote',send,()=>{})).rejects.toThrow();expect(send).not.toHaveBeenCalled();
 });
 it('retains pending on malformed, wrong-actor or wrong-fingerprint receipts',async()=>{
  await expect(writeOrder('1','quote',payload,'new-quote',async(op,p)=>({...await receipt(op,p as typeof payload),actor_id:'2'}),()=>{})).rejects.toThrow('orders_receipt_mismatch');
  const raw=readOrderPending();const pending=parseOrderPending(raw)!;
  await expect(recoverOrder('1',async()=>({...await receipt(pending.operationId,payload),request_sha256:'0'.repeat(64)}),()=>{})).rejects.toThrow();expect(readOrderPending()).toBe(raw);
 });
 it('blocks other actors, expired sessions and contradictory cross-tab storage',async()=>{
  await expect(writeOrder('2','quote',payload,'new-quote',vi.fn(),()=>{})).rejects.toThrow('authentication_required');
  await expect(writeOrder('1','quote',payload,'new-quote',async(op,p)=>{const r=await receipt(op,p as typeof payload);entries.set(ordersPendingKey,'invalid');return r;},()=>{})).rejects.toThrow('orders_pending_changed');
  expect(readOrderPending()).toBe('invalid');
 });
 it('keeps a bound rejection until explicit acknowledgement without resubmission',async()=>{
  let rejection:Rejection;
  const send=vi.fn(async(op:string,p:Payload)=>{const r=await receipt(op,p);rejection={operation_id:r.operation_id,actor_id:r.actor_id,action:r.action,request:r.request,request_sha256:r.request_sha256,status:'REJECTED'};throw new OrderRejected('orders_conflict',rejection);});
  await expect(writeOrder('1','quote',payload,'new-quote',send,()=>{})).rejects.toThrow('orders_conflict');
  expect(parseOrderPending(readOrderPending())?.rejection?.status).toBe('REJECTED');
  await acknowledgeOrderRejection('1');expect(readOrderPending()).toBeNull();expect(send).toHaveBeenCalledTimes(1);
 });
 it('canonical request hashing matches backend sorted JSON and malformed storage seals safely',async()=>{
  expect(canonical({b:'2',a:'1'})).toBe('{"a":"1","b":"2"}');
  expect(await orderFingerprint('1','quote',payload)).toMatch(/^[a-f0-9]{64}$/);
  expect(parseOrderPending('{bad')).toBeNull();
 });
 it('classifies malformed HTTP 200 writes as uncertain, reads as recoverable',async()=>{
  vi.stubGlobal('fetch',vi.fn(async(url:string)=>new Response(JSON.stringify(url.endsWith('/auth/csrf')?{csrf_token:'fictional-csrf-only'}:{...order,created_at:'invalid'}),{headers:{'Content-Type':'application/json'}})));
  await expect(sendOrder('quote',id,payload)).rejects.toMatchObject({code:'invalid_response',uncertain:true});
  await expect(getOrder(id)).rejects.toMatchObject({code:'invalid_response',uncertain:false});
 });
 it('retains the operation if the session expires after a committed reply',async()=>{
  let sessions=0;vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify(++sessions===1?{authenticated:true,actor_id:'1',capabilities:[]}:{authenticated:false,capabilities:[]}))));
  const accept=vi.fn();await expect(writeOrder('1','quote',payload,'new-quote',receipt,accept)).rejects.toThrow('authentication_required');
  expect(parseOrderPending(readOrderPending())?.action).toBe('quote');expect(accept).not.toHaveBeenCalled();
 });
});
