"use client";
import {useState} from 'react';
import {CartLine} from '@/lib/pos-api';
import {Device,hardware,capturedLine} from '@/lib/pos-hardware';
export function PosMeasurementCapture({variantId,quantity,unit,resolution,gross,tare,devices,canDevice,disabled,onCapturing,onCaptured}:{variantId:string;quantity:string;unit:'G'|'KG';resolution:string;gross:string;tare:string;devices:Device[];canDevice:boolean;disabled:boolean;onCapturing:(busy:boolean)=>void;onCaptured:(m:NonNullable<CartLine['measurement']>)=>void}){
 // Intent/hierarchy: explicit new observation before an unchanged commercial command.
 // Use existing Libro operativo inset, ink/accent/focus tokens, 16px native inputs,
 // 4px grid and 44px controls; freshness is text, never color alone.
 const [deviceId,setDeviceId]=useState('');const [stable,setStable]=useState(false);const [busy,setBusy]=useState(false);const [error,setError]=useState('');
 async function capture(){setBusy(true);onCapturing(true);setError('');try{const data={net:quantity,unit,source:deviceId?'device' as const:'manual' as const,measured_at:new Date().toISOString(),resolution,gross:gross||null,tare:tare||null};
  if(deviceId){const c=await hardware.capture(variantId,data,deviceId,stable);onCaptured(capturedLine(c));}else onCaptured(data);
 }catch{setError('Captura rechazada o no confirmada. No se usa ninguna lectura antigua. Revisá origen, conexión, estabilidad y resolución.');}finally{setBusy(false);onCapturing(false);}}
 return <section className="workspace-edit-block" aria-label="Captura explícita de medición" aria-busy={busy}><h4>Nueva observación · Revisión requerida</h4><p>Precisión contable: miligramos. No acredita resolución legal ni exactitud de una balanza. Vigencia técnica: 120 segundos.</p>
 {canDevice&&<><label>Origen de medición<select value={deviceId} onChange={e=>{setDeviceId(e.target.value);setStable(false);}} disabled={disabled||busy}><option value="">Observación manual del operador</option>{devices.filter(d=>d.kind==='SCALE').map(d=><option key={d.id} value={d.id}>{d.code} · SIMULATED · {d.connection}</option>)}</select></label>{deviceId&&<label className="pos-review"><input type="checkbox" checked={stable} disabled={disabled||busy} onChange={e=>setStable(e.target.checked)}/>La lectura del simulador es estable</label>}</>}
 <button type="button" disabled={disabled||busy||!!deviceId&&!stable} onClick={()=>void capture()}>Capturar nueva medición para revisión</button>{busy&&<p role="status">Verificando captura…</p>}{error&&<p role="alert">{error}</p>}</section>;
}
