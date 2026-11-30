"use client";
import {useRef,useState,useSyncExternalStore} from "react";
import {OperatorError} from "@/lib/operations-api";
import {cashApi,cashFailure,CashSession,FinancialAction,FinancialResult,PendingFinancial,parsePendingFinancial,nextCashSession} from "@/lib/cash-api";
import {Sale} from "@/lib/pos-api";
const storageKey="mira-pos-financial-pending";
const subscribe=(f:()=>void)=>{window.addEventListener(storageKey,f);return()=>window.removeEventListener(storageKey,f);};
const readStorage=()=>{try{return sessionStorage.getItem(storageKey);}catch{return "STORAGE_UNAVAILABLE";}};
const serverSnapshot=()=>null;
function persist(value:PendingFinancial|null){if(value)sessionStorage.setItem(storageKey,JSON.stringify(value));else sessionStorage.removeItem(storageKey);window.dispatchEvent(new Event(storageKey));}
export function useCashEngine(onSale:(sale:Sale)=>void){
 const serialized=useSyncExternalStore(subscribe,readStorage,serverSnapshot);const pending=parsePendingFinancial(serialized);
 const writing=useRef(false);const [busy,setBusy]=useState(false);const [error,setError]=useState("");const [status,setStatus]=useState("");
 const [session,setSession]=useState<CashSession|null>(null);const [receipt,setReceipt]=useState<FinancialResult|null>(null);
 function accept(result:FinancialResult,recovering=false){persist(null);setReceipt(result);const incoming=result.session;if(incoming)setSession(current=>nextCashSession(current,incoming,result.action,recovering));if(result.sale)onSale(result.sale);setStatus("Operación local registrada. No es confirmación de un proveedor de pagos ni comprobante fiscal.");}
 async function write(action:FinancialAction,path:string,payload:Record<string,unknown>,onConflict?:()=>void){
  if(writing.current||serialized)return null;writing.current=true;setBusy(true);setError("");setStatus("");
  let sent=false;
  try{
   const operationId=crypto.randomUUID();const quoteId=typeof payload.quote_id==="string"?payload.quote_id:undefined;
   persist({operationId,action,...(quoteId?{quoteId}:{})});sent=true;
   const r=await cashApi.write(path,{...payload,operation_id:operationId},action);
   if(quoteId&&r.sale?.quote_id!==quoteId)throw new OperatorError("invalid_response",undefined,true);
   accept(r);return r;
  }catch(e){
   if(sent&&e instanceof OperatorError&&!e.uncertain){persist(null);if(e.code==="pos_conflict")onConflict?.();}
   setError(sent?cashFailure(e):"No pudimos conservar la identidad de operación. No se envió la escritura.");return null;
  }finally{writing.current=false;setBusy(false);}
 }
 async function read(work:()=>Promise<void>){if(writing.current)return;writing.current=true;setBusy(true);setError("");try{await work();}catch(e){setError(cashFailure(e));}finally{writing.current=false;setBusy(false);}}
 async function recover(){if(!pending)return;await read(async()=>{const r=await cashApi.operation(pending.operationId,pending.action);if(pending.quoteId&&r.sale?.quote_id!==pending.quoteId)throw new OperatorError("invalid_response");accept(r,true);});}
 return {pending,serialized,busy,locked:busy||Boolean(serialized),session,selectSession:setSession,receipt,error,status,write,read,recover};
}
export type CashEngine=ReturnType<typeof useCashEngine>;
