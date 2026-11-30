"use client";
import {useState} from "react";
import {cashApi,SaleFinancials,ReturnDraftLine,ReturnPreview,previewReturn,baseQuantity,uuid,financialHistory,FinancialHistoryRow} from "@/lib/cash-api";
import {CashEngine} from "./use-cash-engine";

type Draft={quantity:string;disposition:ReturnDraftLine["disposition"];locationId:string};
export function CashReturnPanel({engine,blocked,canRead,canReturn}:{engine:CashEngine;blocked:boolean;canRead:boolean;canReturn:boolean}){
 const [saleId,setSaleId]=useState("");const [original,setOriginal]=useState<SaleFinancials|null>(null);
 const [draft,setDraft]=useState<Record<string,Draft>>({});const [refunds,setRefunds]=useState<Record<string,string>>({});
 const [locations,setLocations]=useState<{id:string;code:string;name:string}[]>([]);const [reason,setReason]=useState("");
 const [preview,setPreview]=useState<ReturnPreview|null>(null);const [reviewed,setReviewed]=useState(false);
 const [history,setHistory]=useState<FinancialHistoryRow[]>([]);const [cursor,setCursor]=useState<string|null>(null);
 const lock=blocked||engine.locked;
 async function loadSale(id:string){await engine.read(async()=>{const data=await cashApi.sale(id);const places=canReturn?await cashApi.locations():{items:[]};setSaleId(id);setOriginal(data);setLocations(places.items);setDraft({});setRefunds({});setPreview(null);setReviewed(false);});}
 function edit(id:string,patch:Partial<Draft>){setDraft(old=>({...old,[id]:{...(old[id]??{quantity:"",disposition:"NONE",locationId:""}),...patch}}));setPreview(null);setReviewed(false);}
 function lines():ReturnDraftLine[]{return (original?.sale.lines??[]).filter(l=>l.line_id&&draft[l.line_id]?.quantity).map(l=>({line_id:l.line_id!,quantity:draft[l.line_id!].quantity,unit:l.accounting_unit as "EACH"|"G",disposition:draft[l.line_id!].disposition,location_id:draft[l.line_id!].disposition==="NONE"?null:draft[l.line_id!].locationId}));}
 return <section className="panel cash-returns" aria-label="Devoluciones locales"><h2>Devoluciones · Registro original intacto</h2>
  <p>Una devolución monetaria no prueba aptitud del alimento. Una devolución física queda en cuarentena o bloqueada, sin volver a estar elegible.</p>
  {canRead&&<><button disabled={engine.busy} onClick={()=>void engine.read(async()=>{const r=await financialHistory();setHistory(r.items);setCursor(r.next_cursor);})}>Consultar ventas liquidadas</button><ul>{history.map(s=><li key={s.id}>{new Date(s.created_at).toLocaleString()} · ARS {s.amount_ars} · Operador {s.actor_id}<button disabled={engine.busy} onClick={()=>void loadSale(s.sale_id)}>Ver venta local {s.sale_id}</button></li>)}</ul>{cursor&&<button disabled={engine.busy} onClick={()=>void engine.read(async()=>{const r=await financialHistory(cursor);setHistory(r.items);setCursor(r.next_cursor);})}>Más ventas liquidadas</button>}</>}
  {canRead?<form onSubmit={e=>{e.preventDefault();if(uuid(saleId))void loadSale(saleId);}}>
   <label>Identidad de venta para devolución<input value={saleId} onChange={e=>{setSaleId(e.target.value);setOriginal(null);setPreview(null);setReviewed(false);}} required/></label><button disabled={engine.busy||!uuid(saleId)}>Consultar venta y devoluciones</button>
  </form>:<p>La consulta de detalles requiere permiso independiente de historial financiero.</p>}
  {original&&<><h3>Registrado · Venta {original.sale.id}</h3><p>Total original ARS {original.sale.total_ars} · {original.sale.settlement==="UNSETTLED"?"Sin liquidación histórica: no se inventarán medios ni reintegros.":"Liquidación local simulada"}</p>
   <p>Devoluciones registradas: {original.returns.length}</p><ul>{original.settlement?.tenders.map(t=><li key={t.id}>{t.kind} · Aplicado ARS {t.applied_ars} · Recibido ARS {t.received_ars} · Vuelto ARS {t.change_ars} · Simulación local</li>)}</ul>
   {original.settlement&&canReturn&&<form onSubmit={e=>{e.preventDefault();if(preview&&reviewed&&!lock&&reason.trim()&&engine.session?.state==="OPEN")void (async()=>{const result=await engine.write("sale.returned","/pos/returns",{session_id:engine.session!.id,sale_id:original.sale.id,lines:lines(),refunds:preview.tenders.filter(t=>refunds[t.tender_id]&&refunds[t.tender_id]!=="0.00").map(t=>({tender_id:t.tender_id,amount_ars:refunds[t.tender_id]})),reason,expected_return_state:preview.expected_return_state},()=>{setReviewed(false);setPreview(null);});if(result){const returned=result.return;if(returned)setOriginal(current=>current&&current.sale.id===returned.sale_id?{...current,returns:[...current.returns.filter(r=>r.id!==returned.id),returned]}:current);setPreview(null);setReviewed(false);setRefunds({});setDraft({});}})();}}>
    <fieldset disabled={lock}><legend>En edición · Cantidades y disposición</legend>
    {original.sale.lines.map(l=>{const id=l.line_id!;const d=draft[id]??{quantity:"",disposition:"NONE",locationId:""};return <section className="cash-return-line" key={id}>
     <h4>{l.product_name} · {l.sku}</h4><p>Vendido: {l.quantity} {l.unit} · ARS {l.amount_ars}</p>
     <label>Cantidad a devolver {l.sku}<input inputMode="decimal" value={d.quantity} placeholder="Dejar vacío para no devolver" onChange={e=>edit(id,{quantity:e.target.value})}/></label><p>Unidad de devolución: {l.accounting_unit}. Para masa, ingresá gramos exactos.</p>
     <label>Disposición {l.sku}<select value={d.disposition} onChange={e=>edit(id,{disposition:e.target.value as Draft["disposition"]})}><option value="NONE">Sin retorno físico</option><option value="PENDING_INSPECTION">Retorno físico a cuarentena</option><option value="UNSUITABLE">Retorno físico no apto, bloqueado</option></select></label>
     {d.disposition!=="NONE"&&<label>Ubicación de retorno {l.sku}<select value={d.locationId} onChange={e=>edit(id,{locationId:e.target.value})}><option value="">Elegí ubicación física</option>{locations.map(x=><option key={x.id} value={x.id}>{x.code} · {x.name}</option>)}</select></label>}
    </section>;})}
    <label>Motivo de devolución<input value={reason} maxLength={255} onChange={e=>{setReason(e.target.value);setReviewed(false);}} required/></label>
    <button type="button" disabled={!lines().length} onClick={()=>void engine.read(async()=>{setPreview(await previewReturn(original.sale.id,lines()));setReviewed(false);})}>Calcular devolución en servidor</button>
    {preview&&<section aria-label="Vista previa de devolución"><h3>Registrado · Cálculo de devolución</h3><p className="pos-total">Devolver ARS {preview.amount_ars}</p>
     <ul>{preview.lines.map(l=><li key={l.line_id}>{baseQuantity(l.quantity_base,l.unit)} {l.unit} · ARS {l.amount_ars} · {l.disposition==="NONE"?"sin retorno físico":l.disposition==="UNSUITABLE"?"bloqueado":"cuarentena"}</li>)}</ul>
     <p>Distribuí exactamente ese importe entre los medios originales. Los reintegros son registros simulados, no devoluciones ejecutadas por un proveedor.</p>
     {preview.tenders.map(t=><label key={t.tender_id}>Reintegrar {t.kind} · Saldo ARS {t.remaining_ars}<input inputMode="decimal" value={refunds[t.tender_id]??""} placeholder="0.00" onChange={e=>{setRefunds(old=>({...old,[t.tender_id]:e.target.value}));setReviewed(false);}}/></label>)}
     <label className="pos-review"><input type="checkbox" checked={reviewed} onChange={e=>setReviewed(e.target.checked)}/>Revisé devolución, disposición e importes originales</label>
     <button className="button-primary" disabled={!reviewed||engine.session?.state!=="OPEN"||!reason.trim()}>Registrar devolución local simulada</button>
    </section>}
    </fieldset>
   </form>}
  </>}
  {engine.receipt?.return&&<section aria-label="Devolución registrada"><h3>Devolución local registrada</h3><p>ARS {engine.receipt.return.amount_ars} · Operación <code>{engine.receipt.operation_id}</code></p><ul>{engine.receipt.return.lines.map(l=><li key={l.original_line_id}>{baseQuantity(l.quantity_base,l.unit)} {l.unit} · {l.disposition==="NONE"?"sin retorno físico":l.disposition==="UNSUITABLE"?"bloqueado":"cuarentena"}</li>)}</ul></section>}
 </section>;
}
