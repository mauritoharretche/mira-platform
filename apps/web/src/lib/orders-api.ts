import { validFunding, type WebFunding } from '../features/storefront/payment-contract';
import { OperatorError, request, validMeasurementTimestamp, validPositiveInteger } from './operations-api';
import { canonicalQuantity, convertMass, quantityBase } from './quantities';

export const orderActions = ['quote', 'create', 'prepare', 'ready', 'fulfill', 'cancel', 'reconcile'] as const;
export type OrderAction = typeof orderActions[number];
export const orderStates = ['RESERVED', 'PREPARING', 'READY', 'FULFILLED', 'CANCELLED', 'EXPIRED', 'INVALIDATED'] as const;
export type OrderState = typeof orderStates[number];
export const stateLabel: Record<OrderState, string> = {RESERVED:'Reservado', PREPARING:'En preparación', READY:'Listo', FULFILLED:'Entrega ficticia registrada', CANCELLED:'Cancelado', EXPIRED:'Vencido', INVALIDATED:'Invalidado'};
export type Json = null | boolean | string | number | Json[] | {[key:string]:Json};
export type Payload = {[key:string]:Json};
export const uuid = (v:unknown): v is string => typeof v === 'string' && /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/.test(v);
const record = (v:unknown): v is Record<string,unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);
const money = (v:unknown): v is string => typeof v === 'string' && /^(0|[1-9][0-9]{0,11})\.[0-9]{2}$/.test(v);
const integer = (v:unknown): v is string => typeof v === 'string' && validPositiveInteger(v);
const nonnegative = (v:unknown): v is string => v === '0' || integer(v);
const actor = integer;
const cents = (s:string) => BigInt(s.replace('.', ''));
const invalid = () => new OperatorError('orders_invalid_input');
function fields(v:Record<string,unknown>, names:string[]) {if(Object.keys(v).length!==names.length||names.some(k=>!(k in v)))throw invalid();}
function exactQuantity(value:unknown, unit:unknown) {
 if(typeof value!=='string')throw invalid();
 const q=unit==='KG'?convertMass(value,'KG','KG'):unit==='EACH'||unit==='G'?canonicalQuantity(value,unit):null;
 if(q===null||!(unit==='EACH'?BigInt(q)>0n:quantityBase(unit==='KG'?convertMass(q,'KG','G')!:q,'G')!>0n))throw invalid();
 return q;
}
export function normalizeOrderPayload(action:OrderAction, input:unknown):Payload {
 if(!record(input)||!orderActions.includes(action))throw invalid();
 if(action==='quote'){
  fields(input,['lines']);if(!Array.isArray(input.lines)||input.lines.length<1||input.lines.length>30)throw invalid();
  const lines=input.lines.map(row=>{if(!record(row))throw invalid();fields(row,['variant_id','quantity','unit']);if(!uuid(row.variant_id)||!['EACH','G','KG'].includes(String(row.unit)))throw invalid();return {variant_id:row.variant_id,quantity:exactQuantity(row.quantity,row.unit),unit:row.unit as string};});
  if(new Set(lines.map(l=>l.variant_id)).size!==lines.length)throw invalid();
  return {lines:lines.sort((a,b)=>a.variant_id<b.variant_id?-1:a.variant_id>b.variant_id?1:0)};
 }
 if(action==='create'){
  fields(input,['quote_id','channel','method']);if(!uuid(input.quote_id)||input.channel!=='INTERNAL_OPERATOR'||!['PICKUP','DELIVERY'].includes(String(input.method)))throw invalid();
  return {quote_id:input.quote_id,channel:'INTERNAL_OPERATOR',method:input.method as string};
 }
 const names=['order_id','expected_version',...(action==='prepare'?['line_id','allocation_id','quantity','unit','measurement']:action==='cancel'?['reason']:[])];fields(input,names);
 if(!uuid(input.order_id)||!integer(input.expected_version))throw invalid();
 const result:Payload={order_id:input.order_id,expected_version:input.expected_version};
 if(action==='cancel'){
  if(typeof input.reason!=='string'||!input.reason||input.reason!==input.reason.trim()||input.reason.length>255||/[\u0000-\u001f\u007f]/.test(input.reason))throw invalid();result.reason=input.reason;
 }
 if(action==='prepare'){
  if(!uuid(input.line_id)||!uuid(input.allocation_id)||!['EACH','G'].includes(String(input.unit)))throw invalid();
  Object.assign(result,{line_id:input.line_id,allocation_id:input.allocation_id,quantity:exactQuantity(input.quantity,input.unit),unit:input.unit});
  const m=input.measurement;
  if(m===null)result.measurement=null;
  else{
   if(!record(m))throw invalid();fields(m,['id','net','unit','resolution','observed_at','provenance','verified','stable']);
   if(!uuid(m.id)||m.unit!=='G'||m.provenance!=='FICTIONAL_MANUAL'||m.verified!==true||m.stable!==true||!validMeasurementTimestamp(m.observed_at))throw invalid();
   result.measurement={id:m.id,net:exactQuantity(m.net,'G'),unit:'G',resolution:exactQuantity(m.resolution,'G'),observed_at:new Date(m.observed_at).toISOString(),provenance:'FICTIONAL_MANUAL',verified:true,stable:true};
  }
 }
 return result;
}

