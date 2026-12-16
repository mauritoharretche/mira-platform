'use client';
import Link from 'next/link';
import { FormEvent, useId, useRef, useState } from 'react';
import { Estimate, getEstimate, Product, ShopVariant, ShopError, shopMessage } from './api';
import { addCart } from './cart';
import { AvailabilityIndicator, ErrorState, QuantityTicket, UnitPrice } from './components';
import { formatPriceARS } from '@/lib/operations-api';
import { quantityBase, convertMass } from '@/lib/quantities';

export function VariantSelector({variants,selected,onChange,disabled=false}:{variants:ShopVariant[];selected:string;onChange:(id:string)=>void;disabled?:boolean}){return <label>Presentación<select value={selected} disabled={disabled} onChange={e=>onChange(e.target.value)}>{variants.map(v=><option key={v.id} value={v.id}>{v.title}</option>)}</select></label>;}
export function QuantityStepper({variant,value,onChange,disabled,unit=variant.unit,errorId}:{variant:ShopVariant;value:string;unit?:'EACH'|'G'|'KG';onChange:(v:string)=>void;disabled:boolean;errorId?:string}){
 const id=useId();
 function move(direction:bigint){const canonical=unit==='KG'?convertMass(value,'KG','G'):value;const base=canonical===null?null:quantityBase(canonical,variant.unit),increment=quantityBase(variant.increment,variant.unit);if(base===null||increment===null)return;const result=base+direction*increment;const minimum=quantityBase(variant.minimum,variant.unit)!,maximum=quantityBase(variant.maximum,variant.unit)!;if(result<minimum||result>maximum)return;const next=variant.unit==='EACH'?result.toString():`${result/1000n}.${(result%1000n).toString().padStart(3,'0')}`;onChange(unit==='KG'?convertMass(next,'G','KG')!:next);}
 return <div><label htmlFor={id}>Cantidad {unit==='EACH'?'en unidades':unit==='KG'?'solicitada en kilogramos':'solicitada en gramos'}</label><span className="shop-stepper"><button type="button" aria-label="Reducir cantidad" disabled={disabled} onClick={()=>move(-1n)}>−</button><input id={id} aria-invalid={errorId?true:undefined} aria-describedby={errorId} value={value} disabled={disabled} onChange={e=>onChange(e.target.value)} inputMode={variant.unit==='EACH'?'numeric':'decimal'} required maxLength={20}/><button type="button" aria-label="Aumentar cantidad" disabled={disabled} onClick={()=>move(1n)}>+</button></span></div>;
}
export function WeightSelector({variant,onChange,disabled}:{variant:ShopVariant;onChange:(v:string)=>void;disabled:boolean}){return <div className="shop-suggestions" aria-label="Cantidades revisadas">{variant.suggestions.map(q=><button type="button" className="shop-button-secondary" key={q} onClick={()=>onChange(q)} disabled={disabled}>{q} {variant.unit==='EACH'?'unidad(es)':'g'}</button>)}</div>;}
export function ProductSelection({product,compact=false}:{product:Product;compact?:boolean}){
 const unitId=useId(),quantityErrorId=useId();
 const [selected,setSelected]=useState(product.variants[0].id);const variant=product.variants.find(v=>v.id===selected)!;
 const [inputUnit,setInputUnit]=useState<'EACH'|'G'|'KG'>(variant.unit);
 const [quantity,setQuantity]=useState(variant.minimum);const [estimate,setEstimate]=useState<Estimate|null>(()=>({product_id:product.id,slug:product.slug,title:product.title,variant,
  quantity:variant.minimum,unit:variant.unit,base_quantity:quantityBase(variant.minimum,variant.unit)!.toString(),amount_ars:variant.default_amount_ars,publication_version:product.version}));
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[quantityError,setQuantityError]=useState(false),[status,setStatus]=useState('');const generation=useRef(0);
 function edit(q:string){generation.current++;setQuantity(q);setEstimate(null);setStatus('');setError('');setQuantityError(false);}
 async function consult(event:FormEvent){event.preventDefault();const token=++generation.current;setBusy(true);setError('');setQuantityError(false);setStatus('');
  try{const result=await getEstimate(variant.id,quantity,inputUnit);if(token===generation.current)setEstimate(result);}catch(e){if(token===generation.current){setError(shopMessage(e));setQuantityError(e instanceof ShopError&&e.code==='invalid_quantity'&&!e.uncertain);}}finally{if(token===generation.current)setBusy(false);}
 }
 function add(){if(!estimate||!estimate.variant.requestable)return;try{addCart({product_id:product.id,variant_id:estimate.variant.id,quantity:estimate.quantity,unit:estimate.unit,price_revision_id:estimate.variant.price_revision_id,policy_version:estimate.publication_version});setStatus('Cantidad agregada al carrito. Todavía no se reservó stock.');}catch(e){setError(shopMessage(e));}}
 return <div aria-busy={busy} className={compact?'shop-selection shop-selection-compact':'shop-selection'}>
  <form onSubmit={event=>void consult(event)} aria-label={`Elegir ${product.title}`}>
   {product.variants.length>1&&<VariantSelector variants={product.variants} selected={selected} disabled={busy} onChange={id=>{setSelected(id);setInputUnit(product.variants.find(v=>v.id===id)!.unit);edit(product.variants.find(v=>v.id===id)!.minimum);}}/>}
   <p className="shop-selected-identity">{variant.title}</p><UnitPrice variant={variant}/>
   {variant.unit==='G'&&<div><label htmlFor={unitId}>Unidad de la cantidad solicitada</label><select id={unitId} value={inputUnit} disabled={busy} onChange={e=>{const next=e.target.value as 'G'|'KG';const converted=convertMass(quantity,inputUnit as 'G'|'KG',next);setInputUnit(next);edit(converted??'');}}><option value="G">Gramos (g)</option><option value="KG">Kilogramos (kg)</option></select></div>}
   <QuantityStepper errorId={quantityError?quantityErrorId:undefined} variant={variant} unit={inputUnit} value={quantity} onChange={edit} disabled={busy}/>
   {!compact&&<WeightSelector variant={variant} onChange={value=>edit(inputUnit==='KG'?convertMass(value,'G','KG')!:value)} disabled={busy}/>}
   <p className="shop-muted">Mínimo {variant.minimum} · máximo {variant.maximum} · paso {variant.increment} {variant.unit==='EACH'?'unidad(es)':'g'}. {variant.unit==='G'?'Es una solicitud de peso; no una medición observada.':''}</p>
   {(!compact||!estimate)&&<button disabled={busy}>{busy?'Consultando…':compact?'Consultar importe':'Consultar importe y disponibilidad'}</button>}
  </form>
  {error&&<div id={quantityError?quantityErrorId:undefined}><ErrorState>{error}</ErrorState></div>}{estimate&&<>{compact?<dl className="shop-compact-ticket"><dt>Importe del servidor</dt><dd><strong>{formatPriceARS(estimate.amount_ars)}</strong></dd></dl>:<QuantityTicket estimate={estimate}/>}{inputUnit==='KG'&&<p>Ingresaste {quantity} kg. El servidor expresa la misma cantidad exacta como {estimate.quantity} g.</p>}<AvailabilityIndicator available={estimate.variant.requestable===true}/><button type="button" disabled={busy||!estimate.variant.requestable} onClick={add}>Agregar al carrito</button></>}
  <p role="status" className="shop-feedback">{status}</p>{status&&<Link href="/tienda/carrito" className="shop-button-secondary">Revisar mi carrito</Link>}
 </div>;
}
