import {describe,it,expect} from 'vitest';
import {providerProfile,parseProviderPending,checkoutReceipt,checkoutProjection} from './provider-checkout-contract';
const id=(n:number)=>`00000000-0000-4000-8000-${String(n).padStart(12,'0')}`;
const p={format:1 as const,profile:providerProfile,owner:id(1),order:id(2),operation:id(3),version:'1'};
const receipt={profile:providerProfile,owner_id:p.owner,order_id:p.order,operation_id:p.operation,expected_version:'1',accepted:true,checkout_path:'/tienda/checkout-ficticio/'+p.operation};
const projection={profile:providerProfile,owner_id:p.owner,order_id:p.order,version:'2',amount_ars:'100.00',currency:'ARS',state:'PENDING',order_state:'RESERVED',can_start:false,reservation_expires_at:'2099-01-01T00:00:00Z',as_of:'2026-12-30T12:00:00Z'};
describe('fictional checkout closed contracts',()=>{
 it('separates stable acceptance from authoritative financial projection',()=>{expect(checkoutReceipt(receipt,p).accepted).toBe(true);expect(checkoutProjection(projection,p.owner,p.order).state).toBe('PENDING');});
 it('rejects external or manipulated redirects',()=>{for(const path of ['https://www.mercadopago.com.ar/checkout','//evil.invalid','javascript:alert(1)','/tienda/checkout-ficticio/'+id(4),receipt.checkout_path+'?paid=true'])expect(()=>checkoutReceipt({...receipt,checkout_path:path},p)).toThrow();});
 it('rejects mismatched ownership, operation, profile and money',()=>{for(const value of [{...receipt,owner_id:id(4)},{...receipt,profile:'SIMULATOR'},{...receipt,operation_id:id(4)},{...receipt,email:'fictional@example.invalid'}])expect(()=>checkoutReceipt(value,p)).toThrow();for(const amount of [1.1,'1.001','NaN'])expect(()=>checkoutProjection({...projection,amount_ars:amount},p.owner,p.order)).toThrow();});
 it('does not accept contradictory start eligibility or arbitrary outcomes',()=>{for(const value of [{...projection,can_start:true},{...projection,state:'PAID_BY_REDIRECT'},{...projection,version:'0'},{...projection,owner_id:id(4)}])expect(()=>checkoutProjection(value,p.owner,p.order)).toThrow();});
 it('keeps a bounded minimal immutable local identity',()=>{expect(parseProviderPending(JSON.stringify(p),p.owner,p.order)).toEqual(p);for(const value of [{...p,email:'fictional@example.invalid'},{...p,version:'01'},{...p,owner:id(4)},{...p,profile:'SIMULATOR'}])expect(()=>parseProviderPending(JSON.stringify(value),p.owner,p.order)).toThrow();});
});
