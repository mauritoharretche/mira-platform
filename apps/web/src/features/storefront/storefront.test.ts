import {beforeEach,describe,expect,it,vi} from 'vitest';
import {parseCart,saveCart,readCart,cartKey} from './cart';
import {parsePending,readPending,pendingKey,write,recover} from './pending';
import {channel,normalize,Receipt,validReceipt,validQuote,validCustomerOrder,validProduct,validEstimate,ShopError,getEstimate,shopRequest,shopMessage} from './api';

vi.mock('./api',async original=>({...await original<typeof import('./api')>(),getSession:vi.fn(async()=>session)}));
const owner='00000000-0000-4000-8000-000000000001',other='00000000-0000-4000-8000-000000000002',variant='00000000-0000-4000-8000-000000000003',product='00000000-0000-4000-8000-000000000004',revision='00000000-0000-4000-8000-000000000005',quoteId='00000000-0000-4000-8000-000000000006';
let session={owner_id:owner,channel,expires_at:'2099-01-01T00:00:00Z'};
const baseVariant={id:variant,title:'Frasco ficticio',unit:'EACH',minimum:'1',maximum:'10',increment:'1',suggestions:['1','2'],policy_version:'1',price_revision_id:revision,unit_price_ars:'100.00',price_basis:'PER_VARIANT',currency:'ARS',default_amount_ars:'100.00'};
const estimate={product_id:product,slug:'frasco-'+product,title:'Frasco ficticio',variant:baseVariant,quantity:'1',unit:'EACH',base_quantity:'1',amount_ars:'100.00',publication_version:'1'};
const quoted={id:quoteId,state:'QUOTED',expires_at:'2099-01-01T00:00:00Z',created_at:'2026-12-03T12:00:00Z',currency:'ARS',total_ars:'100.00',lines:[{variant_id:variant,quantity:'1',unit:'EACH',amount_ars:'100.00',storefront:estimate}]};
const payload={lines:[{variant_id:variant,quantity:'1',unit:'EACH'}]};
const entries=new Map<string,string>();
beforeEach(()=>{
 entries.clear();session={owner_id:owner,channel,expires_at:'2099-01-01T00:00:00Z'};
 vi.stubGlobal('localStorage',{getItem:(k:string)=>entries.get(k)??null,setItem:(k:string,v:string)=>entries.set(k,v),removeItem:(k:string)=>entries.delete(k)});
 vi.stubGlobal('window',{dispatchEvent:()=>{},addEventListener:()=>{},removeEventListener:()=>{}});
 vi.stubGlobal('navigator',{locks:{request:async(_name:string,_options:unknown,fn:(lock:object|null)=>unknown)=>fn({})}});
});
const receipt=(operation_id:string):Receipt=>({operation_id,owner_id:owner,channel,action:'quote',outcome:'COMMITTED',request:normalize('quote',payload),result:quoted as Receipt['result']});
describe('storefront quantity rejection feedback',()=>{
 it('identifies a rejected estimate read without claiming an uncertain write',async()=>{
  const fetch=vi.fn(async()=>new Response('{}',{status:400,headers:{'Content-Type':'application/json'}}));vi.stubGlobal('fetch',fetch);
  const error=await getEstimate(variant,'11','EACH').catch(error=>error);
  expect(error).toBeInstanceOf(ShopError);expect(error.code).toBe('invalid_quantity');expect(error.uncertain).toBe(false);
  expect(shopMessage(error)).toContain('mínimo, máximo y paso');expect(shopMessage(error)).not.toContain('escritura incierta');
  expect(fetch).toHaveBeenCalledTimes(1);expect(fetch.mock.calls[0]).toBeDefined();
 });
 it('preserves uncertain POST and malformed or failed GET outcomes without retry',async()=>{
  const fetch=vi.fn(async()=>new Response('{}',{status:400}));vi.stubGlobal('fetch',fetch);
  const post=await shopRequest('/orders',{method:'POST'}).catch(error=>error);
  expect(post).toBeInstanceOf(ShopError);if(!(post instanceof ShopError))throw post;expect(post.uncertain).toBe(true);expect(shopMessage(post)).toContain('no reenvíes una escritura incierta');
  fetch.mockImplementation(async()=>new Response('{}',{status:503}));
  const read=await getEstimate(variant,'1','EACH').catch(error=>error);
  expect(read.code).toBe('unavailable');expect(read.uncertain).toBe(false);expect(fetch).toHaveBeenCalledTimes(2);
  fetch.mockImplementation(async()=>new Response('{}',{status:200,headers:{'Content-Type':'application/json'}}));
  const malformed=await getEstimate(variant,'1','EACH').catch(error=>error);expect(malformed.code).toBe('invalid_response');expect(malformed.uncertain).toBe(false);expect(fetch).toHaveBeenCalledTimes(3);
  expect(shopMessage(new ShopError('invalid_quantity',true))).toContain('no reenvíes una escritura incierta');
 });
});
describe('storefront contracts',()=>{
 it('accepts exact recorded presentation without claiming current availability',()=>{expect(validEstimate(estimate)).toBe(true);expect(validQuote(quoted)).toBe(true);});
 it('rejects malformed dates, totals and amounts without false success',()=>{
  expect(validQuote({...quoted,expires_at:'bad'})).toBe(false);expect(validQuote({...quoted,total_ars:'99.00'})).toBe(false);
  expect(validQuote({...quoted,lines:[{...quoted.lines[0],amount_ars:'1.00'}]})).toBe(false);
 });
 it('requires public catalog availability and reviewed local asset references',()=>{
  const p={id:product,slug:'a',title:'a',description:'a',version:'1',category:{id:other,slug:'categoria-'+other,name:'a'},image:{src:'/storefront/illustrations/jar.svg',alt:'Fictional',width:800,height:800,provenance:'Fictional'},featured:false,collection:'',variants:[{...baseVariant,requestable:true}],ingredients:null,allergens:null,conservation:null,attributes:[]};
  expect(validProduct(p)).toBe(true);expect(validProduct({...p,image:{...p.image,src:'https://evil.invalid/image'}})).toBe(false);
  expect(validProduct({...p,variants:[baseVariant]})).toBe(false);
 });
 it('never accepts client totals, guest actor IDs or staff actions in guest payloads',()=>{
  expect(()=>normalize('quote',{...payload,total_ars:'1.00'})).toThrow();
  expect(()=>normalize('create',{quote_id:quoteId,channel:'INTERNAL_OPERATOR',method:'PICKUP'})).toThrow();
  expect(()=>normalize('quote',{lines:[{...payload.lines[0],actor_id:'staff'}]})).toThrow();
 });
 it('validates restored bounded carts and refuses hidden data',()=>{
  expect(parseCart(null)).toEqual([]);expect(parseCart('{bad')).toBeNull();
  const line={product_id:product,variant_id:variant,quantity:'1',unit:'EACH',price_revision_id:revision,policy_version:'1'};
  saveCart([line as never]);expect(parseCart(readCart())).toEqual([line]);
  expect(parseCart(JSON.stringify({version:1,lines:[{...line,email:'private'}]}))).toBeNull();
  expect(parseCart(JSON.stringify({version:1,lines:[line,line]}))).toBeNull();
  expect(parseCart(JSON.stringify({version:1,lines:[{...line,policy_version:'9223372036854775808'}]}))).toBeNull();
 });
 it('keeps request and receipt ownership explicit',()=>{
  expect(validReceipt(receipt(crypto.randomUUID()))).toBe(true);
  expect(validReceipt({...receipt(crypto.randomUUID()),channel:'INTERNAL_OPERATOR'})).toBe(false);
  expect(validReceipt({...receipt(crypto.randomUUID()),result:{...quoted,state:'EXPIRED'}})).toBe(false);
  expect(validCustomerOrder({...quoted,state:'FULFILLED'})).toBe(false);
 });
});
describe('storefront durable operation coordination',()=>{
 it('persists before POST and accepts only matching receipt',async()=>{
  const send=vi.fn(async(id:string)=>{expect(parsePending(readPending())?.operationId).toBe(id);return receipt(id);});
  await write(owner,'quote',payload,send,()=>{});expect(send).toHaveBeenCalledTimes(1);expect(readPending()).toBeNull();
 });
 it('retains uncertainty across reload, cart clearing and another tab without retry',async()=>{
  const send=vi.fn(async()=>{throw new ShopError('network',true);});
  await expect(write(owner,'quote',payload,send,()=>{})).rejects.toThrow();const raw=readPending();
  localStorage.removeItem(cartKey);expect(readPending()).toBe(raw);
  await expect(write(owner,'quote',payload,send,()=>{})).rejects.toThrow('pending');expect(send).toHaveBeenCalledTimes(1);
  await recover(owner,async id=>receipt(id),()=>{});expect(readPending()).toBeNull();
 });
 it('does not treat an absent operation or ordinary reads as rejection',async()=>{
  await expect(write(owner,'quote',payload,async()=>{throw new ShopError('network',true);},()=>{})).rejects.toThrow();
  const raw=readPending();await expect(recover(owner,async()=>{throw new ShopError('not_observed');},()=>{})).rejects.toThrow();expect(readPending()).toBe(raw);
 });
 it('rejects cross-owner and malformed matching-looking receipts',async()=>{
  await expect(write(owner,'quote',payload,async id=>({...receipt(id),owner_id:other}),()=>{})).rejects.toThrow();
  expect(readPending()).not.toBeNull();
  await expect(recover(owner,async id=>({...receipt(id),result:{...quoted,created_at:'bad'}} as Receipt),()=>{})).rejects.toThrow();expect(readPending()).not.toBeNull();
 });
 it('binds the canonical action and payload',async()=>{
  await expect(write(owner,'quote',payload,async id=>({...receipt(id),request:{lines:[{...payload.lines[0],quantity:'2'}]}}),()=>{})).rejects.toThrow();expect(readPending()).not.toBeNull();
 });
 it('revalidates identity after network response and preserves pending on session change',async()=>{
  await expect(write(owner,'quote',payload,async id=>{session={...session,owner_id:other};return receipt(id);},()=>{})).rejects.toThrow('session_required');expect(readPending()).not.toBeNull();
 });
 it('resolves only a matching persisted definitive rejection',async()=>{
  await write(owner,'quote',payload,async id=>({...receipt(id),outcome:'REJECTED',result:{code:'conflict',notice:'No se aplicó esta operación.'}}),()=>{});
  expect(readPending()).toBeNull();
 });
 it('does not send when locks or durable storage are unavailable',async()=>{
  const send=vi.fn();vi.stubGlobal('navigator',{});await expect(write(owner,'quote',payload,send,()=>{})).rejects.toThrow('coordination_unavailable');expect(send).not.toHaveBeenCalled();
 });
 it('detects storage changes before accepting and never erases another tab record',async()=>{
  await expect(write(owner,'quote',payload,async id=>{localStorage.setItem(pendingKey,'uninterpretable');return receipt(id);},()=>{})).rejects.toThrow('pending_changed');
  expect(readPending()).toBe('uninterpretable');
 });
});

describe('PAY-03D compatibility and pending provenance',()=>{
 it('retains V1 and accepts only the explicit V2 provider creation profile',()=>{
  const payload={quote_id:quoteId,channel,method:'PICKUP'};
  const base={version:1,ownerId:owner,channel,operationId:variant,action:'create',payload};
  expect(parsePending(JSON.stringify(base))?.version).toBe(1);
  const next={...base,version:2,paymentProfile:'FICTIONAL_PROVIDER_CHECKOUT_V1'};
  expect(parsePending(JSON.stringify(next))?.version).toBe(2);
  expect(parsePending(JSON.stringify({...next,paymentProfile:'SIMULATOR'}))).toBeNull();
  expect(parsePending(JSON.stringify({...next,action:'quote'}))).toBeNull();
 });
});
