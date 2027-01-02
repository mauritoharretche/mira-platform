import { validFunding, type WebFunding } from './payment-contract';
import { validMeasurementTimestamp } from '../../lib/operations-api';
import { uuid, normalizeOrderPayload, Payload } from '../../lib/orders-api';
import { canonicalQuantity, quantityBase, convertMass } from '../../lib/quantities';

export const channel = 'ISOLATED_STOREFRONT' as const;
export const isRecord = (v:unknown):v is Record<string,unknown> => v!==null&&typeof v==='object'&&!Array.isArray(v);
export const money = (v:unknown):v is string => typeof v==='string'&&/^(0|[1-9][0-9]{0,11})\.[0-9]{2}$/.test(v);
const text=(v:unknown,max:number):v is string=>typeof v==='string'&&v.length<=max;
const version=(v:unknown):v is string=>typeof v==='string'&&/^[1-9][0-9]{0,18}$/.test(v)&&BigInt(v)<=9223372036854775807n;
export type Category={id:string;slug:string;name:string};
export type ShopVariant={id:string;title:string;unit:'EACH'|'G';minimum:string;maximum:string;increment:string;suggestions:string[];
 policy_version:string;price_revision_id:string;unit_price_ars:string;price_basis:'PER_VARIANT'|'PER_KG';currency:'ARS';default_amount_ars:string;requestable?:boolean};
export type Product={id:string;slug:string;title:string;description:string;version:string;category:Category;
 image:{src:string;alt:string;width:800;height:800;provenance:string};featured:boolean;collection:string;variants:ShopVariant[];
 ingredients:string|null;allergens:string|null;conservation:string|null;attributes:string[]};
export type CatalogPage={items:Product[];next_cursor:string|null;query:string;sort:string};
export type Estimate={product_id:string;slug:string;title:string;variant:ShopVariant;quantity:string;unit:'EACH'|'G';base_quantity:string;amount_ars:string;publication_version:string};
export type Session={owner_id:string;expires_at:string;channel:typeof channel;provider_checkout_enabled?:boolean};
export type QuoteLine={variant_id:string;quantity:string;unit:'EACH'|'G'|'KG';amount_ars:string;storefront:Estimate};
export type Quote={id:string;state:'QUOTED'|'CONSUMED'|'EXPIRED';expires_at:string;created_at:string;currency:'ARS';total_ars:string;lines:QuoteLine[]};
export type CustomerOrder={payment_profile?:'FICTIONAL_PROVIDER_CHECKOUT_V1';web_payment?:WebFunding;id:string;quote_id:string;method:'PICKUP'|'DELIVERY';state:string;effective_state:string;version:string;currency:'ARS';total_ars:string;
 designation:'FICTIONAL_UNSETTLED'|'FICTIONAL_WEB_SIMULATOR';created_at:string;updated_at:string;notice:string;reservation_expires_at:string;lines:(QuoteLine&{id:string})[];
 history:{version:string;action:string;created_at:string}[];history_before_version:string|null};
export type Receipt={operation_id:string;owner_id:string;channel:typeof channel;action:'quote'|'create';outcome:'COMMITTED'|'REJECTED';request:Payload;
 result:Quote|CustomerOrder|{code:string;notice:string}};
