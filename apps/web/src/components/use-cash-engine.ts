"use client";
import {useRef,useState,useSyncExternalStore} from 'react';
import {OperatorError} from '@/lib/operations-api';
import {cashApi,cashFailure,CashSession,FinancialAction,FinancialResult,parsePendingFinancial,nextCashSession} from '@/lib/cash-api';
import {financialWrite,financialRecovery,readSharedPending,subscribeSharedPending,visiblePending} from '@/lib/financial-coordinator';
import {Sale} from '@/lib/pos-api';
export function useCashEngine(onSale:(sale:Sale)=>void,actorId:string){
 const shared=useSyncExternalStore(subscribeSharedPending,readSharedPending,()=>null);
 const own=visiblePending(shared,actorId);const legacy=own?.action==='legacy.confirm';
 const serialized=legacy?null:own?JSON.stringify(own):shared?"FOREIGN_OR_INVALID_PENDING":null;const pending=parsePendingFinancial(serialized);
 const writing=useRef(false);const [busy,setBusy]=useState(false);const [error,setError]=useState('');const [status,setStatus]=useState('');
 const [session,setSession]=useState<CashSession|null>(null);const [receipt,setReceipt]=useState<FinancialResult|null>(null);
 function accept(result:FinancialResult,recovering=false){setReceipt(result);const incoming=result.session;if(incoming)setSession(current=>nextCashSession(current,incoming,result.action,recovering));if(result.sale)onSale(result.sale);setStatus('Operación local registrada. No es confirmación de un proveedor de pagos ni comprobante fiscal.');}
 async function write(action:FinancialAction,path:string,payload:Record<string,unknown>,onConflict?:()=>void){
  if(writing.current||shared)return null;writing.current=true;setBusy(true);setError('');setStatus('');
  try{
   const quoteId=typeof payload.quote_id==='string'?payload.quote_id:undefined;
   return await financialWrite(actorId,action,session?.id??'register-administration',quoteId,async operationId=>{
    const r=await cashApi.write(path,{...payload,operation_id:operationId},action);
    if(quoteId&&r.sale?.quote_id!==quoteId)throw new OperatorError('invalid_response',undefined,true);return r;
   },r=>accept(r));
  }catch(e){if(e instanceof OperatorError&&e.code==='pos_conflict')onConflict?.();setError(cashFailure(e));return null;}
  finally{writing.current=false;setBusy(false);}
 }
 async function read(work:()=>Promise<void>){if(writing.current)return;writing.current=true;setBusy(true);setError('');try{await work();}catch(e){setError(cashFailure(e));}finally{writing.current=false;setBusy(false);}}
 async function recover(){if(!pending)return;await read(async()=>{await financialRecovery(actorId,async p=>{const r=await cashApi.operation(p.operationId,p.action as FinancialAction);if(p.quoteId&&r.sale?.quote_id!==p.quoteId)throw new OperatorError('invalid_response');return r;},r=>accept(r,true));});}
 return {pending,serialized,busy,locked:busy||Boolean(shared),session,selectSession:setSession,receipt,error,status,write,read,recover};
}
export type CashEngine=ReturnType<typeof useCashEngine>;
