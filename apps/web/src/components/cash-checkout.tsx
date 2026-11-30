"use client";
import {useState} from "react";
import {exactMoney,TenderDraft,TenderKind} from "@/lib/cash-api";
import {Quote} from "@/lib/pos-api";
import {CashEngine} from "./use-cash-engine";

export function CashCheckout({engine,quote,reviewed,blocked,onConflict}:{engine:CashEngine;quote:Quote|null;reviewed:boolean;blocked:boolean;onConflict:()=>void}){
 const [tenders,setTenders]=useState<TenderDraft[]>([{kind:"CASH",applied_ars:"",received_ars:""}]);
 const [reviewedQuote,setReviewedQuote]=useState<string|null>(null);
 const canWrite=engine.session?.state==="OPEN"&&quote&&quote.total_ars!=="0.00"&&reviewed&&reviewedQuote===quote.id&&!blocked&&!engine.locked;
 function edit(index:number,patch:Partial<TenderDraft>){setTenders(old=>old.map((t,i)=>i===index?{...t,...patch}:t));setReviewedQuote(null);}
 return <section className="cash-checkout" aria-label="Liquidación local"><h3>En edición · Medios de liquidación</h3>
  <p>Efectivo registrado localmente. Tarjeta, transferencia y QR son simulaciones: no verifican un pago externo.</p>
  <p>{engine.session?`Sesión ${engine.session.id} · ${engine.session.state}`:"Abrí o seleccioná una sesión de caja para liquidar."}</p>
  {quote?.total_ars==="0.00"&&<p>Una cotización de total cero no puede liquidarse en este incremento. No se fabricará ningún medio de pago.</p>}
  <fieldset disabled={blocked||engine.locked}><legend>Asignación explícita ARS</legend>
  {tenders.map((t,i)=><div className="cash-tender" key={i}>
   <label>Medio {i+1}<select value={t.kind} onChange={e=>edit(i,{kind:e.target.value as TenderKind})}><option value="CASH">Efectivo local</option><option value="CARD">Tarjeta simulada</option><option value="TRANSFER">Transferencia simulada</option><option value="QR">QR simulado</option></select></label>
   <label>Importe aplicado {i+1}<input inputMode="decimal" value={t.applied_ars} placeholder="0.00" onChange={e=>edit(i,{applied_ars:e.target.value})}/></label>
   <label>{t.kind==="CASH"?"Efectivo recibido":"Importe simulado recibido"} {i+1}<input inputMode="decimal" value={t.received_ars} placeholder="0.00" onChange={e=>edit(i,{received_ars:e.target.value})}/></label>
   {t.kind==="CASH"&&exactMoney(t.received_ars)&&exactMoney(t.applied_ars)&&BigInt(t.received_ars.replace(".",""))>=BigInt(t.applied_ars.replace(".",""))&&<p>Vuelto preliminar ARS {formatCents(BigInt(t.received_ars.replace(".",""))-BigInt(t.applied_ars.replace(".","")))}</p>}
   {tenders.length>1&&<button type="button" onClick={()=>{setTenders(old=>old.filter((_,n)=>n!==i));setReviewedQuote(null);}}>Quitar medio {i+1}</button>}
  </div>)}
  {tenders.length<4&&<button type="button" onClick={()=>{setTenders(old=>[...old,{kind:["CASH","CARD","TRANSFER","QR"].find(k=>!old.some(t=>t.kind===k)) as TenderKind,applied_ars:"",received_ars:""}]);setReviewedQuote(null);}}>Agregar medio</button>}
  <p>Ingresá importes exactos con punto y dos decimales. El servidor exige que lo aplicado coincida con el total; el vuelto no es ingreso.</p>
  <label className="pos-review"><input type="checkbox" disabled={!quote||!reviewed} checked={Boolean(quote&&reviewedQuote===quote.id)} onChange={e=>setReviewedQuote(e.target.checked&&quote?quote.id:null)}/>Revisé los medios y el total de esta cotización</label>
  <button className="button-primary" disabled={!canWrite} onClick={()=>{if(canWrite&&quote&&engine.session)void engine.write("sale.settled","/pos/settlements",{quote_id:quote.id,session_id:engine.session.id,tenders},()=>{setReviewedQuote(null);onConflict();});}}>Liquidar venta local simulada</button>
  </fieldset>
  {engine.receipt?.settlement&&<section aria-label="Liquidación registrada"><h3>Registrado · Liquidación local simulada</h3><p>Sesión <code>{engine.receipt.settlement.session_id}</code></p><p>Total ARS {engine.receipt.settlement.amount_ars}. No verifica cobros externos ni emite comprobante fiscal.</p><ul>{engine.receipt.settlement.tenders.map(t=><li key={t.id}>{t.kind} · Aplicado ARS {t.applied_ars} · Recibido ARS {t.received_ars} · Vuelto ARS {t.change_ars}</li>)}</ul></section>}
 </section>;
}
function formatCents(n:bigint){return `${n/100n}.${String(n%100n).padStart(2,"0")}`;}