export const states:Record<string,string>={RESERVED:'Reservado',PREPARING:'En preparación',READY:'Listo para la entrega ficticia',FULFILLED:'Entrega ficticia registrada',CANCELLED:'Cancelado',EXPIRED:'Vencido',INVALIDATED:'Invalidado'};
const quantity=(v:unknown,u:'EACH'|'G')=>typeof v==='string'&&quantityBase(v,u)!==null&&quantityBase(v,u)!>0n;
export function validVariant(v:unknown):v is ShopVariant{
 return isRecord(v)&&uuid(v.id)&&text(v.title,120)&&['EACH','G'].includes(String(v.unit))&&quantity(v.minimum,v.unit as 'G')&&quantity(v.maximum,v.unit as 'G')&&quantity(v.increment,v.unit as 'G')&&Array.isArray(v.suggestions)&&v.suggestions.length<=6&&v.suggestions.every(q=>quantity(q,v.unit as 'G'))&&version(v.policy_version)&&uuid(v.price_revision_id)&&money(v.unit_price_ars)&&money(v.default_amount_ars)&&v.currency==='ARS'&&['PER_VARIANT','PER_KG'].includes(String(v.price_basis))&&(v.requestable===undefined||typeof v.requestable==='boolean');
}
export function validProduct(v:unknown):v is Product{
 if(!isRecord(v)||!uuid(v.id)||!text(v.slug,180)||!text(v.title,180)||!text(v.description,2000)||!version(v.version)||!isRecord(v.category)||!uuid(v.category.id)||v.category.slug!=='categoria-'+v.category.id||!text(v.category.name,255)||!isRecord(v.image))return false;
 const image=v.image;
 return ['/storefront/illustrations/grain-bowl.svg','/storefront/illustrations/jar.svg','/storefront/illustrations/package.svg'].includes(String(image.src))&&text(image.alt,200)&&image.width===800&&image.height===800&&text(image.provenance,200)&&typeof v.featured==='boolean'&&text(v.collection,80)&&Array.isArray(v.variants)&&v.variants.length>0&&v.variants.length<=6&&v.variants.every(item=>validVariant(item)&&typeof item.requestable==='boolean')&&['ingredients','allergens','conservation'].every(k=>v[k]===null||text(v[k],1000))&&Array.isArray(v.attributes)&&v.attributes.length<=6&&v.attributes.every(a=>text(a,80));
}
export function validEstimate(v:unknown):v is Estimate{
 return isRecord(v)&&uuid(v.product_id)&&text(v.slug,180)&&text(v.title,180)&&validVariant(v.variant)&&['EACH','G'].includes(String(v.unit))&&v.unit===v.variant.unit&&quantity(v.quantity,v.unit as 'G')&&typeof v.base_quantity==='string'&&quantityBase(v.quantity as string,v.unit as 'G')?.toString()===v.base_quantity&&money(v.amount_ars)&&version(v.publication_version);
}
function validLines(lines:unknown,total:unknown):lines is QuoteLine[]{
 if(!Array.isArray(lines)||!lines.length||lines.length>10||!money(total))return false;
 if(!lines.every(l=>isRecord(l)&&uuid(l.variant_id)&&validEstimate(l.storefront)&&l.storefront.variant.id===l.variant_id&&typeof l.quantity==='string'&&['EACH','G','KG'].includes(String(l.unit))&&money(l.amount_ars)&&l.amount_ars===l.storefront.amount_ars))return false;
 try {normalizeOrderPayload('quote',{lines:lines.map(l=>({variant_id:l.variant_id,quantity:l.quantity,unit:l.unit}))});
  if(lines.some(l=>quantityBase(l.unit==='KG'?convertMass(l.quantity,'KG','G')!:l.quantity,l.unit==='EACH'?'EACH':'G')?.toString()!==l.storefront.base_quantity))return false;
  // Consistency validation of server totals only; no client pricing calculation.
  return lines.reduce((n,l)=>n+BigInt(l.amount_ars.replace('.','')),0n)===BigInt(total.replace('.',''));
 }catch{return false;}
}
export function validQuote(v:unknown):v is Quote{return isRecord(v)&&uuid(v.id)&&['QUOTED','CONSUMED','EXPIRED'].includes(String(v.state))&&validMeasurementTimestamp(v.expires_at)&&validMeasurementTimestamp(v.created_at)&&v.currency==='ARS'&&validLines(v.lines,v.total_ars);}
export function validCustomerOrder(v:unknown):v is CustomerOrder{
 return isRecord(v)&&(v.payment_profile===undefined||v.payment_profile==='FICTIONAL_PROVIDER_CHECKOUT_V1')&&(v.web_payment===undefined||validFunding(v.web_payment))&&uuid(v.id)&&uuid(v.quote_id)&&['PICKUP','DELIVERY'].includes(String(v.method))&&Object.hasOwn(states,String(v.state))&&Object.hasOwn(states,String(v.effective_state))&&version(v.version)&&v.currency==='ARS'&&v.designation===(v.web_payment===undefined?'FICTIONAL_UNSETTLED':'FICTIONAL_WEB_SIMULATOR')&&validMeasurementTimestamp(v.created_at)&&validMeasurementTimestamp(v.updated_at)&&validMeasurementTimestamp(v.reservation_expires_at)&&text(v.notice,300)&&validLines(v.lines,v.total_ars)&&v.lines.every(l=>'id' in l&&uuid(l.id))&&Array.isArray(v.history)&&v.history.length<=50&&v.history.every(e=>isRecord(e)&&version(e.version)&&text(e.action,32)&&validMeasurementTimestamp(e.created_at))&&(v.history_before_version===null||version(v.history_before_version));
}
export function validSession(v:unknown):v is Session{return isRecord(v)&&uuid(v.owner_id)&&validMeasurementTimestamp(v.expires_at)&&v.channel===channel;}
export function validReceipt(v:unknown):v is Receipt{
 if(!isRecord(v)||!uuid(v.operation_id)||!uuid(v.owner_id)||v.channel!==channel||!['quote','create'].includes(String(v.action))||!['COMMITTED','REJECTED'].includes(String(v.outcome))||!isRecord(v.request))return false;
 return v.outcome==='REJECTED'?isRecord(v.result)&&['limited','conflict','rejected'].includes(String(v.result.code))&&text(v.result.notice,300):v.action==='quote'?validQuote(v.result)&&v.result.state==='QUOTED':validCustomerOrder(v.result)&&v.result.state==='RESERVED'&&v.result.version==='1';
}
export class ShopError extends Error {constructor(public code:string,public uncertain=false){super(code);}}
export async function shopRequest(path:string,init:RequestInit={}):Promise<unknown>{
 let response:Response;
 try{response=await fetch('/api/v1/storefront'+path,{...init,credentials:'same-origin',cache:'no-store',signal:init.signal??AbortSignal.timeout(10000)});}catch{throw new ShopError('network',init.method==='POST');}
 if(!response.ok)throw new ShopError(response.status===403?'session_required':response.status===404?'not_observed':response.status===429?'limited':response.status===400&&(!init.method||init.method==='GET')?'invalid_input':'unavailable',init.method==='POST');
 try{if(!response.headers.get('Content-Type')?.startsWith('application/json'))throw new Error();const raw=await response.text();if(raw.length>1000000)throw new Error();return JSON.parse(raw);}catch{throw new ShopError('invalid_response',init.method==='POST');}
}
export async function postGuest(path:string,body:unknown){
 const csrf=await shopRequest('/csrf');if(!isRecord(csrf)||typeof csrf.csrf_token!=='string'||!/^[a-zA-Z0-9]{64}$/.test(csrf.csrf_token))throw new ShopError('invalid_response');
 return shopRequest(path,{method:'POST',headers:{'Content-Type':'application/json','X-CSRFToken':csrf.csrf_token},body:JSON.stringify(body)});
}
export async function getSession(){const value=await shopRequest('/session');if(!validSession(value))throw new ShopError('invalid_response');return value;}
export async function startSession(){const value=await postGuest('/session',{});if(!validSession(value))throw new ShopError('invalid_response',true);return value;}
export async function getEstimate(variant_id:string,quantity:string,unit:string,signal?:AbortSignal){let value:unknown;try{value=await shopRequest('/estimate?'+new URLSearchParams({variant_id,quantity,unit}),{signal});}catch(error){if(error instanceof ShopError&&error.code==='invalid_input'&&!error.uncertain)throw new ShopError('invalid_quantity');throw error;}if(!validEstimate(value)||value.variant.id!==variant_id)throw new ShopError('invalid_response');return value;}
export async function getCustomerOrder(id:string,before:string|null=null){const value=await shopRequest(`/orders/${id}${before?'?before_version='+before:''}`);if(!validCustomerOrder(value)||value.id!==id)throw new ShopError('invalid_response');return value;}
export async function send(action:'quote'|'create',operationId:string,payload:Payload,providerCheckout=false){const result=await postGuest(action==='quote'?'/quotes':providerCheckout?'/checkout-orders':'/orders',{operation_id:operationId,payload});if(!validReceipt(result))throw new ShopError('invalid_response',true);return result;}
export async function lookup(id:string){const result=await shopRequest('/operations/'+id);if(!validReceipt(result))throw new ShopError('invalid_response');return result;}
export function normalize(action:'quote'|'create',payload:unknown):Payload{
 if(action==='quote'){const result=normalizeOrderPayload(action,payload);if((result.lines as unknown[]).length>10)throw new ShopError('invalid_input');return result;}
 if(!isRecord(payload)||Object.keys(payload).length!==3||!uuid(payload.quote_id)||payload.channel!==channel||!['PICKUP','DELIVERY'].includes(String(payload.method)))throw new ShopError('invalid_input');
 return {quote_id:payload.quote_id,channel,method:payload.method as string};
}
export function canonicalQuantityInput(value:string,unit:'EACH'|'G'){return canonicalQuantity(value,unit);}
export function shopMessage(error:unknown){if(error instanceof ShopError&&error.code==='invalid_quantity'&&!error.uncertain)return 'Revisá la cantidad solicitada y su unidad. Debe respetar el mínimo, máximo y paso indicados. Conservamos lo que ingresaste; corregilo y volvé a consultar.';if(error instanceof ShopError&&error.code==='session_required')return 'La sesión ficticia no está disponible o cambió. Una operación pendiente sigue protegida: no la reenvíes.';if(error instanceof ShopError&&error.code==='not_observed')return 'No observado o no autorizado. Una ausencia no demuestra que una operación falló. Conservá su identidad y solicitá revisión autorizada.';if(error instanceof ShopError&&error.code==='limited')return 'Se alcanzó el límite de esta prueba aislada. No se aplican reintentos automáticos.';return 'No pudimos verificar el resultado. Conservamos el borrador y cualquier operación pendiente; no reenvíes una escritura incierta.';}
