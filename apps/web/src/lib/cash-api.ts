import { OperatorError, post, request, validMeasurementTimestamp, validPositiveInteger } from "./operations-api";
import { Sale, validSale } from "./pos-api";

export type Register = {id:string;code:string;name:string;assigned_actor_id:string;active:boolean;version:string};
export type CashSession = {id:string;register_id:string;register_code:string;register_name:string;responsible_actor_id:string;state:"OPEN"|"COUNTED"|"CLOSED";version:string;opening_ars:string;opened_at:string;opened_by:string;closed_at:string|null;closed_by:string|null};
export type TenderKind="CASH"|"CARD"|"TRANSFER"|"QR";
export type TenderDraft={kind:TenderKind;applied_ars:string;received_ars:string};
export type Settlement={id:string;sale_id:string;session_id:string;amount_ars:string;currency:"ARS";provenance:"LOCAL_SIMULATED";created_at:string;tenders:(TenderDraft&{id:string;change_ars:string;provenance:"LOCAL_SIMULATED"})[]};
export type Count={id:string;counted_ars:string;session_version:string};
export type Closing={opening_ars:string;expected_ars:string;counted_ars:string;variance_ars:string;ledger_by_kind:Record<string,string>;sales_count:number;sales_ars:string;returns_count:number;returns_ars:string;tender_sales:Record<string,string>;tender_refunds:Record<string,string>;currency:"ARS";provenance:"LOCAL_SIMULATED"};
export type StockReturnTrace={original_allocation_id:string;original_lot_id:string;returned_lot_id:string;location_id:string;quantity_base:string;unit:"EACH"|"G";status:"QUARANTINE"|"BLOCKED";stock_movement_id:string};
export type ReturnReceipt={id:string;sale_id:string;session_id:string;operation_id:string;amount_ars:string;actor_id:string;reason:string;created_at:string;provenance:"LOCAL_SIMULATED";lines:{original_line_id:string;quantity_base:string;unit:"EACH"|"G";amount_ars:string;disposition:"NONE"|"PENDING_INSPECTION"|"UNSUITABLE";stock_trace:StockReturnTrace[]}[];refunds:{tender_id:string;amount_ars:string;kind:TenderKind;provenance:"LOCAL_SIMULATED"}[]};
export type CashRead={session:CashSession;count?:Count;review?:Closing;closing?:Closing;expected_ars?:string;ledger?:{id:string;operation_id:string;kind:string;direction:"IN"|"OUT";amount_ars:string;actor_id:string;reason:string|null;created_at:string}[]};
export type FinancialAction="register.saved"|"session.opened"|"sale.settled"|"cash.deposited"|"cash.withdrawn"|"sale.returned"|"session.counted"|"session.closed";
export type FinancialResult={operation_id:string;action:FinancialAction;register?:Register;session?:CashSession;sale?:Sale;settlement?:Settlement;count?:Count;closing?:Closing;return?:ReturnReceipt};
export type SaleFinancials={sale:Sale;settlement:Settlement|null;returns:ReturnReceipt[]};
export const financialActions:FinancialAction[]=["register.saved","session.opened","sale.settled","cash.deposited","cash.withdrawn","sale.returned","session.counted","session.closed"];
export const uuid=(v:unknown):v is string=>typeof v==="string"&&/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(v);
export const exactMoney=(v:unknown):v is string=>typeof v==="string"&&/^(?:0|[1-9][0-9]{0,11})\.[0-9]{2}$/.test(v);
const actor=(v:unknown)=>typeof v==="string"&&/^[1-9][0-9]{0,18}$/.test(v);
const text=(v:unknown,max:number)=>typeof v==="string"&&v.length>0&&v.length<=max&&!/[\u0000-\u001f\u007f]/.test(v);
const cents=(v:string)=>BigInt(v.replace(".",""));
const object=(v:unknown):v is Record<string,unknown>=>typeof v==="object"&&v!==null&&!Array.isArray(v);
function rowsMoney(v:unknown,allowed:string[]):v is Record<string,string>{return object(v)&&Object.entries(v).every(([k,x])=>allowed.includes(k)&&exactMoney(x));}
export function validRegister(r:Register):boolean{return Boolean(r&&uuid(r.id)&&text(r.code,40)&&text(r.name,120)&&actor(r.assigned_actor_id)&&typeof r.active==="boolean"&&typeof r.version==="string"&&validPositiveInteger(r.version));}
export function validCashSession(s:CashSession):boolean{return Boolean(s&&uuid(s.id)&&uuid(s.register_id)&&text(s.register_code,40)&&text(s.register_name,120)&&actor(s.responsible_actor_id)&&["OPEN","COUNTED","CLOSED"].includes(s.state)&&typeof s.version==="string"&&validPositiveInteger(s.version)&&exactMoney(s.opening_ars)&&validMeasurementTimestamp(s.opened_at)&&actor(s.opened_by)&&(s.state==="CLOSED"?validMeasurementTimestamp(s.closed_at)&&actor(s.closed_by):s.closed_at===null&&s.closed_by===null));}
export function validSettlement(s:Settlement):boolean{return Boolean(s&&uuid(s.id)&&uuid(s.sale_id)&&uuid(s.session_id)&&exactMoney(s.amount_ars)&&cents(s.amount_ars)>0n&&s.currency==="ARS"&&s.provenance==="LOCAL_SIMULATED"&&validMeasurementTimestamp(s.created_at)&&Array.isArray(s.tenders)&&s.tenders.length>0&&s.tenders.length<=4&&new Set(s.tenders.map(t=>t?.kind)).size===s.tenders.length&&new Set(s.tenders.map(t=>t?.id)).size===s.tenders.length&&s.tenders.every(t=>t&&uuid(t.id)&&["CASH","CARD","TRANSFER","QR"].includes(t.kind)&&t.provenance==="LOCAL_SIMULATED"&&exactMoney(t.applied_ars)&&exactMoney(t.received_ars)&&exactMoney(t.change_ars)&&cents(t.applied_ars)>0n&&cents(t.received_ars)===cents(t.applied_ars)+cents(t.change_ars)&&(t.kind==="CASH"||t.change_ars==="0.00"))&&s.tenders.reduce((n,t)=>n+cents(t.applied_ars),0n)===cents(s.amount_ars));}
function validCount(c:Count):boolean{return Boolean(c&&uuid(c.id)&&exactMoney(c.counted_ars)&&typeof c.session_version==="string"&&validPositiveInteger(c.session_version));}
export function validClosing(c:Closing):boolean{return Boolean(c&&exactMoney(c.opening_ars)&&exactMoney(c.expected_ars)&&exactMoney(c.counted_ars)&&typeof c.variance_ars==="string"&&/^-?(?:0|[1-9][0-9]{0,11})\.[0-9]{2}$/.test(c.variance_ars)&&cents(c.counted_ars)-cents(c.expected_ars)===cents(c.variance_ars)&&rowsMoney(c.ledger_by_kind,["OPENING","CASH_SALE","CASH_REFUND","DEPOSIT","WITHDRAWAL"])&&rowsMoney(c.tender_sales,["CASH","CARD","TRANSFER","QR"])&&rowsMoney(c.tender_refunds,["CASH","CARD","TRANSFER","QR"])&&Number.isSafeInteger(c.sales_count)&&c.sales_count>=0&&Number.isSafeInteger(c.returns_count)&&c.returns_count>=0&&exactMoney(c.sales_ars)&&exactMoney(c.returns_ars)&&c.currency==="ARS"&&c.provenance==="LOCAL_SIMULATED");}
export function validReturn(r:ReturnReceipt):boolean{return Boolean(r&&uuid(r.id)&&uuid(r.sale_id)&&uuid(r.session_id)&&uuid(r.operation_id)&&actor(r.actor_id)&&text(r.reason,255)&&validMeasurementTimestamp(r.created_at)&&exactMoney(r.amount_ars)&&r.provenance==="LOCAL_SIMULATED"&&Array.isArray(r.lines)&&r.lines.length>0&&r.lines.length<=30&&new Set(r.lines.map(l=>l?.original_line_id)).size===r.lines.length&&r.lines.every(l=>l&&uuid(l.original_line_id)&&typeof l.quantity_base==="string"&&validPositiveInteger(l.quantity_base)&&["EACH","G"].includes(l.unit)&&exactMoney(l.amount_ars)&&["NONE","PENDING_INSPECTION","UNSUITABLE"].includes(l.disposition)&&Array.isArray(l.stock_trace)&&(l.disposition==="NONE"?l.stock_trace.length===0:l.stock_trace.length>0)&&l.stock_trace.every(t=>t&&uuid(t.original_allocation_id)&&uuid(t.original_lot_id)&&uuid(t.returned_lot_id)&&uuid(t.location_id)&&uuid(t.stock_movement_id)&&t.unit===l.unit&&typeof t.quantity_base==="string"&&validPositiveInteger(t.quantity_base)&&t.status===(l.disposition==="UNSUITABLE"?"BLOCKED":"QUARANTINE")))&&r.lines.reduce((n,l)=>n+cents(l.amount_ars),0n)===cents(r.amount_ars)&&Array.isArray(r.refunds)&&r.refunds.length<=4&&new Set(r.refunds.map(a=>a?.tender_id)).size===r.refunds.length&&r.refunds.every(a=>a&&uuid(a.tender_id)&&exactMoney(a.amount_ars)&&cents(a.amount_ars)>0n&&["CASH","CARD","TRANSFER","QR"].includes(a.kind)&&a.provenance==="LOCAL_SIMULATED")&&r.refunds.reduce((n,a)=>n+cents(a.amount_ars),0n)===cents(r.amount_ars));}
export function validFinancialResult(r:FinancialResult,operationId?:string,action?:FinancialAction):boolean{
 if(!r||!uuid(r.operation_id)||!financialActions.includes(r.action)||(operationId&&r.operation_id!==operationId)||(action&&r.action!==action))return false;
 if(r.action==="register.saved")return Boolean(r.register&&validRegister(r.register));
 if(!r.session||!validCashSession(r.session))return false;
 switch(r.action){
  case "session.opened":return r.session.state==="OPEN";
  case "cash.deposited":case "cash.withdrawn":return r.session.state==="OPEN";
  case "sale.settled":return Boolean(r.sale&&validSale(r.sale,r.operation_id)&&r.sale.settlement==="LOCAL_SIMULATED"&&r.settlement&&validSettlement(r.settlement)&&r.settlement.sale_id===r.sale.id&&r.settlement.session_id===r.session.id&&r.settlement.amount_ars===r.sale.total_ars);
  case "sale.returned":return Boolean(r.return&&validReturn(r.return)&&r.return.operation_id===r.operation_id&&r.return.session_id===r.session.id);
  case "session.counted":return r.session.state==="COUNTED"&&Boolean(r.count&&validCount(r.count)&&r.count.session_version===r.session.version);
  case "session.closed":return r.session.state==="CLOSED"&&Boolean(r.closing&&validClosing(r.closing));
 }
}
function checked<T>(value:T,valid:boolean,write=false):T{if(!valid)throw new OperatorError("invalid_response",undefined,write);return value;}
export const cashApi={
 registers:async()=>{const r=await request<{items:Register[]}>("/pos/registers");return checked(r,Array.isArray(r?.items)&&r.items.length<=100&&r.items.every(validRegister));},
 sessions:async()=>{const r=await request<{items:CashSession[]}>("/pos/sessions");return checked(r,Array.isArray(r?.items)&&r.items.length<=100&&r.items.every(validCashSession));},
 session:async(id:string)=>{const r=await request<CashRead>(`/pos/sessions/${id}`);return checked(r,Boolean(validCashSession(r?.session)&&r.session.id===id&&(!r.count||validCount(r.count))&&(!r.closing||validClosing(r.closing))&&(!r.review||validClosing(r.review))&&(!r.expected_ars||exactMoney(r.expected_ars))&&(!r.ledger||Array.isArray(r.ledger)&&r.ledger.length<=100&&r.ledger.every(e=>e&&uuid(e.id)&&uuid(e.operation_id)&&["OPENING","CASH_SALE","CASH_REFUND","DEPOSIT","WITHDRAWAL"].includes(e.kind)&&["IN","OUT"].includes(e.direction)&&exactMoney(e.amount_ars)&&actor(e.actor_id)&&(e.reason===null||text(e.reason,255))&&validMeasurementTimestamp(e.created_at)))));},
 sale:async(id:string)=>{const r=await request<SaleFinancials>(`/pos/sales/${id}/financials`);return checked(r,Boolean(validSale(r?.sale)&&r.sale.id===id&&r.sale.lines.every(l=>uuid(l.line_id))&&(r.settlement===null||validSettlement(r.settlement)&&r.settlement.sale_id===id)&&Array.isArray(r.returns)&&r.returns.length<=100&&r.returns.every(x=>validReturn(x)&&x.sale_id===id)));},
 locations:async()=>{const r=await request<{items:{id:string;code:string;name:string}[]}>("/pos/return-locations");return checked(r,Array.isArray(r?.items)&&r.items.length<=100&&r.items.every(x=>x&&uuid(x.id)&&text(x.code,40)&&text(x.name,120)));},
 write:async(path:string,payload:Record<string,unknown>,action:FinancialAction)=>{const r=await post<FinancialResult>(path,payload);return checked(r,validFinancialResult(r,String(payload.operation_id),action),true);},
 operation:async(id:string,action:FinancialAction)=>{const r=await request<FinancialResult>(`/pos/financial-operations/${id}`);return checked(r,validFinancialResult(r,id,action));},
};
export function cashFailure(error:unknown):string{
 if(error instanceof OperatorError&&error.uncertain)return "Resultado financiero incierto. No reenvíes: consultá la operación. Una ausencia no demuestra que falló.";
 if(error instanceof OperatorError&&error.code==="pos_conflict")return "El estado cambió. Conservamos el borrador: consultá la sesión o venta vigente y revisá explícitamente antes de una nueva escritura.";
 if(error instanceof OperatorError&&error.code==="access_denied")return "No tenés autorización para esta operación o sesión.";
 return "No pudimos completar la operación. Revisá importes, cantidades, sesión y permisos. No reenvíes un resultado incierto.";
}

