import { OperatorError, request, Session,clearOperatorState } from './operations-api';
import { uuid, financialActions } from './cash-api';

export const financialPendingKey='mira-pos-financial-pending-v2';
export const financialLock='mira-pos-financial-writer-v2';
export type SharedPending={version:2;actorId:string;operationId:string;action:string;quoteId?:string;context:string};
const actions=[...financialActions,'legacy.confirm'];
export function parseSharedPending(raw:string|null):SharedPending|null {
 if(!raw||raw.length>1500)return null;
 try{const p=JSON.parse(raw);return p?.version===2&&typeof p.actorId==='string'&&/^[1-9][0-9]{0,18}$/.test(p.actorId)&&uuid(p.operationId)&&actions.includes(p.action)&&(p.quoteId===undefined||uuid(p.quoteId))&&typeof p.context==='string'&&p.context.length<=100?p:null;}catch{return null;}
}
export function visiblePending(raw:string|null,actorId:string):SharedPending|null {const p=parseSharedPending(raw);return p?.actorId===actorId?p:null;}
export function readSharedPending():string|null {
 try{return localStorage.getItem(financialPendingKey)??(sessionStorage.getItem('mira-pos-financial-pending')||sessionStorage.getItem('mira-pos-pending')?'LEGACY_UNATTRIBUTED_PENDING':null);}catch{return 'STORAGE_UNAVAILABLE';}
}
export function subscribeSharedPending(callback:()=>void){const event=(e:StorageEvent)=>{if(e.key===financialPendingKey||e.key===null)callback();};window.addEventListener('storage',event);window.addEventListener(financialPendingKey,callback);return()=>{window.removeEventListener('storage',event);window.removeEventListener(financialPendingKey,callback);};}
function notify(){window.dispatchEvent(new Event(financialPendingKey));}
function store(p:SharedPending|null){if(p)localStorage.setItem(financialPendingKey,JSON.stringify(p));else localStorage.removeItem(financialPendingKey);notify();}
export async function sameAuthenticatedActor(actorId:string){
 const session=await request<Session>('/auth/session');
 if(!session.authenticated||session.actor_id!==actorId){clearOperatorState();if(typeof window!=='undefined')window.dispatchEvent(new Event('mira-session-ended'));throw new OperatorError('authentication_required');}
}
export async function underFinancialLock<T>(work:()=>Promise<T>):Promise<T>{
 if(!navigator.locks)throw new OperatorError('financial_coordination_unavailable');
 return navigator.locks.request(financialLock,{ifAvailable:true},async lock=>{if(!lock)throw new OperatorError('financial_operation_pending');return work();});
}
export async function financialWrite<T>(actorId:string,action:string,context:string,quoteId:string|undefined,send:(id:string)=>Promise<T>,accept:(value:T)=>void):Promise<T>{
 if(!/^[1-9][0-9]{0,18}$/.test(actorId)||!actions.includes(action)||context.length>100)throw new OperatorError('financial_coordination_unavailable');
 return underFinancialLock(async()=>{
  await sameAuthenticatedActor(actorId);
  if(readSharedPending())throw new OperatorError('financial_operation_pending');
  const p:SharedPending={version:2,actorId,operationId:crypto.randomUUID(),action,context,...(quoteId?{quoteId}:{})};
  try{store(p);}catch{throw new OperatorError('financial_coordination_unavailable');}
  let result:T;
  try{result=await send(p.operationId);}
  catch(e){if(e instanceof OperatorError&&!e.uncertain&&!['authentication_required','session_expired'].includes(e.code)){const current=visiblePending(readSharedPending(),actorId);if(current?.operationId===p.operationId)store(null);}throw e;}
  // A failed identity recheck after a committed response must preserve uncertainty.
  await sameAuthenticatedActor(actorId);accept(result);store(null);return result;
 });
}
export async function financialRecovery<T>(actorId:string,fetch:(pending:SharedPending)=>Promise<T>,accept:(value:T)=>void):Promise<T>{
 return underFinancialLock(async()=>{
  await sameAuthenticatedActor(actorId);const pending=visiblePending(readSharedPending(),actorId);
  if(!pending)throw new OperatorError('financial_operation_pending');
  const result=await fetch(pending);await sameAuthenticatedActor(actorId);
  if(visiblePending(readSharedPending(),actorId)?.operationId!==pending.operationId)throw new OperatorError('financial_operation_pending');
  accept(result);store(null);return result;
 });
}

export async function preserveLegacyPending(){if(sessionStorage.getItem("mira-pos-financial-pending")||sessionStorage.getItem("mira-pos-pending"))await underFinancialLock(async()=>{if(!localStorage.getItem(financialPendingKey))localStorage.setItem(financialPendingKey,"LEGACY_UNATTRIBUTED_PENDING");notify();});}