export type Commercial = {variant_id:string;product_id:string;product_name:string;variant_label:string;sku:string;category_id:string|null;product_active:boolean;variant_active:boolean;measurement:{version:string;sale_unit:'EACH'|'G'|'KG'|null;net_content_amount:string|null;net_content_unit:'G'|'KG'|null}|null;price:{id:string;amount_ars:string;basis:'PER_VARIANT'|'PER_KG';currency:'ARS'}|null};
export type Discovery = Commercial & {available_base_quantity:string;accounting_unit:'EACH'|'G'|null;eligible:boolean};
export type QuoteLine = {variant_id:string;quantity:string;unit:'EACH'|'G'|'KG';commercial:Commercial;base_quantity:string;accounting_unit:'EACH'|'G';amount_ars:string;rounding:'HALF_EVEN_CENTS_PER_LINE';requested_mass_is_measurement:false};
export type OrderQuote = {id:string;state:'QUOTED'|'CONSUMED'|'EXPIRED';expires_at:string;created_at:string;currency:'ARS';total_ars:string;lines:QuoteLine[]};
export type Evidence = {id:string;net:string;unit:'G';resolution:string;observed_at:string;provenance:'FICTIONAL_MANUAL';verified:true;stable:true};
export type Preparation = {allocation_id:string;base_quantity:string;measurement:Evidence|null};
export type OrderLine = QuoteLine & {id:string;prepared_base_quantity:string;preparation:Preparation[]};
export type Allocation = {id:string;variant_id:string;base_quantity:string;lot_id:string;lot_code:string;location_id:string;location_code:string;movement_id:string|null};
export type OrderHistory = {id:string;operation_id:string;version:string;actor_id:string;action:string;created_at:string;details:Record<string,Json>};
export type Order = {web_payment?:WebFunding;id:string;quote_id:string;actor_id:string;channel:'INTERNAL_OPERATOR'|'ISOLATED_STOREFRONT';method:'PICKUP'|'DELIVERY';state:OrderState;effective_state:OrderState;version:string;currency:'ARS';total_ars:string;designation:'FICTIONAL_UNSETTLED'|'FICTIONAL_WEB_SIMULATOR';created_at:string;updated_at:string;reservation:{id:string;state:string;effective_state:string;expires_at:string;allocations:Allocation[]};lines:OrderLine[];history:OrderHistory[];history_before_version:string|null;notice:string};
export type OrderPage = {items:Pick<Order,'id'|'state'|'version'|'method'|'total_ars'|'currency'|'created_at'|'designation'>[];next_cursor:string|null};
export type Receipt = {operation_id:string;actor_id:string;action:OrderAction;request_sha256:string;request:Payload;result:OrderQuote|Order};
export type Rejection = Omit<Receipt,'result'> & {status:'REJECTED'};

