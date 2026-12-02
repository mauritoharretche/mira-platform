import {expect,test,Page} from "@playwright/test";
import {constants,openSync,writeFileSync,closeSync} from "node:fs";
import path from "node:path";

async function login(page:Page,project:string,scenario:string){
 await page.goto('/login');await page.getByLabel('Usuario',{exact:true}).fill(`fictional-${project}-${scenario}`);
 await page.getByLabel('Contraseña',{exact:true}).fill(process.env.MIRA_E2E_PASSWORD!);
 await page.getByRole('button',{name:'Iniciar sesión',exact:true}).click();await expect(page).toHaveURL(/\/operations\/catalog$/);
 await page.getByRole('link',{name:'Caja',exact:true}).click();await expect(page.getByRole('heading',{name:'Caja de demostración',exact:true})).toBeVisible();
}
async function openSession(page:Page,code:string,opening:string){
 const panel=page.getByRole('region',{name:'Sesión de caja',exact:true});
 await panel.getByRole('button',{name:'Consultar cajas y sesiones',exact:true}).click();
 await panel.getByText('Abrir una caja asignada',{exact:true}).click();
 const select=panel.getByRole('combobox',{name:'Caja asignada',exact:true});await expect(select).toHaveCount(1);
 await expect(select.locator('option').filter({hasText:code.toUpperCase()})).toHaveCount(1);
 const value=await select.locator('option').filter({hasText:code.toUpperCase()}).getAttribute('value');await select.selectOption(value!);
 await panel.getByLabel('Fondo inicial ARS',{exact:true}).fill(opening);await panel.getByRole('button',{name:'Registrar apertura de caja',exact:true}).click();
}
async function add(page:Page,sku:string,quantity:string,unit:'EACH'|'G'){
 const search=page.getByLabel('Código de barras exacto, SKU o comienzo del nombre',{exact:true});await search.fill(sku);await search.press('Enter');
 await page.getByRole('button',{name:`Elegir ${sku}`,exact:true}).click();const form=page.getByRole('form',{name:'Cantidad para carrito'});
 await form.getByLabel('Unidad de transacción',{exact:true}).selectOption(unit);await form.getByLabel('Cantidad',{exact:true}).fill(quantity);
 if(unit!=="EACH"){await form.getByRole("button",{name:"Capturar nueva medición para revisión",exact:true}).click();await form.getByRole("checkbox",{name:"Revisé esta nueva medición y su origen",exact:true}).check();}
 await form.getByRole('button',{name:'Agregar o actualizar línea',exact:true}).click();
}
async function quote(page:Page){
 await page.getByRole('button',{name:'Cotizar carrito',exact:true}).click();const region=page.getByRole('region',{name:'Cotización del servidor',exact:true});
 await expect(region).toBeVisible();await region.getByRole('checkbox',{name:'Revisé esta cotización y sus precios',exact:true}).check();
}
async function tender(page:Page,index:number,kind:string,applied:string,received:string){
 const r=page.getByRole('region',{name:'Liquidación local',exact:true});await r.getByRole("combobox",{name:`Medio ${index}`,exact:true}).selectOption(kind);
 await r.getByLabel(`Importe aplicado ${index}`,{exact:true}).fill(applied);await r.getByLabel(`${kind==='CASH'?'Efectivo recibido':'Importe simulado recibido'} ${index}`,{exact:true}).fill(received);
}
async function settle(page:Page){
 const r=page.getByRole('region',{name:'Liquidación local',exact:true});const review=r.getByRole('checkbox',{name:'Revisé los medios y el total de esta cotización',exact:true});await review.focus();await page.keyboard.press('Space');await expect(review).toBeChecked();
 const confirm=r.getByRole('button',{name:'Liquidar venta local simulada',exact:true});await confirm.focus();await page.keyboard.press('Enter');
}
function privateCapture(name:string,bytes:Buffer|string){const fd=openSync(path.join(process.env.MIRA_E2E_ARTIFACT_DIR!,name),constants.O_WRONLY|constants.O_CREAT|constants.O_EXCL,0o600);try{writeFileSync(fd,bytes);}finally{closeSync(fd);}}