export type ReturnDraftLine={line_id:string;quantity:string;unit:"EACH"|"G";disposition:"NONE"|"PENDING_INSPECTION"|"UNSUITABLE";location_id:string|null};
export type ReturnPreview={sale_id:string;amount_ars:string;expected_return_state:string;currency:"ARS";provenance:"LOCAL_SIMULATED";lines:{line_id:string;amount_ars:string;quantity_base:string;unit:"EACH"|"G";disposition:ReturnDraftLine["disposition"];location_id:string|null}[];tenders:{tender_id:string;kind:TenderKind;remaining_ars:string}[]};
export function validReturnPreview(p:ReturnPreview,saleId:string):boolean{return Boolean(p&&p.sale_id===saleId&&exactMoney(p.amount_ars)&&typeof p.expected_return_state==="string"&&/^[0-9a-f]{64}$/.test(p.expected_return_state)&&p.currency==="ARS"&&p.provenance==="LOCAL_SIMULATED"&&Array.isArray(p.lines)&&p.lines.length>0&&p.lines.length<=30&&new Set(p.lines.map(l=>l?.line_id)).size===p.lines.length&&p.lines.every(l=>l&&uuid(l.line_id)&&exactMoney(l.amount_ars)&&typeof l.quantity_base==="string"&&validPositiveInteger(l.quantity_base)&&["EACH","G"].includes(l.unit)&&["NONE","PENDING_INSPECTION","UNSUITABLE"].includes(l.disposition)&&(l.disposition==="NONE"?l.location_id===null:uuid(l.location_id)))&&p.lines.reduce((n,l)=>n+cents(l.amount_ars),0n)===cents(p.amount_ars)&&Array.isArray(p.tenders)&&p.tenders.length>0&&p.tenders.length<=4&&p.tenders.every(t=>t&&uuid(t.tender_id)&&["CASH","CARD","TRANSFER","QR"].includes(t.kind)&&exactMoney(t.remaining_ars)));}
export async function previewReturn(saleId:string,lines:ReturnDraftLine[]):Promise<ReturnPreview>{
 const r=await post<ReturnPreview>(`/pos/sales/${saleId}/return-preview`,{lines});return checked(r,validReturnPreview(r,saleId));
}
export function baseQuantity(s:string,unit:"EACH"|"G"):string {if(unit==="EACH")return s;const n=BigInt(s);return `${n/1000n}.${String(n%1000n).padStart(3,"0")}`;}