function validCommercial(v:unknown):v is Commercial {
 if(!record(v)||!uuid(v.variant_id)||!uuid(v.product_id)||typeof v.product_name!=='string'||typeof v.variant_label!=='string'||typeof v.sku!=='string'||!(v.category_id===null||uuid(v.category_id))||typeof v.product_active!=='boolean'||typeof v.variant_active!=='boolean')return false;
 const p=v.price,m=v.measurement;
 return (p===null||record(p)&&uuid(p.id)&&money(p.amount_ars)&&['PER_VARIANT','PER_KG'].includes(String(p.basis))&&p.currency==='ARS')
  &&(m===null||record(m)&&integer(m.version)&&[null,'EACH','G','KG'].includes(m.sale_unit as null|string)&&
   (m.net_content_amount===null&&m.net_content_unit===null||typeof m.net_content_amount==='string'&&/^(0|[1-9][0-9]*)\.[0-9]{6}$/.test(m.net_content_amount)&&['G','KG'].includes(String(m.net_content_unit))));
}
function validLine(v:unknown):v is QuoteLine {
 if(!record(v)||!uuid(v.variant_id)||!validCommercial(v.commercial)||v.commercial.variant_id!==v.variant_id||!integer(v.base_quantity)||!money(v.amount_ars)||v.rounding!=='HALF_EVEN_CENTS_PER_LINE'||v.requested_mass_is_measurement!==false||!['EACH','G'].includes(String(v.accounting_unit)))return false;
 try{const q=normalizeOrderPayload('quote',{lines:[{variant_id:v.variant_id,quantity:v.quantity,unit:v.unit}]}).lines as Payload[];return q[0].quantity===v.quantity&&(v.unit==='EACH'?v.accounting_unit==='EACH'&&v.base_quantity===v.quantity:v.accounting_unit==='G'&&quantityBase(v.unit==='KG'?convertMass(v.quantity as string,'KG','G')!:v.quantity as string,'G')?.toString()===v.base_quantity);}catch{return false;}
}
function validLines(v:unknown,total:unknown):v is QuoteLine[]{return Array.isArray(v)&&v.length>0&&v.length<=30&&money(total)&&v.every(validLine)&&new Set(v.map(l=>l.variant_id)).size===v.length&&v.reduce((n,l)=>n+cents(l.amount_ars),0n)===cents(total);}
export function validOrderQuote(v:unknown):v is OrderQuote {return record(v)&&uuid(v.id)&&['QUOTED','CONSUMED','EXPIRED'].includes(String(v.state))&&v.currency==='ARS'&&validLines(v.lines,v.total_ars)&&validMeasurementTimestamp(v.expires_at)&&validMeasurementTimestamp(v.created_at);}
function validEvidence(v:unknown):v is Evidence {return record(v)&&uuid(v.id)&&v.unit==='G'&&v.provenance==='FICTIONAL_MANUAL'&&v.verified===true&&v.stable===true&&validMeasurementTimestamp(v.observed_at)&&typeof v.net==='string'&&quantityBase(v.net,'G')!==null&&quantityBase(v.net,'G')!>0n&&typeof v.resolution==='string'&&quantityBase(v.resolution,'G')!==null&&quantityBase(v.resolution,'G')!>0n;}
export function validOrder(v:unknown, channel:'INTERNAL_OPERATOR'|'ISOLATED_STOREFRONT'='INTERNAL_OPERATOR'):v is Order {
 const owner=(value:unknown)=>actor(value)||channel==='ISOLATED_STOREFRONT'&&typeof value==='string'&&value.startsWith('guest:')&&uuid(value.slice(6));
 if(!record(v)||(v.web_payment!==undefined&&(channel!=='ISOLATED_STOREFRONT'||!validFunding(v.web_payment)))||!uuid(v.id)||!uuid(v.quote_id)||!owner(v.actor_id)||v.channel!==channel||!['PICKUP','DELIVERY'].includes(String(v.method))||!orderStates.includes(v.state as OrderState)||!orderStates.includes(v.effective_state as OrderState)||!integer(v.version)||v.currency!=='ARS'||v.designation!==(v.web_payment===undefined?'FICTIONAL_UNSETTLED':'FICTIONAL_WEB_SIMULATOR')||!validMeasurementTimestamp(v.created_at)||!validMeasurementTimestamp(v.updated_at)||!validLines(v.lines,v.total_ars)||typeof v.notice!=='string')return false;
 const r=v.reservation;
 if(!record(r)||!uuid(r.id)||!['ACTIVE','RELEASED','EXPIRED','CONSUMED'].includes(String(r.state))||!['ACTIVE','RELEASED','EXPIRED','CONSUMED','INVALIDATED'].includes(String(r.effective_state))||!validMeasurementTimestamp(r.expires_at)||!Array.isArray(r.allocations)||r.allocations.length<1||r.allocations.length>200)return false;
 const allocations=r.allocations;
 if(!allocations.every(a=>record(a)&&uuid(a.id)&&uuid(a.variant_id)&&integer(a.base_quantity)&&uuid(a.lot_id)&&typeof a.lot_code==='string'&&uuid(a.location_id)&&typeof a.location_code==='string'&&(a.movement_id===null||uuid(a.movement_id)))||new Set(allocations.map(a=>a.id)).size!==allocations.length)return false;
 for(const row of v.lines){
  const line=row as unknown as OrderLine;
  if(!uuid(line.id)||!nonnegative(line.prepared_base_quantity)||!Array.isArray(line.preparation)||line.preparation.length>200||!line.preparation.every(p=>uuid(p?.allocation_id)&&integer(p.base_quantity)&&(p.measurement===null||validEvidence(p.measurement)))||new Set(line.preparation.map(p=>p.allocation_id)).size!==line.preparation.length)return false;
  const own=allocations.filter(a=>a.variant_id===line.variant_id);
  if(own.reduce((n,a)=>n+BigInt(a.base_quantity as string),0n)!==BigInt(line.base_quantity)||line.preparation.reduce((n,p)=>n+BigInt(p.base_quantity),0n)!==BigInt(line.prepared_base_quantity)||BigInt(line.prepared_base_quantity)>BigInt(line.base_quantity))return false;
  if(line.preparation.some(p=>!own.some(a=>a.id===p.allocation_id&&BigInt(p.base_quantity)<=BigInt(a.base_quantity as string))||line.accounting_unit==='G'&&(p.measurement===null||quantityBase(p.measurement.net,'G')!==BigInt(p.base_quantity))||line.accounting_unit==='EACH'&&p.measurement!==null))return false;
 }
 return (v.history_before_version===null||integer(v.history_before_version))&&Array.isArray(v.history)&&v.history.length<=50&&v.history.every(e=>record(e)&&uuid(e.id)&&uuid(e.operation_id)&&integer(e.version)&&owner(e.actor_id)&&typeof e.action==='string'&&e.action.startsWith('orders.')&&record(e.details)&&validMeasurementTimestamp(e.created_at));
}
export function validReceipt(v:unknown):v is Receipt {return record(v)&&uuid(v.operation_id)&&actor(v.actor_id)&&orderActions.includes(v.action as OrderAction)&&typeof v.request_sha256==='string'&&/^[0-9a-f]{64}$/.test(v.request_sha256)&&record(v.request)&&(v.action==='quote'?validOrderQuote(v.result):validOrder(v.result));}
function validRejection(v:unknown):v is Rejection {return record(v)&&uuid(v.operation_id)&&actor(v.actor_id)&&orderActions.includes(v.action as OrderAction)&&typeof v.request_sha256==='string'&&/^[0-9a-f]{64}$/.test(v.request_sha256)&&record(v.request)&&v.status==='REJECTED';}
export class OrderRejected extends OperatorError {constructor(code:string, public rejection:Rejection){super(code);}}
export async function sendOrder(action:OrderAction,operationId:string,payload:Payload):Promise<Receipt>{
 const {csrf_token}=await request<{csrf_token:string}>('/auth/csrf');
 const path=action==='quote'?'/orders/quotes':action==='create'?'/orders':`/orders/${payload.order_id}/${action}`;
 let rejection:unknown;
 const fetcher:typeof fetch=async(...args)=>{const response=await fetch(...args);if([400,404,409].includes(response.status)){try{const body=await response.clone().json();rejection=body?.rejection;}catch{/* request() still classifies an unreadable response as uncertain. */}}return response;};
 let result:unknown;
 try{result=await request(path,{method:'POST',headers:{'Content-Type':'application/json','X-CSRFToken':csrf_token},body:JSON.stringify({operation_id:operationId,payload})},fetcher);}
 catch(error){if(error instanceof OperatorError&&!error.uncertain&&validRejection(rejection))throw new OrderRejected(error.code,rejection);throw error;}
 if(!validReceipt(result))throw new OperatorError('invalid_response',undefined,true);
 return result;
}
export async function lookupOrderOperation(id:string):Promise<Receipt>{const r=await request<unknown>(`/orders/operations/${id}`);if(!validReceipt(r))throw new OperatorError('invalid_response');return r;}
export async function getOrder(id:string,before:string|null=null):Promise<Order>{const r=await request<unknown>(`/orders/${id}${before?`?before_version=${before}`:''}`);if(!validOrder(r)||r.id!==id)throw new OperatorError('invalid_response');return r;}
export async function getOrderQuote(id:string):Promise<OrderQuote>{const r=await request<unknown>(`/orders/quotes/${id}`);if(!validOrderQuote(r)||r.id!==id)throw new OperatorError('invalid_response');return r;}
export async function orderDiscovery(search:string,after:string|null=null){const query=new URLSearchParams({search,...(after?{after}:{})});const r=await request<{items:Discovery[];next_cursor:string|null}>(`/orders/products?${query}`);if(!r||!Array.isArray(r.items)||r.items.length>50||!r.items.every(v=>validCommercial(v)&&nonnegative(v.available_base_quantity)&&(v.accounting_unit===null||['EACH','G'].includes(v.accounting_unit))&&typeof v.eligible==='boolean')||!(r.next_cursor===null||uuid(r.next_cursor)))throw new OperatorError('invalid_response');return r;}
export async function orderPage(search:string,state:string,after:string|null=null):Promise<OrderPage>{const query=new URLSearchParams({search,state,...(after?{after}:{})});const r=await request<OrderPage>(`/orders?${query}`);if(!r||!Array.isArray(r.items)||r.items.length>50||!r.items.every(v=>uuid(v.id)&&orderStates.includes(v.state)&&integer(v.version)&&['PICKUP','DELIVERY'].includes(v.method)&&money(v.total_ars)&&v.currency==='ARS'&&v.designation==='FICTIONAL_UNSETTLED'&&validMeasurementTimestamp(v.created_at))||!(r.next_cursor===null||uuid(r.next_cursor)))throw new OperatorError('invalid_response');return r;}
export function newerOrder(current:Order|null,incoming:Order){return current?.id===incoming.id&&BigInt(current.version)>BigInt(incoming.version)?current:incoming;}
export function orderMessage(error:unknown){if(error instanceof OperatorError&&error.uncertain)return 'Resultado incierto. Conservamos la identidad: no reenvíes. Consultá la operación; una ausencia no demuestra que falló.';if(error instanceof OperatorError&&error.code==='orders_conflict')return 'El estado, la reserva o la cotización cambió. Conservamos el borrador. Consultá y revisá explícitamente antes de otra escritura.';if(error instanceof OperatorError&&error.code==='orders_not_found')return 'No observado o no autorizado. Si es una operación pendiente, su ausencia no demuestra que falló.';return 'No pudimos completar la operación. Revisá datos, sesión y permisos; no borres una operación incierta.';}