test('cash-journey',async({page},info)=>{
 const project=info.project.name;const code=`CASH-${project}-cash-journey`;await login(page,project,'cash-journey');
 await expect(page.getByRole('button',{name:'Confirmar consumo sin liquidar',exact:true})).toHaveCount(0);
 await openSession(page,code,'1000.00');await expect(page.getByRole('heading',{name:'Registrado · Abierta',exact:true})).toBeVisible();
 await add(page,code+'-EACH','2','EACH');await add(page,code+'-MASS','250','G');await quote(page);
 const checkout=page.getByRole('region',{name:'Liquidación local',exact:true});
 await tender(page,1,'CASH','200.00','300.00');await checkout.getByRole('button',{name:'Agregar medio',exact:true}).click();await tender(page,2,'CARD','25.00','25.00');
 await settle(page);await expect(page.getByRole('heading',{name:'Venta registrada · Liquidación local simulada',exact:true})).toBeVisible();
 await expect(page.getByRole('region',{name:'Liquidación registrada',exact:true})).toContainText('Vuelto ARS 100.00');
 const record=page.getByRole('region',{name:'Operación registrada',exact:true});const saleId=await record.locator('code').first().textContent();
 await page.getByText('Movimientos, devoluciones y cierre',{exact:true}).click();
 const returns=page.getByRole('region',{name:'Devoluciones locales',exact:true});
 await returns.getByLabel('Identidad de venta para devolución',{exact:true}).fill(saleId!);await returns.getByRole('button',{name:'Consultar venta y devoluciones',exact:true}).click();
 await returns.getByLabel('Cantidad a devolver '+code+'-EACH',{exact:true}).fill('2');await returns.getByRole('combobox',{name:'Disposición '+code+'-EACH',exact:true}).selectOption('PENDING_INSPECTION');
 const location=returns.getByRole('combobox',{name:'Ubicación de retorno '+code+'-EACH',exact:true});await location.selectOption({label:`${code.toUpperCase()} · Fictional POS shelf`});
 await returns.getByLabel('Cantidad a devolver '+code+'-MASS',{exact:true}).fill('125');await returns.getByLabel('Motivo de devolución',{exact:true}).fill('Fictional partial mass and quarantined packages');
 await returns.getByRole('button',{name:'Calcular devolución en servidor',exact:true}).click();
 const preview=returns.getByRole('region',{name:'Vista previa de devolución',exact:true});await expect(preview).toContainText('Devolver ARS 212.50');
 await preview.getByLabel(/Reintegrar CASH/).fill('200.00');await preview.getByLabel(/Reintegrar CARD/).fill('12.50');
 await preview.getByRole('checkbox',{name:'Revisé devolución, disposición e importes originales',exact:true}).check();await preview.getByRole('button',{name:'Registrar devolución local simulada',exact:true}).click();
 await expect(returns.getByRole('region',{name:'Devolución registrada',exact:true})).toContainText('ARS 212.50');await expect(returns.getByText('Devoluciones registradas: 1',{exact:true})).toBeVisible();await expect(preview).toHaveCount(0);
 await returns.getByLabel('Cantidad a devolver '+code+'-MASS',{exact:true}).fill('125');await returns.getByLabel('Motivo de devolución',{exact:true}).fill('Fictional remaining mass completes full return');
 await returns.getByRole('button',{name:'Calcular devolución en servidor',exact:true}).click();await expect(preview).toContainText('Devolver ARS 12.50');
 await preview.getByLabel(/Reintegrar CARD/).fill('12.50');await preview.getByRole('checkbox',{name:'Revisé devolución, disposición e importes originales',exact:true}).check();await preview.getByRole('button',{name:'Registrar devolución local simulada',exact:true}).click();
 await expect(returns.getByRole('region',{name:'Devolución registrada',exact:true})).toContainText('ARS 12.50');await expect(returns.getByText('Devoluciones registradas: 2',{exact:true})).toBeVisible();
 const cash=page.getByRole('region',{name:'Movimientos y cierre de caja',exact:true});await cash.getByText('Registrar ingreso o retiro justificado',{exact:true}).click();
 await cash.getByLabel('Importe movimiento ARS',{exact:true}).fill('10.00');await cash.getByLabel('Motivo del movimiento',{exact:true}).fill('Fictional replenishment float');await cash.getByRole('button',{name:'Registrar movimiento de efectivo',exact:true}).click();
 await expect(cash.getByRole('button',{name:'Registrar movimiento de efectivo',exact:true})).toBeEnabled();
 await cash.getByRole('combobox',{name:'Tipo de movimiento',exact:true}).selectOption('WITHDRAWAL');await cash.getByLabel('Importe movimiento ARS',{exact:true}).fill('5.00');await cash.getByLabel('Motivo del movimiento',{exact:true}).fill('Fictional safe transfer');await cash.getByRole('button',{name:'Registrar movimiento de efectivo',exact:true}).click();
 await expect(cash.getByRole('button',{name:'Registrar movimiento de efectivo',exact:true})).toBeEnabled();
 await cash.getByText('Ingresar conteo ciego',{exact:true}).click();await cash.getByLabel('Efectivo contado ARS',{exact:true}).fill('1004.00');
 await cash.getByLabel('Efectivo contado ARS',{exact:true}).press('Tab');await expect(cash.getByRole('button',{name:'Registrar conteo y congelar sesión',exact:true})).toBeFocused();
 const focus=await cash.getByRole('button',{name:'Registrar conteo y congelar sesión',exact:true}).evaluate(e=>{const s=getComputedStyle(e);return {id:'cash-count-submit',outline:s.outlineStyle,width:s.outlineWidth,color:s.outlineColor};});expect(focus.outline).not.toBe('none');expect(parseFloat(focus.width)).toBeGreaterThanOrEqual(3);
 await page.keyboard.press('Shift+Tab');await expect(cash.getByLabel('Efectivo contado ARS',{exact:true})).toBeFocused();
 await cash.getByRole('button',{name:'Registrar conteo y congelar sesión',exact:true}).click();await expect(page.getByRole('heading',{name:'Registrado · Conteo congelado',exact:true})).toBeVisible();
 await page.getByRole('button',{name:'Consultar sesión vigente',exact:true}).click();const reconciliation=page.getByRole('region',{name:'Conciliación de caja',exact:true});await expect(reconciliation).toContainText('ARS 1005.00');await expect(reconciliation).toContainText('ARS -1.00');
 await cash.getByLabel('Explicación de la diferencia',{exact:true}).fill('Fictional one peso variance explicitly reviewed');await cash.getByRole('checkbox',{name:'Revisé el conteo y su diferencia para cerrar',exact:true}).check();await cash.getByRole('button',{name:'Cerrar sesión de caja',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Registrado · Cerrada',exact:true})).toBeVisible();await expect(cash.getByRole('button',{name:'Registrar movimiento de efectivo',exact:true})).toBeDisabled();
 const metrics=[];for(const width of [320,390,768,1024,1280,1440]){await page.setViewportSize({width,height:844});const result=await page.evaluate(()=>{
 function rgb(s:string){const n=s.match(/[0-9.]+/g);return n?n.slice(0,3).map(Number):[255,255,255];}
 function lum(v:number[]){const l=v.map(c=>{const x=c/255;return x<=0.04045?x/12.92:((x+0.055)/1.055)**2.4;});return l[0]*0.2126+l[1]*0.7152+l[2]*0.0722;}
 function contrast(a:string,b:string){const x=lum(rgb(a)),y=lum(rgb(b));return (Math.max(x,y)+0.05)/(Math.min(x,y)+0.05);}
 function bg(e:HTMLElement):string{const c=getComputedStyle(e).backgroundColor;return c==='transparent'||c==='rgba(0, 0, 0, 0)'?(e.parentElement?bg(e.parentElement):'rgb(255, 255, 255)'):c;}
 return {width:innerWidth,scrollWidth:document.documentElement.scrollWidth,controls:[...document.querySelectorAll<HTMLElement>('main button,main input,main select,main summary')].filter(e=>e.getBoundingClientRect().width>0).map((e,i)=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e),target=e instanceof HTMLInputElement&&e.type==='checkbox'?e.closest('label')??e:e,t=target.getBoundingClientRect(),outer=e.parentElement?bg(e.parentElement):bg(e);return {id:e.id||`cash-control-${i}`,width:r.width,height:r.height,targetWidth:t.width,targetHeight:t.height,disabled:e.matches(':disabled'),textContrast:contrast(s.color,bg(e)),essentialBoundaryContrast:Math.max(contrast(s.borderTopColor,outer),contrast(bg(e),outer))};})};
 });expect(result.scrollWidth).toBeLessThanOrEqual(result.width);for(const c of result.controls){expect(c.targetWidth).toBeGreaterThanOrEqual(44);expect(c.targetHeight).toBeGreaterThanOrEqual(44);if(!c.disabled)expect(c.textContrast).toBeGreaterThanOrEqual(4.5);}metrics.push(result);if([320,390,1280].includes(width))privateCapture(`cash-${project}-${width}-closed.png`,await page.screenshot({fullPage:true}));}
 privateCapture(`cash-${project}-responsive.json`,JSON.stringify({method:'Native Chromium viewport and computed styles; not actual Chrome zoom or full WCAG assessment',focus,metrics}));
});