export type FinancialHistoryRow={id:string;sale_id:string;session_id:string;actor_id:string;amount_ars:string;created_at:string;provenance:"LOCAL_SIMULATED"};
export async function financialHistory(after:string|null=null){
 const r=await request<{items:FinancialHistoryRow[];next_cursor:string|null}>(`/pos/financial-history${after?`?after=${after}`:""}`);
 return checked(r,Array.isArray(r?.items)&&r.items.length<=50&&(r.next_cursor===null||uuid(r.next_cursor))&&r.items.every(s=>s&&uuid(s.id)&&uuid(s.sale_id)&&uuid(s.session_id)&&actor(s.actor_id)&&exactMoney(s.amount_ars)&&validMeasurementTimestamp(s.created_at)&&s.provenance==="LOCAL_SIMULATED"));
}


export type PendingFinancial={operationId:string;action:FinancialAction;quoteId?:string};
export function parsePendingFinancial(s:string|null):PendingFinancial|null{
 if(!s)return null;
 try{const v=JSON.parse(s);return uuid(v?.operationId)&&financialActions.includes(v?.action)&&(v.quoteId===undefined||uuid(v.quoteId))?v:null;}catch{return null;}
}

// A saved operation is a receipt of the past, not authority to regress current
// session state or silently switch a drawer selected while recovery was pending.
export function nextCashSession(current:CashSession|null,incoming:CashSession,action:FinancialAction,recovering:boolean):CashSession{
 if(!current)return incoming;
 if(current.id!==incoming.id)return !recovering&&action==="session.opened"?incoming:current;
 const rank={OPEN:0,COUNTED:1,CLOSED:2};
 if(rank[incoming.state]<rank[current.state]||BigInt(incoming.version)<=BigInt(current.version))return current;
 return incoming;
}