test('cash-lost',async({page},info)=>{
 const project=info.project.name;const code=`CASH-${project}-cash-lost`;await login(page,project,'cash-lost');
 let openings=0,settlements=0;page.on('request',r=>{if(r.method()==='POST'&&r.url().endsWith('/pos/sessions'))openings++;if(r.method()==='POST'&&r.url().endsWith('/pos/settlements'))settlements++;});
 let openingDelivered!:()=>void;const openingFinished=new Promise<void>(resolve=>{openingDelivered=resolve;});
 const sessionPattern='**/api/v1/operator/pos/sessions';await page.route(sessionPattern,async route=>{if(route.request().method()!=='POST')return route.continue();const response=await route.fetch();expect(response.status()).toBe(200);await route.abort('failed');openingDelivered();});
 try{await openSession(page,code,'500.00');await openingFinished;await expect(page.getByRole('region',{name:'Operación financiera pendiente',exact:true}).getByRole('button',{name:'Consultar operación financiera',exact:true})).toBeEnabled();}finally{await page.unroute(sessionPattern);}
 await page.reload();let pending=page.getByRole('region',{name:'Operación financiera pendiente',exact:true});await expect(pending).toBeVisible();await pending.getByRole('button',{name:'Consultar operación financiera',exact:true}).click();await expect(pending).toHaveCount(0);await expect(page.getByRole('heading',{name:'Registrado · Abierta',exact:true})).toBeVisible();expect(openings).toBe(1);
 await add(page,code+'-EACH','1','EACH');await quote(page);await tender(page,1,'QR','100.00','100.00');
 let settlementDelivered!:()=>void;const settlementFinished=new Promise<void>(resolve=>{settlementDelivered=resolve;});
 const pattern='**/api/v1/operator/pos/settlements';await page.route(pattern,async route=>{if(route.request().method()!=='POST')return route.continue();const response=await route.fetch();expect(response.status()).toBe(200);await route.abort('failed');settlementDelivered();});
 try{await settle(page);await settlementFinished;await expect(pending.getByRole('button',{name:'Consultar operación financiera',exact:true})).toBeEnabled();await expect(page.getByRole('button',{name:'Liquidar venta local simulada',exact:true})).toBeDisabled();}finally{await page.unroute(pattern);}
 await page.reload();pending=page.getByRole('region',{name:'Operación financiera pendiente',exact:true});await expect(pending).toBeVisible();await pending.getByRole('button',{name:'Consultar operación financiera',exact:true}).click();await expect(pending).toHaveCount(0);
 await expect(page.getByRole('heading',{name:'Venta registrada · Liquidación local simulada',exact:true})).toBeVisible();expect(settlements).toBe(1);expect(openings).toBe(1);
 expect((await page.request.get('/api/v1/operator/pos/financial-history')).status()).toBe(403);
 expect((await page.request.get('/api/v1/operator/inventory/locations')).status()).toBe(403);
 await expect(page.getByRole('button',{name:'Confirmar consumo sin liquidar',exact:true})).toHaveCount(0);
});
